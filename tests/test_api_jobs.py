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


# ---------------------------------------------------------------- redesign P2: card fields


def _job_row(job_id: int, **fields) -> None:
    """Writes fields straight into a job row (what the analysis or job search would store)."""
    from app.db import repo
    from app.db.models import Job

    with repo.session_scope() as session:
        row = session.get(Job, job_id)
        for name, value in fields.items():
            setattr(row, name, value)
        session.add(row)


def _listing(user_id: int, **fields) -> int:
    from app.db import repo
    from app.discovery.models import JobListing

    values = {
        "provider": "arbeitnow",
        "provider_job_id": f"p-{user_id}-{fields.get('title', 'x')}",
        "source_kind": "live_search",
        "title": "Android Engineer",
    } | fields
    with repo.session_scope() as session:
        listing = JobListing(user_id=user_id, **values)
        session.add(listing)
        session.flush()
        return listing.id


def _posting_json(location: str | None, remote_policy: str) -> str:
    from app.agent.state import JobPosting

    return JobPosting(
        title="Android Engineer",
        company="Nordlicht Mobility",
        location=location,
        remote_policy=remote_policy,
        seniority="senior",
        language_requirements=[],
        visa_sponsorship="unknown",
        salary_range=None,
        summary="",
        is_job_posting=True,
        raw_text=POSTING,
    ).model_dump_json()


def _card(client, job_id: int) -> dict:
    board_view = client.get(f"{API}/jobs/board").json()
    return next(c for col in board_view["columns"] for c in col["cards"] if c["id"] == job_id)


def test_board_cards_carry_location_and_work_mode(api) -> None:  # noqa: F811
    client = api.client
    user_id = client.get(f"{API}/auth/me").json()["id"]
    analysed, from_search, both, unknown = (api.add_job() for _ in range(4))
    _job_row(analysed, posting_json=_posting_json("Berlin", "hybrid"))
    found = _listing(user_id, title="a", location="Hamburg", remote="remote")
    _job_row(from_search, listing_id=found)
    # The posting wins where it says something; the listing fills in what it leaves open.
    partial = _listing(user_id, title="b", location="Munich", remote="onsite")
    _job_row(both, posting_json=_posting_json(None, "hybrid"), listing_id=partial)

    cards = {job_id: _card(client, job_id) for job_id in (analysed, from_search, both, unknown)}
    where = {job_id: (c["location"], c["work_mode"]) for job_id, c in cards.items()}
    assert where == {
        analysed: ("Berlin", "hybrid"),
        from_search: ("Hamburg", "remote"),
        both: ("Munich", "hybrid"),
        unknown: (None, "unknown"),
    }
    assert all(card["company_domain"] is None for card in cards.values())  # filled in P3
    detail = client.get(f"{API}/jobs/{from_search}").json()
    assert (detail["location"], detail["work_mode"]) == ("Hamburg", "remote")


def test_a_card_never_shows_another_users_listing(api) -> None:  # noqa: F811
    client = api.client
    bob = api.second_user()
    bob_id = bob.get(f"{API}/auth/me").json()["id"]
    bobs_listing = _listing(bob_id, location="Lisbon", remote="remote")
    job_id = api.add_job()
    _job_row(job_id, listing_id=bobs_listing)  # a dangling or forged link

    card = _card(client, job_id)
    assert (card["location"], card["work_mode"]) == (None, "unknown")
    assert client.get(f"{API}/jobs/{job_id}").json()["location"] is None


def test_next_action_time_is_shown_only_when_one_was_set(api) -> None:  # noqa: F811
    from datetime import UTC, datetime

    client = api.client
    timed, day_only = api.add_job(), api.add_job()
    at = datetime(2030, 3, 4, 13, 30, tzinfo=UTC)
    _job_row(timed, next_action="Interview", next_action_date=at)
    client.patch(
        f"{API}/jobs/{day_only}", json={"next_action": "Call", "next_action_date": "2030-03-05"}
    )

    assert _card(client, timed)["next_action_at"].startswith("2030-03-04T13:30:00")
    assert _card(client, timed)["next_action_date"] == "2030-03-04"
    assert _card(client, day_only)["next_action_at"] is None
    assert _card(client, day_only)["next_action_date"] == "2030-03-05"

    # Editing the notes keeps the time; choosing another day drops it (a day has no time).
    client.patch(f"{API}/jobs/{timed}", json={"notes": "Bring the portfolio"})
    assert _card(client, timed)["next_action_at"].startswith("2030-03-04T13:30:00")
    client.patch(f"{API}/jobs/{timed}", json={"next_action_date": "2030-03-06"})
    assert _card(client, timed)["next_action_at"] is None


# ---------------------------------------------------------------- redesign P2: starting stage


def test_create_starts_in_saved_by_default(api) -> None:  # noqa: F811
    client = api.client
    job = client.post(f"{API}/jobs", json={"text": POSTING}).json()
    assert (job["status"], job["applied_at"]) == ("saved", None)
    assert client.get(f"{API}/jobs/{job['id']}/history").json() == []


def test_create_in_applied_with_the_typed_date_is_recorded_and_undoable(api) -> None:  # noqa: F811
    client = api.client
    typed = (date.today() - timedelta(days=4)).isoformat()

    created = client.post(
        f"{API}/jobs", json={"text": POSTING, "stage": "applied", "applied_at": typed}
    )

    job = created.json()
    assert created.status_code == 201 and job["status"] == "applied"
    assert job["applied_at"].startswith(typed)  # the day the user typed, not today
    (event,) = client.get(f"{API}/jobs/{job['id']}/history").json()
    assert (event["from_status"], event["to_status"], event["source"]) == (
        "saved",
        "applied",
        "manual",
    )
    assert event["can_undo"] is True and api.llm.calls == []

    undone = client.post(f"{API}/jobs/{job['id']}/history/{event['id']}/undo").json()
    assert undone["applied"] is True and undone["to_status"] == "saved"
    assert client.get(f"{API}/jobs/{job['id']}").json()["applied_at"] is None


def test_create_in_interview_offer_or_rejected(api) -> None:  # noqa: F811
    client = api.client
    typed = date.today().isoformat()
    for stage, body in [
        ("interview", {"applied_at": typed}),
        ("offer", {"applied_at": typed}),
        ("rejected", {}),  # closing a job never needs an application date
    ]:
        created = client.post(f"{API}/jobs", json={"text": POSTING, "stage": stage, **body})
        assert created.status_code == 201, created.text
        assert created.json()["status"] == stage
    board_view = client.get(f"{API}/jobs/board").json()
    counts = {column["status"]: len(column["cards"]) for column in board_view["columns"]}
    assert counts == {"saved": 0, "applied": 0, "interview": 1, "offer": 1, "rejected": 1}


def test_create_in_a_later_stage_needs_a_valid_applied_date(api) -> None:  # noqa: F811
    client = api.client
    future = (date.today() + timedelta(days=5)).isoformat()
    cases = [
        ({"stage": "applied"}, "applied_at"),  # a date the user typed is required
        ({"stage": "interview"}, "applied_at"),
        ({"stage": "offer"}, "applied_at"),
        ({"stage": "applied", "applied_at": future}, "applied_at"),
        ({"stage": "saved", "applied_at": date.today().isoformat()}, "applied_at"),
    ]
    for body, field in cases:
        response = client.post(f"{API}/jobs", json={"text": POSTING, **body})
        error = response.json()["error"]
        assert response.status_code == 422 and error["code"] == "invalid_input", body
        assert field in error["fields"], body
    unknown = client.post(f"{API}/jobs", json={"text": POSTING, "stage": "archived"})
    assert unknown.status_code == 422
    assert client.get(f"{API}/jobs").json() == []  # nothing was created


# ---------------------------------------------------------------- redesign P3: company domain


def test_cards_carry_the_employer_domain_from_the_link(api) -> None:  # noqa: F811
    client = api.client
    known = client.post(
        f"{API}/jobs", json={"text": POSTING, "url": "https://careers.lumen-health.de/jobs/42"}
    ).json()
    workday = client.post(
        f"{API}/jobs", json={"text": POSTING, "url": "https://lumen.wd3.myworkdayjobs.com/x/42"}
    ).json()
    pasted = client.post(f"{API}/jobs", json={"text": POSTING}).json()

    assert (known["company_domain"], known["company_domain_source"]) == (
        "lumen-health.de",
        "posting",
    )
    assert (workday["company_domain"], workday["company_domain_source"]) == (None, None)
    assert (pasted["company_domain"], pasted["company_domain_source"]) == (None, None)
    assert _card(client, known["id"])["company_domain"] == "lumen-health.de"
    assert api.llm.calls == []  # no model call finds a domain


def test_the_user_corrects_the_domain_and_it_is_kept(api) -> None:  # noqa: F811
    client = api.client
    job_id = client.post(
        f"{API}/jobs", json={"text": POSTING, "url": "https://jobs.lumen.de/42"}
    ).json()["id"]

    fixed = client.patch(f"{API}/jobs/{job_id}", json={"company_domain": " Lumen-Health.com "})
    assert fixed.status_code == 200
    job = fixed.json()["job"]
    assert (job["company_domain"], job["company_domain_source"]) == ("lumen-health.com", "user")
    # A later change of link (the analysis stores the posting's link) finds the domain
    # again, which keeps the user's.
    from app.db import repo
    from app.identity import UserContext

    user_id = client.get(f"{API}/auth/me").json()["id"]
    with use_user(UserContext(id=user_id, namespace="api-user")), repo.session_scope() as session:
        repo.update_job(session, job_id, url="https://careers.other.de/2")
    assert client.get(f"{API}/jobs/{job_id}").json()["company_domain"] == "lumen-health.com"

    cleared = client.patch(f"{API}/jobs/{job_id}", json={"company_domain": ""}).json()["job"]
    assert (cleared["company_domain"], cleared["company_domain_source"]) == (None, "user")

    automatic = client.patch(f"{API}/jobs/{job_id}", json={"company_domain": None}).json()["job"]
    assert (automatic["company_domain"], automatic["company_domain_source"]) == (
        "other.de",
        "posting",
    )

    for bad in ("https://lumen.com", "careers.lumen.com", "lumen", "lumen.com/jobs"):
        refused = client.patch(f"{API}/jobs/{job_id}", json={"company_domain": bad})
        assert refused.status_code == 422, bad
        assert "company_domain" in refused.json()["error"]["fields"], bad
    assert client.get(f"{API}/jobs/{job_id}").json()["company_domain"] == "other.de"


def test_another_user_cannot_set_or_see_a_domain(api) -> None:  # noqa: F811
    client = api.client
    job_id = client.post(
        f"{API}/jobs", json={"text": POSTING, "url": "https://careers.lumen-health.de/1"}
    ).json()["id"]
    bob = api.second_user()

    attempt = bob.patch(f"{API}/jobs/{job_id}", json={"company_domain": "evil.com"})
    assert attempt.status_code == 404
    assert bob.get(f"{API}/jobs/board").json()["total"] == 0
    assert client.get(f"{API}/jobs/{job_id}").json()["company_domain"] == "lumen-health.de"
