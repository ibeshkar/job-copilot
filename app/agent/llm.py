# What: `get_llm()` and `get_embeddings()`, the factories for the chat and embedding models
#       (both served by OpenRouter), `invoke_structured()`, the one way nodes call the LLM
#       when they need data back, and `invoke_chat()` for the copilot's tool-calling replies.
#       Model objects are created in exactly two functions, `build_chat_model()` and
#       `build_embeddings()`: the provider is chosen there and nowhere else (the OpenRouter
#       client, or the offline provider when `settings.offline_mode` is on).
# Why: every graph node and the copilot get their model from here, so the model name,
#      temperature and max tokens come from settings in one place, and so does the failure
#      policy (docs/RELIABILITY.md):
#      - ONE retry owner. The provider SDK's own retries are off; this module retries
#        transient failures through `call_with_retries`, within a bounded number of attempts
#        and one end-to-end deadline per logical call. Each request gets its timeout from
#        what is left of that deadline, and a schema repair uses the same deadline.
#      - The structured-output method comes from the model's verified capabilities
#        (app/agent/model_capabilities.py), never from a library default.
#      - Every failure becomes one typed error: bad request, rejected key, unknown model or
#        capability, refusal, cut-off answer, malformed answer, rate limit, outage, deadline,
#        budget. A malformed answer is never returned as a success.
#      - Every request is checked against the running workflow budget and counted in it
#        (app/agent/budget.py).
# Used by: app/rag/ingest.py (embeddings), app/agent/nodes/*.py, app/agent/application_graph.py,
#          app/agent/copilot_graph.py, app/agent/interview_graph.py, app/services/company.py,
#          app/services/help.py, app/tools/salary.py, app/tools/job_posting.py.

import contextvars
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Literal, TypeVar

import httpx
import openai
from langchain_core.embeddings import Embeddings
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_openai.chat_models.base import OpenAIRefusalError
from pydantic import BaseModel, ValidationError

from app.agent import budget
from app.agent.model_capabilities import (
    MODEL_CAPABILITIES,
    StructuredPlan,
    assert_strict_compatible,
    capability_for,
    require_tools,
    structured_plan,
)
from app.agent.prompts import structured_retry_message
from app.config import MODEL_EXTRA_BODY, Settings, get_settings
from app.prompts.provenance import last_render
from app.utils.deadline import Deadline, call_with_retries
from app.utils.errors import (
    NETWORK_MESSAGE,
    NO_CREDIT_MESSAGE,
    PERMISSION_MESSAGE,
    AppError,
    ConfigError,
    DeadlineExceededError,
    LLMAuthError,
    LLMInvalidRequestError,
    LLMRefusalError,
    LLMServiceError,
    ModelConfigError,
    OutputTruncatedError,
    RateLimitedError,
    StructuredOutputError,
)
from app.utils.logging import get_logger, safe_error_summary

logger = get_logger(__name__)
T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

Purpose = Literal["generate", "judge"]  # "judge" = an LLM fact-check; it has its own cap

# Replaced by a fake clock in tests, so no test really waits (tests/fakes.py FakeClock).
_clock: Callable[[], float] = time.monotonic
_sleep: Callable[[float], None] = time.sleep

# A request that still runs this long after its own timeout is abandoned (see `_guarded`).
HARD_TIMEOUT_GRACE_SECONDS = 2.0
# Finish reasons that mean "the provider would not answer" rather than "the answer is bad".
_REFUSAL_FINISH_REASONS = {"content_filter", "refusal"}
# Phrases in a 400/404 that mean "this model can't do what the request asks for".
_CAPABILITY_HINTS = (
    "response_format",
    "json_schema",
    "structured output",
    "tool use",
    "tools is not supported",
    "does not support",
    "no endpoints found",
    "not a valid model",
)
CONTEXT_TOO_LONG_MESSAGE = (
    "This text is too long for the selected AI model. Shorten the input or choose a model "
    "with a larger context window."
)


class _RequestAbandonedError(TimeoutError):
    """A request outlived its timeout and we stopped waiting for it (counts as a timeout)."""


# ---------------------------------------------------------------- factories

OFFLINE_NO_MODEL_MESSAGE = (
    "Offline mode is on (JOBCOPILOT_OFFLINE=true) and this build has no offline AI model, "
    "so this AI step can't run. Nothing was sent to a provider."
)


class _OfflineModelUnavailable:
    """What `get_llm()` returns in offline mode while no offline provider is installed.

    It can be created, passed around and given tools like a model, so graphs still build and
    saved work can be read. Every call fails with a ConfigError: offline mode never falls
    back to the paid provider, even when an API key is configured.
    """

    model_name = "offline/unavailable"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_OfflineModelUnavailable":
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "_OfflineModelUnavailable":
        return self

    def invoke(self, messages: Any, **kwargs: Any) -> Any:
        raise ConfigError("offline mode: no offline model", user_message=OFFLINE_NO_MODEL_MESSAGE)


class _OfflineEmbeddingsUnavailable(Embeddings):
    """The embedding counterpart of `_OfflineModelUnavailable`: opening the knowledge base
    works (listing, deleting); embedding a text fails instead of calling the provider."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise ConfigError("offline mode: no offline model", user_message=OFFLINE_NO_MODEL_MESSAGE)

    def embed_query(self, text: str) -> list[float]:
        raise ConfigError("offline mode: no offline model", user_message=OFFLINE_NO_MODEL_MESSAGE)


def _offline_chat_model(
    settings: Settings, *, model: str, temperature: float, max_tokens: int
) -> Any:
    """PLUG-IN POINT for the offline chat model (`settings.offline_mode`).

    Returns the deterministic local model of `app/offline/` (a rule engine: no key, no
    network, no cost; the model, temperature and token arguments don't apply to it). It is
    used through `invoke_structured` and `invoke_chat` as a "local stand-in" (see
    `_plan_for`): it has `with_structured_output(schema, include_raw=True).invoke(messages)`
    returning `{"raw", "parsed", "parsing_error"}`, and for the chat `bind_tools(tools)` and
    `invoke(messages)` returning an `AIMessage`. It gets no provider options and no
    per-request timeout, and it is still counted in the workflow budget.
    """
    from app.offline.model import OfflineChatModel  # imported only in offline mode

    return OfflineChatModel()


def _offline_embeddings(settings: Settings) -> Embeddings:
    """PLUG-IN POINT for the offline embedding model (`settings.offline_mode`).

    Returns the deterministic local embeddings of `app/offline/` (hashed word features).
    """
    from app.offline.embeddings import OfflineEmbeddings  # imported only in offline mode

    return OfflineEmbeddings()


def build_chat_model(
    settings: Settings,
    *,
    model: str,
    temperature: float,
    max_tokens: int,
    max_retries: int = 0,
) -> Any:
    """THE one place a chat model object is created; everything else calls `get_llm()`.

    The provider is chosen here: the offline provider in offline mode (no key needed, no
    network), otherwise the OpenRouter client.

    Raises:
        ConfigError: not offline and no OpenRouter API key is set.
    """
    if settings.offline_mode:
        return _offline_chat_model(
            settings, model=model, temperature=temperature, max_tokens=max_tokens
        )
    if not settings.has_llm_key:
        raise ConfigError("OPENROUTER_API_KEY is not set")
    return ChatOpenAI(
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        # OpenRouter is OpenAI-compatible: same client, different URL and key.
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        # Optional header that shows the app's name in the OpenRouter dashboard.
        default_headers={"X-Title": "Job Application Copilot"},
        # The default for a request; `invoke_*` pass a smaller one per request when less
        # time is left of the call's deadline.
        timeout=settings.llm_attempt_timeout_seconds,
        # One retry owner: our code (see the module comment), not the SDK.
        max_retries=max_retries,
        # Return token counts in the stream too, needed for cost tracking.
        stream_usage=True,
        # Per-model provider options, e.g. switching off reasoning (app/config.py).
        extra_body=MODEL_EXTRA_BODY.get(model),
    )


def get_llm(
    settings: Settings | None = None,
    *,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    max_retries: int = 0,
) -> Any:
    """Create a chat model. Arguments override the values from settings.

    Args:
        settings: the app settings; defaults to `get_settings()`.
        model: OpenRouter model id, e.g. "openai/gpt-4o-mini".
        temperature: 0 = predictable, higher = more creative.
        max_tokens: upper limit on the length of the answer.
        max_retries: the SDK's own retries. Keep 0 for anything called through
            `invoke_structured` / `invoke_chat`, which own the retries; a caller that uses
            the model directly (the evaluation judge) may ask the SDK to retry instead.

    Returns:
        A configured `ChatOpenAI` (or the offline provider's model in offline mode).

    Raises:
        ConfigError: no OpenRouter API key is set (and offline mode is off).
    """
    settings = settings or get_settings()
    return build_chat_model(
        settings,
        model=model or settings.default_model,
        temperature=settings.temperature if temperature is None else temperature,
        max_tokens=max_tokens or settings.max_tokens,
        max_retries=max_retries,
    )


def build_embeddings(settings: Settings) -> Embeddings:
    """THE one place an embedding model object is created; callers use `get_embeddings()`.

    Embedding calls are made by LangChain's vector store, not through `invoke_*`, so here the
    SDK is the one retry owner: at most 3 requests of `embedding_timeout_seconds` each.

    Raises:
        ConfigError: not offline and no OpenRouter API key is set.
    """
    if settings.offline_mode:
        return _offline_embeddings(settings)
    if not settings.has_llm_key:
        raise ConfigError("OPENROUTER_API_KEY is not set")

    return OpenAIEmbeddings(
        model=settings.embedding_model,
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        # The length check uses OpenAI's tokenizer, which doesn't know OpenRouter model ids
        # like "openai/text-embedding-3-small". Our chunks are ~500 chars, far below the limit.
        check_embedding_ctx_length=False,
        timeout=settings.embedding_timeout_seconds,
        max_retries=2,
    )


def get_embeddings(settings: Settings | None = None) -> Embeddings:
    """Create the embedding model that turns text into vectors for the knowledge base.

    Raises:
        ConfigError: no OpenRouter API key is set (and offline mode is off).
    """
    return build_embeddings(settings or get_settings())


# ---------------------------------------------------------------- reading provider errors


def _provider_error_body(exc: BaseException) -> dict | None:
    """The error object of a provider that answered HTTP 200 with `{"error": {...}}`.

    OpenRouter reports an upstream failure this way; the client raises ValueError(<dict>).
    """
    if isinstance(exc, ValueError) and exc.args and isinstance(exc.args[0], dict):
        return exc.args[0]
    return None


def _status(exc: BaseException) -> int | None:
    """The HTTP status behind an error (also from a 200 answer that carries an error code)."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    body = _provider_error_body(exc)
    code = body.get("code") if body else None
    return code if isinstance(code, int) else None


def _out_of_credit(exc: BaseException) -> bool:
    """True for "no credit left": a 402, or OpenAI's 429 with the code insufficient_quota."""
    return _status(exc) == 402 or "insufficient_quota" in str(getattr(exc, "body", "") or "")


def _malformed_envelope(exc: BaseException) -> bool:
    """True if the provider's answer wasn't a chat completion at all (no `choices`)."""
    return isinstance(exc, TypeError | KeyError) and "choices" in str(exc)


def _is_transient(exc: BaseException) -> bool:
    """True for failures worth another attempt: no connection, timeouts, 408/409/425/429
    and 5xx. Everything else fails the same way again."""
    if isinstance(exc, _RequestAbandonedError):
        return True
    if _out_of_credit(exc):
        return False
    # APITimeoutError is an APIConnectionError; InternalServerError covers every 5xx.
    if isinstance(exc, openai.APIConnectionError | openai.InternalServerError):
        return True
    if isinstance(exc, httpx.TransportError):
        return True
    status = _status(exc)
    if status is not None:
        return status in (408, 409, 425, 429) or status >= 500
    return _malformed_envelope(exc)


def _retry_after(exc: BaseException) -> float | None:
    """Seconds the provider asked us to wait (`Retry-After` / `Retry-After-Ms`), if any."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    try:
        if (millis := headers.get("retry-after-ms")) is not None:
            return max(0.0, float(millis) / 1000)
        value = headers.get("retry-after")
        if value is None:
            return None
        try:
            return max(0.0, float(value))
        except ValueError:
            wait = parsedate_to_datetime(value) - datetime.now(UTC)
            return max(0.0, wait.total_seconds())
    except (TypeError, ValueError):
        return None  # an unreadable header is no hint


def _is_rate_limit(exc: BaseException | None) -> bool:
    return exc is not None and _status(exc) == 429 and not _out_of_credit(exc)


def _translate(exc: Exception, model: str | None) -> AppError | None:
    """Our typed error for a provider/client failure, or None if we don't know the error.

    The detail text holds the error type and status only: provider messages can be long and
    are kept in the chained original (`raise ... from exc`).
    """
    status = _status(exc)
    detail = f"{type(exc).__name__} (status {status}) for model {model!r}"
    if isinstance(exc, DeadlineExceededError):
        # No time left to wait out a 429: say so, with the provider's hint.
        if _is_rate_limit(exc.__cause__):
            return RateLimitedError(detail, retry_after_seconds=_retry_after(exc.__cause__))
        return None
    if isinstance(exc, AppError):
        return None
    if isinstance(exc, openai.LengthFinishReasonError):
        return OutputTruncatedError(detail)
    if isinstance(exc, openai.ContentFilterFinishReasonError | OpenAIRefusalError):
        return LLMRefusalError(detail)
    if isinstance(exc, ContextOverflowError):
        return LLMInvalidRequestError(detail, user_message=CONTEXT_TOO_LONG_MESSAGE)
    if _out_of_credit(exc):
        return LLMAuthError(detail, user_message=NO_CREDIT_MESSAGE)
    if status == 401:
        return LLMAuthError(detail)
    if status == 403:
        return LLMAuthError(detail, user_message=PERMISSION_MESSAGE)
    if status in (400, 404, 405, 413, 422):
        text = str(exc).lower()
        if status == 404 or any(hint in text for hint in _CAPABILITY_HINTS):
            return ModelConfigError(
                detail,
                user_message=(
                    f"The AI model “{model}” isn't available or can't do this step. "
                    "Choose another model in the settings."
                ),
            )
        return LLMInvalidRequestError(detail)
    if status == 429:
        return RateLimitedError(detail, retry_after_seconds=_retry_after(exc))
    if isinstance(exc, openai.APITimeoutError | httpx.TimeoutException | _RequestAbandonedError):
        return LLMServiceError(detail)  # reachable but too slow: "busy, please retry"
    if isinstance(exc, openai.APIConnectionError | httpx.TransportError):
        return LLMServiceError(detail, user_message=NETWORK_MESSAGE)
    if (status is not None and status >= 500) or _malformed_envelope(exc):
        return LLMServiceError(detail)
    if status is not None:
        return LLMInvalidRequestError(detail)  # another 4xx: the request, not the service
    return None


# ---------------------------------------------------------------- one request, bounded


def _model_name(llm: Any) -> str | None:
    """The model id of a chat model, also when tools are bound to it (`.bound`)."""
    for candidate in (llm, getattr(llm, "bound", None)):
        name = getattr(candidate, "model_name", None)
        if isinstance(name, str) and name:
            return name
    return None


def _usage(answer: Any) -> tuple[int, int]:
    """(input tokens, output tokens) of an answer or of the error that replaced it."""
    if isinstance(answer, dict):
        answer = answer.get("raw")
    if isinstance(answer, AIMessage) and answer.usage_metadata:
        meta = answer.usage_metadata
        return int(meta.get("input_tokens", 0)), int(meta.get("output_tokens", 0))
    usage = getattr(getattr(answer, "completion", None), "usage", None)  # a cut-off answer
    if usage is not None:
        return int(usage.prompt_tokens or 0), int(usage.completion_tokens or 0)
    return _usage_of_rejected_answer(answer)


def _usage_of_rejected_answer(exc: Any) -> tuple[int, int]:
    """Tokens of an answer the client received (HTTP 200) but then rejected with an error,
    e.g. a strict-schema answer that failed validation. It was generated, so it was billed
    and must count towards the budget. LangChain attaches the HTTP response to such errors.
    """
    response = getattr(exc, "response", None)
    if not isinstance(response, httpx.Response) or response.status_code != 200:
        return 0, 0
    try:
        usage = response.json().get("usage") or {}
        return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    except (ValueError, TypeError, AttributeError, RuntimeError):
        return 0, 0  # no readable usage block: nothing to count


def _guarded(request: Callable[[], R], timeout: float) -> R:
    """Run one request on a helper thread and stop waiting once it outlives its timeout.

    The HTTP client's timeout applies to each read, so a provider that keeps sending a few
    bytes could hold a request open far longer. This is the backstop: after `timeout` plus
    a short grace the caller moves on (the request thread ends with its own read timeout).
    The thread runs in a copy of the caller's context, so tracing and token counting work.
    """
    context = contextvars.copy_context()
    outcome: Future = Future()

    def work() -> None:
        try:
            outcome.set_result(context.run(request))
        except BaseException as exc:  # handed to the waiting caller, never swallowed
            outcome.set_exception(exc)

    threading.Thread(target=work, name="llm-request", daemon=True).start()
    try:
        return _wait_for(outcome, timeout + HARD_TIMEOUT_GRACE_SECONDS)
    except FutureTimeoutError:
        if outcome.done():
            raise  # the request itself ended with a timeout error
        raise _RequestAbandonedError(f"request still running after {timeout:.1f}s") from None


def _wait_for(outcome: Future, seconds: float) -> Any:
    """Wait for a request's outcome. Tests replace this to simulate a hung request."""
    return outcome.result(timeout=seconds)


@dataclass
class _Call:
    """One logical model call: its deadline and what is left of its retry allowance."""

    model: str | None
    purpose: Purpose
    deadline: Deadline
    settings: Settings
    retries_left: int
    what: str  # for logs: the schema name, or "chat"


def _new_call(llm: Any, purpose: Purpose, what: str, deadline: Deadline | None) -> _Call:
    settings = get_settings()
    if deadline is None:
        seconds = settings.llm_call_deadline_seconds
        left = budget.remaining_seconds()  # a call never outlives its workflow's time budget
        deadline = Deadline(seconds if left is None else min(seconds, left), clock=_clock)
    return _Call(
        model=_model_name(llm),
        purpose=purpose,
        deadline=deadline,
        settings=settings,
        retries_left=settings.llm_max_attempts - 1,
        what=what,
    )


def _send(call: _Call, request: Callable[[float], R], *, repair: bool = False) -> R:
    """Send one request, retrying transient failures inside the call's deadline.

    `request(timeout)` must pass `timeout` to the client. Every attempt is checked against
    the workflow budget first and counted afterwards, whether it worked or not.

    Raises:
        BudgetExceededError: the workflow's budget is used up (before a request is sent).
        DeadlineExceededError: the call's deadline is used up.
        A typed error from `_translate`, or the original error if we don't know it.
    """
    judge = call.purpose == "judge"
    # Before the deadline is looked at: "out of budget" is the more useful answer of the two.
    budget.check_call(judge=judge, repair=repair)

    def attempt(timeout: float) -> R:
        budget.check_call(judge=judge, repair=repair)
        started = _clock()
        answer: Any = None
        try:
            answer = request(timeout)
            return answer
        except BaseException as exc:
            answer = exc
            raise
        finally:
            tokens_in, tokens_out = _usage(answer)
            budget.record_call(
                call.model,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                latency_ms=int((_clock() - started) * 1000),
                judge=judge,
                repair=repair,
            )

    def on_retry(attempt_number: int, exc: BaseException, wait: float) -> None:
        call.retries_left -= 1
        budget.record_retry(call.model)
        logger.warning(
            "Model request failed (%s, model=%s, %s); attempt %d, retrying in %.1fs",
            call.what,
            call.model,
            safe_error_summary(exc),
            attempt_number,
            wait,
        )

    try:
        return call_with_retries(
            attempt,
            deadline=call.deadline,
            max_attempts=1 + max(0, call.retries_left),
            is_transient=_is_transient,
            attempt_timeout_cap=call.settings.llm_attempt_timeout_seconds,
            retry_after=_retry_after,
            sleep=_sleep,
            on_retry=on_retry,
        )
    except ValidationError:
        raise  # a malformed structured answer: the caller decides about a repair
    except Exception as exc:
        typed = _translate(exc, call.model)
        if typed is None:
            raise
        if isinstance(typed, LLMRefusalError):
            budget.record_refusal(call.model)
        raise typed from exc


# ---------------------------------------------------------------- structured output


def _plan_for(llm: Any, schema: type[BaseModel]) -> StructuredPlan | None:
    """How to ask this model for `schema`, or None for a local stand-in.

    A real provider client (`ChatOpenAI`) must have a capability entry. So must any object
    that names a model from the table. Anything else is a scripted double (tests, offline
    mode) that talks to no provider and is called without provider options.

    Raises:
        ModelConfigError: unknown model, unsupported method, or a schema that can't be strict.
    """
    model = _model_name(llm)
    if not isinstance(llm, ChatOpenAI) and model not in MODEL_CAPABILITIES:
        return None
    plan = structured_plan(model)
    if plan.method == "json_schema" and not plan.strict:
        # The OpenAI client always sends a Pydantic schema as strict; a non-strict JSON
        # schema would need another code path. Refuse rather than send something else.
        raise ModelConfigError(
            f"Model {plan.model!r}: json_schema without strict is not implemented"
        )
    if plan.strict:
        assert_strict_compatible(schema)
    return plan


def _structured_request(
    llm: Any, schema: type[BaseModel], plan: StructuredPlan | None, messages: list[BaseMessage]
) -> Callable[[float], dict]:
    """The function that sends one structured request with a given timeout."""

    def request(timeout: float) -> dict:
        if plan is None:
            return llm.with_structured_output(schema, include_raw=True).invoke(messages)
        options: dict[str, Any] = {"method": plan.method, "include_raw": True}
        if plan.method != "json_mode":
            options["strict"] = plan.strict
        # `timeout` is bound to the model call and reaches the HTTP request (per request,
        # unlike the client's default). Keyword arguments to `.invoke()` would be dropped
        # here: with `include_raw` the first step is a RunnableParallel, which ignores them.
        runnable = llm.with_structured_output(schema, timeout=timeout, **options)
        if isinstance(llm, BaseChatModel):
            return _guarded(lambda: runnable.invoke(messages), timeout)
        return runnable.invoke(messages)

    return request


def _finish_reason(raw: Any) -> str | None:
    if isinstance(raw, AIMessage):
        reason = raw.response_metadata.get("finish_reason")
        return reason if isinstance(reason, str) else None
    return None


def _answer_size(raw: Any) -> int:
    """Characters in a raw answer (for logs: sizes are fine, content is not)."""
    if isinstance(raw, AIMessage):
        calls = sum(len(str(c.get("args", ""))) for c in raw.tool_calls)
        return len(str(raw.content)) + calls
    return len(raw) if isinstance(raw, str) else 0


def _read_structured(
    result: Any, schema: type[T], call: _Call
) -> tuple[T | None, BaseException | None]:
    """(parsed answer, None) or (None, why it isn't valid).

    Raises:
        LLMRefusalError: the model or its content filter declined (repairing can't help).
        OutputTruncatedError: the answer was cut off at the token limit (same again next time).
    """
    if not isinstance(result, dict):
        return None, TypeError("the model client returned no structured result")
    raw, error, parsed = result.get("raw"), result.get("parsing_error"), result.get("parsed")
    finish = _finish_reason(raw)
    refused = isinstance(raw, AIMessage) and bool(raw.additional_kwargs.get("refusal"))
    if refused or finish in _REFUSAL_FINISH_REASONS or isinstance(error, OpenAIRefusalError):
        budget.record_refusal(call.model)
        raise LLMRefusalError(f"{call.what}: model {call.model!r} declined (finish={finish})")
    if error is None and parsed is not None:
        if isinstance(parsed, schema):
            return parsed, None
        try:  # a client that hands back plain data: it must still pass the schema
            return schema.model_validate(parsed), None
        except ValidationError as exc:
            return None, exc
    if finish == "length":
        raise OutputTruncatedError(f"{call.what}: answer of model {call.model!r} was cut off")
    return None, error or ValueError("empty answer")


def invoke_structured(
    llm: BaseChatModel | None,
    schema: type[T],
    messages: list[BaseMessage],
    *,
    purpose: Purpose = "generate",
    deadline: Deadline | None = None,
) -> T:
    """Call the LLM and get back an instance of `schema` (structured output).

    One logical call has one deadline (`llm_call_deadline_seconds`, never more than what is
    left of the workflow's time budget) and at most `llm_max_attempts` requests for
    transient failures plus `llm_max_repairs` repair requests. A repair ("your answer did
    not match the schema, here is the error") uses the same deadline and the same budget.

    Args:
        llm: the chat model (from `get_llm()`, or a fake in tests).
        schema: the Pydantic model the answer must match.
        messages: the prompt, built by a helper in app/agent/prompts.py.
        purpose: "judge" for an LLM fact-check, which the budget caps separately.
        deadline: an existing deadline to stay inside (default: a new one for this call).

    Returns:
        The parsed answer, validated against `schema`.

    Raises:
        ConfigError: no API key (llm is None). LLMAuthError: key, permission or credit.
        ModelConfigError: unknown model, or one that can't do structured output this way.
        LLMInvalidRequestError: the provider rejected the request (e.g. too long).
        LLMRefusalError: the model or its content filter declined to answer.
        OutputTruncatedError: the answer was cut off at the token limit.
        StructuredOutputError: the answer still didn't match the schema after the repair.
        RateLimitedError / LLMServiceError: the provider stayed busy or unreachable.
        DeadlineExceededError: the call ran out of time.
        BudgetExceededError: the workflow's budget is used up.
    """
    if llm is None:
        raise ConfigError("OPENROUTER_API_KEY is not set")
    plan = _plan_for(llm, schema)
    call = _new_call(llm, purpose, schema.__name__, deadline)
    # The prompt the caller's builder just rendered (id and version, never its text), read
    # now because the repair message below is a render of its own.
    prompt = last_render()
    attempt_messages = list(messages)
    repairs = 0
    while True:
        failure: BaseException | None
        raw: Any = None
        try:
            result = _send(
                call, _structured_request(llm, schema, plan, attempt_messages), repair=repairs > 0
            )
        except ValidationError as exc:
            # OpenAI's client parses strict JSON-schema answers itself and raises here, before
            # LangChain could report it as `parsing_error`. Treat both the same way.
            failure = exc
        else:
            parsed, failure = _read_structured(result, schema, call)
            if parsed is not None:
                return parsed
            raw = result.get("raw") if isinstance(result, dict) else None

        budget.record_validation_failure(call.model)
        # Sizes and error types only: the raw answer holds candidate data (docs/SECURITY.md).
        logger.warning(
            "Structured output invalid: schema=%s model=%s prompt=%s method=%s request=%d "
            "error=%s answer_chars=%d finish=%s",
            schema.__name__,
            call.model,
            f"{prompt.prompt_id}@{prompt.version}" if prompt else "unknown",
            plan.method if plan else "double",
            repairs + 1,
            safe_error_summary(failure),
            _answer_size(raw),
            _finish_reason(raw),
        )
        if repairs >= call.settings.llm_max_repairs:
            break
        repairs += 1
        attempt_messages = [*messages, structured_retry_message(str(failure))]

    raise StructuredOutputError(
        f"{schema.__name__} from model {call.model!r} did not validate after {repairs} repair(s)"
    )


# ---------------------------------------------------------------- free-text chat


def _check_chat_model(runnable: Any) -> None:
    """A real provider client must be a known model, and one with tool support if tools
    are bound to it.

    Raises:
        ModelConfigError: unknown model, or tools bound to a model that can't use them.
    """
    client = getattr(runnable, "bound", runnable)
    if not isinstance(client, ChatOpenAI):
        return
    if "tools" in (getattr(runnable, "kwargs", None) or {}):
        require_tools(client.model_name)
    else:
        capability_for(client.model_name)


def invoke_chat(
    runnable: Any, messages: list[BaseMessage], *, deadline: Deadline | None = None
) -> AIMessage:
    """Call a chat model (usually with tools bound) and return its message.

    This is the one place where a free-text answer is allowed: the copilot's reply to the user,
    or its tool calls, which LangChain already parses into structured `tool_calls`. Same
    deadline, retry and budget rules as `invoke_structured`, without the schema repair.

    Raises:
        ConfigError: no API key (runnable is None). LLMAuthError: key, permission or credit.
        ModelConfigError: unknown model, or tools bound to a model without tool support.
        LLMInvalidRequestError: the provider rejected the request (e.g. too long).
        LLMRefusalError: the model or its content filter declined to answer.
        RateLimitedError / LLMServiceError: the provider stayed busy or unreachable.
        DeadlineExceededError / BudgetExceededError: out of time or out of budget.
    """
    if runnable is None:
        raise ConfigError("OPENROUTER_API_KEY is not set")
    _check_chat_model(runnable)
    call = _new_call(runnable, "generate", "chat", deadline)

    def request(timeout: float) -> Any:
        if isinstance(runnable, Runnable):
            # Keyword arguments reach the model call here (a model or a tool binding).
            return _guarded(lambda: runnable.invoke(messages, timeout=timeout), timeout)
        return runnable.invoke(messages)  # a scripted double

    answer = _send(call, request)
    if isinstance(answer, AIMessage):
        refused = bool(answer.additional_kwargs.get("refusal"))
        if refused or _finish_reason(answer) in _REFUSAL_FINISH_REASONS:
            budget.record_refusal(call.model)
            raise LLMRefusalError(f"chat: model {call.model!r} declined to answer")
    return answer
