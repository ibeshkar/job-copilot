# What: the offline rules around the drafts: `write_drafts` assembles CV bullets and a cover
#       letter from the approved claims, and `learn_style` / `learn_from_feedback` propose
#       style rules from an edit or from repeated complaints.
# Why: the writer must not be able to add a fact. It only ever places the approved claims'
#      own words between fixed sentences about applying ("Please accept this application
#      …", "Thank you for your time"), so a claim the user removed can't appear and a claim
#      the user corrected appears as corrected. The fact check of the result is a separate
#      rule (app/offline/checking.py) that never looks at how the draft was made.
# Used by: app/offline/model.py, app/offline/checking.py (reading "C1: …" lines).

import re

from app.agent.state import (
    CoverLetter,
    Drafts,
    ProposedStyleRule,
    StyleRuleProposal,
)
from app.offline.text import (
    LANGUAGE_NAMES,
    SKILLS,
    STOPWORDS,
    Prompt,
    canonical,
    clip_words,
    looks_german,
    word_count,
    wordset,
)

NONE_MARKERS = {"(none)", "(none yet)", ""}
UNNAMED_COMPANY = "a company the posting doesn't name"  # app/agent/nodes/drafting.py
MAX_BULLETS = 6
WORDS_PER_CLAIM = 55  # how much of the letter's length one more claim may use
DEFAULT_MAX_WORDS = 280

# ---------------------------------------------------------------- fixed letter sentences
# Sentences about applying, never about the candidate's experience. Two wordings each, so
# a "regenerate" gives a different letter and a banned word can be avoided. The opening
# names the job without "I": a title like "Senior Engineer" in an "I …" sentence would read
# as a statement about the candidate's own level to the fact check.

_OPENINGS = {
    "en": {
        "formal": [
            "Please accept this application for the {title} position{at}.",
            "This letter is an application for the {title} position{at}.",
        ],
        "friendly": [
            "Please consider this application for the {title} role{at}.",
            "This is an application for the {title} role{at}.",
        ],
        "concise": [
            "Application for the {title} role{at}.",
            "This is an application for the {title} role{at}.",
        ],
    },
    "de": {
        "formal": [
            "Bewerbung auf die Stelle {title}{at}.",
            "Dies ist eine Bewerbung um die Position {title}{at}.",
        ],
        "friendly": [
            "Bewerbung als {title}{at}.",
            "Dies ist eine Bewerbung auf die Stelle {title}{at}.",
        ],
        "concise": ["Bewerbung als {title}{at}.", "Bewerbung auf die Stelle {title}{at}."],
    },
}
_BRIDGES = {
    "en": [
        "The points below match what the posting asks for.",
        "The following points relate directly to the requirements of the role.",
    ],
    "de": [
        "Die folgenden Punkte passen zu den Anforderungen der Stelle.",
        "Nachfolgend die Punkte, die zu den Anforderungen der Stelle passen.",
    ],
}
_CLOSINGS = {
    "en": {
        "formal": [
            "I would welcome the opportunity to discuss my application with you. "
            "Thank you for your time.",
            "I would be glad to talk about the role in an interview. Thank you for your time.",
        ],
        "friendly": [
            "I would welcome the chance to talk about the role. Thank you for your time.",
            "I look forward to hearing from you. Thank you for your time and consideration.",
        ],
        "concise": [
            "I would welcome a conversation. Thank you for your time.",
            "Thank you for your time.",
        ],
    },
    "de": {
        "formal": [
            "Über die Einladung zu einem Gespräch freue ich mich. Vielen Dank für Ihre Zeit.",
            "Ich freue mich auf ein persönliches Gespräch. Vielen Dank für Ihre Zeit.",
        ],
        "friendly": [
            "Ich freue mich auf ein Gespräch. Vielen Dank für Ihre Zeit.",
            "Über eine Rückmeldung freue ich mich. Vielen Dank für Ihre Zeit.",
        ],
        "concise": ["Ich freue mich auf ein Gespräch. Vielen Dank.", "Vielen Dank für Ihre Zeit."],
    },
}
_WORDING = {
    "en": {
        "at": " at {company}",
        "facts": [
            "From my background: {claim}.",
            "Also relevant: {claim}.",
            "In addition: {claim}.",
        ],
        "languages": "My languages: {languages}.",
        "subject": "Application: {title}",
        "salutation": "Dear Hiring Team,",
        "named": "Dear {name},",
        "closing": "Kind regards,",
    },
    "de": {
        "at": " bei {company}",
        "facts": [
            "Ich bringe mit: {claim}.",
            "Ebenfalls relevant: {claim}.",
            "Außerdem: {claim}.",
        ],
        "languages": "Meine Sprachen: {languages}.",
        "subject": "Bewerbung: {title}",
        "salutation": "Sehr geehrte Damen und Herren,",
        "named": "Guten Tag {name},",
        "closing": "Mit freundlichen Grüßen",
    },
}
# A claim that only states a language level, e.g. "English: C1 (professional)".
_LANGUAGE_LINE = re.compile(rf"^(?:{'|'.join(LANGUAGE_NAMES.values())}|Deutsch|Englisch)\s*[:(–-]")
_IRREGULAR_PAST = wordset(
    "built led ran wrote made won grew taught held took gave kept sold spent drove began "
    "brought cut drew found got went oversaw rebuilt sent spoke set shipped"
)

# ---------------------------------------------------------------- reading the prompt


def lines_with_ids(block: str) -> dict[str, str]:
    """ "C1: text" lines as {"C1": "text"}; a line without an id continues the one above."""
    found: dict[str, str] = {}
    last = None
    for line in block.splitlines():
        match = re.match(r"^([A-Za-z]{1,3}\d{1,3}): (.*)$", line)
        if match:
            last = match.group(1)
            found[last] = match.group(2).strip()
        elif last is not None and line.strip():
            found[last] = f"{found[last]} {line.strip()}"
    return found


def bulleted(block: str) -> list[str]:
    return [line[2:].strip() for line in block.splitlines() if line.startswith("- ")]


def _quoted(text: str) -> list[str]:
    """Words or phrases in quotes: "Avoid the word 'leverage'" → ["leverage"]."""
    found = re.findall(
        r"[\"“„]([^\"”“]{2,60})[\"”“]|(?<![A-Za-z])['‘]([^'’]{2,60})['’](?![A-Za-z])", text
    )
    return [(double or single).strip() for double, single in found if (double or single).strip()]


def _job_header(job_block: str) -> tuple[str, str, str | None]:
    """(title, company, city and country) from the writer prompt's first line:
    "<title> at <company> (<location>). <summary>"."""
    first = job_block.split("\n", 1)[0]
    match = re.match(r"^(.+?) at (.+?) \(([^()]*)\)\. ", first + " ")
    if not match:
        return clip_words(first, 12), "", None
    title, company, location = (part.strip() for part in match.groups())
    if company == UNNAMED_COMPANY:
        company = ""
    place = location if "," in location and "not stated" not in location else None
    return title, company, place


def _contact_name(job_block: str) -> str | None:
    """A contact person the posting names on a labelled line, else None (never a guess)."""
    match = re.search(
        r"(?:Contact(?: person)?|Your contact|Ansprechpartner(?:in)?|Ansprechperson|"
        r"Hiring manager|Recruiter)\s*:\s*\**\s*"
        r"((?:Dr\. )?[A-ZÄÖÜ][a-zäöüß]+(?:[ -][A-ZÄÖÜ][a-zäöüß]+){1,2})",
        job_block,
    )
    return match.group(1) if match else None


def _basics(block: str) -> tuple[str, str]:
    """(name, languages) from "Name: X. Languages: a, b. Based in / open to: …"."""
    name = re.search(r"Name: (.*?)\. Languages:", block)
    languages = re.search(r"Languages: (.*?)\. Based in", block)
    spoken = languages.group(1).strip() if languages else ""
    return (name.group(1).strip() if name else ""), ("" if spoken == "not stated" else spoken)


def _tone(system: str) -> str:
    line = next((ln for ln in system.splitlines() if ln.startswith("- Tone:")), "").lower()
    if "formal and polite" in line:
        return "formal"
    return "concise" if "direct and short" in line else "friendly"


def _language(system: str, job_block: str) -> str:
    match = re.search(r"^- Language: (.*)$", system, re.MULTILINE)
    wanted = match.group(1).lower() if match else ""
    if re.search(r"german|deutsch", wanted):
        return "de"
    if re.search(r"english|englisch", wanted):
        return "en"
    return "de" if looks_german(job_block) else "en"


def _regenerate(human: str) -> tuple[str, str] | None:
    """(section, instruction) of a "regenerate one section" request, else None."""
    match = re.search(
        r"The candidate wants a new version of the (cover letter|CV bullets) only\. Their\s+"
        r"instruction: (.*?)\s+Follow it unless",
        human,
        re.DOTALL,
    )
    return (match.group(1), match.group(2).strip()) if match else None


# ---------------------------------------------------------------- writing


def _contains(text: str, phrase: str) -> bool:
    pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, phrase.split())) + r"(?!\w)"
    return bool(phrase.strip()) and bool(re.search(pattern, text, re.IGNORECASE))


def _allowed(text: str, banned: list[str]) -> bool:
    return not any(_contains(text, phrase) for phrase in banned)


def _pick(options: list[str], banned: list[str], avoid_text: str, **values: str) -> str:
    """The first wording that uses no banned word and is not in the letter being replaced;
    "" if every wording is banned (then the letter goes without that sentence)."""
    rendered = [option.format(**values) for option in options]
    usable = [text for text in rendered if _allowed(text, banned)]
    fresh = [text for text in usable if text not in avoid_text]
    return (fresh or usable or [""])[0]


def _as_sentence(claim: str, language: str, position: int = 0) -> str:
    """A claim as a letter sentence, in the claim's own words.

    "Built X with Y" → "I built X with Y."; a claim already written as a sentence stays as
    it is; anything else is introduced as a fact from the candidate's background (the
    lead-in changes with the sentence's position, so a letter doesn't repeat one phrase).
    """
    claim = claim.strip().rstrip(".")
    first = claim.split(" ", 1)[0]
    if re.match(r"^(?:I|Ich|My|Mein|Meine)\b", claim):
        return f"{claim}."
    past = first.lower() in _IRREGULAR_PAST or (first.lower().endswith("ed") and len(first) > 4)
    if language == "en" and first[:1].isupper() and first[1:].islower() and past:
        return f"I {first.lower()}{claim[len(first) :]}."
    lead_ins = _WORDING[language]["facts"]
    return lead_ins[position % len(lead_ins)].format(claim=claim)


def _as_bullet(claim: str) -> str:
    text = re.sub(r"^I\s+", "", claim.strip().rstrip("."))
    return text[:1].upper() + text[1:]


def _budget(system: str, style_rules: list[str], instruction: str) -> int:
    match = re.search(r"at most (\d+) words", system)
    words = int(match.group(1)) if match else DEFAULT_MAX_WORDS
    for rule in style_rules:
        if limit := re.search(
            r"(?:under|below|at most|max(?:imum)?|unter|höchstens)\s+(\d{2,3})\s+(?:words|wörter)",
            rule,
            re.I,
        ):
            words = min(words, int(limit.group(1)))
        elif re.search(r"\bshort(?:er)?\b|\bkürzer\b|\bkurz\b", rule, re.I):
            words = min(words, 200)
    if re.search(r"shorter|short|brief|kürzer|kurz|tighter", instruction, re.I):
        words = int(words * 0.6)
    elif re.search(r"longer|more detail|ausführlicher|länger", instruction, re.I):
        words = min(int(words * 1.3), 400)
    return max(words, 60)


def write_drafts(prompt: Prompt) -> Drafts:
    """CV bullets and a cover letter made only of the approved claims and fixed sentences
    about applying. Honours tone, length, language, banned words and checker findings."""
    job_block = prompt.block("job_posting")
    claims_block = prompt.block("approved_claims")
    claims = {} if claims_block.strip() in NONE_MARKERS else lines_with_ids(claims_block)
    rules_block = prompt.get("learned_style_rules")
    style_rules = [] if rules_block.strip() in NONE_MARKERS else bulleted(rules_block)
    findings = [q for line in bulleted(prompt.get("checker_findings")) for q in _quoted(line)[:1]]
    banned = [q for rule in style_rules for q in _quoted(rule)] + findings
    regenerate = _regenerate(prompt.human)
    instruction = regenerate[1] if regenerate else ""
    current = prompt.get("current_drafts")

    language = _language(prompt.system, job_block)
    if re.search(r"\bgerman\b|\bdeutsch\b", instruction, re.I):
        language = "de"
    elif re.search(r"\benglish\b|\benglisch\b", instruction, re.I):
        language = "en"
    tone = _tone(prompt.system)
    if re.search(r"\bformal|förmlich", instruction, re.I):
        tone = "formal"
    elif re.search(r"friendl|warm|casual|locker", instruction, re.I):
        tone = "friendly"
    wording = _WORDING[language]
    title, company, place = _job_header(job_block)
    name, languages = _basics(prompt.get("candidate_basics"))
    at = wording["at"].format(company=company) if company else ""

    usable = {cid: text for cid, text in claims.items() if text and _allowed(text, banned)}
    max_words = _budget(prompt.system, style_rules, instruction)
    opening = _pick(_OPENINGS[language][tone], banned, current, title=title, at=at)
    bridge = _pick(_BRIDGES[language], banned, current) if usable else ""
    closing = _pick(_CLOSINGS[language][tone], banned, current)
    spoken = wording["languages"].format(languages=languages) if languages else ""
    if tone == "concise" or not _allowed(spoken, banned):
        spoken = ""

    fixed = [" ".join(part for part in (opening, bridge) if part), spoken, closing]
    used_words = sum(word_count(part) for part in fixed)
    sentences: list[str] = []
    in_letter: list[str] = []
    for cid, text in list(usable.items())[: max(1, max_words // WORDS_PER_CLAIM)]:
        if spoken and _LANGUAGE_LINE.match(text):
            continue  # the languages sentence says it already; it stays a CV bullet
        sentence = _as_sentence(text, language, len(sentences))
        if sentences and used_words + word_count(sentence) > max_words:
            break
        sentences.append(sentence)
        in_letter.append(cid)
        used_words += word_count(sentence)
    paragraphs = [fixed[0]]
    paragraphs += [" ".join(sentences[i : i + 2]) for i in range(0, len(sentences), 2)]
    paragraphs += [spoken, closing]

    bullet_ids = list(usable)[:MAX_BULLETS]
    bullets = [_as_bullet(usable[cid]) for cid in bullet_ids]
    if regenerate and regenerate[0] == "CV bullets":
        if re.search(r"shorter|short|brief|kürzer|kurz", instruction, re.I):
            bullets = [clip_words(bullet, 14) for bullet in bullets]
        elif all(bullet in current for bullet in bullets):
            bullets = sorted(bullets, key=len)  # a different order: shortest first

    contact = _contact_name(job_block)
    subject = wording["subject"].format(title=title) + (f" – {company}" if company else "")
    return Drafts(
        cv_bullets=bullets,
        cover_letter=CoverLetter(
            recipient_company=company,
            recipient_department=None,
            recipient_city_country=place,
            recipient_name=contact,
            subject=subject,
            salutation=wording["named"].format(name=contact) if contact else wording["salutation"],
            body_paragraphs=[p for p in paragraphs if p],
            closing=wording["closing"],
            sender_name=name,
        ),
        used_claim_ids=list(dict.fromkeys([*in_letter, *bullet_ids])),
    )


# ---------------------------------------------------------------- learning style rules

_WORD = re.compile(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß'-]+")
_THEMES: tuple[tuple[str, str], ...] = (
    (
        r"too long|shorter|lengthy|wordy|long-winded|zu lang|kürzer",
        "Keep it shorter and to the point",
    ),
    (r"generic|vague|clich|buzzword|empty|floskel", "Avoid generic phrases; name concrete work"),
    (r"too formal|stiff|robotic|unnatural|steif", "Use a warmer, more natural tone"),
    (r"too casual|informal|unprofessional|chatty|zu locker", "Use a more formal tone"),
    (r"repeat|repetitive|same as (?:my|the) cv|wiederhol", "Don't repeat the CV; add context"),
    (r"boast|arrogant|exaggerat|overselling|übertrieben", "Use modest wording; don't oversell"),
)


def _words(lines: list[str]) -> list[str]:
    return [word for line in lines for word in _WORD.findall(line)]


def _is_style_word(word: str) -> bool:
    """True for an ordinary word (a candidate for "avoid this word"); False for names,
    tools and numbers, whose removal is a change of content, not of style."""
    lowered = word.lower()
    return (
        len(lowered) >= 5
        and lowered not in STOPWORDS
        and canonical(lowered) not in SKILLS
        and not any(char.isupper() for char in word[1:])
    )


def learn_style(prompt: Prompt) -> StyleRuleProposal:
    """0-3 general style rules from what the candidate removed in an edit.

    A word the candidate deleted (and did not write again) while keeping the sentence
    becomes "Avoid the word '…'". Whole sentences removed without a replacement become one
    rule about length. Additions alone, and changed names, tools or numbers, teach nothing.
    """
    diff = prompt.block("edit_diff")
    existing = prompt.get("existing_rules").lower()
    removed = [line[2:] for line in diff.splitlines() if line.startswith("- ")]
    added = [line[2:] for line in diff.splitlines() if line.startswith("+ ")]
    if not removed:
        return StyleRuleProposal(rules=[])

    added_words = {word.lower() for word in _words(added)}
    added_stems = {canonical(word) for word in added_words}
    rules: list[ProposedStyleRule] = []
    if added:
        seen: set[str] = set()
        for word in _words(removed):
            lowered = word.lower()
            mid_sentence_name = word[:1].isupper() and not any(
                line.startswith(word) for line in removed
            )
            if lowered in added_words or canonical(lowered) in added_stems or lowered in seen:
                continue
            if not _is_style_word(word) or mid_sentence_name or f"'{lowered}'" in existing:
                continue
            seen.add(lowered)
            rules.append(
                ProposedStyleRule(rule=f"Avoid the word '{lowered}'", avoid_phrases=[lowered])
            )
    elif len(removed) >= 2 and "shorter" not in existing:
        rules.append(
            ProposedStyleRule(
                rule="Keep letters shorter: leave out sentences that add no fact",
                avoid_phrases=[],
            )
        )
    return StyleRuleProposal(rules=rules[:3])


def learn_from_feedback(prompt: Prompt) -> StyleRuleProposal:
    """At most one rule, and only from a complaint that at least two comments share."""
    comments = [comment.lower() for comment in bulleted(prompt.block("comments"))]
    existing = prompt.get("existing_rules").lower()
    quoted: dict[str, int] = {}
    for comment in comments:
        for phrase in set(_quoted(comment)):
            quoted[phrase] = quoted.get(phrase, 0) + 1
    for phrase, count in quoted.items():
        if count >= 2 and f"'{phrase}'" not in existing:
            rule = ProposedStyleRule(rule=f"Avoid the word '{phrase}'", avoid_phrases=[phrase])
            return StyleRuleProposal(rules=[rule])
    for pattern, rule_text in _THEMES:
        if sum(bool(re.search(pattern, comment)) for comment in comments) >= 2:
            if rule_text.lower() in existing:
                continue
            return StyleRuleProposal(rules=[ProposedStyleRule(rule=rule_text, avoid_phrases=[])])
    return StyleRuleProposal(rules=[])
