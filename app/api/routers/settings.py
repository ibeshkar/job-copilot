# What: settings endpoints: what this server has set up (booleans only), the cached check of
#       the AI key, the model in use (read-only), the user's own copilot tool switches and
#       display settings (company logos).
# Why: the web app decides from these which features to offer and which banner to show. No
#      endpoint returns key material, and none changes a setting that applies to every user
#      of the server: the model is set in .env and shown here read-only (see the module
#      comment of app/services/server_status.py).
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's shell and settings page.

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser
from app.services import server_status
from app.utils.errors import InvalidInputError

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsStatusOut(BaseModel):
    """What is set up on this server. Booleans and public names only.

    `data_origin` is "fixture" in offline mode: model answers and web results then come
    from local stand-ins, and pages must label them as such.
    """

    offline_mode: bool
    data_origin: str  # "fixture" | "live"
    ai_configured: bool
    ai_available: bool
    web_search_configured: bool
    web_search_available: bool
    tracing_enabled: bool
    gmail_configured: bool
    token_encryption_configured: bool
    model: str
    session_token_budget: int


class AiKeyStatus(BaseModel):
    """Whether the AI provider accepts the server's key (asked at most every 5 minutes;
    spends no tokens). `message` is for a banner when `ok` is false."""

    ok: bool
    message: str = ""


class ModelChoiceOut(BaseModel):
    id: str
    max_output_tokens: int | None = None
    input_usd_per_million: float | None = None
    output_usd_per_million: float | None = None


class ModelOut(BaseModel):
    """The model every request on this server runs with. Read-only here: it is a setting
    of the server, changed by its administrator."""

    model: str
    temperature: float
    max_tokens: int
    choices: list[ModelChoiceOut]
    editable: bool = False


class ToolOut(BaseModel):
    """One switch of the copilot's tools. `available=false`: the server lacks what the
    tool needs. `needs_approval`: some of its actions ask the user first, always."""

    name: str
    label: str
    description: str
    default_enabled: bool
    available: bool
    needs_approval: bool
    enabled: bool


class ToolsIn(BaseModel):
    # Names of the switches to turn on; null goes back to the server's defaults.
    enabled: list[str] | None = Field(default=None, max_length=20)


class DisplayOut(BaseModel):
    """How this user's pages look. `company_logos`: null = the default (on when the web app
    has a logo key and the server is not offline); true/false = the user's choice."""

    company_logos: bool | None = None


class DisplayIn(BaseModel):
    company_logos: bool | None = None


def _tools() -> list[ToolOut]:
    return [ToolOut(**vars(tool)) for tool in server_status.chat_tools()]


@router.get("/status")
def get_status(_user: CurrentUser) -> SettingsStatusOut:
    return SettingsStatusOut(**vars(server_status.status()))


@router.get("/ai-key")
def get_ai_key_status(_user: CurrentUser) -> AiKeyStatus:
    result = server_status.ai_key_status()
    return AiKeyStatus(ok=result.ok, message=result.message)


@router.get("/model")
def get_model(_user: CurrentUser) -> ModelOut:
    info = server_status.model_info()
    return ModelOut(
        model=info.model,
        temperature=info.temperature,
        max_tokens=info.max_tokens,
        choices=[ModelChoiceOut(**vars(choice)) for choice in info.choices],
    )


@router.get("/tools")
def get_tools(_user: CurrentUser) -> list[ToolOut]:
    """The copilot's tool switches with this user's saved choice."""
    return _tools()


@router.put("/tools")
def save_tools(body: ToolsIn, _user: CurrentUser) -> list[ToolOut]:
    """Save which copilot tools start switched on for this user."""
    current = server_status.get_ui_settings()  # keep the other settings (logos)
    try:
        server_status.save_ui_settings(current.model_copy(update={"chat_tools": body.enabled}))
    except InvalidInputError as exc:  # name the request's field, not the stored one
        raise InvalidInputError({"enabled": exc.errors.get("chat_tools", "")}) from exc
    return _tools()


@router.get("/display")
def get_display(_user: CurrentUser) -> DisplayOut:
    """This user's display settings (company logos), saved with their account."""
    return DisplayOut(company_logos=server_status.get_ui_settings().company_logos)


@router.put("/display")
def save_display(body: DisplayIn, _user: CurrentUser) -> DisplayOut:
    """Save whether company logos are shown (loaded by the browser from Logo.dev)."""
    current = server_status.get_ui_settings()
    saved = server_status.save_ui_settings(
        current.model_copy(update={"company_logos": body.company_logos})
    )
    return DisplayOut(company_logos=saved.company_logos)
