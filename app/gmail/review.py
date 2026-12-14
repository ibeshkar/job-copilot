# What: the review queue for uncertain matches (accept or reject), the evidence behind a
#       card ("why did this card move?") and undo of a move a message caused.
# Why: an uncertain message must wait for the user instead of moving a card, and a move the
#      app made on its own must be explainable and reversible. Accepting an item goes through
#      the same board rules as the automatic path: the board keeps the previous stage, the
#      email's date and `gmail:<message id>`, and still protects a newer manual correction.
# Used by: app/api/routers/gmail.py, tests/test_gmail_*.py.

import json

from sqlmodel import Session, col, select

from app.companies.domain import employer_domain_from_sender
from app.db import repo
from app.db.models import ApplicationEvent, Job
from app.gmail import clock, sync
from app.gmail.classify import KIND_LABELS, rule_phrases
from app.gmail.errors import ReviewResolvedError
from app.gmail.models import (
    ORIGIN_LIVE,
    OUTCOME_DISMISSED,
    GmailAccount,
    GmailEvidence,
    GmailReviewItem,
    aware,
)
from app.gmail.schemas import (
    GmailCandidateOut,
    GmailEvidenceListOut,
    GmailEvidenceOut,
    GmailInterviewOut,
    GmailJobEvidenceOut,
    GmailMoveOut,
    GmailReviewItemOut,
    GmailReviewListOut,
    GmailReviewResolutionOut,
    GmailUndoOut,
)
from app.identity import current_user_id
from app.services import board
from app.utils.errors import InvalidInputError, NotFoundError

EVIDENCE_PAGE_MAX = 200


# ---------------------------------------------------------------- views


def _origins(session: Session) -> dict[int, str]:
    """account id → "live" | "fixture" for the current user's mailbox rows."""
    rows = session.exec(select(GmailAccount).where(GmailAccount.user_id == current_user_id())).all()
    return {row.id: row.data_origin for row in rows}


def _moves(session: Session, rows: list[GmailEvidence]) -> dict[int, GmailMoveOut]:
    """event id → the board move, for the evidence rows that moved a card."""
    event_ids = [row.event_id for row in rows if row.event_id is not None]
    if not event_ids:
        return {}
    events = session.exec(
        select(ApplicationEvent).where(
            ApplicationEvent.id.in_(event_ids), ApplicationEvent.user_id == current_user_id()
        )
    ).all()
    # Only a card's latest move that is still in effect can be undone (app/services/board.py).
    undoable: set[int] = set()
    for job_id in {event.job_id for event in events}:
        job = session.get(Job, job_id)
        latest = session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.job_id == job_id, ApplicationEvent.undone_at.is_(None))
            .order_by(ApplicationEvent.id.desc())
        ).first()
        if job is not None and latest is not None and job.status == latest.to_status:
            undoable.add(latest.id)
    return {
        event.id: GmailMoveOut(
            event_id=event.id,
            from_status=event.from_status,
            to_status=event.to_status,
            evidence_at=aware(event.evidence_at),
            source_ref=event.source_ref,
            reason=event.reason,
            moved_at=aware(event.created_at),
            undone=event.undone_at is not None,
            can_undo=event.id in undoable,
        )
        for event in events
    }


def _job_domains(session: Session, rows: list[GmailEvidence]) -> dict[int, str | None]:
    """The logo domain of each card the messages are linked to (the current user's only)."""
    ids = {row.job_id for row in rows if row.job_id is not None}
    if not ids:
        return {}
    jobs = session.exec(
        select(Job).where(col(Job.id).in_(ids), Job.user_id == current_user_id())
    ).all()
    return {job.id: job.company_domain for job in jobs if job.id is not None}


def _evidence_out(
    row: GmailEvidence,
    origins: dict[int, str],
    moves: dict[int, GmailMoveOut],
    domains: dict[int, str | None],
):
    if row.job_id is not None and row.job_id in domains:
        company_domain = domains[row.job_id]
    else:
        company_domain = employer_domain_from_sender(row.sender_domain)
    return GmailEvidenceOut(
        id=row.id,
        data_origin=origins.get(row.account_id, ORIGIN_LIVE),
        message_id=row.message_id,
        thread_id=row.thread_id,
        date=aware(row.internal_date),
        direction=row.direction,
        sender_domain=row.sender_domain,
        sender_name=row.sender_name,
        subject=row.subject,
        kind=row.kind,
        kind_label=KIND_LABELS.get(row.kind, row.kind),
        confidence=row.confidence,
        signals=rule_phrases(json.loads(row.signals_json or "[]")),
        req_id=row.req_id,
        employer=row.employer,
        company_domain=company_domain,
        role=row.role,
        job_id=row.job_id,
        outcome=row.outcome,
        outcome_reason=row.outcome_reason,
        created_card=row.created_card,
        move=moves.get(row.event_id) if row.event_id is not None else None,
        interview=GmailInterviewOut(
            at=aware(row.interview_at), timezone=row.interview_tz, state=row.interview_state
        )
        if row.interview_at is not None and row.interview_tz and row.interview_state
        else None,
    )


def _evidence_list(session: Session, rows: list[GmailEvidence]) -> list[GmailEvidenceOut]:
    origins, moves, domains = _origins(session), _moves(session, rows), _job_domains(session, rows)
    return [_evidence_out(row, origins, moves, domains) for row in rows]


def list_evidence(limit: int = 50) -> GmailEvidenceListOut:
    """The kept messages of the current user, newest first (the Gmail page's activity list)."""
    limit = max(1, min(limit, EVIDENCE_PAGE_MAX))
    user_id = current_user_id()
    with repo.session_scope() as session:
        rows = session.exec(
            select(GmailEvidence)
            .where(GmailEvidence.user_id == user_id)
            .order_by(GmailEvidence.internal_date.desc(), GmailEvidence.id.desc())
            .limit(limit)
        ).all()
        total = len(
            session.exec(select(GmailEvidence.id).where(GmailEvidence.user_id == user_id)).all()
        )
        return GmailEvidenceListOut(items=_evidence_list(session, list(rows)), total=total)


def job_evidence(job_id: int) -> GmailJobEvidenceOut:
    """Why a card is where it is: the messages linked to it and the moves they caused.

    Raises:
        NotFoundError: no such card for this user.
    """
    with repo.session_scope() as session:
        job = repo.get_job(session, job_id)
        rows = session.exec(
            select(GmailEvidence)
            .where(GmailEvidence.user_id == current_user_id(), GmailEvidence.job_id == job_id)
            .order_by(GmailEvidence.internal_date.desc(), GmailEvidence.id.desc())
        ).all()
        return GmailJobEvidenceOut(
            job_id=job.id,
            title=job.title,
            company=job.company,
            company_domain=job.company_domain,
            status=job.status,
            status_source=job.status_source,
            items=_evidence_list(session, list(rows)),
        )


# ---------------------------------------------------------------- review queue


def _candidates(session: Session, item: GmailReviewItem) -> list[GmailCandidateOut]:
    """The candidate cards as they are now (a card deleted since is left out)."""
    found: list[GmailCandidateOut] = []
    for entry in json.loads(item.candidates_json or "[]"):
        job = session.get(Job, entry.get("job_id"))
        if job is None or job.user_id != current_user_id():
            continue
        found.append(
            GmailCandidateOut(
                job_id=job.id,
                title=job.title,
                company=job.company,
                company_domain=job.company_domain,
                status=job.status,
                score=int(entry.get("score", 0)),
                reasons=[str(reason) for reason in entry.get("reasons", [])],
            )
        )
    return found


def _item_out(session: Session, item: GmailReviewItem, row: GmailEvidence) -> GmailReviewItemOut:
    return GmailReviewItemOut(
        id=item.id,
        status=item.status,
        reason=item.reason,
        proposed_status=item.proposed_status,
        can_create_card=item.can_create_card,
        candidates=_candidates(session, item),
        message=_evidence_list(session, [row])[0],
        resolved_job_id=item.resolved_job_id,
        resolved_at=aware(item.resolved_at),
        created_at=aware(item.created_at),
    )


def list_review(status: str | None = "open") -> GmailReviewListOut:
    """The review queue, oldest message first. `status=None` lists resolved items too."""
    user_id = current_user_id()
    with repo.session_scope() as session:
        query = (
            select(GmailReviewItem, GmailEvidence)
            .where(
                GmailReviewItem.user_id == user_id,
                GmailReviewItem.evidence_id == GmailEvidence.id,
            )
            .order_by(GmailEvidence.internal_date, GmailReviewItem.id)
        )
        if status is not None:
            query = query.where(GmailReviewItem.status == status)
        items = [_item_out(session, item, row) for item, row in session.exec(query).all()]
        open_count = len(
            session.exec(
                select(GmailReviewItem.id).where(
                    GmailReviewItem.user_id == user_id, GmailReviewItem.status == "open"
                )
            ).all()
        )
        return GmailReviewListOut(items=items, open_count=open_count)


def _open_item(session: Session, item_id: int) -> tuple[GmailReviewItem, GmailEvidence]:
    """The current user's open review item and its message.

    Raises:
        NotFoundError: no such item for this user (also for another user's id).
        ReviewResolvedError: it was already accepted or rejected.
    """
    item = session.get(GmailReviewItem, item_id)
    if item is None or item.user_id != current_user_id():
        raise NotFoundError(f"Review item {item_id} not found")
    if item.status != "open":
        raise ReviewResolvedError("review item already resolved")
    row = session.get(GmailEvidence, item.evidence_id)
    if row is None:
        raise NotFoundError(f"Evidence of review item {item_id} not found")
    return item, row


def accept(
    item_id: int,
    *,
    job_id: int | None = None,
    create_card: bool = False,
    title: str = "",
    company: str = "",
) -> GmailReviewResolutionOut:
    """Accept a review item: link its message to a card (an existing one, or a new one) and
    apply the stage it confirms, in one transaction.

    The move goes through the board with the email's date, so a correction the user made
    after the message was sent still wins; the answer then says why the card stayed.

    Raises:
        NotFoundError: unknown item, or `job_id` is not one of the user's cards.
        ReviewResolvedError: the item was already resolved.
        InvalidInputError: neither a card nor "create a card" was chosen, or creating a card
            is not possible for this message.
    """
    with repo.session_scope() as session:
        item, row = _open_item(session, item_id)
        if create_card and job_id is not None:
            raise InvalidInputError({"job_id": "Choose a card or create one, not both."})
        if create_card:
            if not item.can_create_card:
                raise InvalidInputError(
                    {"create_card": "This message doesn't say enough to create a card."}
                )
            job_id = sync.create_card(session, row, title, company).id
            row.created_card = True
        elif job_id is None:
            raise InvalidInputError({"job_id": "Choose the card this message belongs to."})
        else:
            repo.get_job(session, job_id)  # ownership: another user's card answers 404
        transition = sync.apply_to_card(
            session, row, job_id, item.proposed_status, "you confirmed this match"
        )
        item.status, item.resolved_job_id, item.resolved_at = "confirmed", job_id, clock.now()
        session.add(item)
        session.flush()
        moved = bool(transition and transition.applied)
        if transition is None:
            message = "Linked to the card for reference."
        elif moved:
            message = f"Card moved to {transition.to_status}."
        else:
            message = f"Linked to the card. It stayed where it was: {transition.reason}"
        return GmailReviewResolutionOut(
            item=_item_out(session, item, row),
            job_id=job_id,
            card_created=create_card,
            moved=moved,
            from_status=transition.from_status if transition else None,
            to_status=transition.to_status if transition else None,
            event_id=transition.event_id if moved else None,
            message=message,
        )


def reject(item_id: int) -> GmailReviewItemOut:
    """Reject a review item: the message is not linked to any card and is not asked again.

    Raises:
        NotFoundError, ReviewResolvedError.
    """
    with repo.session_scope() as session:
        item, row = _open_item(session, item_id)
        item.status, item.resolved_at = "dismissed", clock.now()
        row.outcome, row.outcome_reason = OUTCOME_DISMISSED, "You dismissed this message."
        session.add(item)
        session.add(row)
        session.flush()
        return _item_out(session, item, row)


# ---------------------------------------------------------------- undo


def undo_move(event_id: int) -> GmailUndoOut:
    """Undo a move a message caused: the card returns to its previous stage.

    The board records the undo as a manual correction, so neither the same message nor an
    older one moves the card again.

    Raises:
        NotFoundError: no such Gmail move for this user.
        InvalidInputError: it is not the card's most recent move.
    """
    with repo.session_scope() as session:
        event = session.get(ApplicationEvent, event_id)
        if event is None or event.user_id != current_user_id() or event.source != "gmail":
            raise NotFoundError(f"Gmail move {event_id} not found")
    done = board.undo(event_id)
    return GmailUndoOut(
        job_id=done.job_id,
        event_id=event_id,
        from_status=done.from_status,
        to_status=done.to_status,
        message=f"Undone: the card is back in {done.to_status}.",
    )
