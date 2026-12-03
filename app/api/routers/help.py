# What: the help-bot endpoint: a question about using the app, answered from the user guide
#       only, with the guide sections it used.
# Why: it calls a model, so it is a run (202 + RunOut). The earlier questions of the
#      conversation are sent with the request (the server keeps no help history), and only
#      the last three are used.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's help page.
#
# The run's result: {"ok", "answer", "sections", "covered_by_guide"}.

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from app import config as C
from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.guards.input_guard import check_chat_message
from app.identity import current_user_id
from app.services import help as help_service
from app.services.conflicts import error_for_message
from app.services.runs import ProgressFn
from app.services.workspace import ai_available, require_ai
from app.utils.errors import InvalidInputError

router = APIRouter(prefix="/help", tags=["help"])


class HelpExchange(BaseModel):
    """An earlier question of this conversation and its answer."""

    question: str = Field(max_length=C.CHAT_MAX_CHARS)
    answer: str = Field(max_length=8_000)


class HelpQuestion(BaseModel):
    question: str = Field(max_length=C.CHAT_MAX_CHARS * 2)
    history: list[HelpExchange] = Field(default_factory=list, max_length=20)


class HelpInfo(BaseModel):
    """What the help page needs before the first question."""

    available: bool  # a model is configured
    history_turns: int  # how many earlier exchanges the bot takes into account
    sections: list[str]  # the user guide's section headings
    max_chars: int


def _check(question: str) -> None:
    require_ai()
    checked = check_chat_message(question)
    if not checked.allowed:
        raise InvalidInputError({"question": checked.reason})


def _ask(body: HelpQuestion, on_progress: ProgressFn) -> help_service.HelpReply:
    on_progress("Looking it up in the user guide…")
    history = [(item.question, item.answer) for item in body.history]
    reply = help_service.ask(body.question, history)
    if not reply.ok:
        raise error_for_message(reply.answer)
    on_progress("Answered from the user guide")
    return reply


@router.get("")
def help_info(_user: CurrentUser) -> HelpInfo:
    return HelpInfo(
        available=ai_available(),
        history_turns=help_service.HISTORY_TURNS,
        sections=sorted(help_service.guide_headings()),
        max_chars=C.CHAT_MAX_CHARS,
    )


@router.post("/ask", status_code=status.HTTP_202_ACCEPTED)
def ask_help(
    body: HelpQuestion, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Ask the help-bot how to do something in the app."""
    return launch(
        "help_bot",
        f"help:{current_user_id()}",
        idempotency_key,
        lambda: _check(body.question),
        lambda _checked, progress: _ask(body, progress),
    )
