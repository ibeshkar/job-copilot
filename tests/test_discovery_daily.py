# What: tests for daily saved-search runs (P9): the schedule in the user's timezone, the lease
#       that lets exactly one of two workers run a due search, restarts, "New" counted once per
#       cross-posting group across sources, one notification per run, the API, and the two
#       promises: providers receive only the search's criteria, and no model is called.
# Why: a daily run happens while nobody watches, so each guarantee needs its own test. Time
#      is a fake clock (app/discovery/clock.py); providers are scripted; no network.

import json
import threading
import time
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.agent import llm
from app.db import repo
from app.db.models import User
from app.discovery import alerts, daily, scheduler, service
from app.discovery.alerts import AlertEmail
from app.discovery.matching import SearchCriteria
from app.discovery.models import JobListing, SearchRecord
from app.identity import UserContext, use_user
from app.services import notifications, overview
from app.utils.deadline import Deadline
from app.utils.errors import InvalidInputError, NotFoundError
from tests.api_helpers import HEADERS, PASSWORD
from tests.conftest import clear_app_caches
from tests.discovery_fakes import (
    FakeClock,
    FakeProvider,
    ad,
    adzuna_adapter,
    adzuna_job,
    adzuna_page,
    arbeitnow_adapter,
    arbeitsagentur_adapter,
    jobsuche_job,
    jobsuche_page,
    page,
)

ALICE = UserContext(id=41, namespace="ualice")
BOB = UserContext(id=42, namespace="ubob")
ALICE_EMAIL = "alice.private@example.com"
SENIOR = SearchCriteria(role="Senior Android Engineer")
DAY = 24 * 3600


class Env:
    def __init__(self, clock, feed, search, jobsuche) -> None:
        self.clock, self.feed, self.search, self.jobsuche = clock, feed, search, jobsuche

    def at(self, when: datetime) -> None:
        """Move the fake clock forward to `when` (UTC)."""
        self.clock.advance((when - self.clock.now()).total_seconds())

    @property
    def requests(self) -> list[httpx.Request]:
        return [*self.feed.requests, *self.search.requests, *self.jobsuche.requests]


@pytest.fixture
def env(app_db, monkeypatch):
    """Live mode on scripted providers, a fake clock at 2026-12-01 12:00 UTC (13:00 in
    Berlin), Adzuna configured, no jitter, two accounts."""
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    monkeypatch.setenv("ADZUNA_APP_ID", "fixture-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "fixture-key-not-real")
    monkeypatch.setenv("DISCOVERY_DAILY_JITTER_MINUTES", "0")
    monkeypatch.setenv("DISCOVERY_SCHEDULER_ENABLED", "false")
    clear_app_caches()
    clock = FakeClock()
    feed, search, jobsuche = FakeProvider(page([])), FakeProvider(adzuna_page([])), FakeProvider()
    jobsuche.default = jobsuche_page([])
    adapters = (
        arbeitnow_adapter(feed, clock),
        adzuna_adapter(search, clock, cache_seconds=0),
        arbeitsagentur_adapter(jobsuche, clock, cache_seconds=0),
    )
    adapters[0].cache_seconds = 0
    monkeypatch.setattr(service, "_arbeitnow", lambda: adapters[0])
    monkeypatch.setattr(service, "_adzuna", lambda: adapters[1])
    monkeypatch.setattr(service, "_arbeitsagentur", lambda: adapters[2])
    monkeypatch.setattr(service, "Deadline", lambda seconds: Deadline(seconds, clock.monotonic))
    monkeypatch.setattr(service.clock, "_now", clock.now)
    with repo.session_scope() as session:
        session.add(User(id=ALICE.id, email=ALICE_EMAIL, namespace=ALICE.namespace,
                         display_name="Alice Private"))  # fmt: skip
        session.add(User(id=BOB.id, email="bob@example.com", namespace=BOB.namespace))
    with use_user(ALICE):
        yield Env(clock, feed, search, jobsuche)


def daily_search(criteria: SearchCriteria = SENIOR, at: str = "07:00") -> int:
    """A saved search with "Check daily" on, run once by hand first (as the UI does)."""
    search_id = service.run_search(criteria).search_id
    service.update_search(search_id, pinned=True, name="Android in Berlin")
    daily.set_daily(search_id, enabled=True, daily_time=at)
    return search_id


def record(search_id: int) -> SearchRecord:
    with repo.session_scope() as session:
        row = session.get(SearchRecord, search_id)
        session.expunge(row)
        return row


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# ---------------------------------------------------------------- the schedule


def test_a_daily_search_runs_at_local_time_once_and_again_after_a_restart(env) -> None:
    search_id = daily_search(at="07:00")
    # 13:00 in Berlin now, so the first run is tomorrow at 07:00 Berlin = 06:00 UTC.
    assert daily.aware(record(search_id).next_run_at) == utc("2026-12-02T06:00:00")

    env.at(utc("2026-12-02T05:59:00"))
    assert scheduler.run_due_once("worker-a") == 0
    env.at(utc("2026-12-02T06:00:30"))
    # A "restart": the scheduler keeps nothing in memory; the schedule is in the database.
    clear_app_caches()
    assert scheduler.run_due_once("worker-after-restart") == 1
    assert scheduler.run_due_once("worker-after-restart") == 0  # once a day
    env.clock.advance(3600)
    assert scheduler.run_due_once("worker-b") == 0

    row = record(search_id)
    assert daily.aware(row.next_run_at) == utc("2026-12-03T06:00:00")
    assert row.last_scheduled_on == "2026-12-02" and row.lease_owner is None
    assert [(r.trigger, r.status) for r in daily.run_log(row)] == [("daily", "ok")]


def test_two_workers_never_run_the_same_search_twice(env) -> None:
    search_id = daily_search()
    env.at(utc("2026-12-02T06:01:00"))
    started = len(env.feed.requests)

    def slow(_request: httpx.Request) -> httpx.Response:
        time.sleep(0.2)  # real time: the other worker arrives while this run holds the lease
        return httpx.Response(200, json={"data": [], "links": {"next": None}})

    env.feed.default = slow
    barrier = threading.Barrier(2)
    done: dict[str, int] = {}

    def worker(name: str) -> None:
        with use_user(ALICE):
            barrier.wait()
            done[name] = scheduler.run_due_once(name)

    threads = [threading.Thread(target=worker, args=(n,)) for n in ("worker-a", "worker-b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert sorted(done.values()) == [0, 1]
    assert len(daily.run_log(record(search_id))) == 1
    assert len(env.feed.requests) - started == 1  # the providers were asked once


def test_a_worker_that_finds_the_lease_taken_skips_the_search(env) -> None:
    search_id = daily_search()
    env.at(utc("2026-12-02T06:01:00"))
    assert daily._take_lease(search_id, "worker-a", "daily", env.clock.now())  # noqa: SLF001

    assert daily.run_saved_search(search_id, trigger="daily", owner="worker-b") is None
    assert daily.run_saved_search(search_id, trigger="run_now", owner="worker-c") is None
    # A crashed worker's lease ends by itself.
    env.clock.advance(daily.LEASE.total_seconds() + 1)
    assert daily.run_saved_search(search_id, trigger="daily", owner="worker-b") is not None


def test_runs_missed_while_the_server_was_down_happen_once(env) -> None:
    search_id = daily_search()
    env.at(utc("2026-12-04T10:00:00"))  # three scheduled times passed while it was down

    assert scheduler.run_due_once() == 1
    assert scheduler.run_due_once() == 0
    assert daily.aware(record(search_id).next_run_at) == utc("2026-12-05T06:00:00")


def test_the_time_follows_the_users_timezone(env) -> None:
    search_id = daily_search(at="07:30")
    assert daily.get_timezone() == "Europe/Berlin"  # the default

    assert daily.set_timezone("Pacific/Auckland", only_if_unset=True) == "Pacific/Auckland"
    # 2026-12-02 01:00 in Auckland (UTC+13): 07:30 is still ahead today.
    assert daily.aware(record(search_id).next_run_at) == utc("2026-12-01T18:30:00")
    # The browser's zone at a later sign-in never replaces the one in use.
    assert daily.set_timezone("Europe/Berlin", only_if_unset=True) == "Pacific/Auckland"
    with pytest.raises(InvalidInputError):
        daily.set_timezone("Mars/Olympus")
    with pytest.raises(InvalidInputError):
        daily.set_timezone("+02:00")


def test_the_jitter_is_a_few_minutes_and_the_same_all_day(env, monkeypatch) -> None:
    monkeypatch.setenv("DISCOVERY_DAILY_JITTER_MINUTES", "10")
    clear_app_caches()
    search_id = daily_search()
    planned = daily.aware(record(search_id).next_run_at)

    assert utc("2026-12-02T06:00:00") <= planned <= utc("2026-12-02T06:10:00")
    assert daily.next_run(record(search_id), "Europe/Berlin", env.clock.now()) == planned


def test_only_saved_searches_run_daily_and_at_most_five(env) -> None:
    unsaved = service.run_search(SearchCriteria(role="Unsaved")).search_id
    with pytest.raises(InvalidInputError, match="Save the search first"):
        daily.set_daily(unsaved, enabled=True)
    with pytest.raises(InvalidInputError):
        daily.set_daily(unsaved, enabled=False, daily_time="7 am")

    ids = [daily_search(SearchCriteria(role=f"Role {n}")) for n in range(5)]
    sixth = service.run_search(SearchCriteria(role="Role 6")).search_id
    service.update_search(sixth, pinned=True)
    with pytest.raises(InvalidInputError, match="At most 5"):
        daily.set_daily(sixth, enabled=True)

    service.update_search(ids[0], pinned=False)  # unsaving stops the daily run
    assert record(ids[0]).daily_enabled is False and record(ids[0]).next_run_at is None
    daily.set_daily(sixth, enabled=True)
    with use_user(BOB), pytest.raises(NotFoundError):
        daily.set_daily(sixth, enabled=False)


# ---------------------------------------------------------------- new jobs


def _linkedin_alert(message_id: str, received: datetime) -> AlertEmail:
    card = (
        '<table><tr><td><a href="https://www.linkedin.com/comm/jobs/view/9900000001/">'
        "Senior Android Engineer</a><p>Nordlicht Mobility</p><p>Berlin, Germany</p></td></tr>"
        "</table>"
    )
    return AlertEmail(message_id, "jobalerts-noreply@linkedin.com", "1 new job", received,
                      f"<html><body>{card}</body></html>", "")  # fmt: skip


def test_the_same_job_from_three_sources_is_new_once(env) -> None:
    service.set_source_enabled("arbeitsagentur", True)
    service.set_alert_opt_in("linkedin", True)
    env.feed.default = page([ad("Senior Android Engineer", "Brückenbau Systems GmbH")])
    search_id = daily_search()  # the first run: one job, already seen by the user

    # Overnight the same role appears on Adzuna, at the Bundesagentur and in a LinkedIn alert,
    # plus the same title at the same company in another city (a different role).
    env.at(utc("2026-12-02T05:00:00"))
    alerts.import_alert("linkedin", _linkedin_alert("m-1", env.clock.now()))
    env.search.default = adzuna_page(
        [adzuna_job(1, "Senior Android Engineer (m/w/d)", "Nordlicht Mobility GmbH")]
    )
    env.jobsuche.default = jobsuche_page(
        [
            jobsuche_job("10001-1000000001-S", "Senior Android Engineer (m/w/d)",
                         "Nordlicht Mobility GmbH", "Berlin"),
            jobsuche_job("10001-1000000002-S", "Senior Android Engineer (m/w/d)",
                         "Nordlicht Mobility GmbH", "Hamburg"),
        ]
    )  # fmt: skip
    env.at(utc("2026-12-02T06:00:00"))
    assert scheduler.run_due_once() == 1

    row = record(search_id)
    assert row.last_new_count == 2  # Berlin (three sources, one card) and Hamburg
    with repo.session_scope() as session:
        listings = session.exec(select(JobListing)).all()
        groups = {}
        for listing in listings:
            groups.setdefault(listing.group_id, set()).add((listing.provider, listing.location))
    berlin = next(g for g in groups.values() if ("linkedin", "Berlin, Germany") in g)
    assert {provider for provider, _ in berlin} == {"linkedin", "adzuna", "arbeitsagentur"}
    hamburg = next(g for g in groups.values() if ("arbeitsagentur", "Hamburg") in g)
    assert hamburg == {("arbeitsagentur", "Hamburg")}

    # The "New" filter and badges: new since the user last opened the search.
    page_out = service.search_page(search_id, new_only=True)
    assert page_out.new_count == 2 and page_out.total == 2
    assert all(r.is_new for r in page_out.results)
    everything = service.search_page(search_id)
    assert [r.is_new for r in everything.results].count(False) == 1
    daily.mark_viewed(search_id)
    assert service.search_page(search_id).new_count == 0


def test_a_job_on_the_board_is_not_counted_as_new(env) -> None:
    search_id = daily_search()
    env.search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer", "Acme GmbH")])
    env.at(utc("2026-12-02T06:00:00"))
    scheduler.run_due_once()
    (result,) = service.search_page(search_id).results
    service.save_to_board(result.listing.id)

    assert service.search_page(search_id).new_count == 0
    assert record(search_id).last_new_count == 1  # the run did find it


# ---------------------------------------------------------------- notifications and overview


def _news() -> list:
    return [n for n in notifications.feed(50).items if n.kind == "saved_search_new"]


def test_one_notification_per_run_with_news_and_none_without(env) -> None:
    search_id = daily_search()
    env.search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer", "Acme GmbH")])
    env.at(utc("2026-12-02T06:00:00"))
    scheduler.run_due_once()
    env.at(utc("2026-12-03T06:00:00"))
    scheduler.run_due_once()  # the same job again: nothing new, no notification
    env.search.default = adzuna_page(
        [
            adzuna_job(2, "Senior Android Engineer", "Kranich GmbH"),
            adzuna_job(3, "Senior Android Engineer", "Wolke AG"),
        ]
    )
    env.at(utc("2026-12-04T06:00:00"))
    scheduler.run_due_once()

    news = _news()
    assert [(n.title, n.new_count, n.search_id) for n in news] == [
        ("Android in Berlin", 2, search_id),
        ("Android in Berlin", 1, search_id),
    ]
    assert [len(daily.run_log(record(search_id)))] == [3]
    # The same runs are the same notifications after a restart.
    ids = [n.id for n in news]
    clear_app_caches()
    assert [n.id for n in _news()] == ids
    # "Run now" shows its result on the page; it is not a notification.
    env.search.default = adzuna_page([adzuna_job(4, "Senior Android Engineer", "Neu GmbH")])
    daily.run_saved_search(search_id, trigger="run_now")
    assert [n.id for n in _news()] == ids
    with use_user(BOB):
        assert _news() == []


def test_new_jobs_today_on_the_overview(env) -> None:
    search_id = daily_search()
    env.search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer", "Acme GmbH")])
    env.at(utc("2026-12-02T06:00:00"))
    scheduler.run_due_once()

    counts = overview.counts(now=env.clock.now())
    assert (counts.new_jobs_today, counts.new_jobs_search_id) == (1, search_id)
    env.at(utc("2026-12-02T23:30:00"))  # past midnight in Berlin: another day
    assert overview.counts(now=env.clock.now()).new_jobs_today == 0


# ---------------------------------------------------------------- what leaves the server


def test_providers_receive_only_the_saved_search_criteria(env) -> None:
    service.set_source_enabled("arbeitsagentur", True)
    criteria = SearchCriteria(
        role="Senior Android Engineer",
        keywords_all=["Kotlin"],
        keywords_any=["Compose"],
        locations=["Berlin"],
        posted_within_days=14,
        language="en",
        seniority="senior",
    )
    daily_search(criteria)
    env.at(utc("2026-12-02T06:00:00"))
    before = len(env.requests)
    scheduler.run_due_once()
    sent = env.requests

    assert len(sent) > before
    allowed = {
        # Arbeitnow: only its visa flag and page (no search words at all).
        "visa_sponsorship", "page",
        # Adzuna: its key and the criteria.
        "app_id", "app_key", "results_per_page", "sort_by", "content-type", "what", "what_or",
        "where", "distance", "max_days_old",
        # Jobsuche: the criteria.
        "angebotsart", "size", "was", "wo", "umkreis", "veroeffentlichtseit",
    }  # fmt: skip
    words = {"Senior", "Android", "Engineer", "Kotlin", "Compose", "Berlin"}
    for request in sent:
        params = dict(parse_qsl(urlsplit(str(request.url)).query))
        assert set(params) <= allowed, request.url
        for name in ("what", "what_or", "where", "was", "wo"):
            if name in params:
                assert set(params[name].split()) <= words, (name, params[name])
        text = str(request.url) + json.dumps(dict(request.headers))
        for private in (ALICE_EMAIL, "Alice", ALICE.namespace, "cookie", "authorization"):
            assert private.lower() not in text.lower()
        assert request.method == "GET" and not request.content


def test_daily_runs_and_their_pages_call_no_model(env, monkeypatch) -> None:
    def refuse(*_args, **_kwargs):
        raise AssertionError("a model was called")

    for name in ("_send", "build_chat_model", "build_embeddings", "get_llm", "get_embeddings"):
        monkeypatch.setattr(llm, name, refuse)
    search_id = daily_search()
    env.search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer", "Acme GmbH")])
    env.at(utc("2026-12-02T06:00:00"))

    assert scheduler.run_due_once() == 1
    daily.run_saved_search(search_id, trigger="run_now")
    service.search_page(search_id, new_only=True)
    service.list_searches()
    notifications.feed(20)
    overview.counts(now=env.clock.now())


# ---------------------------------------------------------------- the API


@pytest.fixture
def api(env, monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")
    clear_app_caches()
    from app.api.main import create_app

    with TestClient(create_app(), headers=HEADERS) as client:
        yield client, env


def _register(client: TestClient, email: str) -> None:
    client.cookies.clear()
    answer = client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert answer.status_code == 201, answer.text


def test_the_api_switches_runs_and_marks_a_saved_search_per_user(api) -> None:
    client, env = api
    base = "/api/v1/discovery"
    _register(client, "owner@example.com")
    zone = client.put(f"{base}/timezone", json={"timezone": "Europe/Vienna", "only_if_unset": True})
    assert zone.json() == {"timezone": "Europe/Vienna", "default": "Europe/Berlin"}

    started = client.post(f"{base}/searches", json={"criteria": {"role": "Android"}}).json()
    search_id = started["result"]["search_id"]
    refused = client.put(f"{base}/searches/{search_id}/daily", json={"enabled": True})
    assert refused.status_code == 422
    client.patch(f"{base}/searches/{search_id}", json={"pinned": True})
    bad_time = client.put(
        f"{base}/searches/{search_id}/daily", json={"enabled": True, "daily_time": "25:00"}
    )
    assert bad_time.status_code == 422
    on = client.put(
        f"{base}/searches/{search_id}/daily", json={"enabled": True, "daily_time": "06:45"}
    ).json()
    assert (on["daily_enabled"], on["daily_time"], on["timezone"]) == (
        True,
        "06:45",
        "Europe/Vienna",
    )
    assert on["next_run_at"] and on["daily_limit"] == 5

    env.search.default = adzuna_page([adzuna_job(1, "Android Engineer", "Acme GmbH")])
    env.clock.advance(60)
    ran = client.post(f"{base}/searches/{search_id}/run-now").json()
    assert ran["status"] == "succeeded", ran
    assert ran["result"] == {
        "search_id": search_id,
        "ran": True,
        "new_count": 1,
        "total": 1,
        "status": "ok",
    }
    listed = {s["id"]: s for s in client.get(f"{base}/searches").json()}[search_id]
    assert listed["unseen_count"] == 1 and listed["runs"][0]["trigger"] == "run_now"
    assert {s["source_id"] for s in listed["run_sources"]} >= {"arbeitnow", "adzuna"}
    new_page = client.get(f"{base}/searches/{search_id}", params={"new": "true"}).json()
    assert new_page["new_count"] == 1 and new_page["results"][0]["is_new"] is True
    viewed = client.post(f"{base}/searches/{search_id}/viewed")
    assert viewed.status_code == 200
    assert client.get(f"{base}/searches/{search_id}").json()["new_count"] == 0

    _register(client, "other@example.com")
    for method, path, body in (
        ("put", f"{base}/searches/{search_id}/daily", {"enabled": False}),
        ("post", f"{base}/searches/{search_id}/run-now", None),
        ("post", f"{base}/searches/{search_id}/viewed", None),
        ("get", f"{base}/searches/{search_id}/summary", None),
    ):
        answer = getattr(client, method)(path, **({"json": body} if body else {}))
        assert answer.status_code == 404, (path, answer.text)
    assert client.get(f"{base}/timezone").json()["timezone"] == "Europe/Berlin"


def test_the_scheduler_thread_starts_only_when_switched_on(env, monkeypatch) -> None:
    ticked = threading.Event()
    monkeypatch.setattr(scheduler, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(scheduler, "run_due_once", lambda owner=None: ticked.set() or 0)

    scheduler.start()  # DISCOVERY_SCHEDULER_ENABLED=false in this fixture
    assert not scheduler.is_running()
    monkeypatch.setenv("DISCOVERY_SCHEDULER_ENABLED", "true")
    clear_app_caches()
    scheduler.start()
    try:
        assert ticked.wait(2) and scheduler.is_running()
    finally:
        scheduler.stop()
    assert not scheduler.is_running()
