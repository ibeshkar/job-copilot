# What: the Gmail search queries the sync uses to find job-application mail, built from fixed
#       phrase lists plus the user's date window.
# Why: the mailbox is searched, not read end to end: only messages that match one of these
#      queries are ever opened. The queries are constants (German and English) combined with
#      dates the server formats itself and the job portals' sender domains from discovery's
#      own constant list, so nothing from an email or a free-text field can change what is
#      searched.
# Used by: app/gmail/sync.py, app/gmail/fixture_client.py (evaluates the same syntax),
#          tests/test_gmail_sync.py.
#
# Syntax used (Gmail search operators): `in:sent`, `-in:sent`, `{a b}` = a OR b,
# `"exact phrase"`, `from:domain`, `after:` / `before:` with Unix seconds (dates in the query
# would be read as Pacific time).

import re
from datetime import UTC, date, datetime, time

# Applications the user sent.
_SENT = (
    '"Bewerbung als"',
    '"Bewerbung um"',
    '"Bewerbung für"',
    '"Bewerbung auf"',
    "Initiativbewerbung",
    '"meine Bewerbung"',
    '"bewerbe ich mich"',
    '"application for"',
    '"job application"',
    '"applying for"',
    '"my application"',
    '"writing to apply"',
)
# Receipts and other replies about an application the user made (also portal receipts such as
# LinkedIn's "Your application was sent to …").
_RECEIPTS = (
    '"Ihre Bewerbung"',
    '"Ihrer Bewerbung"',
    '"deine Bewerbung"',
    "Eingangsbestätigung",
    "Bewerbungseingang",
    '"your application"',
    '"application received"',
    '"thank you for applying"',
    '"thanks for applying"',
)
# Stage changes whose wording is specific enough on its own.
_OUTCOMES = (
    "Vorstellungsgespräch",
    '"Einladung zum Gespräch"',
    "Kennenlerngespräch",
    "Absage",
    "Vertragsangebot",
    "Arbeitsvertrag",
    '"interview invitation"',
    '"offer of employment"',
    '"job offer"',
)
# Everyday words that only count next to a word about applications.
_GENERIC_OUTCOMES = ("interview", "leider", "unfortunately", "offer", "Zusage", "Angebot")
_APPLICATION_WORDS = ("Bewerbung", "application", "Stelle", "position", "candidacy")
# Applicant-tracking systems that confirm portal applications by email.
_ATS_SENDERS = (
    "greenhouse-mail.io",
    "greenhouse.io",
    "lever.co",
    "myworkday.com",
    "myworkdayjobs.com",
    "personio.de",
    "personio.com",
    "smartrecruiters.com",
    "join.com",
    "recruitee.com",
    "workable.com",
    "ashbyhq.com",
    "softgarden.io",
    "successfactors.com",
    "successfactors.eu",
    "icims.com",
    "teamtailor.com",
)
_DOMAIN = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+$")


def alert_sender_domains(portals: tuple[str, ...]) -> tuple[str, ...]:
    """The sender domains of the given job portals, from discovery's own list.

    Discovery decides what a portal's alert address is (`app.discovery.alerts.detect_portal`
    reads the same `ALERT_SENDER_DOMAINS`), so the search asks for exactly the domains discovery
    will accept, including a portal's country domains (stepstone.at, .be, .nl, …). There is
    no second list here. Without the discovery package nothing is searched for.
    """
    try:
        from app.discovery.links import ALERT_SENDER_DOMAINS
    except ImportError:
        return ()
    found: list[str] = []
    for portal in sorted(portals):
        for domain in ALERT_SENDER_DOMAINS.get(portal, ()):
            if _DOMAIN.match(domain) and domain not in found:
                found.append(domain)
    return tuple(found)


def _any(terms: tuple[str, ...]) -> str:
    return "{" + " ".join(terms) + "}"


def _senders(domains: tuple[str, ...]) -> str:
    return "{" + " ".join(f"from:{domain}" for domain in domains) + "}"


def epoch(day: date) -> int:
    """Midnight UTC of `day` as Unix seconds."""
    return int(datetime.combine(day, time.min, tzinfo=UTC).timestamp())


def build_queries(
    after: date, before: date | None, alert_portals: tuple[str, ...] = ()
) -> list[str]:
    """The search queries for one sync window, in the order they are run.

    Args:
        after: first day of the window (inclusive).
        before: day after the last day of the window, or None for "until now".
        alert_portals: portals whose job alerts the user imports into discovery. Their
            senders are searched only then.
    """
    window = f" after:{epoch(after)}" + (f" before:{epoch(before)}" if before else "")
    queries = [
        f"in:sent {_any(_SENT)}",
        f"-in:sent {_any(_RECEIPTS)}",
        f"-in:sent {_any(_OUTCOMES)}",
        f"-in:sent {_any(_GENERIC_OUTCOMES)} {_any(_APPLICATION_WORDS)}",
        f"-in:sent {_senders(_ATS_SENDERS)}",
    ]
    known = alert_sender_domains(alert_portals)
    if known:
        queries.append(f"-in:sent {_senders(known)}")
    return [query + window for query in queries]
