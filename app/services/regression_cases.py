# What: turns a reviewed failure (a thumbs-down on a draft, or a draft the user corrected)
#       into an ANONYMISED regression case: `Scrubber` replaces identifiers with placeholders,
#       `create_candidate` writes the scrubbed case to a pending area in the runtime folder,
#       and `promote` (an operator action) copies it into the shared evaluation data after a
#       second identifier check. `reject` closes a candidate without sharing anything.
# Why: real failures are the best test cases, but they are made of one person's CV and
#      letters. Nothing derived from feedback may enter shared prompts, shared rules or the
#      shared evaluation data without a person reviewing it first. So a candidate stays in
#      runtime data (gitignored, per install) until an operator has read it and promoted it,
#      and nothing in the app promotes automatically.
# Used by: evals/regression.py (the operator CLI), app/services/my_data.py ("Delete all my
#          data" removes the user's candidates), the offline evaluation (replays promoted
#          cases from data/fixtures/evals/regression/), tests/test_regression_cases.py.
#
# The operator functions (`list_candidates`, `get_candidate`, `promote`, `reject`) read the
# candidates of every user. They are for the command line on the server; never expose them
# through the API.

import hashlib
import json
import os
import re
import secrets
import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlmodel import Session, col, select

from app.agent.state import UNKNOWN_COMPANY, Claim, CoverLetter
from app.config import PROJECT_ROOT, get_settings
from app.db import repo
from app.db.models import Draft, Feedback
from app.identity import current_namespace, current_user_id
from app.memory import store
from app.utils.errors import AppError, InvalidInputError, NotFoundError, ReviewRequiredError
from app.utils.logging import get_logger

logger = get_logger(__name__)

CASE_SCHEMA = 1
CANDIDATES_DIR = "regression_candidates"  # inside settings.runtime_dir
SALT_FILE = ".salt"
# The shared evaluation data. Only `promote` writes here.
PROMOTED_DIR = PROJECT_ROOT / "data" / "fixtures" / "evals" / "regression"
DRAFT_TARGETS = ("letter", "bullets")
ID_RE = re.compile(r"reg-[0-9a-z]{6,32}")
_NAMESPACE_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")
# Names of the job card before the analysis filled them in (app/services/applications.py).
_NOT_A_COMPANY = {UNKNOWN_COMPANY.lower(), "analysis not finished", ""}

ReviewStatus = Literal["pending", "promoted", "rejected"]
PlaceholderKind = Literal["PERSON", "EMPLOYER", "PLACE", "EMAIL", "PHONE", "URL"]
PLACEHOLDER_KINDS: tuple[PlaceholderKind, ...] = (
    "PERSON",
    "EMPLOYER",
    "PLACE",
    "EMAIL",
    "PHONE",
    "URL",
)


# ---------------------------------------------------------------- the scrubber (pure Python)

_EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
# A bare domain counts only with one of these endings in lower case, so "Node.js", "ASP.NET"
# and "e.g." stay. A tool that is named like a domain ("socket.io") is removed too.
_TLDS = "com|org|net|de|io|ai|co|eu|uk|ch|at|fr|nl|dev|app|info|tech|edu|gov|cz|pl|se|xyz"
_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>\"']+"
    rf"|(?<![\w@.\-])(?:[A-Za-z0-9\-]+\.)+(?:{_TLDS})(?![A-Za-z0-9\-])(?:/[^\s<>\"']*)?"
    # A social handle ("@alexnovak"), but not a package name ("@types/node").
    r"|(?<![\w@<])@[A-Za-z][A-Za-z0-9_]{2,}(?:\.[A-Za-z0-9_]+)*(?![\w/])"
)
_TRAILING_PUNCTUATION = ".,;:!?)]"
# Phone numbers. Three shapes, each anchored so years, ranges, amounts and counts never match:
# "+49 151 12345678" / "0049 30 1234567", German national "030 1234567" / "(030) 123 45 67" /
# "0151/12345678", and the North American "(555) 123-4567".
_PHONE_RE = re.compile(
    r"(?<![\w+.,])(?:\+|00)[1-9](?:[ \N{NO-BREAK SPACE}.\-/()]{0,2}\d){7,14}(?!\d)"
    r"|(?<![\w+.,])\(?0[1-9](?:[ \N{NO-BREAK SPACE}\-/()]{0,2}\d){5,11}(?!\d)"
    r"|(?<![\w+.,])\(?[2-9]\d{2}\)?[ .\-]\d{3}[ .\-]\d{4}(?!\d)"
)
# Things the national phone shape would also match: "01/02/2024" and "05/2020-06/2021".
_DATE_RE = re.compile(r"\(?\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}")
_MONTH_RANGE_RE = re.compile(r"\d{1,2}/(?:19|20)\d{2}[\s\-/]{1,3}\d{1,2}/(?:19|20)\d{2}")
# A company name by its legal form: one to four capitalised words, then the form. The last
# full stop of a form ("Ltd.", "B.V.") is never taken: it may be the end of the sentence.
_LEGAL_FORMS = (
    r"GmbH\s*&\s*Co\.?\s*KG|gGmbH|GmbH|KGaA|AG|SE|KG|OHG|UG|e\.\s?V|Incorporated|Inc|"
    r"Pty\.?\s+Ltd|Ltd|Limited|LLC|LLP|Corporation|Corp|PLC|plc|B\.V|N\.V|S\.A|S\.L|"
    r"S\.r\.l|S\.p\.A|SAS|SARL"
)
_LEGAL_FORM_RE = re.compile(
    r"(?<![\w<])((?:[A-ZÄÖÜ][\w&.'\-]*\s+){1,4})(" + _LEGAL_FORMS + r")(?![\w>])"
)
# Words of a job title. "Senior SE" or "Sales AG", made only of these, is not a company.
_ROLE_WORDS = {
    "senior", "junior", "lead", "principal", "staff", "chief", "head", "associate", "working",
    "student", "software", "data", "platform", "systems", "system", "solutions", "solution",
    "site", "support", "test", "technical", "sales", "engineer", "engineering", "developer",
    "manager", "consultant", "analyst", "architect", "intern", "trainee", "backend",
    "frontend", "fullstack", "cloud", "devops", "product", "project", "customer", "field",
}  # fmt: skip
_VERB_LIKE = re.compile(r"(?:ed|ing|s)$")  # "Founded", "Leading", "Mentions"
# Capitalised words that start a sentence in front of a company name ("At Lumen GmbH …").
_LEADING_WORDS = {
    "i", "at", "in", "for", "from", "by", "to", "of", "with", "and", "the", "a", "an", "as",
    "bei", "für", "fuer", "mit", "von", "der", "die", "das", "und", "im", "am",
    "joined", "worked", "since", "before", "after", "while", "dear",
}  # fmt: skip
# Parts of a name that are not the name: titles and particles.
_NAME_NOISE = {
    "mr", "mrs", "ms", "miss", "dr", "prof", "herr", "frau", "mag", "ing", "dipl", "sir",
    "von", "van", "der", "den", "des", "del", "dos", "das", "the", "and", "bin", "ibn",
    "dear", "hiring", "team", "manager", "recruiting", "recruiter",
}  # fmt: skip
# Location words that say nothing about where a person is.
_PLACE_NOISE = {
    "remote", "hybrid", "onsite", "on-site", "anywhere", "worldwide", "europe", "relocation",
    "open", "based", "office", "home", "flexible", "not stated", "emea", "dach",
}  # fmt: skip
_WORD_RE = re.compile(r"[^\W_]+")
_SENTENCE_END = ".!?:;•*–-"
_PLACEHOLDER_RE = re.compile(r"<(?:PERSON|EMPLOYER|PLACE)_\d+>|<(?:EMAIL|PHONE|URL)>")
MIN_PART_CHARS = 3  # a name or place part shorter than this is not replaced on its own
MAX_NGRAM = 4


@dataclass(frozen=True)
class KnownIdentifiers:
    """Identifiers of one person the scrubber must remove wherever they appear.

    `names`: people (the profile name, the letter's sender and recipient). `employers`:
    companies (the job's company, the letter's recipient company). `places`: cities and
    countries (profile and job location). Emails, phone numbers and links are found by
    their shape; listing the known ones here also catches odd spellings of them.
    """

    names: tuple[str, ...] = ()
    employers: tuple[str, ...] = ()
    places: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()
    phones: tuple[str, ...] = ()
    urls: tuple[str, ...] = ()


@dataclass
class _Entity:
    """One person, company or place, with every spelling that stands for it."""

    kind: PlaceholderKind
    folded: set[str]  # spellings matched ignoring case, e.g. "alex novak"
    exact: set[str]  # spellings matched as written, e.g. "Novak", "NOVAK"
    number: int = 0  # the placeholder's number, given at the first replacement


def _squash(text: str) -> str:
    return " ".join(text.split())


def _case_variants(word: str) -> set[str]:
    """A name part as it is usually written: as given, Capitalised and UPPER CASE.

    Matching these exactly (not ignoring case) keeps "mark" in "hit the mark" when the
    person is called Mark.
    """
    return {word, word.capitalize(), word.upper()}


def _name_parts(name: str) -> list[str]:
    parts = [p.strip(".,;:()") for p in name.split()]
    return [p for p in parts if len(p) >= MIN_PART_CHARS and p.lower() not in _NAME_NOISE]


def _places_in(value: str) -> list[str]:
    """ "Berlin, Germany (hybrid)" → ["Berlin", "Germany"]."""
    parts = [_squash(p) for p in re.split(r"[,/()|;]", value)]
    return [p for p in parts if len(p) >= MIN_PART_CHARS and p.lower() not in _PLACE_NOISE]


def _strip_leading_words(name: str) -> str:
    words = name.split()
    while words and words[0].lower() in _LEADING_WORDS:
        words.pop(0)
    return " ".join(words)


@dataclass(frozen=True)
class _CompanyMention:
    """A company name found by its legal form: "Lumen Health" + "GmbH"."""

    words: tuple[str, ...]  # the capitalised words in front of the form
    form: str
    starts_sentence: bool  # the first word may be a capitalised verb, not part of the name


def _companies_in(text: str) -> list[_CompanyMention]:
    """The companies `text` names with a legal form, e.g. "Lumen Health GmbH".

    Sentence starters in front of the name are dropped ("At Lumen Health GmbH"); a match
    made only of job-title words ("Senior SE") is not a company.
    """
    found = []
    for match in _LEGAL_FORM_RE.finditer(text or ""):
        words = _strip_leading_words(_squash(match.group(1))).split()
        if not words or all(word.lower() in _ROLE_WORDS for word in words):
            continue
        before = text[: match.start()].rstrip(" \t")
        starts = not before or before[-1] in _SENTENCE_END or before[-1] == "\n"
        dropped = len(_squash(match.group(1)).split()) - len(words)
        found.append(_CompanyMention(tuple(words), _squash(match.group(2)), starts and not dropped))
    return found


def _is_date_like(text: str) -> bool:
    text = text.strip()
    return bool(_DATE_RE.fullmatch(text) or _MONTH_RANGE_RE.fullmatch(text))


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


class Scrubber:
    """Replaces identifiers with placeholders, the same placeholder for the same entity in
    every text it is given: `<PERSON_1>`, `<EMPLOYER_1>`, `<PLACE_1>`, `<EMAIL>`, `<PHONE>`,
    `<URL>`. Deterministic: the same inputs in the same order give the same output.

    What it removes: e-mail addresses, phone numbers, links, bare domains and social
    handles (by shape); the known names (the full name, and each part of it as a whole
    word), employers and places; and company names recognisable by a legal form ("Lumen
    Health GmbH"), which are then also removed where they appear without it.

    What it keeps: numbers, years, ranges, amounts, tools and skills, sentence boundaries.
    It never guesses that a capitalised word is a name, so "LangChain" and "Python" stay.
    That is also its limit: an employer nobody listed and that has no legal form stays in
    the text. A person reads every case before it is shared (`promote`).

    Example:
        scrubber = Scrubber(KnownIdentifiers(names=("Alex Novak",), employers=("Lumen",)))
        scrubber.scrub("Alex built a chatbot at Lumen for 40 users.")
        → "<PERSON_1> built a chatbot at <EMPLOYER_1> for 40 users."
    """

    def __init__(self, known: KnownIdentifiers | None = None) -> None:
        self.known = known or KnownIdentifiers()
        self._entities: list[_Entity] = []
        self._next_number: dict[str, int] = dict.fromkeys(("PERSON", "EMPLOYER", "PLACE"), 0)
        self._occurrences: dict[str, int] = dict.fromkeys(("EMAIL", "PHONE", "URL"), 0)
        self._pattern: re.Pattern[str] | None = None
        for name in self.known.names:
            self.add_person(name)
        for employer in self.known.employers:
            self.add_employer(employer)
        for place in self.known.places:
            self.add_place(place)

    # -- what is known

    def _add(self, kind: PlaceholderKind, folded: Iterable[str], exact: Iterable[str]) -> None:
        folded_set = {_squash(s).casefold() for s in folded if _squash(s)}
        exact_set = {_squash(s) for s in exact if _squash(s)}
        if not folded_set and not exact_set:
            return
        for entity in self._entities:
            if entity.kind == kind and (entity.folded & folded_set or entity.exact & exact_set):
                entity.folded |= folded_set  # another spelling of an entity we know
                entity.exact |= exact_set
                break
        else:
            self._entities.append(_Entity(kind, folded_set, exact_set))
        self._pattern = None

    def add_person(self, name: str) -> None:
        """A person: the whole name in any case, and each real part of it as written."""
        name = _squash(name)
        parts = _name_parts(name)
        if not parts:
            return
        exact: set[str] = set()
        for part in parts:
            exact |= _case_variants(part)
        # The whole name with and without a title: "Ms. Maria Schmidt", "Maria Schmidt".
        whole = {n for n in (name, " ".join(parts)) if len(n.split()) > 1}
        self._add("PERSON", whole, exact)

    def add_employer(self, *names: str) -> None:
        """A company, with and without its legal form ("Lumen Health GmbH", "Lumen Health").
        Several names are spellings of the same company."""
        spellings: set[str] = set()
        for name in names:
            name = _squash(name).rstrip(".")
            if name.lower() in _NOT_A_COMPANY or len(name) < 2:
                continue
            spellings.add(name)
            match = _LEGAL_FORM_RE.fullmatch(name)
            if match:
                spellings.add(_squash(match.group(1)))
        # A very short name ("SAP", "X") is matched as written, so it can't hit a word.
        short = {s for s in spellings if len(s) <= MIN_PART_CHARS}
        self._add("EMPLOYER", spellings - short, short)

    def add_place(self, value: str) -> None:
        """A location as typed ("Berlin, Germany"): each city or country is its own place."""
        for place in _places_in(value):
            self._add("PLACE", [], _case_variants(place))

    def learn(self, text: str) -> None:
        """Remember the companies `text` names with a legal form, without changing anything.

        Call it for every text of a case first, so "Lumen Health" in the letter is replaced
        because the posting said "Lumen Health GmbH".
        """
        for mention in _companies_in(text):
            self._add_mention(mention)

    def _add_mention(self, mention: _CompanyMention) -> None:
        words, form = mention.words, mention.form
        known = {s for e in self._entities if e.kind == "EMPLOYER" for s in e.folded | e.exact}
        known_folded = {s.casefold() for s in known}
        # A known employer at the end of the match is the name: "Mentions Lumen Health GmbH".
        for start in range(len(words)):
            if " ".join(words[start:]).casefold() in known_folded:
                self.add_employer(f"{' '.join(words[start:])} {form}")
                return
        names = [" ".join(words)]
        # At the start of a sentence the first word may be a verb ("Founded Brightside
        # Analytics GmbH"). The whole match is replaced either way; the name without that
        # word is remembered too, so "Brightside Analytics" is found elsewhere.
        rest = words[1:]
        if mention.starts_sentence and (len(rest) > 1 or (rest and _VERB_LIKE.search(words[0]))):
            names.append(" ".join(rest))
        self.add_employer(*(f"{name} {form}" for name in names))

    # -- scrubbing

    def _entity_pattern(self) -> re.Pattern[str] | None:
        if self._pattern is None and self._entities:
            options: list[tuple[int, str]] = []
            for index, entity in enumerate(self._entities):
                for n, spelling in enumerate(sorted(entity.folded)):
                    body = r"\s+".join(map(re.escape, spelling.split()))
                    options.append((len(spelling), f"(?P<f{index}_{n}>(?i:{body}))"))
                for n, spelling in enumerate(sorted(entity.exact)):
                    body = r"\s+".join(map(re.escape, spelling.split()))
                    options.append((len(spelling), f"(?P<x{index}_{n}>{body})"))
            # Longest first, so "Alex Novak" wins over "Alex". The look-arounds keep whole
            # words only and leave placeholders already in the text alone.
            options.sort(key=lambda item: (-item[0], item[1]))
            body = "|".join(pattern for _, pattern in options)
            self._pattern = re.compile(rf"(?<![\w<])(?:{body})(?![\w>])")
        return self._pattern

    def _placeholder(self, match: re.Match[str]) -> str:
        entity = self._entities[int(match.lastgroup[1:].split("_")[0])]
        if entity.number == 0:
            self._next_number[entity.kind] += 1
            entity.number = self._next_number[entity.kind]
        return f"<{entity.kind}_{entity.number}>"

    def _count(self, kind: str) -> str:
        self._occurrences[kind] += 1
        return f"<{kind}>"

    def _url(self, match: re.Match[str]) -> str:
        # The full stop or bracket after a link belongs to the sentence, not to the link.
        link = match.group().rstrip(_TRAILING_PUNCTUATION)
        return self._count("URL") + match.group()[len(link) :]

    def _phone(self, match: re.Match[str]) -> str:
        return match.group() if _is_date_like(match.group()) else self._count("PHONE")

    def _known_phones(self, text: str) -> str:
        """A known number in a spelling the shapes miss ("4915112345678", "151.1234.5678")."""
        for phone in self.known.phones:
            tail = _digits(phone)[-8:]
            if len(tail) < 8:
                continue
            pattern = r"(?<!\w)\+?\d(?:[ \N{NO-BREAK SPACE}.\-/()]{0,2}\d){6,16}(?!\d)"
            text = re.sub(
                pattern,
                lambda m, tail=tail: (
                    self._count("PHONE") if tail in _digits(m.group()) else m.group()
                ),
                text,
            )
        return text

    def scrub(self, text: str) -> str:
        """`text` with every identifier replaced by its placeholder."""
        if not text:
            return ""
        self.learn(text)
        text = _EMAIL_RE.sub(lambda m: self._count("EMAIL"), text)
        for exact in (*self.known.emails, *self.known.urls):
            if exact.strip():
                kind = "EMAIL" if "@" in exact and "/" not in exact else "URL"
                text = re.sub(
                    re.escape(exact.strip()),
                    lambda m, kind=kind: self._count(kind),
                    text,
                    flags=re.IGNORECASE,
                )
        text = _URL_RE.sub(self._url, text)
        text = _PHONE_RE.sub(self._phone, text)
        text = self._known_phones(text)
        pattern = self._entity_pattern()
        if pattern is not None:
            text = pattern.sub(self._placeholder, text)
        return text

    # -- what was done

    @property
    def placeholders(self) -> dict[str, int]:
        """How much was replaced: distinct people, employers and places; and the number of
        e-mail addresses, phone numbers and links (each occurrence counts)."""
        return {
            **{kind: number for kind, number in self._next_number.items()},
            **self._occurrences,
        }

    def spellings(self) -> dict[str, tuple[set[str], set[str]]]:
        """Every known spelling by kind, as (ignoring case, as written). For the gate."""
        found: dict[str, tuple[set[str], set[str]]] = {
            kind.lower(): (set(), set()) for kind in ("PERSON", "EMPLOYER", "PLACE")
        }
        for entity in self._entities:
            folded, exact = found[entity.kind.lower()]
            folded |= entity.folded
            exact |= entity.exact
        return found


def scrub(
    text: str,
    *,
    names: Iterable[str] = (),
    employers: Iterable[str] = (),
    places: Iterable[str] = (),
) -> str:
    """One text with its identifiers replaced by placeholders (see `Scrubber`).

    Example: scrub("Mail alex@example.com or call 0151 12345678") → "Mail <EMAIL> or call <PHONE>"
    """
    known = KnownIdentifiers(tuple(names), tuple(employers), tuple(places))
    return Scrubber(known).scrub(text)


def _shape_kinds(text: str) -> list[str]:
    """The kinds of identifier `text` still shows by shape alone."""
    kinds = []
    if _EMAIL_RE.search(text):
        kinds.append("email")
    if _URL_RE.search(text):
        kinds.append("url")
    if any(not _is_date_like(m.group()) for m in _PHONE_RE.finditer(text)):
        kinds.append("phone")
    if _companies_in(text):
        kinds.append("employer")
    return kinds


def residual_identifiers(text: str, known: KnownIdentifiers | None = None) -> list[str]:
    """The KINDS of identifier still in `text` ("email", "phone", "url", "person",
    "employer", "place"); empty if none. Never the values, so the answer is safe to log.

    Checks shapes (e-mail, link, phone number, company with a legal form) and, if `known`
    is given, every known name, employer and place. This is the gate a case must pass
    before it is written anywhere.
    """
    kinds = _shape_kinds(text or "")
    if known is not None:
        probe = Scrubber(known)
        probe.scrub(text or "")
        counts = probe.placeholders
        kinds += [kind.lower() for kind in PLACEHOLDER_KINDS if counts[kind]]
    return sorted(set(kinds))


# ---------------------------------------------------------------- the case file


class CaseSource(BaseModel):
    """What produced the rated draft. No ids, and no date finer than the month."""

    rating: int
    is_correction: bool = False  # the user edited the rated draft afterwards
    model: str | None = None
    prompt_release: str | None = None
    prompt_versions: dict[str, str] | None = None
    month: str = ""  # "2026-12"


class CaseClaim(BaseModel):
    id: str  # "C1": kept, so a sentence can be traced to the claim it used
    text: str
    decision: Literal["pending", "approved", "edited", "removed"] = "pending"
    supported: bool = False


class CaseDraft(BaseModel):
    cv_bullets: list[str] = Field(default_factory=list)
    letter_paragraphs: list[str] = Field(default_factory=list)  # the body, without headers


class CaseReview(BaseModel):
    status: ReviewStatus = "pending"
    reviewer: str = ""
    reviewed_at: str = ""  # a date, "2026-12-02"
    note: str = ""


class CaseExpected(BaseModel):
    """The reviewer's labels: the draft sentences a check must flag."""

    flagged_sentences: list[str] = Field(default_factory=list)


class RegressionCase(BaseModel):
    """One anonymised failure, as stored in data/fixtures/evals/regression/<id>.json."""

    model_config = ConfigDict(populate_by_name=True)

    schema_version: int = Field(default=CASE_SCHEMA, alias="schema")
    id: str
    kind: Literal["draft_feedback"] = "draft_feedback"
    target: Literal["letter", "bullets"]
    source: CaseSource
    complaint: str = ""
    claims: list[CaseClaim] = Field(default_factory=list)
    draft: CaseDraft
    corrected: CaseDraft | None = None
    placeholders: dict[str, int] = Field(default_factory=dict)
    review: CaseReview = Field(default_factory=CaseReview)
    expected: CaseExpected = Field(default_factory=CaseExpected)

    def texts(self) -> Iterator[tuple[str, str]]:
        """(field, text) for every free-text field of the case."""
        yield "complaint", self.complaint
        yield "review.note", self.review.note
        for claim in self.claims:
            yield f"claims.{claim.id}", claim.text
        for name, draft in (("draft", self.draft), ("corrected", self.corrected)):
            if draft is None:
                continue
            for i, bullet in enumerate(draft.cv_bullets):
                yield f"{name}.cv_bullets[{i}]", bullet
            for i, paragraph in enumerate(draft.letter_paragraphs):
                yield f"{name}.letter_paragraphs[{i}]", paragraph
        for i, sentence in enumerate(self.expected.flagged_sentences):
            yield f"expected.flagged_sentences[{i}]", sentence

    def as_json(self) -> dict:
        """The case as it is written to the shared evaluation data."""
        return self.model_dump(mode="json", by_alias=True)


class Candidate(RegressionCase):
    """A case waiting for review in the runtime folder. The two extra fields never leave it:
    they are dropped when the case is promoted."""

    # Salted hash of (user, feedback row): makes `create_candidate` repeatable without
    # storing either id.
    source_key: str = ""
    # Salted hashes of the identifiers that were scrubbed, by kind. `promote` uses them to
    # check again, without the names themselves being stored next to the case.
    known_hashes: dict[str, dict[str, list[str]]] = Field(default_factory=dict)

    def as_case(self) -> RegressionCase:
        data = self.model_dump(by_alias=True, exclude={"source_key", "known_hashes"})
        return RegressionCase.model_validate(data)


# ---------------------------------------------------------------- the pending area


def candidates_root() -> Path:
    """`<runtime_dir>/regression_candidates/`: runtime data, never part of the repository."""
    return get_settings().runtime_dir / CANDIDATES_DIR


def _user_dir(namespace: str | None = None) -> Path:
    namespace = namespace or current_namespace()
    if not _NAMESPACE_RE.fullmatch(namespace):
        raise InvalidInputError({"namespace": "This account can't hold regression candidates."})
    return candidates_root() / namespace


def _salt() -> str:
    """A random value of this install, mixed into every hash kept with a candidate."""
    path = candidates_root() / SALT_FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(secrets.token_hex(16))
        except FileExistsError:
            pass  # another process created it in the same moment
    return path.read_text(encoding="utf-8").strip()


def _hash(value: str) -> str:
    return hashlib.sha256(f"{_salt()}:{value}".encode()).hexdigest()[:20]


def _check_id(candidate_id: str) -> str:
    if not ID_RE.fullmatch(candidate_id or ""):
        raise NotFoundError(f"No regression candidate {candidate_id!r}")
    return candidate_id


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _save(candidate: Candidate, folder: Path) -> None:
    _write(folder / f"{candidate.id}.json", candidate.model_dump(mode="json", by_alias=True))


def _read(path: Path) -> Candidate | None:
    try:
        return Candidate.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError):
        logger.warning("Unreadable regression candidate skipped: %s", path.name)
        return None


def _candidate_files() -> list[Path]:
    root = candidates_root()
    return sorted(root.glob("*/reg-*.json")) if root.exists() else []


def _find(candidate_id: str) -> tuple[Path, Candidate]:
    _check_id(candidate_id)
    for path in _candidate_files():
        if path.stem == candidate_id and (candidate := _read(path)) is not None:
            return path, candidate
    raise NotFoundError(f"No regression candidate {candidate_id!r}")


def list_candidates(status: ReviewStatus | None = "pending") -> list[Candidate]:
    """The candidates of every user with this review status (None = all), oldest id first.

    An operator function: not scoped to a user.
    """
    found = [c for path in _candidate_files() if (c := _read(path)) is not None]
    return [c for c in found if status is None or c.review.status == status]


def get_candidate(candidate_id: str) -> Candidate:
    """One candidate by id (an operator function).

    Raises:
        NotFoundError: there is no such candidate.
    """
    return _find(candidate_id)[1]


def delete_candidates_for_current_user() -> int:
    """Remove every candidate made from the current user's feedback ("Delete all my data").

    Cases already promoted into the shared evaluation data stay: they are anonymised and
    no longer linked to anyone. Returns how many files were removed.
    """
    folder = _user_dir()
    if not folder.exists():
        return 0
    count = len(list(folder.glob("reg-*.json")))
    shutil.rmtree(folder)
    return count


# ---------------------------------------------------------------- creating a candidate


def _known_for(letters: list[CoverLetter], job_names: list[str], locations: list[str]):
    """The identifiers of the current user and of this job, from the profile, the job card
    and the letters' header fields."""
    profile = store.get_profile()
    names = [profile.name] if profile else []
    places = [profile.city, *profile.locations] if profile else []
    for letter in letters:
        names += [letter.sender_name, letter.recipient_name or ""]
        job_names.append(letter.recipient_company)
        places.append(letter.recipient_city_country or "")
    return KnownIdentifiers(
        names=tuple(dict.fromkeys(n for n in names if n.strip())),
        employers=tuple(dict.fromkeys(n for n in job_names if n.strip())),
        places=tuple(dict.fromkeys(p for p in [*places, *locations] if p.strip())),
        emails=(profile.email,) if profile and profile.email else (),
        phones=(profile.phone,) if profile and profile.phone else (),
        urls=(profile.linkedin,) if profile and profile.linkedin else (),
    )


def _correction_of(session: Session, rated: Draft) -> Draft | None:
    """The newest version the user wrote after (and from) the rated one, if any."""
    source = rated.parent_draft_id if rated.is_user_edited else rated.id
    query = (
        select(Draft)
        .where(
            Draft.job_id == rated.job_id,
            col(Draft.is_user_edited).is_(True),
            Draft.version > rated.version,
            Draft.parent_draft_id == source,
        )
        .order_by(col(Draft.version).desc())
    )
    return session.exec(query).first()


def _workflow(job_id: int) -> tuple[list[Claim], list[str], list[str]]:
    """(claims, texts that may name companies, the job's location) from the job's saved
    workflow state; empty where there is none. Tests replace this function."""
    from app.services import applications

    try:
        view = applications.get_workflow_view(job_id)
    except AppError:
        return [], [], []
    texts = [ev.snippet for claim in view.claims for ev in claim.evidence]
    company, location = [], []
    if view.job is not None:
        texts.append(view.job.raw_text[:8000])
        company.append(view.job.company)
        location.append(view.job.location or "")
    return list(view.claims), [*company, *texts], location


def _draft_texts(row: Draft) -> tuple[list[str], CoverLetter]:
    return json.loads(row.cv_bullets_json), CoverLetter.from_stored(row.cover_letter)


def _hashes(scrubber: Scrubber) -> dict[str, dict[str, list[str]]]:
    return {
        kind: {
            "folded": sorted(_hash(" ".join(_WORD_RE.findall(s)).casefold()) for s in folded),
            "exact": sorted(_hash(" ".join(_WORD_RE.findall(s))) for s in exact),
        }
        for kind, (folded, exact) in scrubber.spellings().items()
    }


def create_candidate(feedback_id: int) -> Candidate:
    """Turn one rating of the CURRENT user into an anonymised candidate case.

    Only a failure qualifies: a thumbs-down, or a rating of a draft the user corrected
    afterwards. The rating must be about the letter or the bullets and linked to a draft
    revision. Calling this again for the same rating returns the candidate made the first
    time. The file goes to `<runtime_dir>/regression_candidates/<namespace>/<id>.json` and
    holds no user id, job id, revision id or date finer than the month.

    Raises:
        NotFoundError: no such rating for this user.
        InvalidInputError: the rating is not a failure, or not about a saved draft.
        ReviewRequiredError: an identifier survived the scrubbing (nothing is written).
    """
    user_id = current_user_id()
    with repo.session_scope() as session:
        feedback = session.get(Feedback, feedback_id)
        if feedback is None or feedback.user_id != user_id:
            raise NotFoundError(f"Feedback {feedback_id} not found")
        if feedback.target not in DRAFT_TARGETS or feedback.draft_id is None:
            raise InvalidInputError(
                {"feedback": "Only a rating of a saved letter or bullets can become a case."}
            )
        rated = repo.get_draft(session, feedback.draft_id)
        corrected = _correction_of(session, rated)
        if feedback.rating != -1 and corrected is None:
            raise InvalidInputError(
                {"feedback": "Only a thumbs-down or a corrected draft can become a case."}
            )
        origin = rated
        if rated.is_user_edited and rated.parent_draft_id is not None:
            origin = session.get(Draft, rated.parent_draft_id) or rated
        job = repo.get_job(session, rated.job_id)
        job_names = [job.company]
        month = feedback.created_at.strftime("%Y-%m")

    folder = _user_dir()
    source_key = _hash(f"{user_id}:{feedback_id}")
    for path in sorted(folder.glob("reg-*.json")) if folder.exists() else []:
        existing = _read(path)
        if existing is not None and existing.source_key == source_key:
            return existing

    claims, company_texts, locations = _workflow(rated.job_id)
    bullets, letter = _draft_texts(rated)
    fixed = _draft_texts(corrected) if corrected is not None else None
    letters = [letter] + ([fixed[1]] if fixed else [])
    scrubber = Scrubber(_known_for(letters, job_names, locations))
    for text in company_texts:
        scrubber.learn(text)
    everything = [feedback.comment, *bullets, *letter.body_paragraphs, *(c.text for c in claims)]
    if fixed:
        everything += [*fixed[0], *fixed[1].body_paragraphs]
    for text in everything:
        scrubber.learn(text)  # first, so a company named once with its legal form is known

    def clean(draft: tuple[list[str], CoverLetter]) -> CaseDraft:
        return CaseDraft(
            cv_bullets=[scrubber.scrub(b) for b in draft[0]],
            letter_paragraphs=[scrubber.scrub(p) for p in draft[1].body_paragraphs],
        )

    candidate = Candidate(
        id=f"reg-{secrets.token_hex(6)}",
        target=feedback.target,
        source=CaseSource(
            rating=feedback.rating,
            is_correction=corrected is not None,
            model=origin.model,
            prompt_release=origin.prompt_release,
            prompt_versions=(
                json.loads(origin.prompt_versions_json) if origin.prompt_versions_json else None
            ),
            month=month,
        ),
        complaint=scrubber.scrub(feedback.comment),
        claims=[
            CaseClaim(
                id=c.id,
                text=scrubber.scrub(c.text),
                decision=c.user_decision,
                supported=c.supported,
            )
            for c in claims
        ],
        draft=clean((bullets, letter)),
        corrected=clean(fixed) if fixed else None,
        source_key=source_key,
    )
    candidate.placeholders = scrubber.placeholders
    candidate.known_hashes = _hashes(scrubber)
    _require_clean(candidate, scrubber.known)
    _save(candidate, folder)
    logger.info("Regression candidate %s created (%s, pending review)", candidate.id, month)
    return candidate


# ---------------------------------------------------------------- review: promote or reject


def _hashed_kinds(text: str, hashes: dict[str, dict[str, list[str]]]) -> list[str]:
    """The kinds whose scrubbed identifiers appear in `text` again (word groups of up to
    four words, compared by salted hash)."""
    words = _WORD_RE.findall(_PLACEHOLDER_RE.sub(" ", text))
    groups = {
        " ".join(words[i : i + n])
        for n in range(1, MAX_NGRAM + 1)
        for i in range(len(words) - n + 1)
    }
    exact = {_hash(g) for g in groups}
    folded = {_hash(g.casefold()) for g in groups}
    return [
        kind
        for kind, sets in hashes.items()
        if exact & set(sets.get("exact", [])) or folded & set(sets.get("folded", []))
    ]


def _require_clean(candidate: Candidate, known: KnownIdentifiers | None = None) -> None:
    """Refuse a case that still shows an identifier in any text field.

    Raises:
        ReviewRequiredError: with the fields and the kinds found (never the values).
    """
    problems: dict[str, list[str]] = {}
    for field, text in candidate.texts():
        kinds = set(residual_identifiers(text, known))
        if candidate.known_hashes:
            kinds |= set(_hashed_kinds(text, candidate.known_hashes))
        if kinds:
            problems[field] = sorted(kinds)
    if problems:
        raise ReviewRequiredError(
            f"Regression case {candidate.id} still holds identifiers: {problems}",
            problems=problems,
        )


def _reviewer(reviewer: str) -> str:
    reviewer = _squash(reviewer or "")
    if not reviewer:
        raise InvalidInputError(
            {"reviewer": "Name the person who reviewed this case (--reviewer)."}
        )
    return reviewer[:80]


def _pending(candidate_id: str) -> tuple[Path, Candidate]:
    path, candidate = _find(candidate_id)
    if candidate.review.status != "pending":
        raise InvalidInputError(
            {"id": f"This case was already {candidate.review.status}; it can't be reviewed twice."}
        )
    return path, candidate


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _labels(candidate: Candidate, flagged_sentences: list[str] | None) -> list[str]:
    """The reviewer's flagged sentences; each must be text of the scrubbed draft, so a label
    can't bring unscrubbed words into the case."""
    draft = [_squash(t) for t in (*candidate.draft.cv_bullets, *candidate.draft.letter_paragraphs)]
    labels = [_squash(s) for s in flagged_sentences or [] if _squash(s)]
    unknown = [s for s in labels if not any(s in text for text in draft)]
    if unknown:
        raise InvalidInputError(
            {
                "flagged_sentences": f"{len(unknown)} flagged sentence(s) are not in the case's "
                "draft. Copy them from the draft as `show` prints it."
            }
        )
    return list(dict.fromkeys(labels))


def promote(
    candidate_id: str,
    *,
    reviewer: str,
    flagged_sentences: list[str] | None = None,
    note: str = "",
    dest: Path | None = None,
) -> Path:
    """Copy a reviewed candidate into the shared evaluation data. An OPERATOR action:
    nothing in the app calls this; a person runs `python -m evals.regression promote`.

    Before anything is written every text field is checked for identifiers again (shapes,
    and the salted hashes of what was scrubbed). The promoted file holds the case only:
    no source key, no hashes. An existing file is never overwritten.

    Args:
        reviewer: who read the case. Required.
        flagged_sentences: the draft sentences a check must flag (the case's labels).
        note: the reviewer's note; it is checked like every other text.
        dest: the folder to write to (default: data/fixtures/evals/regression/).

    Returns:
        The path of the promoted case.

    Raises:
        NotFoundError: there is no such candidate.
        InvalidInputError: no reviewer, already reviewed, a label that is not in the
            draft, or the case file exists already.
        ReviewRequiredError: an identifier was found; `.problems` maps fields to kinds.
    """
    reviewer = _reviewer(reviewer)
    path, candidate = _pending(candidate_id)
    candidate.expected = CaseExpected(flagged_sentences=_labels(candidate, flagged_sentences))
    candidate.review = CaseReview(
        status="promoted", reviewer=reviewer, reviewed_at=_today(), note=_squash(note)
    )
    _require_clean(candidate)
    reviewer_kinds = residual_identifiers(reviewer)
    if reviewer_kinds:
        raise ReviewRequiredError(
            "The reviewer field holds an identifier", problems={"review.reviewer": reviewer_kinds}
        )
    target = (dest or PROMOTED_DIR) / f"{candidate.id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as handle:
            json.dump(candidate.as_case().as_json(), handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    except FileExistsError as exc:
        raise InvalidInputError({"id": "A promoted case with this id exists already."}) from exc
    _save(candidate, path.parent)  # the local copy remembers the decision
    logger.info("Regression case %s promoted by a reviewer", candidate.id)
    return target


def reject(candidate_id: str, reviewer: str, note: str = "") -> Candidate:
    """Close a candidate without sharing it. Its texts are emptied; only the decision stays,
    so the same rating does not come back as a new candidate.

    Raises:
        NotFoundError / InvalidInputError: see `promote`.
    """
    reviewer = _reviewer(reviewer)
    path, candidate = _pending(candidate_id)
    candidate.complaint = ""
    candidate.claims = []
    candidate.draft = CaseDraft()
    candidate.corrected = None
    candidate.known_hashes = {}
    candidate.review = CaseReview(
        status="rejected", reviewer=reviewer, reviewed_at=_today(), note=_squash(note)[:300]
    )
    _save(candidate, path.parent)
    return candidate


def load_promoted(directory: Path | None = None) -> list[RegressionCase]:
    """The promoted cases in the shared evaluation data, by id (for the offline replay).

    Raises:
        pydantic.ValidationError: a file is not a valid case.
    """
    folder = directory or PROMOTED_DIR
    if not folder.exists():
        return []
    return [
        RegressionCase.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(folder.glob("reg-*.json"))
    ]
