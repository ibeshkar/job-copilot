# What: tests for `OfflineChatModel` (app/offline/model.py): one rule per structured schema
#       of the app, every answer a validated instance of the schema asked for, typed errors
#       for a schema or prompt it has no rule for, estimated token usage, and the same answer
#       for the same prompt.
# Why: an offline answer that silently came back empty, or in another shape, would hide a gap
#      in the stand-in behind a "working" demo. Every schema must be answered from the real
#      prompts the app builds.
# Used by: pytest.

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from app.agent import judge, state
from app.agent.llm import get_llm
from app.agent.prompts import (
    help_bot_messages,
    job_extraction_messages,
    requirements_messages,
    style_learner_messages,
    topic_guard_messages,
)
from app.offline import OFFLINE_MODEL_ID, OfflineChatModel, OfflineUnsupportedError, model
from app.offline.web import demo_postings, posting_text
from app.services import applications, company, interview, learning, salary
from app.services import help as help_service
from app.utils.errors import AppError

POSTING = posting_text(demo_postings()[0])


class _NotAnAppSchema(BaseModel):
    answer: str


def test_there_is_one_rule_per_schema_of_the_app() -> None:
    assert set(model.RULES) == set(state.LLM_OUTPUT_SCHEMAS)


def test_an_unknown_schema_is_a_typed_error_naming_it() -> None:
    with pytest.raises(OfflineUnsupportedError) as caught:
        model.answer_structured(_NotAnAppSchema, topic_guard_messages("hi", ""))
    assert caught.value.schema == "_NotAnAppSchema" and "_NotAnAppSchema" in str(caught.value)
    assert isinstance(caught.value, AppError) and not caught.value.retryable


def test_a_prompt_the_rule_was_not_written_for_is_a_typed_error() -> None:
    with pytest.raises(OfflineUnsupportedError) as caught:
        model.answer_structured(state.StyleRuleProposal, topic_guard_messages("hi", ""))
    assert "StyleRuleProposal" in str(caught.value)


def test_structured_answers_carry_usage_and_no_cost_metadata() -> None:
    call = OfflineChatModel().with_structured_output(state.JobPostingExtraction, include_raw=True)
    result = call.invoke(job_extraction_messages(POSTING))
    parsed, raw = result["parsed"], result["raw"]
    assert isinstance(parsed, state.JobPostingExtraction) and result["parsing_error"] is None
    assert parsed.company == "Kranich Health GmbH"
    assert raw.usage_metadata["input_tokens"] > 100 and raw.usage_metadata["output_tokens"] > 0
    assert raw.response_metadata["model_name"] == OFFLINE_MODEL_ID


def test_the_same_prompt_gives_the_same_answer() -> None:
    first = model.answer_structured(state.RequirementList, requirements_messages(POSTING))
    second = model.answer_structured(state.RequirementList, requirements_messages(POSTING))
    assert first.model_dump_json() == second.model_dump_json()
    assert any("Kubernetes" in r.text for r in first.requirements)


@pytest.mark.parametrize(
    ("message", "on_topic"),
    [
        ("How should I prepare for my interview at Kranich Health?", True),
        ("Write me a poem about the sea", False),
        ("Thanks!", True),  # unsure → on topic
    ],
)
def test_the_topic_guard(message: str, on_topic: bool) -> None:
    verdict = model.answer_structured(state.TopicCheck, topic_guard_messages(message, ""))
    assert verdict.on_topic is on_topic


def test_style_learning_only_bans_words_the_user_deleted() -> None:
    diff = "- I am truly passionate about RAG.\n+ I built a RAG chatbot."
    proposal = model.answer_structured(state.StyleRuleProposal, style_learner_messages(diff, []))
    banned = {p.lower() for rule in proposal.rules for p in rule.avoid_phrases}
    assert banned <= {"truly", "passionate", "i am truly passionate"}


def test_help_quotes_the_guide_given_in_the_prompt() -> None:
    guide = "## Board\n\nClick the Add job button and paste the posting text or its link.\n"
    answer = model.answer_structured(
        state.HelpAnswer, help_bot_messages(guide, "How do I add a job?", "", "neutral")
    )
    assert answer.covered_by_guide and answer.sections == ["Board"]
    assert "Add job" in answer.answer


def test_the_chat_model_answers_without_tools_when_none_are_bound() -> None:
    reply = OfflineChatModel().bind_tools([]).invoke(topic_guard_messages("hello", ""))
    assert isinstance(reply, AIMessage) and not reply.tool_calls and reply.content


# ---------------------------------------------------------------- every schema, real prompts


def test_every_schema_is_answered_from_the_real_prompts_of_the_app(offline_app, monkeypatch):
    """Run every feature once in offline mode and record what the model was asked for."""
    asked: set[str] = set()
    original = model.answer_structured

    def recording(schema, messages):
        answer = original(schema, messages)
        assert isinstance(answer, schema)  # validated by construction, never a raw dict
        asked.add(schema.__name__)
        return answer

    monkeypatch.setattr(model, "answer_structured", recording)

    result = applications.add_job(POSTING)
    job_id = result.job_id
    assert result.ok and applications.submit_fit_review(job_id, "continue").ok
    claims = applications.get_workflow_view(job_id).claims
    decisions = [{"id": c.id, "action": "approve"} for c in claims]
    assert applications.submit_claim_review(job_id, decisions).ok
    drafts = applications.get_workflow_view(job_id).drafts

    # A paraphrase the Python checks can't settle goes to the fact check's model call.
    approved = [c.model_copy(update={"user_decision": "approved"}) for c in claims]
    edited = drafts.model_copy(deep=True)
    edited.cover_letter.body_paragraphs.append("My chatbot work helped colleagues a lot.")
    report = judge.check_draft(edited, approved, judge.DraftContext(), get_llm())
    assert any(s.method == "llm" for s in report.statements)

    learning.learn_from_edit(job_id, drafts, edited)
    for comment in ("The letter is far too long", "Far too long, keep the letter shorter"):
        applications.rate_drafts(job_id, "letter", -1, comment)
    learning.learn_from_ratings("letter")
    assert company.run_research(job_id)[0] is not None
    assert salary.run_estimate(job_id)[0] is not None
    assert interview.start(job_id).ok
    while interview.get_view(job_id).current is not None:
        assert interview.answer(job_id, "I built a RAG chatbot with LangChain and ChromaDB.").ok
    assert help_service.ask("How do I add a job?").ok
    model.answer_structured(state.TopicCheck, topic_guard_messages("Is this a job?", ""))

    assert asked == {schema.__name__ for schema in state.LLM_OUTPUT_SCHEMAS}
