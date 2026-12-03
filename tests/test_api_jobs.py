# What: tests for the board endpoints: add a job, list and group cards, edit, move, history,
#       undo, delete.
# Why: a card is created without any model call or download, moves only through the board
#      service (so every move is recorded and undoable), and belongs to one user.

from datetime import date, timedelta

from app.identity import LOCAL_USER, use_user
from app.services import board
from tests.api_helpers import API, api  # noqa: F401
from tests.graph_fakes import POSTING


def test_create_from_pasted_text_makes_no_model_call_and_no_download(api) -> None:  # noqa: F811
    fetched: list[str] = []
    api.deps.fetch_url = lambda url: fetched.append(url) or POSTING

    created = api.client.post(
        f"{API}/jobs", json={"text": POSTING, "url": "https://jobs.example.com/42"}
    )

    job = created.json()
    assert created.status_code == 201
    assert (job["status"], job["stage"], job["waiting_for_you"]) == ("saved", "not_started", False)
    assert job["url"] == "https://jobs.example.com/42"  # kept as the card's link only
    assert job["raw_text"].startswith("Junior AI Engineer at Lumen Health")
    assert job["company_known"] is False and job["fit_score"] is None
    assert fetched == [] and api.llm.calls == []


def test_create_validation_names_the_field(api) -> None:  # noqa: F811
    client = api.client
    cases = [
        ({"text": "Python job"}, "text"),  # too short to be a posting
        ({"text": "https://jobs.example.com/42"}, "text"),  # a link belongs in `url`
        ({}, "text"),
        ({"url": "javascript:alert(1)"}, "url"),
        ({"url": "https://user:secret@example.com/job"}, "url"),
        ({"text": POSTING, "title": "x" * 250}, "title"),
    ]
    for body, field in cases:
        response = client.post(f"{API}/jobs", json=body)
        error = response.json()["error"]
        assert response.status_code == 422 and error["code"] == "invalid_input", body
        assert field in error["fields"], body
    assert client.get(f"{API}/jobs").json() == []


def test_board_groups_cards_by_column_and_list_filters(api) -> None:  # noqa: F811
    client = api.client
    first, second = api.add_job(), api.add_job()
    client.post(f"{API}/jobs/{second}/move", json={"status": "interview"})

    board_view = client.get(f"{API}/jobs/board").json()
    columns = {c["status"]: [card["id"] for card in c["cards"]] for c in board_view["columns"]}
    assert list(columns) == ["saved", "applied", "interview", "offer", "rejected"]
    assert columns["saved"] == [first] and columns["interview"] == [second]
    assert board_view["total"] == 2 and board_view["columns"][2]["label"] == "Interview"

    only = client.get(f"{API}/jobs", params={"status": "interview"}).json()
    assert [card["id"] for card in only] == [second]
    bad = client.get(f"{API}/jobs", params={"status": "archived"})
    assert bad.status_code == 422 and "status" in bad.json()["error"]["fields"]


def test_edit_names_notes_and_next_action(api) -> None:  # noqa: F811
    client = api.client
    job_id = api.add_job()
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    renamed = client.patch(
        f"{API}/jobs/{job_id}", json={"title": "AI Engineer", "company": "Lumen"}
    )
    assert renamed.status_code == 200
    assert (renamed.json()["job"]["title"], renamed.json()["job"]["company"]) == (
        "AI Engineer",
        "Lumen",
    )

    noted = client.patch(
        f"{API}/jobs/{job_id}",
        json={
            "notes": "Ask about remote days",
            "next_action": "Email Sam",
            "next_action_date": yesterday,
        },
    ).json()
    assert noted["job"]["notes"] == "Ask about remote days"
    assert noted["job"]["next_action_date"] == yesterday
    assert noted["warnings"] and "past" in noted["warnings"][0]
    assert noted["job"]["title"] == "AI Engineer"  # fields that were left out are kept

    cleared = client.patch(f"{API}/jobs/{job_id}", json={"next_action": None}).json()["job"]
    assert cleared["next_action"] is None and cleared["notes"] == "Ask about remote days"

    too_long = client.patch(f"{API}/jobs/{job_id}", json={"notes": "x" * 6000})
    assert too_long.status_code == 422 and "notes" in too_long.json()["error"]["fields"]


def test_move_history_and_undo(api) -> None:  # noqa: F811
    client = api.client
    job_id = api.add_job()

    moved = client.post(f"{API}/jobs/{job_id}/move", json={"status": "applied"}).json()
    assert moved["applied"] is True
    assert (moved["from_status"], moved["to_status"]) == ("saved", "applied")
    again = client.post(f"{API}/jobs/{job_id}/move", json={"status": "applied"}).json()
    assert again["applied"] is False and "already" in again["reason"]
    second = client.post(f"{API}/jobs/{job_id}/move", json={"status": "interview"}).json()

    history = client.get(f"{API}/jobs/{job_id}/history").json()
    assert [(e["from_status"], e["to_status"], e["source"]) for e in history] == [
        ("applied", "interview", "manual"),
        ("saved", "applied", "manual"),
    ]
    assert [e["can_undo"] for e in history] == [True, False]
    job = client.get(f"{API}/jobs/{job_id}").json()
    assert job["status"] == "interview" and job["applied_at"] is not None

    older = client.post(f"{API}/jobs/{job_id}/history/{moved['event_id']}/undo")
    assert older.status_code == 422  # only the latest move can be undone
    undone = client.post(f"{API}/jobs/{job_id}/history/{second['event_id']}/undo").json()
    assert (undone["from_status"], undone["to_status"]) == ("interview", "applied")
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "applied"
    assert client.get(f"{API}/jobs/{job_id}/history").json()[0]["undone"] is True

    bad = client.post(f"{API}/jobs/{job_id}/move", json={"status": "archived"})
    assert bad.status_code == 422 and "status" in bad.json()["error"]["fields"]


def test_cards_move_only_through_the_board_service(api, monkeypatch) -> None:  # noqa: F811
    seen: list[tuple] = []
    real = board.transition

    def spy(job_id, to_status, **kwargs):
        seen.append((job_id, to_status, kwargs.get("source")))
        return real(job_id, to_status, **kwargs)

    monkeypatch.setattr(board, "transition", spy)
    job_id = api.add_job()

    api.client.post(f"{API}/jobs/{job_id}/move", json={"status": "offer"})

    # (the service calls itself once more with its own database session)
    assert seen and set(seen) == {(job_id, "offer", "manual")}


def test_delete_removes_the_job(api) -> None:  # noqa: F811
    job_id = api.add_job()

    assert api.client.delete(f"{API}/jobs/{job_id}").status_code == 204
    assert api.client.get(f"{API}/jobs/{job_id}").status_code == 404
    assert api.client.get(f"{API}/jobs").json() == []


def test_user_b_cannot_see_or_change_user_a_jobs(api) -> None:  # noqa: F811
    client = api.client
    job_id = api.add_job()
    event_id = client.post(f"{API}/jobs/{job_id}/move", json={"status": "applied"}).json()[
        "event_id"
    ]
    before = client.get(f"{API}/jobs/{job_id}").json()
    bob = api.second_user()

    assert bob.get(f"{API}/jobs").json() == []
    assert bob.get(f"{API}/jobs/board").json()["total"] == 0
    attempts = [
        bob.get(f"{API}/jobs/{job_id}"),
        bob.patch(f"{API}/jobs/{job_id}", json={"notes": "mine now"}),
        bob.post(f"{API}/jobs/{job_id}/move", json={"status": "rejected"}),
        bob.get(f"{API}/jobs/{job_id}/history"),
        bob.post(f"{API}/jobs/{job_id}/history/{event_id}/undo"),
        bob.delete(f"{API}/jobs/{job_id}"),
    ]
    for response in attempts:
        assert response.status_code == 404, response.request.url
        assert response.json()["error"]["code"] == "not_found"
    assert client.get(f"{API}/jobs/{job_id}").json() == before

    # Bob's own job gets the next id and can't be reached by Alice's undo either.
    bob_job = api.add_job(bob)
    bob_event = bob.post(f"{API}/jobs/{bob_job}/move", json={"status": "offer"}).json()["event_id"]
    crossed = client.post(f"{API}/jobs/{job_id}/history/{bob_event}/undo")
    assert crossed.status_code == 404
    assert bob.get(f"{API}/jobs/{bob_job}").json()["status"] == "offer"


def test_samples_and_a_card_from_the_local_user_data(api) -> None:  # noqa: F811
    samples = api.client.get(f"{API}/jobs/samples").json()
    assert len(samples) == 3 and samples[0]["label"].startswith("Good fit")

    # The first account owns what existed before accounts: a card created as the local user.
    with use_user(LOCAL_USER):
        from app.db import repo

        with repo.session_scope() as session:
            legacy = repo.create_job(session, title="Data Engineer", company="Northwind").id
    assert api.client.get(f"{API}/jobs/{legacy}").json()["company_known"] is True
