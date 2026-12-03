# What: copilot chat endpoints: the user's threads (list, create, read, delete), send a
#       message, the pending approval and its answer, and retry of a broken-off answer.
# Why: a chat turn calls the model and may call tools, so it is a run (202 + RunOut); the
#      browser polls it and then reads the thread again. When the copilot wants to change the
#      board or open a link the user did not paste, the turn stops and the thread shows a
#      pending approval as typed data: the action, the exact URL, and an approval id. The
#      answer carries only that id and the decision. A thread id of another user (or one
#      that does not exist) answers 404. Tool results and web content are plain text.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's chat page.
#
# The result of a chat run: {"thread_id", "reply", "tools_used", "awaiting_approval"}.

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, JsonValue

from app import config as C
from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.services import chat_api, copilot, runs
from app.services.chat_api import chat_subject
from app.services.workspace_views import aware

router = APIRouter(prefix="/chat", tags=["chat"])


class ThreadSummary(BaseModel):
    id: str
    title: str  # the start of the first message, or "New chat"
    updated_at: datetime | None = None


class ToolUseOut(BaseModel):
    """One tool call of an answer. `result` is the tool's output as plain text (cut after
    1,500 characters); it may quote web pages or postings and must be rendered as text."""

    name: str
    label: str
    args: dict[str, JsonValue]
    result: str = ""


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str = ""
    tools: list[ToolUseOut] = Field(default_factory=list)


class PendingActionOut(BaseModel):
    """One action waiting for the user's decision.

    kind:
        tracker_update: a change to the board, described by `summary`.
        url_fetch: a download of `url`, the exact address that would be opened. Show it as
            plain text; it was proposed by the model, not typed by the user.
    """

    id: str
    kind: Literal["tracker_update", "url_fetch"]
    tool: str
    label: str
    summary: str
    url: str = ""
    args: dict[str, JsonValue] = Field(default_factory=dict)


class PendingApprovalOut(BaseModel):
    """The open approval card. Answer it with `approval_id` and a decision; the decision
    covers every listed action, once, in this thread only."""

    approval_id: str
    actions: list[PendingActionOut]


class ChatApprovalState(BaseModel):
    pending: PendingApprovalOut | None = None


class ThreadOut(ThreadSummary):
    """A thread as the chat page shows it, rebuilt from saved state on every request."""

    messages: list[ChatMessage]
    pending_approval: PendingApprovalOut | None = None
    can_retry: bool = False  # the last answer broke off and can continue
    latest_run: RunOut | None = None  # the newest turn (running, finished or failed)


class MessageRequest(BaseModel):
    text: str = Field(max_length=C.CHAT_MAX_CHARS * 2)
    # Tool switches for this turn (names from GET /settings/tools). Left out: the user's
    # saved switches. Switching a tool on never skips its approval.
    tools: list[str] | None = Field(default=None, max_length=20)


class ApprovalDecision(BaseModel):
    """The answer to the approval card: its id and the decision, nothing else."""

    approval_id: str = Field(min_length=1, max_length=64)
    decision: Literal["approve", "reject"]


class ChatConfig(BaseModel):
    """What the chat page needs before the first message."""

    starter_prompts: list[str]
    min_chars: int
    max_chars: int


def _summary(info: copilot.ThreadInfo) -> dict:
    return {"id": info.id, "title": info.title, "updated_at": aware(info.updated_at)}


def _approval(pending: chat_api.PendingApproval | None) -> PendingApprovalOut | None:
    if pending is None:
        return None
    return PendingApprovalOut(
        approval_id=pending.approval_id,
        actions=[
            PendingActionOut(
                id=a.id,
                kind=a.kind,
                tool=a.tool,
                label=copilot.label_for(a.tool),
                summary=a.summary,
                url=a.url,
                args=a.args,
            )
            for a in pending.actions
        ],
    )


@router.get("/config")
def chat_config(_user: CurrentUser) -> ChatConfig:
    return ChatConfig(
        starter_prompts=list(copilot.STARTER_PROMPTS),
        min_chars=C.CHAT_MIN_CHARS,
        max_chars=C.CHAT_MAX_CHARS,
    )


@router.get("/threads")
def list_threads(_user: CurrentUser) -> list[ThreadSummary]:
    """The user's chats, most recently used first."""
    return [ThreadSummary(**_summary(info)) for info in copilot.list_threads()]


@router.post("/threads", status_code=status.HTTP_201_CREATED)
def create_thread(_user: CurrentUser) -> ThreadSummary:
    """Start a new, empty chat."""
    return ThreadSummary(**_summary(chat_api.create_thread()))


@router.get("/threads/{thread_id}")
def get_thread(thread_id: str, _user: CurrentUser) -> ThreadOut:
    info = chat_api.thread_info(thread_id)
    latest = runs.latest(chat_subject(thread_id))
    return ThreadOut(
        **_summary(info),
        messages=[
            ChatMessage(
                role=turn.role,
                text=turn.text,
                tools=[ToolUseOut(**vars(use)) for use in turn.tools],
            )
            for turn in copilot.get_history(thread_id)
        ],
        pending_approval=_approval(chat_api.pending_approval(thread_id)),
        can_retry=copilot.can_retry(thread_id),
        latest_run=RunOut.of(latest) if latest else None,
    )


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(thread_id: str, _user: CurrentUser) -> Response:
    """Delete the chat and its messages."""
    chat_api.delete_thread(thread_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/threads/{thread_id}/messages", status_code=status.HTTP_202_ACCEPTED)
def send_message(
    thread_id: str,
    body: MessageRequest,
    _user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Send a message. The turn runs until the copilot answers or asks for approval
    (`awaiting_approval` in the run's result). Links the user typed in this message are the
    only ones the copilot may open without asking."""
    return launch(
        "chat",
        chat_subject(thread_id),
        idempotency_key,
        lambda: chat_api.check_message(thread_id, body.text, body.tools),
        lambda checked, progress: chat_api.run_message(thread_id, *checked, progress),
    )


@router.get("/threads/{thread_id}/approval")
def get_approval(thread_id: str, _user: CurrentUser) -> ChatApprovalState:
    """What the copilot is waiting for the user's decision on (`pending` is null if
    nothing)."""
    return ChatApprovalState(pending=_approval(chat_api.pending_approval(thread_id)))


@router.post("/threads/{thread_id}/approval", status_code=status.HTTP_202_ACCEPTED)
def answer_approval(
    thread_id: str,
    body: ApprovalDecision,
    _user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Approve or reject the open approval card and let the copilot continue. If what is
    waiting is not what `approval_id` names, nothing runs (409 `approval_changed`)."""
    approved = body.decision == "approve"
    return launch(
        "chat_approval",
        chat_subject(thread_id),
        idempotency_key,
        lambda: chat_api.check_approval(thread_id, body.approval_id),
        lambda ids, progress: chat_api.run_approval(thread_id, approved, ids, progress),
    )


@router.post("/threads/{thread_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_answer(
    thread_id: str, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Continue an answer that broke off, from its last saved step."""
    return launch(
        "chat_retry",
        chat_subject(thread_id),
        idempotency_key,
        lambda: chat_api.check_retry(thread_id),
        lambda _checked, progress: chat_api.run_retry(thread_id, progress),
        join_active=True,
    )
