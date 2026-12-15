# What: the mailbox sync engine: the read-only preview, the import (a full sync of the chosen
#       window) and the incremental sync that follows new mail, each resumable from a
#       persisted cursor.
# Why: mail arrives late, twice, out of order, and servers restart mid-sync. The engine keeps
#      three promises:
#      1. Consistency: a card move, its evidence row and the sync checkpoint are committed in
#         ONE database transaction per batch. A crash leaves either all of them or none.
#      2. Idempotency: a message that was processed is never processed again (unique evidence
#         row per message, and the board refuses the same `gmail:<id>` twice).
#      3. Order: evidence is applied oldest first, so the application creates the card before
#         the invitation that answers it, whatever order Gmail lists them in.
# Used by: app/gmail/service.py (runs and the scheduler), tests/test_gmail_sync.py,
#          tests/test_gmail_acceptance.py.
#
# Cursor (on GmailAccount):
#   full sync    sync_phase "listing"  → listing_query_index + listing_page_token (per page)
#                sync_phase "applying" → the evidence rows still "pending"
#                done                  → history_id = the mailbox position when listing began
#   incremental  history_id (+ history_page_token between pages); HTTP 404 on history means the
#                cursor expired → a full sync bounded to the days since the last success.

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from inspect import signature

from sqlalchemy import or_, update
from sqlmodel import Session, select

from app import config as C
from app.companies.service import refresh_job_domain
from app.config import get_settings
from app.db import repo
from app.db.models import Job, JobStatus
from app.gmail import clock
from app.gmail.classify import (
    INTERVIEW_INVITATION,
    JOB_ALERT,
    KIND_LABELS,
    OTHER,
    Classification,
    MailFacts,
    classify,
)
from app.gmail.client import GmailClient, MailMessage
from app.gmail.errors import (
    GmailReconnectNeededError,
    HistoryExpiredError,
    ImportRequiredError,
    MessageGoneError,
)
from app.gmail.interview_time import InterviewTime, find_interview_time
from app.gmail.match import (
    ACTION_CREATE,
    ACTION_IGNORE,
    ACTION_MOVE,
    ACTION_REVIEW,
    Card,
    Evidence,
    Plan,
    match,
    plan,
)
from app.gmail.models import (
    INTERVIEW_PROPOSED,
    OUTCOME_LINKED,
    OUTCOME_MOVED,
    OUTCOME_PENDING,
    OUTCOME_REVIEW,
    PHASE_APPLYING,
    PHASE_IDLE,
    PHASE_LISTING,
    SUBJECT_MAX_CHARS,
    GmailAccount,
    GmailEvidence,
    GmailReviewItem,
    aware,
)
from app.gmail.queries import build_queries
from app.gmail.store import require_connected
from app.identity import current_user_id
from app.services import board
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import AppError
from app.utils.logging import get_logger
from app.validation import validators as V

logger = get_logger(__name__)

PAGE_SIZE = 50  # messages.list page size
HISTORY_PAGE_SIZE = 100
APPLY_BATCH = 25  # evidence rows matched per transaction during an import
LEASE = timedelta(minutes=10)
PREVIEW_DEFAULT_LIMIT = 200
PREVIEW_MAX_LIMIT = 500

ProgressFn = Callable[[str], None]


@dataclass
class SyncResult:
    """What a sync did. Stored as the run's result and shown to the user."""

    ok: bool = True
    mode: str = ""  # "full" | "incremental" | "fallback_full" | "busy"
    data_origin: str = ""
    scanned: int = 0  # messages whose headers were read
    bodies_read: int = 0  # candidate messages whose body was read (never stored)
    stored: int = 0  # evidence rows added
    duplicates: int = 0  # deliveries skipped because the message was already processed
    cards_created: int = 0
    cards_moved: int = 0
    linked: int = 0  # linked to a card without moving it
    review_added: int = 0
    alerts_imported: int = 0  # job-alert emails handed to discovery
    complete: bool = True  # False: more remains; the next sync continues from the cursor
    message: str = ""


@dataclass(frozen=True)
class Inspected:
    """A job-related message after classification. The body is already gone."""

    message: MailMessage
    result: Classification
    # Interview invitations: the start time local rules found (only the moment and zone).
    interview: InterviewTime | None = None


@dataclass(frozen=True)
class PreviewRow:
    message_id: str
    date: datetime
    direction: str
    sender_domain: str
    subject: str
    kind: str
    kind_label: str
    confidence: float
    proposed_action: str  # create_card | move_card | review | discovery | ignore
    proposed_status: str | None
    job_id: int | None  # an existing card, if the message would be linked to one
    card_label: str  # "Role — Employer" of the existing or the would-be card
    reason: str


@dataclass
class Preview:
    data_origin: str
    window_after: date
    window_before: date | None
    label_name: str | None
    scanned: int = 0
    already_imported: int = 0
    complete: bool = True
    counts_by_kind: dict[str, int] = field(default_factory=dict)
    counts_by_action: dict[str, int] = field(default_factory=dict)
    rows: list[PreviewRow] = field(default_factory=list)


# ---------------------------------------------------------------- discovery hand-off


def _alerts_module():
    """The discovery workstream's alert importer, or None if it is not part of this build."""
    try:
        from app.discovery import alerts
    except ImportError:
        return None
    return alerts


def enabled_alert_portals() -> tuple[str, ...]:
    """Portals whose job alerts the current user imports into discovery."""
    alerts = _alerts_module()
    if alerts is None:
        return ()
    return tuple(portal for portal in sorted(alerts.PORTALS) if alerts.alerts_enabled(portal))


def _portal_facts(message: MailMessage) -> tuple[str | None, bool]:
    """(portal, application_subject) for a received message, as discovery decides them.

    `detect_portal` is the one place that says which sender is a job portal, and
    `is_application_mail` which of a portal's messages are about an application the user
    sent: those go to the board's rules instead of discovery.
    """
    alerts = _alerts_module()
    if alerts is None or message.is_sent:
        return None, False
    _name, sender = message.sender
    subject = message.headers.get("subject", "")
    portal = alerts.detect_portal(sender, subject)
    is_application_mail = getattr(alerts, "is_application_mail", None)
    about_application = bool(
        portal is not None and is_application_mail is not None and is_application_mail(subject)
    )
    return portal, about_application


def _alert_was_imported(result: object) -> bool:
    """True only when discovery really imported the email now: not when it had it already,
    and not when it declined it (`reason` "not_an_alert" or "sender_mismatch")."""
    if getattr(result, "already_imported", False):
        return False
    return not getattr(result, "reason", "")


def is_alert_backlog(account: GmailAccount, received: datetime) -> bool:
    """True when a job alert belongs to the mailbox's backlog: it is handed over by the first
    import (no history cursor yet), or it arrived before the user started that import. Its
    jobs were known before tracking began, so discovery never shows them as "New"; only
    alerts that arrive later do."""
    if account.history_id is None:
        return True
    started = aware(account.imported_at)
    return started is not None and aware(received) < started


def _hand_over_alert(
    client: GmailClient, account: GmailAccount, message: MailMessage, stats: SyncResult
) -> None:
    """Give a job alert to discovery, if the user opted in for that portal. A job alert never
    becomes a card or evidence here, and its body is read only after the opt-in check."""
    alerts = _alerts_module()
    if alerts is None:
        return
    _name, sender = message.sender
    subject = message.headers.get("subject", "")
    portal = alerts.detect_portal(sender, subject)
    if portal is None or not alerts.alerts_enabled(portal):
        return
    # Second line: mail about an application ("your application was viewed") comes from the
    # same addresses as alerts. The classifier already sends it to the board's rules; if one
    # still arrives here, discovery would decline it, so its body is not read for that.
    is_application_mail = getattr(alerts, "is_application_mail", None)
    if is_application_mail is not None and is_application_mail(subject):
        return
    # Discovery labels the listings "fixture" or "live", and the backlog, when its importer
    # takes them.
    accepts = signature(alerts.import_alert).parameters
    extra: dict[str, object] = {}
    if "data_origin" in accepts:
        extra["data_origin"] = client.data_origin
    if "backfill" in accepts:
        extra["backfill"] = is_alert_backlog(account, message.internal_date)
    try:
        full = client.get_message(message.id, full=True)
        result = alerts.import_alert(
            portal,
            alerts.AlertEmail(
                message_id=message.id,
                sender=sender,
                subject=subject,
                received_at=message.internal_date,
                html=full.html or "",
                text=full.text or "",
            ),
            **extra,
        )
    except MessageGoneError:
        return
    except AppError as exc:  # discovery's problem must not stop application tracking
        logger.warning("Job alert import failed: %s", type(exc).__name__)
        return
    if _alert_was_imported(result):
        stats.alerts_imported += 1


# ---------------------------------------------------------------- reading one message


def _facts(message: MailMessage, *, with_body: bool) -> MailFacts:
    name, address = message.sender
    portal, application_subject = _portal_facts(message)
    return MailFacts(
        portal=portal,
        application_subject=application_subject,
        message_id=message.id,
        thread_id=message.thread_id,
        internal_date=message.internal_date,
        from_name=name,
        from_address=address,
        to_addresses=message.recipients,
        subject=message.headers.get("subject", ""),
        snippet=message.snippet,
        is_sent=message.is_sent,
        body=message.readable_text if with_body else None,
    )


def _in_window(when: datetime, after: date, before: date | None) -> bool:
    start = datetime.combine(after, time.min, tzinfo=UTC)
    end = datetime.combine(before, time.min, tzinfo=UTC) if before else None
    return when >= start and (end is None or when < end)


def inspect(
    client: GmailClient,
    message_id: str,
    *,
    after: date,
    before: date | None,
    label_id: str | None,
    stats: SyncResult,
) -> Inspected | None:
    """Read and classify one message: headers first, the body only for a candidate.

    Returns None for mail that is unrelated, outside the user's window or label, or gone.
    Nothing about such a message is kept.
    """
    try:
        message = client.get_message(message_id, full=False)
    except MessageGoneError:
        return None
    stats.scanned += 1
    if not _in_window(message.internal_date, after, before):
        return None
    if label_id and label_id not in message.label_ids:
        return None
    result = classify(_facts(message, with_body=False))
    full: MailMessage | None = None
    if result.needs_body:
        try:
            full = client.get_message(message_id, full=True)
        except MessageGoneError:
            return None
        stats.bodies_read += 1
        result = classify(_facts(full, with_body=True))
    if result.kind == OTHER:
        return None
    interview = None
    if result.kind == INTERVIEW_INVITATION and not message.is_sent:
        if full is None:
            try:
                full = client.get_message(message_id, full=True)
            except MessageGoneError:
                return None
            stats.bodies_read += 1
        # Read in memory only; the evidence keeps the moment and zone, never the text.
        text = f"{message.headers.get('subject', '')}\n{full.readable_text}"
        interview = find_interview_time(text, message.internal_date)
    return Inspected(message, result, interview)


def _known_ids(session: Session, account_id: int, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    rows = session.exec(
        select(GmailEvidence.message_id).where(
            GmailEvidence.account_id == account_id, GmailEvidence.message_id.in_(ids)
        )
    ).all()
    return set(rows)


def _inspect_new(
    client: GmailClient,
    account: GmailAccount,
    ids: list[str],
    seen: set[str],
    stats: SyncResult,
    *,
    after: date,
    hand_over_alerts: bool = True,
) -> list[Inspected]:
    """Inspect the ids that were not processed before (in the database or in this run)."""
    unique = list(dict.fromkeys(ids))
    stats.duplicates += len(ids) - len(unique)
    with repo.session_scope() as session:
        known = _known_ids(session, account.id, unique)
    stats.duplicates += len(known)
    found: list[Inspected] = []
    for message_id in unique:
        if message_id in known or message_id in seen:
            continue
        seen.add(message_id)
        item = inspect(
            client,
            message_id,
            after=after,
            before=account.window_before,
            label_id=account.label_id,
            stats=stats,
        )
        if item is None:
            continue
        if item.result.kind == JOB_ALERT:
            if hand_over_alerts:
                _hand_over_alert(client, account, item.message, stats)
            else:
                found.append(item)  # the preview lists alerts; it never imports them
            continue
        found.append(item)
    return found


# ---------------------------------------------------------------- storing and applying


def _evidence_row(account: GmailAccount, item: Inspected) -> GmailEvidence:
    """Exactly what is retained about a message (docs/GMAIL.md, "What is stored")."""
    message, result = item.message, item.result
    subject = V.clean_line(message.headers.get("subject", ""))[:SUBJECT_MAX_CHARS]
    return GmailEvidence(
        user_id=account.user_id,
        account_id=account.id,
        message_id=message.id,
        thread_id=message.thread_id,
        internal_date=message.internal_date,
        direction="sent" if message.is_sent else "received",
        sender_domain=result.counterpart_domain,
        sender_name=V.clean_line(result.sender_name)[: C.COMPANY_MAX_CHARS],
        subject=subject,
        kind=result.kind,
        confidence=result.confidence,
        signals_json=json.dumps(list(result.signals), ensure_ascii=False),
        req_id=result.req_id,
        employer=V.clean_line(result.employer)[: C.COMPANY_MAX_CHARS] if result.employer else None,
        role=V.clean_line(result.role)[: C.JOB_TITLE_MAX_CHARS] if result.role else None,
        interview_at=item.interview.at if item.interview else None,
        interview_tz=item.interview.timezone if item.interview else None,
        interview_state=INTERVIEW_PROPOSED if item.interview else None,
        processed_at=clock.now(),
    )


def _store_pending(
    session: Session, account: GmailAccount, items: list[Inspected], stats: SyncResult
) -> None:
    known = _known_ids(session, account.id, [item.message.id for item in items])
    for item in items:
        if item.message.id in known:
            continue  # another delivery of the same message got here first
        known.add(item.message.id)
        session.add(_evidence_row(account, item))
        stats.stored += 1
    session.flush()


def load_cards(session: Session, account_id: int | None) -> list[Card]:
    """The user's board as the matcher sees it, with the threads and requisition ids of
    messages already linked to each card."""
    cards = {
        job.id: Card(
            id=job.id,
            title=job.title,
            company=job.company,
            status=job.status,
            applied_at=aware(job.applied_at),
            created_at=aware(job.created_at),
            text=" ".join(filter(None, [job.title, job.raw_text, job.notes, job.url])).lower(),
        )
        for job in repo.list_jobs(session)
    }
    if account_id is not None:
        linked = session.exec(
            select(GmailEvidence).where(
                GmailEvidence.account_id == account_id, GmailEvidence.job_id.is_not(None)
            )
        ).all()
        for row in linked:
            card = cards.get(row.job_id)
            if card is not None:
                card.thread_ids.add(row.thread_id)
                if row.req_id:
                    card.req_ids.add(row.req_id)
    return list(cards.values())


def evidence_view(row: GmailEvidence) -> Evidence:
    return Evidence(
        message_id=row.message_id,
        thread_id=row.thread_id,
        internal_date=aware(row.internal_date),
        kind=row.kind,
        confidence=row.confidence,
        employer=row.employer,
        role=row.role,
        req_id=row.req_id,
        sender_domain=row.sender_domain,
    )


def move_reason(row: GmailEvidence, why: str) -> str:
    """One sentence for the card's history: "Interview invitation from Acme, 2026-11-20 (…)"."""
    who = row.employer or row.sender_domain or "an unknown sender"
    when = aware(row.internal_date).date().isoformat()
    label = KIND_LABELS.get(row.kind, row.kind)
    return f"{label} from {who}, {when}" + (f" ({why})" if why else "")


def create_card(session: Session, row: GmailEvidence, title: str = "", company: str = "") -> Job:
    """Add the card of a past application found in the mailbox, inside the caller's
    transaction (so the card, its first move and the checkpoint commit together)."""
    title = V.clean_line(title or row.role or "")[: C.JOB_TITLE_MAX_CHARS]
    company = V.clean_line(company or row.employer or "")[: C.COMPANY_MAX_CHARS]
    job = Job(
        user_id=current_user_id(),
        title=title or "Application",
        company=company or "Unknown employer",
        status=JobStatus.SAVED.value,
        notes=f"Found in Gmail: message of {aware(row.internal_date).date().isoformat()}.",
    )
    session.add(job)
    session.flush()  # assigns the id; the caller's transaction stays open
    job.thread_id = f"job-{job.id}"
    session.add(job)
    return job


def apply_to_card(
    session: Session,
    row: GmailEvidence,
    job_id: int,
    to_status: str | None,
    why: str,
    stats: SyncResult | None = None,
) -> board.Transition | None:
    """Link a message to a card and let the board decide whether it moves the card.

    The board keeps the previous stage, the email's date and `gmail:<message id>`, refuses
    the same message twice, and keeps manual corrections and newer evidence.
    """
    row.job_id = job_id
    job = session.get(Job, job_id)
    if job is not None and job.user_id == row.user_id:
        # The message's domain may be the employer's: the card's logo can use it.
        refresh_job_domain(session, job, sender_domains=[row.sender_domain])
    if to_status is None:
        row.outcome, row.outcome_reason = OUTCOME_LINKED, "Linked for reference."
        session.add(row)
        return None
    transition = board.transition(
        job_id,
        to_status,
        source="gmail",
        source_ref=f"gmail:{row.message_id}",
        evidence_at=aware(row.internal_date),
        reason=move_reason(row, why),
        session=session,
    )
    if transition.applied:
        row.outcome, row.outcome_reason, row.event_id = OUTCOME_MOVED, why, transition.event_id
        if stats is not None and not row.created_card:
            stats.cards_moved += 1
    else:
        row.outcome, row.outcome_reason = OUTCOME_LINKED, transition.reason
        if stats is not None:
            stats.linked += 1
    session.add(row)
    return transition


def _note_link(cards: list[Card], row: GmailEvidence, job_id: int, session: Session) -> None:
    """Keep the in-memory board in step, so the next message of the batch sees this one."""
    for card in cards:
        if card.id == job_id:
            card.thread_ids.add(row.thread_id)
            if row.req_id:
                card.req_ids.add(row.req_id)
            job = session.get(Job, job_id)
            card.status, card.applied_at = job.status, aware(job.applied_at)


def _execute(
    session: Session,
    account: GmailAccount,
    row: GmailEvidence,
    decided: Plan,
    cards: list[Card],
    stats: SyncResult,
) -> None:
    if decided.action == ACTION_IGNORE:
        session.delete(row)  # nothing is kept about mail that leads to nothing
        stats.stored -= 1 if stats.stored else 0
        return
    if decided.action == ACTION_REVIEW:
        row.outcome, row.outcome_reason = OUTCOME_REVIEW, decided.reason
        session.add(row)
        session.add(
            GmailReviewItem(
                user_id=account.user_id,
                account_id=account.id,
                evidence_id=row.id,
                proposed_status=decided.to_status,
                can_create_card=decided.can_create_card,
                candidates_json=json.dumps(
                    [
                        {"job_id": c.job_id, "score": c.score, "reasons": list(c.reasons)}
                        for c in decided.candidates
                    ]
                ),
                reason=decided.reason,
                created_at=clock.now(),
            )
        )
        stats.review_added += 1
        return
    job_id = decided.job_id
    if decided.action == ACTION_CREATE:
        job = create_card(session, row)
        job_id = job.id
        row.created_card = True
        cards.append(Card(id=job.id, title=job.title, company=job.company, status=job.status))
        stats.cards_created += 1
    apply_to_card(session, row, job_id, decided.to_status, decided.reason, stats)
    _note_link(cards, row, job_id, session)


def apply_pending(
    session: Session, account: GmailAccount, stats: SyncResult, limit: int | None = None
) -> bool:
    """Match pending evidence to cards, oldest message first, inside the caller's transaction.

    Returns True when no pending evidence is left.
    """
    query = (
        select(GmailEvidence)
        .where(GmailEvidence.account_id == account.id, GmailEvidence.outcome == OUTCOME_PENDING)
        .order_by(GmailEvidence.internal_date, GmailEvidence.id)
    )
    rows = session.exec(query.limit(limit + 1) if limit else query).all()
    batch = rows[:limit] if limit else rows
    if batch:
        cards = load_cards(session, account.id)
        for row in batch:
            evidence = evidence_view(row)
            decided = plan(evidence, match(evidence, cards), create_cards=account.create_cards)
            _execute(session, account, row, decided, cards, stats)
        session.flush()
    return len(rows) == len(batch)


def save_checkpoint(session: Session, account: GmailAccount) -> None:
    """Write the cursor as part of the caller's transaction and keep the lease alive.

    Called last in every batch, after the evidence and any card move, so all three commit
    together (tests replace it to prove a failure here rolls the batch back).
    """
    account.updated_at = clock.now()
    if account.lease_owner:
        account.lease_until = clock.now() + LEASE
    session.add(account)


# ---------------------------------------------------------------- lease


def _acquire_lease(account_id: int, owner: str) -> bool:
    """Take the mailbox's sync lease, unless a live sync holds it."""
    now = clock.now()
    with repo.session_scope() as session:
        taken = session.exec(
            update(GmailAccount)
            .where(
                GmailAccount.id == account_id,
                GmailAccount.user_id == current_user_id(),
                or_(GmailAccount.lease_until.is_(None), GmailAccount.lease_until < now),
            )
            .values(lease_owner=owner, lease_until=now + LEASE)
        )
        return taken.rowcount == 1


def _release_lease(account_id: int, owner: str) -> None:
    with repo.session_scope() as session:
        session.exec(
            update(GmailAccount)
            .where(GmailAccount.id == account_id, GmailAccount.lease_owner == owner)
            .values(lease_owner=None, lease_until=None)
        )


# ---------------------------------------------------------------- the sync itself


def _interval() -> timedelta:
    return timedelta(minutes=get_settings().gmail_sync_interval_minutes)


def _start_listing(client: GmailClient, mode: str, after: date) -> None:
    """Begin a full sync: remember where the mailbox is now, then list from the first query."""
    profile = client.get_profile()
    with repo.session_scope() as session:
        account = require_connected(session)
        account.sync_phase = PHASE_LISTING
        account.sync_mode = mode
        account.listing_query_index = 0
        account.listing_page_token = None
        account.listing_after = after
        account.pending_history_id = profile.history_id
        account.history_page_token = None
        save_checkpoint(session, account)


def _listing_loop(
    client: GmailClient, stats: SyncResult, deadline: Deadline, progress: ProgressFn
) -> None:
    """Page through the search results; each page's evidence and page token commit together."""
    seen: set[str] = set()
    while True:
        deadline.check()
        with repo.session_scope() as session:
            account = require_connected(session)
            session.expunge(account)
        if account.sync_phase != PHASE_LISTING:
            return
        after = account.listing_after or account.window_after
        queries = build_queries(after, account.window_before, enabled_alert_portals())
        index = account.listing_query_index
        page = None
        items: list[Inspected] = []
        if index < len(queries):
            page = client.list_messages(
                query=queries[index],
                label_id=account.label_id,
                page_token=account.listing_page_token,
                max_results=PAGE_SIZE,
            )
            ids = [ref.id for ref in page.messages]
            items = _inspect_new(client, account, ids, seen, stats, after=after)
        with repo.session_scope() as session:
            account = require_connected(session)
            _store_pending(session, account, items, stats)
            if page is not None and page.next_page_token:
                account.listing_page_token = page.next_page_token
            else:
                account.listing_query_index = index + 1
                account.listing_page_token = None
                if index + 1 >= len(queries):
                    account.sync_phase = PHASE_APPLYING
            save_checkpoint(session, account)
        progress(f"Searched {min(index + 1, len(queries))} of {len(queries)} kinds of mail")


def _applying_loop(stats: SyncResult, deadline: Deadline) -> None:
    """Apply the listed evidence in date order; the last batch also stores the new cursor."""
    while True:
        deadline.check()
        with repo.session_scope() as session:
            account = require_connected(session)
            if account.sync_phase != PHASE_APPLYING:
                return
            if apply_pending(session, account, stats, limit=APPLY_BATCH):
                account.sync_phase = PHASE_IDLE
                account.sync_mode = ""
                account.history_id = account.pending_history_id or account.history_id
                account.pending_history_id = None
                account.listing_query_index = 0
                account.listing_page_token = None
                account.listing_after = None
            save_checkpoint(session, account)


def _incremental(client: GmailClient, stats: SyncResult, deadline: Deadline) -> None:
    """Follow the mailbox's history from the stored cursor.

    Per history page, ONE transaction holds: the new evidence rows, the card moves they cause
    and the advanced cursor.

    Raises:
        HistoryExpiredError: Gmail no longer has history from the cursor.
    """
    seen: set[str] = set()
    while True:
        deadline.check()
        with repo.session_scope() as session:
            account = require_connected(session)
            session.expunge(account)
        page = client.list_history(
            start_history_id=account.history_id,
            label_id=account.label_id,
            page_token=account.history_page_token,
            max_results=HISTORY_PAGE_SIZE,
        )
        items = _inspect_new(
            client, account, list(page.message_ids), seen, stats, after=account.window_after
        )
        with repo.session_scope() as session:
            account = require_connected(session)
            _store_pending(session, account, items, stats)
            apply_pending(session, account, stats)
            if page.next_page_token:
                account.history_page_token = page.next_page_token
            else:
                account.history_page_token = None
                account.history_id = page.history_id or account.history_id
            save_checkpoint(session, account)
        if not page.next_page_token:
            return


def _fallback_start(account: GmailAccount) -> date:
    """Where a full sync after an expired cursor starts: the day before the last successful
    sync, never before the user's window."""
    last = aware(account.last_success_at)
    if last is None:
        return account.window_after
    return max(account.window_after, (last - timedelta(days=1)).date())


def _finish(stats: SyncResult, *, error: AppError | None = None) -> None:
    """Record the outcome and when the background sync is due next."""
    now = clock.now()
    with repo.session_scope() as session:
        account = require_connected(session)
        account.last_sync_at = now
        if error is None:
            account.last_error_code = account.last_error_message = account.last_error_at = None
            if stats.complete:
                account.last_success_at = now
        else:
            account.last_error_code = error.code
            account.last_error_message = error.user_message
            account.last_error_at = now
        if account.imported_at is not None:
            # Unfinished work is due at once; otherwise wait one interval.
            account.next_sync_at = (
                now if error is None and not stats.complete else now + _interval()
            )
        session.add(account)


def run_sync(
    client: GmailClient,
    *,
    start_import: bool = False,
    create_cards: bool | None = None,
    on_progress: ProgressFn | None = None,
    budget_seconds: float = 600.0,
) -> SyncResult:
    """Sync the current user's mailbox from wherever the cursor is.

    Args:
        client: the mailbox (live or fixture).
        start_import: the user confirmed the import. Starts a full sync of the chosen window
            (or continues the one in progress) and enables background sync.
        create_cards: with `start_import`, whether past applications may get new cards.
        on_progress: receives short status lines.
        budget_seconds: time limit; work stops cleanly at a checkpoint and continues later.

    Raises:
        GmailNotConnectedError, GmailReconnectNeededError, ImportRequiredError,
        GmailApiError (after it was recorded as the mailbox's last error).
    """
    progress = on_progress or (lambda _message: None)
    stats = SyncResult(data_origin=client.data_origin)
    with repo.session_scope() as session:
        account = require_connected(session)
        if not start_import and account.imported_at is None:
            raise ImportRequiredError("sync before import")
        account_id = account.id
    owner = uuid.uuid4().hex
    if not _acquire_lease(account_id, owner):
        return SyncResult(
            mode="busy",
            data_origin=client.data_origin,
            complete=False,
            message="A sync of this mailbox is already running.",
        )
    deadline = Deadline(budget_seconds)
    try:
        with repo.session_scope() as session:
            account = require_connected(session)
            if start_import:
                account.imported_at = account.imported_at or clock.now()
                if create_cards is not None:
                    account.create_cards = create_cards
                session.add(account)
            restart = start_import and account.sync_phase == PHASE_IDLE
            session.flush()
            session.expunge(account)

        if account.sync_phase == PHASE_IDLE and (restart or account.history_id is None):
            progress("Searching your mailbox for application mail…")
            _start_listing(client, "full", account.window_after)
            stats.mode = "full"
        elif account.sync_phase == PHASE_IDLE:
            try:
                progress("Checking for new mail…")
                _incremental(client, stats, deadline)
                stats.mode = "incremental"
            except HistoryExpiredError:
                # Gmail keeps history for a limited time; start over within a bounded window.
                progress("The sync position expired; re-checking recent mail…")
                _start_listing(client, "fallback", _fallback_start(account))
                stats.mode = "fallback_full"
        else:
            stats.mode = "fallback_full" if account.sync_mode == "fallback" else "full"
            progress("Continuing the sync where it stopped…")

        _listing_loop(client, stats, deadline, progress)
        progress("Matching messages to your board…")
        _applying_loop(stats, deadline)
        stats.message = _summary(stats)
        _finish(stats)
    except DeadlineExceededError:
        stats.complete = False
        stats.message = "More mail remains; the sync continues from where it stopped."
        _finish(stats)
    except GmailReconnectNeededError:
        raise  # already recorded by oauth.mark_reconnect_needed (the account is not connected)
    except AppError as exc:
        _finish(stats, error=exc)
        raise
    finally:
        _release_lease(account_id, owner)
    return stats


def _summary(stats: SyncResult) -> str:
    parts = []
    if stats.cards_created:
        parts.append(f"{stats.cards_created} card(s) created")
    if stats.cards_moved:
        parts.append(f"{stats.cards_moved} card(s) moved")
    if stats.review_added:
        parts.append(f"{stats.review_added} message(s) need your review")
    if stats.alerts_imported:
        parts.append(f"{stats.alerts_imported} job alert(s) sent to discovery")
    return ", ".join(parts) if parts else "No new application mail."


# ---------------------------------------------------------------- preview


def _card_label(card: Card | None) -> str:
    return f"{card.title} — {card.company}" if card else ""


def preview(client: GmailClient, limit: int = PREVIEW_DEFAULT_LIMIT) -> Preview:
    """What an import would do, without writing anything.

    Runs the same search, classification and matching as the import, against a copy of the
    board in memory. No evidence, card, cursor or job alert is stored.

    Args:
        limit: the most messages to look at (the preview says when there are more).
    """
    limit = max(1, min(limit, PREVIEW_MAX_LIMIT))
    with repo.session_scope() as session:
        account = require_connected(session)
        cards = load_cards(session, account.id)
        session.expunge(account)
    portals = enabled_alert_portals()
    result = Preview(
        data_origin=client.data_origin,
        window_after=account.window_after,
        window_before=account.window_before,
        label_name=account.label_name,
    )
    stats = SyncResult()
    seen: set[str] = set()
    items: list[Inspected] = []
    listed = 0
    for query in build_queries(account.window_after, account.window_before, portals):
        token: str | None = None
        while result.complete:
            page = client.list_messages(
                query=query, label_id=account.label_id, page_token=token, max_results=PAGE_SIZE
            )
            ids = [ref.id for ref in page.messages if ref.id not in seen]
            if listed + len(ids) > limit:
                ids, result.complete = ids[: limit - listed], False
            listed += len(ids)
            items += _inspect_new(
                client,
                account,
                ids,
                seen,
                stats,
                after=account.window_after,
                hand_over_alerts=False,
            )
            token = page.next_page_token
            if not token:
                break
    result.scanned, result.already_imported = stats.scanned, stats.duplicates

    by_id = {card.id: card for card in cards}
    next_virtual_id = -1
    rows: list[PreviewRow] = []
    for item in sorted(items, key=lambda i: i.message.internal_date):
        row = _evidence_row(account, item)
        if row.kind == JOB_ALERT:
            action, status, card, reason = "discovery", None, None, "Goes to job discovery."
        else:
            evidence = evidence_view(row)
            decided = plan(evidence, match(evidence, cards), create_cards=account.create_cards)
            action, status, reason = decided.action, decided.to_status, decided.reason
            card = by_id.get(decided.job_id) if decided.job_id is not None else None
            if decided.action == ACTION_CREATE:
                card = Card(next_virtual_id, row.role or "", row.employer or "", "applied")
                next_virtual_id -= 1
                cards.append(card)
                by_id[card.id] = card
            if decided.action in (ACTION_CREATE, ACTION_MOVE) and card is not None:
                card.thread_ids.add(row.thread_id)
                if row.req_id:
                    card.req_ids.add(row.req_id)
                card.status = status or card.status
        rows.append(
            PreviewRow(
                message_id=row.message_id,
                date=aware(row.internal_date),
                direction=row.direction,
                sender_domain=row.sender_domain,
                subject=row.subject,
                kind=row.kind,
                kind_label=KIND_LABELS.get(row.kind, row.kind),
                confidence=row.confidence,
                proposed_action=action,
                proposed_status=status,
                job_id=card.id if card is not None and card.id > 0 else None,
                card_label=_card_label(card),
                reason=reason,
            )
        )
        result.counts_by_kind[row.kind] = result.counts_by_kind.get(row.kind, 0) + 1
        result.counts_by_action[action] = result.counts_by_action.get(action, 0) + 1
    result.rows = sorted(rows, key=lambda r: r.date, reverse=True)
    return result
