# What: the app's own exception types, each carrying a friendly message for the user.
# Why: the UI must never show a stack trace. Code raises these, and the
#      UI shows `user_message` while the technical details go to the log.
#      `friendly_message()` also translates raw library errors (no internet, rejected key,
#      too many steps) that reach the UI without being wrapped first.
# Used by: app/agent/llm.py, app/db/repo.py, the graph nodes, app/tools/*, guards, services
#          and UI pages.

import httpx
import openai
from langgraph.errors import GraphRecursionError

NETWORK_MESSAGE = "I can't reach the AI service. Please check your internet connection, then retry."
KEY_REJECTED_MESSAGE = "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in .env."
PERMISSION_MESSAGE = (
    "OpenRouter refused this request for your API key (no permission for the model, or a "
    "limit on the key). Check the key's settings on openrouter.ai."
)
NO_CREDIT_MESSAGE = (
    "OpenRouter says the account has no credit left for this request. Add credit or choose a "
    "cheaper model, then retry."
)
RECURSION_MESSAGE = (
    "I stopped because this needed too many steps. Your progress is saved; please retry or "
    "ask for something smaller."
)


class AppError(Exception):
    """Base class for all expected errors. `user_message` is safe to show in the UI."""

    user_message: str = "Something went wrong. Please try again."
    # For API responses and run records: a stable machine-readable code, the HTTP status,
    # and whether repeating the same request can succeed without the user changing anything.
    code: str = "internal_error"
    http_status: int = 500
    retryable: bool = False

    def __init__(self, detail: str = "", user_message: str | None = None) -> None:
        super().__init__(detail or self.user_message)
        if user_message is not None:
            self.user_message = user_message


class ConfigError(AppError):
    """A required setting (usually an API key) is missing or invalid."""

    code = "configuration_error"
    http_status = 503
    retryable = False

    user_message = (
        "The OpenRouter API key is missing. Set `OPENROUTER_API_KEY` in the `.env` file "
        "and restart the app."
    )


class EmbeddingMismatchError(ConfigError):
    """The knowledge base was built with a different embedding model than the one in use.

    Vectors of different lengths can't be compared, so Chroma refuses every search and every
    insert. Typical cause: one data folder used both in offline mode and with a real key.
    """

    code = "embedding_mismatch"

    user_message = (
        "Your documents were indexed with a different embedding model than the one the app "
        "uses now. Delete your documents and upload them again (Memory → Documents), or keep "
        "offline mode in its own data folder."
    )


class LLMServiceError(AppError):
    """The AI service timed out, was rate limited or returned a server error."""

    code = "ai_service_unavailable"
    http_status = 503
    retryable = True

    user_message = "The AI service is busy, please retry."


class StructuredOutputError(AppError):
    """The LLM's answer did not match the expected Pydantic model, even after a retry."""

    code = "ai_output_invalid"
    http_status = 502
    retryable = True

    user_message = "The AI gave an answer I couldn't understand. Please try again."


class OutputTruncatedError(StructuredOutputError):
    """The answer hit the model's output-token limit and was cut off mid-way.

    Asking again with the same limit is cut off the same way, so it is not retryable as is.
    """

    code = "ai_output_truncated"
    http_status = 502
    retryable = False

    user_message = (
        "The AI's answer was cut off because it reached the length limit. Shorten the input "
        "or raise the max tokens in the settings, then try again."
    )


class LLMInvalidRequestError(AppError):
    """The AI provider rejected the request itself (HTTP 400/413/422): too long or malformed.

    Sending the same request again fails the same way, so it is never retried.
    """

    code = "ai_request_rejected"
    http_status = 502
    retryable = False

    user_message = (
        "The AI service rejected this request, most likely because the text is too long. "
        "Shorten the input and try again."
    )


class LLMAuthError(ConfigError):
    """The AI provider rejected the API key (401), the key's permissions (403) or its credit
    (402). A `ConfigError`, because only a change of configuration fixes it."""

    code = "ai_auth_failed"
    http_status = 503
    retryable = False

    user_message = KEY_REJECTED_MESSAGE


class ModelConfigError(ConfigError):
    """The configured model is unknown to the provider or to our capability table, or it
    lacks a capability the step needs (e.g. structured output). Never silently replaced."""

    code = "model_configuration_error"
    http_status = 503
    retryable = False

    user_message = (
        "The selected AI model isn't available for this step. Choose another model in the "
        "settings and try again."
    )


class LLMRefusalError(AppError):
    """The model or the provider's content filter declined to answer. Not retried."""

    code = "ai_refused"
    http_status = 422
    retryable = False

    user_message = (
        "The AI model declined to answer this request (its content filter stepped in). "
        "Nothing was changed. Rephrase the input or choose another model."
    )


class RateLimitedError(LLMServiceError):
    """The provider kept answering "too many requests" until our retry budget ran out.

    `retry_after_seconds` is the provider's own hint, when it sent one.
    """

    code = "ai_rate_limited"
    http_status = 429
    retryable = True

    user_message = "The AI service is rate limiting requests. Please wait a moment and retry."

    def __init__(
        self,
        detail: str = "",
        user_message: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.retry_after_seconds = retry_after_seconds
        if user_message is None and retry_after_seconds is not None:
            user_message = (
                "The AI service is rate limiting requests. Please retry in about "
                f"{max(1, round(retry_after_seconds))} seconds."
            )
        super().__init__(detail, user_message)


class DeadlineExceededError(AppError):
    """The operation used up its time budget (attempts, waits and time inside requests)."""

    user_message = "This took too long and was stopped. Finished steps are saved; please retry."
    code = "deadline_exceeded"
    http_status = 504
    retryable = True


class BudgetExceededError(AppError):
    """A workflow reached one of its limits (model calls, tokens, cost, time, repairs, …).

    `limit` names the limit that was hit and `preserved` lists what is already saved, so the
    user knows the stopping point. Continuing is a new user action with a new budget.
    """

    code = "budget_exceeded"
    http_status = 429
    retryable = True

    user_message = (
        "This action reached its usage limit and was stopped. Finished steps are saved; "
        "continue to pick up from there."
    )

    def __init__(
        self,
        detail: str = "",
        user_message: str | None = None,
        limit: str = "",
        preserved: list[str] | None = None,
    ) -> None:
        self.limit = limit
        self.preserved = list(preserved or [])
        super().__init__(detail, user_message)


class FetchError(AppError):
    """A job URL could not be downloaded or read."""

    code = "fetch_failed"
    http_status = 502
    retryable = True

    user_message = "I couldn't read that page. Please paste the job text instead."


class GuardBlockedError(AppError):
    """An input guard rejected the input (too long, off-topic, injection, unsafe URL)."""

    code = "input_blocked"
    http_status = 422
    retryable = False

    user_message = "This input can't be processed. Please check it and try again."


class DocumentError(AppError):
    """An uploaded document is not allowed (type, size) or has no readable text."""

    code = "document_rejected"
    http_status = 422
    retryable = False

    user_message = "This document can't be added. Use PDF, DOCX, TXT or MD files up to 5 MB."


class ExternalServiceError(AppError):
    """An outside service (Tavily, Arbeitnow) is down, rejected the key or returned nothing."""

    code = "external_service_unavailable"
    http_status = 503
    retryable = True

    user_message = "That service isn't available right now. Please try again later."


class SearchAuthError(ConfigError):
    """The web search provider (Tavily) rejected the API key or the plan's permissions."""

    code = "search_auth_failed"
    http_status = 503
    retryable = False

    user_message = "The web search key was rejected. Check TAVILY_API_KEY in .env."


class SearchRequestError(ExternalServiceError):
    """The web search provider rejected the query itself (HTTP 400/422). Not retried."""

    code = "search_request_rejected"
    http_status = 502
    retryable = False

    user_message = "The web search couldn't run this query. Please try different wording."


class SearchRateLimitedError(ExternalServiceError):
    """The web search provider kept answering "too many requests" (or the plan is used up)."""

    code = "search_rate_limited"
    http_status = 429
    retryable = True

    user_message = "Web search is rate limited right now. Please wait a moment and retry."

    def __init__(
        self,
        detail: str = "",
        user_message: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(detail, user_message)


class InvalidInputError(AppError):
    """User input (or data about to be saved) broke a validation rule (app/validation/).

    `errors` maps each wrong field to its message, so a form can show it under the field;
    `user_message` sums them up for places that show one message (a toast, the copilot).
    """

    code = "invalid_input"
    http_status = 422
    retryable = False

    user_message = "Some of the details aren't valid. Please check them and try again."

    def __init__(self, errors: dict[str, str], user_message: str | None = None) -> None:
        self.errors = errors
        summary = " ".join(errors.values()) if errors else None
        super().__init__(f"Invalid input: {errors}", user_message or summary)


class NotFoundError(AppError):
    """A database record (job, draft, ...) does not exist."""

    code = "not_found"
    http_status = 404
    retryable = False

    user_message = "That item no longer exists. It may have been deleted."


class ReviewRequiredError(AppError):
    """Something derived from a user's feedback is not fit to be shared yet: a regression
    case still shows an identifier (app/services/regression_cases.py).

    `problems` maps each text field to the KINDS of identifier found in it ("email",
    "person", …), never to the values, so the error is safe to log and to print.
    """

    code = "review_required"
    http_status = 409
    retryable = False

    user_message = (
        "This case still contains something that looks like a personal identifier. Check "
        "the fields named below, fix or reject the case, and review it again."
    )

    def __init__(
        self,
        detail: str = "",
        user_message: str | None = None,
        problems: dict[str, list[str]] | None = None,
    ) -> None:
        self.problems = problems or {}
        super().__init__(detail, user_message)


def _library_message(exc: BaseException) -> str | None:
    """A friendly message for well-known errors from the libraries we use, else None."""
    # Order matters: APITimeoutError is a subclass of APIConnectionError.
    if isinstance(exc, openai.APITimeoutError | openai.RateLimitError | openai.InternalServerError):
        return LLMServiceError.user_message
    if isinstance(exc, openai.APIConnectionError | httpx.ConnectError | httpx.TimeoutException):
        return NETWORK_MESSAGE
    if isinstance(exc, openai.AuthenticationError):
        return KEY_REJECTED_MESSAGE
    if isinstance(exc, openai.PermissionDeniedError):
        return PERMISSION_MESSAGE
    if isinstance(exc, openai.NotFoundError):
        return ModelConfigError.user_message
    if isinstance(exc, openai.BadRequestError | openai.UnprocessableEntityError):
        return LLMInvalidRequestError.user_message
    if isinstance(exc, openai.LengthFinishReasonError):
        return OutputTruncatedError.user_message
    if isinstance(exc, openai.ContentFilterFinishReasonError):
        return LLMRefusalError.user_message
    if isinstance(exc, GraphRecursionError):
        return RECURSION_MESSAGE
    return None


def friendly_message(exc: BaseException) -> str:
    """Return a message that is safe to show the user for any exception.

    Args:
        exc: the exception that was caught.

    Returns:
        The exception's `user_message` if it is an `AppError`; a specific message for known
        library errors (also when they are the `__cause__` of another error, e.g. inside a
        tool); otherwise a generic message. Never a stack trace.
    """
    current: BaseException | None = exc
    for _ in range(3):  # look a few links down the "raise ... from ..." chain
        if current is None:
            break
        if isinstance(current, AppError):
            return current.user_message
        if (message := _library_message(current)) is not None:
            return message
        current = current.__cause__
    return AppError.user_message
