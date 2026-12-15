# What: the Overview page's data for the signed-in user: an activity feed (card moves, open
#       Gmail reviews, applications waiting at a review, failed background runs, upcoming next
#       actions) and the counts behind its tiles (cards per stage, interviews in the next 7
#       days, open Gmail reviews, next actions due, new results of saved searches).
# Why: one place derives "what changed and what needs me" from what is already stored. No
#      new table and no model call: every item is read from the board, the move history, the
#      Gmail review queue, the run log and the saved searches. The stage counts come from the
#      same card list the board shows (`workspace_views.list_cards`), so they always match.
# Used by: app/api/routers/overview.py.

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlmodel import col, select

from app.db import repo
from app.db.models import ApplicationEvent, Job, JobStatus, Run, utc_now
from app.discovery.models import JobListing, SearchRecord
from app.gmail.models import GmailEvidence, GmailReviewItem
from app.identity import current_user_id
from app.services import workspace_views
from app.services.workspace_views import JobCard, aware

ActivityKind = Literal["stage_move", "gmail_review", "approval", "run_failed", "next_action"]

FAILED_RUN_DAYS = 14  # a failed run older than this is no longer "needs attention"
INTERVIEW_DAYS = 7
NEW_RESULT_WINDOW = timedelta(minutes=10)  # first seen by the search's latest run
# Runs whose failure is shown where they happen (the chat, the help bot), not on Overview.
_QUIET_RUN_KINDS = frozenset({"chat", "chat_approval", "chat_retry", "help_bot"})
RUN_LABELS = {
    "analyse_fit": "Fit check",
    "fit_review": "Fit review",
    "claim_review": "Claim check",
    "draft_review": "Draft",
    "retry": "Application step",
    "learn_style": "Learning from your edit",
    "company_research": "Company research",
    "estimate_salary": "Salary estimate",
    "interview_start": "Interview practice",
    "interview_answer": "Interview practice",
    "interview_end": "Interview practice",
    "interview_retry": "Interview practice",
    "ingest_documents": "Document upload",
    "demo_documents": "Demo documents",
    "demo_persona": "Demo profile",
    "gmail_sync": "Gmail sync",
    "gmail_import": "Gmail import",
}


@dataclass
class JobRef:
    id: int
    title: str
    company: str
    company_domain: str | None
    status: str


@dataclass
class ActivityItem:
    id: str  # "move-12", "review-3", "approval-5", "run-<id>", "action-5"
    kind: ActivityKind
    at: datetime  # when it happened, or when it is due (next actions)
    title: str  # plain words, built here from stored values
    job: JobRef | None = None
    # stage_move
    event_id: int | None = None
    from_status: str | None = None
    to_status: str | None = None
    source: str | None = None
    reason: str = ""
    undone: bool = False
    can_undo: bool = False
    # gmail_review
    review_id: int | None = None
    evidence_id: int | None = None
    company: str | None = None  # the message's employer, sender name or domain, as stored
    # run_failed
    run_kind: str | None = None
    error_message: str | None = None
    # approval and next_action
    detail: str = ""


@dataclass
class StageCount:
    status: str
    label: str
    count: int


@dataclass
class SavedSearchCount:
    id: int
    name: str
    total: int
    new_count: int  # results first found by its latest run and not on the board
    last_run_at: datetime


@dataclass
class OverviewCounts:
    stages: list[StageCount]
    total: int
    interviews_next_7_days: int
    gmail_reviews_open: int
    waiting_for_you: int
    next_actions_due: int
    failed_runs: int
    saved_searches: list[SavedSearchCount] = field(default_factory=list)
    # Jobs still marked New in the saved searches that ran today (P9), and the search with
    # the most of them (the tile opens it filtered to New).
    new_jobs_today: int = 0
    new_jobs_search_id: int | None = None


def job_ref(card: JobCard) -> JobRef:
    return JobRef(card.id, card.title, card.company, card.company_domain, card.status)


def due_at(card: JobCard) -> datetime | None:
    """The next action's moment: its time when one was set, else the start of its day."""
    if card.next_action_at is not None:
        return aware(card.next_action_at)
    if card.next_action_date is not None:
        day = card.next_action_date
        return datetime(day.year, day.month, day.day, tzinfo=UTC)
    return None


def is_interview(card: JobCard) -> bool:
    return (
        card.status == JobStatus.INTERVIEW.value or "interview" in (card.next_action or "").lower()
    )


def upcoming_interviews(cards: Iterable[JobCard], now: datetime) -> list[JobCard]:
    """Open cards with an interview-like next action between today and 7 days ahead."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now + timedelta(days=INTERVIEW_DAYS)
    found = []
    for card in cards:
        due = due_at(card)
        if (
            due is not None
            and start <= due <= end
            and is_interview(card)
            and card.status != JobStatus.REJECTED.value
        ):
            found.append(card)
    return sorted(found, key=lambda card: due_at(card) or now)


def actions_due(cards: Iterable[JobCard], now: datetime) -> list[JobCard]:
    """Open cards whose next action is due today or overdue."""
    end_of_today = now.replace(hour=23, minute=59, second=59, microsecond=0)
    return [
        card
        for card in cards
        if card.status != JobStatus.REJECTED.value
        and card.next_action
        and (due := due_at(card)) is not None
        and due <= end_of_today
    ]


def failed_runs(now: datetime) -> list[Run]:
    """Failed or interrupted runs of the last two weeks that no later run of the same kind and
    subject has replaced."""
    since = now - timedelta(days=FAILED_RUN_DAYS)
    with repo.session_scope() as session:
        rows = session.exec(
            select(Run)
            .where(Run.user_id == current_user_id(), Run.created_at >= since)
            .order_by(col(Run.created_at).desc())
        ).all()
    latest: dict[tuple[str, str], Run] = {}
    for row in rows:  # newest first: the first one seen per kind and subject is the latest
        latest.setdefault((row.kind, row.subject), row)
    return [
        row
        for row in latest.values()
        if row.status in ("failed", "interrupted") and row.kind not in _QUIET_RUN_KINDS
    ]


def job_of_subject(subject: str, cards: dict[int, JobCard]) -> JobCard | None:
    kind, _, value = subject.partition(":")
    if kind == "job" and value.isdigit():
        return cards.get(int(value))
    return None


def open_reviews() -> list[tuple[GmailReviewItem, GmailEvidence | None]]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(GmailReviewItem)
            .where(GmailReviewItem.user_id == current_user_id(), GmailReviewItem.status == "open")
            .order_by(col(GmailReviewItem.created_at).desc())
        ).all()
        evidence = {
            row.id: row
            for row in session.exec(
                select(GmailEvidence).where(
                    col(GmailEvidence.id).in_([item.evidence_id for item in rows])
                )
            ).all()
        }
        pairs = [(item, evidence.get(item.evidence_id)) for item in rows]
    return pairs


def _moves(limit: int, cards: dict[int, JobCard]) -> list[ActivityItem]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.user_id == current_user_id())
            .order_by(col(ApplicationEvent.id).desc())
            .limit(limit)
        ).all()
        # The latest move still in effect per card: only that one can be undone.
        active = session.exec(
            select(ApplicationEvent)
            .where(
                ApplicationEvent.user_id == current_user_id(),
                col(ApplicationEvent.undone_at).is_(None),
            )
            .order_by(col(ApplicationEvent.id).desc())
        ).all()
    latest: dict[int, ApplicationEvent] = {}
    for row in active:
        latest.setdefault(row.job_id, row)
    items = []
    for row in rows:
        card = cards.get(row.job_id)
        if card is None or row.id is None:
            continue
        newest = latest.get(row.job_id)
        items.append(
            ActivityItem(
                id=f"move-{row.id}",
                kind="stage_move",
                at=aware(row.created_at) or utc_now(),
                title=f"{card.title} · {card.company}",
                job=job_ref(card),
                event_id=row.id,
                from_status=row.from_status,
                to_status=row.to_status,
                source=row.source,
                reason=row.reason,
                undone=row.undone_at is not None,
                can_undo=newest is not None
                and newest.id == row.id
                and card.status == row.to_status,
            )
        )
    return items


def review_company(evidence: GmailEvidence | None) -> str | None:
    """Who a message to review is from, as the Inbox names it: the employer the rules found,
    else the sender's display name (kept only when it is the employer's), else the domain."""
    if evidence is None:
        return None
    return evidence.employer or evidence.sender_name or evidence.sender_domain or None


def activity(limit: int = 30, *, now: datetime | None = None) -> list[ActivityItem]:
    """The user's recent activity and open items, newest first (a next action by its due
    moment, so upcoming ones lead). At most `limit` items."""
    now = now or utc_now()
    cards = {card.id: card for card in workspace_views.list_cards()}
    items: list[ActivityItem] = _moves(limit, cards)

    for review, evidence in open_reviews():
        items.append(
            ActivityItem(
                id=f"review-{review.id}",
                kind="gmail_review",
                at=aware(review.created_at) or now,
                title=(evidence.subject if evidence else "") or "A message to review",
                review_id=review.id,
                evidence_id=review.evidence_id,
                company=review_company(evidence),
                detail=review.reason,
            )
        )
    for card in cards.values():
        if card.waiting_for_you:
            items.append(
                ActivityItem(
                    id=f"approval-{card.id}",
                    kind="approval",
                    at=aware(card.updated_at) or now,
                    title=f"{card.title} · {card.company}",
                    job=job_ref(card),
                    detail=card.stage,
                )
            )
        due = due_at(card)
        if card.next_action and due is not None and card.status != JobStatus.REJECTED.value:
            items.append(
                ActivityItem(
                    id=f"action-{card.id}",
                    kind="next_action",
                    at=due,
                    title=card.next_action,
                    job=job_ref(card),
                    detail="timed" if card.next_action_at is not None else "day",
                )
            )
    for run in failed_runs(now):
        card = job_of_subject(run.subject, cards)
        label = RUN_LABELS.get(run.kind, run.kind.replace("_", " ").capitalize())
        items.append(
            ActivityItem(
                id=f"run-{run.id}",
                kind="run_failed",
                at=aware(run.finished_at or run.created_at) or now,
                title=label,
                job=job_ref(card) if card else None,
                run_kind=run.kind,
                error_message=run.error_message,
            )
        )
    items.sort(key=lambda item: item.at, reverse=True)
    return items[:limit]


def saved_search_counts(cards_on_board: set[int]) -> list[SavedSearchCount]:
    with repo.session_scope() as session:
        records = session.exec(
            select(SearchRecord)
            .where(SearchRecord.user_id == current_user_id(), col(SearchRecord.pinned).is_(True))
            .order_by(col(SearchRecord.last_run_at).desc())
        ).all()
        out = []
        for record in records:
            ids = [item["id"] for item in json.loads(record.result_json or "{}").get("items", [])]
            listings = (
                session.exec(
                    select(JobListing).where(
                        JobListing.user_id == record.user_id, col(JobListing.id).in_(ids)
                    )
                ).all()
                if ids
                else []
            )
            last_run = aware(record.last_run_at) or utc_now()
            new = [
                listing
                for listing in listings
                if (aware(listing.first_seen_at) or last_run) >= last_run - NEW_RESULT_WINDOW
                and (listing.saved_job_id is None or listing.saved_job_id not in cards_on_board)
            ]
            try:
                query = json.loads(record.criteria_json).get("query") or ""
            except (ValueError, AttributeError):
                query = ""
            out.append(
                SavedSearchCount(
                    id=record.id or 0,
                    name=record.name or query or "Saved search",
                    total=len(listings),
                    new_count=len(new),
                    last_run_at=last_run,
                )
            )
    return out


def counts(*, now: datetime | None = None) -> OverviewCounts:
    """The Overview tiles. Stage counts are the board's own columns."""
    now = now or utc_now()
    cards = workspace_views.list_cards()
    stages = [
        StageCount(
            status=status.value,
            label=workspace_views.STATUS_LABELS[status.value],
            count=sum(1 for card in cards if card.status == status.value),
        )
        for status in JobStatus
    ]
    with repo.session_scope() as session:
        open_reviews = len(
            session.exec(
                select(GmailReviewItem.id).where(
                    GmailReviewItem.user_id == current_user_id(),
                    GmailReviewItem.status == "open",
                )
            ).all()
        )
        board_ids = set(session.exec(select(Job.id).where(Job.user_id == current_user_id())).all())
        from app.discovery import daily

        new_today, new_search = daily.new_jobs_today(session, current_user_id(), now)
    return OverviewCounts(
        stages=stages,
        total=len(cards),
        interviews_next_7_days=len(upcoming_interviews(cards, now)),
        gmail_reviews_open=open_reviews,
        waiting_for_you=sum(1 for card in cards if card.waiting_for_you),
        next_actions_due=len(actions_due(cards, now)),
        failed_runs=len(failed_runs(now)),
        saved_searches=saved_search_counts({i for i in board_ids if i is not None}),
        new_jobs_today=new_today,
        new_jobs_search_id=new_search,
    )
