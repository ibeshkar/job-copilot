# What: the copilot chat for the web API: create a thread for the signed-in user, read a
#       thread (messages, the pending approval, whether a broken-off answer can continue),
#       and run one chat turn as a background action: a message, the answer to an approval,
#       or a retry.
# Why: the Streamlit page consumed the chat as a stream of events inside one browser
#      session. The web API runs a turn as a run the browser polls, so a refresh finds the
#      turn that is still working. An approval is answered by its id only: the server looks
#      up what is waiting (for a download, the exact URL) and refuses the answer if that is
#      no longer what the user was shown. The client never names a URL or a tool.
#      The chat graph is only reached through app/services/copilot.py, which owns thread
#      ownership and URL-fetch authorisation.
# Used by: app/api/routers/chat.py, tests.

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from app.db import repo
from app.db.models import ChatThread
from app.identity import current_user_id
from app.services import copilot, server_status
from app.services.applications import ProgressFn
from app.services.conflicts import (
    ApprovalChangedError,
    BusyError,
    ConflictError,
    NotWaitingError,
    error_for_message,
)
from app.services.copilot import ChatEvent, PendingAction, ThreadInfo
from app.services.workspace import require_ai
from app.utils.errors import InvalidInputError, NotFoundError
from app.validation.models import ChatInput, check_input

APPROVAL_PENDING_MESSAGE = copilot.PENDING_MESSAGE
NOTHING_TO_RETRY_MESSAGE = "There is nothing to retry."


class ApprovalPendingError(ConflictError):
    """A message was sent while an approval card is open."""

    user_message = APPROVAL_PENDING_MESSAGE
    code = "approval_pending"


def chat_subject(thread_id: str) -> str:
    """The run subject of a chat thread (one turn at a time)."""
    return f"chat:{thread_id}"


# ---------------------------------------------------------------- threads


def create_thread() -> ThreadInfo:
    """Create an empty chat owned by the current user."""
    row = ChatThread(id=copilot.new_thread_id(), user_id=current_user_id())
    with repo.session_scope() as session:
        session.add(row)
    return ThreadInfo(row.id, "New chat", row.updated_at)


def require_thread(thread_id: str) -> None:
    """Make sure `thread_id` is a chat of the current user.

    The API only works on threads that exist: one the user created here, or (for the owner
    of the pre-accounts data) a chat saved before accounts existed, which the chat service
    hands over to them on first use. An id nobody has used is "not found" too.

    Raises:
        NotFoundError: not the current user's chat. The same answer for "someone else's"
            and "does not exist", so ids can't be probed.
    """
    copilot.pending_approval(thread_id)  # the chat service's own ownership check
    with repo.session_scope() as session:
        row = session.get(ChatThread, thread_id)
        owned = row is not None and row.user_id == current_user_id()
    if not owned:
        raise NotFoundError(f"Chat {thread_id} not found")


def thread_info(thread_id: str) -> ThreadInfo:
    """One of the current user's chats (id, title, last used)."""
    require_thread(thread_id)
    for info in copilot.list_threads():
        if info.id == thread_id:
            return info
    raise NotFoundError(f"Chat {thread_id} not found")


def delete_thread(thread_id: str) -> None:
    """Delete one of the current user's chats with its messages and the user's ratings."""
    from app.services import chat_feedback  # it reads threads through this module

    require_thread(thread_id)
    copilot.delete_thread(thread_id)
    chat_feedback.delete_for_thread(thread_id)


# ---------------------------------------------------------------- approvals


@dataclass
class PendingApproval:
    """What the copilot wants to do and is waiting for the user's decision on.

    `approval_id` identifies exactly this set of actions in this thread. For a download
    (`kind == "url_fetch"`) each action's `url` is the exact address that would be opened.
    """

    approval_id: str
    actions: list[PendingAction] = field(default_factory=list)


def approval_id(thread_id: str, actions: Iterable[PendingAction]) -> str:
    """The id of one approval card: a fingerprint of the thread and of every waiting
    action (its id, tool and exact URL). Any change to what is waiting changes the id."""
    parts = sorted(f"{a.id}|{a.tool}|{a.kind}|{a.url}" for a in actions)
    digest = hashlib.sha256("\n".join([thread_id, *parts]).encode("utf-8")).hexdigest()
    return f"apr-{digest[:24]}"


def pending_approval(thread_id: str) -> PendingApproval | None:
    """The approval the thread is waiting for, or None.

    Raises:
        NotFoundError: not the current user's chat.
    """
    require_thread(thread_id)
    actions = copilot.pending_approval(thread_id)
    if not actions:
        return None
    return PendingApproval(approval_id(thread_id, actions), actions)


# ---------------------------------------------------------------- one turn (a run)


@dataclass
class TurnResult:
    """What one chat turn reports; stored as the run's result. The page reads the thread
    again for the messages; `awaiting_approval` says an approval card is now open."""

    thread_id: str
    reply: str = ""  # the copilot's answer text of this turn
    tools_used: list[str] = field(default_factory=list)  # labels, in order
    awaiting_approval: bool = False


_ERRORS = {
    copilot.BUSY_MESSAGE: BusyError,
    copilot.PENDING_MESSAGE: ApprovalPendingError,
    copilot.CHANGED_MESSAGE: ApprovalChangedError,
    copilot.NOT_WAITING_MESSAGE: NotWaitingError,
}


def _consume(thread_id: str, events: Iterator[ChatEvent], on_progress: ProgressFn) -> TurnResult:
    """Read a turn's events to the end: progress lines for tool use, the answer text.

    Raises:
        AppError: the turn ended with an error event (typed from its message).
    """
    result = TurnResult(thread_id)
    parts: list[str] = []
    for event in events:
        if event.kind == "token":
            parts.append(event.text)
        elif event.kind == "tool_call":
            result.tools_used.append(event.text)
            on_progress(f"Using {event.text}…")
        elif event.kind == "tool_result":
            on_progress(f"Used {copilot.label_for(event.tool)}")
        elif event.kind == "approval":
            result.awaiting_approval = True
            on_progress("Waiting for your approval")
        elif event.kind == "error":
            known = _ERRORS.get(event.text)
            if known is not None:
                raise known(event.text, user_message=event.text)
            raise error_for_message(event.text, code=event.code or None, retryable=event.retryable)
    result.reply = "".join(parts).strip()
    return result


def check_message(thread_id: str, text: str, tools: list[str] | None) -> tuple[str, list[str]]:
    """Validate a chat message before its turn starts.

    Returns:
        (the cleaned text, the tool switches for this turn: the request's, or the user's
        saved ones).

    Raises:
        NotFoundError: not the current user's chat.
        ApprovalPendingError: an approval card is open; answer it first.
        InvalidInputError: the message is empty or too long, or `tools` names an unknown tool.
    """
    require_thread(thread_id)
    require_ai()
    clean, errors = check_input(ChatInput, {"text": text})
    if clean is None:
        raise InvalidInputError(errors)
    if tools is not None:
        unknown = sorted(set(tools) - set(server_status.TOOL_REGISTRY))
        if unknown:
            raise InvalidInputError({"tools": f"Unknown tool: {', '.join(unknown)}."})
    if copilot.pending_approval(thread_id):
        raise ApprovalPendingError("Approval pending")
    toggles = server_status.enabled_chat_tools() if tools is None else list(tools)
    return clean.text, toggles


def run_message(
    thread_id: str, text: str, toggles: list[str], on_progress: ProgressFn
) -> TurnResult:
    """Send the user's message and run the copilot until it answers or asks for approval."""
    on_progress("Thinking…")
    return _consume(thread_id, copilot.send_message(thread_id, text, toggles), on_progress)


def check_approval(thread_id: str, shown_approval_id: str) -> list[str]:
    """Check that the approval the user answered is the one that is waiting.

    Returns:
        The ids of the waiting actions (what the decision covers).

    Raises:
        NotFoundError: not the current user's chat.
        NotWaitingError: nothing is waiting for approval.
        ApprovalChangedError: something else is waiting than what the user was shown.
    """
    pending = pending_approval(thread_id)
    require_ai()
    if pending is None:
        raise NotWaitingError("No approval pending", user_message=copilot.NOT_WAITING_MESSAGE)
    if shown_approval_id != pending.approval_id:
        raise ApprovalChangedError("Another approval is pending")
    return [action.id for action in pending.actions]


def run_approval(
    thread_id: str, approved: bool, action_ids: list[str], on_progress: ProgressFn
) -> TurnResult:
    """Resume the thread with the user's decision on exactly `action_ids`. If something
    else is waiting by now, the chat service refuses and nothing runs."""
    on_progress("Carrying out what you approved…" if approved else "Noting your decision…")
    events = copilot.answer_approval(thread_id, approved, action_ids)
    return _consume(thread_id, events, on_progress)


def can_retry(thread_id: str) -> bool:
    """True if the thread's last answer broke off and can continue."""
    require_thread(thread_id)
    return copilot.can_retry(thread_id)


def check_retry(thread_id: str) -> None:
    """Raises NotWaitingError unless the last answer broke off."""
    retryable = can_retry(thread_id)
    require_ai()
    if not retryable:
        raise NotWaitingError("Nothing to retry", user_message=NOTHING_TO_RETRY_MESSAGE)


def run_retry(thread_id: str, on_progress: ProgressFn) -> TurnResult:
    """Continue a broken-off answer from its last saved step (no duplicate user message)."""
    on_progress("Continuing…")
    return _consume(thread_id, copilot.retry(thread_id), on_progress)
