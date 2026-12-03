# What: which draft revision of a job the user approved, and the check every action that
#       relies on that approval must pass (export as final, "I applied with this letter").
# Why: a draft can be edited after it was approved. An approval therefore names one immutable
#      revision (`Draft.revision_id`); a newer revision leaves the approval where it was, so
#      the job "needs review" until the user approves the newest one. The check runs on the
#      server with the revision id the client names, so an old browser tab cannot export or
#      apply with text nobody reviewed.
# Used by: app/services/workspace.py, app/api/routers/workflow.py, tests.

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlmodel import Session, select

from app.db import repo
from app.db.models import Draft, DraftApproval, utc_now
from app.identity import current_user_id
from app.services.conflicts import ApprovalRequiredError, StaleRevisionError
from app.utils.errors import NotFoundError

ApprovalStatus = Literal["none", "approved", "needs_review"]
NEEDS_REVIEW_MESSAGE = (
    "The draft was edited after you approved it. Please review and approve the newest "
    "version first."
)


@dataclass
class ApprovalState:
    """Where a job's approval stands.

    status:
        none: no revision is approved (or there are no drafts yet).
        approved: the newest revision is the approved one.
        needs_review: a revision was approved, but a newer one exists.
    """

    status: ApprovalStatus = "none"
    approved_revision_id: str | None = None
    approved_version: int | None = None
    approved_at: datetime | None = None
    source: str | None = None
    current_revision_id: str | None = None  # the newest revision of the job
    current_version: int | None = None


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def find_revision(session: Session, job_id: int, revision_id: str) -> Draft:
    """A draft revision of one of the current user's jobs, by its revision id.

    Raises:
        NotFoundError: no such job for this user, or the revision is not one of its drafts.
    """
    repo.get_job(session, job_id)
    row = session.exec(
        select(Draft).where(Draft.job_id == job_id, Draft.revision_id == revision_id)
    ).first()
    if row is None:
        raise NotFoundError(f"Draft revision {revision_id} not found for job {job_id}")
    return row


def _state(session: Session, job_id: int) -> ApprovalState:
    newest = repo.latest_draft(session, job_id)
    state = ApprovalState(
        current_revision_id=newest.revision_id if newest else None,
        current_version=newest.version if newest else None,
    )
    approval = session.get(DraftApproval, job_id)
    if approval is None or newest is None:
        return state
    approved = session.get(Draft, approval.draft_id)
    # A row left behind by a deleted job whose id was reused names a draft of another job.
    if approved is None or approved.job_id != job_id:
        return state
    state.approved_revision_id = approved.revision_id
    state.approved_version = approved.version
    state.approved_at = _aware(approval.approved_at)
    state.source = approval.source
    state.status = "approved" if approved.id == newest.id else "needs_review"
    return state


def state(job_id: int) -> ApprovalState:
    """The approval state of one of the current user's jobs.

    Raises:
        NotFoundError: no such job for this user.
    """
    with repo.session_scope() as session:
        repo.get_job(session, job_id)
        return _state(session, job_id)


def approve(job_id: int, revision_id: str, *, source: str = "manual") -> ApprovalState:
    """Approve one revision of the job's drafts. Only the newest revision can be approved.

    Approving the already approved revision again changes nothing (safe to repeat).

    Raises:
        NotFoundError: the job or the revision is not the current user's.
        StaleRevisionError: a newer revision exists; the user must look at that one.
    """
    with repo.session_scope() as session:
        draft = find_revision(session, job_id, revision_id)
        newest = repo.latest_draft(session, job_id)
        if newest is None or newest.id != draft.id:
            raise StaleRevisionError(f"Revision {revision_id} is not the newest of job {job_id}")
        row = session.get(DraftApproval, job_id)
        if row is None:
            row = DraftApproval(
                job_id=job_id,
                user_id=current_user_id(),
                draft_id=draft.id,
                revision_id=draft.revision_id,
                source=source,
            )
        elif row.draft_id != draft.id:
            row.user_id = current_user_id()
            row.draft_id = draft.id
            row.revision_id = draft.revision_id
            row.source = source
            row.approved_at = utc_now()
        session.add(row)
        session.flush()
        return _state(session, job_id)


def revoke(job_id: int) -> ApprovalState:
    """Withdraw the job's approval (nothing happens if there is none)."""
    with repo.session_scope() as session:
        repo.get_job(session, job_id)
        row = session.get(DraftApproval, job_id)
        if row is not None:
            session.delete(row)
            session.flush()
        return _state(session, job_id)


def require_approved(job_id: int, revision_id: str) -> Draft:
    """The approved revision, if `revision_id` is it and it is still the newest one.

    Call this before anything that relies on the user's approval.

    Raises:
        NotFoundError: the job or the revision is not the current user's.
        ApprovalRequiredError: this revision is not approved, or the draft was edited after
            the approval (the job needs review).
    """
    with repo.session_scope() as session:
        draft = find_revision(session, job_id, revision_id)
        current = _state(session, job_id)
        if current.status == "needs_review":
            raise ApprovalRequiredError(
                f"Job {job_id} was edited after approval", user_message=NEEDS_REVIEW_MESSAGE
            )
        if current.status != "approved" or current.approved_revision_id != draft.revision_id:
            raise ApprovalRequiredError(f"Revision {revision_id} of job {job_id} is not approved")
        return draft
