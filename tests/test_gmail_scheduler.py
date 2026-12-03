# What: tests for the background mailbox sync: which mailboxes are due, that the cadence is
#       kept in the database, that every mailbox is synced as its owner, and that a
#       disconnected or reconnect-needed mailbox is never synced.
# Why: "disconnect stops scheduled sync" is a promise to the user. The schedule lives in
#      `GmailAccount.next_sync_at`, so these tests drive `run_due_once()` with a fake clock
#      instead of waiting for the thread.

import threading
from datetime import timedelta

import pytest
from sqlmodel import select

from app.db import repo
from app.db.models import User
from app.gmail import scheduler, service
from app.gmail.errors import GmailApiError
from app.gmail.models import RECONNECT_NEEDED, GmailAccount
from app.identity import UserContext, use_user
from tests.gmail_fakes import START, install_clock

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")


@pytest.fixture
def offline(app_db, monkeypatch):
    """Offline mode with two accounts; returns the fake clock and a count of mailbox opens."""
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    monkeypatch.setenv("RUNS_INLINE", "true")
    clear_app_caches()
    with repo.session_scope() as session:
        for user in (ALICE, BOB):
            session.add(
                User(id=user.id, email=f"{user.namespace}@example.com", namespace=user.namespace)
            )
    clock = install_clock(monkeypatch)
    opened: list[int] = []
    real_make_client = service.make_client

    def counting_make_client(account):
        opened.append(account.user_id)
        return real_make_client(account)

    monkeypatch.setattr(service, "make_client", counting_make_client)
    clock.opened = opened
    return clock


def connect_and_import() -> None:
    service.connect_fixture(None, None, True)
    service.import_mailbox()


def account_of(user: UserContext) -> GmailAccount:
    with repo.session_scope() as session:
        return session.exec(select(GmailAccount).where(GmailAccount.user_id == user.id)).one()


def test_a_mailbox_is_due_only_after_the_import_and_when_its_time_has_come(offline) -> None:
    with use_user(ALICE):
        service.connect_fixture(None, None, True)
    offline.advance(days=1)
    assert scheduler.due_mailboxes() == []  # connected, but the user has not imported yet

    with use_user(ALICE):
        service.import_mailbox()
    imported_at = offline.current
    assert account_of(ALICE).next_sync_at is not None
    assert scheduler.run_due_once() == 0  # just synced: not due

    offline.advance(minutes=14)
    assert scheduler.due_mailboxes() == []
    offline.advance(minutes=2)
    assert scheduler.due_mailboxes() == [ALICE]
    assert scheduler.run_due_once() == 1

    # The cadence is stored: the next sync is one interval after this one.
    due_next = account_of(ALICE).next_sync_at.replace(tzinfo=None)
    assert due_next == (imported_at + timedelta(minutes=31)).replace(tzinfo=None)
    assert scheduler.run_due_once() == 0


def test_the_background_sync_brings_new_mail_to_the_board(offline) -> None:
    with use_user(ALICE):
        connect_and_import()
        service.advance_fixture()
    offline.advance(minutes=16)

    assert scheduler.run_due_once() == 1

    with use_user(ALICE), repo.session_scope() as session:
        statuses = {job.title: job.status for job in repo.list_jobs(session)}
    assert statuses["Machine Learning Engineer"] == "interview"
    assert account_of(ALICE).last_success_at.replace(tzinfo=None) == offline.current.replace(
        tzinfo=None
    )


def test_every_mailbox_is_synced_as_its_owner(offline) -> None:
    for user in (ALICE, BOB):
        with use_user(user):
            connect_and_import()
    with use_user(BOB):
        service.advance_fixture()  # only Bob gets new mail
    offline.advance(minutes=16)
    offline.opened.clear()

    assert scheduler.run_due_once() == 2

    assert sorted(offline.opened) == [ALICE.id, BOB.id]
    statuses = {}
    for user in (ALICE, BOB):
        with use_user(user), repo.session_scope() as session:
            statuses[user.id] = {job.title: job.status for job in repo.list_jobs(session)}
            assert len(statuses[user.id]) == 6
    assert statuses[ALICE.id]["Machine Learning Engineer"] == "applied"
    assert statuses[BOB.id]["Machine Learning Engineer"] == "interview"


def test_disconnect_stops_the_scheduled_sync(offline) -> None:
    with use_user(ALICE):
        connect_and_import()
    offline.advance(minutes=16)
    assert scheduler.due_mailboxes() == [ALICE]  # it would be synced now …

    with use_user(ALICE):
        service.disconnect()
    offline.opened.clear()

    assert scheduler.due_mailboxes() == []  # … but not after disconnecting
    for _ in range(3):
        offline.advance(days=1)
        assert scheduler.run_due_once() == 0
    assert offline.opened == []  # the mailbox was never opened again
    assert account_of(ALICE).next_sync_at is None and account_of(ALICE).token_ciphertext is None


def test_a_mailbox_that_needs_a_reconnect_is_skipped(offline) -> None:
    from app.gmail import oauth

    with use_user(ALICE):
        connect_and_import()
        oauth.mark_reconnect_needed()
    offline.advance(days=1)

    assert account_of(ALICE).status == RECONNECT_NEEDED
    assert scheduler.run_due_once() == 0 and scheduler.due_mailboxes() == []


def test_a_failing_sync_is_recorded_and_retried_one_interval_later(offline, monkeypatch) -> None:
    with use_user(ALICE):
        connect_and_import()
    offline.advance(minutes=16)

    def unreachable(_account):
        raise GmailApiError("Gmail unreachable")

    monkeypatch.setattr(service, "make_client", unreachable)
    assert scheduler.run_due_once() == 0

    retry_at = account_of(ALICE).next_sync_at.replace(tzinfo=None)
    assert retry_at == (offline.current + timedelta(minutes=15)).replace(tzinfo=None)
    assert scheduler.due_mailboxes() == []  # no hot loop


def test_offline_mode_never_schedules_a_real_mailbox(offline) -> None:
    with use_user(ALICE):
        connect_and_import()
    with repo.session_scope() as session:
        account = session.exec(select(GmailAccount)).one()
        account.data_origin = "live"  # as if it had been connected to Google before
        session.add(account)
    offline.advance(days=1)

    assert scheduler.due_mailboxes() == [] and scheduler.run_due_once() == 0


def test_the_thread_starts_ticks_and_stops(offline, monkeypatch) -> None:
    ticked = threading.Event()
    monkeypatch.setattr(scheduler, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(scheduler, "run_due_once", lambda: ticked.set() or 0)

    scheduler.start()
    scheduler.start()  # a second start is harmless
    try:
        assert scheduler.is_running() and ticked.wait(timeout=5)
        assert [t.name for t in threading.enumerate()].count("gmail-sync") == 1
    finally:
        scheduler.stop()
    assert not scheduler.is_running()
    assert "gmail-sync" not in [t.name for t in threading.enumerate()]


def test_a_restart_frees_the_lease_of_a_sync_the_old_process_left_behind(
    offline, monkeypatch
) -> None:
    from tests.conftest import clear_app_caches

    with use_user(ALICE):
        connect_and_import()
    with repo.session_scope() as session:
        account = session.exec(select(GmailAccount)).one()
        account.lease_owner, account.lease_until = "dead-process", START + timedelta(minutes=9)
        session.add(account)
    with use_user(ALICE):
        assert service.sync_now().mode == "busy"

    monkeypatch.setenv("GMAIL_SCHEDULER_ENABLED", "false")
    clear_app_caches()
    scheduler.start()  # what the API does at startup

    assert account_of(ALICE).lease_owner is None
    with use_user(ALICE):
        assert service.sync_now().mode == "incremental"


def test_the_thread_can_be_switched_off(offline, monkeypatch) -> None:
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("GMAIL_SCHEDULER_ENABLED", "false")
    clear_app_caches()

    scheduler.start()
    assert not scheduler.is_running()


def test_the_api_starts_and_stops_the_background_sync(offline, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from app.api.main import create_app

    assert START and not scheduler.is_running()
    with TestClient(create_app()):
        assert scheduler.is_running()
    assert not scheduler.is_running()
