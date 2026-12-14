# What: the copilot chat agent (docs/ARCHITECTURE.md §3.2), a custom ReAct graph:
#       input_guard (Python rules + LLM topic classifier) → agent (LLM + enabled tools) ⇄ tools,
#       with an `approve` pause before any tool call that writes data (update_tracker) or
#       downloads a URL the user did not paste themselves (fetch_job_posting).
# Why: chat questions are open-ended, so here the LLM decides which tools to call and in which
#      order (ReAct: reason → act → observe → repeat). The graph is written by hand instead of
#      using the prebuilt agent, so the loop, the dynamic tool binding and the approval step are
#      visible and testable.
#      The model only *proposes* tool calls. Whether a call runs is decided by `check_call`
#      and `run_tools`, plain Python on trusted state (the URLs the user typed in this turn,
#      and approval records written after the user said yes). A posting, a web page or the
#      model itself cannot grant an approval or change which URL is downloaded
#      (docs/SECURITY.md, app/guards/url_authorization.py).
# Used by: app/services/copilot.py, tests/test_copilot_graph.py.

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from functools import lru_cache, partial
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_config
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from app.agent.llm import invoke_chat, invoke_structured
from app.agent.prompts import copilot_system_message, topic_guard_messages
from app.agent.state import TopicCheck
from app.guards.input_guard import TOO_LONG_CHAT, check_chat_message
from app.guards.url_authorization import (
    INVALID_URL_MESSAGE,
    PRIVATE_QUERY_MESSAGE,
    PRIVATE_URL_MESSAGE,
    approval_record,
    canonical_url,
    extract_urls,
    fetch_grant,
    identity_of,
    is_approved,
    is_user_supplied,
    private_context_in_query,
    private_context_in_url,
)
from app.guards.url_guard import url_label
from app.identity import current_user_id
from app.memory.store import Preferences, Profile
from app.prompts.provenance import current_provenance
from app.tools.job_posting import FETCH_TOOL_NAME, posting_url
from app.utils.errors import (
    AppError,
    LLMRefusalError,
    OutputTruncatedError,
    StructuredOutputError,
)
from app.utils.logging import get_logger

logger = get_logger(__name__)

MAX_HISTORY_MESSAGES = 30  # older turns are not sent to the model (cost)
RECURSION_LIMIT = 12  # max graph steps per message: stops runaway tool loops (§6.2)
TOO_LONG_MESSAGE = TOO_LONG_CHAT
OFF_TOPIC_MESSAGE = (
    "I can only help with your job search: your applications, companies, job ads, interviews "
    "and your own experience. What would you like to know about those?"
)
# The topic check gave no usable verdict (malformed after the repair, refused, cut off). The
# message is NOT passed on unchecked: the user sees this and sends it again (docs/SECURITY.md).
GUARD_UNAVAILABLE_MESSAGE = (
    "I couldn't check this message just now, so I haven't answered it. Please send it again."
)
DECLINED_MESSAGE = "The user declined this action. Don't try it again unless they ask."
SKIPPED_MESSAGE = "Not run, because the user declined an action in the same step."
NOT_APPROVED_MESSAGE = (
    "This action needs the user's approval, and there is none for it. Nothing was done."
)
DEFAULT_QUERY_TOOLS = frozenset({"research_company", "search_jobs", "estimate_salary"})

ApprovalKind = Literal["tracker_update", "url_fetch"]


class CopilotState(TypedDict, total=False):
    """One chat thread. The checkpointer saves it, so the conversation survives a reload or restart.

    The last three keys are the turn's authorisation state. Only application code writes
    them (`user_message_input`, the `approve` step, the tool step); nothing the model or a
    tool returns can. Threads saved before these keys existed simply don't have them, which
    reads as "nothing is authorised".
    """

    # `add_messages` appends new messages (and replaces ones with the same id).
    messages: Annotated[list[AnyMessage], add_messages]
    enabled_tools: list[str]  # tool names switched on in the sidebar for this message
    user_urls: list[str]  # the complete URLs in the user's latest message (canonical form)
    user_urls_message_id: str  # id of the user message they were taken from
    approvals: list[dict[str, Any]]  # what the user approved for the pending step (single use)


class ToolApprovalDecision(BaseModel):
    """The resume value of the approval pause.

    `action_ids` (optional) are the ids of the actions the user saw on the approval card. If
    given, they must be exactly the actions that are waiting, otherwise nothing is approved.
    """

    approved: bool
    action_ids: list[str] | None = None


@dataclass(frozen=True)
class CallCheck:
    """What the application decided about one tool call the model proposed."""

    verdict: Literal["run", "approval", "refuse"]
    kind: ApprovalKind | None = None  # which approval card to show
    url: str = ""  # the exact URL a fetch may download (canonical form)
    message: str = ""  # what the model is told when the call is refused


@dataclass
class CopilotDeps:
    """What the chat graph needs from the outside world (fakes in tests)."""

    llm: BaseChatModel | None
    tools: dict[str, BaseTool]  # every tool the copilot could use, by name
    approval_tools: frozenset[str]  # tools that need the user's OK first
    describe_action: Callable[[str, dict], str]  # plain-English summary for the approval card
    get_profile: Callable[[], Profile | None]
    get_preferences: Callable[[], Preferences]
    today: Callable[[], str] = lambda: date.today().isoformat()
    # Tools that download a URL (authorised per call) and tools whose text arguments leave
    # the app as a web search (checked for personal data). See app/tools/registry.py.
    url_fetch_tools: frozenset[str] = frozenset({FETCH_TOOL_NAME})
    query_tools: frozenset[str] = DEFAULT_QUERY_TOOLS


# ---------------------------------------------------------------- helpers


def _profile_block(profile: Profile | None) -> str:
    if profile is None:
        return "No profile saved yet."
    return (
        f"Name: {profile.name}. Target roles: {', '.join(profile.target_roles) or 'not set'}. "
        f"Seniority: {profile.seniority}. Locations: {', '.join(profile.locations) or 'not set'}. "
        f"Work authorisation: {profile.work_authorisation or 'not stated'}. "
        f"Languages: {', '.join(profile.languages) or 'not stated'}."
    )


def _enabled(state: CopilotState, deps: CopilotDeps) -> list[BaseTool]:
    return [deps.tools[n] for n in state.get("enabled_tools", []) if n in deps.tools]


def recent_messages(messages: list[AnyMessage], limit: int = MAX_HISTORY_MESSAGES) -> list:
    """The last `limit` messages, cut at a user message.

    Cutting anywhere else could separate a tool call from its result, which the API rejects.
    """
    if len(messages) <= limit:
        return messages
    for start in range(len(messages) - limit, len(messages)):
        if isinstance(messages[start], HumanMessage):
            return messages[start:]
    return messages[-1:]


def _tool_error(exc: Exception) -> str:
    """What the model sees when a tool fails: our friendly message, never a stack trace."""
    if isinstance(exc, AppError):
        return f"Tool error: {exc.user_message}"
    return f"Tool error: {type(exc).__name__}. Tell the user the tool failed."


# ---------------------------------------------------------------- authorisation (no LLM)


def user_message_input(text: str, enabled_tools: Iterable[str]) -> dict:
    """The graph input for one message the user typed. This is the trusted boundary.

    The complete URLs in the text are extracted here, by the application, and stored next to
    the message with its id. Later in the turn a fetch is compared with this list, never with
    the message text and never with anything the model or a tool wrote. Approvals of an
    earlier turn are dropped.

    Example: user_message_input("Is https://jobs.example.com/1 for me?", ["fetch_job_posting"])
    """
    message = HumanMessage(text, id=f"user-{uuid.uuid4().hex}")
    return {
        "messages": [message],
        "enabled_tools": list(enabled_tools),
        "user_urls": extract_urls(text),
        "user_urls_message_id": message.id,
        "approvals": [],
    }


def _user_urls(state: CopilotState) -> list[str]:
    """The URLs the user typed in this turn; none if the list belongs to an older message."""
    latest = next((m for m in reversed(state["messages"]) if isinstance(m, HumanMessage)), None)
    if latest is None or not latest.id or latest.id != state.get("user_urls_message_id"):
        return []
    return list(state.get("user_urls") or [])


def check_call(call: dict, state: CopilotState, deps: CopilotDeps) -> CallCheck:
    """Decide what happens to one proposed tool call: run it, ask the user, or refuse it.

    - A tool that is switched off: "run" (the tool step answers "not a valid tool").
    - fetch_job_posting with pasted text: run (no network call is made for text).
    - fetch_job_posting with a URL: run only if it is exactly a URL from the user's latest
      message. Any other URL is refused outright if it carries personal data or free text,
      and otherwise needs the user's approval for that exact URL.
    - A web search (company, salary, job search): refused if an argument carries personal
      data or a long passage.
    - A write tool (update_tracker): needs approval.
    """
    name, args = call["name"], call.get("args") or {}
    if name not in state.get("enabled_tools", []) or name not in deps.tools:
        return CallCheck("run")
    if name in deps.url_fetch_tools:
        raw = posting_url(args.get("url_or_text"))
        if raw is None:
            return CallCheck("run")
        url = canonical_url(raw)
        if url is None:
            return CallCheck("refuse", message=INVALID_URL_MESSAGE)
        if is_user_supplied(url, _user_urls(state)):
            return CallCheck("run", url=url)
        if private_context_in_url(url, identity_of(deps.get_profile())):
            return CallCheck("refuse", message=PRIVATE_URL_MESSAGE)
        return CallCheck("approval", kind="url_fetch", url=url)
    if name in deps.query_tools and private_context_in_query(args, identity_of(deps.get_profile())):
        return CallCheck("refuse", message=PRIVATE_QUERY_MESSAGE)
    if name in deps.approval_tools:
        return CallCheck("approval", kind="tracker_update")
    return CallCheck("run")


def _thread_id() -> str:
    """The chat thread the current step runs in (from the graph's own config)."""
    return str(get_config().get("configurable", {}).get("thread_id", ""))


def _action(call: dict, check: CallCheck, deps: CopilotDeps) -> dict:
    """One entry of the approval card. A URL fetch shows the exact URL that would be opened."""
    if check.kind == "url_fetch":
        summary = f"Open this link and read the job posting: {check.url}"
    else:
        summary = deps.describe_action(call["name"], call["args"])
    return {
        "id": call["id"],
        "tool": call["name"],
        "args": call["args"],
        "summary": summary,
        "kind": check.kind,
        "url": check.url,
    }


# ---------------------------------------------------------------- nodes


def _previous_reply(messages: list[AnyMessage]) -> str:
    """The copilot's last text answer before the new message (context for the classifier)."""
    for message in reversed(messages[:-1]):
        if isinstance(message, AIMessage) and isinstance(message.content, str) and message.content:
            return message.content
    return ""


PROVENANCE_KEY = "app_provenance"  # in an answer's response_metadata


def stamp_provenance(message: AIMessage) -> AIMessage:
    """Note on the answer what produced it: the model, provider, gateway, prompt release and
    the prompts rendered so far in this turn, and the run id. It is saved with the message in
    the checkpointer (never sent to a model), so a rating of the answer can name them later
    (app/services/chat_feedback.py). Outside a tracked run nothing is added."""
    provenance = current_provenance()
    if provenance is not None:
        message.response_metadata = {
            **(message.response_metadata or {}),
            PROVENANCE_KEY: {
                "model": provenance.model,
                "provider": provenance.provider,
                "gateway": provenance.gateway,
                "prompt_release": provenance.prompt_release,
                "prompt_versions": dict(provenance.prompt_versions),
                "run_id": provenance.run_id,
            },
        }
    return message


def input_guard(state: CopilotState, deps: CopilotDeps) -> dict:
    """Two layers before the agent sees a message (docs/SECURITY.md):

    1. Python rules (free): empty, too long, or an attempt to override the instructions.
    2. A cheap LLM classifier: is the message about the job search at all?

    A refused message gets a fixed answer, and the graph ends without calling the agent.

    The classifier fails CLOSED: if it gives no usable verdict (an answer that is still
    malformed after the repair, a refusal, a cut-off answer), the message does not reach
    the tool-using agent unchecked. The user gets GUARD_UNAVAILABLE_MESSAGE and can send
    the message again. Problems of the service itself (outage, rate limit, key, deadline,
    budget) are raised as before, so the chat shows their own message and offers Retry.
    """
    last = state["messages"][-1]
    text = last.content if isinstance(last.content, str) else str(last.content)
    check = check_chat_message(text)
    if not check.allowed:
        return {"messages": [AIMessage(check.reason)]}

    try:
        verdict = invoke_structured(
            deps.llm, TopicCheck, topic_guard_messages(text, _previous_reply(state["messages"]))
        )
    except (StructuredOutputError, LLMRefusalError, OutputTruncatedError) as exc:
        # The error type only: the message itself is the user's text and stays out of logs.
        logger.warning("Topic check gave no usable verdict (%s); not answered", type(exc).__name__)
        return {"messages": [stamp_provenance(AIMessage(GUARD_UNAVAILABLE_MESSAGE))]}
    if not verdict.on_topic:
        logger.info("Chat message refused as off-topic: %s", verdict.reason)
        return {"messages": [stamp_provenance(AIMessage(OFF_TOPIC_MESSAGE))]}
    return {}


def agent(state: CopilotState, deps: CopilotDeps) -> dict:
    """The "reason" step: the LLM answers, or asks for tools to be called.

    Tools are bound for every call from `enabled_tools`, so switching a toggle in the sidebar
    changes what the model can use on the very next message (dynamic tool binding).
    """
    tools = _enabled(state, deps)
    system = copilot_system_message(
        today=deps.today(),
        tone=deps.get_preferences().tone,
        tools=[t.name for t in tools],
        profile_block=_profile_block(deps.get_profile()),
    )
    llm = deps.llm.bind_tools(tools) if (tools and deps.llm is not None) else deps.llm
    response = invoke_chat(llm, [system, *recent_messages(state["messages"])])
    return {"messages": [stamp_provenance(response)]}


def approve(state: CopilotState, deps: CopilotDeps) -> Command:
    """Pause before a write tool or an unrequested download runs; continue with the user's
    yes or no.

    Resume with `Command(resume={"approved": True})` (optionally with `action_ids`, the ids
    the user saw). On "yes", one approval record per shown action is written into the graph
    state: the action, its arguments, the exact URL, the tool call, the user and the thread.
    The tool step runs a call only if such a record matches it. On "no", every tool call of
    that step gets a "declined" result, and the agent tells the user nothing was changed.

    Raises:
        pydantic.ValidationError: the resume value is not a valid ToolApprovalDecision.
    """
    calls = state["messages"][-1].tool_calls
    waiting = [(c, check) for c in calls if (check := check_call(c, state, deps)).kind]
    actions = [_action(c, check, deps) for c, check in waiting]
    decision = ToolApprovalDecision.model_validate(
        interrupt({"type": "tool_approval", "actions": actions})
    )
    seen_what_waits = decision.action_ids is None or set(decision.action_ids) == {
        a["id"] for a in actions
    }
    if decision.approved and seen_what_waits:
        thread_id, user_id = _thread_id(), current_user_id()
        records = [
            approval_record(
                action=c["name"],
                tool_call_id=c["id"],
                user_id=user_id,
                thread_id=thread_id,
                args=c["args"],
                url=check.url,
            )
            for c, check in waiting
        ]
        return Command(goto="tools", update={"approvals": records})
    asked = {c["id"] for c, _ in waiting}
    results = [
        ToolMessage(
            DECLINED_MESSAGE if c["id"] in asked else SKIPPED_MESSAGE,
            tool_call_id=c["id"],
            name=c["name"],
        )
        for c in calls
    ]
    return Command(goto="agent", update={"messages": results, "approvals": []})


def _refusal(call: dict, text: str) -> ToolMessage:
    return ToolMessage(text, tool_call_id=call["id"], name=call["name"], status="error")


def _run_call(
    call: dict, state: CopilotState, deps: CopilotDeps, thread_id: str, user_id: int
) -> ToolMessage:
    """Run one tool call if the application authorises it; otherwise answer with an error.

    This is the enforcement point: a call that is refused, or that needs an approval nobody
    gave, returns here and its tool is never invoked.
    """
    name = call["name"]
    enabled = {t.name: t for t in _enabled(state, deps)}
    tool = enabled.get(name)
    if tool is None:
        available = ", ".join(enabled)
        return _refusal(call, f"Error: {name} is not a valid tool, try one of [{available}].")
    check = check_call(call, state, deps)
    if check.verdict == "refuse":
        logger.warning("Refused %s call (personal data or invalid target)", name)
        return _refusal(call, f"Tool error: {check.message}")
    if check.verdict == "approval" and not is_approved(
        state.get("approvals") or [],
        action=name,
        tool_call_id=call["id"],
        user_id=user_id,
        thread_id=thread_id,
        args=call.get("args") or {},
        url=check.url,
    ):
        logger.warning("Refused %s call without a matching approval", name)
        return _refusal(call, f"Tool error: {NOT_APPROVED_MESSAGE}")
    request = {"name": name, "args": call.get("args") or {}, "id": call["id"], "type": "tool_call"}
    try:
        if check.url:
            logger.info("Fetching %s (%s)", url_label(check.url), check.verdict)
            # The tool can download this one URL and nothing else.
            with fetch_grant(check.url):
                return tool.invoke(request)
        return tool.invoke(request)
    except GraphBubbleUp:
        raise
    except Exception as exc:  # the model must get an answer for every call it made
        return _refusal(call, _tool_error(exc))


def run_tools(state: CopilotState, deps: CopilotDeps) -> dict:
    """The "act" step: run the authorised tool calls and add all results as ToolMessages.

    Only enabled tools can run. Each call is checked again here, in code, whatever route led
    to this step (see `_run_call`). Approvals are used up: the next step starts with none.
    """
    thread_id, user_id = _thread_id(), current_user_id()
    calls = state["messages"][-1].tool_calls
    results = [_run_call(call, state, deps, thread_id, user_id) for call in calls]
    return {"messages": results, "approvals": []}


# ---------------------------------------------------------------- edges and wiring


def _after_guard(state: CopilotState) -> str:
    # The guard answered by itself (e.g. off-topic): nothing for the agent to do.
    return END if isinstance(state["messages"][-1], AIMessage) else "agent"


def _after_agent(state: CopilotState, deps: CopilotDeps) -> str:
    calls = getattr(state["messages"][-1], "tool_calls", None)
    if not calls:
        return END  # a normal answer: the turn is over
    if any(check_call(c, state, deps).verdict == "approval" for c in calls):
        return "approve"
    return "tools"


def build_copilot_graph(
    deps: CopilotDeps, checkpointer: BaseCheckpointSaver | None
) -> CompiledStateGraph:
    """Build and compile the chat graph. Run it with `chat_config("chat-…")`."""
    graph = StateGraph(CopilotState)
    graph.add_node("input_guard", partial(input_guard, deps=deps))
    graph.add_node("agent", partial(agent, deps=deps))
    graph.add_node("approve", partial(approve, deps=deps), destinations=("tools", "agent"))
    graph.add_node("tools", partial(run_tools, deps=deps))

    graph.add_edge(START, "input_guard")
    graph.add_conditional_edges("input_guard", _after_guard, ["agent", END])
    graph.add_conditional_edges(
        "agent", partial(_after_agent, deps=deps), ["tools", "approve", END]
    )
    graph.add_edge("tools", "agent")  # observe the results, then reason again
    return graph.compile(checkpointer=checkpointer)


def default_copilot_deps() -> CopilotDeps:
    """The real services: OpenRouter LLM, the registry's tools, memory from the Store."""
    from app.agent.llm import get_llm
    from app.config import get_settings
    from app.memory.store import get_preferences, get_profile
    from app.tools.registry import ALL_TOOLS, APPROVAL_TOOLS, OUTBOUND_QUERY_TOOLS, URL_FETCH_TOOLS
    from app.tools.tracker import describe_update

    def describe(name: str, args: dict) -> str:
        try:
            if name == "update_tracker":
                return describe_update(**args)
        except (TypeError, ValueError):
            pass  # odd arguments from the model: show them raw, the tool will reject them
        return f"{name}({args})"

    return CopilotDeps(
        llm=get_llm() if get_settings().ai_available else None,
        tools=ALL_TOOLS,
        approval_tools=APPROVAL_TOOLS,
        describe_action=describe,
        get_profile=get_profile,
        get_preferences=get_preferences,
        url_fetch_tools=URL_FETCH_TOOLS,
        query_tools=OUTBOUND_QUERY_TOOLS,
    )


@lru_cache
def get_copilot_graph() -> CompiledStateGraph:
    """The app's chat graph. It saves threads in data/runtime/checkpoints.db through the one
    checkpointer all graphs of this process share (app/agent/checkpoint.py)."""
    from app.agent.checkpoint import get_checkpointer

    return build_copilot_graph(default_copilot_deps(), get_checkpointer())


def chat_config(thread_id: str) -> dict:
    """The config for one chat thread, e.g. `chat_config("chat-1a2b3c")`."""
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": RECURSION_LIMIT}
