# What: everything the Copilot chat page does: send a message and stream the answer as events
#       (text tokens, tool calls, tool results, approval requests, errors), resume after an
#       approval, retry an answer that broke off, and rebuild the chat history from the
#       checkpointer. Each answer's tokens are logged as the "chat" action. It also owns the
#       chat threads: every thread belongs to one user (`ChatThread` table), and every
#       function here refuses a thread of someone else.
# Why: the page only draws; this layer runs the copilot graph, turns its stream into simple
#      events, and converts every failure into a friendly message (§10). It is also the
#      trusted boundary of the chat: what the user typed enters the graph here
#      (`user_message_input`), and the user's answer to an approval card enters here.
# Used by: app/api/routers/chat.py,
#          tests/test_copilot_service.py.

import re
import threading
import uuid
from collections.abc import Iterable, Iterator
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.agent.budget import workflow_budget
from app.agent.copilot_graph import (
    PROVENANCE_KEY,
    chat_config,
    get_copilot_graph,
    user_message_input,
)
from app.config import get_settings
from app.db import repo
from app.db.models import ChatThread, utc_now
from app.identity import LOCAL_USER, current_user_id
from app.prompts.trust import display_text
from app.services.observability import track_run
from app.tools.cards import CompanyCard, SalaryCard, parse_card
from app.tools.registry import TOOL_LABELS, enabled_tool_names
from app.utils.errors import AppError, ConfigError, NotFoundError, friendly_message
from app.utils.logging import get_logger, log_exception
from app.validation.validators import clean_line, clean_multiline

logger = get_logger(__name__)

STARTER_PROMPTS = [
    "What should I apply to next?",
    "Which of my skills come up most in job postings?",
    "Summarise my applications this week",
]
RESULT_PREVIEW_CHARS = 1_500
RECURSION_MESSAGE = (
    "I stopped because this needed too many steps. Please ask a narrower question, or split "
    "it into two."
)
NOT_WAITING_MESSAGE = "There is no action waiting for your approval."
CHANGED_MESSAGE = (
    "The request waiting for your approval has changed. Please look at it again before you decide."
)
BUSY_MESSAGE = "I'm still working on your previous message. Please wait for it to finish."
PENDING_MESSAGE = "Please approve or decline the request above before you send a new message."
THREAD_ID_RE = re.compile(r"chat-[0-9a-f]{12}")
TITLE_MAX_CHARS = 60


@dataclass
class ChatEvent:
    """One thing that happened while the copilot worked, for the page to draw live.

    `text` by kind: "token" a piece of the answer; "tool_call" the tool's friendly label;
    "tool_result" the result as plain text for a person (untrusted: render as text, never
    as HTML or Markdown); "approval" empty (read `pending_approval`); "error" a friendly
    message.
    """

    kind: Literal["token", "tool_call", "tool_result", "approval", "error"]
    text: str = ""
    tool: str = ""  # the tool name, for tool_call / tool_result
    # For "error": the typed error's `code` and `retryable` when one caused it, so the API
    # reports e.g. "budget_exceeded" instead of guessing from the text.
    code: str = ""
    retryable: bool | None = None


@dataclass
class ToolUse:
    """One tool call in the history, shown as a "🔧 Used: …" expander."""

    name: str
    label: str
    args: dict
    result: str = ""
    card: SalaryCard | CompanyCard | None = None  # the tool's structured output, if it has one


@dataclass
class ChatTurn:
    """One message bubble: the user's message, or the copilot's answer with its tool uses.

    `id` is the id of the checkpointed message the bubble starts with (the user's message, or
    the answer's first model message), so it stays the same however the thread grows. A
    retry that continues an answer adds messages to the same bubble and keeps its id.
    `provenance` is what produced the answer's last model message (None if not recorded).
    """

    role: Literal["user", "assistant"]
    text: str = ""
    tools: list[ToolUse] = field(default_factory=list)
    id: str = ""
    provenance: dict | None = None


@dataclass
class PendingAction:
    """An action waiting for the user's approval.

    `kind` says what the card must show: "tracker_update" (a change to the board, described
    by `summary`) or "url_fetch" (a download the user did not ask for with a pasted link:
    show `url`, the exact address that would be opened, as plain text). `id` identifies the
    action; pass the ids of the shown actions back to `answer_approval`.
    """

    tool: str
    summary: str
    args: dict
    kind: Literal["tracker_update", "url_fetch"] = "tracker_update"
    url: str = ""
    id: str = ""


@dataclass
class ThreadInfo:
    """One chat of the current user, for a chat list."""

    id: str
    title: str  # the start of the first message
    updated_at: datetime


def get_graph() -> CompiledStateGraph:
    """The compiled chat graph. Tests replace this function."""
    return get_copilot_graph()


def new_thread_id() -> str:
    """A fresh chat thread id, e.g. "chat-3f9c2a1b7d04".

    The id is only a name until the first message: `send_message` registers the thread for
    the user who sends it.
    """
    return f"chat-{uuid.uuid4().hex[:12]}"


def label_for(tool: str) -> str:
    """The friendly name of a tool, e.g. "🏢 Research companies"."""
    return TOOL_LABELS.get(tool, tool)


# ---------------------------------------------------------------- thread ownership

# The chat's messages live in the checkpointer under the thread id; who owns the thread lives
# in the `ChatThread` table. A thread id comes from the client, so every public function
# below first calls `_require_thread`. The shared checkpointer refuses foreign threads a
# second time (app/agent/checkpoint.py → `deny_foreign_threads`).


def _first_user_text(messages: list) -> str:
    first = next((m for m in messages if isinstance(m, HumanMessage)), None)
    return str(first.content) if first is not None else ""


def _title(text: str) -> str:
    """A chat's title: the start of its first message, on one line."""
    line = clean_line(text)
    return line if len(line) <= TITLE_MAX_CHARS else line[: TITLE_MAX_CHARS - 1].rstrip() + "…"


def _register(thread_id: str, user_id: int, title: str = "", updated_at=None) -> None:
    """Record `user_id` as the thread's owner, unless someone already is.

    Raises:
        NotFoundError: another user registered the same id first.
    """
    try:
        with repo.session_scope() as session:
            row = session.get(ChatThread, thread_id)
            if row is None:
                row = ChatThread(id=thread_id, user_id=user_id, title=_title(title))
                if updated_at is not None:
                    row.updated_at = updated_at
                session.add(row)
            owner = row.user_id
    except IntegrityError:
        # Someone registered the same id between our look-up and our insert: ask again.
        with repo.session_scope() as session:
            row = session.get(ChatThread, thread_id)
            owner = row.user_id if row is not None else None
    if owner != user_id:
        raise NotFoundError(f"Chat {thread_id} not found")


def _require_thread(thread_id: str, *, register: bool = False) -> None:
    """Make sure `thread_id` names a chat the current user may use.

    - A thread with an owner: only that owner.
    - A thread with saved messages but no owner is from before accounts existed. It belongs
      to the local user, who adopts it here; nobody else can open it.
    - An id nobody has used yet: allowed (there is nothing to read). With `register=True`
      (the first message) the current user becomes its owner.

    Raises:
        NotFoundError: not a chat thread id, or the chat belongs to someone else. The answer
            is the same in both cases, so ids of other users' chats can't be probed.
    """
    if not isinstance(thread_id, str) or THREAD_ID_RE.fullmatch(thread_id) is None:
        # Also keeps job-… and interview-… threads of the shared checkpoint file out of reach.
        raise NotFoundError("Not a chat thread id")
    user_id = current_user_id()
    with repo.session_scope() as session:
        row = session.get(ChatThread, thread_id)
        owner = row.user_id if row is not None else None
    if owner is not None:
        if owner != user_id:
            raise NotFoundError(f"Chat {thread_id} not found")
        return
    state = get_graph().get_state(chat_config(thread_id))
    legacy = state.created_at is not None
    if legacy and user_id != LOCAL_USER.id:
        raise NotFoundError(f"Chat {thread_id} not found")
    if legacy:
        _register(thread_id, user_id, _first_user_text(state.values.get("messages", [])))
    elif register:
        _register(thread_id, user_id)


def _touch(thread_id: str, first_message: str = "") -> None:
    """Note that the chat was used now; the first message becomes its title."""
    with repo.session_scope() as session:
        row = session.get(ChatThread, thread_id)
        if row is None:
            return
        row.updated_at = utc_now()
        if not row.title and first_message:
            row.title = _title(first_message)
        session.add(row)


def _adopt_legacy_threads() -> None:
    """Give the local user the chats saved before accounts existed (no owner row yet)."""
    checkpointer = get_graph().checkpointer
    if not hasattr(checkpointer, "thread_ids"):
        return
    saved = [t for t in checkpointer.thread_ids("chat-") if THREAD_ID_RE.fullmatch(t)]
    with repo.session_scope() as session:
        known = set(session.exec(select(ChatThread.id)).all())
    for thread_id in saved:
        if thread_id in known:
            continue
        state = get_graph().get_state(chat_config(thread_id))
        try:
            last_used = datetime.fromisoformat(state.created_at) if state.created_at else None
        except ValueError:
            last_used = None
        title = _first_user_text(state.values.get("messages", []))
        _register(thread_id, LOCAL_USER.id, title, last_used)


def list_threads() -> list[ThreadInfo]:
    """The current user's chats, most recently used first (for a chat list).

    Returns:
        One ThreadInfo per chat: its id, a title (the start of its first message, at most
        TITLE_MAX_CHARS characters) and when it was last used.
    """
    user_id = current_user_id()
    if user_id == LOCAL_USER.id:
        _adopt_legacy_threads()
    with repo.session_scope() as session:
        rows = session.exec(
            select(ChatThread)
            .where(ChatThread.user_id == user_id)
            .order_by(ChatThread.updated_at.desc())  # type: ignore[attr-defined]
        ).all()
    return [ThreadInfo(row.id, row.title or "New chat", row.updated_at) for row in rows]


def delete_thread(thread_id: str) -> None:
    """Delete one of the current user's chats: its messages and its owner record.

    Raises:
        NotFoundError: the chat belongs to someone else.
    """
    _require_thread(thread_id)
    checkpointer = get_graph().checkpointer
    if checkpointer is not None:
        checkpointer.delete_thread(thread_id)
    with repo.session_scope() as session:
        row = session.get(ChatThread, thread_id)
        if row is not None:
            session.delete(row)


# ---------------------------------------------------------------- running


def _for_display(message: ToolMessage) -> str:
    """A tool result as a person should read it.

    The saved message is what the model sees: untrusted text inside the app's block tags,
    with `&`, `<` and `>` entity-encoded (app/prompts/trust.py). The page and the API get
    the same text without the tags and decoded ("R&D", not "R&amp;D"). The message in the
    conversation is not changed; clients must render the result as plain text.
    """
    return display_text(str(message.content))


def _events(payload: object, thread_id: str) -> Iterator[ChatEvent]:
    """Run the graph and translate its stream into ChatEvents.

    Two stream modes at once: "messages" gives the LLM's answer token by token, "updates"
    gives each finished node (tool calls, tool results, the approval pause).
    """
    streamed_text = False  # did the current answer arrive as tokens already?
    stream = get_graph().stream(
        payload, chat_config(thread_id), stream_mode=["messages", "updates"]
    )
    for mode, data in stream:
        if mode == "messages":
            chunk, meta = data
            if (
                isinstance(chunk, AIMessageChunk)
                and meta.get("langgraph_node") == "agent"
                and isinstance(chunk.content, str)
                and chunk.content
            ):
                streamed_text = True
                yield ChatEvent("token", chunk.content)
            continue

        for node, update in data.items():
            if node == "__interrupt__":
                yield ChatEvent("approval")
                continue
            messages = (update or {}).get("messages", [])
            for message in messages:
                if isinstance(message, AIMessage):
                    # A model that doesn't stream (or the guard's own answer) sends its text
                    # only here; send it once.
                    if message.content and not streamed_text:
                        yield ChatEvent("token", str(message.content))
                    for call in message.tool_calls:
                        yield ChatEvent("tool_call", label_for(call["name"]), call["name"])
                    streamed_text = False
                elif isinstance(message, ToolMessage):
                    yield ChatEvent("tool_result", _for_display(message), message.name or "")


def _safely(events: Iterable[ChatEvent], thread_id: str) -> Iterator[ChatEvent]:
    """Pass events through; turn any failure into one friendly "error" event.

    Also counts the tokens of the whole answer as the "chat" action (§11) and runs it under
    the "chat" budget (app/agent/budget.py): model calls, tokens, cost and time of ONE
    answer are limited, the calls a tool makes included. When a limit is reached the run
    stops before the next model request with one "error" event that names the limit. Every
    finished step is in the checkpoint (each tool call has its result), so the thread stays
    usable: `retry` continues from there under a new budget, or the user sends a new message.
    """
    try:
        with track_run("chat", thread_id=thread_id), workflow_budget("chat"):
            yield from events
    except GraphRecursionError:
        log_exception(logger, "Chat hit the recursion limit", thread_id=thread_id)
        yield ChatEvent("error", RECURSION_MESSAGE)
    except Exception as exc:
        log_exception(logger, "Chat failed", thread_id=thread_id)
        typed = exc if isinstance(exc, AppError) else None
        yield ChatEvent(
            "error",
            friendly_message(exc),
            code=typed.code if typed else "",
            retryable=typed.retryable if typed else None,
        )


def _in_callers_context(events: Iterator[ChatEvent]) -> Iterator[ChatEvent]:
    """Run every step of `events` as the user (and settings) of the code that asked for it.

    The functions below return lazy streams. A web server reads such a stream later, often
    from worker threads that don't carry the request's context. The graph's authorisation
    reads the current user at run time, so each step is executed inside a copy of the
    context taken here, at call time. Whoever consumes the stream, it acts as the caller.
    """
    context = copy_context()
    done = object()

    def steps() -> Iterator[ChatEvent]:
        try:
            while (event := context.run(next, events, done)) is not done:
                yield event  # type: ignore[misc]
        finally:
            context.run(events.close)  # a stream abandoned half-way still frees its thread

    return steps()


_busy_lock = threading.Lock()
_busy: set[str] = set()  # chat threads with a run in progress in this process


def _run(payload: object, thread_id: str) -> Iterator[ChatEvent]:
    """Run the graph for one thread, one run at a time.

    Two runs on the same thread would interleave their saved steps (for example a second
    user message between a tool call and its result), which breaks the conversation. A
    second request for a busy thread gets a friendly error instead.
    """
    with _busy_lock:
        busy = thread_id in _busy
        if not busy:
            _busy.add(thread_id)
    if busy:
        yield ChatEvent("error", BUSY_MESSAGE)
        return
    try:
        yield from _safely(_events(payload, thread_id), thread_id)
    finally:
        with _busy_lock:
            _busy.discard(thread_id)


def send_message(thread_id: str, text: str, toggles: Iterable[str]) -> Iterator[ChatEvent]:
    """Send the user's message and stream the copilot's work as events.

    Args:
        thread_id: the chat thread, from `new_thread_id()`. The first message makes the
            current user its owner.
        text: what the user typed. Complete links in it are the only links the copilot may
            open in this turn without asking (see `user_message_input`).
        toggles: the tool switches that are on (registry names).

    Returns:
        A lazy stream of events. It runs as the user who called this function, whoever
        reads it. While an approval card is open the only event is an "error" with
        PENDING_MESSAGE (answer the card first); while another run of this thread is in
        progress it is an "error" with BUSY_MESSAGE.

    Raises:
        NotFoundError: the thread belongs to another user (raised by this call, before any
            event is produced).
    """
    has_key = get_settings().ai_available
    _require_thread(thread_id, register=has_key)
    return _in_callers_context(_send(thread_id, text, list(toggles), has_key))


def _send(thread_id: str, text: str, toggles: list[str], has_key: bool) -> Iterator[ChatEvent]:
    if not has_key:
        yield ChatEvent("error", ConfigError.user_message)
        return
    if _pending(thread_id):
        # A new message would leave the waiting tool call without a result (which the model
        # API rejects) and silently drop the request the user was asked about.
        yield ChatEvent("error", PENDING_MESSAGE)
        return
    # Control characters and stray whitespace go before the text is saved in the chat history;
    # the graph's guard node then checks length and injection (app/guards/input_guard.py).
    clean = clean_multiline(text)
    _touch(thread_id, clean)
    yield from _run(user_message_input(clean, enabled_tool_names(toggles)), thread_id)


def answer_approval(
    thread_id: str, approved: bool, action_ids: Iterable[str] | None = None
) -> Iterator[ChatEvent]:
    """Resume after the approval card: run the waiting actions, or tell the agent they were
    declined.

    Args:
        approved: the user's decision for everything on the card.
        action_ids: the `PendingAction.id`s the user was shown. If given and different from
            what is waiting now, nothing is approved and the user is asked to look again.
            An approval covers exactly the waiting actions (for a download: that exact URL),
            for this user and this thread, once.

    Raises:
        NotFoundError: the thread belongs to another user.
    """
    _require_thread(thread_id)
    ids = None if action_ids is None else list(action_ids)
    return _in_callers_context(_answer(thread_id, approved, ids))


def _answer(thread_id: str, approved: bool, action_ids: list[str] | None) -> Iterator[ChatEvent]:
    waiting = [action.id for action in _pending(thread_id)]
    if not waiting:
        yield ChatEvent("error", NOT_WAITING_MESSAGE)
        return
    if action_ids is not None and set(action_ids) != set(waiting):
        yield ChatEvent("error", CHANGED_MESSAGE)
        return
    _touch(thread_id)
    yield from _run(Command(resume={"approved": approved, "action_ids": waiting}), thread_id)


def can_retry(thread_id: str) -> bool:
    """True if the last answer broke off (e.g. no internet) and can continue where it stopped.

    Raises:
        NotFoundError: the thread belongs to another user.
    """
    _require_thread(thread_id)
    return _can_retry(thread_id)


def _can_retry(thread_id: str) -> bool:
    state = get_graph().get_state(chat_config(thread_id))
    waiting_for_user = any(task.interrupts for task in state.tasks)
    return bool(state.next) and not waiting_for_user


def retry(thread_id: str) -> Iterator[ChatEvent]:
    """Continue a broken-off answer from the last saved step (no duplicate user message).

    Raises:
        NotFoundError: the thread belongs to another user.
    """
    _require_thread(thread_id)
    return _in_callers_context(_retry(thread_id))


def _retry(thread_id: str) -> Iterator[ChatEvent]:
    if not get_settings().ai_available:
        yield ChatEvent("error", ConfigError.user_message)
        return
    if not _can_retry(thread_id):
        yield ChatEvent("error", "There is nothing to retry.")
        return
    # `None` as input means: run the steps that are still pending in the checkpoint.
    yield from _run(None, thread_id)


# ---------------------------------------------------------------- reading the thread


def get_history(thread_id: str) -> list[ChatTurn]:
    """The conversation as message bubbles, rebuilt from the checkpointer on every request.

    Raises:
        NotFoundError: the thread belongs to another user.
    """
    _require_thread(thread_id)
    messages = get_graph().get_state(chat_config(thread_id)).values.get("messages", [])
    turns: list[ChatTurn] = []
    uses: dict[str, ToolUse] = {}
    for message in messages:
        if isinstance(message, HumanMessage):
            turns.append(ChatTurn("user", str(message.content), id=message.id or ""))
            continue
        if not turns or turns[-1].role != "assistant":
            turns.append(ChatTurn("assistant", id=message.id or ""))
        turn = turns[-1]
        if isinstance(message, AIMessage):
            if message.content:
                turn.text = f"{turn.text}\n\n{message.content}".strip()
            provenance = (message.response_metadata or {}).get(PROVENANCE_KEY)
            if isinstance(provenance, dict):
                turn.provenance = provenance
            for call in message.tool_calls:
                use = ToolUse(call["name"], label_for(call["name"]), call["args"])
                uses[call["id"]] = use
                turn.tools.append(use)
        elif isinstance(message, ToolMessage) and message.tool_call_id in uses:
            use = uses[message.tool_call_id]
            use.result = _for_display(message)[:RESULT_PREVIEW_CHARS]
            use.card = parse_card(use.name, message.artifact)
    return turns


def pending_approval(thread_id: str) -> list[PendingAction]:
    """The actions waiting for the user's OK (empty if nothing is waiting).

    Raises:
        NotFoundError: the thread belongs to another user.
    """
    _require_thread(thread_id)
    return _pending(thread_id)


def _pending(thread_id: str) -> list[PendingAction]:
    state = get_graph().get_state(chat_config(thread_id))
    actions = []
    for task in state.tasks:
        for item in task.interrupts:
            value = item.value if isinstance(item.value, dict) else {}
            if value.get("type") == "tool_approval":
                actions += [
                    PendingAction(
                        tool=a["tool"],
                        summary=a["summary"],
                        args=a["args"],
                        kind=a.get("kind") or "tracker_update",
                        url=a.get("url") or "",
                        id=a.get("id") or "",
                    )
                    for a in value["actions"]
                ]
    return actions
