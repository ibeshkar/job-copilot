# What: the SQLite checkpointer every graph of this process shares (application workflow,
#       copilot chat, mock interview): one connection per database file, opened with WAL and
#       a bounded busy timeout, closed explicitly, and guarded so a thread recorded as another
#       user's is never opened (loaded, continued or deleted).
# Why: the three graphs used to open one connection each to the same file, with default
#      settings and no cleanup. SQLite allows one writer at a time, so separate connections
#      only add lock contention between threads of the same process; one connection whose
#      use is serialised by the saver's lock is the lifecycle that fits (docs/PERSISTENCE.md).
#      The serializer still only rebuilds our own state types (`CHECKPOINT_TYPES`), so a
#      tampered checkpoint file can't make the app create unexpected objects.
# Used by: app/agent/application_graph.py, copilot_graph.py, interview_graph.py (the
#          `get_*_graph` functions), app/memory/store.py (`connect_sqlite`),
#          app/services/my_data.py, app/services/copilot.py, app/api/main.py (shutdown),
#          tests/conftest.py.

import atexit
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from app.agent.state import CHECKPOINT_TYPES
from app.config import get_settings
from app.identity import current_user_id
from app.utils.errors import NotFoundError
from app.utils.logging import get_logger

logger = get_logger(__name__)

BUSY_TIMEOUT_MS = 5_000  # how long a writer waits for another process before it gives up
CHECKPOINT_DB_NAME = "checkpoints.db"

ThreadGuard = Callable[[str], None]


def connect_sqlite(db_path: Path | str, *, autocommit: bool = False) -> sqlite3.Connection:
    """Open a SQLite file the way the app's long-lived connections need it.

    - `check_same_thread=False`: the connection is used from several threads (web server
      workers, background runs). That is safe only because every user of the
      connection serialises access with a lock (`SqliteSaver.lock`, `SqliteStore.lock`).
    - `busy_timeout`: a writer waits up to BUSY_TIMEOUT_MS for a lock held by another
      connection or process, then fails with "database is locked" instead of hanging.
    - `journal_mode=WAL`: readers don't block the writer and the writer doesn't block
      readers. The pragma answers with the mode that is really active; if it isn't WAL
      (a read-only file, a network file system) a warning is logged and the file still works.
    - `synchronous=NORMAL`: with WAL a crash of the process loses nothing; a power cut can
      lose the last transactions but never corrupts the file.

    Args:
        autocommit: True for `SqliteStore`, which issues its own BEGIN/COMMIT.
    """
    conn = sqlite3.connect(
        str(db_path),
        check_same_thread=False,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None if autocommit else "DEFERRED",
    )
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        logger.warning("SQLite file %s runs in journal mode %s, not WAL", Path(db_path).name, mode)
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def journal_mode(conn: sqlite3.Connection) -> str:
    """The journal mode that is really active on a connection, e.g. "wal"."""
    return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()


class GuardedSqliteSaver(SqliteSaver):
    """A `SqliteSaver` that asks `thread_guard(thread_id)` before it opens a thread.

    Locking (langgraph-checkpoint-sqlite 3.1.2, `SqliteSaver.cursor`): every read and write
    goes through `with self.lock:` (a `threading.Lock`), which covers getting the cursor,
    the statements and the commit. So one connection is safe to share between threads, and
    two threads never interleave statements of one transaction. `list()` holds that lock
    until its iterator is exhausted: materialise it (`list(saver.list(...))`) before
    calling the saver again from the same thread.

    Where the guard stands: on everything that opens a thread, i.e. loading its state
    (`get_tuple`, `list`, `get_delta_channel_history`) and deleting it. LangGraph loads the
    thread's checkpoint in the caller's own thread at the start of every run, of every
    `get_state` and of every `update_state`, so that is where the caller's identity is
    known and where a foreign thread is refused, before anything is read or run.
    The saves that follow (`put`, `put_writes`) are not checked again, on purpose: LangGraph
    issues some of them from worker threads that do not carry the caller's context
    (callbacks of finished tasks), where "who is asking" has no reliable answer. A save can
    only follow a load that passed the guard (tests/test_checkpointing.py).
    """

    thread_guard: ThreadGuard | None = None

    def _authorise(self, config: RunnableConfig | None) -> None:
        if self.thread_guard is None or not config:
            return
        thread_id = config.get("configurable", {}).get("thread_id")
        if thread_id is not None:
            self.thread_guard(str(thread_id))

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        self._authorise(config)
        return super().get_tuple(config)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        self._authorise(config)
        return super().list(config, filter=filter, before=before, limit=limit)

    def delete_thread(self, thread_id: str) -> None:
        if self.thread_guard is not None:
            self.thread_guard(str(thread_id))
        super().delete_thread(thread_id)

    def get_delta_channel_history(self, *, config: RunnableConfig, channels: Sequence[str]):
        self._authorise(config)
        return super().get_delta_channel_history(config=config, channels=channels)

    def thread_ids(self, prefix: str = "") -> list[str]:
        """The ids of all saved threads starting with `prefix` (no state is loaded)."""
        with self.cursor(transaction=False) as cur:
            cur.execute(
                "SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id LIKE ? ESCAPE '\\'",
                (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",),
            )
            return [row[0] for row in cur.fetchall()]


def deny_foreign_threads(thread_id: str) -> None:
    """The app's thread guard: refuse a thread that is recorded as another user's.

    Owners are looked up in the app database: a chat thread ("chat-…") in `ChatThread`, an
    interview thread ("interview-<job id>") and a workflow thread (`Job.thread_id`) in `Job`.
    A thread nobody is recorded for (a new chat before its first message, a run of a deleted
    job that is being cleaned up, a script's own thread) passes; services decide about those.
    This is a second line behind the services' own ownership checks, not a replacement.

    Raises:
        NotFoundError: the thread belongs to someone else (the same answer as "not there").
        NotAuthenticatedError: the API is running (strict identity) and no user is set.
    """
    from sqlmodel import select

    from app.db import repo
    from app.db.models import ChatThread, Job

    user_id = current_user_id()
    owner: int | None = None
    with repo.session_scope() as session:
        if thread_id.startswith("chat-"):
            chat = session.get(ChatThread, thread_id)
            owner = chat.user_id if chat else None
        else:
            job = None
            if thread_id.startswith("interview-") and thread_id[10:].isdigit():
                job = session.get(Job, int(thread_id[10:]))
            if job is None:
                job = session.exec(select(Job).where(Job.thread_id == thread_id)).first()
            owner = job.user_id if job else None
    if owner is not None and owner != user_id:
        raise NotFoundError(f"Thread {thread_id} belongs to another user")


# ---------------------------------------------------------------- lifecycle

_registry_lock = threading.Lock()
_shared: dict[Path, GuardedSqliteSaver] = {}  # one per database file, for `get_checkpointer`
_open: list[GuardedSqliteSaver] = []  # everything `make_checkpointer` opened and not yet closed
_opening: dict[Path, threading.Lock] = {}  # one per file: held while `get_checkpointer` opens it


def make_checkpointer(
    db_path: Path | str, *, thread_guard: ThreadGuard | None = None
) -> GuardedSqliteSaver:
    """Open a new checkpointer on `db_path` (its own connection). Tests and scripts use this;
    the app's graphs share one through `get_checkpointer()`.

    The serializer only loads our own state types back from disk: the default one can rebuild
    any Python class named in a checkpoint, so an allowlist means a tampered checkpoint file
    can't make the app create unexpected objects.

    Args:
        thread_guard: called with the thread id before every read or write of a thread;
            raises to refuse. None means no ownership check (a private test database).
    """
    conn = connect_sqlite(db_path)
    saver = GuardedSqliteSaver(
        conn, serde=JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)
    )
    saver.thread_guard = thread_guard
    saver.setup()  # create or migrate the tables now, while only this thread knows the saver
    with _registry_lock:
        _open.append(saver)
    return saver


def get_checkpointer(db_path: Path | str | None = None) -> GuardedSqliteSaver:
    """The one checkpointer of this process for a database file (the app's by default).

    The application, copilot and interview graphs all get this object, so they share one
    connection and one lock. It refuses threads recorded as another user's
    (`deny_foreign_threads`).
    """
    path = Path(db_path or get_settings().runtime_dir / CHECKPOINT_DB_NAME).resolve()
    with _registry_lock:
        saver = _shared.get(path)
        if saver is not None:
            return saver
        opening = _opening.setdefault(path, threading.Lock())
    # One thread opens the file; the others wait here and share its saver. Opening it from
    # several threads at once is not just wasteful: switching a new file to WAL needs an
    # exclusive lock, and when two connections both hold a shared lock and want it, SQLite
    # answers one of them "database is locked" at once, without waiting for busy_timeout
    # (its deadlock rule). tests/test_checkpointing.py races eight threads on a new file.
    with opening:
        with _registry_lock:
            saver = _shared.get(path)
        if saver is None:
            saver = make_checkpointer(path, thread_guard=deny_foreign_threads)
            with _registry_lock:
                _shared[path] = saver
    return saver


def _close(saver: SqliteSaver) -> None:
    """Close a saver's connection once no statement is running on it."""
    with _registry_lock:
        if saver in _open:
            _open.remove(saver)
    with saver.lock:
        try:
            saver.conn.close()
        except sqlite3.Error:  # already closed or broken: nothing left to release
            logger.warning("Closing a checkpoint connection failed", exc_info=True)


def close_checkpointers() -> None:
    """Close every checkpoint connection this process opened and forget the cached graphs.

    Called when the API shuts down, at interpreter exit, and between tests. Closing the last
    connection of a WAL database also folds the write-ahead log back into the main file.
    The graphs are rebuilt (with a fresh connection) the next time they are asked for.
    """
    with _registry_lock:
        savers = list(_open)
        _shared.clear()
    for saver in savers:
        _close(saver)
    for module, getter in (
        ("app.agent.application_graph", "get_application_graph"),
        ("app.agent.copilot_graph", "get_copilot_graph"),
        ("app.agent.interview_graph", "get_interview_graph"),
    ):
        cached = getattr(sys.modules.get(module), getter, None)
        if cached is not None:
            cached.cache_clear()  # those graphs hold the connection that was just closed


atexit.register(close_checkpointers)
