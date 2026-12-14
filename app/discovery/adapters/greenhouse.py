# What: the Greenhouse adapter: reads ONE company's public job board through Greenhouse's
#       Job Board API (no key needed for reading).
# Why: a documented public employer feed is a second live source. Its coverage is one
#      company per board, so every result and the source setup say "only jobs of <company>".
#      The user adds a board by its token (the name in the company's careers URL); the token
#      is checked against a strict pattern and placed into a fixed URL, so this adapter can
#      never be pointed at another host. Nothing about the user is sent: the request has no
#      keywords.
# Used by: app/discovery/service.py, app/discovery/verify_live.py.
#
# Endpoint (fixed): GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true
# Docs: https://docs.greenhouse.io/job-board.html (read 2026-12-01: GET needs no
# authentication; "Requests may be rate limited"; no pagination on this list).
# Shape verified live on 2026-12-01 against the board "gitlab" (app/discovery/verify_live.py):
# {"jobs": [{id, internal_job_id, title, updated_at, first_published, requisition_id,
# location: {name}, absolute_url, language, company_name, content (HTML, entity-encoded),
# departments: [{name}], offices: [{name, location}], metadata}], "meta": {"total": N}};
# an unknown board answers 404. `absolute_url` may be on the company's own domain.

import html
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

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
    status_code,
    typed_error,
    utc_now,
)
from app.discovery.errors import BoardNotFoundError, ProviderRateLimitedError
from app.discovery.models import DESCRIPTION_MAX_CHARS
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import AppError
from app.utils.logging import get_logger

logger = get_logger(__name__)

SOURCE = "greenhouse"
NAME = "Greenhouse job board"
API_URL = "https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs"
SITE_URL = "https://www.greenhouse.com"
DOCS_URL = "https://docs.greenhouse.io/job-board.html"
ATTRIBUTION = "Job data from the company's public Greenhouse job board (Greenhouse Job Board API)."
DEFAULT_CACHE_SECONDS = 900.0
BOARD_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_LANGUAGE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")


def valid_board_token(token: object) -> bool:
    """True for a plausible board token: letters, digits, "-" and "_", at most 64."""
    return isinstance(token, str) and BOARD_TOKEN.match(token) is not None


def coverage(company: str | None, board_token: str) -> str:
    """The coverage label shown wherever this source appears."""
    return f"Only jobs of {company or board_token} (one company's Greenhouse board)."


@dataclass
class CachedBoard:
    fetched_mono: float
    fetched_at: datetime
    listings: list[RawListing]
    company: str | None


BOARD_CACHE: dict[str, CachedBoard] = {}
BACKOFF: dict[str, datetime] = {}


def _published(value: object) -> datetime | None:
    """`first_published` ("2026-10-23T18:47:07-04:00") in UTC, else None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC)


def _names(items: object, limit: int = 5) -> list[str]:
    if not isinstance(items, list):
        return []
    names = (derive.one_line(i.get("name"), 60) for i in items[:limit] if isinstance(i, dict))
    return [n for n in names if n]


def map_job(raw: object, board_token: str, data_origin: str = "live") -> RawListing | None:
    """One job post of a board → a listing, or None without an id or title."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), int | str):
        return None
    title = derive.one_line(raw.get("title"), 200)
    if not title:
        return None
    place = raw.get("location")
    location = derive.one_line(place.get("name"), 200) if isinstance(place, dict) else None
    # Greenhouse entity-encodes the HTML of a post, so it is decoded once before stripping.
    markup = html.unescape(str(raw.get("content") or ""))
    description = derive.description_text(markup, DESCRIPTION_MAX_CHARS)
    language = raw.get("language")
    has_language = isinstance(language, str) and _LANGUAGE.match(language) is not None
    url = links.public_https_url(raw.get("absolute_url"))
    return RawListing(
        provider=SOURCE,
        provider_job_id=f"{board_token.lower()}:{raw['id']}",
        scope=board_token,
        title=title,
        company=derive.one_line(raw.get("company_name"), 200),
        location=location,
        remote=derive.remote_mode(title, location),
        seniority=derive.seniority(title),
        language=language.split("-")[0].lower() if has_language else None,
        language_source="provider" if has_language else None,
        posted_at=_published(raw.get("first_published")),
        description=description,
        tags=tuple(dict.fromkeys(_names(raw.get("departments")) + _names(raw.get("offices")))),
        canonical_url=url,
        link_status="ok" if url else ("rejected" if raw.get("absolute_url") else "missing"),
        data_origin=data_origin,
    )


def _parse_board(payload: object, token: str, origin: str) -> tuple[list[RawListing], str | None]:
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise FeedFormatError("Greenhouse: no `jobs` list in the answer")
    listings = [job for job in (map_job(raw, token, origin) for raw in payload["jobs"]) if job]
    company = next((job.company for job in listings if job.company), None)
    return listings, company


@dataclass
class GreenhouseAdapter:
    """Fetches company boards. Everything time- or network-related can be injected."""

    client_factory: ClientFactory = default_client
    cache: dict[str, CachedBoard] = field(default_factory=lambda: BOARD_CACHE)
    backoff: dict[str, datetime] = field(default_factory=lambda: BACKOFF)
    clock: Clock = time.monotonic
    now: Now = utc_now
    sleep: Sleep = time.sleep
    cache_seconds: float = DEFAULT_CACHE_SECONDS
    offline: bool = False

    def fetch(self, board_token: str, deadline: Deadline) -> FetchResult:
        """All open jobs of one company board. Never raises for a provider problem.

        `message` explains a failure and `error` holds the typed one: BoardNotFoundError
        (HTTP 404, the board does not exist), ProviderRateLimitedError (429 after the bounded
        retries, or still inside the back-off), ProviderUnavailableError, DeadlineExceededError
        or FeedFormatError. With a cached copy of the board the listings are still returned.
        """
        result = FetchResult(source=SOURCE, scope=board_token)
        if not valid_board_token(board_token):
            result.status, result.message = "failed", "This is not a valid Greenhouse board name."
            result.error = BoardNotFoundError("invalid board token", user_message=result.message)
            return result
        if self.offline:
            return self._from_fixture(board_token, result)
        key = board_token.lower()
        entry = self.cache.get(key)
        if entry is not None and self.clock() - entry.fetched_mono < self.cache_seconds:
            return self._filled(result, entry, from_cache=True)
        until = self.backoff.get(SOURCE)
        if until is not None and self.now() < until:
            return self._degraded(result, entry, self._rate_limited())
        try:
            payload = get_json(
                self.client_factory,
                API_URL.format(board_token=board_token),
                {"content": "true"},
                deadline=deadline,
                sleep=self.sleep,
                now=self.now,
            )
            listings, company = _parse_board(payload, board_token, "live")
        except (httpx.HTTPError, DeadlineExceededError, FeedFormatError) as exc:
            limited = rate_limit_cause(exc)
            if limited is not None:
                wait = retry_after_seconds(limited, self.now) or DEFAULT_BACKOFF_SECONDS
                self.backoff[SOURCE] = self.now() + timedelta(seconds=wait)
                logger.warning("Greenhouse rate limited; backing off %.0fs", wait)
                return self._degraded(result, entry, self._rate_limited())
            if status_code(exc) == 404:
                result.status = "failed"
                result.message = f"No public Greenhouse job board named '{board_token}'."
                result.error = BoardNotFoundError("HTTP 404", user_message=result.message)
                return result
            logger.warning("Greenhouse board fetch failed: %s", type(exc).__name__)
            return self._degraded(result, entry, typed_error(NAME, exc))
        entry = CachedBoard(self.clock(), self.now(), listings, company)
        self.cache[key] = entry
        return self._filled(result, entry, from_cache=False)

    def _rate_limited(self) -> ProviderRateLimitedError:
        until = self.backoff.get(SOURCE)
        return ProviderRateLimitedError(
            "Greenhouse answered 429",
            user_message=(
                f"Greenhouse is rate limiting requests (next try after {clock_time(until)})."
            ),
            retry_at=until,
        )

    @staticmethod
    def _filled(result: FetchResult, entry: CachedBoard, *, from_cache: bool) -> FetchResult:
        result.listings = list(entry.listings)
        result.fetched_at = entry.fetched_at
        result.from_cache = from_cache
        result.label = entry.company
        result.pages = 1
        return result

    def _degraded(
        self, result: FetchResult, entry: CachedBoard | None, error: AppError
    ) -> FetchResult:
        """Rate limited or unreachable: the last cached board if there is one."""
        result.error = error
        result.backoff_until = self.backoff.get(SOURCE)
        if isinstance(error, ProviderRateLimitedError):
            result.status = "rate_limited"
            result.message = error.user_message
        else:
            result.status = "stale" if entry is not None else "failed"
            result.message = "This Greenhouse board couldn't be reached."
        if entry is not None:
            self._filled(result, entry, from_cache=True)
            result.message += f" Showing cached results from {clock_time(entry.fetched_at)}."
        return result

    def _from_fixture(self, board_token: str, result: FetchResult) -> FetchResult:
        """Offline mode: a committed synthetic board, labelled as fixture data."""
        result.data_origin = "fixture"
        try:
            payload = load_fixture(f"greenhouse_{board_token.lower()}.json")
        except FileNotFoundError:
            result.status = "failed"
            result.message = (
                f"No public Greenhouse job board named '{board_token}' "
                "(offline mode knows only the fixture boards)."
            )
            result.error = BoardNotFoundError("no such fixture", user_message=result.message)
            return result
        result.listings, result.label = _parse_board(payload, board_token, "fixture")
        result.fetched_at = self.now()
        result.pages = 1
        result.message = "Synthetic fixture board (offline mode), not live Greenhouse data."
        return result


def fixture_boards() -> list[str]:
    """The board tokens that exist in offline mode."""
    from app.discovery.adapters.base import FIXTURE_DIR

    return sorted(p.stem.removeprefix("greenhouse_") for p in FIXTURE_DIR.glob("greenhouse_*.json"))
