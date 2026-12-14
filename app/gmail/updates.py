# What: the Inbox's one list of updates: the kept messages (Gmail evidence, with their review
#       item when there is one) and the imported job-alert emails, newest first, page by page;
#       and the confirm / dismiss of an interview-time proposal.
# Why: the review queue, the move timeline and the alert imports used to be three places.
#      One list reads like an inbox, but it holds only structured data: no body, snippet or
#      excerpt of any email exists in the database, so none can be returned (docs/GMAIL.md).
# Used by: app/api/routers/gmail.py (GET /gmail/updates, POST /gmail/evidence/{id}/interview/*).

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import and_, or_
from sqlmodel import Session, col, select

from app.db import repo
from app.db.models import Job
from app.discovery.models import AlertImport
from app.discovery.portals import CATALOGUE
from app.gmail.classify import KIND_LABELS
from app.gmail.models import (
    CONNECTED,
    INTERVIEW_CONFIRMED,
    INTERVIEW_DISMISSED,
    INTERVIEW_PROPOSED,
    ORIGIN_LIVE,
    OUTCOME_DISMISSED,
    OUTCOME_MOVED,
    OUTCOME_PENDING,
    GmailAccount,
    GmailEvidence,
    GmailReviewItem,
    aware,
)
from app.gmail.review import _evidence_list, _item_out
from app.gmail.schemas import (
    GmailAlertUpdateOut,
    GmailInterviewDecisionOut,
    GmailUpdateCountsOut,
    GmailUpdateJobOut,
    GmailUpdateOut,
    GmailUpdatesOut,
)
from app.identity import current_user_id
from app.utils.errors import InvalidInputError, NotFoundError

PAGE_DEFAULT = 50
PAGE_MAX = 100
TABS = ("all", "review", "alerts")
INTERVIEW_NEXT_ACTION = "Interview"


@dataclass(frozen=True)
class _Key:
    """Where a row sorts: newest first; on the same moment, messages before alerts, then the
    higher id first. The cursor is the key of the last row of a page."""

    date: datetime
    rank: int  # 1 = message, 0 = alert
    row_id: int

    def encode(self) -> str:
        raw = f"{self.date.astimezone(UTC).isoformat()}|{self.rank}|{self.row_id}"
        return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

    @classmethod
    def decode(cls, cursor: str) -> "_Key":
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            stamp, rank, row_id = base64.urlsafe_b64decode(padded).decode().split("|")
            return cls(datetime.fromisoformat(stamp), int(rank), int(row_id))
        except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
            raise InvalidInputError({"cursor": "This page cursor is not valid."}) from exc

    def as_tuple(self) -> tuple[datetime, int, int]:
        return (self.date, self.rank, self.row_id)

    def before(self, other: "_Key") -> bool:
        """True when this row comes after `other` in the list (newest first)."""
        return self.as_tuple() < other.as_tuple()


def _sort_key(row: GmailEvidence | AlertImport) -> _Key:
    if isinstance(row, GmailEvidence):
        return _Key(aware(row.internal_date) or datetime.min.replace(tzinfo=UTC), 1, row.id or 0)
    when = aware(row.received_at) or aware(row.imported_at)
    return _Key(when or datetime.min.replace(tzinfo=UTC), 0, row.id or 0)


def _listing_ids(row: AlertImport) -> list[int]:
    try:
        ids = json.loads(row.listing_ids_json or "[]")
    except ValueError:
        return []
    return [int(value) for value in ids if isinstance(value, int)]


def _host(url: str) -> str | None:
    host = urlsplit(url).hostname or ""
    return host.removeprefix("www.") or None


def _alert_out(row: AlertImport) -> GmailUpdateOut:
    info = CATALOGUE.get(row.portal)
    return GmailUpdateOut(
        id=f"alert-{row.id}",
        kind="alert",
        state="job_alert",
        date=_sort_key(row).date,
        data_origin=row.data_origin if row.data_origin in ("live", "fixture") else ORIGIN_LIVE,
        detected_type=KIND_LABELS.get("job_alert", "Job alert"),
        alert=GmailAlertUpdateOut(
            import_id=row.id,
            portal=row.portal,
            portal_label=info.name if info else row.portal.title(),
            portal_domain=_host(info.site_url) if info and info.site_url else None,
            created=row.created,
            updated=row.updated,
            skipped=row.skipped,
            listing_count=row.created + row.updated,
            has_listing_ids=bool(_listing_ids(row)),
        ),
    )


def _jobs(session: Session, rows: list[GmailEvidence]) -> dict[int, Job]:
    ids = {row.job_id for row in rows if row.job_id is not None}
    if not ids:
        return {}
    jobs = session.exec(
        select(Job).where(col(Job.id).in_(ids), Job.user_id == current_user_id())
    ).all()
    return {job.id: job for job in jobs if job.id is not None}


def _job_out(job: Job) -> GmailUpdateJobOut:
    return GmailUpdateJobOut(
        id=job.id,
        title=job.title,
        company=job.company,
        company_domain=job.company_domain,
        status=job.status,
        next_action=job.next_action,
        next_action_date=aware(job.next_action_date),
    )


def _message_updates(session: Session, rows: list[GmailEvidence]) -> list[GmailUpdateOut]:
    evidence = _evidence_list(session, rows)
    jobs = _jobs(session, rows)
    items = {
        item.evidence_id: item
        for item in session.exec(
            select(GmailReviewItem).where(
                GmailReviewItem.user_id == current_user_id(),
                col(GmailReviewItem.evidence_id).in_([row.id for row in rows]),
            )
        ).all()
    }
    out: list[GmailUpdateOut] = []
    for row, message in zip(rows, evidence, strict=True):
        item = items.get(row.id)
        if item is not None and item.status == "open":
            state = "needs_review"
        elif message.move is not None and message.move.undone:
            state = "undone"
        elif row.outcome == OUTCOME_MOVED:
            state = "board_updated"
        elif row.outcome == OUTCOME_DISMISSED or (item is not None and item.status == "dismissed"):
            state = "dismissed"
        else:
            state = "linked"
        job = jobs.get(row.job_id) if row.job_id is not None else None
        out.append(
            GmailUpdateOut(
                id=f"message-{row.id}",
                kind="message",
                state=state,
                date=message.date,
                data_origin=message.data_origin,
                detected_type=KIND_LABELS.get(row.kind, row.kind),
                message=message,
                job=_job_out(job) if job is not None else None,
                review=_item_out(session, item, row) if item is not None else None,
            )
        )
    return out


def _evidence_query(user_id: int, tab: str):
    query = select(GmailEvidence).where(
        GmailEvidence.user_id == user_id, GmailEvidence.outcome != OUTCOME_PENDING
    )
    if tab == "review":
        query = query.where(
            col(GmailEvidence.id).in_(
                select(GmailReviewItem.evidence_id).where(
                    GmailReviewItem.user_id == user_id, GmailReviewItem.status == "open"
                )
            )
        )
    return query


def _counts(session: Session, user_id: int) -> GmailUpdateCountsOut:
    messages = len(session.exec(select(GmailEvidence.id).where(
        GmailEvidence.user_id == user_id, GmailEvidence.outcome != OUTCOME_PENDING
    )).all())  # fmt: skip
    review = len(session.exec(select(GmailReviewItem.id).where(
        GmailReviewItem.user_id == user_id, GmailReviewItem.status == "open"
    )).all())  # fmt: skip
    alerts = len(session.exec(select(AlertImport.id).where(AlertImport.user_id == user_id)).all())
    return GmailUpdateCountsOut(all=messages + alerts, review=review, alerts=alerts)


def _account_address(session: Session, user_id: int) -> str | None:
    account = session.exec(select(GmailAccount).where(GmailAccount.user_id == user_id)).first()
    if account is None or account.data_origin != ORIGIN_LIVE or account.status != CONNECTED:
        return None
    return account.email or None


def list_updates(
    tab: str = "all", cursor: str | None = None, limit: int = PAGE_DEFAULT
) -> GmailUpdatesOut:
    """One page of the current user's Inbox, newest first.

    Args:
        tab: "all" (messages and alerts), "review" (open review items) or "alerts".
        cursor: `next_cursor` of the previous page; None for the first page.
        limit: rows per page (1–100).

    Raises:
        InvalidInputError: unknown tab or a malformed cursor.
    """
    if tab not in TABS:
        raise InvalidInputError({"tab": "Choose all, review or alerts."})
    limit = max(1, min(limit, PAGE_MAX))
    after = _Key.decode(cursor) if cursor else None
    user_id = current_user_id()
    with repo.session_scope() as session:
        rows: list[GmailEvidence | AlertImport] = []
        # Each table gives at most `limit + 1` rows past the cursor; merged and cut, they are
        # exactly the next page (ties on the date are broken by rank and id, as in _Key).
        if tab in ("all", "review"):
            query = _evidence_query(user_id, tab)
            if after is not None:
                # On the cursor's own moment only messages with a lower id follow a message;
                # none follow an alert (messages sort first).
                moment = after.date.astimezone(UTC)
                same_moment = (
                    and_(GmailEvidence.internal_date == moment, GmailEvidence.id < after.row_id)
                    if after.rank == 1
                    else False
                )
                query = query.where(or_(GmailEvidence.internal_date < moment, same_moment))
            query = query.order_by(GmailEvidence.internal_date.desc(), GmailEvidence.id.desc())
            rows += list(session.exec(query.limit(limit + 1)).all())
        if tab in ("all", "alerts"):
            # One row per alert email: few enough to order in Python (received_at can be NULL).
            alerts = session.exec(
                select(AlertImport)
                .where(AlertImport.user_id == user_id)
                .order_by(AlertImport.received_at.desc(), AlertImport.id.desc())
            ).all()
            rows += [row for row in alerts if after is None or _sort_key(row).before(after)]
        rows.sort(key=lambda row: _sort_key(row).as_tuple(), reverse=True)
        page, more = rows[:limit], len(rows) > limit

        messages = [row for row in page if isinstance(row, GmailEvidence)]
        by_id = {update.id: update for update in _message_updates(session, messages)}
        items = [
            by_id[f"message-{row.id}"] if isinstance(row, GmailEvidence) else _alert_out(row)
            for row in page
        ]
        return GmailUpdatesOut(
            items=items,
            next_cursor=_sort_key(page[-1]).encode() if more and page else None,
            counts=_counts(session, user_id),
            gmail_account=_account_address(session, user_id),
        )


def _update_for(session: Session, row: GmailEvidence) -> GmailUpdateOut:
    return _message_updates(session, [row])[0]


def _own_evidence(session: Session, evidence_id: int) -> GmailEvidence:
    row = session.get(GmailEvidence, evidence_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError("No such message.")
    return row


def decide_interview(evidence_id: int, confirm: bool) -> GmailInterviewDecisionOut:
    """Confirm (the card's next action becomes "Interview" at that time) or dismiss the
    interview time proposed for a message.

    Raises:
        NotFoundError: no such message for this user.
        InvalidInputError: the message has no open proposal, or no card to set it on.
    """
    from app.services import applications

    with repo.session_scope() as session:
        row = _own_evidence(session, evidence_id)
        if row.interview_at is None or row.interview_state != INTERVIEW_PROPOSED:
            raise InvalidInputError({"interview": "This message has no open interview time."})
        when = aware(row.interview_at)
        job = session.get(Job, row.job_id) if row.job_id is not None else None
        if confirm and (job is None or job.user_id != current_user_id()):
            raise InvalidInputError(
                {"interview": "Link the message to an application first, then confirm the time."}
            )
        notes = job.notes if job is not None else ""
        job_id = job.id if job is not None else None
    if confirm and job_id is not None and when is not None:
        # The board card's next action and its date and time (the same path as editing it).
        applications.save_notes(job_id, notes, INTERVIEW_NEXT_ACTION, when.date(), keep_time=when)
    with repo.session_scope() as session:
        row = _own_evidence(session, evidence_id)
        row.interview_state = INTERVIEW_CONFIRMED if confirm else INTERVIEW_DISMISSED
        session.add(row)
        session.commit()
        session.refresh(row)
        message = (
            "The interview time is the application's next action now."
            if confirm
            else "The proposed time was dismissed. The application is unchanged."
        )
        return GmailInterviewDecisionOut(update=_update_for(session, row), message=message)
