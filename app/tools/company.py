# What: the `research_company` tool: searches the web (Tavily) for a company's products,
#       culture, tech stack and news, and returns the snippets marked as untrusted content.
#       Also `search_news()`: a dated news search whose items older than 12 months are dropped
#       in Python (`filter_recent`), so old news is never shown as "recent".
# Why: tailoring an application needs facts about the company. Web text can contain anything,
#      including prompt injections, so it is always wrapped in <untrusted_web_content> tags.
#      The Tavily request follows the app's outbound-call rules (docs/RELIABILITY.md): one
#      retry owner (this module), a deadline that covers attempts and waits, a timeout per
#      request taken from what is left of it, and typed errors, so "nothing found" is never
#      confused with "the search failed".
# Used by: app/tools/registry.py (copilot chat), app/services/company.py (Company tab),
#          app/tools/salary.py (salary searches through `web_search`).

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.agent import budget
from app.agent.prompts import TOOL_DESCRIPTIONS, wrap
from app.config import get_settings
from app.utils.deadline import Deadline, call_with_retries
from app.utils.errors import (
    NETWORK_MESSAGE,
    ConfigError,
    DeadlineExceededError,
    ExternalServiceError,
    SearchAuthError,
    SearchRateLimitedError,
    SearchRequestError,
)
from app.utils.logging import get_logger

logger = get_logger(__name__)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
SEARCH_UNAVAILABLE_MESSAGE = "Web search isn't available right now. Please try again later."
SEARCH_QUOTA_MESSAGE = (
    "The web search plan's quota is used up. Check your Tavily account, then try again."
)
# Tavily's own status codes for "the plan's limit is reached" (not a short-lived rate limit).
_QUOTA_STATUSES = (432, 433)
# Replaced by a fake clock in tests, so no test really waits.
_clock: Callable[[], float] = time.monotonic
_sleep: Callable[[float], None] = time.sleep

MAX_RESULTS = 5
SNIPPET_CHARS = 600
NEWS_MAX_AGE_DAYS = 365
NO_KEY_MESSAGE = "Company research needs a Tavily API key. Set TAVILY_API_KEY in .env."


@dataclass
class WebResult:
    """One web search hit."""

    title: str
    url: str
    content: str
    published: str | None = None  # ISO date ("2026-05-02"), only from the news search


class ResearchCompanyArgs(BaseModel):
    company: str = Field(description="Company name, e.g. 'Lumen Health'")
    focus: str | None = Field(
        default=None, description="Optional topic, e.g. 'tech stack' or 'recent news'"
    )


class _TavilyStatusError(Exception):
    """Tavily answered with an HTTP error status (internal; becomes a typed error)."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(f"Tavily answered HTTP {response.status_code}")
        self.status_code = response.status_code
        self.retry_after = _seconds(response.headers.get("retry-after"))


def _seconds(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value is not None else None
    except ValueError:
        return None


def _http_client() -> httpx.Client:
    """The HTTP client for one search. Tests replace this with a client on a mock transport."""
    return httpx.Client()


def _is_transient(exc: BaseException) -> bool:
    """Worth another attempt: no connection, a timeout, 408/429 or a 5xx."""
    if isinstance(exc, _TavilyStatusError):
        return exc.status_code in (408, 429) or exc.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def _search_error(exc: BaseException) -> Exception:
    """The typed error for a failed search."""
    if isinstance(exc, DeadlineExceededError):
        cause = exc.__cause__
        if isinstance(cause, _TavilyStatusError) and cause.status_code == 429:
            return SearchRateLimitedError(str(cause), retry_after_seconds=cause.retry_after)
        return ExternalServiceError(str(exc), user_message=SEARCH_UNAVAILABLE_MESSAGE)
    if isinstance(exc, _TavilyStatusError):
        if exc.status_code in (401, 403):
            return SearchAuthError(str(exc))
        if exc.status_code in _QUOTA_STATUSES:
            return SearchRateLimitedError(str(exc), user_message=SEARCH_QUOTA_MESSAGE)
        if exc.status_code == 429:
            return SearchRateLimitedError(str(exc), retry_after_seconds=exc.retry_after)
        if exc.status_code < 500:
            return SearchRequestError(str(exc))
        return ExternalServiceError(str(exc), user_message=SEARCH_UNAVAILABLE_MESSAGE)
    if isinstance(exc, httpx.TimeoutException):
        return ExternalServiceError("Tavily timed out", user_message=SEARCH_UNAVAILABLE_MESSAGE)
    if isinstance(exc, httpx.TransportError):
        return ExternalServiceError(
            f"Tavily unreachable: {type(exc).__name__}",
            user_message=NETWORK_MESSAGE.replace("the AI service", "the web search"),
        )
    return ExternalServiceError(
        f"Tavily failed: {type(exc).__name__}", user_message=SEARCH_UNAVAILABLE_MESSAGE
    )


def _tavily_search(
    query: str,
    max_results: int,
    include_domains: list[str] | None = None,
    topic: str = "general",
    time_range: str | None = None,
) -> dict:
    """Call Tavily's search API and return its raw answer. Tests replace this function.

    One search has `search_deadline_seconds` in total (never more than what is left of the
    running workflow's time budget) and at most `search_max_attempts` requests; each request
    gets its timeout from what is left. `{"results": []}` means Tavily answered and found
    nothing; every failure is raised.

    Raises:
        ConfigError: no Tavily key. SearchAuthError: the key was rejected (401/403).
        SearchRequestError: Tavily rejected the query (400/422); not retried.
        SearchRateLimitedError: still rate limited after the retries, or the plan is used up.
        ExternalServiceError: timeouts, no connection, 5xx or an unreadable answer.
    """
    settings = get_settings()
    if settings.offline_mode:  # synthetic fixture results, no request (app/offline/web.py)
        from app.offline.web import search as offline_search

        return offline_search(query, max_results, include_domains, topic, time_range)
    key = settings.tavily_api_key
    if key is None or not key.get_secret_value().strip():  # unset, or left empty in .env
        raise ConfigError("TAVILY_API_KEY is not set", user_message=NO_KEY_MESSAGE)
    payload: dict = {"query": query, "max_results": max_results, "topic": topic}
    if time_range:
        payload["time_range"] = time_range
    if include_domains:
        payload["include_domains"] = include_domains
    headers = {"Authorization": f"Bearer {key.get_secret_value()}"}

    seconds = settings.search_deadline_seconds
    left = budget.remaining_seconds()
    deadline = Deadline(seconds if left is None else min(seconds, left), clock=_clock)

    def attempt(timeout: float) -> dict:
        with _http_client() as client:
            response = client.post(
                TAVILY_SEARCH_URL, json=payload, headers=headers, timeout=timeout
            )
        if response.status_code != 200:
            raise _TavilyStatusError(response)
        return response.json()

    def on_retry(attempt_number: int, exc: BaseException, wait: float) -> None:
        logger.warning(
            "Web search failed (%s), attempt %d, retrying in %.1fs",
            type(exc).__name__ + f"/{getattr(exc, 'status_code', '-')}",
            attempt_number,
            wait,
        )

    try:
        answer = call_with_retries(
            attempt,
            deadline=deadline,
            max_attempts=settings.search_max_attempts,
            is_transient=_is_transient,
            attempt_timeout_cap=settings.search_attempt_timeout_seconds,
            retry_after=lambda exc: getattr(exc, "retry_after", None),
            sleep=_sleep,
            on_retry=on_retry,
        )
    except (_TavilyStatusError, httpx.HTTPError, DeadlineExceededError, ValueError) as exc:
        # ValueError: a 200 answer that isn't JSON. The original error is not chained on
        # purpose: an httpx error's text can include the request URL and headers.
        raise _search_error(exc) from None
    if not isinstance(answer, dict) or not isinstance(answer.get("results", []), list):
        raise ExternalServiceError(
            "Tavily returned an unexpected answer", user_message=SEARCH_UNAVAILABLE_MESSAGE
        )
    return answer


def web_search(
    query: str, max_results: int = MAX_RESULTS, include_domains: list[str] | None = None
) -> list[WebResult]:
    """Search the web with Tavily, optionally only on some sites, e.g. ["arbeitsagentur.de"].

    Raises:
        ConfigError: no Tavily key.
        ExternalServiceError: Tavily failed.
    """
    if include_domains:
        raw = _tavily_search(query, max_results, include_domains)
    else:
        raw = _tavily_search(query, max_results)
    return [
        WebResult(
            title=str(r.get("title", "")),
            url=str(r.get("url", "")),
            content=str(r.get("content", ""))[:SNIPPET_CHARS],
        )
        for r in raw.get("results", [])[:max_results]
    ]


def search_company(company: str, focus: str | None = None) -> list[WebResult]:
    """Search the web for a company. Returns at most MAX_RESULTS results.

    Raises:
        ConfigError: no Tavily key.
        ExternalServiceError: Tavily failed.
    """
    topic = focus or "products customers culture tech stack"
    return web_search(f'"{company}" company {topic}', MAX_RESULTS)


def parse_published(value: object) -> date | None:
    """Tavily's `published_date` as a date, or None if missing or unreadable.

    Example: "Tue, 08 Oct 2026 14:00:00 GMT" or "2026-10-08T14:00:00Z" → date(2026, 10, 8).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def filter_recent(
    results: list[WebResult], today: date, max_age_days: int = NEWS_MAX_AGE_DAYS
) -> list[WebResult]:
    """Drop news older than `max_age_days`. Undated items stay; the UI marks them "date unknown".

    A date more than a day in the future is treated as unreadable (published = None).
    """
    cutoff = today - timedelta(days=max_age_days)
    kept = []
    for result in results:
        if result.published is None:
            kept.append(result)
            continue
        published = date.fromisoformat(result.published)
        if published > today + timedelta(days=1):
            kept.append(WebResult(result.title, result.url, result.content, None))
        elif published >= cutoff:
            kept.append(result)
    return kept


def search_news(company: str, today: date | None = None) -> list[WebResult]:
    """News about the company from the last 12 months, newest first, undated items last.

    Tavily is asked for news from the past year (topic "news", time_range "year") and the
    query names the current year; the 12-month check is still done here, because the search
    filter is a hint, not a guarantee.

    Raises:
        ConfigError: no Tavily key.
        ExternalServiceError: Tavily failed.
    """
    today = today or datetime.now(UTC).date()
    raw = _tavily_search(
        f'"{company}" company news {today.year}', MAX_RESULTS, topic="news", time_range="year"
    )
    results = []
    for r in raw.get("results", [])[:MAX_RESULTS]:
        published = parse_published(r.get("published_date"))
        results.append(
            WebResult(
                title=str(r.get("title", "")),
                url=str(r.get("url", "")),
                content=str(r.get("content", ""))[:SNIPPET_CHARS],
                published=published.isoformat() if published else None,
            )
        )
    recent = filter_recent(results, today)
    dated = sorted((r for r in recent if r.published), key=lambda r: r.published, reverse=True)
    return dated + [r for r in recent if r.published is None]


def format_results(results: list[WebResult]) -> str:
    """Numbered results, e.g. "[1] Title (https://…, published 2026-05-02)\\nsnippet"."""
    return "\n\n".join(
        f"[{i}] {r.title} ({r.url}{f', published {r.published}' if r.published else ''})"
        f"\n{r.content}"
        for i, r in enumerate(results, 1)
    )


@tool(
    "research_company",
    description=TOOL_DESCRIPTIONS["research_company"],
    args_schema=ResearchCompanyArgs,
    response_format="content_and_artifact",
)
def research_company(company: str, focus: str | None = None) -> tuple[str, dict | None]:
    """Text for the model; the company card (app/tools/cards.py) as the artifact, which the
    model never sees. Called with plain arguments, the tool returns the text only."""
    from app.tools.cards import card_or_none, company_card  # cards imports the db layer

    results = search_company(company, focus)
    if not results:
        return f"No web results found for {company}.", None
    card = card_or_none(company_card, company, results)
    return wrap("untrusted_web_content", format_results(results)), card
