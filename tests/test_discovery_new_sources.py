# What: tests for the sources P9 added: Adzuna (official API, the server's key, a monthly call
#       budget) and the Bundesagentur's Jobsuche (no official API, off by default, details only
#       for listings the user opens or saves). All offline: mock transport, fake clock.
# Why: each must call only its fixed endpoint with the search's own criteria, map only what
#      the provider states (no predicted salary), stop at its limits, and fail on its own
#      without hiding the other sources.

from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest
from sqlmodel import select

from app.db import repo
from app.discovery import links, service
from app.discovery.adapters import adzuna
from app.discovery.errors import MonthlyLimitReachedError, NotConfiguredError
from app.discovery.matching import SearchCriteria
from app.discovery.models import JobListing, SourceState
from app.identity import UserContext, use_user
from app.utils.deadline import Deadline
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
    rate_limited,
)

ALICE = UserContext(id=31, namespace="ualice")
BOB = UserContext(id=32, namespace="ubob")
ANDROID_BERLIN = SearchCriteria(
    role="Senior Android Engineer", keywords_any=["Kotlin"], locations=["Berlin"]
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def _params(request: httpx.Request) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(str(request.url)).query))


class Budget:
    """A monthly budget for adapter tests: `left` calls, counted."""

    def __init__(self, left: int) -> None:
        self.left, self.taken = left, 0

    def __call__(self) -> bool:
        if self.left <= 0:
            return False
        self.left, self.taken = self.left - 1, self.taken + 1
        return True


# ---------------------------------------------------------------- Adzuna


def test_adzuna_maps_a_result_and_shows_a_salary_only_when_it_is_stated(clock) -> None:
    provider = FakeProvider(
        adzuna_page(
            [
                adzuna_job(
                    1,
                    "Senior Android Engineer (m/w/d)",
                    "Nordlicht Mobility GmbH",
                    salary_min=72000,
                    salary_max=88000,
                    salary_is_predicted="0",
                    contract_time="full_time",
                    category={"label": "IT-Stellen"},
                ),
                adzuna_job(2, "Senior Android Engineer", salary_min=65000, salary_is_predicted="1"),
                adzuna_job(3, "No salary given"),
            ]
        )
    )

    result = adzuna_adapter(provider, clock).fetch(
        ANDROID_BERLIN, clock.deadline(), take_call=Budget(5)
    )

    stated, predicted, none = result.listings
    assert result.status == "ok" and result.data_origin == "live"
    assert (stated.provider, stated.title, stated.company, stated.location) == (
        "adzuna",
        "Senior Android Engineer (m/w/d)",
        "Nordlicht Mobility GmbH",
        "Berlin",
    )
    assert (stated.salary_min, stated.salary_max, stated.salary_currency) == (72000, 88000, "EUR")
    assert stated.canonical_url == "https://www.adzuna.de/land/ad/4800000001?se=x"
    assert stated.posted_at.isoformat() == "2026-11-26T09:00:00+00:00"
    assert "Full time" in stated.tags and "IT-Stellen" in stated.tags
    assert stated.near == "Berlin"  # searched around Berlin: nearby towns still match
    # Adzuna's own estimate is never shown as a salary.
    assert (predicted.salary_min, predicted.salary_max) == (None, None)
    assert (none.salary_min, none.salary_max) == (None, None)


def test_adzuna_keeps_only_https_links_on_its_own_sites_and_plain_text() -> None:
    hostile = adzuna.map_job(
        {
            "id": "9",
            "title": "Engineer <script>alert(1)</script>",
            "description": "<b>Kotlin</b> &amp; Compose",
            "redirect_url": "https://adzuna.de.evil.example/x",
            "created": "not a date",
        }
    )
    assert hostile is not None and "<" not in hostile.title and "<" not in hostile.description
    assert hostile.canonical_url is None and hostile.link_status == "rejected"
    assert hostile.posted_at is None and hostile.company is None
    assert adzuna.map_job({"id": "", "title": "x"}) is None
    assert links.adzuna_link("http://www.adzuna.de/land/ad/1") is None


def test_adzuna_sends_only_the_search_criteria_and_its_key(clock) -> None:
    provider = FakeProvider(adzuna_page([]))
    criteria = SearchCriteria(
        role="Android Engineer",
        keywords_all=["Kotlin"],
        keywords_any=["Compose", "Coroutines"],
        locations=["Berlin"],
        radius_km=20,
        posted_within_days=7,
        language="de",
        work_modes=["hybrid"],
    )

    adzuna_adapter(provider, clock).fetch(criteria, clock.deadline(), take_call=Budget(5))

    (request,) = provider.requests
    assert str(request.url).startswith("https://api.adzuna.com/v1/api/jobs/de/search/1?")
    assert _params(request) == {
        "app_id": "fixture-id",
        "app_key": "fixture-key-not-real",
        "results_per_page": "50",
        "sort_by": "date",
        "content-type": "application/json",
        "what": "Android Engineer Kotlin",
        "what_or": "Compose Coroutines",
        "where": "Berlin",
        "distance": "20",
        "max_days_old": "7",
    }


def test_adzuna_follows_pages_until_a_short_page_and_counts_every_call(clock) -> None:
    full = [adzuna_job(n, f"Android Engineer {n}") for n in range(50)]
    provider = FakeProvider()
    provider.queue = [adzuna_page(full), adzuna_page([adzuna_job(99, "Last one")])]
    budget = Budget(10)

    result = adzuna_adapter(provider, clock, pages=3).fetch(
        ANDROID_BERLIN, clock.deadline(), take_call=budget
    )

    assert [urlsplit(u).path.rsplit("/", 1)[1] for u in provider.urls] == ["1", "2"]
    assert len(result.listings) == 51 and result.pages == 2 and budget.taken == 2


def test_adzuna_without_a_key_says_not_configured_and_asks_nothing(clock) -> None:
    provider = FakeProvider()
    adapter = adzuna_adapter(provider, clock, app_id=None, app_key=None)

    result = adapter.fetch(ANDROID_BERLIN, clock.deadline(), take_call=Budget(5))

    assert provider.requests == [] and not adapter.configured
    assert result.status == "failed" and isinstance(result.error, NotConfiguredError)
    assert result.message.startswith("Not configured")


def test_adzuna_stops_when_the_monthly_budget_is_used_up(clock) -> None:
    provider = FakeProvider(adzuna_page([adzuna_job(1, "Android Engineer")]))
    adapter = adzuna_adapter(provider, clock)

    result = adapter.fetch(ANDROID_BERLIN, clock.deadline(), take_call=Budget(0))

    assert provider.requests == []
    assert result.status == "failed" and isinstance(result.error, MonthlyLimitReachedError)
    assert result.message.startswith("Monthly limit reached")


def test_adzuna_rate_limit_backs_off_and_shows_what_was_cached(clock) -> None:
    provider = FakeProvider(adzuna_page([adzuna_job(1, "Android Engineer")]))
    adapter = adzuna_adapter(provider, clock, cache_seconds=60)
    budget = Budget(10)
    adapter.fetch(ANDROID_BERLIN, clock.deadline(), take_call=budget)
    clock.advance(120)
    provider.default = rate_limited(retry_after="300")

    limited = adapter.fetch(ANDROID_BERLIN, clock.deadline(), take_call=budget)
    clock.advance(10)
    calls = len(provider.requests)
    waiting = adapter.fetch(ANDROID_BERLIN, clock.deadline(), take_call=budget)

    assert limited.status == "stale" and len(limited.listings) == 1
    assert limited.error.code == "provider_rate_limited"
    assert "rate limiting" in limited.message
    assert len(provider.requests) == calls  # inside the back-off nothing is sent
    # One counted call per request: the budget can never be spent without being counted.
    assert waiting.status == "stale" and budget.taken == len(provider.requests) == 2


def test_adzuna_offline_reads_its_fixture_and_counts_no_call(clock) -> None:
    budget = Budget(0)
    result = adzuna_adapter(FakeProvider(), clock, offline=True).fetch(
        ANDROID_BERLIN, clock.deadline(), take_call=budget
    )
    assert result.data_origin == "fixture" and budget.taken == 0
    titles = [listing.title for listing in result.listings]
    assert "Senior Android Engineer (m/w/d)" in titles and "No id: skipped" not in titles
    hostile = next(x for x in result.listings if x.company == "Evil Corp")
    assert hostile.canonical_url is None and "<" not in hostile.title


# ---------------------------------------------------------------- Bundesagentur


def test_jobsuche_maps_a_result_without_text_and_links_to_its_own_page(clock) -> None:
    provider = FakeProvider(
        jobsuche_page(
            [
                jobsuche_job(
                    "10001-1000000001-S",
                    "Senior Android Engineer (m/w/d)",
                    "Nordlicht Mobility GmbH",
                    homeofficemoeglich=True,
                    hauptberuf="Softwareentwickler/in",
                ),
                {"stellenangebotsTitel": "No reference number"},
            ]
        )
    )

    result = arbeitsagentur_adapter(provider, clock).fetch(ANDROID_BERLIN, clock.deadline())

    (listing,) = result.listings
    assert (listing.provider, listing.provider_job_id, listing.location) == (
        "arbeitsagentur",
        "10001-1000000001-S",
        "Berlin",
    )
    assert listing.canonical_url == (
        "https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-1000000001-S"
    )
    assert listing.description == "" and listing.remote == "hybrid"
    assert listing.posted_at.date().isoformat() == "2026-11-26"
    assert listing.language == "de" and listing.near == "Berlin"


def test_jobsuche_sends_only_the_search_criteria_and_its_public_site_key(clock) -> None:
    provider = FakeProvider(jobsuche_page([]))
    criteria = SearchCriteria(
        role="Android Engineer",
        keywords_all=["Kotlin"],
        keywords_any=["Compose"],
        locations=["Berlin", "Hamburg"],
        posted_within_days=200,
        language="en",
    )

    arbeitsagentur_adapter(provider, clock).fetch(criteria, clock.deadline())

    (request,) = provider.requests
    assert str(request.url).startswith(
        "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs?"
    )
    assert request.headers["X-API-Key"] == "jobboerse-jobsuche"
    assert _params(request) == {
        "angebotsart": "1",
        "page": "1",
        "size": "50",
        "was": "Android Engineer Kotlin",
        "wo": "Berlin",
        "umkreis": "25",
        "veroeffentlichtseit": "100",  # the service's maximum
    }


def test_jobsuche_pages_slowly_and_stops_at_the_total(clock) -> None:
    provider = FakeProvider()
    first = [jobsuche_job(f"10001-10000000{n:02d}-S", f"Engineer {n}") for n in range(50)]
    provider.queue = [jobsuche_page(first, total=60), jobsuche_page(first[:10], total=60)]

    result = arbeitsagentur_adapter(provider, clock, pages=3).fetch(
        ANDROID_BERLIN, clock.deadline()
    )

    assert [_params(r)["page"] for r in provider.requests] == ["1", "2"]
    assert result.pages == 2
    assert clock.sleeps == [1.0]  # the second request waited: at most one a second


def test_jobsuche_failure_and_rate_limit_are_typed_and_back_off(clock) -> None:
    provider = FakeProvider(rate_limited(retry_after="120"))
    adapter = arbeitsagentur_adapter(provider, clock)

    limited = adapter.fetch(ANDROID_BERLIN, clock.deadline())
    sent = len(provider.requests)
    again = adapter.fetch(ANDROID_BERLIN, clock.deadline())

    assert limited.status == "rate_limited" and limited.error.code == "provider_rate_limited"
    assert again.status == "rate_limited" and len(provider.requests) == sent

    down = arbeitsagentur_adapter(FakeProvider(httpx.Response(403)), clock)
    failed = down.fetch(ANDROID_BERLIN, clock.deadline())
    assert failed.status == "failed" and failed.listings == []
    assert failed.error.code == "provider_unavailable"


def test_jobsuche_details_are_one_request_for_one_listing(clock) -> None:
    provider = FakeProvider(
        httpx.Response(
            200, json={"stellenangebotsBeschreibung": "Du entwickelst <b>Android</b>-Apps."}
        )
    )
    text = arbeitsagentur_adapter(provider, clock).details("10001-1000000001-S", clock.deadline())

    (request,) = provider.requests
    assert request.url.path.endswith("/pc/v4/jobdetails/MTAwMDEtMTAwMDAwMDAwMS1T")
    assert text == "Du entwickelst Android-Apps."


# ---------------------------------------------------------------- in a search


@pytest.fixture
def live(app_db, monkeypatch):
    """Live mode on scripted providers: (arbeitnow, adzuna, jobsuche, clock)."""
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    monkeypatch.setenv("ADZUNA_APP_ID", "fixture-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "fixture-key-not-real")
    monkeypatch.setenv("ADZUNA_MONTHLY_CALLS", "3")
    clear_app_caches()
    clock = FakeClock()
    feed, search, jobsuche = FakeProvider(), FakeProvider(), FakeProvider()
    adapters = (
        arbeitnow_adapter(feed, clock),
        adzuna_adapter(search, clock),
        arbeitsagentur_adapter(jobsuche, clock),
    )
    monkeypatch.setattr(service, "_arbeitnow", lambda: adapters[0])
    monkeypatch.setattr(service, "_adzuna", lambda: adapters[1])
    monkeypatch.setattr(service, "_arbeitsagentur", lambda: adapters[2])
    monkeypatch.setattr(service, "Deadline", lambda seconds: Deadline(seconds, clock.monotonic))
    monkeypatch.setattr(service.clock, "_now", clock.now)
    with use_user(ALICE):
        yield feed, search, jobsuche, clock


def _by_source(out) -> dict[str, object]:
    return {s.source_id: s for s in out.sources}


def test_the_bundesagentur_is_off_until_the_user_switches_it_on(live) -> None:
    feed, search, jobsuche, _clock = live
    feed.default = page([])
    search.default = adzuna_page([])
    jobsuche.default = jobsuche_page([jobsuche_job("10001-1000000001-S", "Android Engineer")])

    before = service.list_sources()
    off = service.run_search(ANDROID_BERLIN)
    asked_while_off = len(jobsuche.requests)
    switched = service.set_source_enabled("arbeitsagentur", True)
    on = service.run_search(ANDROID_BERLIN)

    source = {s.id: s for s in before.sources}["arbeitsagentur"]
    assert source.enabled is False and source.off_by_default
    assert "§2a(3)" in source.permitted_use and source.terms_url.endswith("nutzungsbedingungen")
    assert "arbeitsagentur" not in _by_source(off) and asked_while_off == 0
    assert switched.enabled is True and "arbeitsagentur" in _by_source(on)
    assert len(jobsuche.requests) == 1
    with use_user(BOB):  # another user's switch is their own
        assert {s.id: s for s in service.list_sources().sources}["arbeitsagentur"].enabled is False


def test_one_failing_source_never_hides_the_others(live) -> None:
    feed, search, jobsuche, _clock = live
    service.set_source_enabled("arbeitsagentur", True)
    feed.default = httpx.Response(500)
    search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer", location="Berlin")])
    jobsuche.default = rate_limited(retry_after="60")

    out = service.run_search(ANDROID_BERLIN)

    statuses = {k: s.status for k, s in _by_source(out).items()}
    assert statuses["arbeitnow"] == "failed" and statuses["arbeitsagentur"] == "rate_limited"
    assert statuses["adzuna"] == "ok" and out.partial
    assert [r.listing.provider for r in out.results] == ["adzuna"]
    assert out.results[0].listing.attribution.name == "Adzuna"


def test_the_adzuna_budget_is_counted_for_the_whole_server_and_stops_the_source(live) -> None:
    feed, search, _jobsuche, clock = live
    feed.default = page([])
    search.default = adzuna_page([adzuna_job(1, "Senior Android Engineer")])

    for place in ("Berlin", "Hamburg", "Köln"):  # three different queries, three calls
        service.run_search(SearchCriteria(role="Android Engineer", locations=[place]))
    with use_user(BOB):
        over = service.run_search(SearchCriteria(role="Android Engineer", locations=["Bonn"]))
        source = {s.id: s for s in service.list_sources().sources}["adzuna"]

    assert len(search.requests) == 3  # the budget is 3 (ADZUNA_MONTHLY_CALLS)
    adzuna_status = _by_source(over)["adzuna"]
    assert adzuna_status.status == "failed"
    assert adzuna_status.error.code == "monthly_limit_reached"
    assert adzuna_status.message.startswith("Monthly limit reached")
    assert (source.configured, source.calls_used, source.calls_budget) == (True, 3, 3)
    assert source.budget_resets_on == "2027-01-01"
    with repo.session_scope() as session:
        rows = session.exec(select(SourceState).where(SourceState.user_id == 0)).all()
        assert [(r.source, r.scope, r.calls_month) for r in rows] == [
            ("adzuna", "budget", "2026-12")
        ]

    clock.advance(31 * 24 * 3600)  # a new month starts again at zero
    assert service.take_adzuna_call() is True
    assert service.adzuna_calls_used() == 1


def test_without_a_key_adzuna_is_not_configured_and_not_asked(live, monkeypatch) -> None:
    feed, search, _jobsuche, _clock = live
    monkeypatch.delenv("ADZUNA_APP_ID")
    monkeypatch.delenv("ADZUNA_APP_KEY")
    clear_app_caches()
    monkeypatch.setattr(service, "_adzuna", lambda: adzuna.AdzunaAdapter())
    feed.default = page([ad("Senior Android Engineer")])

    out = service.run_search(ANDROID_BERLIN)
    source = {s.id: s for s in service.list_sources().sources}["adzuna"]

    assert "adzuna" not in _by_source(out) and search.requests == []
    assert source.configured is False and source.missing_credentials.startswith("ADZUNA_APP_ID")


def test_a_stored_back_off_is_honoured_after_a_restart(live, monkeypatch) -> None:
    feed, search, _jobsuche, clock = live
    feed.default = page([])
    search.default = rate_limited(retry_after="600")
    service.run_search(ANDROID_BERLIN)
    asked = len(search.requests)

    # A restart: the adapter's memory is gone, the database row is not.
    fresh = adzuna_adapter(search, clock)
    monkeypatch.setattr(service, "_adzuna", lambda: fresh)
    clock.advance(60)
    out = service.run_search(SearchCriteria(role="Android", locations=["Bonn"]))

    assert len(search.requests) == asked  # still inside the back-off: nothing sent
    assert _by_source(out)["adzuna"].status == "rate_limited"


def test_jobsuche_details_are_fetched_only_when_a_listing_is_opened_or_saved(live) -> None:
    feed, search, jobsuche, _clock = live
    service.set_source_enabled("arbeitsagentur", True)
    feed.default = page([])
    search.default = adzuna_page([])
    jobsuche.queue = [
        jobsuche_page(
            [
                jobsuche_job("10001-1000000001-S", "Senior Android Engineer", "Nordlicht GmbH"),
                jobsuche_job("10001-1000000002-S", "Android Engineer", "Kranich GmbH"),
            ]
        )
    ]
    out = service.run_search(ANDROID_BERLIN)
    assert len(jobsuche.requests) == 1  # the search only, no details
    first, second = (r.listing.id for r in out.results)

    jobsuche.queue = [httpx.Response(200, json={"stellenangebotsBeschreibung": "Kotlin."})]
    opened = service.get_listing(first)
    service.get_listing(first)  # fetched once
    jobsuche.queue = [httpx.Response(503)] * 2
    saved = service.save_to_board(second)  # a failure never blocks saving

    assert opened.description == "Kotlin." and len(jobsuche.requests) == 4
    assert saved.created and not saved.has_posting_text
    with repo.session_scope() as session:
        rows = session.exec(select(JobListing).order_by(JobListing.id)).all()
        assert [r.detail_fetched_at is not None for r in rows] == [True, False]


# ---------------------------------------------------------------- de-duplication on fixtures


@pytest.fixture
def offline_with_keys(app_db, monkeypatch):
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    monkeypatch.setenv("ADZUNA_APP_ID", "fixture-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "fixture-key-not-real")
    clear_app_caches()
    with use_user(ALICE):
        yield


def test_adzuna_bundesagentur_and_a_linkedin_alert_are_one_card_per_city(offline_with_keys):
    service.set_source_enabled("arbeitsagentur", True)
    service.set_alert_opt_in("linkedin", True)
    service.import_alert_fixtures(["linkedin"])

    out = service.run_search(SearchCriteria(role="Senior Android Engineer"))

    by_source = {s.source_id: s for s in out.sources}
    assert {"adzuna", "arbeitsagentur"} <= set(by_source)
    assert by_source["adzuna"].data_origin == "fixture"
    with repo.session_scope() as session:
        rows = session.exec(
            select(JobListing).where(JobListing.norm_company == "nordlicht mobility")
        ).all()
        groups: dict[int, set[tuple[str, str]]] = {}
        for row in rows:
            if row.norm_title == "senior android engineer":
                groups.setdefault(row.group_id, set()).add((row.provider, row.location or ""))
    berlin = next(g for g in groups.values() if ("adzuna", "Berlin") in g)
    assert {p for p, _ in berlin} >= {"adzuna", "arbeitsagentur", "linkedin", "arbeitnow"}
    hamburg = [g for g in groups.values() if all(loc == "Hamburg" for _, loc in g)]
    assert hamburg == [{("adzuna", "Hamburg"), ("arbeitsagentur", "Hamburg")}]
    cards = [r.listing for r in out.results if r.listing.company == "Nordlicht Mobility GmbH"]
    assert len({c.group_id for c in cards}) == len(cards)  # one card per group
    berlin_card = next(c for c in cards if c.location == "Berlin" and c.group_size > 1)
    assert berlin_card.salary is not None and berlin_card.salary.source == "Adzuna"
