# What: the one place that moves a board card between columns, records why, and can undo it.
# Why: a card can be moved by the user, by the copilot (after approval), or by matched email
#      evidence. Without one gatekeeper a late or duplicate email could overwrite a correction
#      the user just made. Every move is written as an ApplicationEvent with its source,
#      evidence date and previous column, so the board can show "why did this move?" and
#      offer Undo.
# Used by: app/services/applications.py (manual moves), app/tools/tracker.py (copilot),
#          app/gmail/ (email evidence), app/discovery/ ("I applied" confirmation), app/api/.
#
# Rules for evidence-driven moves (source "gmail"):
# 1. The same evidence (`source_ref`) moves a card at most once, even after an undo.
# 2. Evidence older than the last manual move loses: the user's correction is newer.
# 3. Evidence older than the evidence already applied loses (messages arriving out of order).
# 4. Evidence never moves a card backwards (Interview → Applied); only forwards or to Rejected.
# A manual or copilot move always applies.

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.db import repo
from app.db.models import ApplicationEvent, Job, JobStatus, utc_now
from app.identity import current_user_id
from app.utils.errors import InvalidInputError, NotFoundError

HUMAN_SOURCES = frozenset({"manual", "copilot", "discovery"})  # the user decided or confirmed
EVIDENCE_SOURCES = frozenset({"gmail"})  # inferred from a matched message
SOURCES = HUMAN_SOURCES | EVIDENCE_SOURCES | {"workflow"}

# Forward order of the pipeline. Rejected can follow any stage.
_RANK = {
    JobStatus.SAVED.value: 0,
    JobStatus.APPLIED.value: 1,
    JobStatus.INTERVIEW.value: 2,
    JobStatus.OFFER.value: 3,
    JobStatus.REJECTED.value: 4,
}


@dataclass
class Transition:
    """The outcome of asking to move a card. `reason` explains a skipped move."""

    applied: bool
    job_id: int
    from_status: str
    to_status: str
    reason: str = ""
    event_id: int | None = None


@dataclass
class BoardEvent:
    """One recorded move, for the card's history."""

    id: int
    job_id: int
    from_status: str
    to_status: str
    source: str
    source_ref: str | None
    evidence_at: datetime | None
    reason: str
    created_at: datetime
    undone: bool
    can_undo: bool


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as the UTC they were stored as."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _status(value: str) -> str:
    try:
        return JobStatus(value).value
    except ValueError as exc:
        allowed = ", ".join(s.value for s in JobStatus)
        raise InvalidInputError(
            {"status": f"Unknown status {value!r}. Allowed: {allowed}."}
        ) from exc


def _skip_reason(job: Job, to_status: str, evidence_at: datetime | None) -> str | None:
    """Why evidence may not move this card (None = it may)."""
    evidence = _aware(evidence_at)
    if evidence is None:
        return "The evidence has no date, so it can't be ordered against other changes."
    changed = _aware(job.status_changed_at)
    if job.status_source in HUMAN_SOURCES and changed is not None and evidence <= changed:
        return "You changed this card after the message was sent, so your change is kept."
    applied_evidence = _aware(job.status_evidence_at)
    if applied_evidence is not None and evidence < applied_evidence:
        return "Newer evidence already set this card's stage."
    if to_status != JobStatus.REJECTED.value and _RANK[to_status] < _RANK[job.status]:
        return "Evidence never moves a card back to an earlier stage."
    return None


def transition(
    job_id: int,
    to_status: str,
    *,
    source: str = "manual",
    source_ref: str | None = None,
    evidence_at: datetime | None = None,
    reason: str = "",
    session: Session | None = None,
) -> Transition:
    """Move a card to `to_status` if the rules above allow it, and record the move.

    Args:
        job_id: the card (must belong to the current user).
        to_status: a JobStatus value.
        source: who asks: "manual", "copilot", "workflow", "discovery" or "gmail".
        source_ref: an id of the evidence, e.g. "gmail:18c2…". Makes the move idempotent.
        evidence_at: when the evidence happened (the email's date). Required for "gmail".
        reason: one sentence shown to the user in the card's history.
        session: pass the caller's session to store the move in the caller's transaction
            (the mailbox sync commits the move together with its cursor). The caller commits.

    Raises:
        NotFoundError: no such job for this user.
        InvalidInputError: unknown status or source.
    """
    to_status = _status(to_status)
    if source not in SOURCES:
        raise InvalidInputError({"source": f"Unknown source {source!r}."})
    if session is None:
        with repo.session_scope() as own:
            return transition(
                job_id,
                to_status,
                source=source,
                source_ref=source_ref,
                evidence_at=evidence_at,
                reason=reason,
                session=own,
            )

    job = repo.get_job(session, job_id)
    result = Transition(False, job_id, job.status, to_status)
    if source_ref is not None:
        seen = session.exec(
            select(ApplicationEvent).where(
                ApplicationEvent.job_id == job_id, ApplicationEvent.source_ref == source_ref
            )
        ).first()
        if seen is not None:
            result.reason = "This evidence was already processed."
            result.event_id = seen.id
            return result
    if job.status == to_status:
        result.reason = "The card is already in this stage."
        return result
    if source in EVIDENCE_SOURCES and (skip := _skip_reason(job, to_status, evidence_at)):
        result.reason = skip
        return result

    now = utc_now()
    event = ApplicationEvent(
        user_id=job.user_id,
        job_id=job_id,
        from_status=job.status,
        to_status=to_status,
        source=source,
        source_ref=source_ref,
        evidence_at=evidence_at,
        reason=reason,
    )
    job.status = to_status
    job.status_source = source
    job.status_changed_at = now
    job.status_evidence_at = evidence_at
    if to_status == JobStatus.APPLIED.value and job.applied_at is None:
        job.applied_at = evidence_at or now
    job.updated_at = now
    session.add(job)
    session.add(event)
    session.flush()
    return Transition(True, job_id, event.from_status, to_status, reason, event.id)


def _latest_active(session: Session, job_id: int) -> ApplicationEvent | None:
    query = (
        select(ApplicationEvent)
        .where(ApplicationEvent.job_id == job_id, ApplicationEvent.undone_at.is_(None))
        .order_by(ApplicationEvent.id.desc())
    )
    return session.exec(query).first()


def undo(event_id: int) -> Transition:
    """Undo the latest move of a card: it returns to the column it came from.

    The undo counts as a manual correction, so the same evidence can't move the card again.

    Raises:
        NotFoundError: no such event for this user.
        InvalidInputError: the event isn't the card's latest move (undo newer moves first).
    """
    with repo.session_scope() as session:
        event = session.get(ApplicationEvent, event_id)
        if event is None or event.user_id != current_user_id():
            raise NotFoundError(f"Board event {event_id} not found")
        job = repo.get_job(session, event.job_id)
        latest = _latest_active(session, job.id)
        if latest is None or latest.id != event.id or job.status != event.to_status:
            raise InvalidInputError(
                {"event": "Only the card's most recent move can be undone."},
            )
        now = utc_now()
        moved_from = job.status
        event.undone_at = now
        job.status = event.from_status
        job.status_source = "manual"
        job.status_changed_at = now
        job.status_evidence_at = None
        if event.to_status == JobStatus.APPLIED.value and _RANK[event.from_status] < 1:
            job.applied_at = None
        job.updated_at = now
        session.add(event)
        session.add(job)
        return Transition(True, job.id, moved_from, job.status, "Move undone.", event.id)


def history(job_id: int) -> list[BoardEvent]:
    """A card's moves, newest first. Only the latest active move can be undone."""
    with repo.session_scope() as session:
        job = repo.get_job(session, job_id)
        rows = session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.job_id == job_id)
            .order_by(ApplicationEvent.id.desc())
        ).all()
        latest = _latest_active(session, job_id)
        return [
            BoardEvent(
                id=row.id,
                job_id=row.job_id,
                from_status=row.from_status,
                to_status=row.to_status,
                source=row.source,
                source_ref=row.source_ref,
                evidence_at=_aware(row.evidence_at),
                reason=row.reason,
                created_at=_aware(row.created_at),
                undone=row.undone_at is not None,
                can_undo=latest is not None and latest.id == row.id and job.status == row.to_status,
            )
            for row in rows
        ]
