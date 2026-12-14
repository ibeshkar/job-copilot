# What: the SQLite tables of the app (jobs, drafts, documents, usage, feedback, interviews,
#       salary estimates).
# Why: the tracker board, draft history and cost tracking need data that survives restarts.
#      SQLModel gives us typed Python classes and safe, parameterised SQL (no SQL injection).
# Used by: app/db/repo.py (all reads and writes go through the repo, not these classes directly).

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

# The single local user that owned all data before accounts existed (app/identity.py).
LOCAL_USER_ID = 1


def utc_now() -> datetime:
    """Current time in UTC. Used as the default for timestamp columns."""
    return datetime.now(UTC)


def new_revision_id() -> str:
    """A random id for one draft revision (uuid4 hex). It never changes once saved."""
    return uuid.uuid4().hex


class JobStatus(StrEnum):
    """The columns of the tracker board, in order."""

    SAVED = "saved"
    APPLIED = "applied"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"


class FeedbackTarget(StrEnum):
    """What a thumbs up/down rating is about."""

    FIT = "fit"
    LETTER = "letter"
    BULLETS = "bullets"
    INTERVIEW = "interview"


class User(SQLModel, table=True):
    """An account. `namespace` keys the user's memory store and knowledge-base collection."""

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    display_name: str = ""
    # None = the pre-accounts local user that nobody has claimed yet (cannot sign in).
    password_hash: str | None = None
    namespace: str = Field(index=True, unique=True)
    is_active: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    # The header bell: notifications newer than this are unread (app/services/notifications.py).
    # None = the bell was never opened, so every notification is unread.
    notifications_seen_at: datetime | None = None
    # IANA name ("Europe/Berlin"): the local time of daily saved-search runs. Set from the
    # browser on the first sign-in after it was added; the user can change it in Settings.
    timezone: str | None = None


class AuthSession(SQLModel, table=True):
    """A signed-in browser. Only a hash of the cookie token is stored."""

    token_hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime


class Job(SQLModel, table=True):
    """One job the user is looking at or has applied to (one card on the board)."""

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(default=LOCAL_USER_ID, index=True)
    title: str
    company: str
    url: str | None = None
    raw_text: str = ""
    posting_json: str | None = None  # JobPosting from the LLM, stored as JSON text
    # Stored as plain text (not a DB enum) so the value reads "applied" in any SQLite viewer.
    status: str = Field(default=JobStatus.SAVED.value, index=True)
    fit_score: int | None = None
    # The LangGraph thread for this job's workflow: f"job-{id}". Lets us resume after a restart.
    thread_id: str | None = Field(default=None, index=True)
    notes: str = ""
    next_action: str | None = None
    next_action_date: datetime | None = None
    # Links to the other workflows: the discovered listing this card was saved from, the CV
    # revision tailored for it, and how the card got its current column.
    listing_id: int | None = Field(default=None, index=True)
    cv_revision_id: int | None = None
    applied_at: datetime | None = None
    status_source: str = "manual"  # manual | copilot | workflow | gmail | discovery
    status_changed_at: datetime | None = None
    status_evidence_at: datetime | None = None  # date of the evidence behind the status
    # The employer's web domain, for its logo, and where it came from: user | posting |
    # greenhouse | gmail | name-lookup (app/companies/domain.py). None/None: initials.
    company_domain: str | None = None
    company_domain_source: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Draft(SQLModel, table=True):
    """One version of the CV bullets + cover letter for a job."""

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    version: int
    cv_bullets_json: str = "[]"  # list[str] stored as JSON text
    cover_letter: str = ""
    is_user_edited: bool = False
    created_at: datetime = Field(default_factory=utc_now)
    # Provenance: what produced this revision (docs/PROMPTS.md). Written once with the row and
    # never changed. NULL = unknown (rows saved before migration 10); a user-edited revision
    # has no model of its own and points at the AI draft it derives from instead.
    revision_id: str = Field(default_factory=new_revision_id, index=True, unique=True)
    parent_draft_id: int | None = None
    model: str | None = None  # the model id the app asked for, e.g. "openai/gpt-4o-mini"
    provider: str | None = None  # "openai"
    gateway: str | None = None  # "openrouter" (or "offline")
    prompt_versions_json: str | None = None  # {"draft_writer": "713a…", "output_guard": "…"}
    prompt_release: str | None = None  # e.g. "2026-12-01.1+36f94205"
    run_id: str | None = Field(default=None, index=True)  # LangSmith metadata `app_run_id`
    run_action: str | None = None  # "draft", "redraft", …
    generated_at: datetime | None = None


class Document(SQLModel, table=True):
    """A file the user uploaded to the knowledge base (the chunks themselves live in Chroma)."""

    __table_args__ = (UniqueConstraint("user_id", "filename", name="uq_document_user_file"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(default=LOCAL_USER_ID, index=True)
    filename: str = Field(index=True)
    doc_type: str  # e.g. "cv", "project", "brag_doc", "letter", "other"
    chunk_count: int = 0
    uploaded_at: datetime = Field(default_factory=utc_now)


class UsageLog(SQLModel, table=True):
    """Tokens and cost of one user action (e.g. "analyse_fit", "draft", "chat")."""

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(default=LOCAL_USER_ID, index=True)
    action: str = Field(index=True)
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    # Call metrics of this action and model (migration 20). Rows saved before they existed
    # keep the defaults: 0 means "not recorded", not "nothing happened".
    calls: int = 0  # requests sent to the model, retries and repairs included
    retries: int = 0  # requests repeated after a transient failure
    validation_failures: int = 0  # answers that didn't match the expected schema
    repair_attempts: int = 0  # requests that asked the model to fix such an answer
    judge_calls: int = 0  # LLM fact-check requests
    refusals: int = 0  # answers the model or its content filter declined
    latency_ms: int = 0  # summed over the calls
    provider: str = ""  # the model's maker, e.g. "openai", "anthropic", "google"
    workflow: str = ""  # the user action whose budget the calls ran under
    created_at: datetime = Field(default_factory=utc_now)
    # Provenance link (migration 11, docs/PROMPTS.md): the run these calls belong to and the
    # prompts it rendered. `run_id` is the same id a draft saved by that run carries, so cost
    # and latency can be joined to the output. NULL = unknown (older rows, or no `track_run`).
    run_id: str | None = Field(default=None, index=True)
    prompt_release: str | None = None
    prompt_versions_json: str | None = None


class Feedback(SQLModel, table=True):
    """A thumbs up/down rating with an optional comment."""

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(default=LOCAL_USER_ID, index=True)
    job_id: int | None = Field(default=None, foreign_key="job.id", index=True)
    target: str  # one of FeedbackTarget
    rating: int  # +1 = thumbs up, -1 = thumbs down
    comment: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    # The exact thing that was rated: the draft revision (letter, bullets) or the finished
    # interview. NULL = unknown (older ratings, or nothing was saved yet).
    draft_id: int | None = Field(default=None, index=True)
    interview_session_id: int | None = None


class InterviewSession(SQLModel, table=True):
    """One finished mock interview: questions, answers and scores."""

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    qa_json: str = "[]"
    overall_score: float | None = None
    created_at: datetime = Field(default_factory=utc_now)
    # Provenance of the run that finished the interview (its last feedback and the summary).
    # Earlier questions of the same interview ran in earlier actions; NULL = unknown.
    model: str | None = None
    provider: str | None = None
    gateway: str | None = None
    prompt_versions_json: str | None = None
    prompt_release: str | None = None
    run_id: str | None = None


class SalaryCache(SQLModel, table=True):
    """The latest salary estimate of a job (a SalaryEstimate as JSON), so the Salary tab and the
    board badge don't search the web again on every page load. A separate table, because
    `create_all` adds new tables to an existing database but never new columns."""

    job_id: int = Field(foreign_key="job.id", primary_key=True)
    estimate_json: str
    created_at: datetime = Field(default_factory=utc_now)


class ApplicationEvent(SQLModel, table=True):
    """One move of a board card: who or what moved it, on which evidence, and from where.

    The audit trail behind "why did this card move?" and the data that makes a move
    undoable. Written only by app/services/board.py.
    """

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(default=LOCAL_USER_ID, index=True)
    job_id: int = Field(foreign_key="job.id", index=True)
    from_status: str
    to_status: str
    source: str  # manual | copilot | workflow | gmail | discovery
    # What the move is based on, e.g. "gmail:<message id>". Unique per job, so a message
    # delivered twice moves the card once.
    source_ref: str | None = Field(default=None, index=True)
    evidence_at: datetime | None = None  # when the evidence happened (the email's date)
    reason: str = ""  # shown to the user: "Interview invitation from Acme on 2026-11-20"
    created_at: datetime = Field(default_factory=utc_now)
    undone_at: datetime | None = None


class Run(SQLModel, table=True):
    """One long-running action (fit analysis, drafting, mailbox sync, …) and its progress.

    The browser starts a run and polls it, so a refresh or a second click finds the run that
    is already working instead of paying for the same model calls again.
    """

    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_run_user_key"),)

    id: str = Field(primary_key=True)  # uuid4 hex
    user_id: int = Field(index=True)
    kind: str = Field(index=True)  # e.g. "analyse_fit", "draft", "gmail_sync"
    subject: str = Field(index=True)  # what it works on, e.g. "job:3"; one active run each
    idempotency_key: str | None = None
    status: str = Field(default="queued", index=True)  # queued|running|succeeded|failed|interrupted
    progress_json: str = "[]"  # list[str], the step lines shown to the user
    result_json: str | None = None
    error_code: str | None = None
    error_message: str | None = None  # safe to show
    retryable: bool = False
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ChatThread(SQLModel, table=True):
    """Who owns a copilot chat thread (the messages live in the checkpointer)."""

    id: str = Field(primary_key=True)  # "chat-<12 hex>"
    user_id: int = Field(index=True)
    title: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ChatFeedback(SQLModel, table=True):
    """A thumbs up/down on one copilot answer, with an optional note. One per user and answer:
    rating again replaces it. The answer is named by its checkpointed message id (stable), and
    the row keeps what produced the answer, copied from the message when it was rated."""

    __tablename__ = "chat_feedback"
    __table_args__ = (
        UniqueConstraint("user_id", "thread_id", "message_id", name="uq_chat_feedback_message"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    thread_id: str = Field(index=True)
    message_id: str
    rating: str  # "up" or "down"
    note: str = ""
    model: str | None = None
    provider: str | None = None
    gateway: str | None = None
    prompt_release: str | None = None
    prompt_versions_json: str | None = None
    run_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class DraftApproval(SQLModel, table=True):
    """The draft revision the user approved for a job (at most one per job).

    An approval names one immutable revision. Saving a newer revision does not change this
    row: the job then "needs review", because the approved revision is no longer the newest.
    Written only by app/services/draft_approval.py.
    """

    job_id: int = Field(foreign_key="job.id", primary_key=True)
    user_id: int = Field(index=True)
    draft_id: int  # Draft.id of the approved revision
    revision_id: str = Field(index=True)  # Draft.revision_id, the id the client names
    source: str = "manual"  # "draft_review" (accepted in the workflow) | "manual"
    approved_at: datetime = Field(default_factory=utc_now)
