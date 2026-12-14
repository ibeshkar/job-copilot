# What: GET /notifications (the header bell's list and unread count) and
#      POST /notifications/seen (opening the bell marks what it showed as read).
# Why: notifications are derived from stored data for the signed-in user only
#      (app/services/notifications.py); the one stored value is when the user last looked.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's header bell.

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import CurrentUser
from app.api.routers.overview import ActivityJobOut
from app.services import notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    """One notification. `kind` says which optional fields are set: stage_move (job, from/to,
    source "gmail" or "discovery"), gmail_review (company, review_id, evidence_id; title = the
    subject), interview_soon (job, due_at, timed; title = the next action), run_failed
    (run_kind, error_message, job if it worked on one; title = what ran) and saved_search_new
    (search_id, new_count; title = the search's name)."""

    id: str  # stable: the same event is always the same id
    kind: notifications.NotificationKind
    at: datetime
    title: str  # plain text: render as text
    unread: bool
    job: ActivityJobOut | None = None
    company: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    source: str | None = None
    review_id: int | None = None
    evidence_id: int | None = None
    due_at: datetime | None = None
    timed: bool = False
    run_kind: str | None = None
    error_message: str | None = None
    search_id: int | None = None
    new_count: int = 0


class NotificationsOut(BaseModel):
    items: list[NotificationOut]  # newest first
    unread_count: int  # of all current notifications, not only the listed ones
    seen_at: datetime | None  # None: the bell was never opened


class MarkSeenIn(BaseModel):
    # The newest notification the user was shown; everything up to it counts as seen.
    # Omitted: up to now.
    until: datetime | None = None


class MarkSeenOut(BaseModel):
    seen_at: datetime
    unread_count: int


@router.get("")
def get_notifications(
    _user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> NotificationsOut:
    """The newest notifications, each marked unread if it happened after the bell was last
    opened."""
    return NotificationsOut.model_validate(notifications.feed(limit), from_attributes=True)


@router.post("/seen")
def post_notifications_seen(_user: CurrentUser, body: MarkSeenIn | None = None) -> MarkSeenOut:
    """Mark everything up to `until` (default now) as seen. The marker never moves back."""
    seen = notifications.mark_seen(body.until if body else None)
    return MarkSeenOut(seen_at=seen, unread_count=notifications.feed(1).unread_count)
