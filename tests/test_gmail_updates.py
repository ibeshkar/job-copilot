# What: the Inbox API (GET /gmail/updates, POST /gmail/evidence/{id}/interview/confirm|dismiss,
#       and Find jobs' `alert_import` filter) through HTTP with the synthetic mailbox.
# Why: the Inbox is one list of kept messages and imported alerts, newest first, page by page,
#      per user. It must carry structured data only (no email text anywhere in a response or a
#      table), show and undo the board moves, and turn a confirmed interview time into the
#      card's next action. Offline: fixture mailbox, fake clock, inline runs.

import copy
import json
from functools import partial

import pytest
from sqlmodel import SQLModel

from app.db import repo
from app.discovery.models import AlertImport
from app.gmail import service as gmail_service
from app.gmail.fixture_client import FixtureGmailClient, load_mailbox
from app.gmail.models import GmailAccount, GmailEvidence, GmailOAuthState, GmailReviewItem
from tests.gmail_fakes import install_clock
from tests.test_gmail_acceptance import (
    API,
    cards,
    connect_demo,
    get,
    login,
    make_client,
    post,
    register,
    run,
)


@pytest.fixture
def inbox_api(app_db, monkeypatch):
    """The API in offline mode (synthetic mailbox) with a fake clock."""
    install_clock(monkeypatch)
    with make_client(monkeypatch, JOBCOPILOT_OFFLINE="true") as client:
        yield client


# The invitation m020 names a concrete time in this copy of the demo mailbox: three days after
# the email (May 20, 2026 in the fixture), at 10:00 German time.
INVITATION_TIME = "Wir laden Sie am [[date+3]] um 10:00 Uhr zu einem Vorstellungsgespräch ein."


def mailbox_with_a_time() -> dict:
    mailbox = copy.deepcopy(load_mailbox())
    for message in mailbox["messages"]:
        if message["id"] == "m020":
            message["body"] = message["body"].replace(
                "Bitte nennen Sie uns zwei Termine in der kommenden Woche.", INVITATION_TIME
            )
            assert INVITATION_TIME in message["body"]
    return mailbox


def body_sentences(mailbox: dict) -> list[str]:
    """Distinctive text from every body: none of it may appear in a response."""
    found = []
    for message in mailbox["messages"]:
        for line in message["body"].splitlines():
            line = line.strip()
            if len(line) >= 40 and line not in message["subject"]:
                found.append(line[:60])
    return found


def every_page(client, tab: str = "all", limit: int = 3) -> list[dict]:
    pages, cursor = [], None
    while True:
        query = f"/gmail/updates?tab={tab}&limit={limit}" + (f"&cursor={cursor}" if cursor else "")
        page = get(client, query)
        pages.append(page)
        cursor = page["next_cursor"]
        if cursor is None:
            return pages


def set_up_mailbox(client, monkeypatch, email: str = "mira@example.com") -> int:
    mailbox = mailbox_with_a_time()
    monkeypatch.setattr(
        gmail_service, "FixtureGmailClient", partial(FixtureGmailClient, mailbox=mailbox)
    )
    user_id = register(client, email)
    connect_demo(client)
    response = client.put(f"{API}/discovery/sources/linkedin/alerts", json={"enabled": True})
    assert response.status_code == 200, response.text
    run(client, "/gmail/import", {})
    post(client, "/gmail/fixture/advance")
    run(client, "/gmail/sync")
    return user_id


def test_the_inbox_lists_messages_and_alerts_newest_first(inbox_api, monkeypatch) -> None:
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)

    whole = get(client, "/gmail/updates?limit=100")
    items = whole["items"]
    assert whole["next_cursor"] is None and whole["gmail_account"] is None  # demo mailbox
    assert whole["counts"] == {"all": len(items), "review": 1, "alerts": 1}
    dates = [item["date"] for item in items]
    assert dates == sorted(dates, reverse=True)  # newest first
    assert len({item["id"] for item in items}) == len(items)
    assert {item["data_origin"] for item in items} == {"fixture"}

    # Page by page gives the same rows in the same order, each once.
    paged = [item["id"] for page in every_page(client) for item in page["items"]]
    assert paged == [item["id"] for item in items]

    # The interview invitation moved its card; the move, the card and the proposed time.
    invitation = next(i for i in items if i["message"] and i["message"]["message_id"] == "m020")
    assert invitation["state"] == "board_updated"
    assert invitation["detected_type"] == "Interview invitation"
    assert invitation["job"]["title"] == "Machine Learning Engineer"
    assert invitation["job"]["status"] == "interview"
    move = invitation["message"]["move"]
    assert (move["from_status"], move["to_status"], move["can_undo"]) == (
        "applied",
        "interview",
        True,
    )
    assert invitation["message"]["signals"]  # the matched phrases, never the body
    assert invitation["message"]["interview"] == {
        "at": "2026-05-23T08:00:00Z",  # 10:00 in Berlin (summer time)
        "timezone": "Europe/Berlin",
        "state": "proposed",
    }

    # Needs review: the open item with its candidate cards.
    review = get(client, "/gmail/updates?tab=review")
    assert [i["state"] for i in review["items"]] == ["needs_review"]
    candidates = review["items"][0]["review"]["candidates"]
    assert {c["title"] for c in candidates} == {"Backend Engineer", "Platform Engineer"}

    # Job alerts: the import, and Find jobs shows exactly its listings.
    alerts = get(client, "/gmail/updates?tab=alerts")["items"]
    assert [a["kind"] for a in alerts] == ["alert"]
    alert = alerts[0]["alert"]
    assert alerts[0]["state"] == "job_alert" and alerts[0]["detected_type"] == "Job alert"
    assert (alert["portal"], alert["portal_label"]) == ("linkedin", "LinkedIn")
    assert alert["portal_domain"] == "linkedin.com"
    assert alert["listing_count"] == 3 and alert["has_listing_ids"]
    listings = get(client, f"/discovery/listings?alert_import={alert['import_id']}")
    assert listings["total"] == 3
    assert {i["source_kind"] for i in listings["items"]} == {"imported_alert"}

    # Undo from the Inbox: the card goes back and the row says so.
    post(client, f"/gmail/events/{move['event_id']}/undo")
    assert cards(user_id)["Machine Learning Engineer"].status == "applied"
    again = get(client, "/gmail/updates?limit=100")["items"]
    undone = next(i for i in again if i["id"] == invitation["id"])
    assert undone["state"] == "undone" and undone["job"]["status"] == "applied"
    assert not undone["message"]["move"]["can_undo"]

    # A second sync adds nothing: the same rows, no duplicates.
    run(client, "/gmail/sync")
    assert [i["id"] for i in get(client, "/gmail/updates?limit=100")["items"]] == [
        i["id"] for i in items
    ]


def test_no_email_text_is_in_any_inbox_response(inbox_api, monkeypatch) -> None:
    client = inbox_api
    set_up_mailbox(client, monkeypatch)
    never = body_sentences(mailbox_with_a_time())
    assert len(never) > 20

    responses = [page for tab in ("all", "review", "alerts") for page in every_page(client, tab)]
    responses += [get(client, "/gmail/evidence?limit=200"), get(client, "/gmail/review")]
    invitation = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m020"
    )
    responses.append(
        post(client, f"/gmail/evidence/{invitation['message']['id']}/interview/dismiss")
    )
    text = json.dumps(responses, ensure_ascii=False)
    for sentence in never:
        assert sentence not in text, sentence
    assert "[[date" not in text and "um 10:00 Uhr" not in text


def test_signals_are_served_as_rule_phrases_only(inbox_api, monkeypatch) -> None:
    """A signal kept with a message's own words (before they were cut) comes back as the
    rule's wording; one that no rule matches whole is not served at all."""
    client = inbox_api
    set_up_mailbox(client, monkeypatch)
    invitation = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m020"
    )
    with repo.session_scope() as session:
        row = session.get(GmailEvidence, invitation["message"]["id"])
        assert row is not None
        row.signals_json = json.dumps(
            [
                "subject: einladung zum vorstellungsgespräch",
                "body: invite you to a video interview with kranich health",
                "body: invite you to a video interview",
                "body: dear mira, see you on tuesday",
            ]
        )
        session.add(row)
    served = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m020"
    )["message"]["signals"]
    assert served == [
        "subject: einladung zum vorstellungsgespräch",
        "body: invite you to a … interview",
    ]
    evidence = get(client, "/gmail/evidence?limit=200")
    text = json.dumps(evidence, ensure_ascii=False)
    assert "video" not in text and "see you on tuesday" not in text


def test_gmail_tables_have_no_column_for_email_text() -> None:
    """What is kept about mail is structured: no table has a place for a body or excerpt."""
    forbidden = ("body", "snippet", "excerpt", "html", "payload", "content", "text", "raw")
    for model in (GmailAccount, GmailOAuthState, GmailEvidence, GmailReviewItem, AlertImport):
        table = SQLModel.metadata.tables[model.__tablename__]
        for column in table.columns:
            words = column.name.split("_")  # "token_ciphertext" is a token, not text
            assert not any(word in words for word in forbidden), (table.name, column.name)


def test_confirming_the_interview_time_sets_the_next_action(inbox_api, monkeypatch) -> None:
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)
    invitation = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m020"
    )
    evidence_id = invitation["message"]["id"]

    confirmed = post(client, f"/gmail/evidence/{evidence_id}/interview/confirm")

    assert confirmed["update"]["message"]["interview"]["state"] == "confirmed"
    assert confirmed["update"]["job"]["next_action"] == "Interview"
    assert confirmed["update"]["job"]["next_action_date"] == "2026-05-23T08:00:00Z"
    card = cards(user_id)["Machine Learning Engineer"]
    assert card.next_action == "Interview"
    assert card.next_action_date.replace(tzinfo=None).isoformat() == "2026-05-23T08:00:00"
    # Decided once: a second decision is refused and changes nothing.
    refused = post(client, f"/gmail/evidence/{evidence_id}/interview/dismiss", expected=422)
    assert "interview" in refused["error"]["fields"]

    # A message without a proposed time cannot be confirmed.
    other = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m021"
    )
    assert other["message"]["interview"] is None
    post(client, f"/gmail/evidence/{other['message']['id']}/interview/confirm", expected=422)


def test_dismissing_the_interview_time_leaves_the_card_alone(inbox_api, monkeypatch) -> None:
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)
    invitation = next(
        i
        for i in get(client, "/gmail/updates?limit=100")["items"]
        if i["message"] and i["message"]["message_id"] == "m020"
    )

    dismissed = post(client, f"/gmail/evidence/{invitation['message']['id']}/interview/dismiss")

    assert dismissed["update"]["message"]["interview"]["state"] == "dismissed"
    card = cards(user_id)["Machine Learning Engineer"]
    assert card.next_action is None and card.next_action_date is None


def test_each_user_sees_only_their_own_inbox(inbox_api, monkeypatch) -> None:
    client = inbox_api
    set_up_mailbox(client, monkeypatch, "alice@example.com")
    alice_items = get(client, "/gmail/updates?limit=100")["items"]
    alice_message = next(i for i in alice_items if i["kind"] == "message")["message"]["id"]
    alice_import = next(i for i in alice_items if i["kind"] == "alert")["alert"]["import_id"]

    register(client, "bob@example.com")
    empty = get(client, "/gmail/updates")
    assert empty["items"] == [] and empty["counts"] == {"all": 0, "review": 0, "alerts": 0}
    assert get(client, "/gmail/updates?tab=alerts")["items"] == []
    post(client, f"/gmail/evidence/{alice_message}/interview/confirm", expected=404)
    post(client, f"/gmail/evidence/{alice_message}/interview/dismiss", expected=404)
    get(client, f"/discovery/listings?alert_import={alice_import}", expected=404)

    login(client, "alice@example.com")
    assert len(get(client, "/gmail/updates?limit=100")["items"]) == len(alice_items)


def test_a_bad_tab_or_cursor_is_refused(inbox_api) -> None:
    client = inbox_api
    register(client, "mira@example.com")
    get(client, "/gmail/updates?tab=spam", expected=422)
    refused = get(client, "/gmail/updates?cursor=not-a-cursor", expected=422)
    assert "cursor" in refused["error"]["fields"]
