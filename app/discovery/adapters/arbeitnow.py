# What: the Arbeitnow adapter: downloads the newest ads from Arbeitnow's free job-board API
#       (Germany/EU, no key) page by page, with a page cache and rate-limit handling.
# Why: the one live search source that works out of the box. The API has no search
#      parameters, so the user's keywords never leave this machine: pages are downloaded and
#      filtered locally. Arbeitnow asks not to abuse the API and updates hourly, so pages are
#      reused for a while, a 429 stops all requests until the back-off ends, and the last
#      cached pages are shown meanwhile with their age.
# Used by: app/discovery/service.py (the Jobs page search), app/tools/job_search.py (the
#          copilot's `search_jobs` tool), app/discovery/verify_live.py.
#
# Endpoint (fixed): GET https://www.arbeitnow.com/api/job-board-api?page=N[&visa_sponsorship=true]
# Shape verified live on 2026-12-01 (app/discovery/verify_live.py): {"data": [{slug,
# company_name, title, description (HTML, sometimes entity-encoded), remote (bool), url,
# tags, job_types, location (may be ""), created_at (epoch seconds)}], "links": {"next":
# url|null, …}, "meta": {"per_page": 300, "terms": …, "info": …}}; headers
# `x-ratelimit-limit: 50`, `x-ratelimit-remaining`. Each page mixes the country boards: `url`
# is on arbeitnow.com (100 of 300), .co.uk, .fr, .ch or .nl (50 each).

import hashlib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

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
from app.discovery.errors import ProviderRateLimitedError
from app.discovery.models import DESCRIPTION_MAX_CHARS
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import AppError
from app.utils.logging import get_logger

logger = get_logger(__name__)

SOURCE = "arbeitnow"
NAME = "Arbeitnow"
API_URL = "https://www.arbeitnow.com/api/job-board-api"
SITE_URL = "https://www.arbeitnow.com"
ATTRIBUTION = "Job data from Arbeitnow (arbeitnow.com), free public job board API."
COVERAGE = (
    "The newest ads on Arbeitnow's boards for Germany, the UK, France, Switzerland and the "
    "Netherlands (300 per page, newest first). Not a full market search."
)
DEFAULT_PAGES = 3  # 300 ads per page, newest first
DEFAULT_CACHE_SECONDS = 600.0
MAX_TAGS = 20


@dataclass
class CachedPage:
    """One downloaded page, already mapped."""

    fetched_mono: float  # for the cache age (monotonic clock)
    fetched_at: datetime  # for the user ("cached results from 16:40")
    listings: list[RawListing]
    has_next: bool


# Shared by every user and by the copilot tool: the feed is public and the provider's rate
# limit counts per server, not per user.
PAGE_CACHE: dict[tuple[int, bool], CachedPage] = {}
BACKOFF: dict[str, datetime] = {}  # source → no request before this time


def _posted(timestamp: object) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(timestamp), UTC)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _job_id(raw: dict, title: str) -> str:
    """Arbeitnow's slug; without one, the posting path or a hash of the ad's headline."""
    slug = derive.one_line(raw.get("slug"), 200)
    if slug:
        return slug
    path = urlsplit(str(raw.get("url") or "")).path.strip("/")
    if path:
        return path[-200:]
    basis = f"{title}|{raw.get('company_name')}|{raw.get('location')}"
    return "h-" + hashlib.sha256(basis.encode()).hexdigest()[:24]


def map_job(raw: object, data_origin: str = "live") -> RawListing | None:
    """One item of the feed → a listing, or None if it has no title (can't be shown)."""
    if not isinstance(raw, dict):
        return None
    title = derive.one_line(raw.get("title"), 200)
    if not title:
        return None
    location = derive.one_line(raw.get("location"), 200)
    names = [*(raw.get("tags") or []), *(raw.get("job_types") or [])]
    tags = tuple(t for t in (derive.one_line(n, 60) for n in names[:MAX_TAGS]) if t)
    description = derive.description_text(raw.get("description"), DESCRIPTION_MAX_CHARS)
    flag = raw.get("remote") if isinstance(raw.get("remote"), bool) else None
    url = links.arbeitnow_link(raw.get("url"))
    language = derive.detect_language(description)
    return RawListing(
        provider=SOURCE,
        provider_job_id=_job_id(raw, title),
        title=title,
        company=derive.one_line(raw.get("company_name"), 200),
        location=location,
        remote=derive.remote_mode(title, location, *tags, flag=flag),
        seniority=derive.seniority(title),
        language=language,
        language_source="detected" if language else None,
        posted_at=_posted(raw.get("created_at")),
        description=description,
        tags=tags,
        canonical_url=url,
        link_status="ok" if url else ("rejected" if raw.get("url") else "missing"),
        data_origin=data_origin,
    )


def _parse_page(payload: object, now_mono: float, now: datetime, origin: str) -> CachedPage:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise FeedFormatError("Arbeitnow: no `data` list in the answer")
    listings = [ad for ad in (map_job(raw, origin) for raw in payload["data"]) if ad]
    has_next = bool((payload.get("links") or {}).get("next"))
    return CachedPage(now_mono, now, listings, has_next)


@dataclass
class ArbeitnowAdapter:
    """Fetches Arbeitnow pages. Everything time- or network-related can be injected."""

    client_factory: ClientFactory = default_client
    cache: dict[tuple[int, bool], CachedPage] = field(default_factory=lambda: PAGE_CACHE)
    backoff: dict[str, datetime] = field(default_factory=lambda: BACKOFF)
    clock: Clock = time.monotonic
    now: Now = utc_now
    sleep: Sleep = time.sleep
    cache_seconds: float = DEFAULT_CACHE_SECONDS
    offline: bool = False

    def _cached(self, key: tuple[int, bool], *, any_age: bool = False) -> CachedPage | None:
        entry = self.cache.get(key)
        if entry is None:
            return None
        fresh = self.clock() - entry.fetched_mono < self.cache_seconds
        return entry if fresh or any_age else None

    def _rate_limited(self) -> ProviderRateLimitedError:
        until = self.backoff.get(SOURCE)
        return ProviderRateLimitedError(
            "Arbeitnow answered 429",
            user_message=(
                f"Arbeitnow is rate limiting requests (next try after {clock_time(until)})."
            ),
            retry_at=until,
        )

    def _download(self, page: int, visa: bool, deadline: Deadline) -> CachedPage:
        """One page from the API (bounded retries inside `get_json`), stored in the cache.

        Raises:
            ProviderRateLimitedError: 429 after the retries, or still inside the back-off.
            ProviderUnavailableError, DeadlineExceededError, FeedFormatError: other failures.
        """
        until = self.backoff.get(SOURCE)
        if until is not None and self.now() < until:
            raise self._rate_limited()
        params: dict[str, str | int] = {"page": page}
        if visa:
            params["visa_sponsorship"] = "true"
        try:
            payload = get_json(
                self.client_factory,
                API_URL,
                params,
                deadline=deadline,
                sleep=self.sleep,
                now=self.now,
            )
            fresh = _parse_page(payload, self.clock(), self.now(), "live")
        except (httpx.HTTPError, DeadlineExceededError, FeedFormatError) as exc:
            limited = rate_limit_cause(exc)
            if limited is not None:
                wait = retry_after_seconds(limited, self.now) or DEFAULT_BACKOFF_SECONDS
                self.backoff[SOURCE] = self.now() + timedelta(seconds=wait)
                logger.warning("Arbeitnow rate limited; backing off %.0fs", wait)
                raise self._rate_limited() from exc
            logger.warning("Arbeitnow page %d failed: %s", page, type(exc).__name__)
            raise typed_error(NAME, exc) from exc
        self.cache[(page, visa)] = fresh
        return fresh

    def fetch(
        self,
        deadline: Deadline,
        *,
        max_pages: int = DEFAULT_PAGES,
        visa_sponsorship: bool = False,
    ) -> FetchResult:
        """The newest ads, up to `max_pages` pages. Never raises for a provider problem.

        A later page failing keeps the earlier pages (`partial`). On a 429 the source is left
        alone until the back-off ends and the last cached pages are returned
        (`rate_limited`). After the first failure this fetch makes no further request: the
        remaining pages come from the cache (any age) or are left out. `result.error` holds
        the typed error; `result.raise_if_empty()` raises it when there is nothing to show.
        """
        if self.offline:
            return self._from_fixtures(max_pages)
        result = FetchResult(source=SOURCE)
        for page in range(1, max_pages + 1):
            key = (page, visa_sponsorship)
            entry = self._cached(key, any_age=result.error is not None)
            fresh = False
            if entry is None and result.error is None:
                try:
                    entry, fresh = self._download(page, visa_sponsorship, deadline), True
                except AppError as exc:
                    result.error = exc
                    result.backoff_until = self.backoff.get(SOURCE)
                    entry = self._cached(key, any_age=True)
            if entry is None:
                break
            result.listings += entry.listings
            result.pages += 1
            result.from_cache = result.from_cache or not fresh
            if result.fetched_at is None or entry.fetched_at < result.fetched_at:
                result.fetched_at = entry.fetched_at
            if not entry.has_next:
                break
        self._describe(result)
        return result

    def _describe(self, result: FetchResult) -> None:
        """Set the status and the message the user reads for a fetch that hit a problem."""
        if result.error is None:
            return
        limited = isinstance(result.error, ProviderRateLimitedError)
        if not result.listings:
            result.status = "rate_limited" if limited else "failed"
            result.message = (
                result.error.user_message
                if limited
                else "Arbeitnow isn't reachable right now. Please try again later."
            )
            return
        shown = (
            f"cached results from {clock_time(result.fetched_at)}"
            if result.from_cache
            else f"the first {result.pages} page(s)"
        )
        if limited:
            result.status = "rate_limited"
            result.message = f"{result.error.user_message} Showing {shown}."
        elif result.from_cache:
            result.status = "stale"
            result.message = f"Arbeitnow couldn't be reached. Showing {shown}."
        else:
            result.status = "partial"
            result.message = (
                f"Arbeitnow returned only the first {result.pages} page(s); a later page failed."
            )

    def _from_fixtures(self, max_pages: int) -> FetchResult:
        """Offline mode: the committed synthetic pages, labelled as fixture data."""
        result = FetchResult(source=SOURCE, data_origin="fixture", fetched_at=self.now())
        for page in range(1, max_pages + 1):
            try:
                payload = load_fixture(f"arbeitnow_page_{page}.json")
            except FileNotFoundError:
                break
            entry = _parse_page(payload, self.clock(), self.now(), "fixture")
            result.listings += entry.listings
            result.pages += 1
            if not entry.has_next:
                break
        result.message = "Synthetic fixture feed (offline mode), not live Arbeitnow data."
        return result
