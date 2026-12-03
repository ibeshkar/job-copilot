# What: the web of offline mode (JOBCOPILOT_OFFLINE=true): `search()` answers a web search
#       in the shape of the search provider's answer, and `page_text()` returns the text of a
#       demo job page, both from the synthetic fixtures in data/fixtures/offline/ (plus the
#       synthetic job ads of data/fixtures/discovery/, which the offline job search lists).
# Why: company research, the salary estimate and "add a job by link" need web content, and in
#      offline mode nothing may leave the machine. The content is made up and says so in
#      every title ("synthetic sample"); a company the fixtures don't know gets no results
#      (the app then says it found nothing), and a link that is not a demo page fails with a
#      typed error instead of an invented page.
# Used by: app/tools/company.py (`_tavily_search`), app/services/web_fetch.py
#          (`fetch_page_text`), app/offline/seed.py, tests/test_offline_web.py.

import json
import re
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from html import unescape
from typing import Any

from app.config import PROJECT_ROOT
from app.guards.url_authorization import canonical_url
from app.offline.errors import OfflinePageUnavailableError

FIXTURE_DIR = PROJECT_ROOT / "data" / "fixtures" / "offline"
DISCOVERY_FIXTURES = PROJECT_ROOT / "data" / "fixtures" / "discovery"
SAMPLE_LABEL = "synthetic sample"  # in the title of every result, so no screen hides it
SALARY_SPREAD = 0.12  # the low and high of a salary sample, around the typical value
MONTHS = 12

_QUOTED = re.compile(r'"([^"]{2,80})"')
_SALARY_QUERY = re.compile(r"\b(?:salary|gehalt)\b", re.IGNORECASE)
_LEVEL = re.compile(r"\b(intern|junior|mid|senior|lead|staff)\b", re.IGNORECASE)


@lru_cache(maxsize=1)
def fixtures() -> dict[str, Any]:
    """The synthetic web content, read once per process."""
    return json.loads((FIXTURE_DIR / "web.json").read_text(encoding="utf-8"))


def _today() -> date:
    """Today's date; news dates are counted back from it. Tests replace this function."""
    return datetime.now(UTC).date()


# ---------------------------------------------------------------- company search


def _company(query: str) -> dict[str, Any] | None:
    """The fixture company a query names in quotes ('"Kranich Health GmbH" company …')."""
    quoted = _QUOTED.search(query)
    name = (quoted.group(1) if quoted else query).lower()
    for company in fixtures()["companies"]:
        if company["match"] in name:
            return company
    return None


def _news(company: dict[str, Any]) -> list[dict[str, str]]:
    today = _today()
    return [
        {
            "title": item["title"],
            "url": item["url"],
            "content": item["content"],
            "published_date": (today - timedelta(days=item["days_ago"])).isoformat(),
        }
        for item in company["news"]
    ]


def _pages(company: dict[str, Any]) -> list[dict[str, str]]:
    return [dict(page) for page in company["pages"]]


# ---------------------------------------------------------------- salary search


def _euros(amount: float) -> str:
    """A yearly amount as fixtures write it: 63480.0 → "€63,500" (rounded to 500)."""
    return f"€{round(amount / 500) * 500:,}"


def _salary_results(query: str, include_domains: list[str] | None) -> list[dict[str, str]]:
    """Made-up salary pages for the role and place a salary query names.

    The role decides the family (AI, data, mobile, backend), a level word and a city scale
    it. A role no family covers gets no results, so the estimate says "not enough data".
    """
    table = fixtures()["salaries"]
    lowered = query.lower()
    family = next(
        (f for f in table["families"] if any(word in lowered for word in f["match"])), None
    )
    if family is None:
        return []
    level = _LEVEL.search(lowered)
    place = next((name for name in table["places"] if name in lowered), None)
    typical = family["typical"] * table["levels"].get(level.group(1) if level else "mid", 1.0)
    typical *= table["places"].get(place or "", 1.0)
    role = f"{level.group(1).capitalize()} " if level else ""
    role += family["name"]
    city = (place or "Germany").capitalize()
    slug = re.sub(r"[^a-z0-9]+", "-", f"{role} {city}".lower()).strip("-")
    low, high = typical * (1 - SALARY_SPREAD), typical * (1 + SALARY_SPREAD)

    if include_domains:  # the official statistics query: one monthly median
        monthly = round(typical / MONTHS / 50) * 50
        return [
            {
                "title": f"{role} in {city}: median pay ({SAMPLE_LABEL})",
                "url": f"https://statistik.example/entgelt/{slug}",
                "content": f"Median gross monthly pay for {role} in {city}: "
                f"€{monthly:,} per month.",
            }
        ]
    return [
        {
            "title": f"{role} salary in {city} ({SAMPLE_LABEL})",
            "url": f"https://gehalt.example/{slug}",
            "content": f"{role} salaries in {city} range from {_euros(low)} to {_euros(high)} "
            "gross per year.",
        },
        {
            "title": f"What does a {role} earn in {city}? ({SAMPLE_LABEL})",
            "url": f"https://salary-compass.example/{slug}",
            "content": f"The average {role} salary in {city} is {_euros(typical)} gross per year.",
        },
        {
            "title": f"{role} pay report for {city} ({SAMPLE_LABEL})",
            "url": f"https://jobs-report.example/pay/{slug}",
            "content": f"Employers in {city} pay a {role} about {_euros(typical * 0.96)} "
            f"gross per year; with several years of experience up to {_euros(high * 1.04)}.",
        },
    ]


# ---------------------------------------------------------------- the two entry points


def search(
    query: str,
    max_results: int,
    include_domains: list[str] | None = None,
    topic: str = "general",
    time_range: str | None = None,
) -> dict[str, Any]:
    """The offline answer to one web search, shaped like the search provider's:
    `{"results": [{"title", "url", "content", "published_date"?}]}`.

    Salary queries get made-up salary pages, a query naming a fixture company gets that
    company's pages (or its dated news for `topic="news"`), anything else gets no results.
    """
    if _SALARY_QUERY.search(query):
        results = _salary_results(query, include_domains)
    else:
        company = _company(query)
        if company is None:
            results = []
        elif topic == "news":
            results = _news(company)
        else:
            results = _pages(company)
    return {"results": results[:max_results], "data_origin": "fixture"}


def demo_postings() -> list[dict[str, str]]:
    """The demo job postings: {"url", "file", "title", "company", "demo_role"} each."""
    return [dict(posting) for posting in fixtures()["postings"]]


def posting_text(posting: dict[str, str]) -> str:
    """The text of one demo posting."""
    return (FIXTURE_DIR / posting["file"]).read_text(encoding="utf-8")


def demo_pages() -> dict[str, dict[str, str]]:
    """The demo job pages of offline mode: canonical link → its posting."""
    return {(canonical_url(p["url"]) or p["url"]): p for p in demo_postings()}


def page_text(url: str) -> str:
    """The text of a demo job page.

    Raises:
        OfflinePageUnavailableError: the link is not one of the demo pages. Offline mode
            never downloads anything, so there is no other page it could return.
    """
    key = canonical_url(url) or url
    posting = demo_pages().get(key)
    if posting is not None:
        return posting_text(posting)
    ad = sample_ads().get(key)
    if ad is not None:
        return ad
    raise OfflinePageUnavailableError("offline mode: not a demo page")


# ---------------------------------------------------------------- job ads of the job search

_BLOCK_END = re.compile(r"</(?:p|h\d|li|ul|ol|div)>|<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")


def _plain(html_text: str) -> str:
    """The text of a fixture ad's HTML description, one block per line."""
    text = _TAG.sub("", _BLOCK_END.sub("\n", html_text))
    lines = (" ".join(unescape(line).split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _ad_text(ad: dict[str, Any]) -> str:
    """One job ad of the discovery fixtures as the text of its job page."""
    remote = str(ad.get("remote", "")).lower() == "true"
    location = f"{ad.get('location') or 'unknown'}{' (remote)' if remote else ''}"
    tags = ad.get("tags") or []
    lines = [
        f"# {ad['title']}",
        "",
        f"Company: {ad.get('company_name') or 'unknown'}",
        f"Location: {location}",
        *([f"Tags: {', '.join(str(t) for t in tags)}"] if tags else []),
        "",
        _plain(ad.get("description") or ""),
    ]
    return "\n".join(lines).strip() + "\n"


@lru_cache(maxsize=1)
def sample_ads() -> dict[str, str]:
    """The synthetic job ads the offline job search returns (data/fixtures/discovery/
    arbeitnow_page_*.json, owned by the discovery workstream) as job pages: canonical link →
    page text. So "open the first one" after a job search reads the ad instead of failing."""
    pages: dict[str, str] = {}
    for path in sorted(DISCOVERY_FIXTURES.glob("arbeitnow_page_*.json")):
        for ad in json.loads(path.read_text(encoding="utf-8")).get("data", []):
            url = str(ad.get("url") or "")
            if url and ad.get("title"):
                pages.setdefault(canonical_url(url) or url, _ad_text(ad))
    return pages
