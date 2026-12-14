# What: small pure helpers that turn provider data into the listing's fields: HTML → plain
#       text, and the work mode, seniority and language a listing states.
# Why: sources differ. Arbeitnow has a `remote` flag but no language; Greenhouse has a
#      language but no remote flag; alert emails have neither. Each helper returns None (or
#      "unknown") when the text does not say, so the API can show "not provided" instead of a
#      guess, and the search can tell the user which filter a source could not answer.
# Used by: app/discovery/adapters/*, app/discovery/alert_parsers.py, app/discovery/service.py,
#          app/discovery/matching.py.

import html
import re
import unicodedata

from app.validation.validators import clean_line, clean_multiline

_TAG = re.compile(r"<[^>]+>")
_BLOCK_END = re.compile(r"(?i)</(p|div|li|h[1-6]|tr|ul|ol|section)>|<br\s*/?>")
_DROP = re.compile(r"(?is)<(script|style|template|noscript)\b.*?</\1\s*>")
# Inline elements sit inside a line of text ("<strong>Kotlin</strong>, Java"): they go
# without a trace, so no space appears before the comma. Every other tag becomes a space.
_INLINE = re.compile(
    r"(?i)</?(a|abbr|b|bdi|bdo|cite|code|data|dfn|em|font|i|kbd|mark|q|s|samp|small|span"
    r"|strong|sub|sup|time|u|var|wbr)\b[^>]*>"
)
# A space before closing punctuation that ends a word ("Kotlin , Java" → "Kotlin, Java").
# Only when the mark is followed by a space or the line's end, so ".NET" keeps its dot.
_SPACE_BEFORE_MARK = re.compile(r"[ \t\u00a0]+([,.;:!?)\]])(?=\s|$)", re.MULTILINE)
_SPACE_AFTER_OPEN = re.compile(r"([(\[])[ \t\u00a0]+")
# The detail pane titles a posting "About the role"; a posting that opens with the same
# heading would show it twice. English and German forms, alone on the first line.
_ROLE_HEADING = re.compile(
    r"(?i)^(about (the|this) (role|job|position)|the role|über die (rolle|stelle)"
    r"|deine rolle|ihre rolle|die rolle)\s*:?\s*$"
)


def plain_text(markup: object, max_chars: int) -> str:
    """HTML (or text) → readable plain text with paragraphs, at most `max_chars`.

    Scripts and styles are dropped with their content; inline tags (bold, links…) are
    removed without a trace and every other tag becomes a space or a line break, so the
    result is safe to show as text. It is still untrusted data. Providers sometimes
    entity-encode the HTML once or twice ("&lt;p&gt;Team &amp;amp; Tools"), so up to three
    layers are decoded; whatever markup a deeper layer would reveal is removed, not decoded.
    No space is left before closing punctuation or after an opening bracket.
    """
    text = str(markup or "")
    for _layer in range(3):
        peeled = _BLOCK_END.sub("\n", _DROP.sub(" ", text))
        peeled = html.unescape(_TAG.sub(" ", _INLINE.sub("", peeled)))
        if peeled == text:
            break
        text = peeled
    text = clean_multiline(_TAG.sub(" ", _DROP.sub(" ", text)))
    text = _SPACE_AFTER_OPEN.sub(r"\1", _SPACE_BEFORE_MARK.sub(r"\1", text))
    return text if len(text) <= max_chars else text[: max_chars - 1].rstrip() + "…"


def description_text(markup: object, max_chars: int) -> str:
    """A posting's description as plain text (see `plain_text`), without an opening
    "About the role" heading: the page shows the description under its own heading."""
    text = plain_text(markup, max_chars)
    first, _, rest = text.partition("\n")
    if rest.strip() and _ROLE_HEADING.match(first.strip()):
        return rest.strip()
    return text


def one_line(value: object, max_chars: int) -> str | None:
    """A cleaned single line, or None when the source gave nothing."""
    text = clean_line(html.unescape(_TAG.sub(" ", str(value)))) if value is not None else ""
    if not text:
        return None
    return text if len(text) <= max_chars else text[: max_chars - 1].rstrip() + "…"


def fold(text: str) -> str:
    """Lower case without accents, for comparing ("München" → "munchen")."""
    decomposed = unicodedata.normalize("NFKD", text.replace("ß", "ss"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


# ---------------------------------------------------------------- work mode

_HYBRID = re.compile(r"\bhybrid\w*\b")
_REMOTE = re.compile(
    r"\b(remote|home[\s-]?office|homeoffice|work from home|telearbeit|fully distributed)\b"
)
_ONSITE = re.compile(r"\b(on[\s-]?site|vor ort|in[\s-]office|prasenz)\b")


def remote_mode(*texts: str | None, flag: bool | None = None) -> str:
    """The work mode a listing states: remote | hybrid | onsite | unknown.

    Args:
        texts: short fields only (title, location, tags), never the long description, where
            "remote" often appears in a sentence that says the opposite.
        flag: the provider's own remote flag, if it has one. True → remote. False means "not
            remote": hybrid if the short fields say so, otherwise onsite.
    """
    short = fold(" ".join(t for t in texts if t))
    if _HYBRID.search(short):
        return "hybrid"
    if flag is True or (flag is None and _REMOTE.search(short)):
        return "remote"
    if flag is False or _ONSITE.search(short):
        return "onsite"
    return "unknown"


# ---------------------------------------------------------------- seniority

# Order matters: "Senior Lead Engineer" is a lead, "Junior Lead" does not exist.
_SENIORITY: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "intern",
        re.compile(
            r"\b(intern|internship|praktikant\w*|praktikum|werkstudent\w*|working student)\b"
        ),
    ),
    (
        "lead",
        re.compile(
            r"\b(lead|principal|staff|head of|teamlead\w*|teamleit\w*|leiter\w*|director)\b"
        ),
    ),
    ("senior", re.compile(r"\b(senior|sr\.?|expert\w*)(?=\W|$)")),
    (
        "junior",
        re.compile(
            r"\b(junior|jr\.?|entry[\s-]level|graduate|trainee|berufseinsteiger\w*)(?=\W|$)"
        ),
    ),
    ("mid", re.compile(r"\b(mid[\s-]level|mid[\s-]senior|intermediate)\b")),
)
SENIORITY_LEVELS: tuple[str, ...] = ("intern", "junior", "mid", "senior", "lead")


def seniority(title: str | None) -> str | None:
    """The level the *title* states, else None. Example: "Sr. Android Engineer" → "senior"."""
    text = fold(title or "")
    for level, pattern in _SENIORITY:
        if pattern.search(text):
            return level
    return None


def strip_seniority(text: str) -> str:
    """The text without level words ("Senior Android Engineer" → "Android Engineer")."""
    for _level, pattern in _SENIORITY:
        text = re.sub(pattern.pattern, " ", text, flags=re.IGNORECASE)
    return " ".join(text.split())


# ---------------------------------------------------------------- language

# Very common function words that (almost) only one of the languages uses. Short words shared
# between them ("in", "is", "we", "de", "en", "die") are left out on purpose: with them a
# Dutch posting counted as English and a French one as German (seen on real Arbeitnow data).
_STOPWORDS: dict[str, frozenset[str]] = {
    "de": frozenset(
        {"und", "der", "das", "mit", "für", "wir", "sie", "ist", "eine", "einen", "einem", "von",
         "zu", "den", "auf", "dich", "deine", "unser", "unsere", "bei", "auch", "sowie", "oder",
         "nicht", "wird", "werden", "sind", "dein", "ihr", "ihre"}
    ),
    "en": frozenset(
        {"and", "the", "with", "for", "you", "are", "our", "your", "will", "that", "this", "have",
         "has", "from", "their", "who", "what", "about", "more", "team"}
    ),
    "fr": frozenset(
        {"le", "la", "les", "des", "du", "et", "pour", "avec", "vous", "nous", "notre", "votre",
         "vos", "nos", "est", "sont", "une", "dans", "sur", "au", "aux", "qui", "que", "ce",
         "cette"}
    ),
    "nl": frozenset(
        {"het", "een", "van", "voor", "met", "je", "jij", "jouw", "wij", "ons", "onze", "zijn",
         "wordt", "naar", "bij", "ook", "niet", "aan", "dat", "deze", "om", "op", "te", "bent",
         "hebt"}
    ),
}  # fmt: skip
DETECTED_LANGUAGES: tuple[str, ...] = tuple(_STOPWORDS)
_WORD = re.compile(r"[a-zäöüßàâçéèêëîïôûùœ]+")
MIN_WORDS_FOR_LANGUAGE = 40


def detect_language(text: str) -> str | None:
    """ "de", "en", "fr" or "nl" when the text is clearly one of them, else None.

    Counts common function words in the first ~2,000 characters; needs at least 40 words, six
    hits, and twice the hits of the runner-up. Short, mixed or other-language texts → None.
    """
    words = _WORD.findall(text[:2_000].lower())
    if len(words) < MIN_WORDS_FOR_LANGUAGE:
        return None
    hits = {lang: sum(w in stop for w in words) for lang, stop in _STOPWORDS.items()}
    best, second = sorted(hits, key=hits.get, reverse=True)[:2]
    if hits[best] >= 6 and hits[best] >= 2 * max(hits[second], 1):
        return best
    return None
