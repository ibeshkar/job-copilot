# What: the background sync: one thread that, every few seconds, syncs each connected mailbox
#       whose `next_sync_at` has passed.
# Why: new application mail should reach the board without the user pressing "Sync now". The
#      schedule lives in the database (`GmailAccount.next_sync_at`), so a restart keeps the
#      cadence, and a mailbox that is disconnected or needs a reconnect has no `next_sync_at`
#      and is skipped. Each mailbox is synced as its own user (`use_user`), never as "nobody".
# Used by: app/api/main.py (`STARTUP_HOOKS` / `SHUTDOWN_HOOKS`), tests/test_gmail_scheduler.py.

import threading

from sqlmodel import select

from app.config import get_settings
from app.db import repo
from app.db.models import User
from app.gmail import clock, service
from app.gmail.models import CONNECTED, ORIGIN_FIXTURE, GmailAccount, aware
from app.identity import UserContext, use_user
from app.utils.errors import AppError
from app.utils.logging import get_logger, log_exception

logger = get_logger(__name__)

TICK_SECONDS = 30.0  # how often the thread looks for due mailboxes


def due_mailboxes() -> list[UserContext]:
    """The owners of the mailboxes that are due for a background sync right now.

    Due means: connected, the import was confirmed, and `next_sync_at` has passed. In offline
    mode only the synthetic mailbox is synced; outside it only real ones (Google is never
    contacted offline).
    """
    now = clock.now()
    offline = get_settings().offline_mode
    with repo.session_scope() as session:
        rows = session.exec(
            select(GmailAccount, User).where(
                GmailAccount.user_id == User.id,
                GmailAccount.status == CONNECTED,
                GmailAccount.imported_at.is_not(None),
                GmailAccount.next_sync_at.is_not(None),
            )
        ).all()
        return [
            UserContext(id=user.id, namespace=user.namespace)
            for account, user in rows
            if user.is_active
            and aware(account.next_sync_at) <= now
            and (account.data_origin == ORIGIN_FIXTURE) == offline
        ]


def _sync_one() -> bool:
    """Sync the current user's mailbox once. True if the sync ran to its end."""
    try:
        result = service.sync_now(budget_seconds=service.SCHEDULED_BUDGET_SECONDS)
    except AppError as exc:
        # Already recorded on the mailbox (last error, reconnect state) by the sync itself.
        logger.warning("Background mailbox sync failed: %s", type(exc).__name__)
        service.postpone_if_due()
        return False
    except Exception:  # outer boundary of a background job: one mailbox must not stop the rest
        log_exception(logger, "Background mailbox sync crashed")
        service.postpone_if_due()
        return False
    if result.mode == "busy":
        service.postpone_if_due()  # "Sync now" is running; look again next interval
        return False
    return True


def run_due_once() -> int:
    """Sync every due mailbox once, each as its owner. Returns how many syncs ran."""
    done = 0
    for user in due_mailboxes():
        with use_user(user):
            done += _sync_one()
    return done


class _Scheduler:
    """The background thread. `stop()` wakes it and waits until it has ended."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, args=(self._stop,), name="gmail-sync", daemon=True
        )
        self._thread.start()

    def _loop(self, stop: threading.Event) -> None:
        while not stop.wait(TICK_SECONDS):
            try:
                run_due_once()
            except Exception:  # the thread must survive a database hiccup
                log_exception(logger, "Mailbox scheduler tick failed")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._thread = None


_scheduler = _Scheduler()


def release_leases() -> int:
    """Free the sync lease of every mailbox. Called once at startup: a sync that was running
    when the previous process stopped can't be running any more, and its mailbox should not
    answer "already syncing" until the lease times out. Returns how many were freed."""
    with repo.session_scope() as session:
        held = session.exec(select(GmailAccount).where(GmailAccount.lease_owner.is_not(None))).all()
        for account in held:
            account.lease_owner = account.lease_until = None
            session.add(account)
        return len(held)


def start() -> None:
    """Start the background sync (API startup). Does nothing when it is switched off
    (`GMAIL_SCHEDULER_ENABLED=false`) or already running."""
    if _scheduler.running:
        return
    release_leases()
    if not get_settings().gmail_scheduler_enabled:
        return
    _scheduler.start()
    logger.info("Mailbox background sync started")


def stop() -> None:
    """Stop the background sync and wait for the thread (API shutdown)."""
    _scheduler.stop()


def is_running() -> bool:
    return _scheduler.running
