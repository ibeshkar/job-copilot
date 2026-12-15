# What: the search criteria of the Jobs page and the rules that decide whether a listing
#       matches them, with what score, and which criteria the listing could not answer.
# Why: Arbeitnow and Greenhouse have no search parameters, so the app filters locally. The
#      rules must be simple enough to explain on the page ("why is this here?") and honest
#      about gaps: when a listing does not state its seniority, language, date or work mode,
#      it is kept and flagged as "not provided" (or dropped if the user asks for strict
#      matching), never silently treated as a match or a miss.
# Used by: app/discovery/service.py, app/api/routers/discovery.py, docs/DISCOVERY.md.
#
# Semantics (docs/DISCOVERY.md has the same list for users):
#   role           every word must be in the TITLE. Level words (Senior, Junior, …) are read
#                  as the seniority filter. Engineer/Developer/Entwickler count as one word.
#   keywords_all   every entry must appear in title, tags or description.
#   keywords_any   at least one entry must appear there ("Kotlin or Jetpack Compose").
#   locations      the listing's location names at least one of them ("Berlin"), OR
#   remote_in      … the listing is remote and its location is inside one of these regions.
#   work_modes     remote / hybrid / onsite; empty = any.
#   seniority      the level in the title; "senior" also accepts lead/principal/staff.
#   language       the posting's language ("en", "de").
#   posted_within_days   posted in the last N days.
#   include_unknown      keep listings that do not state a filtered field (default: yes).
# Words match case- and accent-insensitively on word boundaries ("Java" ≠ "JavaScript").

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.discovery import derive
from app.discovery.derive import fold
from app.validation.validators import clean_line

MAX_ITEMS = 10
MAX_ITEM_CHARS = 60
ROLE_MAX_CHARS = 120

Seniority = Literal["intern", "junior", "mid", "senior", "lead"]
WorkMode = Literal["remote", "hybrid", "onsite"]


class SearchCriteria(BaseModel):
    """What the user is looking for. Every field is optional and editable."""

    role: str = Field(default="", max_length=ROLE_MAX_CHARS)
    keywords_all: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    keywords_any: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    locations: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    remote_in: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    work_modes: list[WorkMode] = Field(default_factory=list, max_length=3)
    seniority: Seniority | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    posted_within_days: int | None = Field(default=None, ge=1, le=365)
    # Sources that search around a place (Adzuna, Bundesagentur) use this radius around the
    # first location; None: their default (Adzuna 10 km, Bundesagentur 25 km).
    radius_km: int | None = Field(default=None, ge=0, le=200)
    include_unknown: bool = True
    # Also match the user's imported alerts and manual entries, not only the live sources.
    include_saved_listings: bool = True

    @field_validator("role", mode="before")
    @classmethod
    def _clean_role(cls, value: object) -> str:
        return clean_line(value)

    @field_validator("keywords_all", "keywords_any", "locations", "remote_in", mode="before")
    @classmethod
    def _clean_items(cls, value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("Expected a list of short texts.")
        items = [clean_line(item) for item in value]
        if any(len(item) > MAX_ITEM_CHARS for item in items):
            raise ValueError(f"Each entry can have at most {MAX_ITEM_CHARS} characters.")
        return list(dict.fromkeys(item for item in items if item))

    @field_validator("language", mode="before")
    @classmethod
    def _lower_language(cls, value: object) -> object:
        return value.strip().lower() or None if isinstance(value, str) else value


# The reproducible example from the brief:
# "Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack Compose".
EXAMPLE_CRITERIA = SearchCriteria(
    role="Senior Android Engineer",
    locations=["Berlin"],
    remote_in=["Germany"],
    keywords_any=["Kotlin", "Jetpack Compose"],
)


def criteria_hash(criteria: SearchCriteria) -> str:
    """A stable id for a set of criteria (same search → same saved-search row)."""
    data = criteria.model_dump(mode="json")
    # Fields added later are left out while unset, so a saved search keeps its id.
    for added in ("radius_km",):
        if data.get(added) is None:
            data.pop(added, None)
    for key, value in data.items():
        if isinstance(value, list):
            data[key] = sorted(fold(str(item)) for item in value)
        elif isinstance(value, str):
            data[key] = fold(value)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:32]


def describe(criteria: SearchCriteria) -> str:
    """The query in words: "Senior Android Engineer · Berlin or remote in Germany · …"."""
    parts: list[str] = []
    if criteria.role:
        parts.append(criteria.role)
    if criteria.seniority and derive.seniority(criteria.role) != criteria.seniority:
        parts.append(f"level: {criteria.seniority}")
    places = list(criteria.locations)
    places += [f"remote in {region}" for region in criteria.remote_in]
    if places:
        parts.append(" or ".join(places))
    if criteria.work_modes:
        parts.append(" or ".join(criteria.work_modes))
    if criteria.keywords_all:
        parts.append(" and ".join(criteria.keywords_all))
    if criteria.keywords_any:
        parts.append(" or ".join(criteria.keywords_any))
    if criteria.language:
        parts.append(f"language: {criteria.language}")
    if criteria.posted_within_days:
        parts.append(f"posted in the last {criteria.posted_within_days} days")
    return " · ".join(parts) or "All newest listings"


# ---------------------------------------------------------------- words and places

# Role nouns that mean the same job across English and German postings.
_ROLE_SYNONYMS: tuple[frozenset[str], ...] = (
    frozenset({"engineer", "developer", "entwickler", "entwicklerin", "programmer",
               "programmierer", "ingenieur", "ingenieurin", "softwareentwickler"}),
    frozenset({"manager", "managerin"}),
    frozenset({"designer", "designerin"}),
    frozenset({"analyst", "analystin"}),
)  # fmt: skip
_ROLE_STOPWORDS = frozenset({"m", "w", "d", "f", "x", "and", "und", "or", "oder", "for", "fur"})

# Names of the same place. The first entry is the key users most likely type.
_PLACE_ALIASES: tuple[frozenset[str], ...] = (
    frozenset({"germany", "deutschland"}),
    frozenset({"austria", "osterreich"}),
    frozenset({"switzerland", "schweiz"}),
    frozenset({"munich", "munchen"}),
    frozenset({"cologne", "koln"}),
    frozenset({"nuremberg", "nurnberg"}),
    frozenset({"vienna", "wien"}),
)
# Cities that tell us the country when a remote ad names only the city.
_REGION_CITIES: dict[str, frozenset[str]] = {
    "germany": frozenset(
        {"berlin", "hamburg", "munich", "munchen", "cologne", "koln", "frankfurt", "stuttgart",
         "dusseldorf", "leipzig", "dortmund", "essen", "bremen", "dresden", "hanover", "hannover",
         "nuremberg", "nurnberg", "bonn", "karlsruhe", "mannheim", "munster", "augsburg",
         "wiesbaden", "bavaria", "bayern", "hessen", "saxony", "sachsen"}
    ),
}  # fmt: skip
# Location words that name no country ("Remote", "Worldwide"): the region stays unknown.
_NO_REGION = re.compile(
    r"\b(remote|worldwide|anywhere|global|home\s?office|hybrid|emea|europe|europa|eu|dach)\b"
)


def _word(term: str) -> re.Pattern[str]:
    """A pattern for a word or phrase on word boundaries, spaces flexible ("c++", ".net")."""
    body = r"[\s\-]+".join(re.escape(part) for part in fold(term).split())
    return re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9+#])")


def has_term(term: str, text: str) -> bool:
    """True if `term` is in `text` as a whole word or phrase. `text` must be folded."""
    return bool(term.strip()) and _word(term).search(text) is not None


def _role_alternatives(word: str) -> frozenset[str]:
    return next((group for group in _ROLE_SYNONYMS if word in group), frozenset({word}))


def _aliases(place: str) -> frozenset[str]:
    key = fold(place).strip()
    return next((group for group in _PLACE_ALIASES if key in group), frozenset({key}))


def place_matches(place: str, location: str | None) -> bool:
    """True if the listing's location names `place` (or one of its other spellings)."""
    text = fold(location or "")
    return any(has_term(alias, text) for alias in _aliases(place))


def region_of_remote(region: str, location: str | None) -> bool | None:
    """Is a remote listing inside `region`? True, False, or None when its location only
    says "Remote" or nothing (unknown)."""
    text = fold(location or "")
    aliases = _aliases(region)
    if any(has_term(alias, text) for alias in aliases):
        return True
    cities = next((_REGION_CITIES[a] for a in aliases if a in _REGION_CITIES), frozenset())
    if any(has_term(city, text) for city in cities):
        return True
    rest = re.sub(r"[^a-z]+", " ", _NO_REGION.sub(" ", text)).strip()
    return None if not rest else False


# ---------------------------------------------------------------- matching


@dataclass(frozen=True)
class Interpreted:
    """The criteria as the matcher reads them (echoed to the user)."""

    role_terms: tuple[str, ...]
    seniority: str | None


def interpret(criteria: SearchCriteria) -> Interpreted:
    """Split the role into its words and the level it names.

    Example: "Senior Android Engineer" → role_terms ("android", "engineer"), seniority "senior".
    """
    words = re.findall(r"[a-z0-9+#.]+", fold(derive.strip_seniority(criteria.role)))
    terms = tuple(dict.fromkeys(w.strip(".") for w in words if w not in _ROLE_STOPWORDS))
    return Interpreted(
        role_terms=tuple(t for t in terms if t),
        seniority=criteria.seniority or derive.seniority(criteria.role),
    )


@dataclass
class Match:
    """Why a listing is in the results."""

    score: int = 0
    matched: list[str] = field(default_factory=list)  # e.g. "keyword: Kotlin"
    unknown: list[str] = field(default_factory=list)  # filtered fields it does not state


_SENIORITY_ACCEPTS = {"senior": {"senior", "lead"}}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def match(
    criteria: SearchCriteria,
    *,
    title: str,
    location: str | None,
    remote: str,
    seniority: str | None,
    language: str | None,
    posted_at: datetime | None,
    description: str,
    tags: tuple[str, ...] | list[str] = (),
    now: datetime,
    interpreted: Interpreted | None = None,
    near: str | None = None,
) -> Match | None:
    """Score a listing against the criteria, or None if it does not match.

    A field the listing does not state is recorded in `Match.unknown`; with
    `criteria.include_unknown=False` such a listing is dropped instead.
    """
    read = interpreted or interpret(criteria)
    result = Match()
    headline = fold(f"{title} {' '.join(tags)}")
    title_text = fold(title)
    body = fold(description)

    def unknown(name: str) -> bool:
        """Record a field the listing does not state; False = drop the listing."""
        if name not in result.unknown:
            result.unknown.append(name)
            result.score -= 1
        return criteria.include_unknown

    # Role: every word in the title.
    for term in read.role_terms:
        if not any(has_term(alt, title_text) for alt in _role_alternatives(term)):
            return None
    if read.role_terms:
        result.matched.append("role")
        result.score += 5

    # Seniority, from the title only.
    if read.seniority:
        if seniority is None:
            if not unknown("seniority"):
                return None
        elif seniority in _SENIORITY_ACCEPTS.get(read.seniority, {read.seniority}):
            result.matched.append(f"seniority: {seniority}")
            result.score += 2 if seniority == read.seniority else 1
        else:
            return None

    # Keywords.
    has_body = bool(body)
    for keyword in criteria.keywords_all:
        if has_term(keyword, headline):
            result.score += 2
        elif has_term(keyword, body):
            result.score += 1
        elif has_body or not unknown("keywords"):
            return None
        else:
            continue
        result.matched.append(f"keyword: {keyword}")
    if criteria.keywords_any:
        hits = 0
        for keyword in criteria.keywords_any:
            in_headline = has_term(keyword, headline)
            if in_headline or has_term(keyword, body):
                hits += 1
                result.score += 3 if in_headline else 1
                result.matched.append(f"keyword: {keyword}")
        if not hits and (has_body or not unknown("keywords")):
            return None

    # Place: one of the locations, or remote inside one of the regions.
    if criteria.locations or criteria.remote_in:
        named = next((p for p in criteria.locations if place_matches(p, location)), None)
        if named is not None:
            result.matched.append(f"location: {named}")
            result.score += 2
        elif near is not None and near in criteria.locations:
            # The provider searched around this place (a radius search): trust its answer.
            result.matched.append(f"near {near}")
            result.score += 1
        else:
            inside = [region_of_remote(r, location) for r in criteria.remote_in]
            if remote == "remote" and True in inside:
                region = criteria.remote_in[inside.index(True)]
                result.matched.append(f"remote in {region}")
                result.score += 1
            elif remote == "remote" and None in inside:
                if not unknown("remote region"):
                    return None
            elif not (location or "").strip():
                if not unknown("location"):
                    return None
            else:
                return None

    if criteria.work_modes:
        if remote == "unknown":
            if not unknown("work mode"):
                return None
        elif remote in criteria.work_modes:
            result.matched.append(f"work mode: {remote}")
        else:
            return None

    if criteria.language:
        if language is None:
            if not unknown("language"):
                return None
        elif language == criteria.language:
            result.matched.append(f"language: {language}")
        else:
            return None

    if criteria.posted_within_days:
        if posted_at is None:
            if not unknown("posting date"):
                return None
        elif _aware(posted_at) < now - timedelta(days=criteria.posted_within_days):
            return None

    return result


# ---------------------------------------------------------------- what a source can answer

# Filters a source cannot (fully) answer, as a sentence for the user.
_SOURCE_GAPS: dict[str, dict[str, str]] = {
    "arbeitnow": {
        "language": "Arbeitnow has no language field; the language is detected from the "
        "description when it is clearly German, English, French or Dutch.",
    },
    "greenhouse": {
        "work_modes": "Greenhouse boards have no remote/hybrid field; the work mode is read "
        "from the location text when it says so.",
        "remote_in": "Greenhouse boards have no remote field; a role counts as remote only "
        "when its title or location says so.",
    },
    "saved": {
        "language": "Imported alerts and manual entries have no language.",
        "posted_within_days": "Alert emails carry no posting date.",
        "keywords": "Alert emails carry no description, so keywords are checked against the "
        "title only.",
        "work_modes": "Alert emails state the work mode only sometimes.",
    },
}


def source_gaps(source: str, criteria: SearchCriteria) -> list[str]:
    """Which of the filters in use this source cannot fully apply, as sentences."""
    gaps = _SOURCE_GAPS.get(source, {})
    used = {
        "language": criteria.language is not None,
        "work_modes": bool(criteria.work_modes),
        "remote_in": bool(criteria.remote_in),
        "posted_within_days": criteria.posted_within_days is not None,
        "keywords": bool(criteria.keywords_all or criteria.keywords_any),
    }
    return [text for name, text in gaps.items() if used.get(name)]
