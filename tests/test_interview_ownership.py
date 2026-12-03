# What: two-user tests of the mock interview service (app/services/interview.py) on a
#       checkpointer WITHOUT the ownership guard.
# Why: an interview's saved state is found by a thread id built from the job id alone
#      ("interview-<job id>"). The shared checkpointer refuses another user's threads, but
#      that was the only line of defence for `get_view`, `retry`, `forget` and `rate`. These
#      tests switch that line off and prove the service itself refuses: a second user who
#      knows (or guesses) a job id can't read, continue, delete or rate the interview.
# Used by: pytest.

import pytest
from sqlmodel import select

from app.agent.interview_graph import interview_config
from app.agent.state import AnswerFeedback
from app.db import repo
from app.db.models import Feedback, InterviewSession
from app.identity import UserContext, use_user
from app.services import applications, interview
from app.utils.errors import LLMServiceError, NotFoundError
from tests.graph_fakes import POSTING

ALICE = UserContext(id=11, namespace="ualice")
BOB = UserContext(id=12, namespace="ubob")
LONG_ANSWER = "I built a RAG chatbot with LangChain and ChromaDB that 40 classmates used."


def _rows(model) -> list:
    """Every row of a table, whoever owns it (the repo functions only show one user's)."""
    with repo.session_scope() as session:
        return list(session.exec(select(model)).all())


def _alices_interview() -> int:
    """Alice has a job with a fit analysis and an interview with one scored answer."""
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id
        assert interview.start(job_id).ok
        assert interview.answer(job_id, LONG_ANSWER).ok
        view = interview.get_view(job_id)
        assert (view.stage, view.number, len(view.turns)) == ("question", 2, 1)
    return job_id


def test_the_checkpointer_in_these_tests_does_not_protect_the_interview(fake_app) -> None:
    """The control: without a check in the service, the saved interview IS reachable."""
    job_id = _alices_interview()
    graph = interview.get_graph()

    assert graph.checkpointer.thread_guard is None
    with use_user(BOB):
        values = graph.get_state(interview_config(job_id)).values
    assert len(values["turns"]) == 1  # nothing below the service stops Bob


def test_a_second_user_cannot_read_delete_or_rate_another_users_interview(fake_app) -> None:
    job_id = _alices_interview()
    model_calls = len(fake_app.llm.calls)

    with use_user(BOB):
        with pytest.raises(NotFoundError):
            interview.get_view(job_id)
        with pytest.raises(NotFoundError):
            interview.forget(job_id)
        with pytest.raises(NotFoundError):
            interview.rate(job_id, 1)
        with pytest.raises(NotFoundError):
            interview.rate(job_id, -1)
        with pytest.raises(NotFoundError):
            interview.start(job_id)  # would replace Alice's interview
        with pytest.raises(NotFoundError):
            interview.answer(job_id, LONG_ANSWER)
        with pytest.raises(NotFoundError):
            interview.end_early(job_id)
        with pytest.raises(NotFoundError):
            interview.build_setup(job_id)  # the interview's material is Alice's analysis
        assert interview.past_interviews(job_id) == []

    assert len(fake_app.llm.calls) == model_calls  # no model call was made for Bob
    assert _rows(Feedback) == []  # nothing was rated, under either user
    assert _rows(InterviewSession) == []  # nothing was finished and saved
    with use_user(ALICE):
        view = interview.get_view(job_id)  # not deleted, not answered, not ended
        assert (view.stage, view.number, len(view.turns)) == ("question", 2, 1)
        assert view.turns[0].answer == LONG_ANSWER


def test_a_second_user_cannot_continue_another_users_interrupted_interview(fake_app) -> None:
    """`retry` is the dangerous one: it runs the saved steps without any new input."""
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id
        assert interview.start(job_id).ok
        good = fake_app.llm.responders[AnswerFeedback]

        def down(messages):
            raise LLMServiceError("down")

        fake_app.llm.responders[AnswerFeedback] = down
        assert not interview.answer(job_id, LONG_ANSWER).ok
        assert interview.get_view(job_id).stage == "interrupted"
        fake_app.llm.responders[AnswerFeedback] = good  # the service works again
    model_calls = len(fake_app.llm.calls)

    with use_user(BOB):
        result = interview.retry(job_id)

    assert not result.ok
    assert (result.code, result.retryable) == ("not_found", False)
    assert result.message == NotFoundError.user_message
    assert (result.preserved, result.retry_action, result.failed_step) == ([], "", "")
    assert len(fake_app.llm.calls) == model_calls  # Alice's pending step did not run
    with use_user(ALICE):
        assert interview.get_view(job_id).stage == "interrupted"  # still hers to continue
        assert interview.retry(job_id).ok
        view = interview.get_view(job_id)
        assert (view.stage, view.number, len(view.turns)) == ("question", 2, 1)


def test_the_owner_is_not_affected_by_the_ownership_checks(fake_app) -> None:
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id
        assert interview.get_view(job_id).stage == "not_started"
        assert interview.start(job_id).ok
        assert interview.answer(job_id, LONG_ANSWER).ok
        assert interview.end_early(job_id).ok
        interview.rate(job_id, 1)
        [rating] = _rows(Feedback)
        [saved] = _rows(InterviewSession)
        assert (rating.user_id, rating.rating, rating.interview_session_id) == (11, 1, saved.id)
        interview.forget(job_id)
        assert interview.get_view(job_id).stage == "not_started"
        assert len(interview.past_interviews(job_id)) == 1  # finished ones are kept


def test_an_unknown_job_id_is_not_found_too(fake_app) -> None:
    with pytest.raises(NotFoundError):
        interview.get_view(999)
    with pytest.raises(NotFoundError):
        interview.forget(999)
    with pytest.raises(NotFoundError):
        interview.rate(999, 1)
    assert interview.retry(999).code == "not_found"
