# What: the acceptance tests of the Gmail application tracking, through the HTTP API: the
#       journey of brief 6.A with the synthetic mailbox (offline), per-user isolation, and the
#       Google sign-in path end to end against an in-memory Google.
# Why: this is what "done" means for the feature: import a previously sent application, match
#      a later interview invitation to the same card with its evidence, leave an ambiguous
#      same-company reply for review, sync twice without duplicates, keep a manual correction,
#      route a job alert to discovery only with opt-in, and stop everything on disconnect.
#      Offline and deterministic: fixture mailbox or stubbed Google, fake clock, inline runs.
#      The live Google flow is NOT exercised by any test (no credentials exist here).

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.db import repo
from app.db.models import ApplicationEvent, Job
from app.gmail import scheduler, service
from app.gmail.models import GmailAccount, GmailEvidence
from app.identity import UserContext, use_user
from app.services import board
from tests.gmail_fakes import FERNET_KEY, REDIRECT_URI, START, GoogleStub, install_clock

API = "/api/v1"
HEADERS = {"X-Requested-With": "jobcopilot"}
PASSWORD = "correct horse battery"


def make_client(monkeypatch, **env: str) -> TestClient:
    from tests.conftest import clear_app_caches

    settings = {
        "COOKIE_SECURE": "false",
        "RUNS_INLINE": "true",
        "ALLOW_REGISTRATION": "true",
        "GMAIL_SCHEDULER_ENABLED": "false",  # the tests drive the scheduler by hand
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "GOOGLE_REDIRECT_URI": "",
        "TOKEN_ENCRYPTION_KEY": "",
    } | env
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    clear_app_caches()
    from app.api.main import create_app

    return TestClient(create_app(), headers=HEADERS, follow_redirects=False)


@pytest.fixture
def offline_api(app_db, monkeypatch):
    """The API in offline mode (synthetic mailbox), with a fake clock at `client.clock`."""
    clock = install_clock(monkeypatch)
    with make_client(monkeypatch, JOBCOPILOT_OFFLINE="true") as client:
        client.clock = clock
        yield client


def register(client: TestClient, email: str) -> int:
    client.cookies.clear()
    response = client.post(f"{API}/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def login(client: TestClient, email: str) -> None:
    client.cookies.clear()
    response = client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text


def get(client: TestClient, path: str, expected: int = 200) -> dict:
    response = client.get(f"{API}{path}")
    assert response.status_code == expected, response.text
    return response.json()


def post(client: TestClient, path: str, body: dict | None = None, expected: int = 200, **kwargs):
    response = client.post(f"{API}{path}", json=body or {}, **kwargs)
    assert response.status_code == expected, response.text
    return response.json()


def run(client: TestClient, path: str, body: dict | None = None, **kwargs) -> dict:
    """Start a background run (inline in tests) and return it finished."""
    started = post(client, path, body, expected=202, **kwargs)
    return get(client, f"/runs/{started['id']}")


def cards(user_id: int) -> dict[str, Job]:
    """The user's board cards by title, read straight from the database."""
    with repo.session_scope() as session:
        rows = session.exec(select(Job).where(Job.user_id == user_id)).all()
        assert len({row.title for row in rows}) == len(rows)  # no duplicate cards
        return {row.title: row for row in rows}


def moves(user_id: int) -> list[ApplicationEvent]:
    """The card moves that mail caused (transitions with source "gmail")."""
    with repo.session_scope() as session:
        query = select(ApplicationEvent).where(
            ApplicationEvent.user_id == user_id, ApplicationEvent.source == "gmail"
        )
        return list(session.exec(query).all())


def connect_demo(client: TestClient) -> dict:
    return post(client, "/gmail/fixture/connect", {"consent_acknowledged": True})


# ---------------------------------------------------------------- the brief's acceptance test


def test_the_synthetic_mailbox_journey(offline_api) -> None:
    client = offline_api
    user_id = register(client, "mira@example.com")

    # --- before connecting: status and the explanation the UI must show
    status = get(client, "/gmail/status")
    assert status["state"] == "not_connected" and status["offline_mode"]
    assert status["fixture_available"] and not status["configured"]
    info = get(client, "/gmail/consent-info")
    assert info["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    assert info["data_origin"] == "fixture" and info["window_text"].startswith("Mail from ")
    assert info["what_is_read"] and info["what_is_stored"] and info["what_never_happens"]

    # --- connect the demo mailbox: only after acknowledging, and labelled as fixture data
    refused = post(client, "/gmail/fixture/connect", {}, expected=422)
    assert "consent_acknowledged" in refused["error"]["fields"]
    status = connect_demo(client)
    assert status["connected"] and status["data_origin"] == "fixture"
    assert status["email_masked"] == "m•••@example.com" and not status["imported"]
    assert status["window_after"] == (START.date() - timedelta(days=90)).isoformat()
    assert status["next_sync_at"] is None  # no background sync before the import

    early = run(client, "/gmail/sync")
    assert early["status"] == "failed" and early["error_code"] == "gmail_import_required"

    # --- preview: what would happen, and nothing is written
    preview_run = run(client, "/gmail/preview", {})
    assert preview_run["status"] == "succeeded" and preview_run["kind"] == "gmail_preview"
    preview = get(client, "/gmail/preview")["preview"]
    assert preview == preview_run["result"] and preview["data_origin"] == "fixture"
    assert preview["counts_by_action"] == {"create_card": 6, "move_card": 2}
    row = next(r for r in preview["rows"] if r["message_id"] == "m001")
    assert row["proposed_action"] == "create_card" and row["direction"] == "sent"
    assert row["sender_domain"] == "nordlicht-robotics.example"
    assert cards(user_id) == {} and get(client, "/gmail/status")["evidence_count"] == 0

    # --- 1. import a previously sent application: exactly one card
    imported = run(client, "/gmail/import", {}, headers={"Idempotency-Key": "import-click-1"})
    assert imported["status"] == "succeeded" and imported["result"]["cards_created"] == 6
    assert imported["result"]["data_origin"] == "fixture"
    again = post(
        client, "/gmail/import", expected=202, headers={"Idempotency-Key": "import-click-1"}
    )
    assert again["id"] == imported["id"] and again["deduplicated"]  # a double click imports once
    board_now = cards(user_id)
    assert len(board_now) == 6
    nordlicht = board_now["Machine Learning Engineer"]
    assert (nordlicht.company, nordlicht.status) == ("Nordlicht Robotics", "applied")
    assert get(client, "/gmail/preview")["preview"] is None  # the preview is not kept
    status = get(client, "/gmail/status")
    assert status["imported"] and status["last_success_at"] is not None
    assert status["next_sync_at"] is not None and status["evidence_count"] == 8

    # --- 2. a later interview invitation is matched to the same card
    arrived = post(client, "/gmail/fixture/advance")
    assert arrived == {"data_origin": "fixture", "step": 1, "max_step": 2, "more_mail": True}
    synced = run(client, "/gmail/sync")
    assert synced["status"] == "succeeded" and synced["result"]["mode"] == "incremental"
    assert synced["result"]["cards_moved"] == 3 and synced["result"]["review_added"] == 1
    assert cards(user_id)["Machine Learning Engineer"].status == "interview"

    why = get(client, f"/gmail/jobs/{nordlicht.id}/evidence")
    assert why["status"] == "interview" and why["status_source"] == "gmail"
    assert [item["message_id"] for item in why["items"]] == ["m020", "m002", "m001"]
    invitation = why["items"][0]
    assert invitation["kind"] == "interview_invitation" and invitation["data_origin"] == "fixture"
    assert invitation["thread_id"] == why["items"][2]["thread_id"]  # the application's thread
    assert invitation["req_id"] == "NR-2041" and invitation["signals"]
    assert invitation["subject"].startswith("Einladung zum Vorstellungsgespräch")
    move = invitation["move"]
    assert (move["from_status"], move["to_status"]) == ("applied", "interview")  # previous stage
    assert move["evidence_at"].startswith("2026-05-20T10:30")  # the email's date
    assert move["source_ref"] == "gmail:m020"  # the source email reference
    assert "Interview invitation from Nordlicht Robotics" in move["reason"]  # why it moved
    assert move["can_undo"] and not move["undone"]

    # --- 3. an ambiguous same-company reply waits in the review queue
    queue = get(client, "/gmail/review")
    assert queue["open_count"] == 1
    item = queue["items"][0]
    assert item["message"]["message_id"] == "m021" and item["proposed_status"] == "interview"
    assert {c["title"] for c in item["candidates"]} == {"Backend Engineer", "Platform Engineer"}
    assert cards(user_id)["Backend Engineer"].status == "applied"
    assert cards(user_id)["Platform Engineer"].status == "applied"

    # --- 4. syncing twice creates no duplicate cards or transitions
    before = (
        len(cards(user_id)),
        len(moves(user_id)),
        get(client, "/gmail/status")["evidence_count"],
    )
    for _ in range(2):
        repeat = run(client, "/gmail/sync")
        assert repeat["status"] == "succeeded" and repeat["result"]["scanned"] == 0
    reimport = run(client, "/gmail/import", {})
    assert reimport["result"]["cards_created"] == reimport["result"]["cards_moved"] == 0
    after = (
        len(cards(user_id)),
        len(moves(user_id)),
        get(client, "/gmail/status")["evidence_count"],
    )
    assert before == after == (6, 9, 12)
    assert get(client, "/gmail/review")["open_count"] == 1
    latest = get(client, "/gmail/sync/latest")
    assert latest["run"]["id"] == reimport["id"] and latest["result"]["complete"]

    # --- undo works, and the undone move is not applied again
    undone = post(client, f"/gmail/events/{move['event_id']}/undo")
    assert (undone["from_status"], undone["to_status"]) == ("interview", "applied")
    assert cards(user_id)["Machine Learning Engineer"].status == "applied"
    run(client, "/gmail/sync")
    assert cards(user_id)["Machine Learning Engineer"].status == "applied"
    undone_move = get(client, f"/gmail/jobs/{nordlicht.id}/evidence")["items"][0]["move"]
    assert undone_move["undone"] and not undone_move["can_undo"]

    # --- 5. a manual correction is not overridden by a late or duplicate message
    aurelia = cards(user_id)["Senior Data Engineer"]
    assert aurelia.status == "interview"
    with use_user(UserContext(id=user_id, namespace="acceptance")):
        board.transition(aurelia.id, "rejected", source="manual", reason="They called me.")
    post(client, "/gmail/fixture/advance")  # the offer email, dated before the correction
    late = run(client, "/gmail/sync")
    assert late["result"]["cards_moved"] == 0 and late["result"]["linked"] == 1
    assert cards(user_id)["Senior Data Engineer"].status == "rejected"
    offer = get(client, f"/gmail/jobs/{aurelia.id}/evidence")["items"][0]
    assert offer["kind"] == "offer" and offer["outcome"] == "linked" and offer["move"] is None
    assert "your change is kept" in offer["outcome_reason"]
    with repo.session_scope() as session:  # a duplicate delivery of everything: cursor expired
        account = session.exec(select(GmailAccount).where(GmailAccount.user_id == user_id)).one()
        account.history_id, account.last_success_at = "5", None
        session.add(account)
    duplicate = run(client, "/gmail/sync")
    assert duplicate["result"]["mode"] == "fallback_full"
    assert cards(user_id)["Senior Data Engineer"].status == "rejected"
    assert cards(user_id)["Machine Learning Engineer"].status == "applied"
    assert len(cards(user_id)) == 6 and len(moves(user_id)) == 9

    # --- 6. a job alert goes to discovery, and only with opt-in
    alerts = get(client, "/discovery/listings?source_kind=imported_alert")
    assert alerts["total"] == 0  # three alert emails were in the mailbox all along
    response = client.put(f"{API}/discovery/sources/linkedin/alerts", json={"enabled": True})
    assert response.status_code == 200, response.text
    with_alerts = run(client, "/gmail/import", {})
    assert with_alerts["result"]["alerts_imported"] == 1
    alerts = get(client, "/discovery/listings?source_kind=imported_alert")
    assert alerts["total"] == 3  # LinkedIn's three jobs; Stepstone and XING were not opted in
    assert {item["data_origin"] for item in alerts["items"]} == {"fixture"}
    assert len(cards(user_id)) == 6  # an alert never becomes a card
    kinds = {item["kind"] for item in get(client, "/gmail/evidence?limit=200")["items"]}
    assert "job_alert" not in kinds and "recruiter_outreach" not in kinds

    # --- the review item can be accepted onto the right card
    platform = cards(user_id)["Platform Engineer"]
    accepted = post(client, f"/gmail/review/{item['id']}/accept", {"job_id": platform.id})
    assert accepted["moved"] and accepted["to_status"] == "interview"
    assert cards(user_id)["Platform Engineer"].status == "interview"
    assert get(client, "/gmail/review")["open_count"] == 0
    post(client, f"/gmail/review/{item['id']}/reject", expected=409)

    # --- 7. disconnect stops the scheduled sync and deletes the tokens
    client.clock.advance(minutes=16)
    assert [user.id for user in scheduler.due_mailboxes()] == [user_id]  # due right now
    disconnected = post(client, "/gmail/disconnect", {})
    assert disconnected["tokens_deleted"] and disconnected["revoked"] is None  # no Google here
    assert disconnected["status"]["state"] == "disconnected"
    assert disconnected["status"]["next_sync_at"] is None
    client.clock.advance(days=2)
    assert scheduler.due_mailboxes() == [] and scheduler.run_due_once() == 0
    with repo.session_scope() as session:
        account = session.exec(select(GmailAccount).where(GmailAccount.user_id == user_id)).one()
        assert account.token_ciphertext is None and account.next_sync_at is None
    not_connected = post(client, "/gmail/sync", expected=409)
    assert not_connected["error"]["code"] == "gmail_not_connected"

    # --- and the imported data can be deleted; the cards stay
    deleted = client.delete(f"{API}/gmail/data").json()
    assert deleted["evidence_deleted"] == 13 and deleted["cards_deleted"] == 0
    assert deleted["status"]["state"] == "not_connected"
    assert get(client, "/gmail/evidence")["total"] == 0 and len(cards(user_id)) == 6


def test_each_user_has_their_own_mailbox_cards_and_queue(offline_api) -> None:
    client = offline_api
    alice = register(client, "alice@example.com")
    connect_demo(client)
    run(client, "/gmail/import", {})
    post(client, "/gmail/fixture/advance")
    run(client, "/gmail/sync")
    alice_item = get(client, "/gmail/review")["items"][0]["id"]
    alice_card = cards(alice)["Machine Learning Engineer"].id
    alice_move = get(client, f"/gmail/jobs/{alice_card}/evidence")["items"][0]["move"]["event_id"]

    bob = register(client, "bob@example.com")
    assert bob != alice
    assert get(client, "/gmail/status")["state"] == "not_connected"
    assert get(client, "/gmail/review?status=all") == {"items": [], "open_count": 0}
    assert get(client, "/gmail/evidence") == {"items": [], "total": 0}
    get(client, f"/gmail/jobs/{alice_card}/evidence", expected=404)
    post(client, f"/gmail/review/{alice_item}/accept", {"job_id": alice_card}, expected=404)
    post(client, f"/gmail/review/{alice_item}/reject", expected=404)
    post(client, f"/gmail/events/{alice_move}/undo", expected=404)
    post(client, "/gmail/preview", {}, expected=409)  # no mailbox of his own yet
    assert cards(bob) == {}

    connect_demo(client)
    run(client, "/gmail/import", {})
    assert len(cards(bob)) == 6 and get(client, "/gmail/evidence")["total"] == 8
    post(client, "/gmail/disconnect", {"delete_imported_data": True, "delete_created_cards": True})
    assert cards(bob) == {} and get(client, "/gmail/status")["state"] == "not_connected"

    login(client, "alice@example.com")
    status = get(client, "/gmail/status")
    assert status["connected"] and status["evidence_count"] == 12 and status["review_open"] == 1
    assert cards(alice)["Machine Learning Engineer"].status == "interview"
    assert len(cards(alice)) == 6


def test_gmail_endpoints_need_a_session_and_the_csrf_header(offline_api) -> None:
    client = offline_api
    for path in ("/gmail/status", "/gmail/review", "/gmail/evidence", "/gmail/oauth/callback"):
        get(client, path, expected=401)
    register(client, "mira@example.com")
    blocked = client.post(
        f"{API}/gmail/fixture/connect",
        json={"consent_acknowledged": True},
        headers={"X-Requested-With": ""},
    )
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "csrf_rejected"
    # Offline mode never starts a Google sign-in.
    refused = post(client, "/gmail/oauth/start", {"consent_acknowledged": True}, expected=409)
    assert refused["error"]["code"] == "gmail_fixture_unavailable"


def test_the_window_and_label_can_be_changed_before_the_import(offline_api) -> None:
    client = offline_api
    user_id = register(client, "mira@example.com")
    connect_demo(client)
    labels = get(client, "/gmail/labels")
    jobsuche = next(label for label in labels if label["name"] == "Jobsuche")
    assert jobsuche["type"] == "user" and jobsuche["data_origin"] == "fixture"

    body = {
        "window_after": (START.date() - timedelta(days=70)).isoformat(),
        "label_id": jobsuche["id"],
    }
    response = client.put(f"{API}/gmail/window", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["label_name"] == "Jobsuche"
    bad = client.put(f"{API}/gmail/window", json={"window_after": "2031-01-01"})
    assert bad.status_code == 422 and "window_after" in bad.json()["error"]["fields"]

    run(client, "/gmail/import", {})
    # Inside the last 70 days and labelled "Jobsuche": the two Falkenberg applications only.
    assert set(cards(user_id)) == {"Backend Engineer", "Platform Engineer"}


# ---------------------------------------------------------------- Google sign-in, stubbed


@pytest.fixture
def live_api(app_db, monkeypatch):
    """The API configured for Google, with Google replaced by an in-memory stub."""
    clock = install_clock(monkeypatch)
    stub = GoogleStub()
    monkeypatch.setattr(service, "google_http", stub.http)
    env = {
        "JOBCOPILOT_OFFLINE": "false",
        "GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
        "GOOGLE_CLIENT_SECRET": "client-secret-value",
        "GOOGLE_REDIRECT_URI": REDIRECT_URI,
        "TOKEN_ENCRYPTION_KEY": FERNET_KEY,
    }
    with make_client(monkeypatch, **env) as client:
        client.clock, client.google = clock, stub
        yield client


def start_sign_in(client: TestClient) -> str:
    started = post(client, "/gmail/oauth/start", {"consent_acknowledged": True})
    url = urlsplit(started["authorization_url"])
    assert url.netloc == "accounts.google.com"
    return parse_qs(url.query)["state"][0]


def test_the_google_sign_in_through_the_api_against_a_stubbed_google(live_api) -> None:
    client, google = live_api, live_api.google
    user_id = register(client, "mira@example.com")
    seen: list[str] = []  # every response body, to prove no token ever leaves the server

    status = get(client, "/gmail/status")
    assert status["configured"] and not status["offline_mode"] and not status["fixture_available"]
    assert get(client, "/gmail/consent-info")["data_origin"] == "live"
    unavailable = post(
        client, "/gmail/fixture/connect", {"consent_acknowledged": True}, expected=409
    )
    assert unavailable["error"]["code"] == "gmail_fixture_unavailable"
    post(client, "/gmail/oauth/start", {}, expected=422)  # not acknowledged

    # A callback with a made-up state, and one where the user declined at Google.
    state = start_sign_in(client)
    forged = client.get(f"{API}/gmail/oauth/callback?state=forged&code={google.code}")
    assert forged.status_code == 303
    assert forged.headers["location"] == "/gmail?gmail=error&reason=gmail_oauth_state_invalid"
    declined = client.get(f"{API}/gmail/oauth/callback?state={state}&error=access_denied")
    assert declined.headers["location"] == "/gmail?gmail=error&reason=gmail_oauth_denied"
    assert google.token_forms == [] and not get(client, "/gmail/status")["connected"]

    # The real callback: state + PKCE verified, tokens stored encrypted.
    state = start_sign_in(client)
    callback = client.get(f"{API}/gmail/oauth/callback?state={state}&code={google.code}")
    assert callback.status_code == 303 and callback.headers["location"] == "/gmail?gmail=connected"
    replay = client.get(f"{API}/gmail/oauth/callback?state={state}&code={google.code}")
    assert "gmail_oauth_state_invalid" in replay.headers["location"]
    status = get(client, "/gmail/status")
    seen.append(str(status))
    assert status["connected"] and status["data_origin"] == "live"
    assert status["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    with repo.session_scope() as session:
        stored = session.exec(select(GmailAccount)).one().token_ciphertext
    assert stored and "rt-1" not in stored and "at-1" not in stored

    # Preview, import and sync run through the real HTTP client.
    preview = run(client, "/gmail/preview", {})
    imported = run(client, "/gmail/import", {})
    assert preview["result"]["data_origin"] == imported["result"]["data_origin"] == "live"
    assert imported["result"]["cards_created"] == 6
    google.step = 1
    client.clock.advance(hours=2)  # the access token has expired by now
    synced = run(client, "/gmail/sync")
    assert synced["result"]["mode"] == "incremental" and synced["result"]["cards_moved"] == 3
    assert cards(user_id)["Machine Learning Engineer"].status == "interview"
    assert google.token_forms[-1]["grant_type"] == "refresh_token"
    seen += [str(preview), str(imported), str(synced), str(get(client, "/gmail/evidence"))]

    # Read-only, Google's hosts only, attachments never requested.
    assert {r.url.host for r in google.requests} <= {
        "oauth2.googleapis.com",
        "gmail.googleapis.com",
    }
    assert {r.method for r in google.requests if r.url.host == "gmail.googleapis.com"} == {"GET"}
    assert not any("attachment" in path or "send" in path for path in google.paths())

    # Google rejects the refresh token later: the mailbox shows "reconnect needed".
    google.refresh_error = "invalid_grant"
    client.clock.advance(hours=2)
    failed = run(client, "/gmail/sync")
    assert failed["status"] == "failed" and failed["error_code"] == "gmail_reconnect_needed"
    status = get(client, "/gmail/status")
    assert status["state"] == "reconnect_needed" and status["next_sync_at"] is None
    assert scheduler.due_mailboxes() == []
    google.refresh_error = None
    state = start_sign_in(client)  # "Reconnect"
    back = client.get(f"{API}/gmail/oauth/callback?state={state}&code={google.code}")
    assert back.headers["location"] == "/gmail?gmail=connected"
    status = get(client, "/gmail/status")
    assert status["connected"] and status["imported"] and status["evidence_count"] == 12

    # Disconnect: revoked at Google, tokens deleted, no scheduled sync.
    client.clock.advance(minutes=16)
    assert [user.id for user in scheduler.due_mailboxes()] == [user_id]
    disconnected = post(client, "/gmail/disconnect", {})
    seen.append(str(disconnected))
    assert disconnected["revoked"] is True and google.revoked == ["rt-1"]
    with repo.session_scope() as session:
        assert session.exec(select(GmailAccount)).one().token_ciphertext is None
        assert session.exec(select(GmailEvidence)).all()  # the imported data is kept
    client.clock.advance(days=1)
    gmail_calls = len(google.paths())
    assert scheduler.run_due_once() == 0 and len(google.paths()) == gmail_calls

    for body in seen:
        assert "at-1" not in body and "rt-1" not in body and "client-secret-value" not in body


def test_without_the_encryption_key_the_sign_in_is_refused_with_setup_help(
    app_db, monkeypatch
) -> None:
    env = {
        "JOBCOPILOT_OFFLINE": "false",
        "GOOGLE_CLIENT_ID": "client-id.apps.googleusercontent.com",
        "GOOGLE_CLIENT_SECRET": "client-secret-value",
        "GOOGLE_REDIRECT_URI": REDIRECT_URI,
        "TOKEN_ENCRYPTION_KEY": "",
    }
    with make_client(monkeypatch, **env) as client:
        register(client, "mira@example.com")
        status = get(client, "/gmail/status")
        assert not status["configured"] and status["missing_settings"] == ["TOKEN_ENCRYPTION_KEY"]
        refused = post(client, "/gmail/oauth/start", {"consent_acknowledged": True}, expected=503)
        assert refused["error"]["code"] == "gmail_token_key_missing"
        assert "TOKEN_ENCRYPTION_KEY" in refused["error"]["message"]
