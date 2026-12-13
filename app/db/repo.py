# What: every read and write to the app database (create/read/update/delete for each table).
# Why: UI pages, tools and graph nodes call these small functions instead of writing SQL.
#      This keeps database logic in one tested place, out of the API routes.
# Used by: app/api/main.py (init_db), the services, tracker tools, usage service, etc.

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, event, inspect
from sqlmodel import Session, create_engine, func, select

from app import config as C
from app.companies.service import refresh_job_domain
from app.config import get_settings
from app.db.migrations import migrate
from app.db.models import (
    ApplicationEvent,
    Document,
    Draft,
    DraftApproval,
    Feedback,
    FeedbackTarget,
    InterviewSession,
    Job,
    JobStatus,
    SalaryCache,
    UsageLog,
    utc_now,
)
from app.identity import current_user_id
from app.prompts.provenance import Provenance, current_provenance
from app.utils.errors import InvalidInputError, NotFoundError
from app.validation import validators as V

# Fields the user (or the copilot's update_tracker tool) may change on a job.
_EDITABLE_JOB_FIELDS = {
    "title",
    "company",
    "url",
    "raw_text",
    "posting_json",
    "status",
    "fit_score",
    "notes",
    "next_action",
    "next_action_date",
    "listing_id",
    "cv_revision_id",
}


# ---------------------------------------------------------------- engine and sessions


@lru_cache
def get_engine() -> Engine:
    """Return the app's SQLite engine (created once per process).

    `check_same_thread=False` is needed because the web server runs code in
    several threads. WAL lets readers work while one writer writes, and the busy timeout makes
    a second writer wait (up to 5 s) instead of failing with "database is locked".
    """
    engine = create_engine(
        get_settings().app_db_url, connect_args={"check_same_thread": False, "timeout": 5}
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=OFF")  # rows are deleted children-first in code
        cursor.close()

    return engine


def init_db(engine: Engine | None = None) -> None:
    """Create missing tables and run pending migrations. Safe to call on every app start."""
    migrate(engine or get_engine())


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    """Open a database session, commit on success and roll back on error.

    Example:
        with session_scope() as s:
            create_job(s, title="AI Engineer", company="Acme")
    """
    with Session(engine or get_engine(), expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


# ---------------------------------------------------------------- jobs


def _validate_status(status: str) -> str:
    """Raise ValueError if `status` is not a board column."""
    try:
        return JobStatus(status).value
    except ValueError as exc:
        allowed = ", ".join(s.value for s in JobStatus)
        raise ValueError(f"Unknown status {status!r}. Allowed: {allowed}") from exc


def _line(limit: int, label: str):
    def check(value: object) -> str:
        text = V.clean_line(value)
        if not text:
            raise ValueError(f"The {label} can't be empty.")
        if len(text) > limit:
            raise ValueError(f"The {label} is too long (max {limit} characters).")
        return text

    return check


def _optional(check):
    return lambda value: None if value is None or not V.clean_line(value) else check(value)


# Defence in depth: whatever path writes a job (the pages, the copilot's update_tracker tool,
# the workflow), its text fields are cleaned and length-checked here before they are saved.
_JOB_FIELD_CHECKS = {
    "title": _line(C.JOB_TITLE_MAX_CHARS, "job title"),
    "company": _line(C.COMPANY_MAX_CHARS, "company name"),
    "url": _optional(lambda v: V.url(v, label="job link") or None),
    "raw_text": lambda v: V.free_text(
        v, label="the job text", max_chars=C.JOB_TEXT_MAX_CHARS, required=False
    ),
    "notes": lambda v: V.free_text(
        v, label="the notes", max_chars=C.NOTES_MAX_CHARS, required=False
    ),
    "next_action": _optional(_line(C.SHORT_TEXT_MAX_CHARS, "next action")),
}


def _check_job_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Clean and check the text fields being written.

    Raises:
        InvalidInputError: {field: message} for every field that breaks a rule.
    """
    errors, clean = {}, dict(fields)
    for name, check in _JOB_FIELD_CHECKS.items():
        if name in fields:
            try:
                clean[name] = check(fields[name])
            except ValueError as exc:
                errors[name] = str(exc)
    if errors:
        raise InvalidInputError(errors)
    return clean


def create_job(
    session: Session,
    title: str,
    company: str,
    url: str | None = None,
    raw_text: str = "",
    status: str = JobStatus.SAVED,
) -> Job:
    """Insert a job and give it its LangGraph thread id (`job-<id>`).

    Returns:
        The saved job, with `id` and `thread_id` filled in.

    Raises:
        InvalidInputError: a text field is empty or too long.
    """
    checked = _check_job_fields(
        {"title": title, "company": company, "url": url, "raw_text": raw_text}
    )
    title, company, url, raw_text = (checked[k] for k in ("title", "company", "url", "raw_text"))
    job = Job(
        user_id=current_user_id(),
        title=title,
        company=company,
        url=url,
        raw_text=raw_text,
        status=_validate_status(status),
    )
    session.add(job)
    session.flush()  # assigns job.id without ending the transaction
    job.thread_id = f"job-{job.id}"
    refresh_job_domain(session, job)  # the employer's domain from the link, for its logo
    session.commit()
    session.refresh(job)
    return job


def get_job(session: Session, job_id: int) -> Job:
    """Return one of the current user's jobs.

    Raises:
        NotFoundError: it doesn't exist, or it belongs to someone else (same answer on
            purpose, so ids of other users' jobs can't be probed).
    """
    job = session.get(Job, job_id)
    if job is None or job.user_id != current_user_id():
        raise NotFoundError(f"Job {job_id} not found")
    return job


def owns_job(session: Session, job_id: int) -> bool:
    """True if the job exists and belongs to the current user."""
    job = session.get(Job, job_id)
    return job is not None and job.user_id == current_user_id()


def list_jobs(session: Session, status: str | None = None) -> list[Job]:
    """Return jobs, newest first, optionally only those with the given status."""
    query = (
        select(Job)
        .where(Job.user_id == current_user_id())
        .order_by(Job.created_at.desc(), Job.id.desc())
    )
    if status is not None:
        query = query.where(Job.status == _validate_status(status))
    return list(session.exec(query).all())


def update_job(session: Session, job_id: int, **fields: Any) -> Job:
    """Change some fields of a job, e.g. `update_job(s, 3, status="applied", notes="...")`.

    Raises:
        NotFoundError: the job doesn't exist.
        ValueError: an unknown field or an invalid status was given.
        InvalidInputError: a text field is empty or too long.
    """
    unknown = set(fields) - _EDITABLE_JOB_FIELDS
    if unknown:
        raise ValueError(f"Cannot update fields: {sorted(unknown)}")
    fields = _check_job_fields(fields)
    if "status" in fields:
        fields["status"] = _validate_status(fields["status"])

    job = get_job(session, job_id)
    for key, value in fields.items():
        setattr(job, key, value)
    if fields.keys() & {"url", "listing_id"}:
        refresh_job_domain(session, job)  # a new link can name another employer domain
    job.updated_at = utc_now()
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def delete_job(session: Session, job_id: int) -> None:
    """Delete a job and everything that belongs to it (drafts, feedback, interviews, salary)."""
    job = get_job(session, job_id)
    for model in (Draft, DraftApproval, Feedback, InterviewSession, SalaryCache, ApplicationEvent):
        for row in session.exec(select(model).where(model.job_id == job_id)).all():
            session.delete(row)
    session.delete(job)
    session.commit()


# ---------------------------------------------------------------- drafts


def _provenance_columns(provenance: Provenance | None) -> dict[str, Any]:
    """The provenance columns Draft and InterviewSession share (all None = unknown)."""
    if provenance is None:
        return {}
    return {
        "model": provenance.model,
        "provider": provenance.provider,
        "gateway": provenance.gateway,
        "prompt_versions_json": json.dumps(provenance.prompt_versions, sort_keys=True),
        "prompt_release": provenance.prompt_release,
        "run_id": provenance.run_id,
    }


def _run_link_columns(provenance: Provenance | None) -> dict[str, Any]:
    """The columns that tie a UsageLog row to its run: the run id (the same one a draft saved
    by that run carries), the prompt release and the prompts rendered so far. Empty outside
    a run, so the columns stay NULL = unknown."""
    if provenance is None:
        return {}
    return {
        "run_id": provenance.run_id,
        "prompt_release": provenance.prompt_release,
        "prompt_versions_json": json.dumps(provenance.prompt_versions, sort_keys=True),
    }


def add_draft(
    session: Session,
    job_id: int,
    cv_bullets: list[str],
    cover_letter: str,
    is_user_edited: bool = False,
    *,
    provenance: Provenance | None = None,
    parent_draft_id: int | None = None,
) -> Draft:
    """Save a new draft version for a job. Versions count up from 1 per job.

    Args:
        provenance: what produced an AI draft (model, prompt versions, run). None = unknown.
        parent_draft_id: for a user-edited version, the AI draft it derives from.
    """
    get_job(session, job_id)  # fail early with NotFoundError
    current_max = session.exec(select(func.max(Draft.version)).where(Draft.job_id == job_id)).one()
    draft = Draft(
        job_id=job_id,
        version=(current_max or 0) + 1,
        cv_bullets_json=json.dumps(cv_bullets, ensure_ascii=False),
        cover_letter=cover_letter,
        is_user_edited=is_user_edited,
        parent_draft_id=parent_draft_id,
        run_action=provenance.action if provenance else None,
        generated_at=provenance.generated_at if provenance else None,
        **_provenance_columns(provenance),
    )
    session.add(draft)
    session.commit()
    session.refresh(draft)
    return draft


# A saved draft revision is a record of what was generated or edited at that moment, and
# ratings point at it. No code path updates one; this makes a future one fail loudly.
_DRAFT_FROZEN_COLUMNS = (
    "job_id",
    "version",
    "cv_bullets_json",
    "cover_letter",
    "is_user_edited",
    "revision_id",
    "parent_draft_id",
    "model",
    "provider",
    "gateway",
    "prompt_versions_json",
    "prompt_release",
    "run_id",
    "run_action",
    "generated_at",
)


@event.listens_for(Draft, "before_update")
def _draft_revisions_are_immutable(_mapper, _connection, target: Draft) -> None:
    state = inspect(target)
    changed = [c for c in _DRAFT_FROZEN_COLUMNS if state.attrs[c].history.has_changes()]
    if changed:
        raise ValueError(f"A saved draft revision can't be changed (tried: {', '.join(changed)})")


def get_draft(session: Session, draft_id: int) -> Draft:
    """One draft revision of the current user.

    Raises:
        NotFoundError: it doesn't exist or belongs to someone else's job.
    """
    draft = session.get(Draft, draft_id)
    if draft is None or not owns_job(session, draft.job_id):
        raise NotFoundError(f"Draft {draft_id} not found")
    return draft


def ai_source_draft_id(session: Session, job_id: int) -> int | None:
    """The id of the AI-written draft the job's newest version derives from, or None.

    If the newest version is itself AI-written, that is the one. If it is a user edit, the
    answer is its own source (so an edit of an edit still points at the AI draft).
    """
    newest = latest_draft(session, job_id)
    if newest is None:
        return None
    if not newest.is_user_edited:
        return newest.id
    if newest.parent_draft_id is not None:
        return newest.parent_draft_id
    # An edit saved before provenance existed: the last AI version before it, if any.
    query = (
        select(Draft.id)
        .where(Draft.job_id == job_id, Draft.is_user_edited.is_(False))
        .order_by(Draft.version.desc())
    )
    return session.exec(query).first()


def list_drafts(session: Session, job_id: int) -> list[Draft]:
    """Return all drafts of a job, oldest version first."""
    if not owns_job(session, job_id):
        return []
    query = select(Draft).where(Draft.job_id == job_id).order_by(Draft.version)
    return list(session.exec(query).all())


def latest_draft(session: Session, job_id: int) -> Draft | None:
    """Return the newest draft of a job, or None if there is none yet."""
    if not owns_job(session, job_id):
        return None
    query = select(Draft).where(Draft.job_id == job_id).order_by(Draft.version.desc())
    return session.exec(query).first()


# ---------------------------------------------------------------- documents


def _own_document(filename: str):
    return select(Document).where(
        Document.user_id == current_user_id(), Document.filename == filename
    )


def upsert_document(session: Session, filename: str, doc_type: str, chunk_count: int) -> Document:
    """Record an uploaded file. Re-uploading the same filename replaces the old record."""
    doc = session.exec(_own_document(filename)).first()
    if doc is None:
        doc = Document(
            user_id=current_user_id(),
            filename=filename,
            doc_type=doc_type,
            chunk_count=chunk_count,
        )
    else:
        doc.doc_type = doc_type
        doc.chunk_count = chunk_count
        doc.uploaded_at = utc_now()
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


def list_documents(session: Session) -> list[Document]:
    """Return all knowledge-base documents, sorted by filename."""
    query = (
        select(Document).where(Document.user_id == current_user_id()).order_by(Document.filename)
    )
    return list(session.exec(query).all())


def delete_document(session: Session, filename: str) -> None:
    """Remove a document record. Raises NotFoundError if it doesn't exist."""
    doc = session.exec(_own_document(filename)).first()
    if doc is None:
        raise NotFoundError(f"Document {filename!r} not found")
    session.delete(doc)
    session.commit()


# ---------------------------------------------------------------- usage


def log_usage(
    session: Session,
    action: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    *,
    calls: int = 0,
    retries: int = 0,
    validation_failures: int = 0,
    repair_attempts: int = 0,
    judge_calls: int = 0,
    refusals: int = 0,
    latency_ms: int = 0,
    provider: str = "",
    workflow: str = "",
) -> UsageLog:
    """Save the token count, cost and call metrics of one action and model."""
    row = UsageLog(
        user_id=current_user_id(),
        action=action,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        calls=calls,
        retries=retries,
        validation_failures=validation_failures,
        repair_attempts=repair_attempts,
        judge_calls=judge_calls,
        refusals=refusals,
        latency_ms=latency_ms,
        provider=provider,
        workflow=workflow,
        # Which run and prompts these calls belong to (set by `track_run`; NULL outside one).
        **_run_link_columns(current_provenance()),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


USAGE_METRIC_COLUMNS = (
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "calls",
    "retries",
    "validation_failures",
    "repair_attempts",
    "judge_calls",
    "refusals",
    "latency_ms",
)


def usage_metrics(
    session: Session, group_by: str, since: datetime | None = None
) -> dict[str, dict[str, float]]:
    """Sum every usage metric per "model", "action", "workflow" or "provider", e.g.
    `{"openai/gpt-4o-mini": {"rows": 3, "calls": 9, "retries": 1, "latency_ms": 5400, …}}`.

    `rows` counts the logged rows (one per action and model); `calls` is 0 for rows saved
    before call metrics were recorded.
    """
    if group_by not in ("model", "action", "workflow", "provider"):
        raise ValueError(f"cannot group usage by {group_by!r}")
    key = getattr(UsageLog, group_by)
    sums = [func.sum(getattr(UsageLog, name)) for name in USAGE_METRIC_COLUMNS]
    query = (
        select(key, func.count(UsageLog.id), *sums)
        .where(UsageLog.user_id == current_user_id())
        .group_by(key)
    )
    if since is not None:
        query = query.where(UsageLog.created_at >= since)
    report: dict[str, dict[str, float]] = {}
    for name, rows, *totals in session.exec(query).all():
        entry: dict[str, float] = {"rows": int(rows)}
        for column, total in zip(USAGE_METRIC_COLUMNS, totals, strict=True):
            entry[column] = float(total or 0.0) if column == "cost_usd" else int(total or 0)
        report[name or ""] = entry
    return report


def usage_by_action(session: Session, since: datetime | None = None) -> dict[str, dict[str, float]]:
    """Sum usage per action, e.g.
    `{"draft": {"calls": 2, "input_tokens": 900, "output_tokens": 300, "tokens": 1200,
    "cost_usd": 0.001}}`. `calls` counts logged rows (one per action and model)."""
    query = (
        select(
            UsageLog.action,
            func.count(UsageLog.id),
            func.sum(UsageLog.input_tokens),
            func.sum(UsageLog.output_tokens),
            func.sum(UsageLog.cost_usd),
        )
        .where(UsageLog.user_id == current_user_id())
        .group_by(UsageLog.action)
    )
    if since is not None:
        query = query.where(UsageLog.created_at >= since)
    report = {}
    for action, calls, input_tokens, output_tokens, cost in session.exec(query).all():
        report[action] = {
            "calls": int(calls),
            "input_tokens": int(input_tokens or 0),
            "output_tokens": int(output_tokens or 0),
            "tokens": int((input_tokens or 0) + (output_tokens or 0)),
            "cost_usd": float(cost or 0.0),
        }
    return report


def usage_totals(session: Session, since: datetime | None = None) -> tuple[int, int, float]:
    """Total (input tokens, output tokens, cost in USD), optionally only rows since `since`."""
    query = select(
        func.sum(UsageLog.input_tokens),
        func.sum(UsageLog.output_tokens),
        func.sum(UsageLog.cost_usd),
    ).where(UsageLog.user_id == current_user_id())
    if since is not None:
        query = query.where(UsageLog.created_at >= since)
    input_tokens, output_tokens, cost = session.exec(query).one()
    return int(input_tokens or 0), int(output_tokens or 0), float(cost or 0.0)


def latest_usage(session: Session) -> UsageLog | None:
    """The most recently logged usage row (the last AI action), or None."""
    query = (
        select(UsageLog)
        .where(UsageLog.user_id == current_user_id())
        .order_by(UsageLog.created_at.desc(), UsageLog.id.desc())
    )
    return session.exec(query).first()


# ---------------------------------------------------------------- delete everything


def delete_all_rows(session: Session) -> None:
    """Delete every row of the current user ("Delete all my data"); other users keep theirs.

    Children first, because of foreign keys. Feature packages (ATS, discovery, Gmail) delete
    their own tables in app/services/my_data.py.
    """
    user_id = current_user_id()
    job_ids = [j.id for j in session.exec(select(Job).where(Job.user_id == user_id)).all()]
    for model in (Draft, DraftApproval, InterviewSession, SalaryCache):
        for row in session.exec(select(model).where(model.job_id.in_(job_ids))).all():
            session.delete(row)
    for model in (ApplicationEvent, Feedback, Job, Document, UsageLog):
        for row in session.exec(select(model).where(model.user_id == user_id)).all():
            session.delete(row)
    session.commit()


# ---------------------------------------------------------------- feedback and interviews


def add_feedback(
    session: Session,
    target: str,
    rating: int,
    comment: str = "",
    job_id: int | None = None,
    *,
    draft_id: int | None = None,
    interview_session_id: int | None = None,
) -> Feedback:
    """Save a thumbs up (+1) or thumbs down (-1) rating.

    Args:
        draft_id: the exact draft revision that was rated (letter / bullets ratings).
        interview_session_id: the finished interview that was rated.

    Raises:
        NotFoundError: the job, draft or interview isn't the current user's, or the draft or
            interview belongs to a different job than `job_id`.
    """
    target = FeedbackTarget(target).value  # raises ValueError for unknown targets
    if rating not in (1, -1):
        raise ValueError("rating must be +1 or -1")
    try:
        comment = V.free_text(
            comment, label="the comment", max_chars=C.FEEDBACK_COMMENT_MAX_CHARS, required=False
        )
    except ValueError as exc:
        raise InvalidInputError({"comment": str(exc)}) from exc
    if job_id is not None:
        get_job(session, job_id)  # the job must be the current user's
    if draft_id is not None and get_draft(session, draft_id).job_id != job_id:
        raise NotFoundError(f"Draft {draft_id} not found for job {job_id}")
    if interview_session_id is not None:
        interview = session.get(InterviewSession, interview_session_id)
        if interview is None or interview.job_id != job_id or not owns_job(session, job_id):
            raise NotFoundError(f"Interview {interview_session_id} not found for job {job_id}")
    row = Feedback(
        user_id=current_user_id(),
        job_id=job_id,
        target=target,
        rating=rating,
        comment=comment,
        draft_id=draft_id,
        interview_session_id=interview_session_id,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_feedback(session: Session, target: str | None = None) -> list[Feedback]:
    """Return feedback, newest first, optionally for one target only."""
    query = (
        select(Feedback)
        .where(Feedback.user_id == current_user_id())
        .order_by(Feedback.created_at.desc(), Feedback.id.desc())
    )
    if target is not None:
        query = query.where(Feedback.target == FeedbackTarget(target).value)
    return list(session.exec(query).all())


def add_interview_session(
    session: Session, job_id: int, qa: list[dict[str, Any]], overall_score: float | None
) -> InterviewSession:
    """Save a finished mock interview, with the provenance of the action that finished it
    (the running `track_run`, if any; otherwise unknown)."""
    get_job(session, job_id)
    row = InterviewSession(
        job_id=job_id,
        qa_json=json.dumps(qa, ensure_ascii=False),
        overall_score=overall_score,
        **_provenance_columns(current_provenance()),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_interview_sessions(session: Session, job_id: int) -> list[InterviewSession]:
    """Return a job's finished mock interviews, newest first."""
    if not owns_job(session, job_id):
        return []
    query = (
        select(InterviewSession)
        .where(InterviewSession.job_id == job_id)
        .order_by(InterviewSession.created_at.desc(), InterviewSession.id.desc())
    )
    return list(session.exec(query).all())


# ---------------------------------------------------------------- salary estimates


def save_salary_estimate(session: Session, job_id: int, estimate_json: str) -> SalaryCache:
    """Save a job's salary estimate, replacing the previous one."""
    get_job(session, job_id)  # fail early with NotFoundError
    row = session.get(SalaryCache, job_id) or SalaryCache(job_id=job_id, estimate_json="")
    row.estimate_json = estimate_json
    row.created_at = utc_now()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def get_salary_estimate(session: Session, job_id: int) -> str | None:
    """A job's saved salary estimate (JSON text), or None."""
    if not owns_job(session, job_id):
        return None
    row = session.get(SalaryCache, job_id)
    return row.estimate_json if row else None


def salary_estimates(session: Session) -> dict[int, str]:
    """All saved salary estimates as {job_id: JSON text}, for the board badges."""
    query = select(SalaryCache).join(Job, Job.id == SalaryCache.job_id)
    rows = session.exec(query.where(Job.user_id == current_user_id())).all()
    return {row.job_id: row.estimate_json for row in rows}
