# What: mock interview endpoints: where a job's practice interview stands, start it, answer
#       the open question (scored with coaching), end it early, retry an interrupted step,
#       rate the feedback, and the finished interviews (per job, and an overview of all jobs
#       to resume from).
# Why: the interview pauses after every question, like the application workflow. The GET
#      returns the open question and the transcript from saved state, so a refresh shows the
#      same question; every step that calls the model is a run (202 + RunOut).
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's interview page.
#
# The result of each run is {"ok", "job_id", "stage", …}: read the interview again.

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from app import config as C
from app.agent.state import InterviewQuestion, InterviewSummary, InterviewTurn
from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.services import interview, runs
from app.services import interview_sessions as sessions
from app.services.interview_sessions import interview_subject

# Paths are spelled out: the interview belongs to a job (/jobs/{id}/interview), and the
# overview of all interviews lives under /interview.
router = APIRouter(tags=["interview"])

InterviewStage = Literal["unavailable", "not_started", "question", "interrupted", "finished"]


class SavedInterviewSummary(BaseModel):
    """One finished interview."""

    id: int
    job_id: int
    created_at: datetime | None = None
    overall_score: float | None = None  # mean of the 1-5 scores
    answered: int


class SavedInterviewOut(SavedInterviewSummary):
    turns: list[InterviewTurn]


class InterviewOut(BaseModel):
    """Where the job's interview stands.

    stage:
        unavailable: finish the job's fit analysis first (`message` says so).
        not_started: no interview yet.
        question: `current` is waiting for an answer (`number` of `total`).
        interrupted: a step broke off; retry continues it, scored answers are kept.
        finished: `summary` and `overall_score` are ready (`summary` is null if the
            interview was ended before any answer).
    """

    job_id: int
    stage: InterviewStage
    message: str = ""
    turns: list[InterviewTurn]  # question, answer, feedback and the evidence it could use
    current: InterviewQuestion | None = None
    number: int = 0
    total: int
    answered: int
    summary: InterviewSummary | None = None
    overall_score: float | None = None
    ended_early: bool = False
    past: list[SavedInterviewSummary]
    latest_run: RunOut | None = None


class InterviewOverviewOut(BaseModel):
    """One job's interview practice in the overview."""

    job_id: int
    title: str
    company: str
    company_domain: str | None = None  # the employer's web domain, for its logo
    stage: InterviewStage
    number: int
    total: int
    answered: int
    can_resume: bool
    finished_count: int
    last_score: float | None = None
    last_finished_at: datetime | None = None


class AnswerRequest(BaseModel):
    text: str = Field(max_length=C.ANSWER_MAX_CHARS * 2)
    # The number of the question being answered. If another question is open by now (a
    # second click, an old tab), the answer is refused with 409 instead of being scored
    # against the wrong question.
    question_number: int | None = Field(default=None, ge=1, le=100)


class InterviewRatingRequest(BaseModel):
    rating: Literal[1, -1]


def _summary(saved: sessions.SavedInterview) -> dict:
    return {
        "id": saved.id,
        "job_id": saved.job_id,
        "created_at": saved.created_at,
        "overall_score": saved.overall_score,
        "answered": saved.answered,
    }


@router.get("/interview/sessions")
def list_interviews(_user: CurrentUser) -> list[InterviewOverviewOut]:
    """Every job with where its interview stands; the ones that can be resumed come first."""
    return [InterviewOverviewOut(**vars(row)) for row in sessions.overview()]


@router.get("/jobs/{job_id}/interview")
def get_interview(job_id: int, _user: CurrentUser) -> InterviewOut:
    view = sessions.view(job_id)
    latest = runs.latest(interview_subject(job_id))
    return InterviewOut(
        job_id=job_id,
        stage=view.stage,
        message=interview.NEEDS_ANALYSIS if view.stage == "unavailable" else "",
        turns=view.turns,
        current=view.current,
        number=view.number,
        total=view.total,
        answered=sum(1 for turn in view.turns if turn.feedback is not None),
        summary=view.summary,
        overall_score=view.overall_score,
        ended_early=view.ended_early,
        past=[SavedInterviewSummary(**_summary(s)) for s in sessions.saved_interviews(job_id)],
        latest_run=RunOut.of(latest) if latest else None,
    )


@router.post("/jobs/{job_id}/interview/start", status_code=status.HTTP_202_ACCEPTED)
def start_interview(
    job_id: int, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Start a new practice interview (an unfinished one is replaced) and write question 1."""
    return launch(
        "interview_start",
        interview_subject(job_id),
        idempotency_key,
        lambda: sessions.check_start(job_id),
        lambda _checked, progress: sessions.run_start(job_id, progress),
        join_active=True,
    )


@router.post("/jobs/{job_id}/interview/answer", status_code=status.HTTP_202_ACCEPTED)
def answer_question(
    job_id: int, body: AnswerRequest, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Submit the answer to the open question: it is scored with coaching, then the next
    question (or the summary after the last one) is written."""
    return launch(
        "interview_answer",
        interview_subject(job_id),
        idempotency_key,
        lambda: sessions.check_answer(job_id, body.text, body.question_number),
        lambda _checked, progress: sessions.run_answer(job_id, body.text, progress),
    )


@router.post("/jobs/{job_id}/interview/end", status_code=status.HTTP_202_ACCEPTED)
def end_interview(
    job_id: int, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """End the interview now and summarise the answers given so far."""
    return launch(
        "interview_end",
        interview_subject(job_id),
        idempotency_key,
        lambda: sessions.check_end(job_id),
        lambda _checked, progress: sessions.run_end(job_id, progress),
        join_active=True,
    )


@router.post("/jobs/{job_id}/interview/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_interview(
    job_id: int, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Continue an interrupted interview step. Answers that were scored are kept."""
    return launch(
        "interview_retry",
        interview_subject(job_id),
        idempotency_key,
        lambda: sessions.check_retry(job_id),
        lambda _checked, progress: sessions.run_retry(job_id, progress),
        join_active=True,
    )


@router.post("/jobs/{job_id}/interview/rating", status_code=status.HTTP_204_NO_CONTENT)
def rate_interview(job_id: int, body: InterviewRatingRequest, _user: CurrentUser) -> Response:
    """Rate the interview feedback (linked to the finished interview it is about)."""
    sessions.own_job(job_id)
    interview.rate(job_id, body.rating)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/jobs/{job_id}/interview/sessions")
def list_job_interviews(job_id: int, _user: CurrentUser) -> list[SavedInterviewSummary]:
    """The job's finished interviews, newest first."""
    return [SavedInterviewSummary(**_summary(s)) for s in sessions.saved_interviews(job_id)]


@router.get("/jobs/{job_id}/interview/sessions/{session_id}")
def get_job_interview(job_id: int, session_id: int, _user: CurrentUser) -> SavedInterviewOut:
    """One finished interview with its questions, answers and feedback."""
    saved = sessions.saved_interview(job_id, session_id)
    return SavedInterviewOut(**_summary(saved), turns=saved.turns)
