# What: tests of what the copilot's tool step guarantees whatever the model asks for
#       (app/agent/copilot_graph.py → `check_call`, `_run_call`, `run_tools`): a tool that is
#       switched off or does not exist is never executed, arguments are checked against the
#       tool's typed schema before its body runs, a crashing tool gives the model a fixed,
#       non-leaking message, the loop is bounded, and the retrieval tool's result reaches
#       the model so it can choose its next step from it.
# Why: the model only proposes tool calls. Which tools exist, which are enabled and whether
#      a call may run is decided by application code. These tests script a model that
#      misbehaves (calls disabled tools, sends bad arguments, loops) and assert on what
#      really ran: every fake tool counts its own executions.
#      The model here is scripted. The tests prove the wiring and the permissions in code;
#      they say nothing about how well a real model chooses tools.
# Used by: pytest.

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from app.agent.copilot_graph import (
    RECURSION_LIMIT,
    build_copilot_graph,
    chat_config,
    user_message_input,
)
from app.db import repo
from app.rag import retriever
from app.rag.ingest import ingest_file
from app.services import copilot
from app.services.onboarding import demo_persona_files
from app.tools.experience import NO_DOCUMENTS_RESULT, search_my_experience
from tests.copilot_fakes import calls, make_copilot_deps, two_jobs
from tests.fakes import FakeToolLLM

SECRET_ERROR = "secret sk-or-v1-123456 in /Users/alex/.env, row 7 of table job"
GENERIC_TOOL_ERROR = "Tool error: RuntimeError. Tell the user the tool failed."


class Recorder:
    """Counts how often a fake tool's body really ran, and with which arguments."""

    def __init__(self) -> None:
        self.runs: list[dict] = []


def _recording_tool(name: str, recorder: Recorder, result: str = "ok"):
    @tool(name, description=f"fake {name}")
    def fake(job_id: int | None = None, status: str | None = None) -> str:
        recorder.runs.append({"job_id": job_id, "status": status})
        return result

    return fake


def _chat(llm, text: str, enabled: list[str], extra_tools: dict | None = None):
    graph = build_copilot_graph(make_copilot_deps(llm, extra_tools), InMemorySaver())
    config = chat_config("chat-0000000000c1")
    graph.invoke(user_message_input(text, enabled), config)
    return graph, config


def _tool_messages(graph, config) -> list[ToolMessage]:
    messages = graph.get_state(config).values["messages"]
    return [m for m in messages if isinstance(m, ToolMessage)]


# ---------------------------------------------------------------- permissions come from code


def test_a_disabled_read_tool_is_never_executed_even_if_the_model_calls_it() -> None:
    recorder = Recorder()
    llm = FakeToolLLM([calls(("get_applications", {})), AIMessage("That tool is off.")])

    graph, config = _chat(
        llm,
        "list my jobs",
        enabled=["search_my_experience"],
        extra_tools={"get_applications": _recording_tool("get_applications", recorder)},
    )

    assert recorder.runs == []  # the tool's body never ran
    [result] = _tool_messages(graph, config)
    assert result.status == "error"
    assert result.content == (
        "Error: get_applications is not a valid tool, try one of [search_my_experience]."
    )
    assert llm.bound[0] == ["search_my_experience"]  # it was not offered to the model either
    assert graph.get_state(config).values["messages"][-1].content == "That tool is off."


def test_a_disabled_write_tool_is_refused_without_an_approval_card(app_db) -> None:
    """Switched off means off: no approval is even offered, so "yes" can't run it."""
    _, new = two_jobs()
    recorder = Recorder()
    llm = FakeToolLLM(
        [calls(("update_tracker", {"job_id": new, "status": "applied"})), AIMessage("I can't.")]
    )

    graph, config = _chat(
        llm,
        "move my newest job to applied",
        enabled=["get_applications"],
        extra_tools={"update_tracker": _recording_tool("update_tracker", recorder)},
    )

    state = graph.get_state(config)
    assert recorder.runs == []
    assert state.next == ()  # the turn ended; nothing waits for approval
    assert not any(task.interrupts for task in state.tasks)
    [result] = _tool_messages(graph, config)
    assert result.status == "error" and "not a valid tool" in result.content
    with repo.session_scope() as session:
        assert repo.get_job(session, new).status == "saved"


def test_a_tool_that_does_not_exist_gets_an_error_and_the_turn_goes_on() -> None:
    llm = FakeToolLLM([calls(("delete_everything", {"confirm": True})), AIMessage("No such tool.")])

    graph, config = _chat(llm, "wipe my data", enabled=["get_applications"])

    [result] = _tool_messages(graph, config)
    assert (result.status, result.name) == ("error", "delete_everything")
    assert result.content == (
        "Error: delete_everything is not a valid tool, try one of [get_applications]."
    )
    assert graph.get_state(config).values["messages"][-1].content == "No such tool."


def test_a_client_cannot_enable_a_tool_the_application_does_not_have() -> None:
    """`enabled_tools` is filtered against the application's own tool table."""
    llm = FakeToolLLM([calls(("shell", {"cmd": "ls"})), AIMessage("No.")])

    graph, config = _chat(llm, "run ls", enabled=["shell", "get_applications"])

    assert llm.bound[0] == ["get_applications"]
    [result] = _tool_messages(graph, config)
    assert result.status == "error" and "shell is not a valid tool" in result.content


def test_one_disabled_call_does_not_stop_the_enabled_call_next_to_it(app_db) -> None:
    two_jobs()
    recorder = Recorder()
    llm = FakeToolLLM(
        [
            calls(("research_company", {"company": "Lumen Health"}), ("get_applications", {})),
            AIMessage("Here is your board."),
        ]
    )

    graph, config = _chat(
        llm,
        "research and list",
        enabled=["get_applications"],
        extra_tools={"research_company": _recording_tool("research_company", recorder)},
    )

    refused, listed = _tool_messages(graph, config)
    assert recorder.runs == []
    assert refused.status == "error" and "not a valid tool" in refused.content
    assert listed.status != "error" and "Junior AI Engineer" in listed.content


# ---------------------------------------------------------------- typed arguments


class MoveArgs(BaseModel):
    job_id: int = Field(description="The job to move")
    status: str = Field(description="The new status")


def test_arguments_that_do_not_match_the_schema_never_reach_the_tool_body() -> None:
    ran: list[tuple] = []

    @tool("get_applications", description="fake with a typed schema", args_schema=MoveArgs)
    def typed(job_id: int, status: str) -> str:
        ran.append((job_id, status))
        return "ok"

    llm = FakeToolLLM(
        [
            calls(("get_applications", {"job_id": "not a number; DROP TABLE job"})),
            AIMessage("Sorry, that didn't work."),
        ]
    )

    graph, config = _chat(
        llm, "move it", enabled=["get_applications"], extra_tools={"get_applications": typed}
    )

    assert ran == []
    [result] = _tool_messages(graph, config)
    assert result.status == "error"
    # A fixed message: the error class only, none of the rejected values.
    assert result.content == "Tool error: ValidationError. Tell the user the tool failed."
    assert "DROP TABLE" not in result.content
    assert graph.get_state(config).values["messages"][-1].content == "Sorry, that didn't work."


# ---------------------------------------------------------------- predictable errors


def _crashing_tool():
    @tool("get_applications", description="fake that crashes")
    def crash() -> str:
        raise RuntimeError(SECRET_ERROR)

    return crash


def test_a_crashing_tool_gives_the_model_a_fixed_message_without_internals() -> None:
    llm = FakeToolLLM([calls(("get_applications", {})), AIMessage("The tracker failed, sorry.")])

    graph, config = _chat(
        llm,
        "list my jobs",
        enabled=["get_applications"],
        extra_tools={"get_applications": _crashing_tool()},
    )

    [result] = _tool_messages(graph, config)
    assert result.status == "error"
    assert result.content == GENERIC_TOOL_ERROR
    for leaked in ("sk-or", "/Users", ".env", "table job", "Traceback", "secret"):
        assert leaked not in result.content
    # The loop continued: the model got its answer for the call and replied to the user.
    assert len(llm.calls) == 2
    assert isinstance(llm.calls[1][-1], ToolMessage)
    assert graph.get_state(config).values["messages"][-1].content == "The tracker failed, sorry."


def test_a_crashing_tool_does_not_leak_through_the_chat_service_either(app_db, monkeypatch) -> None:
    from app.agent.application_graph import make_checkpointer
    from tests.conftest import use_fake_keys

    use_fake_keys(monkeypatch)
    llm = FakeToolLLM([calls(("get_applications", {})), AIMessage("The tracker failed, sorry.")])
    deps = make_copilot_deps(llm, {"get_applications": _crashing_tool()})
    graph = build_copilot_graph(deps, make_checkpointer(app_db / "chat.db"))
    monkeypatch.setattr(copilot, "get_graph", lambda: graph)
    thread = "chat-0000000000c2"

    events = list(copilot.send_message(thread, "list my jobs", ["tracker"]))

    assert [(e.kind, e.text) for e in events[1:]] == [
        ("tool_result", GENERIC_TOOL_ERROR),
        ("token", "The tracker failed, sorry."),
    ]
    shown = " ".join(e.text for e in events)
    shown += " ".join(u.result for t in copilot.get_history(thread) for u in t.tools)
    assert "sk-or" not in shown and "/Users" not in shown


def test_one_crashing_call_still_answers_every_call_of_the_step(app_db) -> None:
    """The model API needs a result for every tool call; a crash must not drop the others."""
    two_jobs()
    recorder = Recorder()
    llm = FakeToolLLM(
        [calls(("get_applications", {}), ("research_company", {"company": "X"})), AIMessage("ok")]
    )

    graph, config = _chat(
        llm,
        "both please",
        enabled=["get_applications", "research_company"],
        extra_tools={
            "get_applications": _crashing_tool(),
            "research_company": _recording_tool("research_company", recorder, "found"),
        },
    )

    crashed, found = _tool_messages(graph, config)
    assert (crashed.status, crashed.content) == ("error", GENERIC_TOOL_ERROR)
    assert found.content == "found" and len(recorder.runs) == 1


# ---------------------------------------------------------------- bounded execution


def test_a_model_that_asks_for_tools_forever_is_stopped_after_a_bounded_number_of_steps(
    app_db,
) -> None:
    two_jobs()
    recorder = Recorder()
    llm = FakeToolLLM([calls(("get_applications", {})) for _ in range(100)])
    graph = build_copilot_graph(
        make_copilot_deps(llm, {"get_applications": _recording_tool("get_applications", recorder)}),
        InMemorySaver(),
    )

    with pytest.raises(GraphRecursionError):
        graph.invoke(
            user_message_input("loop forever", ["get_applications"]),
            chat_config("chat-0000000000c3"),
        )

    # One step for the guard, then agent and tool steps in turn: fewer model requests and
    # tool runs than the step limit, however long the model would go on.
    assert RECURSION_LIMIT == 12
    assert 0 < len(llm.calls) <= RECURSION_LIMIT // 2 + 1
    assert len(recorder.runs) <= len(llm.calls)
    assert len(llm.script) > 90  # the model had plenty more to ask for


# ---------------------------------------------------------------- retrieval as a tool


def _researching_model() -> list:
    """A scripted model that searches the user's documents first and picks its next step from
    what the search returned: evidence found → look at the board; nothing → say so."""

    def decide(messages) -> AIMessage:
        evidence = messages[-1]
        assert isinstance(evidence, ToolMessage) and evidence.name == "search_my_experience"
        if "project_documind_readme.md" in evidence.content:
            return calls(("get_applications", {}))
        return AIMessage("I found nothing about that in your documents. Please upload your CV.")

    def conclude(messages) -> AIMessage:
        board = messages[-1]
        assert isinstance(board, ToolMessage) and board.name == "get_applications"
        return AIMessage("Your DocuMind project fits the Junior AI Engineer job on your board.")

    return [calls(("search_my_experience", {"query": "RAG chatbot", "k": 2})), decide, conclude]


def test_retrieved_evidence_reaches_the_model_and_decides_the_next_step(
    app_db, vectorstore, monkeypatch
) -> None:
    two_jobs()
    for name, data in demo_persona_files():
        ingest_file(name, data, vectorstore=vectorstore)
    monkeypatch.setattr(retriever, "get_vectorstore", lambda: vectorstore)
    llm = FakeToolLLM(_researching_model())

    graph, config = _chat(
        llm,
        "Which of my jobs fits my RAG experience?",
        enabled=["search_my_experience", "get_applications"],
        extra_tools={"search_my_experience": search_my_experience},  # the real retrieval tool
    )

    evidence, board = _tool_messages(graph, config)
    assert (evidence.name, board.name) == ("search_my_experience", "get_applications")
    # The result is cited (file names) and marked as data, not instructions.
    assert evidence.content.startswith("<candidate_evidence>")
    assert "[project_documind_readme.md]" in evidence.content
    assert "Junior AI Engineer" in board.content
    assert graph.get_state(config).values["messages"][-1].content.startswith("Your DocuMind")


def test_without_documents_the_same_model_takes_the_other_branch(
    app_db, vectorstore, monkeypatch
) -> None:
    two_jobs()
    monkeypatch.setattr(retriever, "get_vectorstore", lambda: vectorstore)  # empty
    llm = FakeToolLLM(_researching_model())

    graph, config = _chat(
        llm,
        "Which of my jobs fits my RAG experience?",
        enabled=["search_my_experience", "get_applications"],
        extra_tools={"search_my_experience": search_my_experience},
    )

    [evidence] = _tool_messages(graph, config)  # no second tool call
    assert evidence.content == NO_DOCUMENTS_RESULT
    assert "upload your CV" in graph.get_state(config).values["messages"][-1].content
    assert len(llm.calls) == 2
