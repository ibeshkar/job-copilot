# What: the Overview page's endpoints: GET /insights/activity (what changed and what needs the
#       user, newest first) and GET /insights/overview (the counts behind its tiles).
# Why: derived from stored data for the signed-in user only (app/services/overview.py); no
#      model call and no new table. The stage counts are the board's own, so the numbers on
#      Overview and on Applications always agree.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's Overview page.

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import CurrentUser
from app.services import overview

router = APIRouter(prefix="/insights", tags=["overview"])


class ActivityJobOut(BaseModel):
    id: int
    title: str  # plain text from a posting: render as text
    company: str
    company_domain: str | None = None
    status: str


class ActivityItemOut(BaseModel):
    """One line of the activity feed. `kind` says which of the optional fields are set:
    stage_move (event_id, from/to, source, reason, undone, can_undo), gmail_review
    (review_id, evidence_id, company = the message's employer, sender name or domain,
    detail = why it waits), approval (job, detail = the workflow's
    review stage), run_failed (run_kind, error_message, job if it worked on one) and
    next_action (job, title = the action, at = when it is due; detail "timed" or "day")."""

    id: str
    kind: overview.ActivityKind
    at: datetime
    title: str
    job: ActivityJobOut | None = None
    event_id: int | None = None
    from_status: str | None = None
    to_status: str | None = None
    source: str | None = None
    reason: str = ""
    undone: bool = False
    can_undo: bool = False
    review_id: int | None = None
    evidence_id: int | None = None
    company: str | None = None  # gmail_review only; plain text from a message header
    run_kind: str | None = None
    error_message: str | None = None
    detail: str = ""


class StageCountOut(BaseModel):
    status: Literal["saved", "applied", "interview", "offer", "rejected"]
    label: str
    count: int


class SavedSearchCountOut(BaseModel):
    id: int
    name: str
    total: int
    new_count: int  # first found by its latest run and not on the board
    last_run_at: datetime


class OverviewOut(BaseModel):
    stages: list[StageCountOut]  # in board order, Rejected last
    total: int
    interviews_next_7_days: int
    gmail_reviews_open: int
    waiting_for_you: int  # applications paused at a review step
    next_actions_due: int  # due today or overdue, closed cards left out
    failed_runs: int
    saved_searches: list[SavedSearchCountOut]
    new_jobs_today: int = 0  # still "New" in saved searches that ran today (user's timezone)
    new_jobs_search_id: int | None = None  # the search with the most of them


@router.get("/activity")
def get_activity(
    _user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> list[ActivityItemOut]:
    """Recent card moves, open Gmail reviews, applications waiting at a review, failed runs
    and next actions, newest first."""
    return [
        ActivityItemOut.model_validate(item, from_attributes=True)
        for item in overview.activity(limit)
    ]


@router.get("/overview")
def get_overview(_user: CurrentUser) -> OverviewOut:
    """The counts on the Overview page."""
    return OverviewOut.model_validate(overview.counts(), from_attributes=True)
