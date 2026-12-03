# What: the fact-preservation check. Given a proposed text and the user's approved facts (the
#       CV's own text plus facts the user confirmed), it lists every number, date, name or
#       skill in the proposal that no approved fact contains.
# Why: a CV edit must never invent experience. The check is deterministic (no model), runs on
#      every suggestion before it is stored, whoever wrote it, and its answer is part of the
#      suggestion the user sees. "Rejected" proposals are never offered; "flagged" ones show
#      the new ordinary words so the user can judge them.
# Used by: app/ats/suggest.py, app/ats/service.py, app/ats/verify.py, tests/test_ats_*.py.
#
# What it cannot do: judge meaning. "Led a team" → "Supported a team" passes if both words
# occur in the CV. It only guarantees that no new figure, date, name or skill appears.

import re

from app.ats.schema import CvGrounding
from app.ats.tailoring import SKILL_TERMS

_NUMBER = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*(?![A-Za-z0-9])")
_WORD_EDGE = " \t\n.,;:!?()[]{}\"'’‘“”„|•·–—-/\\%*<>"
_SPLIT = re.compile(r"[/\-–—,;:()|]+")
_SENTENCE_END = (".", "!", "?", ":")
_BULLET_ONLY = re.compile(r"^[-–—•‣▪◦●○■□▶➢➤✓✔*·]+$")

# Ordinary function words a rewording may add without changing a fact (English and German).
STOPWORDS = frozenset(
    """a an the and or but of to in on at by for with from as into over under per via than then
    that this these those which who whose is are was were be been being has have had do does did
    will would can could should may might must not no nor so such both each every all any some
    more most less least very also too only own same other another between within without
    across through during before after while when where how what why it its their our my your
    his her them they we you i he she me us up out off about against among including using
    der die das den dem des ein eine einen einem einer eines und oder aber von zu zum zur im in
    am an auf aus bei mit nach seit über unter für durch gegen ohne um als wie dass ist sind
    war waren wird werden wurde wurden hat haben hatte hatten kann können konnte soll sollen
    nicht kein keine auch nur sehr mehr sowie bzw sich es sie er wir ich ihr ihre ihren sein
    seine seinen""".split()  # noqa: SIM905 - a word list reads better as text
)
_SKILL_KEYS = frozenset(term.casefold() for term in SKILL_TERMS)


def _tokens(text: str) -> list[str]:
    """Words with the punctuation around them removed ("(Kafka)," → "Kafka")."""
    return [word for raw in text.split() if (word := raw.strip(_WORD_EDGE))]


def _number_key(number: str) -> str:
    """ "1,200" and "1.200" and "1200" are the same figure."""
    return re.sub(r"[.,]", "", number)


def numbers_in(text: str) -> list[str]:
    """Every figure in a text: "42" from "42%", "2021" from "03/2021", "1,200"."""
    return _NUMBER.findall(text)


class Vocabulary:
    """Everything the approved facts contain: words, parts of compound words, and figures."""

    def __init__(self, approved: list[str], allowed: list[str] | None = None) -> None:
        self.words: set[str] = set()
        self.numbers: set[str] = set()
        for text in [*approved, *(allowed or [])]:
            for token in _tokens(text):
                self.words.add(token.casefold())
                self.words.update(part.casefold() for part in _SPLIT.split(token) if part)
            for number in numbers_in(text):
                self.numbers.update((number, _number_key(number)))

    def has_word(self, token: str) -> bool:
        key = token.casefold()
        if key in self.words:
            return True
        if any(ch.isdigit() for ch in key):
            return False  # "04/2021" must occur as written; its parts alone prove nothing
        parts = [part for part in _SPLIT.split(key) if part]
        return len(parts) > 1 and all(part in self.words for part in parts)

    def has_number(self, number: str) -> bool:
        return number in self.numbers or _number_key(number) in self.numbers


def _is_name_like(token: str, sentence_start: bool) -> bool:
    """True for a word written like a name, an acronym or a product ("Kafka", "AWS", "dbt
    Cloud"): any capital letter, except the ordinary capital that starts a sentence."""
    if not any(ch.isupper() for ch in token):
        return False
    ordinary_capital = token[0].isupper() and not any(ch.isupper() for ch in token[1:])
    return not (sentence_start and ordinary_capital)


def check(proposed: str, approved: list[str], allowed: list[str] | None = None) -> CvGrounding:
    """Compare a proposed text with the approved facts.

    Args:
        proposed: the text of the suggested revision.
        approved: the user's approved facts: the CV's own text and confirmed facts.
        allowed: extra wording that is not a fact about the user, e.g. standard section
            headings ("Work Experience") or the spelled-out form of an abbreviation.

    Returns:
        status "rejected" if a figure, a date, a name-like word or a known skill term in the
        proposal is in no approved fact (`unsupported` lists them); "flagged" if only
        ordinary new words appear (`new_words`); otherwise "grounded".
    """
    vocabulary = Vocabulary(approved, allowed)
    unsupported: list[str] = []
    new_words: list[str] = []

    def note(target: list[str], value: str) -> None:
        if value not in target:
            target.append(value)

    for number in numbers_in(proposed):
        if not vocabulary.has_number(number):
            note(unsupported, number)
    for line in proposed.splitlines():
        # Only a real sentence may open with an ordinary capitalised word. A short line
        # without a full stop is a title or a list item: "Lead Data Engineer" adds "Lead".
        sentence_like = len(line.split()) > 4 or line.rstrip().endswith((".", "!", "?"))
        sentence_start = sentence_like
        for raw in line.split():
            token = raw.strip(_WORD_EDGE)
            starts_sentence = sentence_start
            sentence_start = sentence_like and raw.endswith(_SENTENCE_END)
            if not token or _BULLET_ONLY.match(raw):
                sentence_start = starts_sentence
                continue
            if _NUMBER.fullmatch(token) or vocabulary.has_word(token):
                continue
            if any(ch.isdigit() for ch in token):
                note(unsupported, token)  # "B2", "S3", "2021/22": a level, product or date
            elif _is_name_like(token, starts_sentence) or token.casefold() in _SKILL_KEYS:
                note(unsupported, token)
            elif token.casefold() not in STOPWORDS:
                note(new_words, token)
    status = "rejected" if unsupported else "flagged" if new_words else "grounded"
    return CvGrounding(status=status, unsupported=unsupported, new_words=new_words)
