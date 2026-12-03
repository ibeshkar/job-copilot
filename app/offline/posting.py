# What: the offline rules that read a job posting: `extract_job` fills JobPostingExtraction
#       (title, company, location, remote policy, seniority, languages, visa, salary, summary)
#       and `extract_requirements` lists what the posting asks for, each item marked must or
#       nice. Both work on the posting's own structure: headings ("Must have", "Dein Profil",
#       "Nice to have"), labelled lines ("Company: …", "Standort: …"), bullets, and a skill
#       vocabulary for postings written as plain prose.
# Why: any posting a demo user pastes must give a sensible, repeatable result with no model.
#      Every field is copied from the posting or left empty/"unknown"; nothing is guessed.
# Used by: app/offline/model.py.

import re
from dataclasses import dataclass

from app.agent.state import (
    ExtractedRequirement,
    JobPostingExtraction,
    LanguageRequirement,
    RequirementList,
)
from app.offline.money import salary_phrase
from app.offline.text import (
    CEFR_RANK,
    SKILLS,
    Prompt,
    clip_words,
    language_levels,
    plain,
    split_sentences,
    tech_terms,
    terms,
    years_in,
)

MAX_REQUIREMENTS = 15
MAX_REQUIREMENT_CHARS = 160
SUMMARY_MAX_CHARS = 420

# ---------------------------------------------------------------- the posting as lines

_HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_BOLD_LINE = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__):?\s*$")
_BULLET = re.compile(r"^\s*(?:[-*•–·▪]|\d{1,2}[.)])\s+(.*)$")
_LABEL = re.compile(
    r"^\s*(?:\*\*|__)?([A-Za-zÄÖÜäöüß /&-]{2,40}?)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.+)$"
)

_NICE = re.compile(
    r"nice[\s-]to[\s-]have|bonus|\bplus(?:punkte)?\b|preferred|ideally|optional|"
    r"wünschenswert|von vorteil|idealerweise|good to have|would be great|gerne gesehen",
    re.IGNORECASE,
)
_MUST = re.compile(
    r"must[\s-]have|requirements?|required|looking for|you bring|your profile|you have|"
    r"qualifications?|who you are|what you need|you should have|your skills|skills|"
    r"dein profil|ihr profil|das bringst du mit|das bringen sie mit|anforderungen|"
    r"was du mitbringst|was sie mitbringen|voraussetzungen|qualifikation(?:en)?|profil\b",
    re.IGNORECASE,
)
_OTHER = re.compile(
    r"about (?:us|the role|the team|the company)|über uns|wer wir sind|what you(?:'ll| will) do|"
    r"your (?:tasks|role|responsibilities|mission)|responsibilities|tasks|aufgaben|"
    r"what we offer|we offer|benefits|perks|wir bieten|unser angebot|das bieten wir|"
    r"how to apply|bewerbung|kontakt|contact|the role",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Line:
    """One meaningful line of a posting, with the section it stands in."""

    text: str  # plain text, no Markdown marks
    section: str  # "must", "nice", "other" or "" (before the first heading)
    bullet: bool
    heading: bool


def _section_of(heading: str, current: str) -> str:
    if _NICE.search(heading):
        return "nice"
    if _OTHER.search(heading) and not re.search(r"profil|looking for", heading, re.IGNORECASE):
        return "other"
    if _MUST.search(heading):
        return "must"
    return current if len(heading.split()) > 6 else "other"


def _is_heading(raw: str, before_bullet: bool = False) -> str | None:
    """The heading's text if the line is one: "## Title", "**Must have**", "Requirements:",
    or a short plain line like "Dein Profil" that names a section and stands above a list."""
    if match := _HEADING_LINE.match(raw):
        return plain(match.group(1))
    if match := _BOLD_LINE.match(raw):
        return plain(match.group(1))
    stripped = raw.strip()
    if _BULLET.match(raw) or len(stripped.split()) > 6:
        return None
    if stripped.endswith(":"):
        return stripped[:-1]
    if stripped.isupper() and len(stripped) > 3:
        return stripped
    names_section = _NICE.search(stripped) or _MUST.search(stripped) or _OTHER.search(stripped)
    if before_bullet and names_section and stripped[-1] not in ".,;!?":
        return stripped
    return None


def read_lines(posting: str) -> list[Line]:
    """Walk a posting line by line and remember which section each line belongs to.

    Wrapped lines of one paragraph or bullet are joined. The first line is the title and
    opens no section.
    """
    raw_lines = posting.splitlines()
    lines: list[Line] = []
    section = ""
    joinable = False  # may the next plain line continue the line before it?
    for index, raw in enumerate(raw_lines):
        if not raw.strip():
            joinable = False
            continue
        following = next((ln for ln in raw_lines[index + 1 :] if ln.strip()), "")
        heading = _is_heading(raw, before_bullet=bool(_BULLET.match(following)))
        if heading is not None:
            section = _section_of(heading, section) if lines else ""
            lines.append(Line(heading, section, bullet=False, heading=True))
            joinable = False
            continue
        bullet = _BULLET.match(raw)
        text = plain(bullet.group(1) if bullet else raw)
        if not text:
            continue
        labelled = bool(_LABEL.match(raw)) and not bullet
        if not bullet and not labelled and joinable:
            last = lines[-1]
            lines[-1] = Line(f"{last.text} {text}", last.section, last.bullet, False)
            continue
        lines.append(Line(text, section, bullet=bool(bullet), heading=False))
        joinable = not labelled
    return lines


def _label_value(posting: str, labels: str) -> str | None:
    """The value of a labelled line, e.g. "**Unternehmen / Company:** Acme AG" → "Acme AG"."""
    for raw in posting.splitlines():
        match = _LABEL.match(raw)
        if match and re.search(rf"\b(?:{labels})\b", match.group(1), re.IGNORECASE):
            value = plain(match.group(2)).strip(" .")
            if value:
                return value
    return None


# ---------------------------------------------------------------- job extraction

_GENDER_TAG = re.compile(
    r"\s*[\(\[]\s*(?:[mwfdx]\s*[/|]\s*){1,3}[mwfdx]\s*[\)\]]|\s*\(all genders\)|"
    r"\s*\((?:gn|m/f/x|f/m/x)\)",
    re.IGNORECASE,
)
_LEGAL = r"(?:GmbH(?: & Co\. KG)?|AG|SE|UG|KG|Ltd\.?|Inc\.?|LLC|B\.V\.|S\.A\.|s\.r\.o\.|Labs)"
_COMPANY_NAME = re.compile(rf"\b((?:[A-ZÄÖÜ][\w&.-]*\s){{1,4}}{_LEGAL})(?!\w)")
_ROLE_WORD = re.compile(
    r"engineer|developer|entwickler|manager|analyst|scientist|designer|consultant|berater|"
    r"architect|specialist|lead\b|intern\b|praktikant|werkstudent|administrator|coordinator|"
    r"officer|assistant|referent|sachbearbeiter|partner\b|recruiter|tester|devops|"
    r"programmer|researcher|director|head of",
    re.IGNORECASE,
)
_JOB_CUES = [
    r"requirements?|anforderungen|qualifications?|must[\s-]have|your profile|(?:dein|ihr) profil",
    r"responsibilit|your tasks|aufgaben|what you(?:'ll| will) do|you will\b",
    r"\bexperience\b|erfahrung|\byears?\b|jahre",
    r"we are looking|we're looking|wir suchen|looking for|join (?:us|our)|\bapply\b|bewirb",
    r"salary|gehalt|benefits|we offer|wir bieten|vacation|urlaub",
    r"\(m/w/d\)|\(w/m/d\)|\(f/m/x\)|\(m/f/d\)|full[\s-]time|vollzeit|teilzeit|part[\s-]time",
    r"skills|kenntnisse|team\b",
]
_CITIES = (
    "Berlin", "Munich", "München", "Hamburg", "Frankfurt", "Cologne", "Köln", "Stuttgart",
    "Düsseldorf", "Leipzig", "Dresden", "Hannover", "Nuremberg", "Nürnberg", "Bonn", "Bremen",
    "Karlsruhe", "Mannheim", "Vienna", "Wien", "Zurich", "Zürich", "Amsterdam", "Prague",
    "Prag", "Paris", "London", "Dublin", "Madrid", "Barcelona", "Lisbon", "Warsaw",
    "Stockholm", "Copenhagen", "Brussels", "Rotterdam", "Basel", "Graz", "Essen", "Dortmund",
)  # fmt: skip
_SENIORITY_TITLE: tuple[tuple[str, str], ...] = (
    (r"\bintern(?:ship)?\b|werkstudent|praktik|working student", "intern"),
    (r"\bjunior\b|\bjr\b|entry[\s-]level|graduate|trainee|berufseinsteiger", "junior"),
    (r"\blead\b|principal|\bstaff\b|head of|teamleit", "lead"),
    (r"\bsenior\b|\bsr\b", "senior"),
    (r"\bmid\b|mid[\s-]level|intermediate", "mid"),
)


def _first_line(posting: str) -> str:
    for raw in posting.splitlines():
        text = plain(_HEADING_LINE.sub(r"\1", raw))
        if text:
            return text
    return ""


def _title_and_company(posting: str) -> tuple[str, str]:
    """The job title and, when the title line names it ("X at Acme"), the company."""
    title = _label_value(posting, "job title|title|position|stelle|stellentitel|role") or ""
    company = ""
    if not title:
        first = _first_line(posting)
        # A prose posting: the title is what stands before the first sentence end.
        head = re.split(r"(?<=[a-z\)])[.!?](?:\s|$)", first, maxsplit=1)[0]
        at = re.match(
            r"^(.{3,80}?)\s+(?:at|bei|@)\s+([A-ZÄÖÜ][\w&.-]*(?:\s[A-ZÄÖÜ][\w&.-]*){0,4})", head
        )
        if at:
            title, company = at.group(1), at.group(2)
        else:
            title = head
    title = _GENDER_TAG.sub("", title).strip(" -–—|:·")
    title = re.split(r"\s[|·]\s", title)[0].strip()
    return clip_words(title, 14)[:120], company.strip(" .,")


def _company(posting: str, from_title: str) -> str:
    """The employer's name as the posting gives it, or "" (never a guess)."""
    labelled = _label_value(posting, "company|unternehmen|employer|arbeitgeber|firma")
    if labelled:
        return re.split(r"\s[|·(]", labelled)[0].strip()
    if from_title:
        return from_title
    for pattern in (
        r"(?:^|\n)\s*#*\s*(?:About|Über|Join)\s+((?:[A-ZÄÖÜ][\w&.-]*\s?){1,4})\s*(?:\n|$)",
        r"\b(?:At|Bei|Join)\s+((?:[A-ZÄÖÜ][\w&.-]*\s?){1,4}?),?\s+(?:we|wir|you|and|as)\b",
    ):
        for match in re.finditer(pattern, posting):
            name = match.group(1).strip(" .,")
            if name.lower() not in ("us", "uns", "the role", "the team", "our team", "our"):
                return name
    if match := _COMPANY_NAME.search(posting):
        return " ".join(match.group(1).split())
    if match := re.search(r"[\w.+-]+@([a-z0-9-]+)\.[a-z.]{2,}", posting, re.IGNORECASE):
        domain = match.group(1)
        if domain.lower() not in ("gmail", "outlook", "yahoo", "example", "web", "gmx"):
            return domain.replace("-", " ").title()
    return ""


def _location(posting: str) -> tuple[str | None, str]:
    """(location, the text around it that may state the remote policy)."""
    labelled = _label_value(posting, "location|standort|ort|arbeitsort|einsatzort|office")
    if labelled:
        place = re.sub(r"\s*[\(\[].*$", "", labelled).strip(" .,;") or None
        return place, labelled
    first = _first_line(posting)
    for city in _CITIES:
        if re.search(rf"\b{city}\b", first):
            return city, first
    for city in _CITIES:
        if match := re.search(rf"\b{city}\b(?:,\s[A-Z][a-z]+)?", posting):
            line = next((ln for ln in posting.splitlines() if city in ln), "")
            return match.group(0), line
    return None, ""


def _remote_policy(posting: str, near_location: str) -> str:
    """ "remote" only when the role can be done fully remotely; "hybrid" and "onsite" when the
    posting says so; otherwise "unknown"."""
    for text in (near_location, posting):
        lowered = text.lower()
        if not lowered:
            continue
        if re.search(r"hybrid", lowered):
            return "hybrid"
        if re.search(r"fully remote|100\s?% remote|remote[\s-](?:first|only)|full remote", lowered):
            return "remote"
        if re.search(r"on[\s-]?site|vor ort|in[\s-]office|präsenz|no remote", lowered):
            return "onsite"
        if text is near_location and re.search(r"\bremote\b", lowered):
            return "remote"
    return "unknown"


def _seniority(title: str, lines: list[Line]) -> str:
    for pattern, level in _SENIORITY_TITLE:
        if re.search(pattern, title, re.IGNORECASE):
            return level
    asked = [
        years
        for line in lines
        if line.section != "other" and re.search(r"experience|erfahrung", line.text, re.IGNORECASE)
        for years in years_in(line.text)
    ]
    if not asked:
        return "unknown"
    most = max(asked)
    return "junior" if most <= 2 else "mid" if most <= 5 else "senior"


def _optional(sentence: str) -> bool:
    return bool(
        _NICE.search(sentence)
        or re.search(r"not required|not a must|kein muss|helpful|hilfreich", sentence, re.I)
    )


def _languages(lines: list[Line]) -> list[LanguageRequirement]:
    """Human languages the posting names, with level and whether they are required."""
    found: dict[str, LanguageRequirement] = {}
    for line in lines:
        if line.heading:
            continue
        for sentence in split_sentences(line.text):
            for name, level in language_levels(sentence).items():
                required = line.section != "nice" and not _optional(sentence)
                known = found.get(name)
                if known is None:
                    found[name] = LanguageRequirement(language=name, level=level, required=required)
                    continue
                better = CEFR_RANK.get(level, 0) > CEFR_RANK.get(known.level, 0)
                found[name] = LanguageRequirement(
                    language=name,
                    level=level if better else known.level,
                    required=known.required or required,
                )
    return list(found.values())


def _visa(posting: str) -> str:
    for raw in posting.splitlines():
        lowered = raw.lower()
        if "visa" not in lowered and "visum" not in lowered and "sponsor" not in lowered:
            continue
        if re.search(
            r"not offered|no visa|cannot|can't|unable|won't|will not|do not|don't|not able|"
            r"kein|nicht|without sponsorship|not available|\bno\b",
            lowered,
        ):
            return "no"
        if re.search(r"sponsor|support|offer|assist|help|unterstütz|yes\b|relocation", lowered):
            return "yes"
    return "unknown"


def _salary(lines: list[Line]) -> str | None:
    for line in lines:
        if phrase := salary_phrase(line.text):
            return phrase
    return None


def _summary(lines: list[Line], title: str, company: str) -> str:
    """Two or three of the posting's own prose sentences (the team, then the role)."""
    prose = [
        sentence
        for line in lines
        if not line.heading and not line.bullet and not _LABEL.match(line.text)
        for sentence in split_sentences(line.text)
        if len(sentence.split()) >= 6
    ]
    tasks = [line.text for line in lines if line.bullet and line.section == "other"]
    picked = prose[:2] or [f"{title} role{f' at {company}' if company else ''}."]
    if len(picked) < 3 and tasks:
        picked.append(f"Main task: {tasks[0].rstrip('.')}.")
    summary = " ".join(picked)
    if len(summary) > SUMMARY_MAX_CHARS:
        summary = summary[:SUMMARY_MAX_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return summary


def looks_like_job_posting(posting: str, title: str) -> bool:
    """True if the text has the marks of a job ad (a recipe or a news article has none)."""
    cues = sum(bool(re.search(pattern, posting, re.IGNORECASE)) for pattern in _JOB_CUES)
    names_role = bool(_ROLE_WORD.search(title))
    return cues >= 3 or (names_role and (cues >= 1 or len(set(terms(posting)) & SKILLS) >= 2))


def extract_job(prompt: Prompt) -> JobPostingExtraction:
    """Fill JobPostingExtraction from the text in `<job_posting>`."""
    posting = prompt.block("job_posting")
    lines = read_lines(posting)
    title, company_in_title = _title_and_company(posting)
    company = _company(posting, company_in_title)
    location, near_location = _location(posting)
    return JobPostingExtraction(
        title=title,
        company=company,
        location=location,
        remote_policy=_remote_policy(posting, near_location),
        seniority=_seniority(title, lines),
        language_requirements=_languages(lines),
        visa_sponsorship=_visa(posting),
        salary_range=_salary(lines),
        summary=_summary(lines, title, company),
        is_job_posting=looks_like_job_posting(posting, title),
    )


# ---------------------------------------------------------------- requirements

_EDUCATION = re.compile(
    r"degree|bachelor|master|phd|diploma|\bbsc\b|\bmsc\b|studium|abschluss|ausbildung|university|"
    r"hochschul",
    re.IGNORECASE,
)
_SOFT = re.compile(
    r"communicat|kommunikati|team ?player|teamfähig|collaborat|proactive|self[\s-]starter|"
    r"selbstständig|eigenverantwort|curious|neugier|ownership|empath|mentor",
    re.IGNORECASE,
)
_LEAD_IN = re.compile(
    r"^(?:and|und|or|oder|also|you (?:have|know|are|bring|should have)|have|know|we expect|"
    r"du (?:hast|bringst|kennst)|sie (?:haben|bringen))\s+",
    re.IGNORECASE,
)


_TRAILING_NOTE = re.compile(
    r"\s+(?:is|are|would be|ist|sind|wäre|wären)\s+(?:a |an |ein |von )?"
    r"(?:big |nice |huge |großes? )?(?:plus|bonus|vorteil|wünschenswert|nice to have)\b.*$",
    re.IGNORECASE,
)


def _clean_item(text: str) -> str:
    text = _TRAILING_NOTE.sub("", _LEAD_IN.sub("", text.strip())).strip(" .;,:")
    if len(text) > MAX_REQUIREMENT_CHARS:
        text = text[:MAX_REQUIREMENT_CHARS].rsplit(" ", 1)[0].rstrip(",;:")
    first = text.split(" ", 1)[0] if text else ""
    if first.islower() and first not in SKILLS:  # "dbt" and "pandas" keep their spelling
        text = text[:1].upper() + text[1:]
    return text


def _split_skills(item: str) -> list[str]:
    """ "Docker and CI/CD (GitHub Actions)" → two items, when every part names a skill.

    A number stays with the part it was written in, and a longer sentence is left whole:
    only short lists of skills are split.
    """
    parts = [p.strip() for p in re.split(r",\s+|\s+(?:and|und|&)\s+|;\s+", item) if p.strip()]
    if len(parts) < 2 or len(parts) > 4:
        return [item]
    if any(len(part.split()) > 4 or not (set(terms(part)) & SKILLS) for part in parts):
        return [item]
    return parts


def _category(text: str) -> str:
    languages = language_levels(text)
    skills = tech_terms(text) - {name.lower() for name in languages}
    if languages and len(skills) <= 1 and not years_in(text):
        return "language"
    if _EDUCATION.search(text):
        return "education"
    if years_in(text):
        return "experience"
    if skills:
        return "skill"
    return "soft_skill" if _SOFT.search(text) else "other"


def _from_sections(lines: list[Line]) -> list[tuple[str, str]]:
    """(text, importance) for the bullets under requirement headings."""
    found: list[tuple[str, str]] = []
    for line in lines:
        if line.heading or not line.bullet or line.section not in ("must", "nice"):
            continue
        importance = "nice" if line.section == "nice" or _optional(line.text) else "must"
        found += [(part, importance) for part in _split_skills(line.text)]
    return found


def _from_prose(lines: list[Line], title: str) -> list[tuple[str, str]]:
    """(text, importance) from a posting without requirement sections: the clauses that name
    a skill or a language. A clause that repeats the job title is not a requirement."""
    found: list[tuple[str, str]] = []
    title_terms = set(terms(title))
    for line in lines:
        if line.heading or line.section == "other":
            continue
        for sentence in split_sentences(line.text):
            for clause in re.split(r",\s+|;\s+|\s+(?:and|und)\s+(?=[a-zäöü])", sentence):
                clause_terms = set(terms(clause))
                if title_terms and title_terms <= clause_terms:
                    continue
                names_skill = clause_terms & SKILLS or language_levels(clause)
                if names_skill and len(clause.split()) <= 20:
                    found.append((clause, "nice" if _optional(clause) else "must"))
    return found


def extract_requirements(prompt: Prompt) -> RequirementList:
    """List the posting's requirements: must-haves first, at most MAX_REQUIREMENTS."""
    posting = prompt.block("job_posting")
    lines = read_lines(posting)
    raw = _from_sections(lines) or _from_prose(lines, _title_and_company(posting)[0])
    seen: set[str] = set()
    requirements: list[ExtractedRequirement] = []
    for text, importance in sorted(raw, key=lambda pair: pair[1] != "must"):
        cleaned = _clean_item(text)
        key = " ".join(terms(cleaned))
        if not cleaned or len(cleaned) < 2 or key in seen:
            continue
        seen.add(key)
        requirements.append(
            ExtractedRequirement(text=cleaned, category=_category(cleaned), importance=importance)
        )
    return RequirementList(requirements=requirements[:MAX_REQUIREMENTS])
