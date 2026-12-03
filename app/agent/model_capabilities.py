# What: the capability table of every chat model the app offers (how it returns structured
#       output, whether it takes tools), `structured_plan()` which picks the structured-output
#       method for a model, and `strict_schema_problems()` which checks that a Pydantic schema
#       can be sent in strict JSON-schema mode.
# Why: "structured output" is not one feature: a model may support strict JSON schema, only
#      tool calling, or only JSON mode. Guessing means a 400 from the provider or, worse, a
#      silently weaker guarantee. Here the method is configured per model from capabilities
#      that were checked against OpenRouter's public model list; an unknown model or a missing
#      capability is a typed configuration error, never a silent fallback.
# Used by: app/agent/llm.py (every structured call and tool-calling chat call),
#          tests/test_llm_structured_capabilities.py, docs/RELIABILITY.md.
#
# Re-verify (free, no API key is sent):  uv run python -m app.agent.model_capabilities

import json
import sys
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel

from app.utils.errors import ModelConfigError

StructuredMethod = Literal["json_schema", "function_calling", "json_mode"]

CAPABILITIES_URL = "https://openrouter.ai/api/v1/models"
CAPABILITIES_SOURCE = f"GET {CAPABILITIES_URL} → data[].supported_parameters (public, no key)"
CAPABILITIES_VERIFIED_ON = "2026-12-01"


@dataclass(frozen=True)
class ModelCapability:
    """What one OpenRouter model id can do, and how we ask it for structured output."""

    model: str
    structured_method: StructuredMethod
    strict: bool  # send the schema with strict enforcement
    supports_structured_outputs: bool  # `structured_outputs` in supported_parameters
    supports_response_format: bool  # `response_format` in supported_parameters
    supports_tools: bool  # `tools` and `tool_choice` in supported_parameters
    verified: bool  # False = could not be checked: the conservative method is used
    verified_on: str  # ISO date of the check ("" if never)
    source: str
    notes: str = ""

    @property
    def provider(self) -> str:
        """The model's maker, e.g. "anthropic" for "anthropic/claude-haiku-5.5"."""
        return self.model.split("/", 1)[0]


@dataclass(frozen=True)
class StructuredPlan:
    """How one structured call is made: the method and whether the schema is strict."""

    model: str
    method: StructuredMethod
    strict: bool
    verified: bool


def _verified(model: str, notes: str = "") -> ModelCapability:
    """An entry whose `structured_outputs`, `response_format`, `tools` and `tool_choice`
    were all listed by OpenRouter on CAPABILITIES_VERIFIED_ON: strict JSON schema."""
    return ModelCapability(
        model=model,
        structured_method="json_schema",
        strict=True,
        supports_structured_outputs=True,
        supports_response_format=True,
        supports_tools=True,
        verified=True,
        verified_on=CAPABILITIES_VERIFIED_ON,
        source=CAPABILITIES_SOURCE,
        notes=notes,
    )


def unverified(model: str, notes: str = "") -> ModelCapability:
    """An entry for a model whose capabilities could not be checked (endpoint unreachable).

    The conservative method is tool calling without strict mode: it needs only `tools`,
    the most widely supported parameter. Every answer is still validated by Pydantic.
    """
    return ModelCapability(
        model=model,
        structured_method="function_calling",
        strict=False,
        supports_structured_outputs=False,
        supports_response_format=False,
        supports_tools=True,
        verified=False,
        verified_on="",
        source="unverified",
        notes=notes or "Capabilities not verified; conservative method.",
    )


# One entry per id in `app.config.CHAT_MODELS` (a test keeps the two in step).
MODEL_CAPABILITIES: dict[str, ModelCapability] = {
    cap.model: cap
    for cap in (
        _verified("openai/gpt-4o-mini"),
        _verified("openai/gpt-4.1-mini"),
        _verified("openai/gpt-4.1-nano"),
        _verified("openai/gpt-4o"),
        _verified(
            "anthropic/claude-haiku-5.5",
            notes="`temperature` is not in supported_parameters (OpenRouter ignores it). "
            "Strict-schema behaviour on Anthropic's side was not exercised live.",
        ),
        _verified(
            "google/gemini-3.1-flash-lite",
            notes="Lists `max_tokens`, not `max_completion_tokens`. Strict-schema behaviour "
            "on Google's side was not exercised live.",
        ),
    )
}


def capability_for(model: str | None) -> ModelCapability:
    """The capability entry of a model id.

    Raises:
        ModelConfigError: the id is not in the table. Add it to MODEL_CAPABILITIES (and
            MODEL_PRICING) after checking it with `python -m app.agent.model_capabilities`.
    """
    capability = MODEL_CAPABILITIES.get(model or "")
    if capability is None:
        known = ", ".join(sorted(MODEL_CAPABILITIES))
        raise ModelConfigError(
            f"Model {model!r} has no entry in MODEL_CAPABILITIES",
            user_message=(
                f"The AI model “{model}” isn't one this app has been set up for. "
                f"Choose one of: {known}."
            ),
        )
    return capability


def structured_plan(model: str | None) -> StructuredPlan:
    """The structured-output method for a model, checked against what the model supports.

    Raises:
        ModelConfigError: unknown model, or its configured method needs a capability the
            model doesn't have (e.g. "json_schema" without `structured_outputs`).
    """
    cap = capability_for(model)
    needs = {
        "json_schema": cap.supports_structured_outputs and cap.supports_response_format,
        "json_mode": cap.supports_response_format,
        "function_calling": cap.supports_tools,
    }
    if not needs[cap.structured_method]:
        raise ModelConfigError(
            f"Model {cap.model!r} is configured for {cap.structured_method!r} but does not "
            "support it",
            user_message=(
                f"The AI model “{cap.model}” can't return structured answers the way this "
                "app is configured. Choose another model in the settings."
            ),
        )
    # JSON mode has no schema to enforce, so "strict" cannot apply to it.
    strict = cap.strict and cap.structured_method != "json_mode"
    return StructuredPlan(cap.model, cap.structured_method, strict, cap.verified)


def require_tools(model: str | None) -> None:
    """Check that a model may be given tools (the copilot's tool calling).

    Raises:
        ModelConfigError: unknown model, or one without tool support.
    """
    cap = capability_for(model)
    if not cap.supports_tools:
        raise ModelConfigError(
            f"Model {cap.model!r} does not support tool calling",
            user_message=(
                f"The AI model “{cap.model}” can't use tools, which the copilot needs. "
                "Choose another model in the settings."
            ),
        )


# ---------------------------------------------------------------- strict schemas


def _walk(node: Any, path: str, problems: list[str]) -> None:
    if isinstance(node, list):
        for i, item in enumerate(node):
            _walk(item, f"{path}[{i}]", problems)
        return
    if not isinstance(node, dict):
        return
    if "default" in node:
        problems.append(f"{path}: has a default value")
    properties = node.get("properties")
    if isinstance(properties, dict):
        optional = sorted(set(properties) - set(node.get("required", [])))
        if optional:
            problems.append(f"{path}: not required: {', '.join(optional)}")
        for name, sub in properties.items():
            _walk(sub, f"{path}.{name}", problems)
    extra = node.get("additionalProperties")
    if extra not in (None, False):
        problems.append(f"{path}: free-form object (additionalProperties)")
    for key in ("items", "anyOf", "allOf", "oneOf", "prefixItems"):
        if key in node:
            _walk(node[key], f"{path}.{key}", problems)
    for name, sub in (node.get("$defs") or {}).items():
        _walk(sub, f"$defs.{name}", problems)


def strict_schema_problems(schema: type[BaseModel]) -> list[str]:
    """Why a Pydantic model can't be sent as a strict JSON schema (empty list = it can).

    Strict mode needs every field required (no defaults) and no free-form objects; the
    client then adds `additionalProperties: false` to every object.
    Example: a field `note: str = ""` → ["ModelName.note: has a default value", …].
    """
    problems: list[str] = []
    _walk(schema.model_json_schema(), schema.__name__, problems)
    return problems


@lru_cache(maxsize=256)
def assert_strict_compatible(schema: type[BaseModel]) -> None:
    """Fail before spending a request if `schema` can't be enforced strictly.

    Raises:
        ModelConfigError: the schema has defaults, optional fields or free-form objects.
    """
    problems = strict_schema_problems(schema)
    if problems:
        raise ModelConfigError(
            f"{schema.__name__} is not strict-schema compatible: {'; '.join(problems)}",
            user_message=(
                "This step is misconfigured (its answer format can't be enforced). "
                "Please report it; no AI request was sent."
            ),
        )


# ---------------------------------------------------------------- re-verification


def capabilities_from_listing(listing: dict, models: list[str]) -> dict[str, ModelCapability]:
    """Turn OpenRouter's `/models` answer into capability entries for `models`.

    A model missing from the listing, or one without `structured_outputs`, is not given the
    strict method: it gets tool calling if it lists `tools`, JSON mode if it only lists
    `response_format`, and an `unverified` entry if it isn't listed at all.
    """
    by_id = {m.get("id"): m for m in listing.get("data", []) if isinstance(m, dict)}
    found: dict[str, ModelCapability] = {}
    for model in models:
        entry = by_id.get(model)
        if entry is None:
            found[model] = unverified(model, "Not in OpenRouter's model list.")
            continue
        params = set(entry.get("supported_parameters") or [])
        structured = "structured_outputs" in params
        response_format = "response_format" in params
        tools = {"tools", "tool_choice"} <= params
        if structured and response_format:
            method: StructuredMethod = "json_schema"
        elif tools:
            method = "function_calling"
        else:
            method = "json_mode"
        found[model] = ModelCapability(
            model=model,
            structured_method=method,
            strict=method != "json_mode" and structured,
            supports_structured_outputs=structured,
            supports_response_format=response_format,
            supports_tools=tools,
            verified=True,
            verified_on=CAPABILITIES_VERIFIED_ON,
            source=CAPABILITIES_SOURCE,
        )
    return found


def _facts(cap: ModelCapability) -> tuple:
    return (
        cap.structured_method,
        cap.strict,
        cap.supports_structured_outputs,
        cap.supports_response_format,
        cap.supports_tools,
    )


def differences(listing: dict) -> list[str]:
    """Where the table disagrees with a fresh `/models` listing (empty = still correct)."""
    fresh = capabilities_from_listing(listing, list(MODEL_CAPABILITIES))
    lines = []
    for model, cap in MODEL_CAPABILITIES.items():
        if not fresh[model].verified:
            lines.append(f"{model}: no longer listed by OpenRouter")
        elif _facts(fresh[model]) != _facts(cap):
            lines.append(f"{model}: table {_facts(cap)} != listing {_facts(fresh[model])}")
    return lines


def main() -> int:
    """Fetch OpenRouter's public model list (no key is sent) and compare it with the table."""
    import httpx

    try:
        # No Authorization header and no app name: the listing is public.
        response = httpx.get(CAPABILITIES_URL, timeout=20)
        response.raise_for_status()
        listing = response.json()
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        print(f"Could not read {CAPABILITIES_URL}: {type(exc).__name__}. Table left as is.")
        return 2
    lines = differences(listing)
    if lines:
        print("MODEL_CAPABILITIES is out of date:")
        print("\n".join(f"  - {line}" for line in lines))
        return 1
    print(f"MODEL_CAPABILITIES matches OpenRouter's listing for {len(MODEL_CAPABILITIES)} models.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
