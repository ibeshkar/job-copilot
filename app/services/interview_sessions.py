# What: the mock interview for the web API: each step checked before it runs as a background
#       action, the saved (finished) interviews of a job with their transcripts, and an
#       overview of the interviews across all jobs, so one can be resumed from a list.
# Why: the Streamlit tab kept the "which question is open" state in the page. The API reads
#      it from the saved interview on every request, refuses an answer to a question that
#      is no longer the open one, and never starts a paid step for a request that can't work.
#      The interview graph is only reached through app/services/interview.py.
# Used by: app/api/routers/interview.py, tests.

import json
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import ValidationError

from app.agent.state import InterviewTurn
from app.db import repo
from app.guards.input_guard import check_interview_answer
from app.services import interview
from app.services.applications import ProgressFn, RunResult
from app.services.conflicts import ConflictError, NotWaitingError
from app.services.workspace import StepResult, require_ai, step_result
from app.services.workspace_views import aware
from app.utils.errors import InvalidInputError, NotFoundError

NO_QUESTION_MESSAGE = "No question is waiting for an answer."
OTHER_QUESTION_MESSAGE = (
    "This answer belongs to a question that was already answered. Please reload the interview."
)
NOTHING_TO_RETRY_MESSAGE = "There is no interrupted interview step to continue."


def interview_subject(job_id: int) -> str:
    """The run subject of a job's mock interview (one step at a time)."""
    return f"job:{job_id}:interview"


def own_job(job_id: int) -> None:
    """Raises NotFoundError unless the job is the current user's."""
    with repo.session_scope() as session:
        repo.get_job(session, job_id)


def view(job_id: int) -> interview.InterviewView:
    """Where the job's interview stands.

    Raises:
        NotFoundError: no such job for this user.
    """
    own_job(job_id)
    return interview.get_view(job_id)


# ---------------------------------------------------------------- steps (runs)


def check_start(job_id: int) -> None:
    """Raises: NotFoundError, ConfigError (no model), ConflictError (no fit analysis yet)."""
    own_job(job_id)
    require_ai()
    if interview.build_setup(job_id) is None:
        raise ConflictError("No fit analysis", user_message=interview.NEEDS_ANALYSIS)


def check_answer(job_id: int, text: str, question_number: int | None) -> None:
    """Validate an answer before it is scored.

    Raises:
        NotWaitingError: no question is open.
        ConflictError: `question_number` is not the open question (a second click, or an
            old tab).
        InvalidInputError: the answer is empty, too short, too long, or tries to change the
            coach's instructions.
    """
    current = view(job_id)
    require_ai()
    if current.stage != "question":
        raise NotWaitingError("No open question", user_message=NO_QUESTION_MESSAGE)
    if question_number is not None and question_number != current.number:
        raise ConflictError("Another question is open", user_message=OTHER_QUESTION_MESSAGE)
    checked = check_interview_answer(text)
    if not checked.allowed:
        raise InvalidInputError({"text": checked.reason})


def check_end(job_id: int) -> None:
    """Raises NotWaitingError unless a question is open (there is nothing to end otherwise)."""
    current = view(job_id)
    require_ai()
    if current.stage != "question":
        raise NotWaitingError("No open question", user_message=NO_QUESTION_MESSAGE)


def check_retry(job_id: int) -> None:
    """Raises NotWaitingError unless an interview step broke off."""
    current = view(job_id)
    require_ai()
    if current.stage != "interrupted":
        raise NotWaitingError("Nothing interrupted", user_message=NOTHING_TO_RETRY_MESSAGE)


def _step(job_id: int, result: RunResult) -> StepResult:
    return step_result(result, job_id, interview.get_view(job_id).stage)


def run_start(job_id: int, on_progress: ProgressFn) -> StepResult:
    """Start a new interview (replacing an unfinished one) and stop at question 1."""
    return _step(job_id, interview.start(job_id, on_progress))


def run_answer(job_id: int, text: str, on_progress: ProgressFn) -> StepResult:
    """Score the answer, then write the next question or the summary."""
    return _step(job_id, interview.answer(job_id, text, on_progress))


def run_end(job_id: int, on_progress: ProgressFn) -> StepResult:
    """Stop now and summarise the answers so far."""
    return _step(job_id, interview.end_early(job_id, on_progress))


def run_retry(job_id: int, on_progress: ProgressFn) -> StepResult:
    """Continue an interrupted step from the last saved one; scored answers are kept."""
    return _step(job_id, interview.retry(job_id, on_progress))


# ---------------------------------------------------------------- saved interviews


@dataclass
class SavedInterview:
    """One finished mock interview from the database."""

    id: int
    job_id: int
    created_at: datetime | None
    overall_score: float | None
    answered: int
    turns: list[InterviewTurn] = field(default_factory=list)


def _turns(qa_json: str) -> list[InterviewTurn]:
    """The saved transcript; entries an older version saved in another shape are skipped."""
    turns: list[InterviewTurn] = []
    for item in json.loads(qa_json or "[]"):
        try:
            turns.append(InterviewTurn.model_validate(item))
        except ValidationError:
            continue
    return turns


def saved_interviews(job_id: int) -> list[SavedInterview]:
    """A job's finished interviews, newest first.

    Raises:
        NotFoundError: no such job for this user.
    """
    with repo.session_scope() as session:
        repo.get_job(session, job_id)
        rows = repo.list_interview_sessions(session, job_id)
    return [
        SavedInterview(
            id=row.id,
            job_id=row.job_id,
            created_at=aware(row.created_at),
            overall_score=row.overall_score,
            answered=len(json.loads(row.qa_json or "[]")),
            turns=_turns(row.qa_json),
        )
        for row in rows
    ]


def saved_interview(job_id: int, session_id: int) -> SavedInterview:
    """One finished interview with its transcript.

    Raises:
        NotFoundError: the job is not the current user's, or the interview is not the job's.
    """
    for saved in saved_interviews(job_id):
        if saved.id == session_id:
            return saved
    raise NotFoundError(f"Interview {session_id} not found for job {job_id}")


@dataclass
class InterviewOverview:
    """One job's interview practice, for a list across jobs."""

    job_id: int
    title: str
    company: str
    company_domain: str | None  # the employer's web domain, for its logo
    stage: str  # unavailable | not_started | question | interrupted | finished
    number: int  # the open question's number (0 if none)
    total: int
    answered: int  # answers scored in the current interview
    can_resume: bool  # a question is open or a step can be retried
    finished_count: int  # saved, finished interviews
    last_score: float | None  # of the newest finished interview
    last_finished_at: datetime | None


def overview() -> list[InterviewOverview]:
    """Every job of the current user with where its interview stands, jobs with an open
    interview first."""
    with repo.session_scope() as session:
        jobs = repo.list_jobs(session)
        saved = {job.id: repo.list_interview_sessions(session, job.id) for job in jobs}
    rows: list[InterviewOverview] = []
    for job in jobs:
        current = interview.get_view(job.id)
        finished = saved[job.id]
        rows.append(
            InterviewOverview(
                job_id=job.id,
                title=job.title,
                company=job.company,
                company_domain=job.company_domain,
                stage=current.stage,
                number=current.number,
                total=current.total,
                answered=sum(1 for turn in current.turns if turn.feedback is not None),
                can_resume=current.stage in ("question", "interrupted"),
                finished_count=len(finished),
                last_score=finished[0].overall_score if finished else None,
                last_finished_at=aware(finished[0].created_at) if finished else None,
            )
        )
    return sorted(rows, key=lambda row: not row.can_resume)
