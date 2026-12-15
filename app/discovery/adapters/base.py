# What: what every provider adapter shares: the normalised listing (`RawListing`), the result
#       of one fetch (`FetchResult`), and `get_json`, the one bounded HTTP GET.
# Why: each provider call has ONE retry owner (`call_with_retries`), a bounded number of
#      attempts and an end-to-end deadline; every attempt's timeout comes from what is left of
#      it, and a 429 `Retry-After` is honoured (review finding 2.C). A fetch never raises for
#      an expected provider problem: it returns what it has (fresh, cached or nothing) with a
#      status the user can read, so one failing source can't hide the others' results.
# Used by: app/discovery/adapters/arbeitnow.py, app/discovery/adapters/greenhouse.py.

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from app.config import PROJECT_ROOT
from app.utils.deadline import Deadline, DeadlineExceededError, call_with_retries
from app.utils.errors import AppError, ExternalServiceError

FIXTURE_DIR = PROJECT_ROOT / "data" / "fixtures" / "discovery"
USER_AGENT = "job-copilot/1.0 (job discovery)"
ATTEMPT_TIMEOUT_SECONDS = 10.0
MAX_ATTEMPTS = 3
MAX_RESPONSE_BYTES = 40 * 1024 * 1024  # a large company board with full descriptions
DEFAULT_BACKOFF_SECONDS = 60.0  # after a 429 without Retry-After
MAX_BACKOFF_SECONDS = 3_600.0

ClientFactory = Callable[[], httpx.Client]
Clock = Callable[[], float]
Now = Callable[[], datetime]
Sleep = Callable[[float], None]


def utc_now() -> datetime:
    return datetime.now(UTC)


def default_client() -> httpx.Client:
    """The HTTP client for provider feeds: no redirects (the endpoints are fixed)."""
    return httpx.Client(follow_redirects=False, headers={"User-Agent": USER_AGENT})


class FeedFormatError(ExternalServiceError):
    """The provider answered, but not with the documented shape (or with far too much)."""

    user_message = "The job source sent an answer I couldn't read. Please try again later."
    code = "provider_bad_response"
    retryable = True


@dataclass(frozen=True)
class RawListing:
    """One posting from a provider, normalised. Text fields are plain text, still untrusted."""

    provider: str
    provider_job_id: str
    title: str
    scope: str = ""
    company: str | None = None
    location: str | None = None
    remote: str = "unknown"
    seniority: str | None = None
    language: str | None = None
    language_source: str | None = None
    posted_at: datetime | None = None
    description: str = ""
    tags: tuple[str, ...] = ()
    canonical_url: str | None = None
    apply_url: str | None = None
    link_status: str = "ok"
    data_origin: str = "live"
    # Salary only when the provider states it (never a prediction).
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    # The criteria place a radius search was made around (Adzuna, Bundesagentur), so a result
    # in a nearby town still matches that place.
    near: str | None = None


@dataclass
class FetchResult:
    """What one source returned for one fetch.

    status:
      ok            fresh data (or a cache entry younger than the cache time)
      partial       the first page(s) arrived, a later one failed: `listings` is what arrived
      rate_limited  the provider said 429: `listings` are the last cached ones (may be empty)
      stale         the provider failed otherwise: `listings` are the last cached ones
      failed        nothing to show
    """

    source: str
    scope: str = ""
    status: str = "ok"
    listings: list[RawListing] = field(default_factory=list)
    message: str = ""  # safe to show, e.g. "Rate limited; showing cached results from …"
    fetched_at: datetime | None = None  # age of the oldest data in `listings`
    from_cache: bool = False
    pages: int = 0
    backoff_until: datetime | None = None
    data_origin: str = "live"
    label: str | None = None  # Greenhouse: the company name
    # The typed error behind any status other than "ok" (kept also when cached or partial
    # listings are shown): ProviderRateLimitedError, ProviderUnavailableError,
    # DeadlineExceededError, FeedFormatError or BoardNotFoundError. Never raised by `fetch`.
    error: AppError | None = None

    @property
    def has_data(self) -> bool:
        return self.status in ("ok", "partial") or bool(self.listings)

    @property
    def error_code(self) -> str | None:
        """The stable code of `error` ("provider_rate_limited", "board_not_found", …)."""
        return self.error.code if self.error is not None else None

    def raise_if_empty(self) -> None:
        """For callers that want an exception instead of a status: raise the typed error
        when the source delivered nothing to show."""
        if self.error is not None and not self.listings:
            raise self.error


def is_transient(exc: BaseException) -> bool:
    """Worth another attempt: timeouts, connection errors, rate limits and server errors."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def retry_after_seconds(exc: BaseException, now: Now = utc_now) -> float | None:
    """The wait a 429/503 asked for in `Retry-After` (seconds or an HTTP date), else None."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    value = exc.response.headers.get("Retry-After", "").strip()
    if not value:
        return None
    if value.isdigit():
        return min(float(value), MAX_BACKOFF_SECONDS)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return min(max(0.0, (when - now()).total_seconds()), MAX_BACKOFF_SECONDS)


def rate_limit_cause(exc: BaseException) -> httpx.HTTPStatusError | None:
    """The 429 behind an error (also when the deadline ended while waiting to retry it)."""
    current: BaseException | None = exc
    for _ in range(3):
        if isinstance(current, httpx.HTTPStatusError) and current.response.status_code == 429:
            return current
        current = current.__cause__ if current is not None else None
    return None


def status_code(exc: BaseException) -> int | None:
    return exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None


def typed_error(name: str, exc: BaseException) -> AppError:
    """The typed error for a failed fetch that was not a rate limit.

    Our own typed errors (deadline, unreadable answer) pass through; a transport or status
    error becomes ProviderUnavailableError. The detail names the error type and status only,
    never the response body.
    """
    from app.discovery.errors import ProviderUnavailableError

    if isinstance(exc, AppError):
        return exc
    code = status_code(exc)
    detail = f"{name}: {type(exc).__name__}" + (f" (HTTP {code})" if code else "")
    return ProviderUnavailableError(detail)


def get_json(
    client_factory: ClientFactory,
    url: str,
    params: dict[str, str | int] | None,
    *,
    deadline: Deadline,
    sleep: Sleep = time.sleep,
    now: Now = utc_now,
    max_attempts: int = MAX_ATTEMPTS,
    headers: dict[str, str] | None = None,
) -> Any:
    """GET a provider's fixed endpoint and parse JSON, within the deadline.

    One owner for retries: up to `max_attempts` on timeouts, connection errors, 429 and 5xx;
    other statuses raise at once. The body is read in chunks, so a slow or endless answer is
    cut off when the budget or the size limit is reached.

    Raises:
        httpx.HTTPError: the last transport or status error.
        DeadlineExceededError: the budget ran out.
        FeedFormatError: not JSON, or more than MAX_RESPONSE_BYTES.
    """

    def attempt(timeout: float) -> Any:
        with (
            client_factory() as client,
            client.stream("GET", url, params=params, headers=headers, timeout=timeout) as response,
        ):
            response.raise_for_status()
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise FeedFormatError(f"{url}: answer larger than {MAX_RESPONSE_BYTES} bytes")
                if deadline.expired:
                    raise DeadlineExceededError(f"{url}: deadline ended while reading")
                chunks.append(chunk)
        try:
            return json.loads(b"".join(chunks))
        except ValueError as exc:
            raise FeedFormatError(f"{url}: answer is not JSON") from exc

    return call_with_retries(
        attempt,
        deadline=deadline,
        max_attempts=max_attempts,
        is_transient=is_transient,
        attempt_timeout_cap=ATTEMPT_TIMEOUT_SECONDS,
        retry_after=lambda exc: retry_after_seconds(exc, now),
        sleep=sleep,
    )


def load_fixture(name: str) -> Any:
    """A committed synthetic feed from data/fixtures/discovery/ (offline mode, tests).

    Raises:
        FileNotFoundError: no such fixture.
    """
    path = (FIXTURE_DIR / name).resolve()
    if FIXTURE_DIR.resolve() not in path.parents:
        raise FileNotFoundError(name)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def clock_time(when: datetime | None) -> str:
    """ "2026-12-01 16:40 UTC" for status messages."""
    return when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if when else "an earlier fetch"
