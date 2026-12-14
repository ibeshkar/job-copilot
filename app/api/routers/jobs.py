# What: board endpoints: the cards (grouped by column or as a filtered list), add a job from
#       pasted text or a typed link, read and edit one job, move a card, its history, undo,
#       delete, and the sample postings.
# Why: the web app's board and the header of the job page. A card's column changes only
#      through app/services/board.py (`transition`, source "manual"), which records every
#      move and makes it undoable. Creating a job makes no model call and no download; the
#      analysis is started separately (app/api/routers/workflow.py). Posting text in the
#      responses is untrusted plain text.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's board and job pages.

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from app import config as C
from app.api.deps import CurrentUser
from app.services import applications, board, workspace, workspace_views
from app.services.workspace_views import Board, JobCard, JobDetail
from app.utils.errors import NotFoundError

router = APIRouter(prefix="/jobs", tags=["jobs"])

JobStatusName = Literal["saved", "applied", "interview", "offer", "rejected"]


class JobCreate(BaseModel):
    """The add-job form: the pasted posting, or a link to it.

    With `text`, nothing is downloaded and `url` is only kept as the card's link. With only
    `url`, the analysis downloads that link when it starts (typing it here is what
    authorises exactly that download).
    """

    text: str | None = Field(default=None, max_length=C.JOB_TEXT_MAX_CHARS * 2)
    url: str | None = Field(default=None, max_length=C.URL_MAX_CHARS * 2)
    title: str = Field(default="", max_length=C.JOB_TITLE_MAX_CHARS * 2)
    company: str = Field(default="", max_length=C.COMPANY_MAX_CHARS * 2)
    # The column the card starts in. Applied, Interview and Offer need `applied_at`, the day
    # the user applied as they typed it (never inferred). The move is recorded and undoable.
    stage: JobStatusName = "saved"
    applied_at: date | None = None


class JobUpdate(BaseModel):
    """Fields to change; fields that are left out keep their value. An empty title or
    company keeps the current name; `next_action: null` clears the next action."""

    title: str | None = Field(default=None, max_length=C.JOB_TITLE_MAX_CHARS * 2)
    company: str | None = Field(default=None, max_length=C.COMPANY_MAX_CHARS * 2)
    notes: str | None = Field(default=None, max_length=C.NOTES_MAX_CHARS * 2)
    next_action: str | None = Field(default=None, max_length=C.SHORT_TEXT_MAX_CHARS * 2)
    next_action_date: date | None = None
    # The employer's web domain for its logo, e.g. "acme.com" (kept, never replaced by the
    # app). "" = no logo (initials); null = back to the domain the app finds itself.
    company_domain: str | None = Field(default=None, max_length=300)


class JobUpdated(BaseModel):
    job: JobDetail
    warnings: list[str] = Field(default_factory=list)  # e.g. a due date in the past


class MoveRequest(BaseModel):
    status: JobStatusName


class TransitionOut(BaseModel):
    """The outcome of asking to move a card. `applied=False` explains itself in `reason`
    (e.g. the card is already in that column)."""

    applied: bool
    job_id: int
    from_status: str
    to_status: str
    reason: str = ""
    event_id: int | None = None  # pass it to the undo endpoint

    @classmethod
    def of(cls, transition: board.Transition) -> "TransitionOut":
        return cls(**vars(transition))


class BoardEventOut(BaseModel):
    """One recorded move of a card. Only the latest move that is still in effect can be
    undone (`can_undo`)."""

    id: int
    job_id: int
    from_status: str
    to_status: str
    source: str  # manual | copilot | workflow | gmail | discovery
    source_ref: str | None = None
    evidence_at: datetime | None = None
    reason: str = ""
    created_at: datetime
    undone: bool
    can_undo: bool


class SampleJob(BaseModel):
    """A sample posting to try the app with."""

    label: str
    text: str


@router.get("")
def list_jobs(
    _user: CurrentUser,
    status: Annotated[JobStatusName | None, Query(description="Only this column")] = None,
) -> list[JobCard]:
    """The user's cards, newest first, optionally of one column."""
    return workspace_views.list_cards(status)


@router.get("/board")
def get_board(_user: CurrentUser) -> Board:
    """All cards grouped by column, in board order."""
    return workspace_views.board()


@router.get("/samples")
def sample_jobs(_user: CurrentUser) -> list[SampleJob]:
    return [SampleJob(label=label, text=text) for label, text in applications.sample_jobs().items()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_job(body: JobCreate, _user: CurrentUser) -> JobDetail:
    """Add a card from pasted text or a typed link, in Saved or in the stage given. Start its
    analysis with `POST /jobs/{job_id}/workflow/start`."""
    job_id = workspace.create_job(
        text=body.text,
        url=body.url,
        title=body.title,
        company=body.company,
        stage=body.stage,
        applied_at=body.applied_at,
    )
    return workspace_views.job_detail(job_id)


@router.get("/{job_id}")
def get_job(job_id: int, _user: CurrentUser) -> JobDetail:
    return workspace_views.job_detail(job_id)


@router.patch("/{job_id}")
def update_job(job_id: int, body: JobUpdate, _user: CurrentUser) -> JobUpdated:
    """Edit the names, the notes, the next action and its due date, and the employer's
    domain that its logo uses."""
    warnings = workspace.update_job(job_id, **body.model_dump(), changed=set(body.model_fields_set))
    return JobUpdated(job=workspace_views.job_detail(job_id), warnings=warnings)


@router.post("/{job_id}/move")
def move_job(job_id: int, body: MoveRequest, _user: CurrentUser) -> TransitionOut:
    """Move the card to another column. Recorded in its history and undoable."""
    moved = board.transition(job_id, body.status, source="manual", reason="Moved by you")
    return TransitionOut.of(moved)


@router.get("/{job_id}/history")
def job_history(job_id: int, _user: CurrentUser) -> list[BoardEventOut]:
    """The card's moves, newest first: who or what moved it and why."""
    return [BoardEventOut(**vars(event)) for event in board.history(job_id)]


@router.post("/{job_id}/history/{event_id}/undo")
def undo_move(job_id: int, event_id: int, _user: CurrentUser) -> TransitionOut:
    """Undo the card's latest move: it returns to the column it came from."""
    if not any(event.id == event_id for event in board.history(job_id)):
        raise NotFoundError(f"Board event {event_id} not found for job {job_id}")
    return TransitionOut.of(board.undo(event_id))


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: int, _user: CurrentUser) -> Response:
    """Delete the job with its drafts, saved workflow, interview and research."""
    workspace.delete_job(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
