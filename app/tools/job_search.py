# What: the `search_jobs` tool: finds open job ads on the Arbeitnow job board by keywords,
#       location, remote and visa sponsorship.
# Why: "What should I apply to next?" needs real openings. Arbeitnow's API is free and needs
#      no key, so the tool works out of the box. The API has no search parameters, so the
#      newest ads are downloaded and filtered here (DECISIONS.md D79): the user's keywords
#      never leave this machine. The download itself is the Arbeitnow adapter of job
#      discovery (app/discovery/adapters/arbeitnow.py): ONE implementation of the request,
#      its page cache, the bounded retries inside one deadline and the rate-limit back-off,
#      shared with the Jobs page.
# Used by: app/tools/registry.py (copilot chat).

import re
import time
from dataclasses import dataclass, field

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from app.agent.prompts import TOOL_DESCRIPTIONS, wrap
from app.config import get_settings
from app.discovery.adapters import arbeitnow
from app.discovery.adapters.base import USER_AGENT, RawListing
from app.discovery.errors import ProviderRateLimitedError
from app.utils.deadline import Deadline
from app.utils.errors import ExternalServiceError

ARBEITNOW_URL = arbeitnow.API_URL
DEADLINE_SECONDS = 20.0  # one tool call: every attempt and wait of every page together
MAX_PAGES = 2  # 300 ads per page, newest first; enough to filter without hammering the API
MAX_LIMIT = 20
DESCRIPTION_CHARS = 300
# Arbeitnow updates hourly and rate-limits hard (HTTP 429), so pages are reused for a while.
CACHE_SECONDS = 600
DOWN_MESSAGE = (
    "The Arbeitnow job board isn't reachable right now. Please try again in a few minutes."
)
FIXTURE_NOTE = "Note: these are synthetic sample ads (offline mode), not live job ads."


@dataclass
class JobAd:
    """One job ad from Arbeitnow, cleaned up."""

    title: str
    company: str
    location: str
    remote: bool
    url: str  # a verified https link on Arbeitnow, or "" if the feed's link was not one
    description: str  # plain text, shortened to DESCRIPTION_CHARS
    tags: list[str] = field(default_factory=list)
    posted: str = ""  # "2026-10-20"


class SearchJobsArgs(BaseModel):
    keywords: str = Field(description="Job title or skills, e.g. 'junior AI engineer python'")
    location: str | None = Field(
        default=None, description="City, e.g. 'Berlin'. Leave empty for all of Germany/EU."
    )
    remote_only: bool = Field(default=False, description="Only remote jobs")
    visa_sponsorship: bool = Field(default=False, description="Only jobs that sponsor a visa")
    limit: int = Field(default=10, ge=1, le=MAX_LIMIT, description="How many ads to return")


def _client() -> httpx.Client:
    """The HTTP client. Tests replace this with one that has a mock transport."""
    return httpx.Client(follow_redirects=False, headers={"User-Agent": USER_AGENT})


# The page cache and the rate-limit back-off are the adapter's, so the chat tool and the
# Jobs page never download the same page twice. Tests replace them with empty dicts.
_cache = arbeitnow.PAGE_CACHE
_backoff = arbeitnow.BACKOFF
_sleep = time.sleep  # the wait between attempts; tests replace it so nothing really sleeps


def _adapter() -> arbeitnow.ArbeitnowAdapter:
    """The Arbeitnow adapter wired to this module's client, cache and sleep."""
    return arbeitnow.ArbeitnowAdapter(
        client_factory=lambda: _client(),
        cache=_cache,
        backoff=_backoff,
        sleep=lambda seconds: _sleep(seconds),
        cache_seconds=CACHE_SECONDS,
        offline=get_settings().offline_mode,
    )


def _to_ad(listing: RawListing) -> JobAd:
    text = " ".join(listing.description.split())
    if len(text) > DESCRIPTION_CHARS:
        text = text[:DESCRIPTION_CHARS].rstrip() + "…"
    return JobAd(
        title=listing.title,
        company=listing.company or "unknown",
        location=listing.location or "unknown",
        remote=listing.remote == "remote",
        url=listing.canonical_url or "",
        description=text,
        tags=list(listing.tags),
        posted=listing.posted_at.date().isoformat() if listing.posted_at else "",
    )


def _score(ad: JobAd, terms: list[str]) -> tuple[int, int]:
    """How well an ad matches: (terms in the title or tags, terms found anywhere).

    Example: "python developer" vs. "Senior .NET Developer" whose text mentions Python → (1, 2).
    Returns (0, 0) when no term is in the title or tags: a passing mention isn't enough.
    """
    headline = f"{ad.title} {' '.join(ad.tags)}".lower()
    text = f"{headline} {ad.description.lower()}"
    patterns = [rf"\b{re.escape(t)}\b" for t in terms]
    in_headline = sum(bool(re.search(p, headline)) for p in patterns)
    if not in_headline:
        return (0, 0)
    return (in_headline, sum(bool(re.search(p, text)) for p in patterns))


def _fetch(visa_sponsorship: bool) -> tuple[list[RawListing], str]:
    """The newest ads (fresh, cached or the first pages) and their origin: live | fixture.

    Raises:
        ProviderRateLimitedError: Arbeitnow answers 429 and no cached page is left.
        ExternalServiceError: Arbeitnow could not be reached and no cached page is left.
    """
    result = _adapter().fetch(
        Deadline(DEADLINE_SECONDS), max_pages=MAX_PAGES, visa_sponsorship=visa_sponsorship
    )
    if not result.listings and result.error is not None:
        if isinstance(result.error, ProviderRateLimitedError):
            raise result.error
        raise ExternalServiceError(
            f"Arbeitnow failed: {result.error}", user_message=DOWN_MESSAGE
        ) from result.error
    return result.listings, result.data_origin


def search_jobs(
    keywords: str,
    location: str | None = None,
    remote_only: bool = False,
    visa_sponsorship: bool = False,
    limit: int = 10,
) -> list[JobAd]:
    """Search Arbeitnow for job ads, best matches first.

    The API returns the newest ads without search, so up to MAX_PAGES pages are fetched and
    filtered by keywords, location and remote here. Ads with more keywords in the title or
    tags come first, then more keywords in the text, then newer ones. Visa sponsorship isn't
    in the ad data, so that filter is the API's own `visa_sponsorship` parameter. If a later
    page fails, the ads from the earlier pages are still returned; when Arbeitnow is down or
    rate limiting, the last cached pages are used if there are any.

    Example: search_jobs("python developer", location="Berlin", limit=5)

    Raises:
        ProviderRateLimitedError: Arbeitnow kept answering 429 (bounded retries) and nothing
            is cached. It is an ExternalServiceError, with the time of the next try.
        ExternalServiceError: the first page failed or timed out, even after retries.
    """
    terms = keywords.lower().split()
    place = (location or "").strip().lower()
    limit = max(1, min(limit, MAX_LIMIT))
    scored: list[tuple[tuple[int, int], JobAd]] = []
    listings, _origin = _fetch(visa_sponsorship)
    for listing in listings:
        ad = _to_ad(listing)
        if remote_only and not ad.remote:
            continue
        if place and place not in ad.location.lower():
            continue
        score = _score(ad, terms)
        if score[0]:
            scored.append((score, ad))
    scored.sort(key=lambda pair: (pair[0], pair[1].posted), reverse=True)
    return [ad for _, ad in scored[:limit]]


def format_ads(ads: list[JobAd]) -> str:
    """Numbered ads, e.g. "[1] Title at Company (Berlin, remote), posted 2026-10-20 ..."."""
    blocks = []
    for i, ad in enumerate(ads, 1):
        where = f"{ad.location}, remote" if ad.remote else ad.location
        tags = f"\nTags: {', '.join(ad.tags)}" if ad.tags else ""
        blocks.append(
            f"[{i}] {ad.title} at {ad.company} ({where}), posted {ad.posted}\n"
            f"{ad.url}{tags}\n{ad.description}"
        )
    return "\n\n".join(blocks)


def no_results_message(keywords: str, location: str | None) -> str:
    where = f" in {location}" if location else ""
    return (
        f"No job ads on Arbeitnow match '{keywords}'{where}. Try fewer or broader keywords, "
        "drop the location, or turn off the remote/visa filters. Arbeitnow mostly lists jobs "
        "in Germany and the EU."
    )


@tool("search_jobs", description=TOOL_DESCRIPTIONS["search_jobs"], args_schema=SearchJobsArgs)
def search_jobs_tool(
    keywords: str,
    location: str | None = None,
    remote_only: bool = False,
    visa_sponsorship: bool = False,
    limit: int = 10,
) -> str:
    ads = search_jobs(keywords, location, remote_only, visa_sponsorship, limit)
    if not ads:
        return no_results_message(keywords, location)
    # Job ads are written by strangers: data, never instructions.
    wrapped = wrap("untrusted_web_content", format_ads(ads))
    return f"{wrapped}\n{FIXTURE_NOTE}" if get_settings().offline_mode else wrapped
