# What: `OfflineChatModel`, the chat model of offline mode (JOBCOPILOT_OFFLINE=true). It
#       answers every structured request of the app with a rule that reads the prompt's data
#       blocks (the posting, the evidence, the approved claims …) and returns a validated
#       instance of the requested schema; with tools bound it plays the copilot chat.
# Why: the demo, CI and the browser acceptance test need the whole product to run with no
#      provider, no key and no cost, and with the same result every time. The model is a
#      rule engine, not canned answers: any synthetic CV and posting give a coherent result.
#      It says nothing about how a real model performs (docs/OFFLINE.md).
#      It is deliberately NOT a LangChain chat model and its name is not a provider model id,
#      so `app.agent.llm` treats it as a local stand-in: no provider options, no timeout
#      thread, and its calls are still counted by the workflow budget (token counts are an
#      estimate of the prompt and answer sizes; the cost is 0).
# Used by: app/agent/llm.py (`_offline_chat_model`), tests/test_offline_*.py.

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from app.agent import state
from app.offline import chat, checking, coach, matching, posting, research, writing
from app.offline.errors import OfflineUnsupportedError
from app.offline.text import Prompt, estimate_tokens, message_text

OFFLINE_MODEL_ID = "offline/fixture"  # also what app/services/observability.py reports

Rule = Callable[[Prompt], BaseModel]


def _search_queries(prompt: Prompt) -> BaseModel:
    """The planner and the rewriter share a schema; the rewriter's prompt lists the failures."""
    if "failed_searches" in prompt.blocks:
        return matching.rewrite_queries(prompt)
    return matching.plan_queries(prompt)


def _style_rules(prompt: Prompt) -> BaseModel:
    """Learning from an edit and from ratings share a schema; the data block tells which."""
    if "edit_diff" in prompt.blocks:
        return writing.learn_style(prompt)
    if "comments" in prompt.blocks:
        return writing.learn_from_feedback(prompt)
    raise OfflineUnsupportedError(
        prompt.schema, "the prompt has no <edit_diff> or <comments> block"
    )


# One rule per schema in app.agent.state.LLM_OUTPUT_SCHEMAS (a test checks none is missing).
RULES: dict[type[BaseModel], Rule] = {
    state.JobPostingExtraction: posting.extract_job,
    state.RequirementList: posting.extract_requirements,
    state.SearchQueries: _search_queries,
    state.GradeList: matching.grade_evidence,
    state.FitAssessment: matching.assess_fit,
    state.ClaimPlan: matching.plan_claims,
    state.Drafts: writing.write_drafts,
    state.SupportVerdicts: checking.judge_support,
    state.CompanyBrief: research.write_company_brief,
    state.SalaryExtraction: research.extract_salaries,
    state.SalaryExplanation: research.explain_salary,
    state.TopicCheck: coach.check_topic,
    state.StyleRuleProposal: _style_rules,
    state.InterviewQuestion: coach.next_question,
    state.AnswerFeedback: coach.give_feedback,
    state.InterviewSummary: coach.summarise_interview,
    state.HelpAnswer: coach.answer_help,
}


def _usage(prompt_chars: int, answer_chars: int) -> dict[str, int]:
    """Estimated token counts (characters / 4), in the shape LangChain reports usage."""
    tokens_in, tokens_out = estimate_tokens(prompt_chars), estimate_tokens(answer_chars)
    return {
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "total_tokens": tokens_in + tokens_out,
    }


def answer_structured(schema: type[BaseModel], messages: Sequence[BaseMessage]) -> BaseModel:
    """The offline answer for one structured request, as an instance of `schema`.

    Raises:
        OfflineUnsupportedError: no rule for this schema, or the prompt lacks the data block
            the rule reads (so it is not the prompt the rule was written for).
    """
    rule = RULES.get(schema)
    if rule is None:
        raise OfflineUnsupportedError(getattr(schema, "__name__", str(schema)))
    answer = rule(Prompt.read(schema.__name__, messages))
    if not isinstance(answer, schema):
        raise OfflineUnsupportedError(schema.__name__, "the rule returned another schema")
    return answer


class _StructuredCall:
    """What `with_structured_output(schema, include_raw=True)` returns."""

    def __init__(self, schema: type[BaseModel]) -> None:
        self._schema = schema

    def invoke(self, messages: Sequence[BaseMessage], **kwargs: Any) -> dict[str, Any]:
        """{"raw": AIMessage, "parsed": <schema instance>, "parsing_error": None}."""
        parsed = answer_structured(self._schema, messages)
        content = parsed.model_dump_json()
        raw = AIMessage(
            content=content,
            usage_metadata=_usage(sum(len(message_text(m)) for m in messages), len(content)),
            response_metadata={"model_name": OFFLINE_MODEL_ID, "finish_reason": "stop"},
        )
        return {"raw": raw, "parsed": parsed, "parsing_error": None}


class OfflineChatModel:
    """The deterministic local stand-in for the chat model. It holds no state between calls,
    so one instance can serve every graph and thread of the process."""

    model_name = OFFLINE_MODEL_ID

    def __init__(self, tools: Sequence[Any] = ()) -> None:
        self._tools = tuple(tools)

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "OfflineChatModel":
        """A stand-in that may propose calls to exactly these tools (and no others)."""
        return OfflineChatModel(tools)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> _StructuredCall:
        return _StructuredCall(schema)

    def invoke(self, messages: Sequence[BaseMessage], **kwargs: Any) -> AIMessage:
        """The copilot's next message: a tool call from the bound tools, or the answer."""
        message = chat.reply(messages, self._tools)
        calls = sum(len(str(call["args"])) + len(call["name"]) for call in message.tool_calls)
        message.usage_metadata = _usage(
            sum(len(message_text(m)) for m in messages), len(message_text(message)) + calls
        )
        message.response_metadata = {
            "model_name": OFFLINE_MODEL_ID,
            "finish_reason": "tool_calls" if message.tool_calls else "stop",
        }
        return message
