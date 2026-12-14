# What: tests for the employer-domain rules (app/companies/domain.py) and for keeping the
#       domain of cards and listings up to date (app/companies/service.py).
# Why: a company logo is only as right as its domain. A job platform, an applicant tracking
#      system or a mail service must never become the employer's domain, uncertain sources
#      give initials, the user's own domain always wins, and nothing is guessed from a name.

import socket
from datetime import UTC, datetime

import pytest

from app.companies import domain as D
from app.companies import service as companies
from app.db import repo
from app.discovery import service as discovery
from app.discovery.adapters.base import RawListing
from app.identity import UserContext, use_user

ALICE = UserContext(id=31, namespace="ualice")
BOB = UserContext(id=32, namespace="ubob")


# ---------------------------------------------------------------- the rules


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://careers.wellenreiter.de/jobs/42", "wellenreiter.de"),
        ("https://jobs.acme.co.uk/apply?id=1", "acme.co.uk"),
        ("http://WWW.Nordlicht-Mobility.com", "nordlicht-mobility.com"),
        ("kontor-bank.de", "kontor-bank.de"),
        ("https://jobs.bücher.de/", "xn--bcher-kva.de"),
        ("https://192.168.1.10/jobs", None),
        ("https://localhost:3000/jobs", None),
        ("https://intranet/jobs", None),
        ("", None),
        (None, None),
    ],
)
def test_registrable_domain(value, expected) -> None:
    assert D.registrable_domain(value) == expected


def test_a_known_employer_link_gives_its_domain() -> None:
    choice = D.resolve(posting_urls=["https://careers.wellenreiter.de/jobs/senior-android"])
    assert choice == D.DomainChoice("wellenreiter.de", "posting")


@pytest.mark.parametrize(
    "url",
    [
        "https://boards.greenhouse.io/acme/jobs/123",
        "https://job-boards.eu.greenhouse.io/acme/jobs/123",
        "https://acme.wd3.myworkdayjobs.com/en-US/careers/job/Berlin/123",
        "https://jobs.lever.co/acme/123",
        "https://acme.jobs.personio.de/job/123",
        "https://www.linkedin.com/jobs/view/123",
        "https://www.stepstone.de/stellenangebote--123.html",
        "https://www.arbeitnow.com/jobs/acme/123",
        "https://acme.softgarden.io/job/123",
    ],
)
def test_a_job_platform_link_is_never_the_employer(url: str) -> None:
    assert D.resolve(posting_urls=[url]) == D.NO_DOMAIN


def test_a_greenhouse_posting_on_the_employers_site_gives_the_employer_never_greenhouse() -> None:
    own_site, hosted = D.listing_sources(
        "greenhouse", "https://careers.tidewater-labs.com/jobs?gh_jid=4711", None
    )
    assert D.resolve(posting_urls=own_site, greenhouse_url=hosted) == D.DomainChoice(
        "tidewater-labs.com", "greenhouse"
    )
    posting, board = D.listing_sources("greenhouse", "https://boards.greenhouse.io/tw/jobs/1", None)
    assert D.resolve(posting_urls=posting, greenhouse_url=board) == D.NO_DOMAIN


@pytest.mark.parametrize(
    "sender",
    [
        "greenhouse-mail.io",
        "us.greenhouse-mail.io",
        "myworkday.com",
        "smartrecruiters.com",
        "hire.lever.co",
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "mailgun.org",
        "em123.sendgrid.net",
        "amazonses.com",
    ],
)
def test_an_ats_or_mail_service_sender_is_never_the_employer(sender: str) -> None:
    assert D.resolve(sender_domains=[sender]) == D.NO_DOMAIN


def test_an_employer_sender_domain_is_used_after_the_links() -> None:
    assert D.resolve(sender_domains=["mail.nordlicht-mobility.com"]) == D.DomainChoice(
        "nordlicht-mobility.com", "gmail"
    )
    # A posting link outranks the mailbox.
    both = D.resolve(
        posting_urls=["https://jobs.nordlicht.de/1"], sender_domains=["nordlicht-mobility.com"]
    )
    assert both == D.DomainChoice("nordlicht.de", "posting")


def test_sources_that_disagree_give_initials() -> None:
    assert D.resolve(sender_domains=["acme.com", "recruit-agency.de"]) == D.NO_DOMAIN
    assert D.resolve(posting_urls=["https://acme.com/1", "https://other.de/2"]) == D.NO_DOMAIN
    # Platform links and empty values don't count as disagreement.
    agree = D.resolve(posting_urls=["https://acme.com/1", None, "https://jobs.lever.co/acme/2"])
    assert agree == D.DomainChoice("acme.com", "posting")


def test_nothing_is_guessed_from_the_company_name() -> None:
    assert D.resolve() == D.NO_DOMAIN
    assert D.resolve(posting_urls=[None, ""], sender_domains=[""]) == D.NO_DOMAIN


def test_the_users_domain_always_wins_even_an_empty_one() -> None:
    links = ["https://careers.wellenreiter.de/1"]
    assert D.resolve(user_set=True, user_domain="zalando.de", posting_urls=links) == (
        D.DomainChoice("zalando.de", "user")
    )
    assert D.resolve(user_set=True, user_domain="", posting_urls=links) == D.DomainChoice(
        None, "user"
    )


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("acme.com", "acme.com"),
        ("  Acme.CO.UK. ", "acme.co.uk"),
        ("linkedin.com", "linkedin.com"),  # the user may apply to a platform itself
        ("", ""),
        ("   ", ""),
    ],
)
def test_a_typed_domain_is_cleaned(typed: str, expected: str) -> None:
    assert D.clean_user_domain(typed) == expected


@pytest.mark.parametrize(
    "typed",
    [
        "https://acme.com",
        "acme.com/jobs",
        "careers.acme.com",
        "acme",
        "192.168.1.1",
        "user@acme.com",
        "acme.com:443",
        "acme .com",
        "a" * 260 + ".com",
    ],
)
def test_a_typed_value_that_is_not_a_bare_domain_is_refused(typed: str) -> None:
    with pytest.raises(ValueError, match="acme.com"):
        D.clean_user_domain(typed)


def test_the_public_suffix_list_is_never_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*_args, **_kwargs):
        raise AssertionError("network access")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    assert D.registrable_domain("https://jobs.kontor-bank.de/x") == "kontor-bank.de"
    assert D.employer_domain_from_url("https://www.example.com.au/") == "example.com.au"


# ---------------------------------------------------------------- cards and listings


@pytest.fixture
def db(app_db):
    return app_db


def _raw(provider: str, job_id: str, url: str | None, apply_url: str | None = None):
    return RawListing(
        provider=provider,
        provider_job_id=job_id,
        title="Android Engineer",
        company="Tidewater Labs",
        posted_at=datetime(2026, 12, 1, tzinfo=UTC),
        canonical_url=url,
        apply_url=apply_url,
    )


def test_a_new_card_gets_the_domain_of_its_link(db) -> None:
    with use_user(ALICE), repo.session_scope() as session:
        known = repo.create_job(
            session, title="Android", company="Wellenreiter", url="https://wellenreiter.de/j/1"
        )
        workday = repo.create_job(
            session,
            title="Android",
            company="Kontor Bank",
            url="https://kontor.wd3.myworkdayjobs.com/x/1",
        )
        none = repo.create_job(session, title="Android", company="Lieferfalke")
    assert (known.company_domain, known.company_domain_source) == ("wellenreiter.de", "posting")
    assert (workday.company_domain, workday.company_domain_source) == (None, None)
    assert (none.company_domain, none.company_domain_source) == (None, None)


def test_a_new_link_finds_the_domain_again_but_the_users_domain_is_kept(db) -> None:
    with use_user(ALICE), repo.session_scope() as session:
        job = repo.create_job(session, title="Android", company="Lieferfalke")
        job = repo.update_job(session, job.id, url="https://careers.lieferfalke.de/42")
        assert (job.company_domain, job.company_domain_source) == ("lieferfalke.de", "posting")

        companies.set_user_domain(session, job, "lieferfalke.com")
        session.commit()
        job = repo.update_job(session, job.id, url="https://jobs.other-employer.de/7")
        assert (job.company_domain, job.company_domain_source) == ("lieferfalke.com", "user")

        companies.set_user_domain(session, job, None)  # back to the automatic domain
        session.commit()
        assert (job.company_domain, job.company_domain_source) == ("other-employer.de", "posting")


def test_listings_get_their_domain_when_stored_and_refreshed(db) -> None:
    with use_user(ALICE), repo.session_scope() as session:
        greenhouse, _ = discovery.upsert_listing(
            session,
            _raw("greenhouse", "tw:1", "https://careers.tidewater-labs.com/jobs?gh_jid=1"),
            source_kind="live_search",
        )
        hosted, _ = discovery.upsert_listing(
            session,
            _raw("greenhouse", "tw:2", "https://boards.greenhouse.io/tidewater/jobs/2"),
            source_kind="live_search",
        )
        arbeitnow, _ = discovery.upsert_listing(
            session,
            _raw("arbeitnow", "a-1", "https://www.arbeitnow.com/jobs/x/1"),
            source_kind="live_search",
        )
        session.commit()
        got = [
            (row.company_domain, row.company_domain_source)
            for row in (greenhouse, hosted, arbeitnow)
        ]
        # A later fetch with an apply link on the employer's own site fills it in.
        refreshed, created = discovery.upsert_listing(
            session,
            _raw("arbeitnow", "a-1", None, apply_url="https://apply.kassenfuchs.de/1"),
            source_kind="live_search",
        )
        session.commit()
    assert got == [("tidewater-labs.com", "greenhouse"), (None, None), (None, None)]
    assert not created
    assert (refreshed.company_domain, refreshed.company_domain_source) == (
        "kassenfuchs.de",
        "posting",
    )


def test_a_card_saved_from_a_listing_uses_the_listing_links_of_the_same_user_only(db) -> None:
    with use_user(BOB), repo.session_scope() as session:
        bobs, _ = discovery.upsert_listing(
            session,
            _raw("greenhouse", "tw:1", "https://careers.tidewater-labs.com/jobs?gh_jid=1"),
            source_kind="live_search",
        )
        session.commit()
        bobs_id = bobs.id
    with use_user(ALICE):
        saved = discovery.save_to_board(
            _alice_listing("https://careers.tidewater-labs.com/jobs?gh_jid=9")
        )
        with repo.session_scope() as session:
            own = repo.get_job(session, saved.job_id)
            assert (own.company_domain, own.company_domain_source) == (
                "tidewater-labs.com",
                "greenhouse",
            )
            # A card pointing at another user's listing never reads it.
            other = repo.create_job(session, title="Android", company="Tidewater")
            other = repo.update_job(session, other.id, listing_id=bobs_id)
            assert (other.company_domain, other.company_domain_source) == (None, None)


def _alice_listing(url: str) -> int:
    with repo.session_scope() as session:
        row, _ = discovery.upsert_listing(
            session, _raw("greenhouse", "tw:9", url), source_kind="live_search"
        )
        session.commit()
        return row.id


def _evidence(user: UserContext, sender: str, message: str):
    from app.gmail.models import GmailEvidence

    return GmailEvidence(
        user_id=user.id,
        account_id=1,
        message_id=message,
        thread_id=f"t-{message}",
        internal_date=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        direction="received",
        sender_domain=sender,
        kind="interview_invitation",
    )


def test_a_linked_gmail_message_gives_the_employer_domain_but_never_an_ats(db) -> None:
    from app.gmail import sync

    with use_user(ALICE), repo.session_scope() as session:
        job = repo.create_job(session, title="Android", company="Nordlicht Mobility")
        ats = _evidence(ALICE, "greenhouse-mail.io", "m1")
        session.add(ats)
        sync.apply_to_card(session, ats, job.id, None, "")
        session.commit()
        assert (job.company_domain, job.company_domain_source) == (None, None)

        employer = _evidence(ALICE, "nordlicht-mobility.com", "m2")
        session.add(employer)
        sync.apply_to_card(session, employer, job.id, None, "")
        session.commit()
        session.refresh(job)
        assert (job.company_domain, job.company_domain_source) == (
            "nordlicht-mobility.com",
            "gmail",
        )


def test_gmail_evidence_shows_the_cards_domain_or_a_safe_sender_domain(db) -> None:
    from app.gmail import review

    with use_user(ALICE), repo.session_scope() as session:
        job = repo.create_job(
            session, title="Android", company="Wellenreiter", url="https://wellenreiter.de/1"
        )
        linked = _evidence(ALICE, "greenhouse-mail.io", "m1")
        linked.job_id = job.id
        session.add_all(
            [linked, _evidence(ALICE, "kontor-bank.de", "m2"), _evidence(ALICE, "gmail.com", "m3")]
        )
        session.commit()
        job_id = job.id
    with use_user(ALICE):
        items = {item.message_id: item.company_domain for item in review.list_evidence().items}
        card = review.job_evidence(job_id)
    with use_user(BOB):
        assert review.list_evidence().items == []
    assert items == {"m1": "wellenreiter.de", "m2": "kontor-bank.de", "m3": None}
    assert card.company_domain == "wellenreiter.de"
