# What: LangSmith tracing setup, `track_run()` (run metadata for LangSmith: action, prompt
#       release, per-prompt versions, model and a run id; the provenance record of the prompts
#       the action renders; and token/cost tracking, around one user action), plus the startup
#       check of the OpenRouter key.
# Why: LangChain reads its tracing settings from environment variables, but our settings come
#      from `.env` through pydantic-settings, which doesn't export them. `configure_tracing()`
#      copies them over once at startup. The metadata lets you filter traces in LangSmith by
#      action ("draft") or by prompt version, e.g. to compare runs before and after a change,
#      and `app_run_id` links a trace to the draft rows the run saved (docs/PROMPTS.md).
# Used by: app/main.py (startup, banner), app/services/applications.py, app/services/copilot.py,
#          app/services/company.py, app/ui/pages/9_dev_settings.py.

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import httpx
import langsmith

from app.config import Settings, get_settings
from app.prompts import provenance, registry
from app.services.usage import Usage, track_usage
from app.utils.logging import get_logger

logger = get_logger(__name__)

KEY_CHECK_TIMEOUT_S = 4


# ---------------------------------------------------------------- LangSmith


def configure_tracing(settings: Settings | None = None) -> bool:
    """Switch LangSmith tracing on or off from the settings. Returns True if it is on.

    Tracing needs both `LANGSMITH_TRACING=true` and a `LANGSMITH_API_KEY`. With
    `LANGSMITH_HIDE_INPUTS=true` the traces keep their structure, timing and token counts,
    but not the texts (CVs, postings, letters).
    """
    settings = settings or get_settings()
    enabled = settings.langsmith_tracing and settings.langsmith_api_key is not None
    os.environ["LANGSMITH_TRACING"] = "true" if enabled else "false"
    if enabled:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.get_secret_value()
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
        hide = "true" if settings.langsmith_hide_inputs else "false"
        os.environ["LANGSMITH_HIDE_INPUTS"] = hide
        os.environ["LANGSMITH_HIDE_OUTPUTS"] = hide
        logger.info("LangSmith tracing on (project %s)", settings.langsmith_project)
    return enabled


def tracing_status(settings: Settings | None = None) -> str:
    """One line for the developer settings page."""
    settings = settings or get_settings()
    if not settings.langsmith_tracing:
        return "Off (set LANGSMITH_TRACING=true in .env to turn it on)."
    if settings.langsmith_api_key is None:
        return "Off: LANGSMITH_TRACING is true, but LANGSMITH_API_KEY is missing."
    hidden = " Texts are hidden." if settings.langsmith_hide_inputs else ""
    return f"On: traces go to the project “{settings.langsmith_project}”.{hidden}"


def configured_model(settings: Settings | None = None) -> tuple[str, str | None]:
    """(model id, gateway) the app's LLM calls use right now.

    Example: ("openai/gpt-4o-mini", "openrouter"). In offline mode no provider is called, so
    the answer is the local stand-in: ("offline/fixture", "offline").
    """
    settings = settings or get_settings()
    if getattr(settings, "offline_mode", False):
        return f"{provenance.OFFLINE}/fixture", provenance.OFFLINE
    return settings.default_model, provenance.GATEWAY_OPENROUTER


def run_metadata(action: str, **extra: object) -> dict:
    """The metadata attached to every LangSmith trace of one action.

    `prompt_version` is the release label of all prompts; `prompt_versions` lists the version
    of every prompt in this code (the ones the run renders have exactly these versions).
    Inside `track_run`, `app_run_id`, `model` and `provider` describe the running action.

    Example: run_metadata("draft", job_id=3)
        → {"prompt_version": "2026-12-01.1+36f94205", "prompt_versions": {"draft_writer":
           "713a1784b583", …}, "action": "draft", "job_id": 3}
    """
    metadata: dict = {
        "prompt_version": registry.release_label(),
        "prompt_versions": registry.prompt_versions(),
        "action": action,
    }
    run = provenance.current_run()
    if run is not None and run.action == action:
        metadata |= {"app_run_id": run.run_id, "model": run.model, "provider": run.provider}
    return metadata | extra


@contextmanager
def track_run(action: str, **extra: object) -> Iterator[Usage]:
    """Wrap one user action: tag its traces, record its prompts, count its tokens and cost.

    Every LLM call and graph run inside the block gets the metadata and the tag `action`
    in LangSmith (LangChain reads `langsmith.tracing_context`), its tokens are logged to
    UsageLog under `action`, and every prompt rendered inside is noted in the action's
    provenance record, which `save_draft_version` stores with the draft.

    Example:
        with track_run("analyse_fit", job_id=3) as usage:
            graph.invoke(...)
    """
    model, gateway = configured_model()
    with (
        provenance.collect(
            action, model=model, gateway=gateway, prompt_release=registry.release_label()
        ),
        langsmith.tracing_context(metadata=run_metadata(action, **extra), tags=[action]),
        track_usage(action) as usage,
    ):
        yield usage


# ---------------------------------------------------------------- OpenRouter key check


@dataclass
class KeyStatus:
    """Result of the startup key check. `message` is empty when all is well."""

    ok: bool
    message: str = ""


def check_llm_key(settings: Settings | None = None) -> KeyStatus:
    """Ask OpenRouter whether the API key works, without spending tokens (§10).

    Uses OpenRouter's `GET /key` endpoint. A missing key, a rejected key and an unreachable
    service each get their own message; any other answer counts as OK, so a change on
    OpenRouter's side never blocks the app.
    """
    settings = settings or get_settings()
    if settings.offline_mode:  # the local stand-in answers; the provider is never asked
        return KeyStatus(True)
    if not settings.has_llm_key:
        return KeyStatus(
            False,
            "**No OpenRouter API key found.** You can look around, but AI features won't work "
            "yet. Set `OPENROUTER_API_KEY` in the `.env` file and restart the app.",
        )
    if not settings.startup_key_check:
        return KeyStatus(True)
    try:
        response = httpx.get(
            f"{settings.openrouter_base_url.rstrip('/')}/key",
            headers={"Authorization": f"Bearer {settings.openrouter_api_key.get_secret_value()}"},
            timeout=KEY_CHECK_TIMEOUT_S,
        )
    except httpx.HTTPError as exc:
        logger.warning("OpenRouter key check failed: %s", exc)
        return KeyStatus(
            False,
            "**I can't reach OpenRouter.** Check your internet connection. You can browse your "
            "saved jobs; AI features will work again once the connection is back.",
        )
    if response.status_code in (401, 403):
        return KeyStatus(
            False,
            "**OpenRouter rejected your API key.** Check `OPENROUTER_API_KEY` in the `.env` "
            "file and restart the app.",
        )
    return KeyStatus(True)
