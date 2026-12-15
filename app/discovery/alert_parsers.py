# What: reads the job cards (title, company, location, posting link) out of a LinkedIn job
#       alert, a Stepstone JobAgent email, a XING job alert or an Indeed job alert, in English
#       or German.
# Why: these portals offer no search API this project may use, but the user already receives
#      their alerts by email. An email is untrusted input: scripts and styles are dropped,
#      only text is kept, and a link is kept only if it is an https job link on the portal's
#      own domain (rebuilt from its job id, app/discovery/links.py). No link in an email is
#      ever requested. A card whose link cannot be verified is kept without a link and flagged.
# Used by: app/discovery/alerts.py, tests/test_discovery_alerts.py.
#
# How a card is found. The portals change their email markup often, so the parser relies on
# the one stable thing: the link to the job.
#   HTML part: every <a> whose href is a job link of the portal starts a card. Its title is
#     the link text; company and location are the next text lines of the smallest surrounding
#     element that belongs to this job alone.
#   Text part (used when the HTML part gives nothing): a block of lines separated by empty
#     lines, with the title first, then company and location, and a line with the job link.
# The fixtures in data/fixtures/discovery/alerts/ are synthetic emails with this structure;
# the parsers were not run against a real mailbox (docs/DISCOVERY.md, "Not verified").

import re
from dataclasses import dataclass

from lxml import etree
from lxml import html as lxml_html

from app.discovery import derive, links
from app.discovery.derive import fold
from app.discovery.links import CanonicalLink
from app.validation.validators import clean_line

MAX_EMAIL_CHARS = 2_000_000
MAX_CARDS = 60  # Stepstone sends at most 30 per email; anything far beyond is not an alert
MAX_ASCENT = 8
TITLE_MIN_CHARS, TITLE_MAX_CHARS = 3, 160

_BLOCK_TAGS = frozenset(
    {"p", "div", "td", "th", "tr", "table", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
     "br", "section", "article", "header", "footer"}
)  # fmt: skip
_DROP_XPATH = "//script|//style|//noscript|//template|//head|//iframe|//object|//comment()"

# Link texts and lines that are buttons or badges, not a title, company or location.
_BUTTON = re.compile(
    r"^(view job|see job|view all jobs|see all jobs|see more jobs|view more|show all|apply|"
    r"apply now|easy apply|job ansehen|jobs ansehen|zum job|zur stelle|zur stellenanzeige|"
    r"stellenanzeige ansehen|jetzt bewerben|bewerben|details|details ansehen|mehr jobs|"
    r"mehr erfahren|alle jobs|alle jobs anzeigen|alle jobs ansehen|alle anzeigen|"
    r"read|read more|learn more|weiterlesen|mehr lesen|"
    r"weitere jobs.*|more jobs.*|schnellbewerbung|einfach bewerben)$"
    r"|.*\b(unsubscribe|abmelden|abbestellen|einstellungen|settings|privacy|datenschutz|"
    r"impressum|help center|hilfe|im browser|in browser|manage|verwalten|learn why|terms|agb|"
    r"nutzungsbedingungen)\b.*"
)
_BADGE = re.compile(
    r"^(new|neu|promoted|anzeige|gesponsert|sponsored|top match|actively recruiting|"
    r"be an early applicant|fruhbewerber|easy apply|schnellbewerbung|einfach bewerben|"
    r"vollzeit|teilzeit|full[\s-]?time|part[\s-]?time|festanstellung|permanent|"
    r"(vor |posted )?\d+\s*(day|days|hour|hours|week|weeks|tag|tagen|stunde|stunden|woche|wochen)"
    r"( ago)?|(posted|veroffentlicht|erschienen)\b.*|.*\d[\d.,]*\s*(€|eur|k)\b.*|"
    r"\d+\s*(school )?alumni.*|\d+\s*(kontakte|connections?).*)$"
)
_SEPARATORS = re.compile(r"\s+[·•|]\s+")
_URL = re.compile(r"https?://[^\s<>\"')\]]+")
_TEXT_LINK_LABEL = re.compile(
    r"^(view job|see job|apply|job ansehen|zum job|zur stellenanzeige|jetzt bewerben|link)\s*:?\s*$"
)
_LEADING_NUMBER = re.compile(r"^\(?\d{1,2}[.)]\s+")


@dataclass(frozen=True)
class AlertCard:
    """One job from an alert email. Every text is plain and still untrusted."""

    title: str
    company: str | None
    location: str | None
    link: CanonicalLink | None
    # ok | unresolved (a tracking link on the portal's domain that needs a request to
    # resolve, so it is not stored) | rejected (not an https link of the portal) | missing
    link_status: str

    @property
    def remote(self) -> str:
        return derive.remote_mode(self.title, self.location)


def _is_button(text: str) -> bool:
    return _BUTTON.match(fold(text)) is not None


def _is_title(text: str) -> bool:
    return (
        TITLE_MIN_CHARS <= len(text) <= TITLE_MAX_CHARS
        and any(ch.isalpha() for ch in text)
        and not _is_button(text)
        and not _URL.search(text)
    )


def _company_and_location(lines: list[str]) -> tuple[str | None, str | None]:
    """The first two meaningful lines after the title; "Company · City" on one line is split."""
    useful = [x for x in lines if not _is_button(x) and not _BADGE.match(fold(x))]
    useful = [x for x in useful if not _URL.search(x)]
    if not useful:
        return None, None
    parts = _SEPARATORS.split(useful[0], maxsplit=1)
    if len(parts) == 2:
        return derive.one_line(parts[0], 200), derive.one_line(parts[1], 200)
    location = useful[1] if len(useful) > 1 else None
    return derive.one_line(useful[0], 200), derive.one_line(location, 200) if location else None


# ---------------------------------------------------------------- HTML part


def _lines(element) -> list[str]:
    """The visible text of an element, one entry per line of the layout."""
    chunks: list[str] = []

    def walk(node) -> None:
        if not isinstance(node.tag, str):
            return
        block = node.tag.lower() in _BLOCK_TAGS
        if block:
            chunks.append("\n")
        if node.text:
            chunks.append(node.text)
        for child in node:
            walk(child)
            if child.tail:
                chunks.append(child.tail)
        if block:
            chunks.append("\n")

    walk(element)
    lines = (clean_line(line) for line in "".join(chunks).split("\n"))
    return [line for line in lines if line]


def _anchor_text(anchor) -> str:
    return clean_line(anchor.text_content())


def _after_title(lines: list[str], title: str) -> list[str]:
    """The lines that follow the title line (company, location, badges)."""
    wanted = fold(title)
    for index, line in enumerate(lines):
        if fold(line) == wanted:
            return lines[index + 1 :]
    return [line for line in lines if wanted not in fold(line)]


def _card_lines(anchor, key: str, keys: dict, title: str) -> list[str]:
    """The lines after the title in the smallest element around `anchor` that holds this job
    only and has room for a company and a location."""
    element, rest = anchor, _after_title(_lines(anchor), title)
    for _ in range(MAX_ASCENT):
        parent = element.getparent()
        if parent is None or not isinstance(parent.tag, str) or parent.tag.lower() == "html":
            break
        others = {keys[a] for a in parent.iter("a") if a in keys} - {key}
        if others:
            break
        element, rest = parent, _after_title(_lines(parent), title)
        if len(rest) >= 2:
            break
    return rest


def _parse_html(portal: str, markup: str) -> list[AlertCard]:
    """Job cards of the HTML part. Unparseable markup → no cards."""
    try:
        root = lxml_html.fromstring(markup[:MAX_EMAIL_CHARS])
    except (etree.ParserError, etree.XMLSyntaxError, ValueError):
        return []
    for node in root.xpath(_DROP_XPATH):
        node.drop_tree()

    resolved: dict = {}  # anchor → "id:<job id>"
    tracked: dict = {}  # anchor → "t:<title>" (own-domain link without a readable job id)
    found: dict[str, CanonicalLink] = {}
    for anchor in root.iter("a"):
        href = (anchor.get("href") or "").strip()
        link = links.portal_job_link(portal, href)
        if link is not None:
            resolved[anchor] = f"id:{link.job_id}"
            found[f"id:{link.job_id}"] = link
        elif links.is_portal_url(portal, href) and _is_title(_anchor_text(anchor)):
            tracked[anchor] = f"t:{fold(_anchor_text(anchor))}"
    # Opaque tracking links are only trusted to mark cards when the email has no readable job
    # link at all; otherwise they are footer and navigation links.
    keys = resolved or tracked

    cards: dict[str, AlertCard] = {}
    for anchor, key in keys.items():
        title = _anchor_text(anchor)
        if key in cards or not _is_title(title):
            continue
        company, location = _company_and_location(_card_lines(anchor, key, keys, title))
        if key not in found and (company is None or location is None):
            continue  # without a readable job link only the full card shape counts as a job
        link = found.get(key)
        status = "ok" if link else "unresolved"
        shown = derive.one_line(title, 200) or title
        cards[key] = AlertCard(shown, company, location, link, status)
        if len(cards) >= MAX_CARDS:
            break
    return list(cards.values())


# ---------------------------------------------------------------- text part


def _parse_text(portal: str, text: str) -> list[AlertCard]:
    """Job cards of the plain-text part: blocks of title / company / location / link."""
    cards: dict[str, AlertCard] = {}
    for block in re.split(r"\n\s*\n", text[:MAX_EMAIL_CHARS].replace("\r\n", "\n")):
        raw_lines = [clean_line(line) for line in block.split("\n")]
        urls = [u.rstrip(".,;") for line in raw_lines for u in _URL.findall(line)]
        if not urls:
            continue
        kept: list[str] = []
        for line in raw_lines:
            line = clean_line(_URL.sub("", line)).rstrip(":").strip()
            if line and not _TEXT_LINK_LABEL.match(fold(line)):
                kept.append(_LEADING_NUMBER.sub("", line))
        if not kept or not _is_title(kept[0]):
            continue
        link = next((x for x in (links.portal_job_link(portal, u) for u in urls) if x), None)
        company, location = _company_and_location(kept[1:])
        if link is None and (company is None or location is None):
            continue  # without a job link a block needs the full card shape to count
        if link is not None:
            status = "ok"
        else:
            own = any(links.is_portal_url(portal, u) for u in urls)
            status = "unresolved" if own else "rejected"
        key = f"id:{link.job_id}" if link else f"t:{fold(kept[0])}|{fold(company or '')}"
        title = derive.one_line(kept[0], 200) or kept[0]
        cards.setdefault(key, AlertCard(title, company, location, link, status))
        if len(cards) >= MAX_CARDS:
            break
    return list(cards.values())


# ---------------------------------------------------------------- per portal


def parse_alert(portal: str, html: str, text: str) -> list[AlertCard]:
    """The job cards of one alert email: the HTML part first, the text part as a fallback."""
    cards = _parse_html(portal, html) if html.strip() else []
    return cards or (_parse_text(portal, text) if text.strip() else [])


def parse_linkedin(html: str, text: str = "") -> list[AlertCard]:
    """LinkedIn job alert ("Job alerts on LinkedIn"): links like /comm/jobs/view/<id>."""
    return parse_alert("linkedin", html, text)


def parse_stepstone(html: str, text: str = "") -> list[AlertCard]:
    """Stepstone JobAgent: links like /stellenangebote--<slug>-<id>-inline.html."""
    return parse_alert("stepstone", html, text)


def parse_xing(html: str, text: str = "") -> list[AlertCard]:
    """XING job alert: links like /jobs/<slug>-<id>."""
    return parse_alert("xing", html, text)


def parse_indeed(html: str, text: str = "") -> list[AlertCard]:
    """Indeed job alert: links carrying the job key, like /rc/clk?jk=<16 hex> or
    /viewjob?jk=<16 hex> on indeed.com or a country site (de.indeed.com)."""
    return parse_alert("indeed", html, text)


PARSERS = {
    "linkedin": parse_linkedin,
    "stepstone": parse_stepstone,
    "xing": parse_xing,
    "indeed": parse_indeed,
}
