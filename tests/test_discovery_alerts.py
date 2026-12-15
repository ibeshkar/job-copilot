# What: tests for importing job-alert emails of LinkedIn, Stepstone and XING into discovery:
#       link canonicalisation, the parsers (English and German, HTML and text part), the
#       per-portal opt-in and the idempotent import.
# Why: an email is untrusted input. Only text and a verified https job link on the portal's
#      own domain may survive; no link is requested; the same message imports once; an alert
#      never becomes an application; nothing is imported without that portal's own opt-in.

import json
from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.db import repo
from app.discovery import alert_parsers, alerts, links, service
from app.discovery.alerts import AlertEmail, AlertImportResult
from app.discovery.errors import AlertsNotEnabledError
from app.discovery.models import AlertImport, JobListing
from app.identity import UserContext, use_user
from app.utils.errors import InvalidInputError

FOLDER = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "discovery" / "alerts"
MANIFEST = {
    entry["message_id"].removeprefix("fixture-"): entry
    for entry in json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))["emails"]
}
ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")


def _part(name: str, kind: str) -> str:
    file = MANIFEST[name][kind]
    return (FOLDER / file).read_text(encoding="utf-8") if file else ""


def _email(name: str, message_id: str | None = None) -> AlertEmail:
    entry = MANIFEST[name]
    return AlertEmail(
        message_id=message_id or entry["message_id"],
        sender=entry["sender"],
        subject=entry["subject"],
        received_at=datetime.fromisoformat(entry["received_at"]),
        html=_part(name, "html"),
        text=_part(name, "text"),
    )


def _cards(name: str, part: str) -> list[tuple]:
    portal = MANIFEST[name]["portal"]
    html, text = (_part(name, "html"), "") if part == "html" else ("", _part(name, "text"))
    found = alert_parsers.parse_alert(portal, html, text)
    return [(c.title, c.company, c.location, c.link.url if c.link else None) for c in found]


# ---------------------------------------------------------------- links (no network)


@pytest.mark.parametrize(
    ("portal", "url", "canonical", "job_id"),
    [
        (
            "linkedin",
            "https://www.linkedin.com/comm/jobs/view/3712345678/?trackingId=a&refId=b&otpToken=S",
            "https://www.linkedin.com/jobs/view/3712345678",
            "3712345678",
        ),
        (
            "linkedin",
            "https://de.linkedin.com/jobs/view/senior-android-engineer-at-nordlicht-3712345678",
            "https://www.linkedin.com/jobs/view/3712345678",
            "3712345678",
        ),
        (
            "linkedin",
            "https://www.linkedin.com/comm/jobs/search/?currentJobId=3712345678&keywords=x",
            "https://www.linkedin.com/jobs/view/3712345678",
            "3712345678",
        ),
        (
            "stepstone",
            "https://www.stepstone.de/stellenangebote--Android-Dev-Berlin-Acme--9900101-inline.html"
            "?cid=newsletter",
            "https://www.stepstone.de/stellenangebote--Android-Dev-Berlin-Acme--9900101-inline.html",
            "9900101",
        ),
        (
            "stepstone",
            "https://www.stepstone.de/r?u=https%3A%2F%2Fwww.stepstone.de%2Fstellenangebote--"
            "Android-Dev--9900101-inline.html&t=abc",
            "https://www.stepstone.de/stellenangebote--Android-Dev--9900101-inline.html",
            "9900101",
        ),
        (
            "stepstone",
            "https://www.stepstone.at/stellenangebote--Android-Dev-Wien--9900777-inline.html",
            "https://www.stepstone.at/stellenangebote--Android-Dev-Wien--9900777-inline.html",
            "9900777",
        ),
        (
            "xing",
            "https://www.xing.com/jobs/berlin-senior-android-engineer-99001234?ijt=jb_18&sc_o=x",
            "https://www.xing.com/jobs/berlin-senior-android-engineer-99001234",
            "99001234",
        ),
    ],
)
def test_a_portal_job_link_is_rebuilt_from_its_job_id(portal, url, canonical, job_id) -> None:
    link = links.portal_job_link(portal, url)

    assert (link.url, link.job_id) == (canonical, job_id)
    assert "?" not in link.url  # no tracking or sign-in token survives


@pytest.mark.parametrize(
    "url",
    [
        "http://www.linkedin.com/comm/jobs/view/3712345678",  # not https
        "https://www.linkedin.com.evil.example/jobs/view/3712345678",  # look-alike domain
        "https://evil.example/?u=https://www.linkedin.com/jobs/view/3712345678",  # off-domain
        "https://user:pw@www.linkedin.com/jobs/view/3712345678",  # credentials in the link
        "https://www.linkedin.com:8443/jobs/view/3712345678",  # unusual port
        "https://www.linkedin.com/comm/psettings/email-unsubscribe?midToken=x",  # not a job
        "https://www.linkedin.com/jobs/view/../../feed/3712345678x",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "https://127.0.0.1/jobs/view/3712345678",
        "",
        None,
    ],
)
def test_other_links_are_not_job_links(url) -> None:
    assert links.portal_job_link("linkedin", url) is None


def test_general_links_must_be_public_https_and_lose_their_tracking() -> None:
    assert (
        links.public_https_url("https://jobs.example.com/role/7?utm_source=x&id=7&gh_src=y#apply")
        == "https://jobs.example.com/role/7?id=7"
    )
    for bad in (
        "http://jobs.example.com/role/7",
        "https://localhost/role",
        "https://intranet/role",
        "https://10.0.0.5/role",
        "https://[::1]/role",
        "https://jobs.internal/role",
        "https://jobs.example.com/a b",
        "ftp://jobs.example.com/x",
        "https://" + "a" * 2_100 + ".example.com/",
    ):
        assert links.public_https_url(bad) is None, bad


def test_a_pasted_portal_link_is_recognised() -> None:
    portal, link = links.detect_portal_job(
        "https://www.xing.com/jobs/berlin-senior-android-engineer-99001234?sc_o=share"
    )

    assert portal == "xing" and link.job_id == "99001234"
    assert links.detect_portal_job("https://jobs.example.com/role/7") is None


# ---------------------------------------------------------------- which portal, which mail


@pytest.mark.parametrize(
    ("sender", "portal"),
    [
        ("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", "linkedin"),
        ("jobs-noreply@EM.LinkedIn.com", "linkedin"),
        ("Stepstone JobAgent <jobagent@stepstone.de>", "stepstone"),
        ("jobagent@email.stepstone.at", "stepstone"),
        ("XING Jobs <jobs@mail.xing.com>", "xing"),
        ("Evil <jobalerts@linkedin.com.evil.example>", None),
        ("jobalerts@notlinkedin.com", None),
        ('"jobs@xing.com" <phisher@evil.example>', None),
        ("recruiter@nordlicht-mobility.example", None),
        ("", None),
    ],
)
def test_the_portal_is_decided_by_the_sender_domain_only(sender, portal) -> None:
    assert alerts.detect_portal(sender, "New jobs on LinkedIn, Stepstone and XING") == portal


def test_the_interface_matches_the_contract() -> None:
    # P9 added Indeed (docs/design/prompts/P9-daily-new-jobs.md, step 4).
    assert alerts.Portal.__args__ == ("linkedin", "stepstone", "xing", "indeed")
    assert [f.name for f in fields(AlertEmail)] == [
        "message_id",
        "sender",
        "subject",
        "received_at",
        "html",
        "text",
    ]
    assert [f.name for f in fields(AlertImportResult)][:3] == ["created", "updated", "skipped"]
    assert AlertImportResult(1, 2, 3) == AlertImportResult(created=1, updated=2, skipped=3)


@pytest.mark.parametrize(
    "subject",
    [
        "Your application was sent to Nordlicht Mobility",
        "Thanks for applying to Kranich Health",
        "Deine Bewerbung bei Nordlicht Mobility GmbH",
        "Ihre Bewerbung wurde übermittelt",
    ],
)
def test_an_application_confirmation_is_not_a_job_alert(subject) -> None:
    assert alerts.is_application_mail(subject)
    assert not alerts.is_application_mail("“Senior Android Engineer”: 3 new jobs in Berlin")


# ---------------------------------------------------------------- parsers on the fixtures

LINKEDIN_EN = [
    (
        "Senior Android Engineer",
        "Nordlicht Mobility",
        "Berlin, Germany (Hybrid)",
        "https://www.linkedin.com/jobs/view/9900000001",
    ),
    (
        "Android Developer",
        "Kranich Health",
        "Hamburg, Germany (Remote)",
        "https://www.linkedin.com/jobs/view/9900000002",
    ),
    (
        "Staff Mobile Engineer",
        "Tidewater Labs",
        "Germany (Remote)",
        "https://www.linkedin.com/jobs/view/9900000003",
    ),
]
LINKEDIN_DE = [
    (
        "Senior Android Engineer",
        "Nordlicht Mobility",
        "Berlin, Deutschland (Hybrid)",
        "https://www.linkedin.com/jobs/view/9900000001",
    ),
    (
        "Android Entwickler (m/w/d)",
        "Quellwasser Software GmbH",
        "Berlin, Deutschland",
        "https://www.linkedin.com/jobs/view/9900000004",
    ),
]
STEPSTONE = "https://www.stepstone.de/stellenangebote--"
STEPSTONE_DE = [
    (
        "Senior Android Engineer (m/w/d)",
        "Nordlicht Mobility GmbH",
        "Berlin",
        f"{STEPSTONE}Senior-Android-Engineer-m-w-d-Berlin-Nordlicht-Mobility-GmbH--9900101"
        "-inline.html",
    ),
    (
        "Android Entwickler (m/w/d) Kotlin",
        "Brückenbau Systems GmbH",
        "Berlin",
        f"{STEPSTONE}Android-Entwickler-m-w-d-Kotlin-Berlin-Brueckenbau-Systems-GmbH--9900102"
        "-inline.html",
    ),
    (
        "Mobile Engineer Android (w/m/d)",
        "Fernglas Media GmbH",
        "Potsdam",
        f"{STEPSTONE}Mobile-Engineer-Android-w-m-d-Potsdam-Fernglas-Media-GmbH--9900103"
        "-inline.html",
    ),
]
STEPSTONE_EN = [
    ("Senior Android Engineer", "Alpenblick Apps AG", "Munich", None),
    ("Android Engineer (Kotlin)", "Wolkenlos Travel GmbH", "Berlin", None),
]
XING_DE = [
    (
        "Senior Android Engineer (m/w/d)",
        "Nordlicht Mobility GmbH",
        "Berlin",
        "https://www.xing.com/jobs/berlin-senior-android-engineer-99001234",
    ),
    (
        "Android Developer (m/w/d)",
        "Kranich Health GmbH",
        "Hamburg · Homeoffice",
        "https://www.xing.com/jobs/hamburg-android-developer-99001235",
    ),
]
XING_EN = [
    (
        "Lead Android Engineer",
        "Fernglas Media GmbH",
        "Berlin",
        "https://www.xing.com/jobs/berlin-lead-android-engineer-99001236",
    ),
    (
        "Senior Android Engineer (m/w/d)",
        "Nordlicht Mobility GmbH",
        "Berlin",
        "https://www.xing.com/jobs/berlin-senior-android-engineer-99001234",
    ),
]


@pytest.mark.parametrize(
    ("name", "part", "expected"),
    [
        ("linkedin_alert_en", "html", LINKEDIN_EN),
        ("linkedin_alert_en", "text", LINKEDIN_EN),
        ("linkedin_alert_de", "html", LINKEDIN_DE),
        ("linkedin_alert_de", "text", LINKEDIN_DE),
        ("stepstone_jobagent_de", "html", STEPSTONE_DE),
        ("stepstone_jobagent_de", "text", STEPSTONE_DE),
        ("stepstone_jobagent_en", "html", STEPSTONE_EN),
        ("stepstone_jobagent_en", "text", STEPSTONE_EN),
        ("xing_alert_de", "html", XING_DE),
        ("xing_alert_de", "text", XING_DE),
        ("xing_alert_en", "text", XING_EN),
    ],
)
def test_the_parsers_read_title_company_location_and_link(name, part, expected) -> None:
    assert _cards(name, part) == expected


def test_every_portal_has_a_german_and_an_english_fixture() -> None:
    alert_fixtures = [e for e in MANIFEST.values() if e["kind"] == "job_alert"]

    assert {(e["portal"], e["language"]) for e in alert_fixtures} == {
        (portal, language) for portal in alerts.PORTALS for language in ("de", "en")
    }
    assert set(alert_parsers.PARSERS) == set(alerts.PORTALS)


def test_hostile_markup_never_becomes_a_card_or_a_link() -> None:
    html = _part("linkedin_alert_en", "html")
    assert "javascript:alert(1)" in html and "linkedin.com.evil.example" in html  # it is there
    assert "<script>" in html and "http://www.linkedin.com/comm/jobs/view/9900000008" in html

    cards = alert_parsers.parse_linkedin(html)

    assert len(cards) == 3 and not any("Evil" in (c.company or "") for c in cards)
    text = " ".join(f"{c.title} {c.company} {c.location} {c.link.url}" for c in cards)
    assert "script" not in text.lower() and "evil" not in text.lower()
    assert "9900000008" not in text and "9900000009" not in text
    assert "otpToken" not in text and "fxSECRET" not in text and "trackingId" not in text


def test_a_card_whose_link_cannot_be_verified_is_kept_without_it_and_flagged() -> None:
    tracked = alert_parsers.parse_stepstone(_part("stepstone_jobagent_en", "html"))
    assert [(c.link, c.link_status) for c in tracked] == [(None, "unresolved")] * 2

    off_domain = (
        "Senior Android Engineer\nEvil Corp\nBerlin\nView job: https://evil.example/job/1\n\n"
        "Android Developer\nKranich Health\nHamburg\n"
        "View job: https://www.linkedin.com/comm/jobs/view/9900000002/?trk=x\n"
    )
    cards = alert_parsers.parse_linkedin("", off_domain)
    assert [(c.company, c.link_status) for c in cards] == [
        ("Evil Corp", "rejected"),
        ("Kranich Health", "ok"),
    ]
    assert cards[0].link is None


def test_unreadable_or_empty_mail_gives_no_cards() -> None:
    assert alert_parsers.parse_alert("xing", "", "") == []
    assert alert_parsers.parse_alert("xing", "<<<not html", "") == []
    assert alert_parsers.parse_alert("xing", "<p>Hello, no jobs today.</p>", "Hello") == []
    # A newsletter from the portal's domain: a link and a line of text are not a job card.
    newsletter = '<a href="https://www.xing.com/news/article-1">Five career tips</a><p>News</p>'
    assert alert_parsers.parse_xing(newsletter) == []


def test_a_huge_mail_is_cut_off_at_a_bounded_number_of_cards() -> None:
    block = (
        "Android Engineer {n}\nAcme GmbH\nBerlin\n"
        "View job: https://www.linkedin.com/comm/jobs/view/99100{n:05d}\n\n"
    )
    text = "".join(block.format(n=n) for n in range(500))

    assert len(alert_parsers.parse_linkedin("", text)) == alert_parsers.MAX_CARDS


# ---------------------------------------------------------------- opt-in and import


@pytest.fixture
def db(app_db):
    return app_db


def _listings() -> list[JobListing]:
    with repo.session_scope() as session:
        return list(session.exec(select(JobListing).order_by(JobListing.id)).all())


def test_nothing_is_imported_without_that_portals_own_opt_in(db) -> None:
    with use_user(ALICE):
        assert [alerts.alerts_enabled(p) for p in alerts.PORTALS] == [False, False, False, False]
        service.set_alert_opt_in("xing", True)

        assert alerts.alerts_enabled("xing") and not alerts.alerts_enabled("linkedin")
        with pytest.raises(AlertsNotEnabledError) as refused:
            alerts.import_alert("linkedin", _email("linkedin_alert_en"))
        assert refused.value.code == "alerts_not_enabled"
        assert alerts.import_alert("xing", _email("xing_alert_de")).created == 2

        service.set_alert_opt_in("xing", False)
        assert not alerts.alerts_enabled("xing")
        with pytest.raises(AlertsNotEnabledError):
            alerts.import_alert("xing", _email("xing_alert_en"))
    with use_user(BOB):
        assert not alerts.alerts_enabled("xing")  # an opt-in belongs to one user
    assert not alerts.alerts_enabled("facebook")


def test_import_stores_labelled_listings_and_is_idempotent_per_message(db) -> None:
    with use_user(ALICE):
        service.set_alert_opt_in("linkedin", True)

        first = alerts.import_alert("linkedin", _email("linkedin_alert_en"))
        again = alerts.import_alert("linkedin", _email("linkedin_alert_en"))

    assert (first.created, first.updated, first.skipped) == (3, 0, 0)
    assert again.already_imported and (again.created, again.updated) == (0, 0)
    assert again.skipped == 3
    rows = _listings()
    assert len(rows) == 3 and len(first.listing_ids) == 3
    row = rows[0]
    assert (row.user_id, row.provider, row.source_kind) == (ALICE.id, "linkedin", "imported_alert")
    assert (row.data_origin, row.provider_job_id) == ("live", "9900000001")
    assert row.canonical_url == "https://www.linkedin.com/jobs/view/9900000001"
    assert (row.title, row.company, row.remote) == (
        "Senior Android Engineer",
        "Nordlicht Mobility",
        "hybrid",
    )
    assert row.description == "" and row.posted_at is None and row.language is None
    assert row.first_seen_at.replace(tzinfo=UTC) == datetime(2026, 11, 27, 7, 2, tzinfo=UTC)
    assert row.saved_job_id is None  # an alert never creates or moves a board card
    with repo.session_scope() as session:
        assert repo.list_jobs(session) == []
        assert len(session.exec(select(AlertImport)).all()) == 1


def test_the_same_job_in_a_later_mail_updates_its_listing(db) -> None:
    with use_user(ALICE):
        service.set_alert_opt_in("linkedin", True)
        alerts.import_alert("linkedin", _email("linkedin_alert_en"))

        later = alerts.import_alert("linkedin", _email("linkedin_alert_de"))

    assert (later.created, later.updated) == (1, 1)
    rows = _listings()
    assert len(rows) == 4
    repeated = rows[0]
    assert repeated.seen_count == 2 and repeated.location == "Berlin, Deutschland (Hybrid)"
    assert repeated.last_seen_at > repeated.first_seen_at


def test_only_text_and_verified_links_are_kept_from_a_mail(db) -> None:
    with use_user(ALICE):
        service.set_alert_opt_in("linkedin", True)
        service.set_alert_opt_in("stepstone", True)
        alerts.import_alert("linkedin", _email("linkedin_alert_en"))
        flagged = alerts.import_alert("stepstone", _email("stepstone_jobagent_en"))

    assert flagged.created == 2 and flagged.flagged == 2
    rows = _listings()
    stored = json.dumps([row.model_dump(mode="json") for row in rows])
    for secret in ("fxSECRET", "otpToken", "midToken", "trackingId", "c0ffee", "<", "evil"):
        assert secret not in stored
    unresolved = [row for row in rows if row.provider == "stepstone"]
    assert {(r.canonical_url, r.link_status) for r in unresolved} == {(None, "unresolved")}
    assert all(r.provider_job_id.startswith("nolink-") for r in unresolved)
    # The record of the imported message keeps counts and ids, never the body.
    assert "html" not in AlertImport.model_fields and "text" not in AlertImport.model_fields
    assert "subject" not in AlertImport.model_fields and "sender" not in AlertImport.model_fields


def test_mail_that_is_not_this_portals_job_alert_is_not_imported(db) -> None:
    with use_user(ALICE):
        service.set_alert_opt_in("linkedin", True)

        confirmation = alerts.import_alert("linkedin", _email("linkedin_application_en"))
        wrong_sender = alerts.import_alert("linkedin", _email("xing_alert_de"))

        assert (confirmation.created, confirmation.reason) == (0, "not_an_alert")
        assert (wrong_sender.created, wrong_sender.reason) == (0, "sender_mismatch")
        with pytest.raises(InvalidInputError):
            alerts.import_alert("linkedin", _email("linkedin_alert_en", message_id="  "))
        with pytest.raises(InvalidInputError):
            alerts.import_alert("monster", _email("linkedin_alert_en"))
    assert _listings() == []


def test_each_user_has_their_own_imported_alerts(db) -> None:
    for user in (ALICE, BOB):
        with use_user(user):
            service.set_alert_opt_in("xing", True)
            assert alerts.import_alert("xing", _email("xing_alert_de")).created == 2

    with use_user(ALICE):
        mine = service.list_listings(source_kind="imported_alert")
    assert mine.total == 2 and len(_listings()) == 4


# ---------------------------------------------------------------- Indeed (P9)


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            "https://de.indeed.com/rc/clk?jk=a1b2c3d4e5f60001&from=ja&tk=fxTK",
            "https://de.indeed.com/viewjob?jk=a1b2c3d4e5f60001",
        ),
        (
            "https://www.indeed.com/viewjob?jk=A1B2C3D4E5F60003&alid=fx",
            "https://www.indeed.com/viewjob?jk=a1b2c3d4e5f60003",
        ),
        (
            "https://uk.indeed.com/m/viewjob?jk=0123456789abcdef",
            "https://uk.indeed.com/viewjob?jk=0123456789abcdef",
        ),
        # A link with a job key on another Indeed host is rebuilt on www.indeed.com.
        (
            "https://click.indeed.com/viewjob?jk=0123456789abcdef",
            "https://www.indeed.com/viewjob?jk=0123456789abcdef",
        ),
    ],
)
def test_an_indeed_job_link_is_rebuilt_from_its_job_key(url, canonical) -> None:
    link = links.portal_job_link("indeed", url)
    assert link is not None and link.url == canonical and link.job_id in canonical


@pytest.mark.parametrize(
    "url",
    [
        "http://de.indeed.com/viewjob?jk=a1b2c3d4e5f60001",  # not https
        "https://de.indeed.com.evil.example/viewjob?jk=a1b2c3d4e5f60001",  # look-alike
        "https://de.indeed.com/viewjob?jk=not-a-key",  # no 16-hex job key
        "https://de.indeed.com/cmp/Nordlicht?jk=a1b2c3d4e5f60001",  # a company page
        "https://secure.indeed.com/settings/notifications",
    ],
)
def test_other_indeed_links_are_not_job_links(url) -> None:
    assert links.portal_job_link("indeed", url) is None


@pytest.mark.parametrize(
    ("sender", "portal"),
    [
        ("Indeed <alert@indeed.com>", "indeed"),
        ("Indeed <donotreply@indeedemail.com>", "indeed"),
        ("jobs@mail.indeedmail.com", "indeed"),
        ("Indeed <alert@indeed.com.evil.example>", None),
        ("alert@notindeed.com", None),
    ],
)
def test_indeed_alerts_are_recognised_by_the_domains_indeed_names(sender, portal) -> None:
    assert alerts.detect_portal(sender, "2 new jobs") == portal


@pytest.mark.parametrize("part", ["html", "text"])
def test_the_indeed_parser_reads_german_and_english_alerts(part) -> None:
    assert _cards("indeed_alert_de", part) == [
        (
            "Senior Android Engineer (m/w/d)",
            "Nordlicht Mobility GmbH",
            "Berlin",
            "https://de.indeed.com/viewjob?jk=a1b2c3d4e5f60001",
        ),
        (
            "Android Entwickler (m/w/d)",
            "Quellwasser Software GmbH",
            "10115 Berlin",
            "https://de.indeed.com/viewjob?jk=a1b2c3d4e5f60002",
        ),
    ]
    assert _cards("indeed_alert_en", part) == [
        (
            "Senior Android Engineer",
            "Nordlicht Mobility",
            "Berlin",
            "https://www.indeed.com/viewjob?jk=a1b2c3d4e5f60001",
        ),
        (
            "Lead Mobile Engineer (Android)",
            "Tidewater Labs",
            "Remote in Germany",
            "https://www.indeed.com/viewjob?jk=a1b2c3d4e5f60003",
        ),
    ]


def test_indeed_alerts_need_their_own_opt_in_and_keep_no_body(db) -> None:
    with use_user(ALICE):
        service.set_alert_opt_in("linkedin", True)
        with pytest.raises(AlertsNotEnabledError):
            alerts.import_alert("indeed", _email("indeed_alert_de"))

        service.set_alert_opt_in("indeed", True)
        first = alerts.import_alert("indeed", _email("indeed_alert_de"))
        second = alerts.import_alert("indeed", _email("indeed_alert_en"))
        again = alerts.import_alert("indeed", _email("indeed_alert_de"))

    assert (first.created, first.updated) == (2, 0)
    assert (second.created, second.updated) == (1, 1)  # the same job key: one listing
    assert again.already_imported and again.created == 0
    rows = [row for row in _listings() if row.provider == "indeed"]
    assert {r.source_kind for r in rows} == {"imported_alert"}
    # The job in both mails keeps the link of the later one.
    assert {r.canonical_url for r in rows} == {
        "https://www.indeed.com/viewjob?jk=a1b2c3d4e5f60001",
        "https://de.indeed.com/viewjob?jk=a1b2c3d4e5f60002",
        "https://www.indeed.com/viewjob?jk=a1b2c3d4e5f60003",
    }
    stored = json.dumps([row.model_dump(mode="json") for row in rows])
    for part in ("fxTK", "fxALID", "fxQD", "from=ja", "Abmelden", "Ihre Suche", "<"):
        assert part not in stored
    # Only title, company, location and the link are kept: no description from the mail.
    assert all(row.description == "" for row in rows)
