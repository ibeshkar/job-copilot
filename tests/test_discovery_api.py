# What: API-level tests for job discovery (`/api/v1/discovery/*`) through FastAPI's test
#       client: the acceptance path of the brief, per-user isolation, failing and rate-limited
#       sources, the error shape and the typed OpenAPI schema.
# Why: the web app only sees these endpoints. The acceptance path must hold end to end:
#      fixture results are labelled as fixture, alert emails of all three portals import
#      once per message, a duplicate is merged, a role is saved, its application link is
#      opened, and the board card is NOT Applied until the user confirms.

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.db import repo
from app.db.models import ApplicationEvent, Job
from app.discovery import service
from app.discovery.models import JobListing
from app.utils.deadline import Deadline
from tests.conftest import clear_app_caches
from tests.discovery_fakes import (
    FakeClock,
    FakeProvider,
    ad,
    arbeitnow_adapter,
    greenhouse_adapter,
    page,
    post,
    rate_limited,
)
from tests.discovery_fakes import board as board_answer

HEADERS = {"X-Requested-With": "jobcopilot"}
PASSWORD = "correct horse battery"
API = "/api/v1/discovery"
PORTALS = ("linkedin", "stepstone", "xing")


def _client(app_db, monkeypatch, *, offline: bool):
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")  # the tests need a second account
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true" if offline else "false")
    clear_app_caches()
    from app.api.main import create_app

    return TestClient(create_app(), headers=HEADERS)


@pytest.fixture
def client(app_db, monkeypatch):
    """The API in offline mode (synthetic fixtures), background runs executed inline."""
    with _client(app_db, monkeypatch, offline=True) as test_client:
        yield test_client


@pytest.fixture
def live_client(app_db, monkeypatch):
    """The API in live mode on scripted providers: (client, arbeitnow, greenhouse, clock)."""
    clock = FakeClock()
    jobs, boards = FakeProvider(), FakeProvider()
    jobs_adapter = arbeitnow_adapter(jobs, clock)
    boards_adapter = greenhouse_adapter(boards, clock)
    monkeypatch.setattr(service, "_arbeitnow", lambda: jobs_adapter)
    monkeypatch.setattr(service, "_greenhouse", lambda: boards_adapter)
    monkeypatch.setattr(service, "Deadline", lambda seconds: Deadline(seconds, clock.monotonic))
    with _client(app_db, monkeypatch, offline=False) as test_client:
        yield test_client, jobs, boards, clock


def _sign_up(client: TestClient, email: str) -> dict[str, str]:
    """Register an account; returns its session cookies (the client keeps using them)."""
    client.cookies.clear()
    response = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return dict(client.cookies)


def _act_as(client: TestClient, cookies: dict[str, str]) -> None:
    client.cookies.clear()
    client.cookies.update(cookies)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _error(response, status: int) -> dict:
    assert response.status_code == status, response.text
    return response.json()["error"]


def _example(client: TestClient) -> dict:
    return _ok(client.get(f"{API}/example-search"))["criteria"]


def _search(client: TestClient, criteria: dict, **extra) -> dict:
    """Start a search (runs inline) and return its finished run."""
    run = _ok(client.post(f"{API}/searches", json={"criteria": criteria, **extra}), 202)
    assert run["status"] == "succeeded", run
    return run


def _job(job_id: int) -> Job:
    with repo.session_scope() as session:
        return session.get(Job, job_id)


def _events(job_id: int) -> list[ApplicationEvent]:
    with repo.session_scope() as session:
        return list(session.exec(select(ApplicationEvent).where(ApplicationEvent.job_id == job_id)))


# ---------------------------------------------------------------- the acceptance path


def test_acceptance_search_import_merge_save_open_then_confirm(client) -> None:
    _sign_up(client, "owner@example.com")

    # 1. Source setup: offline mode is said plainly; the portals need partner credentials.
    setup = _ok(client.get(f"{API}/sources"))
    assert setup["offline_mode"] is True and setup["data_origin"] == "fixture"
    access = {s["id"]: s["access"] for s in setup["sources"]}
    assert access == {
        "arbeitnow": "open_api",
        "adzuna": "free_key_api",  # P9: official API, the server's own free key
        "linkedin": "partner_credentials_required",
        "stepstone": "no_public_api",
        "xing": "no_public_api",
        "indeed": "no_public_api",  # P9: alert import only
    }  # the Bundesagentur's Jobsuche was removed after P9: its terms forbid automated access
    assert client.patch(f"{API}/sources/arbeitsagentur", json={"enabled": True}).status_code in (
        404,
        405,
    )
    company = _ok(
        client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "nordlicht"}), 201
    )
    assert company["coverage"].startswith("Only jobs of Nordlicht Mobility")

    # 2. The example search runs as a background run; its results are labelled as fixture.
    criteria = _example(client)
    assert criteria["role"] == "Senior Android Engineer"
    assert (criteria["locations"], criteria["remote_in"]) == (["Berlin"], ["Germany"])
    assert criteria["keywords_any"] == ["Kotlin", "Jetpack Compose"]
    run = _search(client, criteria)
    assert run["kind"] == "job_search" and _ok(client.get(f"/api/v1/runs/{run['id']}")) == run
    found = run["result"]
    assert found["data_origin"] == "fixture" and found["total"] == 8 and not found["partial"]
    assert found["query"].startswith("Senior Android Engineer · Berlin or remote in Germany")
    assert found["enabled_sources"] == ["arbeitnow", "greenhouse:nordlicht"]
    assert all(r["listing"]["data_origin"] == "fixture" for r in found["results"])
    assert all(r["listing"]["source_kind"] == "live_search" for r in found["results"])
    assert all(s["last_success_at"] for s in found["sources"] if s["source"] != "saved")
    assert found["sources"][0]["attribution"]["url"] == "https://www.arbeitnow.com"
    senior = found["results"][0]["listing"]
    assert (senior["title"], senior["company"]) == (
        "Senior Android Engineer (m/w/d)",
        "Nordlicht Mobility GmbH",
    )
    assert senior["group_size"] == 2  # Arbeitnow + the company board: one card

    # 3. Alert fixtures: nothing without the opt-in, then all three portals, once per message.
    refused = _ok(client.post(f"{API}/alerts/import-fixtures", json={}))
    assert {r["status"] for r in refused["results"]} == {"opt_in_required"}
    assert refused["created"] == 0
    for portal in PORTALS:
        opted = _ok(client.put(f"{API}/sources/{portal}/alerts", json={"enabled": True}))
        assert opted["alerts_opt_in"] is True
    imported = _ok(client.post(f"{API}/alerts/import-fixtures", json={}))
    assert imported["data_origin"] == "fixture"
    by_message = {r["message_id"]: r for r in imported["results"]}
    assert {r["portal"] for r in imported["results"] if r["status"] == "imported"} == set(PORTALS)
    assert by_message["fixture-linkedin_alert_en"]["created"] == 3
    assert by_message["fixture-stepstone_jobagent_de"]["created"] == 3
    assert by_message["fixture-xing_alert_de"]["created"] == 2
    assert by_message["fixture-stepstone_jobagent_en"]["flagged"] == 2  # kept without a link
    assert by_message["fixture-linkedin_application_en"]["status"] == "not_an_alert"
    # A duplicate inside the alerts: the same LinkedIn job in a second mail updated its row.
    assert by_message["fixture-linkedin_alert_de"]["created"] == 1
    assert by_message["fixture-linkedin_alert_de"]["updated"] == 1
    assert imported["created"] == 12

    again = _ok(client.post(f"{API}/alerts/import-fixtures", json={}))
    assert again["created"] == 0 and again["updated"] == 0
    # P9's Indeed alerts have their own opt-in, which this test leaves off.
    statuses = {r["status"] for r in again["results"] if r["portal"] != "indeed"}
    assert statuses == {"already_imported", "not_an_alert"}
    assert {r["status"] for r in again["results"] if r["portal"] == "indeed"} == {"opt_in_required"}
    alerts = _ok(client.get(f"{API}/listings", params={"source_kind": "imported_alert"}))
    assert alerts["total"] == 12
    assert {item["data_origin"] for item in alerts["items"]} == {"fixture"}
    assert {item["source_kind"] for item in alerts["items"]} == {"imported_alert"}
    counts = {
        s["id"]: s["alert_listing_count"] for s in _ok(client.get(f"{API}/sources"))["sources"]
    }
    assert (counts["linkedin"], counts["stepstone"], counts["xing"]) == (4, 5, 3)

    # 4. Merged duplicates: the role now has five sources on one card, each with its link.
    card = _ok(client.get(f"{API}/listings/{senior['id']}"))
    assert card["group_size"] == 5 and "Jetpack Compose" in card["description"]
    assert {o["provider"] for o in card["other_sources"]} == {
        "greenhouse",
        "linkedin",
        "stepstone",
        "xing",
    }
    assert all(o["original_url"].startswith("https://") for o in card["other_sources"])
    after = _search(client, criteria)["result"]
    assert [r["listing"]["id"] for r in after["results"]].count(senior["id"]) == 1
    assert after["results"][0]["listing"]["group_size"] == 5
    # … and one the rule did not group, merged by the user.
    quellwasser = next(
        r["listing"] for r in after["results"] if r["listing"]["company"].startswith("Quellwasser")
    )
    from_alert = next(
        item for item in alerts["items"] if item["company"] == "Quellwasser Software GmbH"
    )
    assert quellwasser["group_size"] == 1 and from_alert["group_size"] == 1
    merged = _ok(
        client.post(
            f"{API}/listings/{from_alert['id']}/group",
            json={"with_listing_id": quellwasser["id"]},
        )
    )
    assert merged["group_id"] == quellwasser["group_id"] and merged["group_size"] == 2

    # 5. Save the role: one board card, linked to the listing, with the posting text.
    saved = _ok(client.post(f"{API}/listings/{senior['id']}/save"))
    assert saved["created"] and saved["board_status"] == "saved" and saved["has_posting_text"]
    assert _ok(client.post(f"{API}/listings/{senior['id']}/save"))["job_id"] == saved["job_id"]
    job = _job(saved["job_id"])
    assert job.listing_id == senior["id"] and "Jetpack Compose" in job.raw_text

    # 6. Open its application link: recorded, but the card is NOT Applied.
    link = _ok(client.post(f"{API}/listings/{senior['id']}/apply-link"))
    assert link["kind"] == "apply" and link["url"].startswith("https://www.arbeitnow.com/")
    assert "does not mark the application as sent" in link["note"]
    actions = link["listing"]["actions"]
    assert actions["apply_link_opened_at"] and actions["applied_confirmed_at"] is None
    assert actions["board_status"] == "saved"
    _ok(client.post(f"{API}/listings/{senior['id']}/open"))
    job = _job(saved["job_id"])
    assert job.status == "saved" and job.applied_at is None and _events(job.id) == []

    # 7. Only the confirmation moves it.
    applied = _ok(client.post(f"{API}/listings/{senior['id']}/confirm-applied"))
    assert applied["moved"] and (applied["from_status"], applied["to_status"]) == (
        "saved",
        "applied",
    )
    assert applied["listing"]["actions"]["board_status"] == "applied"
    assert _job(saved["job_id"]).status == "applied"
    (event,) = _events(saved["job_id"])
    assert (event.source, event.from_status, event.to_status) == ("discovery", "saved", "applied")
    assert _ok(client.get(f"{API}/listings", params={"saved": True}))["total"] == 1


# ---------------------------------------------------------------- per-user isolation


def test_one_users_discovery_data_is_invisible_to_another(client) -> None:
    alice = _sign_up(client, "alice@example.com")
    _ok(client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "nordlicht"}), 201)
    _ok(client.put(f"{API}/sources/xing/alerts", json={"enabled": True}))
    _ok(client.post(f"{API}/alerts/import-fixtures", json={"portals": ["xing"]}))
    run = _search(client, _example(client))
    listing_id = run["result"]["results"][0]["listing"]["id"]
    search_id = run["result"]["search_id"]
    saved = _ok(client.post(f"{API}/listings/{listing_id}/save"))

    _sign_up(client, "bob@example.com")

    assert _ok(client.get(f"{API}/listings"))["total"] == 0
    assert _ok(client.get(f"{API}/searches")) == []
    sources = {s["id"]: s for s in _ok(client.get(f"{API}/sources"))["sources"]}
    assert "greenhouse:nordlicht" not in sources and sources["xing"]["alerts_opt_in"] is False
    assert sources["arbeitnow"]["last_success_at"] is None
    for method, path, body in (
        ("get", f"listings/{listing_id}", None),
        ("delete", f"listings/{listing_id}", None),
        ("post", f"listings/{listing_id}/open", None),
        ("post", f"listings/{listing_id}/apply-link", None),
        ("post", f"listings/{listing_id}/save", None),
        ("post", f"listings/{listing_id}/confirm-applied", None),
        ("post", f"listings/{listing_id}/ungroup", None),
        ("post", f"listings/{listing_id}/group", {"with_listing_id": listing_id + 1}),
        ("get", f"searches/{search_id}", None),
        ("delete", f"searches/{search_id}", None),
        ("patch", "sources/greenhouse/boards/nordlicht", {"enabled": False}),
        ("delete", "sources/greenhouse/boards/nordlicht", None),
    ):
        response = client.request(method.upper(), f"{API}/{path}", json=body)
        assert _error(response, 404)["code"] == "not_found", (method, path)
    assert _error(client.get(f"/api/v1/runs/{run['id']}"), 404)["code"] == "not_found"
    # Bob's own search stores his own rows; his fixture import needs his own opt-in.
    own = _search(client, _example(client))["result"]
    assert own["search_id"] != search_id
    assert own["results"][0]["listing"]["id"] != listing_id
    assert own["results"][0]["listing"]["actions"]["saved_job_id"] is None
    refused = _ok(client.post(f"{API}/alerts/import-fixtures", json={"portals": ["xing"]}))
    assert [r["status"] for r in refused["results"]] == ["opt_in_required"] * 2

    _act_as(client, alice)

    mine = _ok(client.get(f"{API}/listings/{listing_id}"))
    assert mine["actions"]["saved_job_id"] == saved["job_id"]
    assert mine["actions"]["board_status"] == "saved"  # nothing Bob tried changed it
    assert _job(saved["job_id"]).status == "saved" and _events(saved["job_id"]) == []
    assert _ok(client.get(f"{API}/searches/{search_id}"))["total"] == run["result"]["total"]
    with repo.session_scope() as session:
        owners = {row.user_id for row in session.exec(select(JobListing)).all()}
    assert len(owners) == 2


def test_discovery_needs_a_session_and_the_csrf_header(client) -> None:
    assert _error(client.get(f"{API}/sources"), 401)["code"] == "not_authenticated"
    assert client.post(f"{API}/searches", json={"criteria": {}}).status_code == 401
    assert client.post(f"{API}/listings/1/confirm-applied").status_code == 401

    _sign_up(client, "owner@example.com")
    response = client.post(f"{API}/listings/1/save", headers={"X-Requested-With": ""})

    assert _error(response, 403)["code"] == "csrf_rejected"


# ---------------------------------------------------------------- failing sources

SENIOR_AD = ad("Senior Android Engineer", "Acme GmbH", "Berlin", tags=["Kotlin"])
SENIOR_POST = post(1, "Senior Android Engineer", "Berlin, Germany")


def test_one_source_failing_gives_partial_results_and_a_per_source_error(live_client) -> None:
    client, jobs, boards, _clock = live_client
    _sign_up(client, "owner@example.com")
    boards.default = board_answer([SENIOR_POST])
    _ok(client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "nordlicht"}), 201)
    jobs.default = httpx.Response(503)

    found = _search(client, _example(client))["result"]

    assert found["partial"] is True and found["data_origin"] == "live"
    assert [r["listing"]["company"] for r in found["results"]] == ["Nordlicht Mobility"]
    assert found["results"][0]["listing"]["data_origin"] == "live"
    failed, fine, _saved = found["sources"]
    assert (failed["source_id"], failed["status"]) == ("arbeitnow", "failed")
    assert failed["error"] == {
        "code": "provider_unavailable",
        "message": "Arbeitnow isn't reachable right now. Please try again later.",
        "retryable": True,
        "retry_at": None,
    }
    assert (fine["source_id"], fine["status"], fine["error"]) == (
        "greenhouse:nordlicht",
        "ok",
        None,
    )
    assert fine["last_success_at"] is not None and failed["last_success_at"] is None
    assert len(jobs.requests) == 3  # bounded attempts, then the other source's results


def test_a_rate_limited_source_is_retried_within_bounds_then_a_typed_error(live_client) -> None:
    client, jobs, _boards, clock = live_client
    _sign_up(client, "owner@example.com")
    jobs.default = rate_limited("2")

    run = _search(client, _example(client))

    assert len(jobs.requests) == 3 and clock.sleeps == [2.0, 2.0]  # no real sleep
    source = run["result"]["sources"][0]
    assert source["status"] == "rate_limited" and run["result"]["partial"] is True
    assert source["error"]["code"] == "provider_rate_limited" and source["error"]["retryable"]
    assert source["error"]["retry_at"] == source["backoff_until"] is not None
    assert "rate limiting" in source["error"]["message"] and run["result"]["total"] == 0
    setup = _ok(client.get(f"{API}/sources"))["sources"][0]
    assert setup["backoff_until"] is not None and "rate limiting" in setup["last_error"]

    _search(client, _example(client))  # inside the back-off: no further request

    assert len(jobs.requests) == 3


def test_live_results_are_labelled_live_and_fixtures_cannot_be_imported(live_client) -> None:
    client, jobs, _boards, _clock = live_client
    _sign_up(client, "owner@example.com")
    jobs.default = page([SENIOR_AD])

    setup = _ok(client.get(f"{API}/sources"))
    found = _search(client, _example(client))["result"]
    refused = client.post(f"{API}/alerts/import-fixtures", json={})

    assert setup["offline_mode"] is False and setup["greenhouse"]["fixture_boards"] == []
    assert found["data_origin"] == "live" and found["sources"][0]["data_origin"] == "live"
    assert found["results"][0]["listing"]["data_origin"] == "live"
    assert _error(refused, 409)["code"] == "fixtures_only_offline"


def test_a_board_that_does_not_exist_or_cannot_be_named_is_refused(live_client) -> None:
    client, _jobs, boards, _clock = live_client
    _sign_up(client, "owner@example.com")
    boards.default = httpx.Response(404)

    unknown = client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "nope"})
    invalid = client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "a/../b"})

    assert _error(unknown, 422)["code"] == "board_not_found"
    error = _error(invalid, 422)
    assert error["code"] == "invalid_input" and "board_token" in error["fields"]
    assert len(boards.requests) == 1  # the invalid name never reached Greenhouse
    assert str(boards.requests[0].url).startswith("https://boards-api.greenhouse.io/v1/boards/nope")


# ---------------------------------------------------------------- the rest of the surface


def test_searches_are_paged_listed_and_started_once_per_click(client) -> None:
    _sign_up(client, "owner@example.com")
    criteria = _example(client)
    key = {"Idempotency-Key": "click-1"}

    first = _ok(
        client.post(f"{API}/searches", json={"criteria": criteria, "page_size": 3}, headers=key),
        202,
    )
    repeat = _ok(client.post(f"{API}/searches", json={"criteria": criteria}, headers=key), 202)
    search_id = first["result"]["search_id"]
    second_page = _ok(client.get(f"{API}/searches/{search_id}", params={"page": 2, "page_size": 3}))

    assert repeat["id"] == first["id"] and repeat["deduplicated"] is True
    assert (first["result"]["total"], first["result"]["pages"]) == (7, 3)
    assert len(first["result"]["results"]) == 3 and second_page["page"] == 2
    assert not {r["listing"]["id"] for r in first["result"]["results"]} & {
        r["listing"]["id"] for r in second_page["results"]
    }
    (summary,) = _ok(client.get(f"{API}/searches"))
    assert summary["id"] == search_id and summary["run_count"] == 1
    assert summary["criteria"] == criteria
    assert client.delete(f"{API}/searches/{search_id}").status_code == 204
    assert _ok(client.get(f"{API}/searches")) == []
    assert _error(client.get(f"{API}/searches/{search_id}"), 404)["code"] == "not_found"


def test_portal_links_are_navigation_for_the_user_not_results(client) -> None:
    _sign_up(client, "owner@example.com")

    links = _ok(client.post(f"{API}/portal-links", json={"criteria": _example(client)}))

    assert [(link["portal"], link["url"]) for link in links] == [
        (
            "linkedin",
            "https://www.linkedin.com/jobs/search/?keywords=Senior+Android+Engineer&location=Berlin",
        ),
        ("stepstone", "https://www.stepstone.de/jobs/senior-android-engineer/in-berlin"),
        (
            "xing",
            "https://www.xing.com/jobs/search?keywords=Senior+Android+Engineer&location=Berlin",
        ),
    ]
    assert all("not imported" in link["note"] for link in links)
    assert _ok(client.get(f"{API}/listings"))["total"] == 0  # a link alone creates nothing
    hostile = {"criteria": {"role": "Android&location=x#frag /../ <script>"}}
    urls = [link["url"] for link in _ok(client.post(f"{API}/portal-links", json=hostile))]
    assert all("<" not in url and " " not in url and "#" not in url for url in urls)
    assert urls[0].startswith("https://www.linkedin.com/jobs/search/?keywords=Android%26location")


def test_manual_entry_filters_and_deleting_a_listing(client) -> None:
    _sign_up(client, "owner@example.com")
    entry = {
        "title": "Senior Android Engineer",
        "company": "Handwerk Digital eG",
        "url": "https://jobs.handwerk-digital.example/role/7?utm_campaign=x",
        "location": "Berlin",
        "description": "Kotlin and <b>Jetpack Compose</b>.",
    }

    created = _ok(client.post(f"{API}/listings/manual", json=entry), 201)
    invalid = client.post(
        f"{API}/listings/manual",
        json={"title": "", "company": "x", "url": "http://localhost/admin"},
    )

    listing = created["listing"]
    assert created["created"] and listing["source_kind"] == "manual_entry"
    assert listing["original_url"] == "https://jobs.handwerk-digital.example/role/7"
    assert listing["not_provided"] == ["language", "posted_at", "remote", "apply_url"]
    assert set(_error(invalid, 422)["fields"]) == {"title", "company", "url"}
    _search(client, _example(client))

    def total(**params) -> int:
        return _ok(client.get(f"{API}/listings", params=params))["total"]

    assert total() == 8 and total(source_kind="manual_entry") == 1
    assert total(source_kind="live_search") == 7 and total(provider="arbeitnow") == 7
    assert total(data_origin="fixture") == 7 and total(data_origin="live") == 1
    assert total(q="handwerk senior") == 1 and total(saved=True) == 0
    assert total(page_size=3) == 8
    assert client.get(f"{API}/listings", params={"source_kind": "scraped"}).status_code == 422
    assert client.get(f"{API}/listings", params={"page_size": 500}).status_code == 422

    assert client.delete(f"{API}/listings/{listing['id']}").status_code == 204
    assert _error(client.get(f"{API}/listings/{listing['id']}"), 404)["code"] == "not_found"


def test_errors_use_the_common_shape(client) -> None:
    _sign_up(client, "owner@example.com")
    found = _search(client, _example(client))["result"]
    hostile = next(r["listing"] for r in found["results"] if r["listing"]["link_status"] != "ok")

    no_link = client.post(f"{API}/listings/{hostile['id']}/open")
    bad_portal = client.put(f"{API}/sources/monster/alerts", json={"enabled": True})
    bad_criteria = client.post(f"{API}/searches", json={"criteria": {"language": "klingon"}})
    missing = client.post(f"{API}/listings/99999/save")
    unknown_board = client.post(f"{API}/sources/greenhouse/boards", json={"board_token": "gitlab"})

    error = _error(no_link, 409)
    assert (error["code"], error["retryable"]) == ("link_not_available", False)
    assert "no link that could be verified" in error["message"]
    assert _error(bad_portal, 422)["code"] == "invalid_input"
    assert "criteria.language" in " ".join(_error(bad_criteria, 422)["fields"])
    assert _error(missing, 404)["code"] == "not_found"
    assert _error(unknown_board, 422)["code"] == "board_not_found"  # offline: fixtures only


def test_the_openapi_schema_is_typed_for_the_generated_web_client(client) -> None:
    schema = client.get("/api/v1/openapi.json").json()
    operations = {
        (method.upper(), path.removeprefix("/api/v1/discovery")): operation
        for path, methods in schema["paths"].items()
        if path.startswith("/api/v1/discovery")
        for method, operation in methods.items()
    }

    # P4: PATCH /searches/{id}, GET /listings/{id}/skills-check. P9: PATCH /sources/adzuna,
    # GET /searches/{id}/summary, PUT /searches/{id}/daily, POST /searches/{id}/run-now,
    # POST /searches/{id}/viewed, GET and PUT /timezone. (PATCH /sources/arbeitsagentur was
    # removed with the Jobsuche source.)
    assert len(operations) == 32
    for (method, path), operation in operations.items():
        assert operation["tags"] == ["discovery"]
        success = next(code for code in operation["responses"] if code.startswith("2"))
        if success == "204":
            continue
        body = operation["responses"][success]["content"]["application/json"]["schema"]
        typed = "$ref" in body or "$ref" in body.get("items", {})
        assert typed, f"{method} {path} has no typed response model"
        if method in ("POST", "PUT", "PATCH") and "requestBody" in operation:
            request = operation["requestBody"]["content"]["application/json"]["schema"]
            assert "$ref" in request, f"{method} {path} has no typed request model"
    models = schema["components"]["schemas"]
    assert models["ListingOut"]["properties"]["source_kind"]["enum"] == [
        "live_search",
        "imported_alert",
        "manual_entry",
    ]
    assert models["ListingOut"]["properties"]["data_origin"]["enum"] == ["live", "fixture"]
    assert models["SearchPageOut"]["properties"]["data_origin"]["enum"] == [
        "live",
        "fixture",
        "mixed",
        "none",
    ]
    assert "error" in models["SourceStatusOut"]["properties"]
    assert set(models["SourceOut"]["properties"]["access"]["enum"]) == {
        "open_api",
        "free_key_api",
        "public_company_feed",
        "partner_credentials_required",
        "no_public_api",
    }
