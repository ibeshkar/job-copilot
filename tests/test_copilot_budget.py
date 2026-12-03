# What: tests that one chat answer runs under the "chat" workflow budget
#       (app/services/copilot.py → `_safely`, app/agent/budget.py).
# Why: the chat was the one workflow without a budget: a tool loop was bounded only by the
#      graph's step limit, and the model calls a tool makes were not bounded at all. When a
#      limit is reached the answer must stop before the next model request with ONE clear
#      error, and the conversation must stay usable: every tool call has its result, the
#      answer can be continued (Retry) or a new message sent, and nothing stays "busy".
# Used by: pytest.

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from sqlmodel import select

from app.agent import budget
from app.agent.copilot_graph import RECURSION_LIMIT, build_copilot_graph, chat_config
from app.agent.llm import invoke_structured
from app.agent.state import TopicCheck
from app.config import get_settings
from app.db import repo
from app.db.models import UsageLog
from app.services import copilot, usage
from tests.copilot_fakes import calls, make_copilot_deps, two_jobs
from tests.fakes import FakeStructuredLLM, FakeToolLLM

THREAD = "chat-0000000000b1"
STOPPED_AT_3 = (
    "This action reached its limit of 3 AI requests and was stopped before spending more. "
    "Everything finished so far is saved. Continue to pick up from the last saved step."
)


def _limit(monkeypatch, **limits: float) -> None:
    """Set the chat budget for this test (the WORKFLOW_BUDGETS setting, as in .env)."""
    monkeypatch.setenv("WORKFLOW_BUDGETS", json.dumps({"chat": limits}))
    get_settings.cache_clear()


def _looping(n: int = 30) -> list:
    """A model that asks for the board again and again, never answering."""
    return [calls(("get_applications", {})) for _ in range(n)]


def _messages() -> list:
    return copilot.get_graph().get_state(chat_config(THREAD)).values["messages"]


def _unanswered_tool_calls() -> list[str]:
    """Ids of tool calls in the saved conversation that have no result message."""
    messages = _messages()
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    asked = [c["id"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls]
    return [call_id for call_id in asked if call_id not in answered]


def test_chat_stops_at_its_budget_with_one_clear_error(copilot_app, monkeypatch) -> None:
    two_jobs()
    llm = copilot_app(_looping())
    _limit(monkeypatch, max_model_calls=3)

    events = list(copilot.send_message(THREAD, "How many jobs?", ["tracker"]))

    errors = [e for e in events if e.kind == "error"]
    assert [e.text for e in errors] == [STOPPED_AT_3]
    assert errors[0].code == "budget_exceeded"
    assert events[-1] is errors[0]  # the stream ends with it
    # 3 requests: the topic check and two agent turns. The third agent turn was never sent.
    assert (llm.topic_checks, len(llm.calls)) == (1, 2)
    assert [e.kind for e in events[:-1]] == ["tool_call", "tool_result"] * 2


def test_conversation_stays_consistent_and_readable_after_a_budget_stop(
    copilot_app, monkeypatch
) -> None:
    two_jobs()
    copilot_app(_looping())
    _limit(monkeypatch, max_model_calls=3)

    list(copilot.send_message(THREAD, "How many jobs?", ["tracker"]))

    assert _unanswered_tool_calls() == []  # the model API would reject a dangling call
    assert isinstance(_messages()[-1], ToolMessage)
    turns = copilot.get_history(THREAD)
    assert [t.role for t in turns] == ["user", "assistant"]
    assert turns[0].text == "How many jobs?"
    assert [u.name for u in turns[1].tools] == ["get_applications"] * 2
    assert all("Junior AI Engineer" in u.result for u in turns[1].tools)
    assert copilot.pending_approval(THREAD) == []
    assert THREAD not in copilot._busy  # the thread is free for the next request
    assert copilot.can_retry(THREAD)  # the answer can continue from the last saved step


def test_retry_after_a_budget_stop_continues_under_a_new_budget(copilot_app, monkeypatch) -> None:
    two_jobs()
    llm = copilot_app([*_looping(2), AIMessage("You have 2 jobs.")])
    _limit(monkeypatch, max_model_calls=3)
    list(copilot.send_message(THREAD, "How many jobs?", ["tracker"]))

    retried = list(copilot.retry(THREAD))

    assert [(e.kind, e.text) for e in retried] == [("token", "You have 2 jobs.")]
    assert (llm.topic_checks, len(llm.calls)) == (1, 3)  # one more request, no second check
    assert not copilot.can_retry(THREAD)
    users = [t for t in copilot.get_history(THREAD) if t.role == "user"]
    assert len(users) == 1  # the question was not sent twice
    assert copilot.get_history(THREAD)[-1].text == "You have 2 jobs."


def test_a_new_message_works_after_a_budget_stop(copilot_app, monkeypatch) -> None:
    two_jobs()
    llm = copilot_app([*_looping(2), AIMessage("Sure: you have 2 jobs.")])
    _limit(monkeypatch, max_model_calls=3)
    list(copilot.send_message(THREAD, "How many jobs?", ["tracker"]))

    events = list(copilot.send_message(THREAD, "Just tell me the number.", ["tracker"]))

    assert [(e.kind, e.text) for e in events] == [("token", "Sure: you have 2 jobs.")]
    assert llm.topic_checks == 2  # the new message is a new action: checked and budgeted anew
    assert _unanswered_tool_calls() == []
    assert [t.text for t in copilot.get_history(THREAD) if t.role == "user"] == [
        "How many jobs?",
        "Just tell me the number.",
    ]


def test_budget_stop_is_recorded_as_the_chat_workflow(copilot_app, monkeypatch) -> None:
    two_jobs()
    copilot_app(_looping())
    _limit(monkeypatch, max_model_calls=3)

    list(copilot.send_message(THREAD, "How many jobs?", ["tracker"]))

    with repo.session_scope() as session:
        rows = session.exec(select(UsageLog)).all()
    assert [(row.action, row.workflow, row.calls) for row in rows] == [("chat", "chat", 3)]
    by_workflow = {row.name: row.calls for row in usage.metrics_by_workflow()}
    assert by_workflow == {"chat": 3}


def test_model_calls_made_by_a_tool_count_against_the_chat_budget(app_db, monkeypatch) -> None:
    """A tool that runs its own budgeted action (like the salary estimate) joins the chat's
    budget: its model calls are the chat's model calls."""
    from app.agent.application_graph import make_checkpointer
    from tests.conftest import use_fake_keys

    use_fake_keys(monkeypatch)
    inner = FakeStructuredLLM({TopicCheck: TopicCheck(on_topic=True, reason="ok")})
    seen: list[str] = []

    @tool("estimate_salary", description="fake: three model calls of its own")
    def greedy(job_id: int) -> str:
        with budget.workflow_budget("estimate_salary") as running:
            seen.append(running.workflow)  # the chat's budget, not a new one
            for _ in range(3):
                invoke_structured(inner, TopicCheck, [])
        return "done"

    llm = FakeToolLLM([calls(("estimate_salary", {"job_id": 1})), AIMessage("never sent")])
    deps = make_copilot_deps(llm, {"estimate_salary": greedy})
    graph = build_copilot_graph(deps, make_checkpointer(app_db / "chat.db"))
    monkeypatch.setattr(copilot, "get_graph", lambda: graph)
    monkeypatch.setattr(get_settings(), "tavily_api_key", "tvly-test")  # enables the toggle
    # Set on the settings object (not through the env) so the fake Tavily key above stays.
    monkeypatch.setattr(get_settings(), "workflow_budgets", {"chat": {"max_model_calls": 3}})

    events = list(copilot.send_message(THREAD, "What would this job pay?", ["salary"]))

    assert seen == ["chat"]
    # Requests: topic check (1), agent (2), the tool's first call (3). Its second call and
    # the agent's next turn were refused before anything was sent.
    assert len(inner.calls) == 1 and len(llm.calls) == 1
    assert [e.kind for e in events] == ["tool_call", "tool_result", "error"]
    assert events[1].text.startswith("Tool error: This action reached its limit of 3 AI requests")
    assert events[-1].text == STOPPED_AT_3
    assert _unanswered_tool_calls() == []


def test_default_chat_budget_leaves_the_step_limit_as_the_first_stop(copilot_app) -> None:
    """With the default limits (16 requests) a runaway tool loop still ends at the graph's
    step limit first, with its own message, after a bounded number of model requests."""
    two_jobs()
    llm = copilot_app(_looping())

    events = list(copilot.send_message(THREAD, "loop forever", ["tracker"]))

    assert [e.text for e in events if e.kind == "error"] == [copilot.RECURSION_MESSAGE]
    assert budget.limits_for("chat").max_model_calls == 16
    assert len(llm.calls) < RECURSION_LIMIT and llm.topic_checks == 1
    assert THREAD not in copilot._busy


@pytest.mark.parametrize(
    ("limits", "words"),
    [
        ({"max_total_tokens": 0}, "0 tokens"),
        ({"max_cost_usd": 0}, "an estimated $0.00"),
        ({"max_seconds": 0}, "0 seconds"),
    ],
)
def test_every_configured_chat_limit_is_enforced(copilot_app, monkeypatch, limits, words) -> None:
    """Tokens, cost and time are limits of the chat too: at zero, no request is sent."""
    llm = copilot_app([AIMessage("never sent")])
    _limit(monkeypatch, **limits)

    events = list(copilot.send_message(THREAD, "How many jobs?", []))

    assert [e.kind for e in events] == ["error"]
    assert f"reached its limit of {words}" in events[0].text
    assert (llm.topic_checks, llm.calls) == (0, [])
    # The user's message is saved; the answer can be continued once the limit allows it.
    assert [t.text for t in copilot.get_history(THREAD)] == ["How many jobs?"]
    assert copilot.can_retry(THREAD)


def test_the_api_reports_a_budget_stop_with_its_own_code(copilot_app, monkeypatch) -> None:
    """The run's error_code is "budget_exceeded", not a generic one guessed from the text."""
    from app.services import chat_api
    from app.utils.errors import AppError

    two_jobs()
    copilot_app(_looping())
    _limit(monkeypatch, max_model_calls=3)

    events = copilot.send_message(THREAD, "How many jobs?", ["tracker"])
    with pytest.raises(AppError) as caught:
        chat_api._consume(THREAD, events, lambda _line: None)

    assert caught.value.code == "budget_exceeded"
    assert caught.value.user_message == STOPPED_AT_3
