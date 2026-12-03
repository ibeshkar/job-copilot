# What: tests for per-user data isolation (app/identity.py + storage) and the board's
#       transition rules (app/services/board.py).
# Why: one user must never read or change another user's jobs, documents or memories, and a
#      late or duplicate email must never undo a correction the user made.

from datetime import UTC, datetime, timedelta

import pytest

from app.db import repo
from app.identity import (
    LOCAL_USER,
    NotAuthenticatedError,
    UserContext,
    current_user,
    set_strict_identity,
    use_user,
)
from app.memory import store
from app.memory.store import Preferences
from app.rag.ingest import collection_name
from app.services import board
from app.utils.errors import InvalidInputError, NotFoundError

ALICE = UserContext(id=11, namespace="ualice")
BOB = UserContext(id=12, namespace="ubob")


def _job(title: str = "AI Engineer") -> int:
    with repo.session_scope() as session:
        return repo.create_job(session, title=title, company="Acme").id


# ---------------------------------------------------------------- identity


def test_without_a_user_code_acts_as_the_local_user_unless_strict() -> None:
    assert current_user() == LOCAL_USER
    set_strict_identity(True)
    try:
        with pytest.raises(NotAuthenticatedError):
            current_user()
        with use_user(ALICE):
            assert current_user() == ALICE
    finally:
        set_strict_identity(False)


def test_jobs_are_invisible_to_other_users(app_db) -> None:
    with use_user(ALICE):
        job_id = _job()
    with use_user(BOB), repo.session_scope() as session:
        assert repo.list_jobs(session) == []
        with pytest.raises(NotFoundError):
            repo.get_job(session, job_id)
        with pytest.raises(NotFoundError):
            repo.update_job(session, job_id, notes="hijacked")
        with pytest.raises(NotFoundError):
            repo.delete_job(session, job_id)
        with pytest.raises(NotFoundError):
            repo.add_draft(session, job_id, ["x"], "y")
        assert repo.list_drafts(session, job_id) == []
    with use_user(ALICE), repo.session_scope() as session:
        assert [j.id for j in repo.list_jobs(session)] == [job_id]


def test_documents_usage_and_feedback_are_scoped_per_user(app_db) -> None:
    with use_user(ALICE), repo.session_scope() as session:
        repo.upsert_document(session, "cv.md", "cv", 3)
        repo.log_usage(session, "draft", "m", 10, 5, 0.01)
    with use_user(BOB), repo.session_scope() as session:
        repo.upsert_document(session, "cv.md", "cv", 9)  # same file name, own record
        assert [d.chunk_count for d in repo.list_documents(session)] == [9]
        assert repo.usage_totals(session) == (0, 0, 0.0)
        assert repo.list_feedback(session) == []
    with use_user(ALICE), repo.session_scope() as session:
        assert [d.chunk_count for d in repo.list_documents(session)] == [3]
        assert repo.usage_totals(session)[0] == 10


def test_memories_and_knowledge_bases_are_separate_per_user(app_db) -> None:
    with use_user(ALICE):
        store.save_preferences(Preferences(tone="formal"))
    with use_user(BOB):
        assert store.get_preferences().tone == "friendly"  # the default: nothing of Alice's
        store.delete_all_memories()
    with use_user(ALICE):
        assert store.get_preferences().tone == "formal"
    assert collection_name("local") == "knowledge_base"  # pre-accounts data stays reachable
    assert collection_name("ualice") != collection_name("ubob")


def test_delete_all_rows_only_deletes_the_current_users_rows(app_db) -> None:
    with use_user(ALICE):
        kept = _job("Alice's job")
    with use_user(BOB):
        _job("Bob's job")
        with repo.session_scope() as session:
            repo.delete_all_rows(session)
            assert repo.list_jobs(session) == []
    with use_user(ALICE), repo.session_scope() as session:
        assert [j.id for j in repo.list_jobs(session)] == [kept]


# ---------------------------------------------------------------- board transitions


def _status(job_id: int) -> str:
    with repo.session_scope() as session:
        return repo.get_job(session, job_id).status


def test_a_manual_move_is_recorded_with_its_previous_column(app_db) -> None:
    job_id = _job()

    result = board.transition(job_id, "applied", reason="Moved by you")

    assert result.applied and (result.from_status, result.to_status) == ("saved", "applied")
    [event] = board.history(job_id)
    assert (event.from_status, event.to_status, event.source) == ("saved", "applied", "manual")
    assert event.can_undo
    with repo.session_scope() as session:
        assert repo.get_job(session, job_id).applied_at is not None


def test_the_same_evidence_moves_a_card_only_once(app_db) -> None:
    job_id = _job()
    when = datetime.now(UTC)
    kwargs = {"source": "gmail", "source_ref": "gmail:m1", "evidence_at": when}

    first = board.transition(job_id, "applied", **kwargs)
    second = board.transition(job_id, "applied", **kwargs)

    assert first.applied and not second.applied
    assert len(board.history(job_id)) == 1


def test_late_evidence_does_not_overrule_a_newer_manual_correction(app_db) -> None:
    job_id = _job()
    board.transition(job_id, "interview")  # the user moved it just now
    old_mail = datetime.now(UTC) - timedelta(days=2)

    late = board.transition(
        job_id, "rejected", source="gmail", source_ref="gmail:old", evidence_at=old_mail
    )

    assert not late.applied and "your change is kept" in late.reason
    assert _status(job_id) == "interview"


def test_newer_evidence_after_a_manual_move_still_applies(app_db) -> None:
    job_id = _job()
    board.transition(job_id, "applied")
    later = datetime.now(UTC) + timedelta(hours=1)

    moved = board.transition(
        job_id, "interview", source="gmail", source_ref="gmail:new", evidence_at=later
    )

    assert moved.applied and _status(job_id) == "interview"


def test_out_of_order_and_backward_evidence_is_ignored(app_db) -> None:
    job_id = _job()
    t0 = datetime.now(UTC) + timedelta(hours=1)
    board.transition(job_id, "interview", source="gmail", source_ref="g:2", evidence_at=t0)

    older = board.transition(
        job_id, "applied", source="gmail", source_ref="g:1", evidence_at=t0 - timedelta(days=1)
    )
    backward = board.transition(
        job_id, "applied", source="gmail", source_ref="g:3", evidence_at=t0 + timedelta(days=1)
    )

    assert not older.applied and not backward.applied
    assert _status(job_id) == "interview"


def test_undo_restores_the_previous_column_and_blocks_reapplying(app_db) -> None:
    job_id = _job()
    when = datetime.now(UTC) + timedelta(minutes=1)
    moved = board.transition(
        job_id, "rejected", source="gmail", source_ref="gmail:r1", evidence_at=when
    )

    board.undo(moved.event_id)

    assert _status(job_id) == "saved"
    again = board.transition(
        job_id, "rejected", source="gmail", source_ref="gmail:r1", evidence_at=when
    )
    assert not again.applied  # the duplicate delivery can't redo what the user undid
    assert board.history(job_id)[0].undone


def test_only_the_latest_move_can_be_undone_and_only_by_the_owner(app_db) -> None:
    with use_user(ALICE):
        job_id = _job()
        first = board.transition(job_id, "applied")
        board.transition(job_id, "interview")
        with pytest.raises(InvalidInputError):
            board.undo(first.event_id)
    with use_user(BOB), pytest.raises(NotFoundError):
        board.undo(first.event_id)


def test_unknown_status_is_rejected(app_db) -> None:
    with pytest.raises(InvalidInputError):
        board.transition(_job(), "ghosted")
