# What: runs long actions (fit analysis, drafting, mailbox sync, …) in the background and
#       records their progress, result or failure in the `Run` table.
# Why: these actions take tens of seconds and cost money. The browser starts one, gets a run
#      id back at once and polls it. Reopening the page or clicking twice finds the run that
#      is already working (same idempotency key, or an active run on the same subject) instead
#      of paying for the same model calls again. A failed run keeps the steps that finished,
#      says which step failed and whether retrying can help; the graphs' checkpoints mean a
#      retry continues from the last saved step.
# Used by: app/api/routers/* (start + poll), app/api/main.py (`mark_orphans` at startup).

import contextvars
import dataclasses
import json
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.config import get_settings
from app.db import repo
from app.db.models import Run, utc_now
from app.identity import current_user_id
from app.utils.errors import AppError, NotFoundError, friendly_message
from app.utils.logging import get_logger, log_exception

logger = get_logger(__name__)

ProgressFn = Callable[[str], None]
Work = Callable[[ProgressFn], Any]
ACTIVE = ("queued", "running")
INTERRUPTED_MESSAGE = (
    "The server restarted while this was running. Finished steps are saved; retry to continue."
)

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="run")


@dataclass
class RunView:
    """A run as the API returns it."""

    id: str
    kind: str
    subject: str
    status: str  # queued | running | succeeded | failed | interrupted
    progress: list[str] = field(default_factory=list)
    result: Any = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    created_at: datetime | None = None
    finished_at: datetime | None = None
    # True when this call found an existing run instead of starting one.
    deduplicated: bool = False

    @property
    def active(self) -> bool:
        return self.status in ACTIVE


def _view(row: Run, deduplicated: bool = False) -> RunView:
    return RunView(
        id=row.id,
        kind=row.kind,
        subject=row.subject,
        status=row.status,
        progress=json.loads(row.progress_json or "[]"),
        result=json.loads(row.result_json) if row.result_json else None,
        error_code=row.error_code,
        error_message=row.error_message,
        retryable=row.retryable,
        created_at=row.created_at,
        finished_at=row.finished_at,
        deduplicated=deduplicated,
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _update(run_id: str, **fields: Any) -> None:
    with repo.session_scope() as session:
        row = session.get(Run, run_id)
        if row is None:
            return
        for key, value in fields.items():
            setattr(row, key, value)
        session.add(row)


def _append_progress(run_id: str, message: str) -> None:
    with repo.session_scope() as session:
        row = session.get(Run, run_id)
        if row is None:
            return
        lines = json.loads(row.progress_json or "[]")
        lines.append(message)
        row.progress_json = json.dumps(lines, ensure_ascii=False)
        session.add(row)


def _execute(run_id: str, work: Work) -> None:
    _update(run_id, status="running", started_at=utc_now())
    try:
        result = work(lambda message: _append_progress(run_id, message))
    except AppError as exc:
        logger.warning("Run %s failed: %s", run_id, type(exc).__name__)
        _update(
            run_id,
            status="failed",
            error_code=exc.code,
            error_message=exc.user_message,
            retryable=exc.retryable,
            finished_at=utc_now(),
        )
        return
    except Exception as exc:  # outer boundary of a background job: report, never crash
        log_exception(logger, "Run crashed", run_id=run_id)
        _update(
            run_id,
            status="failed",
            error_code="internal_error",
            error_message=friendly_message(exc),
            retryable=True,
            finished_at=utc_now(),
        )
        return

    # Services report expected failures as a result with ok=False and a safe message.
    if getattr(result, "ok", True) is False:
        _update(
            run_id,
            status="failed",
            error_code=getattr(result, "code", None) or "action_failed",
            error_message=getattr(result, "message", "") or AppError.user_message,
            retryable=bool(getattr(result, "retryable", True)),
            result_json=json.dumps(_jsonable(result), ensure_ascii=False),
            finished_at=utc_now(),
        )
        return
    _update(
        run_id,
        status="succeeded",
        result_json=json.dumps(_jsonable(result), ensure_ascii=False),
        finished_at=utc_now(),
    )


def start(kind: str, subject: str, work: Work, *, idempotency_key: str | None = None) -> RunView:
    """Start `work` in the background for the current user, unless it is already running.

    Args:
        kind: what the run does, e.g. "analyse_fit" (also used for cost tracking by callers).
        subject: what it works on, e.g. "job:3". At most one active run per subject.
        work: called with an `on_progress(message)` function; returns a JSON-able result, or
            an object with `ok=False` and `message` for an expected failure.
        idempotency_key: sent by the client per click. The same key returns the same run,
            also after it finished.

    Returns:
        The new run, or the existing one with `deduplicated=True`.
    """
    user_id = current_user_id()
    with repo.session_scope() as session:
        if idempotency_key:
            same = session.exec(
                select(Run).where(Run.user_id == user_id, Run.idempotency_key == idempotency_key)
            ).first()
            if same is not None:
                return _view(same, deduplicated=True)
        running = session.exec(
            select(Run).where(
                Run.user_id == user_id, Run.subject == subject, Run.status.in_(ACTIVE)
            )
        ).first()
        if running is not None:
            return _view(running, deduplicated=True)
        row = Run(
            id=uuid.uuid4().hex,
            user_id=user_id,
            kind=kind,
            subject=subject,
            idempotency_key=idempotency_key or None,
        )
        session.add(row)
        try:
            session.flush()
        except IntegrityError:
            # Two requests with the same key raced; the other one created the run.
            session.rollback()
            same = session.exec(
                select(Run).where(Run.user_id == user_id, Run.idempotency_key == idempotency_key)
            ).one()
            return _view(same, deduplicated=True)
        view = _view(row)

    if get_settings().runs_inline:
        _execute(view.id, work)
        return get(view.id)
    # The worker thread gets a copy of this context: the acting user, cost tracking, tracing.
    context = contextvars.copy_context()
    _executor.submit(context.run, _execute, view.id, work)
    return view


def get(run_id: str) -> RunView:
    """One of the current user's runs.

    Raises:
        NotFoundError: no such run for this user.
    """
    with repo.session_scope() as session:
        row = session.get(Run, run_id)
        if row is None or row.user_id != current_user_id():
            raise NotFoundError(f"Run {run_id} not found")
        return _view(row)


def latest(subject: str, kind: str | None = None) -> RunView | None:
    """The newest run on a subject (so a reopened page can show progress or the last error)."""
    with repo.session_scope() as session:
        query = select(Run).where(Run.user_id == current_user_id(), Run.subject == subject)
        if kind is not None:
            query = query.where(Run.kind == kind)
        row = session.exec(query.order_by(Run.created_at.desc())).first()
        return _view(row) if row else None


def find_by_key(idempotency_key: str) -> RunView | None:
    """The current user's run that was started with this idempotency key, if any (also a
    finished one). Lets a repeated request be answered before its input is checked again:
    the state the first request was valid for has usually moved on."""
    with repo.session_scope() as session:
        row = session.exec(
            select(Run).where(
                Run.user_id == current_user_id(), Run.idempotency_key == idempotency_key
            )
        ).first()
        return _view(row, deduplicated=True) if row else None


def history(subject: str, kind: str | None = None, limit: int = 20) -> list[RunView]:
    """The current user's runs on a subject, newest first (e.g. every "learn_style" run of a
    job, to list what they learned)."""
    with repo.session_scope() as session:
        query = select(Run).where(Run.user_id == current_user_id(), Run.subject == subject)
        if kind is not None:
            query = query.where(Run.kind == kind)
        rows = session.exec(query.order_by(Run.created_at.desc()).limit(limit)).all()
        return [_view(row) for row in rows]


def mark_orphans() -> int:
    """Mark runs a previous server process left unfinished as interrupted (all users).

    Called once at startup. Their finished steps are in the checkpointer, so the user can
    retry and continue.
    """
    with repo.session_scope() as session:
        rows = session.exec(select(Run).where(Run.status.in_(ACTIVE))).all()
        for row in rows:
            row.status = "interrupted"
            row.error_code = "interrupted"
            row.error_message = INTERRUPTED_MESSAGE
            row.retryable = True
            row.finished_at = utc_now()
            session.add(row)
        return len(rows)
