# What: what this server can do, for the web app's settings and banners: which integrations
#       are configured (booleans only), whether offline mode is on, the model in use and the
#       models on offer (read-only), the cached check of the AI key, and the few settings that
#       belong to one user (which copilot tools start switched on).
# Why: a browser must never see key material, and a multi-user server must not let one
#      user change what every user's requests run on. So this module answers with booleans
#      and public model names, and stores per-user choices in that user's own memory
#      namespace.
# Used by: app/api/routers/settings.py, app/api/routers/chat.py, tests.

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app import config as C
from app.config import get_settings
from app.identity import current_namespace
from app.memory.store import get_store
from app.services import observability
from app.services.observability import KeyStatus
from app.tools.registry import TOOL_REGISTRY, default_toggles, missing_keys
from app.utils.errors import InvalidInputError

KEY_CHECK_TTL_SECONDS = 300
_UI_SETTINGS_KIND = "ui_settings"
_MAIN_KEY = "main"


@dataclass
class ServerStatus:
    """What is set up on this server. Booleans and public names only, never key material."""

    offline_mode: bool  # deterministic local stand-ins answer; results are fixture data
    data_origin: str  # "fixture" in offline mode, otherwise "live"
    ai_configured: bool  # a model provider key is set
    ai_available: bool  # model features can run (a key, or offline mode)
    web_search_configured: bool  # a web search key is set
    web_search_available: bool  # company research and salary estimates can run
    tracing_enabled: bool
    gmail_configured: bool  # the Google OAuth client and the token encryption key are set
    token_encryption_configured: bool
    model: str  # the model id in use, e.g. "openai/gpt-4o-mini"
    session_token_budget: int


def status() -> ServerStatus:
    """Read the server's capabilities from its settings (no network call)."""
    settings = get_settings()
    offline = settings.offline_mode
    encryption = settings.token_encryption_key is not None
    google = bool(
        settings.google_client_id and settings.google_client_secret and settings.google_redirect_uri
    )
    return ServerStatus(
        offline_mode=offline,
        data_origin="fixture" if offline else "live",
        ai_configured=settings.has_llm_key,
        ai_available=settings.has_llm_key or offline,
        web_search_configured=settings.has_tavily_key,
        web_search_available=(settings.has_tavily_key and settings.has_llm_key) or offline,
        tracing_enabled=settings.langsmith_tracing and settings.langsmith_api_key is not None,
        gmail_configured=offline or (google and encryption),
        token_encryption_configured=encryption,
        model=observability.configured_model(settings)[0],
        session_token_budget=settings.session_token_budget,
    )


# ---------------------------------------------------------------- AI key check (cached)

_key_lock = threading.Lock()
_key_cache: tuple[float, KeyStatus] | None = None


def ai_key_status(
    *, refresh: bool = False, clock: Callable[[], float] = time.monotonic
) -> KeyStatus:
    """Whether the AI provider accepts the server's key, asked at most every 5 minutes.

    The check itself is one request to the provider's key endpoint and spends no tokens. In
    offline mode nothing is asked and the answer is "ok".
    """
    global _key_cache
    if get_settings().offline_mode:
        return KeyStatus(True, "Offline mode: answers come from local fixtures.")
    now = clock()
    with _key_lock:
        cached = _key_cache
    if not refresh and cached is not None and now - cached[0] < KEY_CHECK_TTL_SECONDS:
        return cached[1]
    result = observability.check_llm_key()
    result = KeyStatus(result.ok, result.message.replace("**", ""))
    with _key_lock:
        _key_cache = (now, result)
    return result


def forget_key_status() -> None:
    """Drop the cached key check (tests, and after the configuration changed)."""
    global _key_cache
    with _key_lock:
        _key_cache = None


# ---------------------------------------------------------------- models (read-only)


@dataclass
class ModelChoice:
    """One chat model the server knows, with its public limits and prices."""

    id: str
    max_output_tokens: int | None
    input_usd_per_million: float | None
    output_usd_per_million: float | None


@dataclass
class ModelInfo:
    """The model settings every request on this server runs with."""

    model: str
    temperature: float
    max_tokens: int
    choices: list[ModelChoice]


def model_info() -> ModelInfo:
    """The model in use and the models on offer. Read-only: the choice is server-wide."""
    settings = get_settings()
    choices = [
        ModelChoice(
            id=model,
            max_output_tokens=C.MODEL_MAX_OUTPUT_TOKENS.get(model),
            input_usd_per_million=C.MODEL_PRICING[model].get("input"),
            output_usd_per_million=C.MODEL_PRICING[model].get("output"),
        )
        for model in C.CHAT_MODELS
    ]
    return ModelInfo(
        model=settings.default_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        choices=choices,
    )


# ---------------------------------------------------------------- copilot tools


@dataclass
class ToolToggle:
    """One switch of the copilot's tools."""

    name: str
    label: str
    description: str
    default_enabled: bool
    available: bool  # False: the server lacks what the tool needs
    needs_approval: bool  # some of its actions ask the user first
    enabled: bool  # this user's saved choice (or the default)


class UiSettings(BaseModel):
    """Settings of one user that only shape the interface. Stored as JSON in the memory
    store; a field added later has a default, so settings saved before still load."""

    # Copilot tools that start switched on; None = the server's defaults.
    chat_tools: list[str] | None = Field(default=None, max_length=len(TOOL_REGISTRY))
    # Show employers' logos (the browser loads them from Logo.dev). None = the default: on
    # when the web app has a Logo.dev key and the server is not in offline mode.
    company_logos: bool | None = None


def _namespace() -> tuple[str, str]:
    return (current_namespace(), _UI_SETTINGS_KIND)


def get_ui_settings() -> UiSettings:
    """The current user's interface settings (defaults if none are saved or readable)."""
    item = get_store().get(_namespace(), _MAIN_KEY)
    if item is None:
        return UiSettings()
    try:
        return UiSettings.model_validate(item.value)
    except ValueError:
        return UiSettings()


def save_ui_settings(settings: UiSettings) -> UiSettings:
    """Save the current user's interface settings.

    Raises:
        InvalidInputError: `chat_tools` names a tool that doesn't exist.
    """
    if settings.chat_tools is not None:
        unknown = sorted(set(settings.chat_tools) - set(TOOL_REGISTRY))
        if unknown:
            raise InvalidInputError({"chat_tools": f"Unknown tool: {', '.join(unknown)}."})
        ordered = [name for name in TOOL_REGISTRY if name in set(settings.chat_tools)]
        settings = settings.model_copy(update={"chat_tools": ordered})
    get_store().put(_namespace(), _MAIN_KEY, settings.model_dump(mode="json"))
    return settings


def enabled_chat_tools() -> list[str]:
    """The tool switches that are on for the current user and usable on this server."""
    saved = get_ui_settings().chat_tools
    wanted = default_toggles() if saved is None else saved
    return [
        name for name in wanted if name in TOOL_REGISTRY and not missing_keys(TOOL_REGISTRY[name])
    ]


def chat_tools() -> list[ToolToggle]:
    """Every copilot tool switch with its state for the current user."""
    enabled = set(enabled_chat_tools())
    return [
        ToolToggle(
            name=spec.name,
            label=spec.label,
            description=spec.description,
            default_enabled=spec.default_enabled,
            available=not missing_keys(spec),
            needs_approval=bool(spec.requires_approval or spec.fetches_urls),
            enabled=spec.name in enabled,
        )
        for spec in TOOL_REGISTRY.values()
    ]
