# What: the Overview endpoints, GET /insights/activity and GET /insights/overview, through HTTP
#       in offline mode with the synthetic mailbox.
# Why: Overview's numbers must be the board's numbers for the same user, its feed must show
#      card moves (with Undo only on the latest move still in effect), open Gmail reviews,
#      failed runs and next actions, and nothing of another user. No model call is involved.

from datetime import UTC, datetime, timedelta

from app.db import repo
from app.db.models import Run
from tests.test_gmail_acceptance import API, get, login, post, register
from tests.test_gmail_updates import inbox_api, set_up_mailbox  # noqa: F401 (fixture)


def board_counts(client) -> dict[str, int]:
    board = get(client, "/jobs/board")
    return {column["status"]: len(column["cards"]) for column in board["columns"]}


def add_job(client, title: str, stage: str = "saved") -> int:
    # A link only: creating the card downloads nothing (the analysis would, later).
    slug = title.lower().replace(" ", "-")
    body = {"url": f"https://jobs.acme.example/{slug}", "title": title, "company": "Acme GmbH"}
    if stage != "saved":
        body |= {"stage": stage, "applied_at": "2026-05-01"}
    response = client.post(f"{API}/jobs", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_overview_numbers_match_the_board(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    set_up_mailbox(client, monkeypatch)
    add_job(client, "Data Engineer")
    add_job(client, "Platform Engineer", "applied")

    overview = get(client, "/insights/overview")
    counts = {stage["status"]: stage["count"] for stage in overview["stages"]}
    assert counts == board_counts(client)
    assert [stage["status"] for stage in overview["stages"]] == [
        "saved",
        "applied",
        "interview",
        "offer",
        "rejected",
    ]
    assert overview["total"] == sum(counts.values())
    reviews = get(client, "/gmail/updates?tab=review&limit=100")["items"]
    assert overview["gmail_reviews_open"] == len(reviews) > 0

    # Moving a card changes both the same way.
    job_id = add_job(client, "Backend Engineer")
    post(client, f"/jobs/{job_id}/move", {"status": "applied"})
    overview = get(client, "/insights/overview")
    assert {s["status"]: s["count"] for s in overview["stages"]} == board_counts(client)


def test_interviews_and_due_actions_are_counted(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    register(client, "ada@example.com")
    soon = add_job(client, "Mobile Engineer", "interview")
    later = add_job(client, "Web Engineer", "interview")
    overdue = add_job(client, "QA Engineer", "applied")
    today = datetime.now(UTC).date()
    for job_id, action, day in (
        (soon, "Interview", today + timedelta(days=2)),
        (later, "Interview", today + timedelta(days=20)),
        (overdue, "Send the portfolio", today - timedelta(days=1)),
    ):
        response = client.patch(
            f"{API}/jobs/{job_id}",
            json={"next_action": action, "next_action_date": day.isoformat()},
        )
        assert response.status_code == 200, response.text

    overview = get(client, "/insights/overview")
    assert overview["interviews_next_7_days"] == 1
    assert overview["next_actions_due"] == 1

    feed = get(client, "/insights/activity?limit=100")
    actions = [item for item in feed if item["kind"] == "next_action"]
    assert {item["job"]["id"] for item in actions} == {soon, later, overdue}
    # Newest first: an upcoming action leads, then the moves of today, then the overdue one.
    moments = [item["at"] for item in feed]
    assert moments == sorted(moments, reverse=True)


def test_the_feed_shows_moves_with_undo_only_on_the_latest(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    register(client, "ben@example.com")
    job_id = add_job(client, "ML Engineer")
    post(client, f"/jobs/{job_id}/move", {"status": "applied"})
    post(client, f"/jobs/{job_id}/move", {"status": "interview"})

    moves = [
        item
        for item in get(client, "/insights/activity")
        if item["kind"] == "stage_move" and item["job"]["id"] == job_id
    ]
    assert [(m["from_status"], m["to_status"], m["can_undo"]) for m in moves] == [
        ("applied", "interview", True),
        ("saved", "applied", False),
    ]
    assert moves[0]["source"] == "manual" and moves[0]["title"] == "ML Engineer · Acme GmbH"

    post(client, f"/jobs/{job_id}/history/{moves[0]['event_id']}/undo")
    moves = [
        item
        for item in get(client, "/insights/activity")
        if item["kind"] == "stage_move" and item["job"]["id"] == job_id
    ]
    assert moves[0]["undone"] is True and moves[0]["can_undo"] is False
    assert moves[1]["can_undo"] is True


def test_the_feed_lists_open_reviews_and_failed_runs(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    user_id = set_up_mailbox(client, monkeypatch)
    job_id = add_job(client, "Site Reliability Engineer")
    now = datetime.now(UTC)
    with repo.session_scope() as session:
        session.add(
            Run(
                id="failed-fit",
                user_id=user_id,
                kind="analyse_fit",
                subject=f"job:{job_id}",
                status="failed",
                error_message="The AI service did not answer.",
                created_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=2),
            )
        )
        # Replaced by a later success: not shown.
        session.add_all(
            [
                Run(
                    id="old-sync",
                    user_id=user_id,
                    kind="gmail_sync",
                    subject="gmail:9",
                    status="failed",
                    created_at=now - timedelta(hours=3),
                ),
                Run(
                    id="new-sync",
                    user_id=user_id,
                    kind="gmail_sync",
                    subject="gmail:9",
                    status="succeeded",
                    created_at=now - timedelta(hours=1),
                ),
                # A chat failure shows in the chat, not here; an old one has expired.
                Run(
                    id="chat",
                    user_id=user_id,
                    kind="chat",
                    subject="chat:x",
                    status="failed",
                    created_at=now,
                ),
                Run(
                    id="ancient",
                    user_id=user_id,
                    kind="analyse_fit",
                    subject="job:999",
                    status="failed",
                    created_at=now - timedelta(days=30),
                ),
            ]
        )

    feed = get(client, "/insights/activity?limit=100")
    failed = [item for item in feed if item["kind"] == "run_failed"]
    assert [(item["id"], item["title"], item["job"]["id"]) for item in failed] == [
        ("run-failed-fit", "Fit check", job_id)
    ]
    assert failed[0]["error_message"] == "The AI service did not answer."
    assert get(client, "/insights/overview")["failed_runs"] == 1

    reviews = [item for item in feed if item["kind"] == "gmail_review"]
    assert len(reviews) == get(client, "/insights/overview")["gmail_reviews_open"] > 0
    assert all(item["review_id"] and item["evidence_id"] for item in reviews)
    # Each names who the message is from (the Overview line starts with it).
    assert [item["company"] for item in reviews] == ["Falkenberg Systems"]
    gmail_moves = [i for i in feed if i["kind"] == "stage_move" and i["source"] == "gmail"]
    assert gmail_moves and gmail_moves[0]["to_status"] == "interview"


def test_each_user_sees_only_their_own_overview(inbox_api, monkeypatch) -> None:  # noqa: F811
    client = inbox_api
    set_up_mailbox(client, monkeypatch, email="mira@example.com")
    mira_feed = get(client, "/insights/activity?limit=100")
    assert mira_feed

    register(client, "other@example.com")
    assert get(client, "/insights/activity?limit=100") == []
    overview = get(client, "/insights/overview")
    assert overview["total"] == 0 and overview["gmail_reviews_open"] == 0
    assert all(stage["count"] == 0 for stage in overview["stages"])
    own = add_job(client, "Only Mine")
    assert {i["job"]["id"] for i in get(client, "/insights/activity") if i["job"]} <= {own}

    login(client, "mira@example.com")
    assert own not in {
        i["job"]["id"] for i in get(client, "/insights/activity?limit=100") if i["job"]
    }


def test_bad_limits_are_refused(inbox_api) -> None:  # noqa: F811
    client = inbox_api
    register(client, "cleo@example.com")
    assert client.get(f"{API}/insights/activity?limit=0").status_code == 422
    assert client.get(f"{API}/insights/activity?limit=101").status_code == 422
    client.cookies.clear()
    assert client.get(f"{API}/insights/overview").status_code == 401
