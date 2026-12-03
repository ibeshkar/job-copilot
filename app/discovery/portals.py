# What: the catalogue of discovery sources (what each one is, how the app may use it, what
#       it covers, how to credit it) and the "continue searching on the portal" links.
# Why: no job-search API of LinkedIn, Stepstone or XING is available to this project (checked
#      on 2026-12-01 against the providers' own pages, sources in docs/DISCOVERY.md):
#      LinkedIn's Talent APIs are for approved partners and post or sync jobs rather than
#      search them; Stepstone's documented interfaces take job feeds and applications from
#      customers and HR-tech partners; XING's developer, help and terms pages refused
#      automated access, so nothing about XING could be verified (`access_verified=False`).
#      The app therefore neither invents endpoints nor scrapes. For these portals it offers
#      two honest things: importing the job-alert emails the user already receives (a
#      separate opt-in per portal) and a search link the user can open themselves. Such a
#      link is navigation, not a search result.
# Used by: app/discovery/service.py, app/api/routers/discovery.py.

from dataclasses import dataclass
from urllib.parse import quote, quote_plus

from app.discovery.adapters import arbeitnow, greenhouse
from app.discovery.matching import SearchCriteria

VERIFIED_ON = "2026-12-01"
PORTALS: tuple[str, ...] = ("linkedin", "stepstone", "xing")


@dataclass(frozen=True)
class SourceInfo:
    """Fixed facts about one source."""

    source: str
    name: str
    # live_search: an adapter fetches listings. alert_import: only the user's own alert
    # emails are imported, plus a link to search on the portal.
    integration: str
    # open_api | public_company_feed | partner_credentials_required | no_public_api
    access: str
    coverage: str
    attribution: str
    site_url: str
    docs_url: str
    permitted_use: str
    missing_credentials: str | None = None  # what the project would need for a live search
    # False: the provider's own pages could not be opened when access was checked, so
    # `access` and `permitted_use` are the cautious assumption, not a verified fact.
    access_verified: bool = True
    alert_help_url: str | None = None
    alert_senders: tuple[str, ...] = ()  # sender domains of the portal's alert emails


CATALOGUE: dict[str, SourceInfo] = {
    "arbeitnow": SourceInfo(
        source="arbeitnow",
        name=arbeitnow.NAME,
        integration="live_search",
        access="open_api",
        coverage=arbeitnow.COVERAGE,
        attribution=arbeitnow.ATTRIBUTION,
        site_url=arbeitnow.SITE_URL,
        docs_url="https://www.arbeitnow.com/blog/job-board-api",
        permitted_use=(
            "Free public API without a key. Arbeitnow's terms ask for a link back to "
            "arbeitnow.com, say the permission can be revoked at any time, and ask to get in "
            "touch for commercial use. Please do not abuse it (the feed says so itself)."
        ),
    ),
    "greenhouse": SourceInfo(
        source="greenhouse",
        name=greenhouse.NAME,
        integration="live_search",
        access="public_company_feed",
        coverage="One company per board: only the jobs of the companies you add.",
        attribution=greenhouse.ATTRIBUTION,
        site_url=greenhouse.SITE_URL,
        docs_url=greenhouse.DOCS_URL,
        permitted_use=(
            "Documented Job Board API; only submitting an application needs a key, reading a "
            "board does not. Requests may be rate limited. The documentation describes it for "
            "a company's own careers page and says nothing about other uses."
        ),
    ),
    "linkedin": SourceInfo(
        source="linkedin",
        name="LinkedIn",
        integration="alert_import",
        access="partner_credentials_required",
        coverage="Only the jobs LinkedIn sends you in job-alert emails. No live search.",
        attribution="Imported from your LinkedIn job-alert emails.",
        site_url="https://www.linkedin.com/jobs/",
        docs_url="https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access",
        permitted_use=(
            "LinkedIn's job APIs need LinkedIn's approval as a Talent Solutions partner and "
            "post or sync jobs rather than search them; its user agreement forbids bots and "
            "scraping. Not used by this app."
        ),
        missing_credentials=(
            "LinkedIn Talent Solutions partner approval and a signed API agreement. No job "
            "search API is documented even for partners, and LinkedIn says it is not "
            "accepting new partners for its Job Posting API."
        ),
        alert_help_url="https://www.linkedin.com/help/linkedin/answer/a511279",
        alert_senders=("linkedin.com",),
    ),
    "stepstone": SourceInfo(
        source="stepstone",
        name="Stepstone",
        integration="alert_import",
        access="no_public_api",
        coverage="Only the jobs Stepstone's JobAgent emails you. No live search.",
        attribution="Imported from your Stepstone JobAgent emails.",
        site_url="https://www.stepstone.de/",
        docs_url="https://api.stepstone.com/",
        permitted_use=(
            "Stepstone documents interfaces for customers and HR-tech partners to deliver job "
            "feeds and receive applications; no interface for searching jobs is published, "
            "and its terms of use forbid scraping and bots. Not used by this app."
        ),
        missing_credentials=(
            "A Stepstone customer or HR-tech partner agreement; even then no documented "
            "search interface exists."
        ),
        alert_help_url="https://www.stepstone.de/content/at/at/help/jobagent.html",
        alert_senders=("stepstone.de", "stepstone.at", "stepstone.be", "stepstone.nl",
                       "stepstone.fr", "stepstone.com"),
    ),
    "xing": SourceInfo(
        source="xing",
        name="XING",
        integration="alert_import",
        access="no_public_api",
        coverage="Only the jobs XING sends you in job-alert emails. No live search.",
        attribution="Imported from your XING job-alert emails.",
        site_url="https://www.xing.com/jobs",
        docs_url="https://dev.xing.com/",
        permitted_use=(
            "Not verified: XING's developer, help and terms pages refused automated access "
            "when this was checked, so no job-search API, its terms or its job-alert emails "
            "could be confirmed. The app assumes there is no open API and does not call XING."
        ),
        missing_credentials=(
            "Not verified. Presumably a XING partner agreement, if XING offers one for job "
            "search."
        ),
        access_verified=False,
        alert_help_url="https://help.xing.com/hc/de/articles/31499233653661",
        alert_senders=("xing.com",),
    ),
}  # fmt: skip


@dataclass(frozen=True)
class PortalLink:
    """A search on a portal for the user to open themselves. Not an integrated result."""

    portal: str
    name: str
    url: str
    note: str


def _query(criteria: SearchCriteria) -> str:
    """The words sent to a portal when the user opens the link: role and required keywords."""
    return " ".join(part for part in (criteria.role, *criteria.keywords_all) if part).strip()


def _place(criteria: SearchCriteria) -> str:
    return next(iter([*criteria.locations, *criteria.remote_in]), "")


def _slug(text: str) -> str:
    return quote("-".join(text.lower().split()), safe="-")


def portal_links(criteria: SearchCriteria) -> list[PortalLink]:
    """Links to continue the search on LinkedIn, Stepstone and XING.

    Built from fixed templates and the user's own criteria (role, required keywords, first
    place), URL-encoded. The server never opens them; opening one sends those words to the
    portal from the user's browser.
    """
    query, place = _query(criteria), _place(criteria)
    note = "Opens the portal's own search in your browser. Results there are not imported."
    linkedin = f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(query)}"
    if place:
        linkedin += f"&location={quote_plus(place)}"
    xing = f"https://www.xing.com/jobs/search?keywords={quote_plus(query)}"
    if place:
        xing += f"&location={quote_plus(place)}"
    if query and place:
        stepstone = f"https://www.stepstone.de/jobs/{_slug(query)}/in-{_slug(place)}"
    elif query:
        stepstone = f"https://www.stepstone.de/jobs/{_slug(query)}"
    elif place:
        stepstone = f"https://www.stepstone.de/jobs/in-{_slug(place)}"
    else:
        stepstone = "https://www.stepstone.de/jobs"
    return [
        PortalLink("linkedin", "LinkedIn", linkedin, note),
        PortalLink("stepstone", "Stepstone", stepstone, note),
        PortalLink("xing", "XING", xing, note),
    ]
