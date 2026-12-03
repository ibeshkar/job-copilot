# What: the offline rules that compare a requirement with the candidate's evidence: search
#       queries (planner and rewriter), evidence grading, the fit assessment and the claim
#       plan. All four rest on one function, `judge(requirement, text)`, which says whether a
#       piece of the candidate's own text really contains what the requirement names.
# Why: this is where honesty is decided. A requirement is "met" only when a retrieved snippet
#      contains its key terms, and the answer cites that snippet's id; a requirement nobody
#      wrote about in the CV is a gap with a question for the user, never a match. Claims are
#      sentences taken from the evidence itself, each with the id of the snippet it came from,
#      so nothing can be claimed that the documents (or the user's confirmed facts) don't say.
# Used by: app/offline/model.py, app/offline/coach.py (evidence for improved answers).

import re
from dataclasses import dataclass

from app.agent.state import (
    ChunkGrade,
    ClaimPlan,
    FitAssessment,
    GradeList,
    MatchClassification,
    PlannedClaim,
    SearchQueries,
    SearchQuery,
)
from app.offline.text import (
    BROADER,
    CEFR_RANK,
    GENERIC,
    STOPWORDS,
    Prompt,
    canonical,
    clip_words,
    content_terms,
    is_negated,
    language_levels,
    overlap,
    phrase_forms,
    positive_terms,
    segments,
    shown_terms,
    tech_terms,
    terms,
    years_in,
)

PROFILE_CHUNK_ID = "profile"  # the id app/agent/nodes/fit.py gives the profile as evidence
SNIPPET_LIMIT = 300  # app/rag/retriever.py cuts snippets here; a longer one ends mid-sentence
MAX_CLAIMS = 8
MAX_CLAIM_WORDS = 25
MAX_CITED = 2
QUOTE_CHARS = 160
YEARS_NEED_PROOF = 3  # from this many years on, the evidence must state a duration

# What a broad term may be searched with: "vector database" → "ChromaDB pgvector …".
NARROWER: dict[str, list[str]] = {}
for _specific, _broader in BROADER.items():
    for _term in _broader:
        NARROWER.setdefault(_term, []).append(_specific)

_ANY_OF = re.compile(r"\bor\b|\boder\b|e\.g\.|z\.\s?b\.|such as|for example|\bwie\b|similar", re.I)
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß][\w+#./-]*")


# ---------------------------------------------------------------- judging one text


@dataclass(frozen=True)
class Support:
    """How far one text of the candidate supports one requirement."""

    level: str  # "full", "partial" or "none"
    score: float  # 0..1, for the evidence grader
    matched: frozenset[str]
    missing: frozenset[str]
    note: str = ""  # why a full term match still counts as partial (level, years)


NO_SUPPORT = Support("none", 0.0, frozenset(), frozenset())


def key_terms(requirement: str) -> set[str]:
    """The terms evidence must contain: the skills a requirement names, or, if it names
    none, its content words."""
    return tech_terms(requirement) or content_terms(requirement)


def _language_shortfall(requirement: str, text: str) -> str:
    """ "German A2, asked C1" if the text states a lower level than the requirement asks."""
    have = language_levels(text)
    for language, needed in language_levels(requirement).items():
        level = have.get(language, "unknown")
        if needed in CEFR_RANK and level in CEFR_RANK and CEFR_RANK[level] < CEFR_RANK[needed]:
            return f"{language} {level}, asked {needed}"
    return ""


def _years_shortfall(requirement: str, text: str) -> str:
    asked = max(years_in(requirement), default=0)
    if not asked:
        return ""
    stated = max(years_in(text), default=0)
    if stated and stated < asked:
        return f"{stated} years shown, {asked}+ asked"
    if not stated and asked >= YEARS_NEED_PROOF:
        return f"the evidence doesn't say how long ({asked}+ years asked)"
    return ""


def judge(requirement: str, text: str) -> Support:
    """Does `text` (a snippet or one sentence of the candidate's) show the requirement?

    full: every key term is there (one of them is enough for "X or Y" / "e.g." lists).
    partial: some key terms, or all of them but with a lower language level or fewer years.
    A line in which the candidate says they do NOT have something counts for nothing.
    """
    wanted = key_terms(requirement)
    if not wanted:
        return NO_SUPPORT
    shown = positive_terms(text)
    matched = wanted & shown
    if not matched:
        return NO_SUPPORT
    share = len(matched) / len(wanted)
    any_of = bool(_ANY_OF.search(requirement))
    complete = share >= 0.5 if any_of else share == 1.0
    if not tech_terms(requirement):
        # Plain wording ("led a team", "career changers"): most of the words must be there.
        complete = share >= 0.6
        if not complete and share < 0.34:
            return NO_SUPPORT
    missing = frozenset() if complete else frozenset(wanted - matched)
    if not complete:
        return Support("partial", 0.5, frozenset(matched), missing)
    note = _language_shortfall(requirement, text) or _years_shortfall(requirement, text)
    if note:
        return Support("partial", 0.5, frozenset(matched), missing, note)
    score = 0.8 + 0.2 * overlap(content_terms(requirement), shown)
    return Support("full", round(score, 2), frozenset(matched), missing)


def quotable(snippet: str) -> list[str]:
    """The complete sentences and bullet items of a snippet that say something positive.

    A snippet cut at the retriever's limit ends mid-sentence, and one that starts with a
    lower-case letter starts mid-sentence: those pieces are left out, so nothing is quoted
    or claimed from half a sentence.
    """
    parts = segments(snippet)
    if parts and len(snippet) >= SNIPPET_LIMIT - 2 and parts[-1][-1] not in ".!?)":
        parts = parts[:-1]
    if parts and snippet.lstrip()[:1].islower():
        parts = parts[1:]
    return [part for part in parts if len(part.split()) >= 3 and not is_negated(part)]


def best_quote(requirement: str, snippet: str) -> str:
    """The sentence of the snippet that says most about the requirement, shortened."""
    wanted = key_terms(requirement)
    parts = quotable(snippet) or [" ".join(snippet.split())]
    best = max(parts, key=lambda part: len(wanted & shown_terms(part)))
    return best if len(best) <= QUOTE_CHARS else best[:QUOTE_CHARS].rsplit(" ", 1)[0] + "…"


def surface_forms(text: str) -> dict[str, str]:
    """Each term of a text with the word it was written as: {"kubernetes": "Kubernetes"}."""
    forms: dict[str, str] = {}
    for word in _WORD.findall(text):
        cleaned = word.strip("./-")
        for term in terms(cleaned):
            forms.setdefault(term, cleaned)
    for term, written in phrase_forms(text).items():  # "Jetpack Compose", not its token
        forms[term] = written
    for term in terms(text):
        forms.setdefault(term, term)
    return forms


def named(requirement: str, wanted: frozenset[str] | set[str]) -> str:
    """The wanted terms as the requirement wrote them, e.g. "Kubernetes, MLOps"."""
    forms = surface_forms(requirement)
    names = [forms.get(term, term) for term in terms(requirement) if term in wanted]
    return ", ".join(dict.fromkeys(names)) or requirement


# ---------------------------------------------------------------- parsing the prompt blocks


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_name: str
    snippet: str


@dataclass
class Entry:
    """One requirement as a prompt shows it, with the chunks listed under it."""

    requirement_id: str
    text: str
    tags: tuple[str, ...]  # what stands in brackets after the id: ("must",), ("must", "met")
    chunks: list[Chunk]


_ENTRY = re.compile(r"^(?:Requirement )?([A-Za-z]{1,3}\d{1,3})(?: \(([^)]*)\))?: (.*)$")
_CHUNK = re.compile(r"^\s*\[(?:chunk_id=)?([^\]]+)\] \((.*?)\) (.*)$")


def read_entries(block: str) -> list[Entry]:
    """Read "R1 (must): text" lines and the "[chunk] (file) snippet" lines under each.

    A snippet may span several lines; lines that are neither a requirement nor a new chunk
    belong to the chunk above them.
    """
    entries: list[Entry] = []
    snippet_lines: list[str] | None = None
    current: tuple[str, str] | None = None

    def close() -> None:
        nonlocal snippet_lines, current
        if current is not None and snippet_lines is not None and entries:
            entries[-1].chunks.append(Chunk(current[0], current[1], "\n".join(snippet_lines)))
        snippet_lines, current = None, None

    for line in block.splitlines():
        if entry := _ENTRY.match(line):
            close()
            tags = tuple(tag.strip() for tag in (entry.group(2) or "").split(",") if tag.strip())
            entries.append(Entry(entry.group(1), entry.group(3).strip(), tags, []))
        elif (chunk := _CHUNK.match(line)) and entries:
            close()
            current, snippet_lines = (chunk.group(1), chunk.group(2)), [chunk.group(3)]
        elif snippet_lines is not None:
            snippet_lines.append(line)
    close()
    return entries


def read_chunks(block: str) -> list[Chunk]:
    """Read a flat evidence block: "[id] (file) snippet" items, snippets may span lines."""
    chunks: list[Chunk] = []
    for line in block.splitlines():
        if match := _CHUNK.match(line):
            chunks.append(Chunk(match.group(1), match.group(2), match.group(3)))
        elif chunks:
            last = chunks[-1]
            chunks[-1] = Chunk(last.chunk_id, last.doc_name, f"{last.snippet}\n{line}")
    return chunks


# ---------------------------------------------------------------- search queries


def _query_words(requirement: str) -> list[str]:
    """The requirement's own telling words, as written, without filler."""
    words = []
    for word in _WORD.findall(requirement):
        cleaned = word.strip("./-")
        lowered = cleaned.lower()
        if lowered in STOPWORDS or canonical(lowered) in GENERIC or len(cleaned) < 2:
            continue
        words.append(cleaned)
    return list(dict.fromkeys(words))


def _related(requirement: str) -> list[str]:
    """Tools and narrower skills that would show the requirement in a CV."""
    related: list[str] = []
    for term in terms(requirement):
        related += NARROWER.get(term, [])[:4]
    return list(dict.fromkeys(related))


def plan_queries(prompt: Prompt) -> SearchQueries:
    """One query per requirement: its telling words plus two related tools."""
    queries = []
    for entry in read_entries(prompt.block("requirements")):
        words = _query_words(entry.text)[:8] + _related(entry.text)[:2]
        queries.append(
            SearchQuery(requirement_id=entry.requirement_id, query=" ".join(words) or entry.text)
        )
    return SearchQueries(queries=queries)


def rewrite_queries(prompt: Prompt) -> SearchQueries:
    """A different query for each failed search: related tools and the kind of work where
    the skill would show up, instead of the requirement's own words again."""
    queries = []
    for line in prompt.block("failed_searches").splitlines():
        head, _, previous = line.partition(" | previous query: ")
        entry = _ENTRY.match(head)
        if not entry:
            continue
        related = _related(entry.group(3))[:6]
        words = [*related, "project", "built", "used", *_query_words(entry.group(3))[:3]]
        query = " ".join(dict.fromkeys(words))
        if query.strip().lower() == previous.strip().lower():
            query = f"{query} work experience"
        queries.append(SearchQuery(requirement_id=entry.group(1), query=query))
    return SearchQueries(queries=queries)


# ---------------------------------------------------------------- evidence grading


def grade_evidence(prompt: Prompt) -> GradeList:
    """One grade per (requirement, chunk) pair: relevant only if the chunk contains terms
    of the requirement; 1.0-ish for a full match, 0.5 for a partial one."""
    grades = []
    for entry in read_entries(prompt.block("candidate_evidence")):
        for chunk in entry.chunks:
            support = judge(entry.text, chunk.snippet)
            grades.append(
                ChunkGrade(
                    requirement_id=entry.requirement_id,
                    chunk_id=chunk.chunk_id,
                    relevant=support.level != "none",
                    score=support.score,
                )
            )
    return GradeList(grades=grades)


# ---------------------------------------------------------------- fit assessment


def _profile_chunk(profile_block: str) -> Chunk | None:
    match = re.match(r"^\[([^\]]+)\] (.*)$", profile_block.strip(), re.DOTALL)
    return Chunk(match.group(1), "Your profile", match.group(2)) if match else None


def _classify(entry: Entry, profile: Chunk | None) -> MatchClassification:
    """Status, cited chunk ids and explanation for one requirement."""
    chunks = list(entry.chunks)
    if profile is not None and language_levels(entry.text):
        chunks.append(profile)  # the profile lists the user's languages and levels
    judged = [(judge(entry.text, chunk.snippet), chunk) for chunk in chunks]
    judged = [(support, chunk) for support, chunk in judged if support.level != "none"]
    judged.sort(key=lambda pair: -pair[0].score)  # stable: the retriever's order breaks ties
    full = [(s, c) for s, c in judged if s.level == "full"]
    wanted = frozenset(key_terms(entry.text))

    if full:
        cited = full[:MAX_CITED]
        support, chunk = cited[0]
        quote = best_quote(entry.text, chunk.snippet)
        return MatchClassification(
            requirement_id=entry.requirement_id,
            status="met",
            supporting_chunk_ids=[c.chunk_id for _, c in cited],
            explanation=f'{chunk.doc_name} shows {named(entry.text, support.matched)}: "{quote}"',
            honest_positioning=None,
        )
    if judged:
        cited = judged[:MAX_CITED]
        support, chunk = cited[0]
        covered = frozenset().union(*(s.matched for s, _ in cited))
        open_terms = wanted - covered
        if support.note:
            gap = support.note
        elif open_terms:
            gap = f"nothing about {named(entry.text, open_terms)}"
        else:
            gap = "no single passage that shows all of it"
        have = named(entry.text, covered)
        return MatchClassification(
            requirement_id=entry.requirement_id,
            status="partial",
            supporting_chunk_ids=[c.chunk_id for _, c in cited],
            explanation=f"{chunk.doc_name} shows {have}, but {gap}.",
            honest_positioning=(
                f"I can show {have} from my own work; beyond that ({gap}) I would say "
                "openly where I stand and how I am building it up."
            ),
        )
    asked = named(entry.text, wanted)
    return MatchClassification(
        requirement_id=entry.requirement_id,
        status="missing",
        supporting_chunk_ids=[],
        explanation=f"No evidence for {asked} in your documents.",
        honest_positioning=(
            f"My documents don't show {asked}; if I have used it I should add a concrete "
            "example, otherwise I would name it as something I still need to learn."
        ),
    )


def _deal_breaker_hits(profile_block: str, job_summary: str) -> list[str]:
    """Deal-breakers the posting clearly conflicts with (when in doubt: none)."""
    match = re.search(r"Deal-breakers: (.*?)\.?\s*$", profile_block.strip(), re.DOTALL)
    if not match or match.group(1).strip().lower() in ("none", ""):
        return []
    job_terms = set(terms(job_summary))
    onsite = bool(re.search(r"\(onsite\)", job_summary))
    hits = []
    for item in (part.strip() for part in match.group(1).split(",")):
        wanted = content_terms(item)
        about_office = bool(re.search(r"on[\s-]?site|office|no remote|commut", item, re.I))
        if item and ((about_office and onsite) or (wanted and wanted <= job_terms)):
            hits.append(item)
    return hits


def _questions(entries: list[Entry], matches: list[MatchClassification]) -> list[str]:
    """2-4 questions for the employer, the open must-haves first."""
    by_id = {entry.requirement_id: entry for entry in entries}
    questions = []
    for match in matches:
        entry = by_id[match.requirement_id]
        if match.status == "met" or "must" not in entry.tags:
            continue
        topic = clip_words(entry.text, 10)
        if match.status == "missing":
            questions.append(
                f'How important is "{topic}" in the first months, and is there room to learn it '
                "on the job?"
            )
        else:
            questions.append(f'What level of "{topic}" do you expect on day one?')
        if len(questions) == 2:
            break
    questions += [
        "What would a successful first six months in this role look like?",
        "How is the team organised, and who would I work with most closely?",
    ]
    return questions[:4]


def _strengths(entries: list[Entry], matches: list[MatchClassification]) -> str:
    by_id = {entry.requirement_id: entry for entry in entries}
    met = [m for m in matches if m.status == "met"]
    partial = sum(m.status == "partial" for m in matches)
    missing = sum(m.status == "missing" for m in matches)
    count = f"{len(met)} of {len(matches)} requirements are backed by your documents"
    if not met:
        return (
            f"None of the {len(matches)} requirements is fully backed by your documents yet. "
            f"{partial} are partly covered and {missing} have no evidence."
        )
    musts = [m for m in met if "must" in by_id[m.requirement_id].tags] or met
    best = "; ".join(clip_words(by_id[m.requirement_id].text, 8) for m in musts[:3])
    return (
        f"Strongest matches: {best}. {count}, each with a quoted source; "
        f"{partial} are partly covered and {missing} have no evidence."
    )


def assess_fit(prompt: Prompt) -> FitAssessment:
    """Classify every requirement from the evidence listed under it, and nothing else."""
    entries = read_entries(prompt.block("candidate_evidence"))
    listed = {entry.requirement_id for entry in entries}
    # A requirement that somehow has no evidence section is still answered (as missing).
    entries += [
        e for e in read_entries(prompt.block("requirements")) if e.requirement_id not in listed
    ]
    profile_block = prompt.get("candidate_profile")
    profile = _profile_chunk(profile_block)
    matches = [_classify(entry, profile) for entry in entries]
    return FitAssessment(
        matches=matches,
        strengths_summary=_strengths(entries, matches),
        questions_to_ask_employer=_questions(entries, matches),
        deal_breaker_hits=_deal_breaker_hits(profile_block, prompt.get("job_posting")),
    )


# ---------------------------------------------------------------- claims


# A sentence that reports something the candidate did ("Built …", "I automated …") reads
# better as a claim than a list of skills; among equally good sentences it goes first.
_REPORTS_WORK = re.compile(
    r"^(?:I |Ich )|^[A-Z][a-z]+ed\b|^(?:Built|Led|Ran|Wrote|Made|Won|Grew|Taught|Held|Set)\b"
)


def _claim_text(segment: str) -> str:
    return clip_words(segment.strip(), MAX_CLAIM_WORDS).rstrip(" .;,")


def plan_claims(prompt: Prompt) -> ClaimPlan:
    """Claims taken sentence by sentence from the evidence, one per covered requirement.

    For every requirement that is not "missing" (must-haves first), the evidence sentence
    that supports it best becomes a claim and cites the snippet it stands in. A requirement
    without such a sentence gets no claim, so a gap can't turn into a statement.
    """
    chunks = read_chunks(prompt.block("candidate_evidence"))
    candidates = [(chunk, part) for chunk in chunks for part in quotable(chunk.snippet)]
    entries = [
        entry for entry in read_entries(prompt.block("requirements")) if "missing" not in entry.tags
    ]
    entries.sort(key=lambda entry: ("must" not in entry.tags, "met" not in entry.tags))

    claims: list[PlannedClaim] = []
    used: set[str] = set()
    for entry in entries:
        ranked = sorted(
            ((judge(entry.text, part), index) for index, (_, part) in enumerate(candidates)),
            key=lambda pair: (
                -pair[0].score,
                not _REPORTS_WORK.match(candidates[pair[1]][1]),
                pair[1],
            ),
        )
        for support, index in ranked:
            chunk, part = candidates[index]
            key = " ".join(part.lower().split())
            if support.level == "none":
                break
            if key in used:
                # The sentence already stands as a claim and covers this requirement too.
                break
            used.add(key)
            claims.append(PlannedClaim(text=_claim_text(part), evidence_ids=[chunk.chunk_id]))
            break
        if len(claims) == MAX_CLAIMS:
            break
    return ClaimPlan(claims=claims)
