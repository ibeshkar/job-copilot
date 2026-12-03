# What: finds the sections of a CV (contact, work experience, education, skills, and optional
#       ones) from its headings in English and German, and the contact details in its lines.
# Why: applicant tracking systems file text under the heading above it. The review shows
#      which sections a parser can recognise, which headings are creative ("Where I've
#      Worked") and which core sections it cannot find at all.
# Used by: app/ats/extract.py (layout tables), app/ats/checks.py, app/ats/content.py.

import re
import statistics
from dataclasses import dataclass
from typing import Literal

from app.ats.schema import (
    CORE_SECTIONS,
    CvContact,
    CvContactItem,
    CvHeadingCandidate,
    CvLine,
    CvSectionReport,
    CvSectionSpan,
    SectionKind,
)

Language = Literal["en", "de"]

# (standard headings, creative headings that are understood but not standard), per language.
_HEADINGS: dict[SectionKind, dict[Language, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "contact": {
        "en": (
            ("contact", "contact details", "contact information", "personal details",
             "personal information", "personal data"),
            ("get in touch", "reach me", "say hello", "find me", "let's talk"),
        ),
        "de": (
            ("kontakt", "kontaktdaten", "persönliche daten", "persönliche angaben",
             "zur person", "persönliches", "persönliche informationen"),
            (),
        ),
    },
    "summary": {
        "en": (
            ("summary", "professional summary", "profile", "professional profile", "about me",
             "objective", "career objective", "career summary", "executive summary",
             "personal statement", "personal profile"),
            ("who i am", "hello", "hi there", "in a nutshell", "bio", "about", "my story"),
        ),
        "de": (
            ("profil", "kurzprofil", "über mich", "zusammenfassung", "berufliches profil",
             "zielsetzung", "persönliches profil"),
            ("das bin ich", "wer ich bin"),
        ),
    },
    "experience": {
        "en": (
            ("experience", "work experience", "professional experience", "employment",
             "employment history", "work history", "career history", "relevant experience",
             "professional background", "employment experience"),
            ("where i've worked", "where i have worked", "career journey", "my journey",
             "my career", "career path", "what i've done", "what i have done",
             "professional journey", "my experience so far", "career story", "work"),
        ),
        "de": (
            ("berufserfahrung", "beruflicher werdegang", "berufspraxis", "berufliche erfahrung",
             "berufliche erfahrungen", "werdegang", "berufliche laufbahn",
             "praktische erfahrung", "praktische erfahrungen", "berufstätigkeit",
             "beruflicher hintergrund", "praxiserfahrung", "arbeitserfahrung",
             "berufliche stationen"),
            ("meine stationen", "stationen", "was ich gemacht habe"),
        ),
    },
    "education": {
        "en": (
            ("education", "education and training", "academic background",
             "academic qualifications", "academic history", "studies", "educational background"),
            ("where i studied", "where i've studied", "academic journey", "schooling",
             "my education", "what i studied"),
        ),
        "de": (
            ("ausbildung", "bildung", "bildungsweg", "schulbildung", "studium",
             "akademische ausbildung", "akademischer werdegang", "schulische ausbildung",
             "aus- und weiterbildung", "ausbildung und studium", "studium und ausbildung",
             "bildungsgang", "hochschulbildung", "schul- und berufsausbildung",
             "berufsausbildung", "akademische laufbahn"),
            ("was ich gelernt habe",),
        ),
    },
    "skills": {
        "en": (
            ("skills", "technical skills", "key skills", "core skills", "core competencies",
             "competencies", "skills and competencies", "tools", "technologies",
             "tools and technologies", "technical expertise", "expertise", "it skills",
             "soft skills", "hard skills", "skills and tools", "professional skills",
             "areas of expertise", "skill set"),
            ("toolbox", "my toolbox", "tech stack", "my stack", "what i know",
             "what i'm good at", "superpowers", "skillset", "know-how", "my skills"),
        ),
        "de": (
            ("kenntnisse", "fähigkeiten", "kenntnisse und fähigkeiten",
             "fähigkeiten und kenntnisse", "kompetenzen", "fachkenntnisse", "it-kenntnisse",
             "edv-kenntnisse", "besondere kenntnisse", "technische kenntnisse",
             "fachkompetenzen", "weitere kenntnisse", "fachliche kompetenzen",
             "weitere fähigkeiten und kenntnisse", "persönliche fähigkeiten", "qualifikationen"),
            ("was ich kann", "meine stärken", "werkzeugkasten"),
        ),
    },
    "languages": {
        "en": (("languages", "language skills", "language proficiency"), ()),
        "de": (("sprachen", "sprachkenntnisse", "fremdsprachen"), ()),
    },
    "certifications": {
        "en": (
            ("certifications", "certificates", "licenses and certifications",
             "licences and certifications", "certifications and licenses", "courses",
             "training", "courses and certifications", "professional development"),
            (),
        ),
        "de": (
            ("zertifikate", "zertifizierungen", "weiterbildung", "weiterbildungen",
             "fortbildungen", "kurse", "fort- und weiterbildung", "fort- und weiterbildungen"),
            (),
        ),
    },
    "projects": {
        "en": (
            ("projects", "personal projects", "selected projects", "side projects",
             "key projects", "academic projects"),
            (),
        ),
        "de": (("projekte", "ausgewählte projekte", "eigene projekte"), ()),
    },
    "other": {
        "en": (
            ("interests", "hobbies", "hobbies and interests", "references", "publications",
             "awards", "volunteering", "volunteer experience", "additional information",
             "achievements", "honors", "honours and awards", "awards and honors",
             "activities", "extracurricular activities", "memberships"),
            (),
        ),
        "de": (
            ("interessen", "hobbys", "hobbies", "referenzen", "publikationen", "ehrenamt",
             "ehrenamtliche tätigkeiten", "auszeichnungen", "sonstiges", "engagement",
             "interessen und hobbys", "hobbys und interessen", "mitgliedschaften"),
            (),
        ),
    },
}  # fmt: skip

# The heading the review proposes for each section, per language.
CANONICAL: dict[SectionKind, dict[Language, str]] = {
    "contact": {"en": "Contact", "de": "Kontakt"},
    "summary": {"en": "Summary", "de": "Profil"},
    "experience": {"en": "Work Experience", "de": "Berufserfahrung"},
    "education": {"en": "Education", "de": "Ausbildung"},
    "skills": {"en": "Skills", "de": "Kenntnisse"},
    "languages": {"en": "Languages", "de": "Sprachen"},
    "certifications": {"en": "Certifications", "de": "Zertifikate"},
    "projects": {"en": "Projects", "de": "Projekte"},
    "other": {"en": "Additional Information", "de": "Sonstiges"},
}
# Titles of the whole document; never a section, never the person's name.
DOCUMENT_TITLES = {"lebenslauf", "curriculum vitae", "resume", "résumé", "cv", "vita"}
MAX_HEADING_CHARS = 45


@dataclass(frozen=True)
class HeadingInfo:
    kind: SectionKind
    language: Language
    standard: bool

    @property
    def canonical(self) -> str:
        return CANONICAL[self.kind][self.language]


def _build_lookup() -> dict[str, HeadingInfo]:
    lookup: dict[str, HeadingInfo] = {}
    for kind, by_language in _HEADINGS.items():
        for language, (standard, creative) in by_language.items():
            for phrase in standard:
                lookup.setdefault(phrase.casefold(), HeadingInfo(kind, language, True))
            for phrase in creative:
                lookup.setdefault(phrase.casefold(), HeadingInfo(kind, language, False))
    return lookup


_LOOKUP = _build_lookup()
_LETTER_SPACED = re.compile(r"^(?:\S\s+){3,}\S$")
_BULLET = re.compile(r"^\s*(?:[-–—•‣▪◦●○■□▶➢➤✓✔*·]|\d{1,2}[.)])\s+")
_EDGE = " \t:|#*_=~–—·."


def is_bullet(text: str) -> bool:
    """True if the line starts with a list marker ("- ", "• ", "1. ")."""
    return bool(_BULLET.match(text))


def strip_bullet(text: str) -> str:
    return _BULLET.sub("", text, count=1).strip()


def is_letter_spaced(text: str) -> bool:
    """True for text typed with a space between every letter ("S K I L L S")."""
    stripped = text.strip()
    return len(stripped) >= 7 and bool(_LETTER_SPACED.match(stripped))


def collapse_letter_spacing(text: str) -> str:
    """ "W O R K   E X P E R I E N C E" → "WORK EXPERIENCE" (wider gaps separate words)."""
    words = re.split(r"\s{2,}", text.strip())
    if len(words) == 1:
        return re.sub(r"\s+", "", text)
    return " ".join(re.sub(r"\s+", "", word) for word in words)


def normalise_heading(text: str) -> str:
    """Lower-case a possible heading and remove decoration, e.g. "— SKILLS: —" → "skills"."""
    value = text.strip()
    if is_letter_spaced(value):
        value = collapse_letter_spacing(value)
    value = value.replace("’", "'").replace("`", "'").strip(_EDGE)
    value = re.sub(r"\s*(?:&|/|\+)\s*", " & ", value)
    return re.sub(r"\s+", " ", value).casefold()


def heading_info(text: str) -> HeadingInfo | None:
    """The section a heading line names, or None if the line is not a known heading."""
    if len(text.strip()) > MAX_HEADING_CHARS or is_bullet(text):
        return None
    key = normalise_heading(text)
    if not key or key in DOCUMENT_TITLES:
        return None
    for joiner in ("and", "und"):
        found = _LOOKUP.get(key.replace(" & ", f" {joiner} "))
        if found is not None:
            return found
    return None


# ---------------------------------------------------------------- contact details

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
LINK = re.compile(
    r"(?:https?://|www\.)[^\s|,;]+"
    r"|(?:linkedin\.com|github\.com|gitlab\.com|xing\.com|behance\.net|medium\.com"
    r"|stackoverflow\.com|kaggle\.com|bitbucket\.org)/[^\s|,;]+",
    re.IGNORECASE,
)
_PHONE = re.compile(r"(?<![\w/@.])(\+?\(?\d[\d\s().\-/]{5,20}\d)(?![\w@])")
_DATE_LIKE = re.compile(
    r"(?:19|20)\d{2}\s*[-–—/]\s*(?:19|20)\d{2}|\b\d{1,2}[/.](?:19|20)\d{2}\b"
    r"|\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b|\b(?:19|20)\d{2}-\d{2}(?:-\d{2})?\b"
)
_LOCATION = re.compile(
    r"^(?:\d{4,5}\s+)?[A-ZÄÖÜ][A-Za-zÀ-ÿ.\- ]{1,30},\s*[A-ZÄÖÜ][A-Za-zÀ-ÿ.\- ]{1,30}$"
)
_NAME_WORD = re.compile(r"^[A-ZÄÖÜÀ-Þ][A-Za-zÀ-ÿ'’.\-]*$")


def find_emails(text: str) -> list[str]:
    return [m.group(0).rstrip(".") for m in EMAIL.finditer(text)]


def find_links(text: str) -> list[str]:
    without_emails = EMAIL.sub(" ", text)
    return [m.group(0).rstrip(".,;)") for m in LINK.finditer(without_emails)]


def find_phones(text: str) -> list[str]:
    """Phone numbers in a line. Date ranges ("2016 - 2018", "03/2021") are not phones."""
    cleaned = LINK.sub(" ", EMAIL.sub(" ", text))
    phones = []
    for match in _PHONE.finditer(cleaned):
        value = match.group(1).strip()
        digits = sum(ch.isdigit() for ch in value)
        looks_dialled = value.startswith(("+", "0", "("))
        if _DATE_LIKE.search(value) or digits > 15:
            continue
        if digits >= 10 or (looks_dialled and digits >= 7):
            phones.append(value)
    return phones


def contact_values(text: str) -> list[tuple[str, str]]:
    """Every contact detail in a line as (kind, value)."""
    found = [("email", value) for value in find_emails(text)]
    found += [("phone", value) for value in find_phones(text)]
    found += [("link", value) for value in find_links(text)]
    return found


def has_contact(text: str) -> bool:
    return bool(contact_values(text))


def find_location(text: str) -> str | None:
    """A "City, Country" piece of a contact line, or None. A weak heuristic."""
    for piece in re.split(r"\s*[|•·]\s*|\s{3,}", text):
        piece = piece.strip()
        if piece and not has_contact(piece) and _LOCATION.match(piece):
            return piece
    return None


def looks_like_name(text: str) -> bool:
    """Two to four capitalised words without digits, e.g. "Mira Solberg"."""
    words = text.strip().split()
    if not 2 <= len(words) <= 4 or len(text) > 50:
        return False
    if normalise_heading(text) in DOCUMENT_TITLES or heading_info(text) is not None:
        return False
    return all(_NAME_WORD.match(word) for word in words)


def guess_name(lines: list[CvLine]) -> CvLine | None:
    """The line that most likely holds the person's name: near the top, name-shaped, and
    (when sizes are known) set in the largest type."""
    head = [line for line in lines[:12] if looks_like_name(line.text) and not is_bullet(line.text)]
    if not head:
        return None
    sized = [line for line in head if line.font_size]
    if sized:
        largest = max(sized, key=lambda line: line.font_size or 0)
        sizes = [line.font_size for line in lines if line.font_size]
        if sizes and (largest.font_size or 0) >= 1.25 * statistics.median(sizes):
            return largest
    titled = [line for line in head if line.heading_style]
    return (titled or head)[0]


def _contact_items(lines: list[CvLine]) -> list[CvContactItem]:
    found: dict[tuple[str, str], CvContactItem] = {}
    for line in lines:
        for kind, value in contact_values(line.text):
            key = (kind, value.casefold())
            item = found.setdefault(
                key, CvContactItem(kind=kind, value=value, line_indexes=[], regions=[])
            )
            item.line_indexes.append(line.index)
            if line.region not in item.regions:
                item.regions.append(line.region)
    for item in found.values():
        item.only_in_header_footer = all(r in ("header", "footer") for r in item.regions)
    return list(found.values())


def _contact(lines: list[CvLine], items: list[CvContactItem]) -> CvContact:
    name = guess_name(lines)
    # Looked for only on lines that carry contact details, or sit in a header/footer or right
    # next to such a line; "Employer, City" lines further down must not count.
    location = None
    contact_positions = {i for i, line in enumerate(lines) if has_contact(line.text)}
    for position, line in enumerate(lines):
        near = {position - 1, position, position + 1} & contact_positions
        if near or line.region in ("header", "footer"):
            location = find_location(line.text)
            if location:
                break
    return CvContact(
        name=name.text.strip() if name else None,
        emails=[i.value for i in items if i.kind == "email"],
        phones=[i.value for i in items if i.kind == "phone"],
        links=[i.value for i in items if i.kind == "link"],
        location=location,
    )


# ---------------------------------------------------------------- sections


def _heading_candidates(lines: list[CvLine], name: CvLine | None) -> list[CvHeadingCandidate]:
    """Lines that are styled like headings but name no known section."""
    sizes = [line.font_size for line in lines if line.font_size]
    body_size = statistics.median(sizes) if sizes else None
    candidates = []
    for line in lines:
        text = line.text.strip()
        letters = [ch for ch in text if ch.isalpha()]
        if (
            line is name
            or line.region != "body"
            or not 3 <= len(text) <= 40
            or len(text.split()) > 5
            or len(letters) < 3
            or any(ch.isdigit() for ch in text)
            or text.endswith((".", ",", ";"))
            or is_bullet(text)
            or has_contact(text)
            or heading_info(text) is not None
            or normalise_heading(text) in DOCUMENT_TITLES
        ):
            continue
        larger = bool(body_size and line.font_size and line.font_size >= 1.15 * body_size)
        shouting = text.upper() == text and len(letters) >= 4
        if line.heading_style or larger or shouting:
            candidates.append(CvHeadingCandidate(line_index=line.index, text=text, page=line.page))
    return candidates


def detect_sections(lines: list[CvLine], order: Literal["parser", "intended"]) -> CvSectionReport:
    """Split the lines (already in the order to analyse) into sections by their headings.

    Lines before the first heading form an unnamed span: "contact" if it holds an e-mail
    address, phone number or link, otherwise "other".
    """
    spans: list[CvSectionSpan] = []
    current: CvSectionSpan | None = None
    for position, line in enumerate(lines):
        info = heading_info(line.text)
        if info is not None:
            current = CvSectionSpan(
                kind=info.kind,
                heading=line.text.strip(),
                heading_standard=info.standard and not is_letter_spaced(line.text),
                language=info.language,
                start=position,
                end=position,
                page=line.page,
            )
            spans.append(current)
        elif current is None:
            current = CvSectionSpan(kind="other", start=position, end=position, page=line.page)
            spans.append(current)
        current.end = position
        current.line_indexes.append(line.index)

    items = _contact_items(lines)
    contact = _contact(lines, items)
    if spans and spans[0].heading is None:
        by_index = {line.index: line for line in lines}
        if any(has_contact(by_index[i].text) for i in spans[0].line_indexes):
            spans[0].kind = "contact"

    detected: list[SectionKind] = []
    for span in spans:
        if span.heading is not None and span.kind not in detected:
            detected.append(span.kind)
    if any(item.kind in ("email", "phone") for item in items) and "contact" not in detected:
        detected.insert(0, "contact")
    name = guess_name(lines)
    return CvSectionReport(
        order=order,
        sections=spans,
        contact=contact,
        contact_items=items,
        detected=detected,
        missing_core=[kind for kind in CORE_SECTIONS if kind not in detected],
        nonstandard_headings=[
            span for span in spans if span.heading is not None and not span.heading_standard
        ],
        unrecognised_headings=_heading_candidates(lines, name),
    )


def document_language(lines: list[CvLine]) -> Language:
    """ "de" if most recognised headings are German, else "en"."""
    languages = [info.language for line in lines if (info := heading_info(line.text))]
    return "de" if languages.count("de") > languages.count("en") else "en"
