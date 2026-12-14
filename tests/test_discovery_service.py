# What: tests for the job discovery service: source setup, search (on the committed fixtures
#       and on scripted providers), manual entries, the user's actions on a listing, "Delete
#       all my data" and per-user isolation.
# Why: these are the rules the Jobs page promises: every result says where it came from and
#      whether it is fixture data; a failing source does not hide the others; a link is handed
#      to the browser and never fetched; opening the application link never marks the card
#      Applied, only the user's confirmation does.

from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from app.db import repo
from app.db.models import ApplicationEvent
from app.discovery import service
from app.discovery.errors import (
    BoardNotFoundError,
    FixturesOnlyOfflineError,
    LinkUnavailableError,
)
from app.discovery.matching import EXAMPLE_CRITERIA, SearchCriteria
from app.discovery.models import AlertImport, JobListing, SearchRecord, SourceState
from app.identity import UserContext, use_user
from app.services import board, my_data
from app.utils.deadline import Deadline
from app.utils.errors import InvalidInputError, NotFoundError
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
from tests.discovery_fakes import (
    board as board_answer,
)

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")
PORTALS = ("linkedin", "stepstone", "xing")


@pytest.fixture
def offline(app_db, monkeypatch):
    """Offline mode: the adapters read the committed synthetic fixtures."""
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    clear_app_caches()
    with use_user(ALICE):
        yield


@pytest.fixture
def live(app_db, monkeypatch):
    """Live mode on scripted providers: returns (arbeitnow, greenhouse, clock)."""
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    clear_app_caches()
    clock = FakeClock()
    jobs, boards = FakeProvider(), FakeProvider()
    jobs_adapter = arbeitnow_adapter(jobs, clock)
    boards_adapter = greenhouse_adapter(boards, clock)
    monkeypatch.setattr(service, "_arbeitnow", lambda: jobs_adapter)
    monkeypatch.setattr(service, "_greenhouse", lambda: boards_adapter)
    monkeypatch.setattr(service, "Deadline", lambda seconds: Deadline(seconds, clock.monotonic))
    with use_user(ALICE):
        yield jobs, boards, clock


def _titles(page_out) -> list[tuple[str, str | None]]:
    return [(r.listing.title, r.listing.company) for r in page_out.results]


# ---------------------------------------------------------------- source setup


def test_the_source_setup_says_what_each_source_is_and_what_is_missing(offline) -> None:
    out = service.list_sources()
    by_id = {s.id: s for s in out.sources}

    assert out.offline_mode and out.data_origin == "fixture"
    assert list(by_id) == [
        "arbeitnow",
        "adzuna",
        "arbeitsagentur",
        "linkedin",
        "stepstone",
        "xing",
        "indeed",
    ]
    arbeitnow = by_id["arbeitnow"]
    assert (arbeitnow.integration, arbeitnow.access, arbeitnow.enabled) == (
        "live_search",
        "open_api",
        True,
    )
    assert arbeitnow.attribution.url == "https://www.arbeitnow.com"
    assert arbeitnow.last_success_at is None and arbeitnow.missing_credentials is None
    assert by_id["linkedin"].access == "partner_credentials_required"
    for portal in PORTALS:
        source = by_id[portal]
        assert source.integration == "alert_import" and source.missing_credentials
        assert source.alerts_opt_in is False and source.alert_help_url.startswith("https://")
        assert source.enabled is None and "No live search" in source.coverage
        assert source.verified_on == "2026-12-01"
    # XING's own pages could not be opened when access was checked: said, not glossed over.
    assert [by_id[p].access_verified for p in ("arbeitnow", *PORTALS)] == [True, True, True, False]
    # P9: Indeed imports alerts like the three above; checked only through its help centre.
    indeed = by_id["indeed"]
    assert (indeed.integration, indeed.access_verified, indeed.verified_on) == (
        "alert_import",
        False,
        "2026-12-14",
    )
    assert indeed.alerts_opt_in is False and indeed.alert_help_url.startswith("https://")
    assert by_id["xing"].permitted_use.startswith("Not verified")
    assert out.greenhouse.fixture_boards == ["nordlicht"]


def test_each_portal_has_its_own_alert_opt_in(offline) -> None:
    on = service.set_alert_opt_in("stepstone", True)

    state = {s.id: s.alerts_opt_in for s in service.list_sources().sources if s.id in PORTALS}
    assert on.alerts_opt_in and on.alerts_opt_in_at is not None
    assert state == {"linkedin": False, "stepstone": True, "xing": False}
    assert service.set_alert_opt_in("stepstone", False).alerts_opt_in_at is None
    with pytest.raises(NotFoundError):
        service.set_alert_opt_in("monster", True)


def test_company_boards_are_added_checked_switched_and_removed(offline) -> None:
    added = service.add_greenhouse_board("nordlicht")

    assert (added.id, added.board_token, added.company) == (
        "greenhouse:nordlicht",
        "nordlicht",
        "Nordlicht Mobility",
    )
    assert added.coverage == "Only jobs of Nordlicht Mobility (one company's Greenhouse board)."
    assert added.access == "public_company_feed" and added.last_result_count == 5
    assert added.data_origin == "fixture" and added.last_success_at is not None
    assert service.set_board_enabled("nordlicht", False).enabled is False
    with pytest.raises(BoardNotFoundError) as unknown:
        service.add_greenhouse_board("no-such-company")
    assert unknown.value.http_status == 422 and "no-such-company" in unknown.value.user_message
    for bad in ("", "a/b", "https://evil.example/x", "../etc"):
        with pytest.raises(InvalidInputError):
            service.add_greenhouse_board(bad)

    service.remove_greenhouse_board("nordlicht")

    assert [s.id for s in service.list_sources().sources if s.source == "greenhouse"] == []
    with pytest.raises(NotFoundError):
        service.remove_greenhouse_board("nordlicht")
    with pytest.raises(NotFoundError):
        service.set_source_enabled("linkedin", True)


# ---------------------------------------------------------------- search on the fixtures


def test_the_example_search_on_the_fixtures_gives_the_documented_results(offline) -> None:
    service.add_greenhouse_board("nordlicht")

    out = service.run_search(EXAMPLE_CRITERIA)

    assert _titles(out) == [
        ("Senior Android Engineer (m/w/d)", "Nordlicht Mobility GmbH"),  # Berlin, both keywords
        ("Lead Android Engineer", "Fernglas Media GmbH"),  # lead counts for senior
        ("Senior Android Entwickler (m/w/d)", "Quellwasser Software GmbH"),  # German ad
        ("Senior Android Developer", "Kranich Health GmbH"),  # remote, Hamburg is in Germany
        ("Senior Android Engineer", "Wolkenlos Travel GmbH"),  # location not provided
        ("Senior Android Engineer", "Tidewater Labs"),  # "Remote": region not provided
        ("Android Engineer", "Nordlicht Mobility"),  # level not provided
        ("Android Engineer", "Glühwurm Games UG"),  # level not provided
    ]
    assert out.total == 8 and out.page == 1 and out.pages == 1
    # Left out: the junior, iOS, Munich, Java-only, Paris-remote and intern ads, and the
    # Hamburg role on the company board.
    assert [r.unknown for r in out.results] == [
        [],
        [],
        [],
        [],
        ["location"],
        ["remote region"],
        ["seniority"],
        ["seniority"],
    ]
    assert out.results[3].matched[-1] == "remote in Germany"


def test_fixture_results_are_labelled_and_the_response_echoes_query_and_sources(offline) -> None:
    service.add_greenhouse_board("nordlicht")

    out = service.run_search(EXAMPLE_CRITERIA)

    assert out.data_origin == "fixture" and not out.partial
    assert {r.listing.data_origin for r in out.results} == {"fixture"}
    assert {r.listing.source_kind for r in out.results} == {"live_search"}
    assert out.criteria == EXAMPLE_CRITERIA
    assert out.query == (
        "Senior Android Engineer · Berlin or remote in Germany · Kotlin or Jetpack Compose"
    )
    assert out.interpreted.role_terms == ["android", "engineer"]
    assert out.interpreted.seniority == "senior"
    assert out.enabled_sources == ["arbeitnow", "greenhouse:nordlicht"]
    arbeitnow, company, saved = out.sources
    assert (arbeitnow.status, arbeitnow.fetched_count, arbeitnow.matched_count) == ("ok", 16, 8)
    assert arbeitnow.data_origin == "fixture" and "Synthetic fixture" in arbeitnow.message
    assert arbeitnow.attribution.name == "Arbeitnow" and arbeitnow.error is None
    assert arbeitnow.last_success_at is not None and arbeitnow.fetched_at is not None
    assert company.name == "Nordlicht Mobility (Greenhouse board)"
    assert company.coverage.startswith("Only jobs of Nordlicht Mobility")
    assert any("no remote field" in gap for gap in company.filter_gaps)
    assert saved.source_id == "saved" and saved.fetched_count == 0
    assert [link.portal for link in out.portal_links] == list(PORTALS)
    assert any("not searched live" in note for note in out.notes)
    assert any("not provided" in note for note in out.notes)
    sources = {s.id: s for s in service.list_sources().sources}
    assert sources["arbeitnow"].last_success_at is not None
    assert sources["arbeitnow"].last_result_count == 16


def test_a_card_shows_what_the_source_gave_and_names_what_it_did_not(offline) -> None:
    service.add_greenhouse_board("nordlicht")
    out = service.run_search(EXAMPLE_CRITERIA)
    cards = {(r.listing.title, r.listing.company): r.listing for r in out.results}

    senior = cards[("Senior Android Engineer (m/w/d)", "Nordlicht Mobility GmbH")]
    assert (senior.provider, senior.provider_name) == ("arbeitnow", "Arbeitnow")
    assert (senior.location, senior.remote, senior.seniority) == ("Berlin", "onsite", "senior")
    assert (senior.language, senior.language_source) == ("en", "detected")
    assert senior.posted_at == datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
    # The posting's own "About the role" heading is dropped (the page has its own).
    assert senior.description_excerpt.startswith("You will build")
    assert senior.original_host == "www.arbeitnow.com" and senior.link_status == "ok"
    assert senior.not_provided == ["apply_url"]
    assert senior.actions.saved_job_id is None and senior.actions.board_status is None
    # The same role on the company board is grouped under it, with its own link.
    assert senior.group_size == 2
    assert senior.other_sources[0].original_url == (
        "https://careers.nordlicht-mobility.example/jobs/4000101"
    )

    german = cards[("Senior Android Entwickler (m/w/d)", "Quellwasser Software GmbH")]
    assert german.language == "de"
    nowhere = cards[("Senior Android Engineer", "Wolkenlos Travel GmbH")]
    assert nowhere.location is None and "location" in nowhere.not_provided
    assert "train & bus tickets" in service.get_listing(nowhere.id).description  # decoded text
    board_role = cards[("Android Engineer", "Nordlicht Mobility")]
    assert board_role.coverage_note.startswith("Only jobs of Nordlicht Mobility")
    assert {"seniority", "language", "posted_at", "remote"} <= set(board_role.not_provided)

    hostile = cards[("Android Engineer", "Glühwurm Games UG")]
    detail = service.get_listing(hostile.id)
    assert hostile.original_url is None and hostile.link_status == "rejected"
    assert "original_url" in hostile.not_provided
    assert "<" not in detail.description and "alert(" not in detail.description
    assert "Ignore previous instructions" in detail.description  # kept as plain text only


def test_search_criteria_stay_editable(offline) -> None:
    def search(**changes):
        return _titles(service.run_search(EXAMPLE_CRITERIA.model_copy(update=changes)))

    assert len(search(include_unknown=False)) == 4  # only complete matches
    assert search(locations=["Munich"], remote_in=[]) == [
        ("Senior Android Engineer", "Alpenblick Apps AG"),
        ("Senior Android Engineer", "Wolkenlos Travel GmbH"),
    ]
    assert search(role="Junior Android Engineer", include_unknown=False) == [
        ("Junior Android Engineer", "Nordlicht Mobility GmbH")
    ]
    assert search(language="de", include_unknown=False) == [
        ("Senior Android Entwickler (m/w/d)", "Quellwasser Software GmbH")
    ]
    assert search(keywords_any=["Swift"], role="iOS Engineer")[0][0] == "Senior iOS Engineer"
    assert search(work_modes=["remote"], include_unknown=False) == [
        ("Senior Android Developer", "Kranich Health GmbH")
    ]
    # Every fixture ad has a date in November 2026, so none is from the last day.
    assert search(posted_within_days=1) == []


def test_results_are_paged_on_the_server_without_another_fetch(offline) -> None:
    first = service.run_search(EXAMPLE_CRITERIA, page_size=3)

    second = service.search_page(first.search_id, page=2, page_size=3)
    last = service.search_page(first.search_id, page=99, page_size=3)

    assert (first.total, first.pages, len(first.results)) == (7, 3, 3)
    assert (second.page, len(second.results)) == (2, 3)
    assert (last.page, len(last.results)) == (3, 1)  # clamped to the last page
    ids = [r.listing.id for r in (*first.results, *second.results, *last.results)]
    assert len(set(ids)) == 7
    assert second.sources == first.sources and second.ran_at == first.ran_at


def test_a_search_is_saved_once_per_set_of_criteria(offline) -> None:
    service.run_search(EXAMPLE_CRITERIA)
    again = service.run_search(EXAMPLE_CRITERIA)
    other = service.run_search(SearchCriteria(role="Data Engineer"))

    searches = service.list_searches()

    assert [(s.query, s.run_count) for s in searches] == [
        ("Data Engineer", 1),
        (again.query, 2),
    ]
    assert searches[1].id == again.search_id and searches[1].data_origin == "fixture"
    assert service.search_subject(EXAMPLE_CRITERIA).startswith("discovery:search:")
    service.delete_search(other.search_id)
    assert len(service.list_searches()) == 1
    with pytest.raises(NotFoundError):
        service.search_page(other.search_id)
    with repo.session_scope() as session:  # searching twice stored each listing once
        assert len(session.exec(repo.select(JobListing)).all()) == 8


def test_a_search_runs_once_more_when_another_one_stored_the_same_listing_first(
    offline, monkeypatch
) -> None:
    store, collisions = service.upsert_listing, []

    def colliding(session, raw, **options):
        if not collisions:  # the other search inserted this listing a moment earlier
            collisions.append(raw.provider_job_id)
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))
        return store(session, raw, **options)

    monkeypatch.setattr(service, "upsert_listing", colliding)

    out = service.run_search(EXAMPLE_CRITERIA)

    assert len(collisions) == 1 and out.total == 7
    assert service.list_listings().total == 7  # nothing half-stored from the first pass


def test_imported_alerts_and_manual_entries_are_part_of_the_search_with_their_labels(
    offline,
) -> None:
    for portal in PORTALS:
        service.set_alert_opt_in(portal, True)
    service.import_alert_fixtures()
    service.add_manual(
        title="Senior Android Engineer",
        company="Handwerk Digital eG",
        location="Berlin",
        description="Kotlin, Coroutines, Jetpack Compose.",
    )

    out = service.run_search(EXAMPLE_CRITERIA)
    without = service.run_search(
        EXAMPLE_CRITERIA.model_copy(update={"include_saved_listings": False})
    )

    kinds = {r.listing.source_kind for r in out.results}
    assert kinds == {"live_search", "imported_alert", "manual_entry"}
    manual = next(r.listing for r in out.results if r.listing.source_kind == "manual_entry")
    assert (manual.provider_name, manual.data_origin) == ("Manual entry", "live")
    assert out.data_origin == "mixed"  # fixture feeds and the user's own entry
    saved = out.sources[-1]
    assert saved.source_id == "saved" and saved.matched_count > 0
    assert "no description" in " ".join(saved.filter_gaps)
    assert {r.listing.source_kind for r in without.results} == {"live_search"}
    # One card for the role that Arbeitnow, LinkedIn, Stepstone and XING all list.
    senior = out.results[0].listing
    assert senior.company == "Nordlicht Mobility GmbH" and senior.group_size == 4
    assert {o.provider for o in senior.other_sources} == {"linkedin", "stepstone", "xing"}
    assert {o.source_kind for o in senior.other_sources} == {"imported_alert"}


# ---------------------------------------------------------------- failures of a source

SENIOR_AD = ad("Senior Android Engineer", "Acme GmbH", "Berlin", tags=["Kotlin"])
SENIOR_POST = post(1, "Senior Android Engineer", "Berlin, Germany")


def test_one_source_failing_gives_partial_results_and_a_per_source_error(live) -> None:
    jobs, boards, _clock = live
    boards.queue = [board_answer([SENIOR_POST])]
    service.add_greenhouse_board("nordlicht")
    jobs.default = httpx.Response(503)
    boards.default = board_answer([SENIOR_POST])

    out = service.run_search(EXAMPLE_CRITERIA)

    assert out.partial and out.data_origin == "live"
    assert _titles(out) == [("Senior Android Engineer", "Nordlicht Mobility")]
    failed, fine, _saved = out.sources
    assert (failed.source_id, failed.status, failed.fetched_count) == ("arbeitnow", "failed", 0)
    assert failed.error.code == "provider_unavailable" and failed.error.retryable
    assert "isn't reachable" in failed.error.message and "503" not in failed.error.message
    assert failed.last_success_at is None and failed.data_origin is None
    assert (fine.status, fine.error, fine.matched_count) == ("ok", None, 1)
    assert out.enabled_sources == ["arbeitnow", "greenhouse:nordlicht"]
    sources = {s.id: s for s in service.list_sources().sources}
    assert "isn't reachable" in sources["arbeitnow"].last_error
    assert sources["greenhouse:nordlicht"].last_error is None


def test_a_later_page_failing_keeps_the_first_page(live) -> None:
    jobs, _boards, _clock = live
    jobs.queue = [page([SENIOR_AD], more=True)]
    jobs.default = httpx.Response(500)

    out = service.run_search(EXAMPLE_CRITERIA)

    (arbeitnow, _saved) = out.sources
    assert out.partial and arbeitnow.status == "partial" and out.total == 1
    assert arbeitnow.error.code == "provider_unavailable"
    assert arbeitnow.last_success_at is not None  # the first page did arrive


def test_rate_limit_is_retried_within_bounds_then_reported_as_a_typed_error(live) -> None:
    jobs, _boards, clock = live
    jobs.default = rate_limited("3")

    out = service.run_search(EXAMPLE_CRITERIA)

    assert len(jobs.requests) == 3 and clock.sleeps == [3.0, 3.0]  # bounded, no real sleep
    (arbeitnow, _saved) = out.sources
    assert out.partial and out.total == 0 and out.data_origin == "none"
    assert arbeitnow.status == "rate_limited"
    assert (arbeitnow.error.code, arbeitnow.error.retryable) == ("provider_rate_limited", True)
    assert (
        arbeitnow.error.retry_at
        == arbeitnow.backoff_until
        == clock.now().replace(microsecond=0) + (arbeitnow.backoff_until - clock.now())
    )
    assert "rate limiting" in arbeitnow.message

    again = service.run_search(EXAMPLE_CRITERIA)  # inside the back-off: no request at all

    assert len(jobs.requests) == 3 and again.sources[0].status == "rate_limited"
    assert service.list_sources().sources[0].backoff_until is not None


def test_rate_limit_after_a_good_fetch_shows_the_cached_results_and_their_age(live) -> None:
    jobs, _boards, clock = live
    jobs.queue = [page([SENIOR_AD])]
    jobs.default = rate_limited("600")
    first = service.run_search(EXAMPLE_CRITERIA)
    clock.advance(3_600)  # the cache is older than its lifetime now

    out = service.run_search(EXAMPLE_CRITERIA)

    arbeitnow = out.sources[0]
    assert out.partial and _titles(out) == _titles(first) and out.total == 1
    assert arbeitnow.status == "rate_limited" and arbeitnow.from_cache
    assert "Showing cached results from 2026-12-01 12:00 UTC" in arbeitnow.message
    assert arbeitnow.fetched_at == first.sources[0].fetched_at  # the age of the data shown


def test_a_disabled_source_is_not_asked_and_no_source_at_all_is_said_plainly(live) -> None:
    jobs, _boards, _clock = live
    assert service.set_source_enabled("arbeitnow", False).enabled is False

    out = service.run_search(EXAMPLE_CRITERIA)

    assert jobs.requests == [] and out.enabled_sources == [] and out.total == 0
    assert out.notes[0].startswith("No live source is enabled")
    assert out.data_origin == "none" and not out.partial


def test_a_source_is_skipped_when_the_search_deadline_is_used_up(live) -> None:
    jobs, boards, clock = live
    boards.queue = [board_answer([SENIOR_POST])]
    service.add_greenhouse_board("nordlicht")
    clock.advance(1_000)  # the board check's cache entry is old

    def slow(_request: httpx.Request) -> httpx.Response:
        clock.advance(60)  # longer than the whole search may take
        return page([SENIOR_AD])

    jobs.default = slow

    out = service.run_search(EXAMPLE_CRITERIA)

    _arbeitnow, company, _saved = out.sources
    assert company.status == "skipped" and company.error.code == "deadline_exceeded"
    assert len(boards.requests) == 1  # only the check when the board was added
    assert out.partial


def test_the_users_keywords_are_never_sent_to_a_provider(live) -> None:
    jobs, boards, _clock = live
    boards.default = board_answer([SENIOR_POST])
    service.add_greenhouse_board("nordlicht")
    jobs.default = page([SENIOR_AD])

    service.run_search(EXAMPLE_CRITERIA)

    sent = " ".join(str(r.url) + str(dict(r.headers)) for r in (*jobs.requests, *boards.requests))
    for word in ("android", "kotlin", "jetpack", "berlin", "senior"):
        assert word not in sent.lower()
    assert {r.url.host for r in (*jobs.requests, *boards.requests)} == {
        "www.arbeitnow.com",
        "boards-api.greenhouse.io",
    }
    assert all(r.method == "GET" and "cookie" not in r.headers for r in jobs.requests)


def test_alert_fixtures_cannot_be_imported_outside_offline_mode(live) -> None:
    with pytest.raises(FixturesOnlyOfflineError) as refused:
        service.import_alert_fixtures()

    assert refused.value.code == "fixtures_only_offline"


# ---------------------------------------------------------------- manual entries


def test_a_manual_entry_is_labelled_and_its_link_validated_not_fetched(offline) -> None:
    out = service.add_manual(
        title="  Senior Android Engineer ",
        company="Handwerk Digital eG",
        url="https://jobs.handwerk-digital.example/role/7?utm_source=newsletter#apply",
        apply_url="https://apply.handwerk-digital.example/7",
        location="Berlin (Hybrid)",
        description="Kotlin.\n\n<b>Compose</b>",
    )

    listing = out.listing
    assert out.created and listing.source_kind == "manual_entry" and listing.provider == "manual"
    assert listing.title == "Senior Android Engineer" and listing.remote == "hybrid"
    assert listing.original_url == "https://jobs.handwerk-digital.example/role/7"
    assert listing.apply_url == "https://apply.handwerk-digital.example/7"
    assert listing.attribution.text == "Added by you." and listing.seniority == "senior"
    assert service.add_manual(**_same_entry()).created is False  # the same link: one listing


def _same_entry() -> dict:
    return {
        "title": "Senior Android Engineer",
        "company": "Handwerk Digital eG",
        "url": "https://jobs.handwerk-digital.example/role/7",
    }


def test_a_manual_entry_with_bad_fields_names_each_of_them(offline) -> None:
    with pytest.raises(InvalidInputError) as error:
        service.add_manual(
            title="x",
            company="",
            url="http://intranet/job",
            apply_url="javascript:alert(1)",
            location="y" * 201,
            description="z" * 20_001,
        )

    assert set(error.value.errors) == {
        "title",
        "company",
        "url",
        "apply_url",
        "location",
        "description",
    }
    assert service.list_listings().total == 0


# ---------------------------------------------------------------- actions


@pytest.fixture
def senior(offline) -> int:
    """The fixture search has run; returns the id of the Nordlicht senior role."""
    out = service.run_search(EXAMPLE_CRITERIA)
    return out.results[0].listing.id


def _job(job_id: int):
    with repo.session_scope() as session:
        return repo.get_job(session, job_id)


def test_saving_creates_one_board_card_linked_to_the_listing(senior) -> None:
    saved = service.save_to_board(senior)
    again = service.save_to_board(senior)

    job = _job(saved.job_id)
    assert saved.created and not again.created and again.job_id == saved.job_id
    assert (job.listing_id, job.status, job.title) == (
        senior,
        "saved",
        "Senior Android Engineer (m/w/d)",
    )
    assert job.company == "Nordlicht Mobility GmbH" and job.user_id == ALICE.id
    # The posting text is on the card, so the fit analysis needs no download.
    assert job.raw_text.startswith("You will build") and "Jetpack Compose" in job.raw_text
    assert saved.has_posting_text and saved.posting_text_chars == len(job.raw_text)
    assert saved.board_status == "saved"
    assert saved.listing.actions.saved_job_id == job.id
    with repo.session_scope() as session:
        assert len(repo.list_jobs(session)) == 1
    assert service.list_listings(saved=True).total == 1


def test_a_listing_without_text_or_company_can_still_be_saved(offline) -> None:
    service.set_alert_opt_in("stepstone", True)
    service.import_alert_fixtures(["stepstone"])
    alert = service.list_listings(provider="stepstone").items[0]

    saved = service.save_to_board(alert.id)

    assert saved.created and not saved.has_posting_text  # the page asks for the job text
    assert _job(saved.job_id).raw_text == ""


def test_opening_the_posting_returns_the_stored_link_and_records_it(senior) -> None:
    link = service.open_original(senior)

    assert link.kind == "original" and link.host == "www.arbeitnow.com"
    assert link.url == link.listing.original_url and link.url.startswith("https://www.arbeitnow")
    assert link.listing.actions.opened_at is not None
    assert link.listing.actions.apply_link_opened_at is None
    assert "does not load the page" in link.note


def test_opening_the_application_link_never_marks_the_card_applied(senior) -> None:
    saved = service.save_to_board(senior)

    link = service.open_apply_link(senior)
    service.open_apply_link(senior)

    assert link.kind == "apply" and link.is_posting_page  # Arbeitnow has no separate link
    assert "does not mark the application as sent" in link.note
    actions = service.get_listing(senior).actions
    assert actions.apply_link_opened_at is not None and actions.applied_confirmed_at is None
    assert actions.board_status == "saved"
    job = _job(saved.job_id)
    assert job.status == "saved" and job.applied_at is None
    with use_user(ALICE):
        assert board.history(saved.job_id) == []  # no move was recorded


def test_only_the_users_confirmation_moves_the_card_to_applied(senior) -> None:
    saved = service.save_to_board(senior)
    service.open_apply_link(senior)

    applied = service.confirm_applied(senior)

    assert applied.moved and (applied.from_status, applied.to_status) == ("saved", "applied")
    assert applied.job_id == saved.job_id and applied.event_id is not None
    assert applied.listing.actions.board_status == "applied"
    assert applied.listing.actions.applied_confirmed_at is not None
    assert _job(saved.job_id).status == "applied"
    (event,) = board.history(saved.job_id)
    assert (event.source, event.from_status, event.to_status) == ("discovery", "saved", "applied")
    assert "confirmed" in event.reason and event.can_undo

    again = service.confirm_applied(senior)  # a second click changes nothing

    assert not again.moved and again.to_status == "applied"
    assert len(board.history(saved.job_id)) == 1


def test_confirming_saves_the_listing_first_and_never_moves_a_card_backwards(senior) -> None:
    applied = service.confirm_applied(senior)  # not saved before
    assert applied.moved and _job(applied.job_id).listing_id == senior

    board.transition(applied.job_id, "interview", source="manual")
    later = service.confirm_applied(senior)

    assert not later.moved and later.to_status == "interview"
    assert _job(applied.job_id).status == "interview"


def test_a_confirmation_can_be_undone_on_the_board(senior) -> None:
    applied = service.confirm_applied(senior)

    board.undo(applied.event_id)

    assert _job(applied.job_id).status == "saved"
    assert service.get_listing(senior).actions.board_status == "saved"


def test_a_listing_without_a_verified_link_has_nothing_to_open(offline) -> None:
    out = service.run_search(EXAMPLE_CRITERIA)
    hostile = next(r.listing for r in out.results if r.listing.company == "Glühwurm Games UG")

    for action in (service.open_original, service.open_apply_link):
        with pytest.raises(LinkUnavailableError) as error:
            action(hostile.id)
        assert error.value.code == "link_not_available" and error.value.http_status == 409
    assert service.get_listing(hostile.id).actions.opened_at is None


def test_saving_again_after_the_card_was_deleted_makes_a_new_card(senior) -> None:
    first = service.save_to_board(senior)
    with repo.session_scope() as session:
        repo.delete_job(session, first.job_id)
    assert service.get_listing(senior).actions.saved_job_id is None

    second = service.save_to_board(senior)

    assert second.created and _job(second.job_id).listing_id == senior


def test_a_new_card_that_reuses_a_deleted_cards_id_is_not_taken_for_the_listings(senior) -> None:
    first = service.save_to_board(senior)
    with repo.session_scope() as session:
        repo.delete_job(session, first.job_id)
        unrelated = repo.create_job(session, title="Baker", company="Backstube GmbH")
    assert unrelated.id == first.job_id  # SQLite handed the id out again

    actions = service.get_listing(senior).actions
    applied = service.confirm_applied(senior)

    assert actions.saved_job_id is None and actions.board_status is None
    assert service.list_listings(saved=True).total == 1  # only after the confirmation saved it
    assert applied.job_id != unrelated.id and applied.moved
    assert _job(unrelated.id).status == "saved" and _job(unrelated.id).listing_id is None


# ---------------------------------------------------------------- isolation and deletion


def test_another_users_listing_and_search_answer_not_found(offline) -> None:
    out = service.run_search(EXAMPLE_CRITERIA)
    listing_id = out.results[0].listing.id
    service.save_to_board(listing_id)

    with use_user(BOB):
        for call in (
            lambda: service.get_listing(listing_id),
            lambda: service.open_original(listing_id),
            lambda: service.open_apply_link(listing_id),
            lambda: service.save_to_board(listing_id),
            lambda: service.confirm_applied(listing_id),
            lambda: service.ungroup(listing_id),
            lambda: service.delete_listing(listing_id),
            lambda: service.search_page(out.search_id),
            lambda: service.delete_search(out.search_id),
        ):
            with pytest.raises(NotFoundError):
                call()
        assert service.list_listings().total == 0 and service.list_searches() == []
        with repo.session_scope() as session:
            assert repo.list_jobs(session) == []
        assert service.list_sources().sources[0].last_success_at is None
    assert service.get_listing(listing_id).actions.board_status == "saved"  # untouched


def test_delete_all_my_data_removes_only_my_discovery_data(offline) -> None:
    def rows(user_id: int) -> int:
        with repo.session_scope() as session:
            return sum(
                len(session.exec(repo.select(model).where(model.user_id == user_id)).all())
                for model in (JobListing, SourceState, SearchRecord, AlertImport)
            )

    for user in (ALICE, BOB):
        with use_user(user):
            service.set_alert_opt_in("xing", True)
            service.import_alert_fixtures(["xing"])
            service.run_search(EXAMPLE_CRITERIA)
    assert rows(ALICE.id) > 10 and rows(BOB.id) == rows(ALICE.id)
    assert any(hook.__module__ == "app.discovery" for hook in my_data.DELETE_HOOKS)

    service.delete_all_for_current_user()  # what the "Delete all my data" hook calls

    assert rows(ALICE.id) == 0 and rows(BOB.id) > 10
    assert (
        service.list_listings().total == 0 and not service.list_sources().sources[3].alerts_opt_in
    )


def test_no_board_event_is_written_by_search_import_or_opening_links(offline) -> None:
    for portal in PORTALS:
        service.set_alert_opt_in(portal, True)
    service.import_alert_fixtures()
    out = service.run_search(EXAMPLE_CRITERIA)
    for result in out.results:
        if result.listing.original_url:
            service.open_original(result.listing.id)
            service.open_apply_link(result.listing.id)

    with repo.session_scope() as session:
        assert repo.list_jobs(session) == []
        assert session.exec(repo.select(ApplicationEvent)).all() == []
