# What: service-level tests for what the user is told when a run stops (review finding C):
#       which step failed, what work is saved, which action continues, and that continuing
#       repeats neither a finished step nor a side effect (facts, draft versions, the card).
#       Also: a workflow budget that runs out mid-run, and the two places that used to hide
#       a failed AI step (the fact check and learning from edits) now say so.
# Why: "The AI service is busy, please retry" alone doesn't tell the user whether their
#      confirmed claims are gone or whether Retry will write a second draft.
# Used by: pytest. Everything runs offline on the fake graph from tests/graph_fakes.py.

import pytest

from app.agent.deps import default_deps
from app.agent.nodes.claims import remember_confirmed_facts
from app.agent.nodes.drafting import output_guard
from app.agent.nodes.review import save_to_tracker
from app.agent.state import (
    AnswerFeedback,
    Drafts,
    GradeList,
    RequirementList,
    StyleRuleProposal,
    SupportVerdicts,
)
from app.config import get_settings
from app.services import applications, interview
from app.services.applications import RETRY_ACTIONS, RunResult, preserved_steps
from app.utils.errors import LLMRefusalError, LLMServiceError
from tests.graph_fakes import (
    PARAPHRASES,
    POSTING,
    UNSUPPORTED_CLAIM,
    answer_drafts,
    make_llm,
    paraphrasing_writer,
    with_paragraph,
)

KEEP_ALL = [{"id": f"C{n}", "action": "approve"} for n in (1, 2, 3)]
KEEP_TWO = [*KEEP_ALL[:2], {"id": "C3", "action": "remove"}]
LONG_ANSWER = "I built a RAG chatbot with LangChain and ChromaDB and measured its answers."
FAKE_CLAIM = "I hold a PhD in astrophysics."


def busy(messages):
    raise LLMServiceError("503")


def set_budgets(monkeypatch, json_text: str) -> None:
    monkeypatch.setenv("WORKFLOW_BUDGETS", json_text)
    get_settings.cache_clear()


def to_claim_check() -> int:
    job_id = applications.add_job(POSTING).job_id
    assert applications.submit_fit_review(job_id, "continue").ok
    return job_id


# ---------------------------------------------------------------- what a failure reports


def test_a_failed_step_is_named_with_what_is_saved_and_how_to_continue(fake_app) -> None:
    fake_app.llm = make_llm({RequirementList: busy})

    result = applications.add_job(POSTING)

    assert not result.ok
    assert result.message == "The AI service is busy, please retry."  # unchanged
    assert (result.code, result.retryable) == ("ai_service_unavailable", True)
    assert result.failed_step == "Extracting the requirements"
    assert result.preserved == ["Posting read"]
    assert result.retry_action == "retry_analysis"
    assert result.explanation == (
        "The AI service is busy, please retry. Stopped while: Extracting the requirements. "
        "Saved so far: Posting read. " + RETRY_ACTIONS["retry_analysis"]
    )


def test_run_result_keeps_its_positional_shape() -> None:
    result = RunResult(True, 3, "done")

    assert (result.ok, result.job_id, result.message) == (True, 3, "done")
    assert (result.code, result.retryable, result.failed_step) == ("", False, "")
    assert result.preserved == [] and result.retry_action == ""
    assert result.explanation == "done"


def test_a_rejected_review_is_still_open_and_can_be_submitted_again(fake_app) -> None:
    job_id = applications.add_job(POSTING).job_id

    result = applications.submit_fit_review(job_id, "add_context", text="  ")

    assert not result.ok and result.code == "invalid_input" and not result.retryable
    assert result.retry_action == "resubmit_review"  # nothing ran, nothing to continue
    assert result.failed_step == ""
    assert applications.get_workflow_view(job_id).stage == "fit_review"
    assert "12" not in result.explanation and "submit it again" in result.explanation


def test_preserved_steps_are_labels_without_posting_text(fake_app) -> None:
    job_id = to_claim_check()
    state = applications.get_graph().get_state(applications.job_config(job_id))

    done = preserved_steps(state.values)

    assert done == [
        "Posting read",
        "3 requirements extracted",
        "Your documents searched",
        "Fit scored (86/100)",
        "Your fit decision",
        "3 claims planned",
    ]
    assert not any("Lumen" in label or "Junior AI Engineer" in label for label in done)


# ---------------------------------------------------------------- budget runs out mid-run


def test_budget_exhaustion_stops_at_a_resumable_point_and_says_what_is_saved(
    fake_app, monkeypatch
) -> None:
    set_budgets(monkeypatch, '{"analyse_fit": {"max_model_calls": 3}}')

    result = applications.add_job(POSTING)  # posting, requirements, queries; then: stop

    assert not result.ok
    assert (result.code, result.retryable) == ("budget_exceeded", True)
    assert "limit of 3 AI requests" in result.message
    assert "Saved so far: Input checked; Posting read; Requirements extracted." in result.message
    assert result.failed_step == "Searching your documents"
    assert result.preserved == ["Posting read", "3 requirements extracted"]
    assert result.retry_action == "retry_analysis"
    assert result.explanation.count("Saved so far") == 1
    # The checkpoint holds the finished steps and knows where to go on.
    view = applications.get_workflow_view(result.job_id)
    assert view.stage == "interrupted" and len(view.requirements) == 3
    spent = fake_app.llm.schemas_called()
    assert spent == ["JobPostingExtraction", "RequirementList", "SearchQueries"]

    fake_app.llm = make_llm()
    retry = applications.retry_analysis(result.job_id)  # "retry" has its own budget

    assert retry.ok
    assert applications.get_workflow_view(result.job_id).stage == "fit_review"
    # Continued at the step that was stopped: the posting and requirements were not redone.
    again = fake_app.llm.schemas_called()
    assert "JobPostingExtraction" not in again and "RequirementList" not in again
    assert again[0] == "SearchQueries"


def test_the_budget_also_covers_model_calls_made_on_graph_worker_threads(
    fake_app, monkeypatch
) -> None:
    """The budget travels with the run's context into every node, wherever it executes."""
    set_budgets(monkeypatch, '{"analyse_fit": {"max_model_calls": 1}}')

    result = applications.add_job(POSTING)

    assert result.code == "budget_exceeded"
    assert fake_app.llm.schemas_called() == ["JobPostingExtraction"]


def test_misconfigured_budgets_are_reported_before_anything_runs(fake_app, monkeypatch) -> None:
    set_budgets(monkeypatch, '{"analyse_fit": {"max_typo": 3}}')

    result = applications.add_job(POSTING)

    assert not result.ok and result.code == "configuration_error"
    assert "WORKFLOW_BUDGETS" in result.message
    assert fake_app.llm.calls == []


# ---------------------------------------------------------------- retry repeats no side effect


def test_retry_after_a_failed_fact_check_writes_no_second_draft_or_fact(fake_app) -> None:
    fake_app.draft_already_saved = default_deps().draft_already_saved  # the real check
    memory = fake_app.remember_fact.__self__  # the fake long-term memory behind the deps
    job_id = to_claim_check()
    # A writer that paraphrases, so the output guard needs the LLM judge, which is down.
    fake_app.llm = make_llm({Drafts: paraphrasing_writer, SupportVerdicts: busy})

    result = applications.submit_claim_review(job_id, KEEP_ALL)

    assert not result.ok and result.code == "ai_service_unavailable"
    assert result.failed_step == "Fact-checking the drafts"
    assert result.preserved[-3:] == ["3 claims planned", "Your claim decisions", "Drafts written"]
    assert result.retry_action == "retry_analysis"
    assert applications.get_workflow_view(job_id).stage == "interrupted"
    assert memory.facts == [UNSUPPORTED_CLAIM]  # the confirmed fact was saved once
    assert applications.list_draft_versions(job_id) == []  # an unchecked draft isn't saved

    fake_app.llm = make_llm()
    retry = applications.retry_analysis(job_id)

    assert retry.ok and applications.get_workflow_view(job_id).stage == "draft_review"
    assert fake_app.llm.schemas_called() == ["SupportVerdicts"]  # the draft was not rewritten
    assert memory.facts == [UNSUPPORTED_CLAIM]  # still once
    assert len(applications.list_draft_versions(job_id)) == 1


def test_steps_that_write_are_safe_to_run_twice(fake_app) -> None:
    """A step can be repeated after a crash between its write and its checkpoint. Each one
    checks what is already saved first."""
    fake_app.draft_already_saved = default_deps().draft_already_saved
    memory = fake_app.remember_fact.__self__
    job_id = to_claim_check()
    assert applications.submit_claim_review(job_id, KEEP_ALL).ok
    graph = applications.get_graph()
    state = dict(graph.get_state(applications.job_config(job_id)).values)
    assert len(applications.list_draft_versions(job_id)) == 1

    output_guard(state, fake_app)  # the fact check again: same draft, not saved again
    assert len(applications.list_draft_versions(job_id)) == 1

    assert remember_confirmed_facts(state, fake_app) == {"new_facts": []}
    assert memory.facts == [UNSUPPORTED_CLAIM]

    edited = state["drafts"].model_copy(update={"cv_bullets": ["My own bullet."]})
    accepted = {**state, "user_edits": edited}
    save_to_tracker(accepted, fake_app)
    save_to_tracker(accepted, fake_app)  # repeated: the edited version exists already
    versions = applications.list_draft_versions(job_id)
    assert [(v.version, v.is_user_edited) for v in versions] == [(2, True), (1, False)]


# ---------------------------------------------------------------- no silent fail-open


def test_a_fact_check_without_a_verdict_is_shown_as_unchecked_not_as_passed(fake_app) -> None:
    job_id = to_claim_check()
    not_json = ValueError("the model answered with prose")
    fake_app.llm = make_llm(
        {Drafts: paraphrasing_writer, SupportVerdicts: lambda messages: not_json}
    )
    progress: list[str] = []

    result = applications.submit_claim_review(job_id, KEEP_TWO, on_progress=progress.append)

    assert result.ok  # the draft is there for the user, clearly marked
    view = applications.get_workflow_view(job_id)
    assert (view.stage, view.guard_status) == ("draft_review", "unavailable")
    assert fake_app.llm.schemas_called().count("SupportVerdicts") == 2  # one repair, then stop
    report = view.fact_check
    assert (report.status, report.judge, report.judge_reason) == (
        "needs_review",
        "unavailable",
        "malformed_answer",
    )
    assert [s.text for s in report.unchecked] == list(PARAPHRASES)  # which sentences, exactly
    line = next(p for p in progress if p.startswith("Fact check"))
    assert "wasn't available" in line and "passed" not in line
    assert "not fact-checked" in applications.FACT_CHECK_UNAVAILABLE


def test_a_refused_fact_check_is_unchecked_too(fake_app) -> None:
    job_id = to_claim_check()

    def refuse(messages):
        raise LLMRefusalError("content filter")

    fake_app.llm = make_llm({Drafts: paraphrasing_writer, SupportVerdicts: refuse})

    assert applications.submit_claim_review(job_id, KEEP_TWO).ok
    view = applications.get_workflow_view(job_id)
    assert view.guard_status == "unavailable"
    assert (view.fact_check.status, view.fact_check.judge_reason) == ("needs_review", "refused")


def test_a_normal_fact_check_is_marked_as_checked(fake_app) -> None:
    job_id = to_claim_check()

    assert applications.submit_claim_review(job_id, KEEP_TWO).ok
    assert applications.get_workflow_view(job_id).guard_status == "checked"


def test_python_checks_still_run_when_the_ai_fact_check_is_unavailable(fake_app) -> None:
    job_id = to_claim_check()

    def leaky_writer(messages) -> Drafts:  # paraphrases, and writes the claim the user removed
        return with_paragraph(paraphrasing_writer(messages), UNSUPPORTED_CLAIM)

    fake_app.llm = make_llm({Drafts: leaky_writer, SupportVerdicts: lambda m: ValueError("prose")})

    assert applications.submit_claim_review(job_id, KEEP_TWO).ok

    view = applications.get_workflow_view(job_id)
    assert view.guard_status == "unavailable"
    assert [issue.quote for issue in view.guard_issues] == [UNSUPPORTED_CLAIM]


def test_the_cap_on_fact_check_requests_never_reads_as_passed(fake_app, monkeypatch) -> None:
    set_budgets(monkeypatch, '{"draft": {"max_judge_calls": 0}}')
    job_id = to_claim_check()
    fake_app.llm = make_llm({Drafts: paraphrasing_writer})

    assert applications.submit_claim_review(job_id, KEEP_TWO).ok

    assert "SupportVerdicts" not in fake_app.llm.schemas_called()
    view = applications.get_workflow_view(job_id)
    assert view.guard_status == "unavailable"
    assert (view.fact_check.status, view.fact_check.judge) == ("needs_review", "capped")


def test_the_cap_on_automatic_rewrites_is_enforced(fake_app, monkeypatch) -> None:
    set_budgets(monkeypatch, '{"draft": {"max_regenerations": 0}}')
    job_id = to_claim_check()

    def stubborn_writer(messages) -> Drafts:
        return with_paragraph(answer_drafts(messages), FAKE_CLAIM)

    fake_app.llm = make_llm({Drafts: stubborn_writer})

    assert applications.submit_claim_review(job_id, KEEP_TWO).ok

    assert fake_app.llm.schemas_called().count("Drafts") == 1  # no automatic second draft
    view = applications.get_workflow_view(job_id)
    assert view.stage == "draft_review"
    assert [issue.quote for issue in view.guard_issues] == [FAKE_CLAIM]  # shown to the user


def test_learning_that_fails_is_reported_and_the_drafts_are_still_saved(fake_app) -> None:
    job_id = to_claim_check()
    assert applications.submit_claim_review(job_id, KEEP_TWO).ok
    view = applications.get_workflow_view(job_id)
    edited = view.drafts.model_copy(update={"cv_bullets": ["My own bullet."]})
    fake_app.llm = make_llm({StyleRuleProposal: busy})
    progress: list[str] = []

    result = applications.submit_draft_review(
        job_id, "accept", edited=edited, on_progress=progress.append
    )

    assert result.ok
    view = applications.get_workflow_view(job_id)
    assert (view.stage, view.learning_status, view.learned_rules) == ("finished", "skipped", [])
    assert any(p.startswith("Learning from your edits was skipped") for p in progress)
    assert applications.latest_drafts(job_id).cv_bullets == ["My own bullet."]


def test_a_failure_while_grading_stops_the_run_instead_of_guessing(fake_app) -> None:
    """Evidence grading has no fallback: a malformed grade list is an error, not 'no match'."""
    fake_app.llm = make_llm({GradeList: lambda messages: ValueError("prose")})

    result = applications.add_job(POSTING)

    assert not result.ok and result.code == "ai_output_invalid"
    assert result.failed_step == "Searching your documents"
    assert applications.get_workflow_view(result.job_id).fit is None  # no score was made up


# ---------------------------------------------------------------- the interview


def test_a_failed_interview_step_reports_the_scored_answers_and_the_retry(fake_app) -> None:
    job_id = applications.add_job(POSTING).job_id
    assert interview.start(job_id).ok
    assert interview.answer(job_id, LONG_ANSWER).ok
    good = fake_app.llm.responders[AnswerFeedback]
    fake_app.llm.responders[AnswerFeedback] = busy

    result = interview.answer(job_id, LONG_ANSWER)

    assert not result.ok
    assert (result.code, result.retryable) == ("ai_service_unavailable", True)
    assert result.failed_step == "Scoring your answer"
    assert result.preserved == ["1 answer(s) scored"]
    assert result.retry_action == "retry_interview"
    assert RETRY_ACTIONS["retry_interview"] in result.explanation

    fake_app.llm.responders[AnswerFeedback] = good
    assert interview.retry(job_id).ok
    view = interview.get_view(job_id)
    assert (view.stage, view.number, len(view.turns)) == ("question", 3, 2)  # nothing doubled


def test_an_interview_run_has_its_own_budget(fake_app, monkeypatch) -> None:
    job_id = applications.add_job(POSTING).job_id
    set_budgets(monkeypatch, '{"interview": {"max_model_calls": 0}}')

    result = interview.start(job_id)

    assert not result.ok and result.code == "budget_exceeded"
    assert "InterviewQuestion" not in fake_app.llm.schemas_called()


@pytest.fixture(autouse=True)
def _fresh_settings():
    yield
    get_settings.cache_clear()
