# What: the daily saved-search runs in the background: one thread that, every few seconds, runs
#       each saved search whose `next_run_at` has passed, as its owner.
# Why: "Check daily" should bring new jobs every morning without the user opening the app. The
#      schedule lives in the database (`SearchRecord.next_run_at`, app/discovery/daily.py), so a
#      restart keeps it and a run that was due while the server was down happens at the next
#      tick, once. Every run takes the search's lease with one atomic UPDATE, so two workers
#      (or two processes) that both see a search due never run it twice. Leases are not freed
#      at startup (unlike the mailbox sync): with several workers, another one may be running
#      the search right now; a lease ends by itself after ten minutes.
# Used by: app/api/main.py (`STARTUP_HOOKS` / `SHUTDOWN_HOOKS`), tests/test_discovery_daily.py.

import threading
import uuid

from sqlmodel import col, select

from app.config import get_settings
from app.db import repo
from app.db.models import User
from app.discovery import clock, daily
from app.discovery.models import SearchRecord
from app.identity import UserContext, use_user
from app.utils.errors import AppError
from app.utils.logging import get_logger, log_exception

logger = get_logger(__name__)

TICK_SECONDS = 30.0  # how often the thread looks for due searches


def due_searches() -> list[tuple[UserContext, int]]:
    """(owner, search id) of every saved search whose daily run is due now, oldest first."""
    now = clock.now()
    with repo.session_scope() as session:
        rows = session.exec(
            select(SearchRecord, User)
            .where(
                SearchRecord.user_id == User.id,
                col(SearchRecord.daily_enabled).is_(True),
                col(SearchRecord.pinned).is_(True),
                col(SearchRecord.next_run_at).is_not(None),
            )
            .order_by(col(SearchRecord.next_run_at))
        ).all()
        return [
            (UserContext(id=user.id, namespace=user.namespace), record.id)
            for record, user in rows
            if user.is_active and daily.aware(record.next_run_at) <= now
        ]


def run_due_once(owner: str | None = None) -> int:
    """Run every due search once, each as its owner. One search failing never stops the
    others, and a provider failing inside a run is that run's partial result. Returns how
    many runs this worker did (a search another worker took is not counted)."""
    owner = owner or f"worker-{uuid.uuid4().hex[:12]}"
    done = 0
    for user, search_id in due_searches():
        with use_user(user):
            try:
                outcome = daily.run_saved_search(search_id, trigger="daily", owner=owner)
            except AppError as exc:
                logger.warning("Daily search run failed: %s", type(exc).__name__)
                continue
            except Exception:  # outer boundary of a background job
                log_exception(logger, "Daily search run crashed")
                continue
        done += outcome is not None
    return done


class _Scheduler:
    """The background thread. `stop()` wakes it and waits until it has ended."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.owner = f"worker-{uuid.uuid4().hex[:12]}"

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, args=(self._stop,), name="daily-searches", daemon=True
        )
        self._thread.start()

    def _loop(self, stop: threading.Event) -> None:
        while not stop.wait(TICK_SECONDS):
            try:
                run_due_once(self.owner)
            except Exception:  # the thread must survive a database hiccup
                log_exception(logger, "Daily search scheduler tick failed")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._thread = None


_scheduler = _Scheduler()


def start() -> None:
    """Start the daily runs (API startup). Does nothing when switched off
    (`DISCOVERY_SCHEDULER_ENABLED=false`) or already running."""
    if _scheduler.running or not get_settings().discovery_scheduler_enabled:
        return
    _scheduler.start()
    logger.info("Daily saved-search runs started")


def stop() -> None:
    """Stop the daily runs and wait for the thread (API shutdown)."""
    _scheduler.stop()


def is_running() -> bool:
    return _scheduler.running
