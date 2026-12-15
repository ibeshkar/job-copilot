# What: the door through which job-alert emails enter discovery (LinkedIn, Stepstone, XING,
#       Indeed): which portal an email is
#       from, whether the user allowed importing that portal's alerts, and the import itself.
# Why: the mailbox sync (app/gmail/) finds the emails; discovery owns what they mean. An
#      alert is a list of suggested roles and never an application: importing one creates
#      listings labelled "imported_alert" and touches no board card. Each portal has its own
#      opt-in, the same message is imported once, and no email body is stored or sent to a
#      model: only title, company, location and a verified link per job are kept.
# Used by: app/gmail/ (mailbox sync), app/discovery/service.py (fixture import), tests.

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.db import repo
from app.discovery import alert_parsers, derive, links
from app.discovery.adapters.base import RawListing
from app.discovery.errors import AlertsNotEnabledError
from app.discovery.models import AlertImport, SourceState
from app.identity import current_user_id
from app.utils.errors import InvalidInputError
from app.utils.logging import get_logger

logger = get_logger(__name__)

Portal = Literal["linkedin", "stepstone", "xing", "indeed"]
PORTALS: tuple[Portal, ...] = ("linkedin", "stepstone", "xing", "indeed")
MESSAGE_ID_MAX_CHARS = 300

# Subjects of mails about an application the user already sent. They come from the same
# sender domains but are evidence for the board (the mailbox sync's job), not job alerts.
_APPLICATION_SUBJECT = re.compile(
    r"\b(your application|application (was|has been) (sent|submitted|viewed|received)|"
    r"you applied|thanks? for applying|thank you for applying|deine bewerbung|ihre bewerbung|"
    r"bewerbung (wurde|ist|bei|als|fur)|bewerbungseingang|eingangsbestatigung)\b"
)


@dataclass(frozen=True)
class AlertEmail:
    """One job-alert email as the mailbox sync hands it over."""

    message_id: str  # provider message id (used for idempotency)
    sender: str  # the From address
    subject: str
    received_at: datetime  # timezone-aware
    html: str  # may be ""
    text: str  # may be ""


@dataclass(frozen=True)
class AlertImportResult:
    """What importing one email did. `created`, `updated` and `skipped` count job cards."""

    created: int = 0
    updated: int = 0
    skipped: int = 0
    # Extras for the caller's log or UI; the three counts above are the contract.
    listing_ids: tuple[int, ...] = ()
    flagged: int = 0  # cards kept without a usable link
    already_imported: bool = False
    reason: str = ""  # why nothing was imported: "not_an_alert" | "sender_mismatch" | ""


def detect_portal(sender: str, subject: str) -> Portal | None:
    """The portal an email is from, by the sender's domain only. Pure.

    "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>" → "linkedin";
    "jobagent@stepstone.de" → "stepstone"; "news@mail.xing.com" → "xing";
    "alert@indeed.com" or "donotreply@indeedemail.com" → "indeed".
    A look-alike such as "x@linkedin.com.evil.example" → None. The subject is not used to
    decide the portal (see `is_application_mail` for what the subject is good for).
    """
    del subject  # part of the interface; the decision is by sender domain only
    address = parseaddr(sender or "")[1].strip().lower()
    if address.count("@") != 1:
        return None
    domain = address.split("@", 1)[1].rstrip(".")
    for portal in PORTALS:
        if links.host_in(domain, links.ALERT_SENDER_DOMAINS[portal]):
            return portal
    return None


def is_application_mail(subject: str) -> bool:
    """True if the subject is about an application already sent (not a job alert).

    The portals send both kinds from the same domain. `import_alert` skips these, so a
    confirmation is never turned into a "new job"; the mailbox sync can use the same check
    to route such a message to the board instead.
    """
    return _APPLICATION_SUBJECT.search(derive.fold(subject or "")) is not None


def alerts_enabled(portal: Portal) -> bool:
    """The current user's independent opt-in for importing that portal's job alerts."""
    if portal not in PORTALS:
        return False
    with repo.session_scope() as session:
        row = session.exec(
            select(SourceState).where(
                SourceState.user_id == current_user_id(),
                SourceState.source == portal,
                SourceState.scope == "",
            )
        ).first()
        return bool(row and row.alerts_enabled)


def _card_id(card: alert_parsers.AlertCard) -> str:
    """The portal's job id, or a stable hash of the card when its link could not be read."""
    if card.link is not None:
        return card.link.job_id
    basis = "|".join(derive.fold(x or "") for x in (card.title, card.company, card.location))
    return "nolink-" + hashlib.sha256(basis.encode()).hexdigest()[:24]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def import_alert(
    portal: Portal, email: AlertEmail, *, data_origin: str = "live", backfill: bool = False
) -> AlertImportResult:
    """Import the jobs of one alert email as listings labelled "imported_alert".

    Idempotent per `email.message_id`: a second call for the same message changes nothing.
    The same job in a later email updates its listing (`updated`). No board card is created
    or moved, nothing is fetched, and the email body is not stored.

    `backfill`: the mailbox sync says this email belongs to the backlog (the first import,
    or older than it). Its jobs are marked `alert_backfill` and never count as "New".

    Raises:
        AlertsNotEnabledError: the user has not opted in for this portal.
        InvalidInputError: unknown portal or an empty message id.
    """
    if portal not in PORTALS:
        raise InvalidInputError({"portal": "Unknown portal."})
    message_id = (email.message_id or "").strip()
    if not message_id or len(message_id) > MESSAGE_ID_MAX_CHARS:
        raise InvalidInputError({"message_id": "The message has no usable id."})
    if not alerts_enabled(portal):
        raise AlertsNotEnabledError(f"alert import for {portal} is off")
    if detect_portal(email.sender, email.subject) != portal:
        logger.warning("Alert import skipped: sender is not a %s address", portal)
        return AlertImportResult(reason="sender_mismatch")
    if is_application_mail(email.subject):
        return AlertImportResult(reason="not_an_alert")

    try:
        return _import(portal, email, message_id, data_origin, backfill)
    except IntegrityError:
        # Two syncs handled the same message at once; the other one stored it.
        return AlertImportResult(already_imported=True)


def _import(portal: str, email: AlertEmail, message_id: str, data_origin: str, backfill: bool):
    """Parse and store one alert in a single transaction (all of it or nothing)."""
    from app.discovery import service

    user_id = current_user_id()
    received = _aware(email.received_at)
    with repo.session_scope() as session:
        seen = session.exec(
            select(AlertImport).where(
                AlertImport.user_id == user_id,
                AlertImport.portal == portal,
                AlertImport.message_id == message_id,
            )
        ).first()
        if seen is not None:
            count = seen.created + seen.updated + seen.skipped
            return AlertImportResult(skipped=count, already_imported=True)

        cards = alert_parsers.parse_alert(portal, email.html or "", email.text or "")
        created = updated = flagged = 0
        ids: list[int] = []
        handled: set[str] = set()
        for card in cards:
            card_id = _card_id(card)
            if card_id in handled:
                continue
            handled.add(card_id)
            raw = RawListing(
                provider=portal,
                provider_job_id=card_id,
                title=card.title,
                company=card.company,
                location=card.location,
                remote=card.remote,
                seniority=derive.seniority(card.title),
                canonical_url=card.link.url if card.link else None,
                link_status=card.link_status,
                data_origin=data_origin,
            )
            row, was_created = service.upsert_listing(
                session, raw, source_kind="imported_alert", seen_at=received
            )
            if backfill and not row.alert_backfill:
                row.alert_backfill = True  # in the backlog once: known before tracking began
                session.add(row)
            created += was_created
            updated += not was_created
            flagged += card.link is None
            ids.append(row.id)
        skipped = len(cards) - len(handled)
        session.add(
            AlertImport(
                user_id=user_id,
                portal=portal,
                message_id=message_id,
                received_at=received,
                data_origin=data_origin,
                created=created,
                updated=updated,
                skipped=skipped,
                listing_ids_json=json.dumps(list(dict.fromkeys(ids))),
            )
        )
    logger.info("Imported %s alert: %d new, %d updated", portal, created, updated)
    return AlertImportResult(created, updated, skipped, tuple(ids), flagged)
