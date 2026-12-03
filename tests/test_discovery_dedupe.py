# What: tests for de-duplication in job discovery: exact duplicates (same provider job id or
#       the same validated link) and the conservative grouping of cross-postings.
# Why: the same role from two portals should be shown once with every source link, but two
#      different roles must never be merged: that would hide a job from the user. Listings
#      are grouped, each keeping its own row, link and freshness.

from datetime import UTC, datetime, timedelta

import pytest

from app.db import repo
from app.discovery import dedupe, service
from app.discovery.adapters.base import RawListing
from app.identity import UserContext, use_user
from app.utils.errors import InvalidInputError, NotFoundError

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")
DAY = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)


# ---------------------------------------------------------------- the rule itself


def test_company_and_title_are_normalised_without_changing_the_role() -> None:
    assert dedupe.normalise_company("Nordlicht Mobility GmbH & Co. KG") == "nordlicht mobility"
    assert dedupe.normalise_company("NORDLICHT  Mobility") == "nordlicht mobility"
    assert dedupe.normalise_company(None) == ""
    assert dedupe.normalise_title("Senior Android Engineer (m/w/d)") == "senior android engineer"
    assert dedupe.normalise_title("Senior Android Engineer (all genders)") == (
        "senior android engineer"
    )
    # Level, role noun and specialism stay: they tell roles apart.
    assert dedupe.normalise_title("Junior Android Engineer") != dedupe.normalise_title(
        "Senior Android Engineer"
    )
    assert dedupe.normalise_title("Android Developer") != dedupe.normalise_title("Android Engineer")
    assert dedupe.normalise_title("C++ Engineer") != dedupe.normalise_title("C# Engineer")


def test_the_city_is_read_from_a_location() -> None:
    assert dedupe.city_of("Berlin, Germany (Hybrid)") == "berlin"
    assert dedupe.city_of("München") == dedupe.city_of("Munich, Bavaria") == "munich"
    assert dedupe.city_of("Remote, Germany") is None and dedupe.city_of(None) is None


def _same(**changes) -> bool:
    listing = {
        "company_a": "nordlicht mobility",
        "title_a": "senior android engineer",
        "location_a": "Berlin",
        "seen_a": DAY,
        "company_b": "nordlicht mobility",
        "title_b": "senior android engineer",
        "location_b": "Berlin, Germany (Hybrid)",
        "seen_b": DAY + timedelta(days=2),
    }
    return dedupe.same_role(**{**listing, **changes})


def test_a_true_cross_posting_is_the_same_role() -> None:
    assert _same()


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"company_b": "kranich health"}, "same title, different company"),
        ({"location_b": "Hamburg"}, "same title and company, different city"),
        ({"title_b": "junior android engineer"}, "Senior vs Junior"),
        ({"title_b": "senior android developer"}, "another role noun"),
        ({"location_b": None}, "one location unknown"),
        ({"location_a": "Remote", "location_b": "Remote"}, "no city on either side"),
        ({"seen_b": DAY + timedelta(days=45)}, "posted far apart: a re-post"),
        ({"company_a": "", "company_b": ""}, "company unknown"),
    ],
)
def test_a_near_miss_is_never_the_same_role(changes: dict, why: str) -> None:
    assert not _same(**changes), why


# ---------------------------------------------------------------- the store


@pytest.fixture
def db(app_db):
    return app_db


def _raw(provider: str, job_id: str, title: str, company: str, location: str | None, **fields):
    return RawListing(
        provider=provider,
        provider_job_id=job_id,
        title=title,
        company=company,
        location=location,
        posted_at=fields.pop("posted_at", DAY),
        canonical_url=fields.pop("url", f"https://jobs.{provider}.example/{job_id}"),
        **fields,
    )


def _store(raw: RawListing, kind: str = "live_search") -> tuple[int, bool]:
    with repo.session_scope() as session:
        row, created = service.upsert_listing(session, raw, source_kind=kind)
        return row.id, created


SENIOR_A = ("arbeitnow", "a-1", "Senior Android Engineer (m/w/d)", "Nordlicht Mobility GmbH")
SENIOR_G = ("greenhouse", "nordlicht:1", "Senior Android Engineer", "Nordlicht Mobility")


def test_the_same_provider_job_id_updates_one_row_and_keeps_what_the_user_did(db) -> None:
    with use_user(ALICE):
        first, created = _store(_raw(*SENIOR_A, "Berlin", description="Kotlin"))
        saved = service.save_to_board(first)

        again, created_again = _store(
            _raw(*SENIOR_A, "Berlin, Germany", description="Kotlin and Jetpack Compose")
        )
        listing = service.get_listing(first)
        total = service.list_listings().total

    assert created and not created_again and again == first and total == 1
    assert listing.location == "Berlin, Germany"
    assert listing.description == "Kotlin and Jetpack Compose"
    assert listing.actions.saved_job_id == saved.job_id  # the user's action survived


def test_the_same_validated_link_from_another_route_is_the_same_listing(db) -> None:
    link = "https://www.linkedin.com/jobs/view/9900000001"
    with use_user(ALICE):
        alert, _ = _store(
            _raw("linkedin", "9900000001", "Senior Android Engineer", "Nordlicht", None, url=link),
            kind="imported_alert",
        )

        manual = service.add_manual(
            title="Senior Android Engineer",
            company="Nordlicht Mobility",
            url="https://www.linkedin.com/comm/jobs/view/9900000001/?trackingId=zzz",
            description="Pasted text: Kotlin.",
        )
        total = service.list_listings().total

    assert not manual.created and manual.listing.id == alert and total == 1
    assert manual.listing.original_url == link and manual.listing.has_description
    assert manual.listing.source_kind == "imported_alert"  # where it first came from


def test_cross_postings_are_grouped_and_each_keeps_its_link_and_freshness(db) -> None:
    with use_user(ALICE):
        a, _ = _store(_raw(*SENIOR_A, "Berlin"))
        g, _ = _store(_raw(*SENIOR_G, "Berlin, Germany", posted_at=DAY - timedelta(days=1)))
        first, second = service.get_listing(a), service.get_listing(g)
        total = service.list_listings().total

    assert total == 2  # grouped, not merged: both rows stay
    assert first.group_id == second.group_id == a and first.group_size == 2
    (other,) = first.other_sources
    assert (other.listing_id, other.provider) == (g, "greenhouse")
    assert other.original_url == "https://jobs.greenhouse.example/nordlicht:1"
    assert other.posted_at == DAY - timedelta(days=1) and other.last_seen_at is not None
    assert second.other_sources[0].original_url == "https://jobs.arbeitnow.example/a-1"


def test_near_misses_stay_separate_in_the_store(db) -> None:
    with use_user(ALICE):
        base, _ = _store(_raw(*SENIOR_A, "Berlin"))
        company = "Nordlicht Mobility"
        others = [
            _store(_raw("greenhouse", "n:2", "Senior Android Engineer", company, "Hamburg")),
            _store(_raw("greenhouse", "n:3", "Junior Android Engineer", company, "Berlin")),
            _store(_raw("greenhouse", "k:4", "Senior Android Engineer", "Kranich", "Berlin")),
            _store(_raw("linkedin", "5", "Senior Android Engineer", company, None)),
        ]
        listings = [service.get_listing(listing_id) for listing_id, _ in [(base, True), *others]]

    assert [x.group_size for x in listings] == [1, 1, 1, 1, 1]
    assert len({x.group_id for x in listings}) == 5


def test_groups_are_per_user(db) -> None:
    with use_user(ALICE):
        a, _ = _store(_raw(*SENIOR_A, "Berlin"))
    with use_user(BOB):
        b, _ = _store(_raw(*SENIOR_G, "Berlin"))
        assert service.get_listing(b).group_size == 1
        with pytest.raises(NotFoundError):
            service.group_with(b, a)


def test_the_user_can_split_a_wrong_group_and_it_stays_split(db) -> None:
    with use_user(ALICE):
        a, _ = _store(_raw(*SENIOR_A, "Berlin"))
        g, _ = _store(_raw(*SENIOR_G, "Berlin"))

        split = service.ungroup(g)
        _store(_raw(*SENIOR_G, "Berlin", description="seen again"))  # the next search
        x, _ = _store(_raw("xing", "9", "Senior Android Engineer", "Nordlicht Mobility", "Berlin"))

        assert split.group_size == 1 and split.group_id == g
        assert service.get_listing(g).group_size == 1  # not regrouped automatically
        assert service.get_listing(x).group_id == a  # new cross-postings join the open group


def test_the_user_can_merge_a_duplicate_the_rule_did_not_catch(db) -> None:
    with use_user(ALICE):
        a, _ = _store(_raw(*SENIOR_A, "Berlin"))
        alert, _ = _store(
            _raw("linkedin", "7", "Sr. Android Engineer", "Nordlicht", None), kind="imported_alert"
        )
        assert service.get_listing(alert).group_size == 1  # too uncertain to group by itself

        merged = service.group_with(alert, a)

        assert merged.group_id == a and merged.group_size == 2
        assert [o.listing_id for o in merged.other_sources] == [a]
        assert service.list_listings().total == 2  # still two rows with their own links
        with pytest.raises(InvalidInputError):
            service.group_with(a, a)


def test_removing_the_first_listing_of_a_group_keeps_the_rest_together(db) -> None:
    with use_user(ALICE):
        a, _ = _store(_raw(*SENIOR_A, "Berlin"))
        g, _ = _store(_raw(*SENIOR_G, "Berlin"))
        x, _ = _store(_raw("xing", "9", "Senior Android Engineer", "Nordlicht Mobility", "Berlin"))
        saved = service.save_to_board(a)

        service.delete_listing(a)

        rest = [service.get_listing(g), service.get_listing(x)]
        assert [r.group_id for r in rest] == [g, g] and rest[0].group_size == 2
        with pytest.raises(NotFoundError):
            service.get_listing(a)
        with repo.session_scope() as session:  # the board card stays, without its link back
            job = repo.get_job(session, saved.job_id)
            assert job.listing_id is None and job.title == SENIOR_A[2]
