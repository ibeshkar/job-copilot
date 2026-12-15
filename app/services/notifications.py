# What: the header bell's notifications for the signed-in user, derived from what is stored:
#       cards moved by an email or from Find jobs, Gmail messages waiting for a decision,
#       interviews in the next 48 hours, background runs that failed, and new results of
#       saved searches. Plus the one stored value behind "unread": `notifications_seen_at`.
# Why: no event table to keep in sync (plan deviation 8). Every item has a stable id built from
#      the row it comes from ("move-<event id>", "review-<id>", "run-<id>",
#      "interview-<card>-<moment>", "search-<id>-<run time>"), so the same event is one
#      notification however often it is read or synced again. An item is unread when it
#      happened after the user last opened the bell. No model call; no message or posting text.
# Used by: app/api/routers/notifications.py.

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from sqlmodel import col, select

from app.db import repo
from app.db.models import ApplicationEvent, Job, JobStatus, User, utc_now
from app.discovery.models import SearchRecord
from app.identity import current_user_id
from app.services import overview, workspace_views
from app.services.overview import JobRef
from app.services.workspace_views import JobCard, aware

NotificationKind = Literal[
    "stage_move", "gmail_review", "interview_soon", "run_failed", "saved_search_new"
]

MOVE_DAYS = 30  # moves by an email or Find jobs older than this are no longer news
INTERVIEW_HOURS = 48
_NOTIFYING_SOURCES = ("gmail", "discovery")  # moves the user didn't make on this screen


@dataclass
class Notification:
    id: str
    kind: NotificationKind
    at: datetime  # when it happened (an interview: when it came within 48 hours)
    title: str  # plain text built here from stored values
    unread: bool = False
    job: JobRef | None = None
    company: str | None = None  # gmail_review: the message's employer, sender name or domain
    # stage_move
    from_status: str | None = None
    to_status: str | None = None
    source: str | None = None
    # gmail_review
    review_id: int | None = None
    evidence_id: int | None = None
    # interview_soon
    due_at: datetime | None = None
    timed: bool = False  # False: only the day is known
    # run_failed
    run_kind: str | None = None
    error_message: str | None = None
    # saved_search_new
    search_id: int | None = None
    new_count: int = 0


@dataclass
class NotificationFeed:
    items: list[Notification] = field(default_factory=list)
    unread_count: int = 0
    seen_at: datetime | None = None


def _moves(cards: dict[int, JobCard], now: datetime) -> list[Notification]:
    since = now - timedelta(days=MOVE_DAYS)
    with repo.session_scope() as session:
        rows = session.exec(
            select(ApplicationEvent).where(
                ApplicationEvent.user_id == current_user_id(),
                col(ApplicationEvent.source).in_(_NOTIFYING_SOURCES),
                col(ApplicationEvent.undone_at).is_(None),
                ApplicationEvent.created_at >= since,
            )
        ).all()
    items = []
    for row in rows:
        card = cards.get(row.job_id)
        if card is None or row.id is None:
            continue
        items.append(
            Notification(
                id=f"move-{row.id}",
                kind="stage_move",
                at=aware(row.created_at) or now,
                title=f"{card.title} · {card.company}",
                job=overview.job_ref(card),
                from_status=row.from_status,
                to_status=row.to_status,
                source=row.source,
            )
        )
    return items


def _reviews(now: datetime) -> list[Notification]:
    return [
        Notification(
            id=f"review-{review.id}",
            kind="gmail_review",
            at=aware(review.created_at) or now,
            title=(evidence.subject if evidence else "") or "A message to review",
            company=overview.review_company(evidence),
            review_id=review.id,
            evidence_id=review.evidence_id,
        )
        for review, evidence in overview.open_reviews()
    ]


def _interviews(cards: dict[int, JobCard], now: datetime) -> list[Notification]:
    """Interview-like next actions from the start of today to 48 hours ahead (a day-only one
    counts for its whole day). It "happens" when it came within 48 hours, or when the card
    last changed if the interview was added later, so a new one is unread."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now + timedelta(hours=INTERVIEW_HOURS)
    items = []
    for card in cards.values():
        due = overview.due_at(card)
        timed = card.next_action_at is not None
        if (
            due is None
            or card.status == JobStatus.REJECTED.value
            or not overview.is_interview(card)
            or due > end
            or due < (now if timed else start)
        ):
            continue
        became = max(due - timedelta(hours=INTERVIEW_HOURS), aware(card.updated_at) or now)
        items.append(
            Notification(
                id=f"interview-{card.id}-{due:%Y%m%dT%H%M}",
                kind="interview_soon",
                at=min(became, now),
                title=card.next_action or "Interview",
                job=overview.job_ref(card),
                due_at=due,
                timed=timed,
            )
        )
    return items


def _failed_runs(cards: dict[int, JobCard], now: datetime) -> list[Notification]:
    items = []
    for run in overview.failed_runs(now):
        card = overview.job_of_subject(run.subject, cards)
        items.append(
            Notification(
                id=f"run-{run.id}",
                kind="run_failed",
                at=aware(run.finished_at or run.created_at) or now,
                title=overview.RUN_LABELS.get(run.kind, run.kind.replace("_", " ").capitalize()),
                job=overview.job_ref(card) if card else None,
                run_kind=run.kind,
                error_message=run.error_message,
            )
        )
    return items


def _saved_searches() -> list[Notification]:
    """One item per scheduled run of a saved search that found new jobs (P9), from the run
    log the daily runs keep; a run with nothing new is no item. A saved search without any
    logged run (never run daily) keeps the P7 rule: its latest run's new results."""
    from app.discovery import daily

    with repo.session_scope() as session:
        board = set(session.exec(select(Job.id).where(Job.user_id == current_user_id())).all())
        logged = {
            record.id
            for record in session.exec(
                select(SearchRecord).where(SearchRecord.user_id == current_user_id())
            ).all()
            if daily.has_run_log(record)
        }
        runs = [
            Notification(
                id=f"search-{news.search_id}-{int(news.at.timestamp())}",
                kind="saved_search_new",
                at=news.at,
                title=news.name,
                search_id=news.search_id,
                new_count=news.new,
            )
            for news in daily.daily_news(session, current_user_id())
        ]
    return runs + [
        Notification(
            id=f"search-{search.id}-{int(search.last_run_at.timestamp())}",
            kind="saved_search_new",
            at=search.last_run_at,
            title=search.name,
            search_id=search.id,
            new_count=search.new_count,
        )
        for search in overview.saved_search_counts({i for i in board if i is not None})
        if search.new_count > 0 and search.id not in logged
    ]


def _seen_at() -> datetime | None:
    with repo.session_scope() as session:
        user = session.get(User, current_user_id())
        return aware(user.notifications_seen_at) if user else None


def feed(limit: int = 20, *, now: datetime | None = None) -> NotificationFeed:
    """The newest `limit` notifications and how many of all of them are unread."""
    now = now or utc_now()
    cards = {card.id: card for card in workspace_views.list_cards()}
    items = [
        *_moves(cards, now),
        *_reviews(now),
        *_interviews(cards, now),
        *_failed_runs(cards, now),
        *_saved_searches(),
    ]
    seen = _seen_at()
    for item in items:
        item.unread = seen is None or item.at > seen
    items.sort(key=lambda item: (item.at, item.id), reverse=True)
    return NotificationFeed(
        items=items[:limit], unread_count=sum(item.unread for item in items), seen_at=seen
    )


def mark_seen(until: datetime | None = None, *, now: datetime | None = None) -> datetime:
    """Everything up to `until` (default: now; never later than now) counts as seen. The
    marker never moves back, so an older tab can't make read items unread again."""
    now = now or utc_now()
    target = min(aware(until) or now, now)
    with repo.session_scope() as session:
        user = session.get(User, current_user_id())
        if user is None:
            return target
        current = aware(user.notifications_seen_at)
        if current is None or target > current:
            user.notifications_seen_at = target
            session.add(user)
            session.commit()
            current = target
    return current
