# What: the typed errors of job discovery.
# Why: each tells the user what they can do next, and the API turns it into the common error
#      shape (app/api/errors.py) with a stable `code`.
# Used by: app/discovery/adapters/*, app/discovery/service.py, app/discovery/alerts.py,
#          app/tools/job_search.py.

from datetime import datetime

from app.utils.errors import AppError, ExternalServiceError


class ProviderRateLimitedError(ExternalServiceError):
    """A job source kept answering 429 until the bounded retries ran out, or is still inside
    the back-off it asked for. `retry_at` is when the next request is allowed."""

    user_message = "The job source is limiting requests right now. Please try again later."
    code = "provider_rate_limited"
    http_status = 429
    retryable = True

    def __init__(
        self, detail: str = "", user_message: str | None = None, retry_at: datetime | None = None
    ) -> None:
        self.retry_at = retry_at
        super().__init__(detail, user_message)


class ProviderUnavailableError(ExternalServiceError):
    """A job source timed out, refused the connection or answered with an error status."""

    user_message = "The job source isn't reachable right now. Please try again later."
    code = "provider_unavailable"
    http_status = 503
    retryable = True


class LinkUnavailableError(AppError):
    """The listing has no link that passed validation, so there is nothing to open."""

    user_message = (
        "This listing has no link that could be verified. Search for the role on the "
        "source's website instead."
    )
    code = "link_not_available"
    http_status = 409
    retryable = False


class AlertsNotEnabledError(AppError):
    """The user has not opted in to importing this portal's job-alert emails."""

    user_message = "Importing job alerts from this portal is switched off in the source setup."
    code = "alerts_not_enabled"
    http_status = 409
    retryable = False


class FixturesOnlyOfflineError(AppError):
    """Synthetic fixtures may only be imported in offline mode, so they never mix with real
    data by accident."""

    user_message = (
        "Sample alert emails can only be imported in offline mode (JOBCOPILOT_OFFLINE=true)."
    )
    code = "fixtures_only_offline"
    http_status = 409
    retryable = False


class BoardNotFoundError(AppError):
    """Greenhouse has no public job board with this token."""

    user_message = "Greenhouse has no public job board with this name."
    code = "board_not_found"
    http_status = 422
    retryable = False


class NotConfiguredError(AppError):
    """The source needs a key that the server doesn't have (Adzuna without ADZUNA_APP_ID and
    ADZUNA_APP_KEY)."""

    user_message = "Not configured: the server has no Adzuna key. See Job sources for setup."
    code = "source_not_configured"
    http_status = 409
    retryable = False


class MonthlyLimitReachedError(AppError):
    """The source's monthly call budget is used up; it is asked again next month."""

    user_message = "Monthly limit reached: Adzuna is asked again from the 1st of next month."
    code = "monthly_limit_reached"
    http_status = 429
    retryable = False
