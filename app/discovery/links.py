# What: validates links from postings, alert emails and manual entries, and turns known portal
#       job links into one canonical form with the portal's job id. Pure string work.
# Why: posting text, email content and imported URLs are untrusted. A stored link is only ever
#      shown to the user to open; the server never requests it, so nothing here resolves a
#      host or follows a redirect. For the three portals a link is rebuilt from its job id, so
#      no tracking or sign-in token from an email survives in the database, and the same job
#      from two emails gets the same link (exact de-duplication).
# Used by: app/discovery/adapters/*, app/discovery/alert_parsers.py, app/discovery/service.py.

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_MAX_CHARS = 2_000
_HOST_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
# Names that only mean something inside a private network.
_PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".test")
_PATH_SAFE = re.compile(r"^[A-Za-z0-9\-._~%/]*$")

# Query parameters that track a click or carry a sign-in token; never stored.
_TRACKING_PREFIXES = ("utm_", "trk", "mc_", "pk_", "hsa_")
_TRACKING_NAMES = frozenset(
    {
        "gclid", "fbclid", "msclkid", "dclid", "yclid", "igshid", "ref", "refid", "trackingid",
        "lipi", "midtoken", "midsig", "eid", "otptoken", "sc_o", "sc_cmp", "ijt", "gh_src",
    }
)  # fmt: skip

PORTAL_DOMAINS: dict[str, tuple[str, ...]] = {
    "linkedin": ("linkedin.com",),
    "stepstone": (
        "stepstone.de",
        "stepstone.at",
        "stepstone.be",
        "stepstone.nl",
        "stepstone.fr",
        "stepstone.com",
    ),
    "xing": ("xing.com",),
    # Indeed's country sites are subdomains of indeed.com (de.indeed.com, uk.indeed.com).
    "indeed": ("indeed.com",),
}
# The domains a portal's alert emails come from: its own domains, and for Indeed the two
# mail domains its help page "How To Verify Emails From Indeed" names (checked 2026-12-14).
ALERT_SENDER_DOMAINS: dict[str, tuple[str, ...]] = {
    **PORTAL_DOMAINS,
    "indeed": ("indeed.com", "indeedemail.com", "indeedmail.com"),
}
# Adzuna's country sites: `redirect_url` of its API points to one of them.
ADZUNA_DOMAINS = (
    "adzuna.de", "adzuna.at", "adzuna.ch", "adzuna.co.uk", "adzuna.com", "adzuna.fr",
    "adzuna.nl", "adzuna.be", "adzuna.it", "adzuna.es", "adzuna.pl", "adzuna.com.au",
    "adzuna.ca", "adzuna.in", "adzuna.co.nz", "adzuna.sg", "adzuna.co.za", "adzuna.com.br",
    "adzuna.com.mx",
)  # fmt: skip
ARBEITSAGENTUR_JOB = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
_ARBEITSAGENTUR_REFNR = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-]{3,40}$")
# Arbeitnow's country boards. The feed (verified live on 2026-12-01) links ads on all five;
# a link on any other host is not stored.
ARBEITNOW_DOMAINS = (
    "arbeitnow.com",
    "arbeitnow.co.uk",
    "arbeitnow.fr",
    "arbeitnow.ch",
    "arbeitnow.nl",
)

_LINKEDIN_VIEW = re.compile(r"^/(?:comm/)?jobs/view/(?:[^/]*?-)?(?P<id>\d{6,20})/?$")
_STEPSTONE_JOB = re.compile(
    r"^/(?:stellenangebote|jobs)--(?P<slug>[A-Za-z0-9\-._~%]*?)-(?P<id>\d{5,12})-inline\.html$"
)
_XING_JOB = re.compile(r"^/jobs/(?P<slug>[A-Za-z0-9\-._~%]*?)-?(?P<id>\d{5,12})/?$")
# Indeed: the job key `jk` (16 hex digits) on its job and click pages, `vjk` on a search page.
_INDEED_JOB_PATHS = ("/viewjob", "/m/viewjob", "/rc/clk", "/pagead/clk", "/jobs", "/m/jobs")
_INDEED_KEY = re.compile(r"^[0-9a-f]{16}$")
_INDEED_COUNTRY_HOST = re.compile(r"^(?:www|[a-z]{2})\.indeed\.com$")


@dataclass(frozen=True)
class CanonicalLink:
    """A portal job link rebuilt from its parts: nothing from the original query survives."""

    url: str
    job_id: str


def host_in(host: str, domains: tuple[str, ...]) -> bool:
    """True if `host` is one of `domains` or a subdomain of one ("de.linkedin.com")."""
    host = host.lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _public_host(host: str) -> bool:
    """A normal public host name: has a dot, no IP literal, no private-network name."""
    host = host.lower().rstrip(".")
    if not host or len(host) > 253 or host == "localhost" or host.endswith(_PRIVATE_SUFFIXES):
        return False
    try:
        ipaddress.ip_address(host.strip("[]"))
        return False  # a literal address is never a job posting
    except ValueError:
        pass
    labels = host.split(".")
    well_formed = all(_HOST_LABEL.match(label) for label in labels)
    return len(labels) >= 2 and well_formed and not labels[-1].isdigit()


def _split_https(url: object):
    """The parts of a well-formed public https URL, or None."""
    if not isinstance(url, str):
        return None
    text = url.strip()
    if not text or len(text) > URL_MAX_CHARS or any(ch.isspace() or ord(ch) < 32 for ch in text):
        return None
    try:
        parts = urlsplit(text)
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode("ascii")
    except (ValueError, UnicodeError):
        return None
    if parts.scheme.lower() != "https" or parts.username or parts.password:
        return None
    if port not in (None, 443) or not _public_host(host):
        return None
    return parts._replace(scheme="https", netloc=host.lower())


def _is_tracking(name: str) -> bool:
    lowered = name.lower()
    return lowered in _TRACKING_NAMES or lowered.startswith(_TRACKING_PREFIXES)


def public_https_url(url: object) -> str | None:
    """A validated https link with tracking parameters and the fragment removed, else None.

    Accepts: https only, a public host name (no IP literal, no user:password, default port).
    Example: "https://jobs.example.com/role/7?utm_source=x#apply"
             → "https://jobs.example.com/role/7"
    """
    parts = _split_https(url)
    if parts is None:
        return None
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _is_tracking(k)
    ]
    return urlunsplit(parts._replace(query=urlencode(query), fragment=""))


def link_host(url: str | None) -> str | None:
    """The host of a stored link, for display next to it ("opens n26.com")."""
    if not url:
        return None
    return urlsplit(url).hostname


def _registered(host: str, domains: tuple[str, ...]) -> str:
    """The portal domain a host belongs to ("email.stepstone.at" → "stepstone.at")."""
    host = host.lower()
    return next(d for d in domains if host == d or host.endswith("." + d))


def _match_portal_job(portal: str, parts) -> CanonicalLink | None:
    """The canonical link if this URL (already on the portal's domain) names one job."""
    path = parts.path
    if not _PATH_SAFE.match(path):
        return None
    if portal == "linkedin":
        match = _LINKEDIN_VIEW.match(path)
        job_id = match.group("id") if match else None
        if job_id is None and path.startswith(("/jobs/", "/comm/jobs/")):
            current = dict(parse_qsl(parts.query)).get("currentJobId", "")
            job_id = current if re.fullmatch(r"\d{6,20}", current) else None
        if job_id is None:
            return None
        return CanonicalLink(f"https://www.linkedin.com/jobs/view/{job_id}", job_id)
    if portal == "stepstone":
        match = _STEPSTONE_JOB.match(path)
        if match is None:
            return None
        domain = _registered(parts.netloc, PORTAL_DOMAINS["stepstone"])
        url = f"https://www.{domain}/stellenangebote--{match['slug']}-{match['id']}-inline.html"
        return CanonicalLink(url, match["id"])
    if portal == "xing":
        match = _XING_JOB.match(path)
        if match is None:
            return None
        slug = match["slug"].rstrip("-")
        tail = f"{slug}-{match['id']}" if slug else match["id"]
        return CanonicalLink(f"https://www.xing.com/jobs/{tail}", match["id"])
    if portal == "indeed":
        if parts.path.rstrip("/") not in _INDEED_JOB_PATHS:
            return None
        query = dict(parse_qsl(parts.query))
        key = (query.get("jk") or query.get("vjk") or "").lower()
        if not _INDEED_KEY.match(key):
            return None
        host = parts.netloc.lower()
        host = host if _INDEED_COUNTRY_HOST.match(host) else "www.indeed.com"
        return CanonicalLink(f"https://{host}/viewjob?jk={key}", key)
    return None


def is_portal_url(portal: str, url: object) -> bool:
    """True if `url` is a valid https link on one of the portal's own domains."""
    parts = _split_https(url)
    return parts is not None and host_in(parts.netloc, PORTAL_DOMAINS[portal])


def portal_job_link(portal: str, url: object) -> CanonicalLink | None:
    """The canonical job link behind a link from one of the portal's emails, without a request.

    Handles the direct form (`linkedin.com/comm/jobs/view/<id>?trackingId=…`,
    `stepstone.de/stellenangebote--…-<id>-inline.html?cid=…`, `xing.com/jobs/…-<id>?ijt=…`)
    and a redirect on the portal's own domain that carries the target in a query parameter.
    Anything else (another domain, http, javascript:, an opaque click tracker) → None.
    """
    parts = _split_https(url)
    if parts is None or not host_in(parts.netloc, PORTAL_DOMAINS[portal]):
        return None
    direct = _match_portal_job(portal, parts)
    if direct is not None:
        return direct
    for _name, value in parse_qsl(parts.query):
        inner = _split_https(value)
        if inner is not None and host_in(inner.netloc, PORTAL_DOMAINS[portal]):
            embedded = _match_portal_job(portal, inner)
            if embedded is not None:
                return embedded
    return None


def detect_portal_job(url: object) -> tuple[str, CanonicalLink] | None:
    """(portal, canonical link) if a pasted link is a LinkedIn, Stepstone or XING job."""
    for portal in PORTAL_DOMAINS:
        found = portal_job_link(portal, url)
        if found is not None:
            return portal, found
    return None


def arbeitnow_link(url: object) -> str | None:
    """A posting link from the Arbeitnow feed: https on one of its own domains, else None."""
    parts = _split_https(url)
    if parts is None or not host_in(parts.netloc, ARBEITNOW_DOMAINS):
        return None
    return urlunsplit(parts._replace(query="", fragment=""))


def adzuna_link(url: object) -> str | None:
    """Adzuna's `redirect_url`: https on one of Adzuna's own sites, else None.

    Kept whole (query included): Adzuna's terms ask to send the user through this link, and
    it is the only place the app sends the user for an Adzuna listing. The server never opens
    it.
    """
    parts = _split_https(url)
    if parts is None or not host_in(parts.netloc, ADZUNA_DOMAINS):
        return None
    return urlunsplit(parts._replace(fragment=""))


def arbeitsagentur_link(refnr: object) -> str | None:
    """The Jobsuche page of one Bundesagentur listing, built from its reference number
    ("10001-1002716922-S"), else None."""
    value = str(refnr or "").strip()
    if not _ARBEITSAGENTUR_REFNR.match(value):
        return None
    return ARBEITSAGENTUR_JOB.format(refnr=value)
