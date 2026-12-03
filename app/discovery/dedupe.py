# What: decides when two listings are the same role: the normalised company and title used
#       as a grouping key, and the checks (location, dates) that must also agree.
# Why: the same role is often posted on several portals. Showing it once, with every source
#      link, saves the user from reading and tracking it twice. Wrongly merging two different
#      roles would hide a job, so the rule is deliberately strict: listings are *grouped*
#      (each keeps its own row, link and freshness), never merged, and only when company,
#      title, place and time all agree. "Senior" vs "Junior", another company or another city
#      is always a different role.
# Used by: app/discovery/service.py (`upsert_listing`), tests/test_discovery_dedupe.py.
#
# Exact duplicates are a different thing and are handled by the store: the same
# (provider, provider job id) or the same validated canonical link is ONE row that is updated.

import re
from datetime import UTC, datetime, timedelta

from app.discovery.derive import fold

GROUP_WINDOW = timedelta(days=30)  # cross-postings appear within weeks, re-posts months apart

# Legal forms and filler that differ between portals for the same employer.
_COMPANY_NOISE = re.compile(
    r"\b(gmbh|mbh|ag|se|kg|kgaa|ug|ohg|gbr|ev|e v|co|inc|ltd|llc|plc|corp|corporation|limited|"
    r"bv|b v|sarl|srl|nv|haftungsbeschrankt)\b"
)
# Gender and form markers German and EU postings add to the title.
_TITLE_MARKERS = re.compile(
    r"\(\s*(?:[mwfdxi]|gn|all genders?|alle geschlechter|div)"
    r"(?:\s*[/|*,]\s*(?:[mwfdxi]|gn|div|divers))*\s*\)"
    r"|\b[mwf]\s*/\s*[mwf]\s*/\s*[dxi]\b"
    r"|\(\s*all genders\s*\)"
)
_NON_WORD = re.compile(r"[^a-z0-9+#]+")

# Different spellings of the same city.
_CITY_ALIASES = {
    "munchen": "munich",
    "koln": "cologne",
    "nurnberg": "nuremberg",
    "wien": "vienna",
    "zurich": "zurich",
    "frankfurt am main": "frankfurt",
    "frankfurt main": "frankfurt",
}
# Location parts that say nothing about the city.
_NOT_A_CITY = frozenset(
    {"germany", "deutschland", "de", "remote", "hybrid", "europe", "eu", "emea", "dach",
     "home office"}
)  # fmt: skip


def normalise_company(name: str | None) -> str:
    """ "Nordlicht Mobility GmbH & Co. KG" → "nordlicht mobility". "" when unknown."""
    text = _NON_WORD.sub(" ", fold(name or ""))
    return " ".join(_COMPANY_NOISE.sub(" ", text).split())


def normalise_title(title: str | None) -> str:
    """ "Senior Android Engineer (m/w/d)" → "senior android engineer".

    Only markers that never change the role are removed. Level words (Senior, Junior), the
    role noun (Engineer vs Developer) and the specialism stay, so they keep roles apart.
    """
    text = _TITLE_MARKERS.sub(" ", fold(title or ""))
    return " ".join(_NON_WORD.sub(" ", text).split())


def city_of(location: str | None) -> str | None:
    """The city a location names, folded: "Berlin, Germany (Hybrid)" → "berlin". None if none."""
    for part in re.split(r"[,;/|()·•]| - ", fold(location or "")):
        words = " ".join(_NON_WORD.sub(" ", part).split())
        words = _CITY_ALIASES.get(words, words)
        if words and words not in _NOT_A_CITY and not words.isdigit():
            return words
    return None


def locations_compatible(a: str | None, b: str | None) -> bool:
    """True only when both listings name the same city. Unknown is never "the same"."""
    city_a, city_b = city_of(a), city_of(b)
    return city_a is not None and city_a == city_b


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def dates_close(a: datetime, b: datetime) -> bool:
    """True when two listings appeared within GROUP_WINDOW of each other."""
    return abs(_aware(a) - _aware(b)) <= GROUP_WINDOW


def same_role(
    *,
    company_a: str,
    title_a: str,
    location_a: str | None,
    seen_a: datetime,
    company_b: str,
    title_b: str,
    location_b: str | None,
    seen_b: datetime,
) -> bool:
    """True if two listings are cross-postings of one role.

    Args:
        company_*, title_*: already normalised (`normalise_company`, `normalise_title`).
        seen_*: the posting date, or when the listing was first seen if the source has none.
    """
    return (
        bool(company_a)
        and bool(title_a)
        and company_a == company_b
        and title_a == title_b
        and locations_compatible(location_a, location_b)
        and dates_close(seen_a, seen_b)
    )
