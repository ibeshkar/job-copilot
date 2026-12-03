# What: the typed errors of the web API's workflows that are not about bad input or a broken
#       provider: the request doesn't fit the current state (HTTP 409), a feature isn't set up
#       on this server (503), an upload is too large (413), or a background action failed.
# Why: the web client decides what to offer from `code`: reload the snapshot on a conflict,
#      show "review again" when an approval is missing, offer Retry only when `retryable`.
#      They live here (not in app/utils/errors.py) because only the API-facing services
#      raise them.
# Used by: app/services/draft_approval.py, workspace.py, documents.py, chat_api.py,
#          app/api/routers/*.

from app.utils.errors import AppError


class ConflictError(AppError):
    """The request is valid but doesn't fit the current state. Reload and decide again."""

    user_message = "This changed in the meantime. Please reload and try again."
    code = "conflict"
    http_status = 409
    retryable = False


class NotWaitingError(ConflictError):
    """The workflow is not waiting for this decision (already answered, or another step)."""

    user_message = "This job isn't waiting for this review anymore."
    code = "not_waiting"


class StaleRevisionError(ConflictError):
    """The decision names a draft revision that is no longer the newest one."""

    user_message = (
        "The draft changed after you opened it. Please look at the newest version and decide again."
    )
    code = "stale_revision"


class ApprovalRequiredError(ConflictError):
    """The action relies on an approved draft, and this revision is not the approved one."""

    user_message = "Please review and approve this version of the draft first."
    code = "approval_required"


class ApprovalChangedError(ConflictError):
    """The chat's pending approval is not the one the user was shown."""

    user_message = (
        "The request waiting for your approval has changed. Please look at it again before "
        "you decide."
    )
    code = "approval_changed"


class SetupIncompleteError(ConflictError):
    """Profile or documents are missing, so an analysis can only fail."""

    user_message = "Please set up your profile and upload your CV first."
    code = "setup_incomplete"


class BusyError(ConflictError):
    """Another action on the same thing is still running."""

    user_message = "I'm still working on the previous step. Please wait for it to finish."
    code = "busy"
    retryable = True


class FeatureUnavailableError(AppError):
    """The feature needs a key or integration this server doesn't have."""

    user_message = "This feature isn't set up on this server."
    code = "feature_unavailable"
    http_status = 503
    retryable = False


class PayloadTooLargeError(AppError):
    """An upload is larger than the server accepts."""

    user_message = "That upload is too large."
    code = "payload_too_large"
    http_status = 413
    retryable = False


class ConfirmationRequiredError(AppError):
    """A destructive request came without its typed confirmation."""

    user_message = 'Please type "DELETE" to confirm.'
    code = "confirmation_required"
    http_status = 422
    retryable = False


class ActionFailedError(AppError):
    """A background action reported a failure as a message (see `error_for_message`)."""

    user_message = "That didn't work. Please try again."
    code = "action_failed"
    http_status = 500
    retryable = True


def _known_errors() -> dict[str, type[AppError]]:
    """{default user message: error class} for every AppError subclass that is loaded."""
    found: dict[str, type[AppError]] = {}
    pending = [AppError]
    while pending:
        cls = pending.pop()
        for sub in cls.__subclasses__():
            pending.append(sub)
            message = sub.__dict__.get("user_message")
            if isinstance(message, str):
                found.setdefault(message, sub)
    return found


def error_for_message(message: str, *, code: str | None = None, retryable: bool | None = None):
    """The typed error for a failure a service reported only as a user message.

    Older service functions return `RunResult(ok=False, message=…)`. If the message is the
    default message of a known error class (e.g. "The AI service is busy, please retry."),
    that class's code and retry flag are used; otherwise it is a generic `action_failed`.
    `code` and `retryable`, when the service did report them, win.

    Example: error_for_message("The AI service is busy, please retry.").code
        → "ai_service_unavailable"
    """
    cls = _known_errors().get(message, ActionFailedError)
    try:
        error = cls(message, user_message=message)
    except TypeError:  # a subclass with its own constructor (InvalidInputError)
        error = ActionFailedError(message, user_message=message)
    if code:
        error.code = code
    if retryable is not None:
        error.retryable = retryable
    return error
