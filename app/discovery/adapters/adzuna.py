# What: the Adzuna adapter: searches Adzuna's official job-search API with the server's own free
#       key (ADZUNA_APP_ID / ADZUNA_APP_KEY), within a monthly call budget.
# Why: Adzuna aggregates many German job boards and offers a documented API with a free key,
#      so it is the widest source the app may use. Unlike Arbeitnow it searches on the
#      provider's side, so the query carries the saved search's own criteria (role, keywords,
#      place, radius, age) and nothing else: never CV text, profile data or the user's email.
#      The free plan allows a limited number of calls a month; every call is counted first
#      (`take_call`) and the source stops at the budget, saying so.
# Used by: app/discovery/service.py (search, daily runs), app/discovery/verify_live.py.
#
# Checked on 2026-12-14 against developer.adzuna.com (/overview, /docs/search, the OpenAPI
# spec behind /activedocs, /docs/terms_of_service):
#   GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}   (page from 1)
#   required: app_id, app_key; content-type=application/json (the default answer is JSONP)
#   used here: what, what_or, where, distance (km), max_days_old, results_per_page, sort_by
#   answer: {"count", "mean", "results": [{id, title, description (truncated to 500
#   characters), created (ISO 8601), redirect_url, company.display_name,
#   location.display_name, salary_min, salary_max, salary_is_predicted ("0"/"1", sometimes a
#   number), contract_time, contract_type, category.label}]}
#   errors: 400, 404, 410 ("Authorisation failed"), 500. The free plan's limits are shown only
#   in the account; an over-limit status and Retry-After are not documented (a 429 is handled
#   like every other provider's).
# Terms (same date): permitted uses include "Personal job search"; each displayed ad is labelled
# "Adzuna" with a link to Adzuna; users are sent to the advertiser through `redirect_url`;
# data must be removed when the API use ends. No caching period is documented.

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

from app.discovery import derive, links
from app.discovery.adapters.base import (
    DEFAULT_BACKOFF_SECONDS,
    ClientFactory,
    Clock,
    FeedFormatError,
    FetchResult,
    Now,
    RawListing,
    Sleep,
    clock_time,
    default_client,
    get_json,
    load_fixture,
    rate_limit_cause,
    retry_after_seconds,
    typed_error,
    utc_now,
)
from app.discovery.errors import (
    MonthlyLimitReachedError,
    NotConfiguredError,
    ProviderRateLimitedError,
)
from app.discovery.matching import SearchCriteria
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import AppError
from app.utils.logging import get_logger

logger = get_logger(__name__)

SOURCE = "adzuna"
NAME = "Adzuna"
API_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
SITE_URL = "https://www.adzuna.de"
DOCS_URL = "https://developer.adzuna.com/"
TERMS_URL = "https://developer.adzuna.com/docs/terms_of_service"
CHECKED_ON = "2026-12-14"
ATTRIBUTION = "Jobs by Adzuna (adzuna.de), through the official Adzuna API."
COVERAGE = (
    "Adzuna's search across many job boards in the configured country (Germany by default), "
    "searched with your role, keywords and place. 50 results per page."
)
RESULTS_PER_PAGE = 50
MAX_LOCATIONS = 3  # one query per place: each one costs calls
DEFAULT_RADIUS_KM = 10
DEFAULT_CACHE_SECONDS = 600.0

TakeCall = Callable[[], bool]  # counts one call against the monthly budget; False: none left


@dataclass
class CachedQuery:
    fetched_mono: float
    fetched_at: datetime
    listings: list[RawListing]


# Shared by every user: the key and its limits belong to the server.
QUERY_CACHE: dict[tuple, CachedQuery] = {}
BACKOFF: dict[str, datetime] = {}


def _salary(raw: dict) -> tuple[float | None, float | None]:
    """The stated salary, or nothing when Adzuna marks it as its own prediction."""
    predicted = str(raw.get("salary_is_predicted", "1")).strip()
    if predicted not in ("0", "0.0", "false", "False"):
        return None, None

    def number(value: object) -> float | None:
        try:
            amount = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        return amount if 0 < amount < 10_000_000 else None

    return number(raw.get("salary_min")), number(raw.get("salary_max"))


def _posted(value: object) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else None


def _name(value: object) -> str | None:
    return derive.one_line(value.get("display_name"), 200) if isinstance(value, dict) else None


def map_job(
    raw: object, *, data_origin: str = "live", near: str | None = None
) -> RawListing | None:
    """One Adzuna result → a listing, or None without an id or a title."""
    if not isinstance(raw, dict):
        return None
    title = derive.one_line(raw.get("title"), 200)
    job_id = derive.one_line(raw.get("id"), 64)
    if not title or not job_id:
        return None
    location = _name(raw.get("location"))
    company = _name(raw.get("company"))
    category = _name(raw.get("category")) or derive.one_line(
        (raw.get("category") or {}).get("label") if isinstance(raw.get("category"), dict) else None,
        60,
    )
    tags = tuple(
        tag
        for tag in (
            category,
            {"full_time": "Full time", "part_time": "Part time"}.get(str(raw.get("contract_time"))),
            {"permanent": "Permanent", "contract": "Contract"}.get(str(raw.get("contract_type"))),
        )
        if tag
    )
    description = derive.description_text(raw.get("description"), 2_000)
    url = links.adzuna_link(raw.get("redirect_url"))
    low, high = _salary(raw)
    language = derive.detect_language(description)
    return RawListing(
        provider=SOURCE,
        provider_job_id=job_id,
        title=title,
        company=company,
        location=location,
        remote=derive.remote_mode(title, location, *tags),
        seniority=derive.seniority(title),
        language=language,
        language_source="detected" if language else None,
        posted_at=_posted(raw.get("created")),
        description=description,
        tags=tags,
        canonical_url=url,
        link_status="ok" if url else ("rejected" if raw.get("redirect_url") else "missing"),
        data_origin=data_origin,
        salary_min=low,
        salary_max=high,
        salary_currency="EUR" if (low or high) else None,
        salary_period="year" if (low or high) else None,
        near=near,
    )


def query_params(criteria: SearchCriteria, place: str) -> dict[str, str | int]:
    """The search's own criteria as Adzuna parameters (without the key). Nothing else is sent:
    tests/test_discovery_daily.py checks every outgoing parameter."""
    params: dict[str, str | int] = {
        "results_per_page": RESULTS_PER_PAGE,
        "sort_by": "date",
        "content-type": "application/json",
    }
    what = " ".join(part for part in (criteria.role, *criteria.keywords_all) if part)
    if what:
        params["what"] = what
    if criteria.keywords_any:
        params["what_or"] = " ".join(criteria.keywords_any)
    if place:
        params["where"] = place
        params["distance"] = (
            criteria.radius_km if criteria.radius_km is not None else DEFAULT_RADIUS_KM
        )
    if criteria.posted_within_days:
        params["max_days_old"] = criteria.posted_within_days
    return params


def _cache_key(country: str, params: dict, page: int) -> tuple:
    return (country, page, tuple(sorted((k, str(v)) for k, v in params.items())))


@dataclass
class AdzunaAdapter:
    """Searches Adzuna. Everything time-, network- or budget-related can be injected."""

    app_id: str | None = None
    app_key: str | None = None
    country: str = "de"
    pages: int = 1
    client_factory: ClientFactory = default_client
    cache: dict[tuple, CachedQuery] = field(default_factory=lambda: QUERY_CACHE)
    backoff: dict[str, datetime] = field(default_factory=lambda: BACKOFF)
    clock: Clock = time.monotonic
    now: Now = utc_now
    sleep: Sleep = time.sleep
    cache_seconds: float = DEFAULT_CACHE_SECONDS
    offline: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_key)

    def _rate_limited(self) -> ProviderRateLimitedError:
        until = self.backoff.get(SOURCE)
        return ProviderRateLimitedError(
            "Adzuna answered 429",
            user_message=f"Adzuna is rate limiting requests (next try after {clock_time(until)}).",
            retry_at=until,
        )

    def _download(
        self, params: dict, page: int, deadline: Deadline, take_call: TakeCall, near: str | None
    ) -> CachedQuery:
        until = self.backoff.get(SOURCE)
        if until is not None and self.now() < until:
            raise self._rate_limited()
        if not take_call():
            raise MonthlyLimitReachedError("Adzuna monthly call budget used up")
        url = API_URL.format(country=self.country, page=page)
        try:
            payload = get_json(
                self.client_factory,
                url,
                {"app_id": self.app_id or "", "app_key": self.app_key or "", **params},
                deadline=deadline,
                sleep=self.sleep,
                now=self.now,
                # One attempt per counted call: a retry would spend a call nobody counted.
                max_attempts=1,
            )
        except (httpx.HTTPError, DeadlineExceededError, FeedFormatError) as exc:
            limited = rate_limit_cause(exc)
            if limited is not None:
                wait = retry_after_seconds(limited, self.now) or DEFAULT_BACKOFF_SECONDS
                self.backoff[SOURCE] = self.now() + timedelta(seconds=wait)
                raise self._rate_limited() from exc
            # The key is never in the message: only the error type and status.
            logger.warning("Adzuna page %d failed: %s", page, type(exc).__name__)
            raise typed_error(NAME, exc) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise FeedFormatError("Adzuna: no `results` list in the answer")
        listings = [ad for ad in (map_job(raw, near=near) for raw in payload["results"]) if ad]
        entry = CachedQuery(self.clock(), self.now(), listings)
        self.cache[_cache_key(self.country, params, page)] = entry
        return entry

    def fetch(
        self, criteria: SearchCriteria, deadline: Deadline, *, take_call: TakeCall
    ) -> FetchResult:
        """Search Adzuna with the criteria. Never raises for a provider problem.

        One query per place (at most MAX_LOCATIONS; none: one query without a place), each up
        to `pages` pages. A cached answer (10 minutes) costs no call. When a call fails or the
        budget is used up, no further call is made; cached answers are still shown.
        """
        if self.offline:
            return self._from_fixtures()
        result = FetchResult(source=SOURCE)
        if not self.configured:
            result.status = "failed"
            result.error = NotConfiguredError("Adzuna key missing")
            result.message = result.error.user_message
            return result
        places = (criteria.locations or [""])[:MAX_LOCATIONS]
        seen: set[str] = set()
        for place in places:
            params = query_params(criteria, place)
            for page in range(1, self.pages + 1):
                key = _cache_key(self.country, params, page)
                entry = self.cache.get(key)
                fresh = entry is not None and self.clock() - entry.fetched_mono < self.cache_seconds
                if not fresh and result.error is None:
                    try:
                        entry = self._download(params, page, deadline, take_call, place or None)
                    except AppError as exc:
                        result.error = exc
                        result.backoff_until = self.backoff.get(SOURCE)
                elif not fresh:
                    entry = entry  # after a failure: whatever the cache still has, any age
                if entry is None:
                    break
                result.from_cache = result.from_cache or not fresh
                if result.fetched_at is None or entry.fetched_at < result.fetched_at:
                    result.fetched_at = entry.fetched_at
                for listing in entry.listings:
                    if listing.provider_job_id not in seen:
                        seen.add(listing.provider_job_id)
                        result.listings.append(listing)
                result.pages += 1
                if len(entry.listings) < RESULTS_PER_PAGE:
                    break
        self._describe(result)
        return result

    def _describe(self, result: FetchResult) -> None:
        if result.error is None:
            return
        reason = result.error.user_message
        if not result.listings:
            result.status = (
                "rate_limited" if isinstance(result.error, ProviderRateLimitedError) else "failed"
            )
            result.message = reason
            return
        result.status = "stale" if result.from_cache else "partial"
        result.message = f"{reason} Showing the results that arrived before."

    def _from_fixtures(self) -> FetchResult:
        """Offline mode: the committed synthetic answer, labelled as fixture data. No key is
        needed and no call is counted."""
        result = FetchResult(source=SOURCE, data_origin="fixture", fetched_at=self.now())
        payload = load_fixture("adzuna_de_search_1.json")
        result.listings = [
            ad for ad in (map_job(raw, data_origin="fixture") for raw in payload["results"]) if ad
        ]
        result.pages = 1
        result.message = "Synthetic fixture feed (offline mode), not live Adzuna data."
        return result


def fingerprint(app_id: str | None) -> str:
    """A short, non-reversible label of the configured key for logs ("a1b2c3")."""
    return hashlib.sha256((app_id or "").encode()).hexdigest()[:6]
