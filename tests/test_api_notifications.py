# What: GET /api/v1/notifications and POST /api/v1/notifications/seen through HTTP, offline,
#       with the synthetic mailbox.
# Why: the bell is derived from stored data. One event must be one notification however often
#      the mailbox syncs, "unread" must follow the one stored marker, and a user must never see
#      another user's notifications or move their marker.

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, select

from app.db import repo
from app.db.models import ApplicationEvent, Job, Run, User
from app.discovery.models import JobListing, SearchRecord
from tests.test_gmail_acceptance import API, get, login, post, register, run
from tests.test_gmail_updates import inbox_api, set_up_mailbox  # noqa: F401 (fixture)


def feed(client, limit: int = 50) -> dict:
    return get(client, f"/notifications?limit={limit}")


def gmail_moves(user_id: int) -> list[int]:
    with Session(repo.get_engine()) as session:
        return list(
            session.exec(
                select(ApplicationEvent.id).where(
                    ApplicationEvent.user_id == user_id,
                    ApplicationEvent.source == "gmail",
                    col(ApplicationEvent.undone_at).is_(None),
                )
            ).all()
        )


def add_failed_run(user_id: int, at: datetime, kind: str = "company_research") -> None:
    with Session(repo.get_engine()) as session:
        session.add(
            Run(
                id=f"run-{kind}-{at:%H%M%S%f}",
                user_id=user_id,
                kind=kind,
                subject="profile",
                status="failed",
                error_message="The web search did not answer.",
                created_at=at,
                finished_at=at,
            )
        )
        session.commit()


def test_one_stage_move_is_one_notification_even_after_two_syncs(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)
    moves = gmail_moves(user_id)
    assert moves  # the synthetic mailbox moves at least one card

    first = feed(client)
    ids = [item["id"] for item in first["items"]]
    assert len(ids) == len(set(ids))
    assert sorted(i["id"] for i in first["items"] if i["kind"] == "stage_move") == sorted(
        f"move-{event}" for event in moves
    )
    move = next(i for i in first["items"] if i["kind"] == "stage_move")
    assert move["source"] == "gmail" and move["job"]["company"] and move["to_status"]
    reviews = [i for i in first["items"] if i["kind"] == "gmail_review"]
    assert [r["company"] for r in reviews] == ["Falkenberg Systems"]
    # Nothing from an email's body: a review's title is the stored subject line at most.
    assert all(len(r["title"]) <= 200 for r in reviews)

    # Sync twice more: the same messages create no new moves and no new notifications.
    run(client, "/gmail/sync")
    run(client, "/gmail/sync")
    again = feed(client)
    assert gmail_moves(user_id) == moves
    assert [item["id"] for item in again["items"]] == ids
    assert again["unread_count"] == first["unread_count"]


def test_unread_follows_the_seen_marker(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)
    first = feed(client)
    assert first["seen_at"] is None  # never opened: everything is unread
    assert first["unread_count"] == len(first["items"]) > 0
    assert all(item["unread"] for item in first["items"])

    seen = post(client, "/notifications/seen")
    assert seen["unread_count"] == 0
    after = feed(client)
    assert after["seen_at"] is not None and after["unread_count"] == 0
    assert not any(item["unread"] for item in after["items"])

    # Something new after the marker is the only unread one.
    marker = datetime.fromisoformat(after["seen_at"])
    add_failed_run(user_id, marker + timedelta(milliseconds=1))
    newer = feed(client)
    assert newer["unread_count"] == 1
    assert [i["id"] for i in newer["items"] if i["unread"]] == [
        next(i["id"] for i in newer["items"] if i["kind"] == "run_failed")
    ]

    # The marker never moves back: an older tab sending an earlier time changes nothing.
    older = post(client, "/notifications/seen", {"until": "2020-01-01T00:00:00Z"})
    assert datetime.fromisoformat(older["seen_at"]) == marker
    assert older["unread_count"] == 1
    # Seen up to the newest one shown: now nothing is unread.
    newest = newer["items"][0]["at"]
    assert post(client, "/notifications/seen", {"until": newest})["unread_count"] == 0


def test_interviews_within_48_hours_and_saved_search_news(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    user_id = register(client, "ada@example.com")
    now = datetime.now(UTC).replace(microsecond=0)
    soon = (now + timedelta(hours=20)).replace(minute=30, second=0)
    with Session(repo.get_engine()) as session:
        session.add_all(
            [
                Job(
                    user_id=user_id,
                    title="Data Engineer",
                    company="Müller Analytics",
                    status="interview",
                    next_action="Interview with the team",
                    next_action_date=soon,
                ),
                Job(  # three days away: not yet
                    user_id=user_id,
                    title="ML Engineer",
                    company="Acme",
                    status="interview",
                    next_action="Interview round 2",
                    next_action_date=now + timedelta(days=3, minutes=7),
                ),
                Job(  # not an interview
                    user_id=user_id,
                    title="Analyst",
                    company="Beta",
                    next_action="Send the portfolio",
                    next_action_date=now + timedelta(hours=5, minutes=7),
                ),
            ]
        )
        session.commit()

    items = feed(client)["items"]
    interviews = [i for i in items if i["kind"] == "interview_soon"]
    assert [(i["title"], i["job"]["company"], i["timed"]) for i in interviews] == [
        ("Interview with the team", "Müller Analytics", True)
    ]
    assert datetime.fromisoformat(interviews[0]["due_at"]) == soon
    # Same interview, same id, read after read.
    assert [i["id"] for i in feed(client)["items"]] == [i["id"] for i in items]

    # A pinned saved search whose last run found a role not on the board yet.
    with Session(repo.get_engine()) as session:
        listing = JobListing(
            user_id=user_id,
            provider="manual",
            provider_job_id="m1",
            source_kind="manual",
            title="Platform Engineer",
            company="Nordlicht Robotics",
            first_seen_at=now,
        )
        session.add(listing)
        session.flush()
        session.add(
            SearchRecord(
                user_id=user_id,
                criteria_hash="h1",
                criteria_json='{"role": "Platform"}',
                result_json=json.dumps({"items": [{"id": listing.id}]}),
                total=1,
                name="Platform in Berlin",
                pinned=True,
                last_run_at=now,
            )
        )
        session.commit()
    news = [i for i in feed(client)["items"] if i["kind"] == "saved_search_new"]
    assert [(i["title"], i["new_count"]) for i in news] == [("Platform in Berlin", 1)]
    assert news[0]["search_id"] and news[0]["unread"]


def test_each_user_sees_and_marks_only_their_own(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    mira = set_up_mailbox(client, monkeypatch, email="mira@example.com")
    mira_feed = feed(client)
    assert mira_feed["items"]

    other = register(client, "other@example.com")
    add_failed_run(other, datetime.now(UTC))
    theirs = feed(client)
    assert [i["kind"] for i in theirs["items"]] == ["run_failed"]
    assert theirs["unread_count"] == 1
    post(client, "/notifications/seen")

    login(client, "mira@example.com")
    assert feed(client) == mira_feed  # untouched by the other account's reads and marker
    with Session(repo.get_engine()) as session:
        assert session.get(User, mira).notifications_seen_at is None
        assert session.get(User, other).notifications_seen_at is not None

    client.cookies.clear()
    assert client.get(f"{API}/notifications").status_code == 401
    assert client.post(f"{API}/notifications/seen", json={}).status_code in (401, 403)


def test_bad_limits_are_refused(inbox_api) -> None:  # noqa: F811
    register(inbox_api, "ada@example.com")
    assert inbox_api.get(f"{API}/notifications?limit=0").status_code == 422
    assert inbox_api.get(f"{API}/notifications?limit=51").status_code == 422
