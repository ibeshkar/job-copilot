# What: the Bundesagentur für Arbeit adapter (Jobsuche): searches the agency's job board through
#       the search service its own website uses, and fetches one posting's text only when the
#       user opens or saves that listing. Opt-in per user and off by default.
# Why: the Jobsuche lists most German vacancies registered with the employment agency. It has
#      no official public API: the community project bundesAPI documents the service the
#      agency's site calls, with the site's public client key. The agency's terms of use
#      (arbeitsagentur.de/nutzungsbedingungen, as of 10 Nov 2026, §2a(3)) forbid reading
#      content through interfaces without authorisation for data collection. So the source is
#      off until the user switches it on after reading this status on the sources page, asks
#      at a conservative rate (one request per second at most, one page by default), and sends
#      only the search's criteria. docs/DISCOVERY.md records what was checked and when.
# Used by: app/discovery/service.py (search, daily runs, details on open/save).
#
# Checked on 2026-12-14 (bundesAPI/jobsuche-api README, openapi.yaml, PR #67 "update to v6",
# issue #69, issue #61, and a few read-only requests):
#   search:  GET https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs
#            header X-API-Key: jobboerse-jobsuche (v4 search paths answer 403 now)
#            was, wo, umkreis (km), veroeffentlichtseit (0-100 days), angebotsart=1 (work),
#            page (from 1), size
#            answer: {"ergebnisliste": [{referenznummer, stellenangebotsTitel, firma,
#            stellenlokationen: [{adresse: {plz, ort, region, land}}], datumErsteVeroeffentlichung,
#            homeofficemoeglich, externeURL, hauptberuf, …}], "maxErgebnisse", "page", "size"}
#   details: GET …/jobsuche-service/pc/v4/jobdetails/{base64(referenznummer)}
#            answer: {stellenangebotsBeschreibung, stellenangebotsTitel, firma, …}
#   web page of a job: https://www.arbeitsagentur.de/jobsuche/jobdetail/{referenznummer}

import base64
import threading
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
    typed_error,
    utc_now,
)
from app.discovery.errors import ProviderRateLimitedError
from app.discovery.matching import SearchCriteria
from app.discovery.models import DESCRIPTION_MAX_CHARS
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import AppError
from app.utils.logging import get_logger

logger = get_logger(__name__)

SOURCE = "arbeitsagentur"
NAME = "Bundesagentur für Arbeit"
BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
SEARCH_URL = f"{BASE_URL}/pc/v6/jobs"
DETAILS_URL = f"{BASE_URL}/pc/v4/jobdetails/{{encoded}}"
API_KEY_HEADER = {"X-API-Key": "jobboerse-jobsuche"}  # the public key of the agency's own site
SITE_URL = "https://www.arbeitsagentur.de/jobsuche/"
DOCS_URL = "https://github.com/bundesAPI/jobsuche-api"
TERMS_URL = "https://www.arbeitsagentur.de/nutzungsbedingungen"
CHECKED_ON = "2026-12-14"
ATTRIBUTION = "Jobs from the Jobsuche of the Bundesagentur für Arbeit (arbeitsagentur.de)."
COVERAGE = (
    "Vacancies registered with the German employment agency, searched with your role and "
    "place (25 km around it by default). 50 results per page."
)
PAGE_SIZE = 50
DEFAULT_RADIUS_KM = 25
MAX_DAYS = 100
DEFAULT_CACHE_SECONDS = 600.0


@dataclass
class CachedQuery:
    fetched_mono: float
    fetched_at: datetime
    listings: list[RawListing]
    total: int


QUERY_CACHE: dict[tuple, CachedQuery] = {}
BACKOFF: dict[str, datetime] = {}
_PACE_LOCK = threading.Lock()
# Monotonic time of the last request of this process (shared by every adapter instance).
_LAST_REQUEST: list[float] = [float("-inf")]


def _posted(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _place(raw: dict) -> str | None:
    places = raw.get("stellenlokationen")
    if not isinstance(places, list) or not places or not isinstance(places[0], dict):
        return None
    address = places[0].get("adresse") if isinstance(places[0].get("adresse"), dict) else {}
    return derive.one_line(address.get("ort") or address.get("region"), 200)


def map_job(
    raw: object, *, data_origin: str = "live", near: str | None = None
) -> RawListing | None:
    """One search result → a listing (no description: that comes with the details)."""
    if not isinstance(raw, dict):
        return None
    title = derive.one_line(raw.get("stellenangebotsTitel") or raw.get("titel"), 200)
    refnr = derive.one_line(raw.get("referenznummer") or raw.get("refnr"), 64)
    if not title or not refnr:
        return None
    location = _place(raw)
    occupation = derive.one_line(raw.get("hauptberuf") or raw.get("beruf"), 60)
    tags = tuple(tag for tag in (occupation,) if tag)
    home_office = raw.get("homeofficemoeglich")
    url = links.arbeitsagentur_link(refnr)
    remote = derive.remote_mode(title, location, *tags)
    if remote == "unknown" and home_office is True:
        remote = "hybrid"  # "Homeoffice möglich": some days at home
    return RawListing(
        provider=SOURCE,
        provider_job_id=refnr,
        title=title,
        company=derive.one_line(raw.get("firma") or raw.get("arbeitgeber"), 200),
        location=location,
        remote=remote,
        seniority=derive.seniority(title),
        language="de",
        language_source="provider",
        posted_at=_posted(raw.get("datumErsteVeroeffentlichung")),
        tags=tags,
        canonical_url=url,
        link_status="ok" if url else "missing",
        data_origin=data_origin,
        near=near,
    )


def query_params(criteria: SearchCriteria, place: str, page: int) -> dict[str, str | int]:
    """The search's own criteria as Jobsuche parameters. Nothing else is sent."""
    params: dict[str, str | int] = {"angebotsart": 1, "page": page, "size": PAGE_SIZE}
    what = " ".join(part for part in (criteria.role, *criteria.keywords_all) if part)
    if what:
        params["was"] = what
    if place:
        params["wo"] = place
        params["umkreis"] = (
            criteria.radius_km if criteria.radius_km is not None else DEFAULT_RADIUS_KM
        )
    if criteria.posted_within_days:
        params["veroeffentlichtseit"] = min(criteria.posted_within_days, MAX_DAYS)
    return params


def encoded_refnr(refnr: str) -> str:
    """The reference number as the details endpoint wants it: standard base64."""
    return base64.b64encode(refnr.encode()).decode()


@dataclass
class ArbeitsagenturAdapter:
    """Searches the Jobsuche. Everything time- or network-related can be injected."""

    pages: int = 1
    min_interval: float = 1.0
    client_factory: ClientFactory = default_client
    cache: dict[tuple, CachedQuery] = field(default_factory=lambda: QUERY_CACHE)
    backoff: dict[str, datetime] = field(default_factory=lambda: BACKOFF)
    clock: Clock = time.monotonic
    now: Now = utc_now
    sleep: Sleep = time.sleep
    cache_seconds: float = DEFAULT_CACHE_SECONDS
    offline: bool = False
    last_request: list[float] = field(default_factory=lambda: _LAST_REQUEST)

    def _pace(self) -> None:
        """At most one request per `min_interval` seconds from this process."""
        with _PACE_LOCK:
            wait = self.last_request[0] + self.min_interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self.last_request[0] = self.clock()

    def _rate_limited(self) -> ProviderRateLimitedError:
        until = self.backoff.get(SOURCE)
        return ProviderRateLimitedError(
            "Jobsuche answered 429",
            user_message=(
                f"The Bundesagentur is limiting requests (next try after {clock_time(until)})."
            ),
            retry_at=until,
        )

    def _get(self, url: str, params: dict | None, deadline: Deadline):
        until = self.backoff.get(SOURCE)
        if until is not None and self.now() < until:
            raise self._rate_limited()
        self._pace()
        try:
            return get_json(
                self.client_factory,
                url,
                params,
                deadline=deadline,
                sleep=self.sleep,
                now=self.now,
                max_attempts=2,
                headers=API_KEY_HEADER,
            )
        except (httpx.HTTPError, DeadlineExceededError, FeedFormatError) as exc:
            limited = rate_limit_cause(exc)
            if limited is not None:
                wait = retry_after_seconds(limited, self.now) or DEFAULT_BACKOFF_SECONDS
                self.backoff[SOURCE] = self.now() + timedelta(seconds=wait)
                raise self._rate_limited() from exc
            logger.warning("Jobsuche request failed: %s", type(exc).__name__)
            raise typed_error(NAME, exc) from exc

    def fetch(self, criteria: SearchCriteria, deadline: Deadline) -> FetchResult:
        """Search with the criteria around the first place. Never raises for a provider
        problem; a failing page keeps the pages before it."""
        if self.offline:
            return self._from_fixtures()
        place = next(iter(criteria.locations), "")
        result = FetchResult(source=SOURCE)
        for page in range(1, self.pages + 1):
            params = query_params(criteria, place, page)
            key = tuple(sorted((k, str(v)) for k, v in params.items()))
            entry = self.cache.get(key)
            fresh = entry is not None and self.clock() - entry.fetched_mono < self.cache_seconds
            if not fresh and result.error is None:
                try:
                    payload = self._get(SEARCH_URL, params, deadline)
                    entry = self._parse(payload, place or None)
                    self.cache[key] = entry
                    fresh = True
                except AppError as exc:
                    result.error = exc
                    result.backoff_until = self.backoff.get(SOURCE)
            if entry is None:
                break
            result.listings += entry.listings
            result.pages += 1
            result.from_cache = result.from_cache or not fresh
            if result.fetched_at is None or entry.fetched_at < result.fetched_at:
                result.fetched_at = entry.fetched_at
            if page * PAGE_SIZE >= entry.total or len(entry.listings) < PAGE_SIZE:
                break
        if result.error is not None:
            reason = result.error.user_message
            if not result.listings:
                limited = isinstance(result.error, ProviderRateLimitedError)
                result.status = "rate_limited" if limited else "failed"
                result.message = reason
            else:
                result.status = "stale" if result.from_cache else "partial"
                result.message = f"{reason} Showing the results that arrived before."
        return result

    def _parse(self, payload: object, near: str | None) -> CachedQuery:
        if not isinstance(payload, dict):
            raise FeedFormatError("Jobsuche: the answer is not an object")
        items = payload.get("ergebnisliste", payload.get("stellenangebote", []))
        if not isinstance(items, list):
            raise FeedFormatError("Jobsuche: no result list in the answer")
        listings = [ad for ad in (map_job(raw, near=near) for raw in items) if ad]
        try:
            total = int(payload.get("maxErgebnisse") or len(listings))
        except (TypeError, ValueError):
            total = len(listings)
        return CachedQuery(self.clock(), self.now(), listings, total)

    def details(self, refnr: str, deadline: Deadline) -> str:
        """The plain-text description of one posting (opened or saved by the user).

        Raises:
            AppError: the request failed (typed as for a search).
        """
        if self.offline:
            payload = load_fixture("arbeitsagentur_details.json").get(refnr, {})
        else:
            payload = self._get(DETAILS_URL.format(encoded=encoded_refnr(refnr)), None, deadline)
        if not isinstance(payload, dict):
            raise FeedFormatError("Jobsuche details: the answer is not an object")
        return derive.description_text(
            payload.get("stellenangebotsBeschreibung") or payload.get("stellenbeschreibung"),
            DESCRIPTION_MAX_CHARS,
        )

    def _from_fixtures(self) -> FetchResult:
        result = FetchResult(source=SOURCE, data_origin="fixture", fetched_at=self.now())
        payload = load_fixture("arbeitsagentur_search_1.json")
        result.listings = [
            ad
            for ad in (map_job(raw, data_origin="fixture") for raw in payload["ergebnisliste"])
            if ad
        ]
        result.pages = 1
        result.message = "Synthetic fixture feed (offline mode), not live Jobsuche data."
        return result
