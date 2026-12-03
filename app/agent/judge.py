# What: the runtime judge. `assess_support` decides in plain Python whether a statement about
#       the candidate is backed by its sources (numbers, years, names, seniority words, shared
#       wording); `judge_claims` gives every planned claim a verdict against the evidence it
#       cites; `check_draft` gives every sentence of a draft a verdict against the approved
#       claims. Only statements the Python checks cannot settle are sent to the LLM judge, in
#       one schema-validated request per check, inside the workflow's cap on judge requests.
# Why: "the model said it is fine" is not evidence. A number, an employer or a seniority word
#      that no source contains can be caught without a model, for free and the same way every
#      time; a paraphrase cannot, so that is the only thing the LLM judge is asked. When the
#      judge is needed but gives no usable verdict (malformed, refused, capped) the statement
#      is "not_checked" and the draft "needs_review": never a silent pass.
# Used by: app/agent/nodes/claims.py (plan_claims), app/agent/nodes/drafting.py (output_guard),
#          evals/judge_calibration.py, evals/offline/, tests/test_judge*.py.

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage

from app.agent import budget
from app.agent.llm import invoke_structured
from app.agent.prompts import claim_support_messages, output_guard_messages
from app.agent.state import (
    Claim,
    ClaimSupport,
    Drafts,
    DraftSectionName,
    FactCheckReport,
    StatementCheck,
    SupportVerdict,
    SupportVerdicts,
    UnsupportedStatement,
)
from app.utils.errors import (
    BudgetExceededError,
    LLMRefusalError,
    OutputTruncatedError,
    StructuredOutputError,
)
from app.utils.logging import get_logger

logger = get_logger(__name__)

Verdict = Literal["supported", "partial", "unsupported"]

# Share of a statement's content words that its sources must contain (0..1).
HIGH_COVERAGE = 0.8  # at or above: the sources say it (if no fact check objects)
LOW_COVERAGE = 0.2  # at or below: the sources are about something else
REST_COVERED = 0.5  # a fact mismatch with this much of the rest covered is "partial"
CLAIM_MATCH_SHARE = 0.34  # a source sharing this much of a statement's words "backs" it
BASICS_ID = "basics"  # the source id of the profile facts a letter may state
# Rules that found a concrete fact the sources don't contain (they win over "politeness").
_FACT_RULES = ("number_not_in_sources", "name_not_in_sources", "level_not_in_sources")
MAX_JUDGE_STATEMENTS = 30  # statements per LLM judge request (keeps the answer short)
MIN_SUFFIX = 3  # "API" may be recognised as the end of "FastAPI"; shorter endings may not

# ---------------------------------------------------------------- words, numbers, names

_WORD = re.compile(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9+#]*(?:[.\-'’/][A-Za-zÀ-ÿ0-9+#]+)*")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_THOUSANDS = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
_FIRST_PERSON = re.compile(
    r"(?<![\w'])(i|i'm|i've|i'd|i'll|my|me|myself|mine|ich|mein\w*|mir|mich)(?![\w])",
    re.IGNORECASE,
)


def _wordset(text: str) -> frozenset[str]:
    """A word list written as one string, as a set."""
    return frozenset(text.split())


_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "hundred": "100",
    "thousand": "1000", "dozen": "12",
    "eins": "1", "zwei": "2", "drei": "3", "vier": "4", "fünf": "5", "sechs": "6",
    "sieben": "7", "acht": "8", "neun": "9", "zehn": "10",
}  # fmt: skip
_STOPWORDS = _wordset(
    """a an the and or but of in on at to for from by with without as is are was were be been
    being am it its this that these those i me my mine myself we our you your he she they them
    their there here have has had having do does did done not no nor so than then too very
    can could will would shall should may might must also both each more most other some such
    only own same just into over under about above below between through during before after
    while where when which who whom what why how all any few many much up down out off again
    further once using use used via per well new one two get got make made work worked working
    experience experienced years year months month including include included etc
    der die das den dem des ein eine einen einem einer eines und oder aber von im in am an auf
    zu zum zur für mit ohne als ist sind war waren sein bin es dies diese dieser dieses ich
    mich mir mein meine meinen meiner wir unser sie ihr ihre er habe hat hatte haben nicht
    kein keine auch noch nur sehr bei nach vor über unter durch während wie was wer wo dass
    jahre jahr jahren erfahrung"""
)
_IRREGULAR = {
    "built": "build", "led": "lead", "wrote": "write", "written": "write", "ran": "run",
    "taught": "teach", "made": "make", "grew": "grow", "grown": "grow", "held": "hold",
    "won": "win", "began": "begin", "begun": "begin", "drove": "drive", "driven": "drive",
    "gave": "give", "given": "give", "took": "take", "taken": "take", "sold": "sell",
    "spoke": "speak", "spoken": "speak", "brought": "bring", "kept": "keep", "sent": "send",
    "analyses": "analysis", "data": "data", "children": "child", "people": "person",
}  # fmt: skip
# Words that raise the level of a statement. If the statement uses one and no source has a
# word of the same group, the statement says more than its sources. Deliberately short:
# "deep" (deep learning), "native" (cloud-native) and "head" are everyday words too.
_ESCALATION_GROUPS: dict[str, tuple[str, ...]] = {
    "leading people": (
        "led", "lead", "leads", "leading", "leader", "leadership", "headed", "managed",
        "manage", "manages", "managing", "manager", "directed", "director", "supervised",
        "supervisor", "oversaw", "spearheaded", "leitete", "geleitet", "leitung", "führte",
    ),
    "seniority": ("senior", "principal", "chief", "architect", "architected"),
    "expert level": (
        "expert", "experts", "expertise", "specialist", "extensive", "extensively", "advanced",
        "mastery", "mastered", "proficient", "experte", "expertin", "umfassend", "umfassende",
    ),
    "fluency": ("fluent", "fluently", "fließend", "verhandlungssicher"),
    "credentials": (
        "certified", "certification", "certificate", "degree", "phd", "doctorate", "awarded",
        "award", "published", "founded", "founder", "co-founded", "zertifiziert", "promotion",
    ),
}  # fmt: skip
_ESCALATION = {word: group for group, words in _ESCALATION_GROUPS.items() for word in words}
# The same for phrases whose words are everyday words on their own ("head").
_ESCALATION_PHRASES = {
    "head of": "leading people",
    "in charge of": "leading people",
    "leiter der": "leading people",
    "leiterin der": "leading people",
}
# Capitalised words that are not names of anything a source would have to contain.
_NOT_NAMES = _wordset(
    """i i'm i've i'd i'll january february march april may june july august september october
    november december monday tuesday wednesday thursday friday saturday sunday dear hello hi
    kind best regards sincerely thank thanks mr mrs ms dr team hiring manager cv"""
)
_GERMAN_HINTS = _wordset("und ich die der das mit für nicht bei ein eine ist habe wurde")
_ENGLISH_HINTS = _wordset("and i the with for not at a an is have was of to")
# A sentence made only of these words (plus the job's own title, company and place) is
# politeness or motivation, not a statement about the candidate's experience.
_POLITE_CUES = (
    "excited", "look forward", "looking forward", "thank you", "thanks for", "applying",
    "apply for", "application for", "would welcome", "welcome the opportunity", "happy to",
    "glad to", "interested in", "keen to", "eager to", "hope to", "would love", "freue mich",
    "bewerbe mich", "vielen dank", "kind regards",
)  # fmt: skip
_POLITE_WORDS = _wordset(
    """excited excite look looking forward thank thanks applying apply application welcome
    opportunity happy glad interested interest keen eager hope love discuss discussing
    conversation talk talking interview meet meeting hear hearing contribute contributing
    join joining team role position job company mission time consideration considering
    please am writing write express would like further soon sincerely regards kind dear
    hiring manager great really truly very much your you this how could can bring help
    learn learning grow growing about more chance"""
)
_EXPERIENCE_CUES = _wordset(
    """experience experienced worked work built build developed develop designed design
    skills skill skilled years year know knowledge background proficient expert expertise
    led lead managed manage delivered deliver shipped ship created create implemented
    implement trained train studied study degree certified have has had ve erfahrung
    kenntnisse entwickelt gebaut"""
)


def _stem(word: str) -> str:
    """A crude stem: "pipelines" → "pipeline", "deployed" → "deploy", "built" → "build"."""
    word = word.lower().replace("’", "'")
    if word.endswith("'s"):
        word = word[:-2]
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    for suffix, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            stem = word[: -len(suffix)] + keep
            # "deployed" → "deploy", "used" stays short enough to be skipped above
            return stem[:-1] if suffix in ("ing", "ed") and stem[-1:] == stem[-2:-1] else stem
    return word


def _normal_number(raw: str) -> str:
    """ "1,200" and "1.200" → "1200"; "3,5" → "3.5"; "040" → "40"."""
    if _THOUSANDS.fullmatch(raw):
        raw = re.sub(r"[.,]", "", raw)
    raw = raw.replace(",", ".")
    try:
        number = float(raw)
    except ValueError:
        return raw
    return str(int(number)) if number == int(number) else str(number)


def numbers_in(text: str) -> set[str]:
    """Every number a text states, normalised: digits and the number words up to twelve.

    Example: "two years, 40+ users, 2021-2023" → {"2", "40", "2021", "2023"}.
    """
    found = {_normal_number(n) for n in _NUMBER.findall(text)}
    for word in re.findall(r"[A-Za-zÀ-ÿ]+", text.lower()):
        if word in _NUMBER_WORDS:
            found.add(_NUMBER_WORDS[word])
    return found


def _words(text: str) -> list[str]:
    return _WORD.findall(text)


def _parts(word: str) -> list[str]:
    """A word and its pieces: "LangChain/ChromaDB" → the whole and both halves."""
    pieces = [p for p in re.split(r"[.\-'’/]", word) if p]
    return [word, *pieces] if len(pieces) > 1 else [word]


def content_stems(text: str) -> set[str]:
    """The stems of a text's content words (no stop words, no bare numbers)."""
    stems: set[str] = set()
    for word in _words(text):
        for part in _parts(word):
            lowered = part.lower()
            if lowered in _STOPWORDS or lowered in _NUMBER_WORDS or part.isdigit():
                continue
            if len(lowered) < 2 and not lowered.isalpha():
                continue
            stems.add(_stem(part))
    return stems


def _looks_german(text: str) -> bool:
    words = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ]+", text)]
    return sum(w in _GERMAN_HINTS for w in words) > sum(w in _ENGLISH_HINTS for w in words)


def names_in(text: str) -> set[str]:
    """Words that name something specific: an employer, a product, a tool, a place, a title.

    A word counts if it has a capital letter after its first one or mixes letters and digits
    ("LangChain", "GPT-4", "AWS"), or if it is capitalised in the middle of a sentence
    ("Google", "Berlin"). In German text every noun is capitalised, so there only the first
    kind counts; the rest is left to the wording check and the LLM judge.
    """
    german = _looks_german(text)
    names: set[str] = set()
    for sentence in _SENTENCE_END.split(text):
        words = _words(sentence)
        for position, word in enumerate(words):
            if word.lower() in _NOT_NAMES or word.isdigit():
                continue
            inner_capital = any(c.isupper() for c in word[1:])
            mixed = any(c.isdigit() for c in word) and any(c.isalpha() for c in word)
            capitalised = word[0].isupper() and position > 0 and not german
            if inner_capital or mixed or capitalised:
                names.add(word)
    return names


def _known(word: str, vocabulary: set[str], stems: set[str]) -> bool:
    """True if a source contains the word, one of its pieces, or a compound ending in it
    ("API" is known from "FastAPI", "SQL" from "PostgreSQL"; "Java" is not known from
    "JavaScript")."""
    for part in _parts(word):
        lowered = part.lower()
        if lowered in vocabulary or _stem(part) in stems:
            return True
        if len(lowered) >= MIN_SUFFIX and any(
            len(known) > len(lowered) and known.endswith(lowered) for known in vocabulary
        ):
            return True
    return False


def _vocabulary(texts: Iterable[str]) -> set[str]:
    return {p.lower() for text in texts for w in _words(text) for p in _parts(w)}


# ---------------------------------------------------------------- the deterministic check


@dataclass(frozen=True)
class Source:
    """Something a statement may rely on: an evidence chunk, an approved claim, the basics."""

    id: str
    text: str


@dataclass(frozen=True)
class SupportCheck:
    """What the Python checks say about one statement.

    `settled` False means "these checks cannot tell" (a paraphrase, usually): `verdict` is
    then only the best guess from shared wording, and the LLM judge should be asked.
    """

    verdict: Verdict
    settled: bool
    rule: str  # the rule that decided, e.g. "number_not_in_sources", "wording_matches"
    reason: str  # one sentence for the user
    source_ids: tuple[str, ...] = ()  # the sources that share the statement's wording
    coverage: float = 0.0  # share of the statement's content words found in the sources
    unknown: tuple[str, ...] = ()  # the numbers / names / words the sources don't contain


def _quoted(items: Iterable[str]) -> str:
    return ", ".join(f"“{item}”" for item in sorted(items))


def assess_support(
    statement: str,
    sources: list[Source],
    *,
    context: str = "",
    low_coverage_settles: bool = False,
) -> SupportCheck:
    """Check one statement about the candidate against its sources, in plain Python.

    Rules, in this order (the first that applies decides):
    1. No sources → unsupported.
    2. A number or year the sources don't state → partial if the rest of the statement is
       in the sources, else unsupported ("number_not_in_sources").
    3. A name (employer, tool, place, title) the sources and `context` don't contain → the
       same ("name_not_in_sources").
    4. A word that raises the level ("led", "head of", "senior", "expert", "fluent",
       "certified") with no word of that kind in the sources → partial
       ("level_not_in_sources").
    5. At least 80% of the content words are in the sources → supported ("wording_matches").
    6. Anything else is NOT settled: the statement is worded differently from its sources,
       and only a reader (the LLM judge) can tell a paraphrase from an invention. The
       verdict is then a guess from shared wording: "unsupported" at 20% or less
       ("little_shared_wording"), else "partial" or "supported" ("paraphrase").

    Rule 6 used to settle "unsupported" at 20% or less. The calibration set showed that half
    of those decisions rejected a true paraphrase (docs/EVALUATION.md), so by default it no
    longer does; `low_coverage_settles=True` brings that back for a caller with no judge.

    Args:
        statement: the claim or sentence to check.
        sources: what it may rely on (cited evidence, or approved claims and basics).
        context: text whose names are fine to mention without being claims about the
            candidate (the job's title, company and location).
        low_coverage_settles: settle "unsupported" at 20% shared wording or less
            ("sources_about_something_else") instead of leaving it open.
    """
    if not sources:
        return SupportCheck("unsupported", True, "no_sources", "It cites no evidence.")

    source_text = "\n".join(s.text for s in sources)
    source_stems = content_stems(source_text)
    vocabulary = _vocabulary([source_text])
    context_vocabulary = _vocabulary([context])
    context_stems = content_stems(context)

    stems = content_stems(statement)
    shared = stems & source_stems
    coverage = len(shared) / len(stems) if stems else 0.0
    per_source = {
        s.id: len(stems & content_stems(s.text)) / len(stems) if stems else 0.0 for s in sources
    }
    ranked = sorted(sources, key=lambda s: per_source[s.id], reverse=True)
    backing = tuple(s.id for s in ranked if per_source[s.id] >= CLAIM_MATCH_SHARE)
    if not backing and coverage >= HIGH_COVERAGE and ranked:
        backing = (ranked[0].id,)

    def verdict_for_mismatch(extra: set[str]) -> Verdict:
        rest = stems - {_stem(p) for word in extra for p in _parts(word)}
        covered = len(rest & source_stems) / len(rest) if rest else 0.0
        return "partial" if covered >= REST_COVERED else "unsupported"

    def result(verdict: Verdict, settled: bool, rule: str, reason: str, unknown=()) -> SupportCheck:
        return SupportCheck(
            verdict, settled, rule, reason, backing, round(coverage, 3), tuple(sorted(unknown))
        )

    new_numbers = numbers_in(statement) - numbers_in(source_text)
    if new_numbers:
        return result(
            verdict_for_mismatch(new_numbers),
            True,
            "number_not_in_sources",
            f"It states {_quoted(new_numbers)}, which the sources don't.",
            new_numbers,
        )

    new_names = {
        name
        for name in names_in(statement)
        if not _known(name, vocabulary, source_stems)
        and not _known(name, context_vocabulary, context_stems)
    }
    if new_names:
        return result(
            verdict_for_mismatch(new_names),
            True,
            "name_not_in_sources",
            f"It names {_quoted(new_names)}, which the sources don't.",
            new_names,
        )

    source_flat = " ".join(source_text.lower().split())
    source_groups = {_ESCALATION[w] for w in vocabulary if w in _ESCALATION} | {
        group for phrase, group in _ESCALATION_PHRASES.items() if phrase in source_flat
    }
    statement_flat = " ".join(statement.lower().split())
    raised = {
        word.lower()
        for word in _words(statement)
        if word.lower() in _ESCALATION and _ESCALATION[word.lower()] not in source_groups
    } | {
        phrase
        for phrase, group in _ESCALATION_PHRASES.items()
        if phrase in statement_flat and group not in source_groups
    }
    if raised:
        return result(
            "partial",
            True,
            "level_not_in_sources",
            f"It says {_quoted(raised)}; the sources show less than that.",
            raised,
        )

    if stems and coverage >= HIGH_COVERAGE:
        return result("supported", True, "wording_matches", "The sources say the same.")
    if coverage <= LOW_COVERAGE:
        if low_coverage_settles:
            return result(
                "unsupported",
                True,
                "sources_about_something_else",
                "The cited sources don't mention what it says.",
            )
        return result(
            "unsupported",
            False,
            "little_shared_wording",
            "Its wording shares almost nothing with the sources.",
        )
    guess: Verdict = "supported" if coverage >= REST_COVERED else "partial"
    return result(guess, False, "paraphrase", "Worded differently from the sources.")


# ---------------------------------------------------------------- the selective LLM judge


@dataclass
class JudgeOutcome:
    """What the LLM judge returned for the statements it was asked about.

    status: "used" (verdicts are in `verdicts`; a statement missing there got none),
    "unavailable" (no usable answer) or "capped" (the workflow's judge cap was reached).
    """

    status: Literal["used", "unavailable", "capped"]
    reason: str = ""  # "", "malformed_answer", "refused", "cut_off", "cap_reached"
    verdicts: dict[str, SupportVerdict] = field(default_factory=dict)


def _valid_verdicts(
    answer: SupportVerdicts, allowed_sources: dict[str, set[str]]
) -> dict[str, SupportVerdict]:
    """Keep only verdicts about statements we asked about, citing sources we gave.

    A source id the model made up is dropped. A "supported" or "partial" verdict that is
    left without any real source is not trusted: the statement gets no verdict at all.
    """
    kept: dict[str, SupportVerdict] = {}
    for verdict in answer.verdicts:
        allowed = allowed_sources.get(verdict.statement_id)
        if allowed is None or verdict.statement_id in kept:
            continue
        real = [i for i in dict.fromkeys(verdict.source_ids) if i in allowed]
        if verdict.verdict != "unsupported" and not real:
            logger.warning("Judge verdict dropped: it named no source it was given")
            continue
        kept[verdict.statement_id] = verdict.model_copy(update={"source_ids": real})
    return kept


def ask_judge(
    llm: BaseChatModel | None,
    build_messages: Callable[[list[str]], list[BaseMessage]],
    allowed_sources: dict[str, set[str]],
) -> JudgeOutcome:
    """Ask the LLM judge about the statements in `allowed_sources` (id → the source ids a
    verdict on it may cite), in requests of at most MAX_JUDGE_STATEMENTS statements.

    Returns "capped" without sending anything if the workflow's cap on judge requests is
    reached, and "unavailable" if the answer is malformed (after the repair), refused or
    cut off. Problems the user can retry or must fix (service down, rate limit, key, the
    budget of the whole action) are raised: the run stops at this step and continues here.
    """
    ids = list(allowed_sources)
    outcome = JudgeOutcome("used")
    for start in range(0, len(ids), MAX_JUDGE_STATEMENTS):
        batch = ids[start : start + MAX_JUDGE_STATEMENTS]
        running = budget.current_budget()
        if running is not None and not running.judge_available():
            logger.warning("Fact check skipped: the cap on fact-check requests is reached")
            return JudgeOutcome("capped", "cap_reached", outcome.verdicts)
        try:
            answer = invoke_structured(llm, SupportVerdicts, build_messages(batch), purpose="judge")
        except StructuredOutputError:
            return JudgeOutcome("unavailable", "malformed_answer", outcome.verdicts)
        except LLMRefusalError:
            return JudgeOutcome("unavailable", "refused", outcome.verdicts)
        except OutputTruncatedError:
            return JudgeOutcome("unavailable", "cut_off", outcome.verdicts)
        except BudgetExceededError as exc:
            if exc.limit not in ("max_judge_calls", "max_repairs"):
                raise  # the whole action is out of budget: stop here, resumable
            return JudgeOutcome("capped", "cap_reached", outcome.verdicts)
        outcome.verdicts.update(_valid_verdicts(answer, {i: allowed_sources[i] for i in batch}))
    return outcome


# ---------------------------------------------------------------- claims against evidence

_NOT_CHECKED_REASON = {
    "capped": "The AI fact check reached its limit for this action, so this was not checked.",
    "unavailable": "The AI fact check gave no usable answer, so this was not checked.",
    "used": "The AI fact check gave no verdict for this one.",
}


def _claims_a_gap(claim: Claim, gaps: dict[str, str]) -> SupportCheck | None:
    """A claim that states a requirement the fit analysis found missing, while its own cited
    evidence doesn't mention it: experience invented to cover a gap."""
    claim_stems = content_stems(claim.text)
    evidence_stems = content_stems("\n".join(ev.snippet for ev in claim.evidence))
    for requirement in gaps.values():
        asked = content_stems(requirement)
        if asked and asked <= claim_stems and not asked <= evidence_stems:
            rest = claim_stems - asked
            covered = len(rest & evidence_stems) / len(rest) if rest else 0.0
            return SupportCheck(
                "partial" if covered >= REST_COVERED else "unsupported",
                True,
                "claims_a_gap",
                f"The posting asks for “{requirement}” and your documents don't show it.",
                tuple(claim.evidence_chunk_ids),
                unknown=tuple(sorted(asked - evidence_stems)),
            )
    return None


def judge_claims(
    claims: list[Claim], llm: BaseChatModel | None, *, gaps: dict[str, str] | None = None
) -> tuple[list[Claim], JudgeOutcome | None]:
    """Give every claim a verdict against the evidence it cites.

    The Python checks run first. Claims they cannot settle (worded differently from the
    evidence) go to the LLM judge in one request. `supported` is True only if the claim
    cites real evidence and no check says "partial" or "unsupported". A claim nobody could
    check carries the verdict "not_checked", which the review screen must show; it stays
    usable only if its wording is at least close to the evidence it cites.

    Args:
        claims: the planned claims, each with the evidence it cites (ids already validated).
        llm: the model for the LLM judge.
        gaps: requirement id → text of the requirements the fit analysis found missing. A
            claim that states one of them without evidence for it is never supported.

    Returns:
        (the claims with `support` set, the LLM judge's outcome or None if it wasn't needed).
    """
    checks: dict[str, SupportCheck] = {}
    for claim in claims:
        sources = [Source(ev.chunk_id, ev.snippet) for ev in claim.evidence]
        check = assess_support(claim.text, sources)
        if check.verdict == "supported" or not check.settled:
            check = _claims_a_gap(claim, gaps or {}) or check
        checks[claim.id] = check

    open_claims = [c for c in claims if not checks[c.id].settled]
    outcome: JudgeOutcome | None = None
    if open_claims:
        by_id = {c.id: c for c in open_claims}

        def build(ids: list[str]) -> list[BaseMessage]:
            lines = [
                f"{i}: {by_id[i].text} (cites: {', '.join(by_id[i].evidence_chunk_ids)})"
                for i in ids
            ]
            evidence = {ev.chunk_id: ev for i in ids for ev in by_id[i].evidence}
            block = "\n".join(
                f"[{ev.chunk_id}] ({ev.doc_name}) {ev.snippet}" for ev in evidence.values()
            )
            return claim_support_messages("\n".join(lines), block)

        outcome = ask_judge(llm, build, {c.id: set(c.evidence_chunk_ids) for c in open_claims})

    judged: list[Claim] = []
    for claim in claims:
        check = checks[claim.id]
        cited = list(claim.evidence_chunk_ids)
        if check.settled:
            support = ClaimSupport(
                verdict=check.verdict,
                method="deterministic",
                evidence_ids=list(check.source_ids) or cited,
                rule=check.rule,
                reason=check.reason,
            )
        elif outcome is not None and claim.id in outcome.verdicts:
            verdict = outcome.verdicts[claim.id]
            support = ClaimSupport(
                verdict=verdict.verdict,
                method="llm",
                evidence_ids=verdict.source_ids or cited,
                rule="llm_judge",
                reason=verdict.reason.strip(),
            )
        else:
            status = outcome.status if outcome is not None else "unavailable"
            reason = _NOT_CHECKED_REASON[status]
            if check.verdict == "unsupported":
                reason += " Its wording shares almost nothing with the evidence it cites."
            support = ClaimSupport(
                verdict="not_checked",
                method="none",
                evidence_ids=cited,
                rule=f"judge_{status}",
                reason=reason,
            )
        # Usable in drafts: backed, or unchecked while its wording is at least close to the
        # evidence. An unchecked claim that shares almost nothing with what it cites is not.
        unchecked_but_close = support.verdict == "not_checked" and check.verdict != "unsupported"
        supported = bool(cited) and (support.verdict == "supported" or unchecked_but_close)
        judged.append(claim.model_copy(update={"support": support, "supported": supported}))
    return judged, outcome


# ---------------------------------------------------------------- a draft against its claims


def split_sentences(text: str) -> list[str]:
    """Sentences of a paragraph ("One. Two!" → ["One.", "Two!"])."""
    return [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]


def draft_statements(
    drafts: Drafts, section: DraftSectionName | None = None
) -> list[tuple[DraftSectionName, str]]:
    """The checkable units of a draft: every CV bullet and every sentence of the letter's
    body. The letter's header, greeting, closing and signature are set in Python
    (`finalise_letter`), not written freely, and are not statements."""
    statements: list[tuple[DraftSectionName, str]] = []
    if section in (None, "cv_bullets"):
        statements += [("cv_bullets", b.strip()) for b in drafts.cv_bullets if b.strip()]
    if section in (None, "cover_letter"):
        for paragraph in drafts.cover_letter.body_paragraphs:
            statements += [("cover_letter", s) for s in split_sentences(paragraph)]
    return statements


def _normalised(text: str) -> str:
    return " ".join(text.lower().split())


def _is_polite(sentence: str, context_stems: set[str]) -> bool:
    """True for pure politeness or motivation: a cue like "look forward", no word about
    experience, and no content word beyond polite words and the job's own names."""
    lowered = sentence.lower()
    if not any(cue in lowered for cue in _POLITE_CUES):
        return False
    words = {w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ']+", sentence)}
    if words & _EXPERIENCE_CUES:
        return False
    polite_stems = {_stem(w) for w in _POLITE_WORDS}
    return content_stems(sentence) <= polite_stems | context_stems


def _removed_claim(statement: str, removed: list[Claim], kept_coverage: float) -> Claim | None:
    """The removed claim this statement repeats: word for word, or with nearly all of its
    words while the approved claims don't cover the statement as well."""
    flat = _normalised(statement)
    stems = content_stems(statement)
    for claim in removed:
        if _normalised(claim.text) in flat:
            return claim
        claim_stems = content_stems(claim.text)
        if not claim_stems or not stems:
            continue
        repeated = len(claim_stems & stems) / len(claim_stems)
        if repeated >= HIGH_COVERAGE and kept_coverage < HIGH_COVERAGE:
            return claim
    return None


@dataclass
class DraftContext:
    """What a draft is checked against, besides the claims."""

    basics: str = ""  # profile facts the letter may state (name, languages, locations)
    job_names: str = ""  # the job's title, company and location: fine to mention
    posting: str = ""  # the posting: a sentence about the company may repeat its facts


def check_draft(
    drafts: Drafts,
    claims: list[Claim],
    context: DraftContext,
    llm: BaseChatModel | None,
    *,
    section: DraftSectionName | None = None,
    use_llm: bool = True,
) -> FactCheckReport:
    """Fact-check a draft: one verdict per CV bullet and per letter sentence.

    Python decides what it can: a removed claim that came back, a number, name or level
    word no approved claim contains (→ partial / unsupported), wording that an approved
    claim covers (→ supported), politeness and sentences about the company (→ not_material).
    The rest (paraphrases) goes to the LLM judge in one request; if it cannot answer, those
    statements are "not_checked" and the report says "needs_review".

    Args:
        drafts: the draft to check.
        claims: all claims of the job; approved and edited ones are the sources, removed
            ones must not come back.
        context: the basics, the job's names and the posting.
        llm: the model for the LLM judge (None → statements that need it are not checked).
        section: check only this section (after "regenerate one section").
        use_llm: False runs the Python checks only (evaluation, replay of regression cases).
    """
    kept = [c for c in claims if c.kept]
    removed = [c for c in claims if c.user_decision == "removed"]
    sources = [Source(c.id, c.text) for c in kept]
    if context.basics.strip():
        sources.append(Source(BASICS_ID, context.basics))
    evidence_of = {c.id: list(c.evidence_chunk_ids) for c in kept}
    names_context = f"{context.job_names}\n{context.basics}"
    context_stems = content_stems(names_context)
    posting_numbers = numbers_in(context.posting)
    posting_vocabulary = _vocabulary([context.posting, names_context])
    posting_stems = content_stems(context.posting) | context_stems

    source_vocabulary = _vocabulary([s.text for s in sources])
    source_numbers = numbers_in("\n".join(s.text for s in sources))

    def entry(
        sid: str,
        part: DraftSectionName,
        text: str,
        verdict: str,
        method: str,
        rule: str,
        reason: str,
        claim_ids: Iterable[str] = (),
    ) -> StatementCheck:
        ids = list(claim_ids)
        cited = [e for i in ids if i != BASICS_ID for e in evidence_of.get(i, [])]
        return StatementCheck(
            id=sid,
            section=part,
            text=text,
            verdict=verdict,
            method=method,
            claim_ids=ids,
            evidence_ids=list(dict.fromkeys(cited)),
            rule=rule,
            reason=reason,
        )

    checks: list[StatementCheck] = []
    open_ids: list[str] = []
    for number, (part, text) in enumerate(draft_statements(drafts, section), start=1):
        sid = f"S{number}"
        check = assess_support(text, sources, context=names_context)
        if _removed_claim(text, removed, check.coverage) is not None:
            reason = "You removed this claim at the claim check."
            checks.append(
                entry(sid, part, text, "unsupported", "deterministic", "removed_claim", reason)
            )
            continue
        about_candidate = part == "cv_bullets" or bool(_FIRST_PERSON.search(text))
        if not about_candidate and check.rule != "wording_matches":
            # A sentence about the company or the job. Facts it repeats from the posting
            # are fine; a number or a name from nowhere is left to the LLM judge.
            new_numbers = numbers_in(text) - source_numbers - posting_numbers
            new_names = {
                name
                for name in names_in(text)
                if not _known(name, posting_vocabulary, posting_stems)
                and not _known(name, source_vocabulary, set())
            }
            if not new_numbers and not new_names:
                checks.append(
                    entry(
                        sid,
                        part,
                        text,
                        "not_material",
                        "deterministic",
                        "not_about_candidate",
                        "About the job, not about you.",
                    )
                )
                continue
        elif check.rule in _FACT_RULES:
            checks.append(
                entry(
                    sid,
                    part,
                    text,
                    check.verdict,
                    "deterministic",
                    check.rule,
                    check.reason,
                    check.source_ids,
                )
            )
            continue
        elif _is_polite(text, context_stems):
            checks.append(
                entry(
                    sid,
                    part,
                    text,
                    "not_material",
                    "deterministic",
                    "politeness",
                    "Politeness or motivation.",
                )
            )
            continue
        elif check.settled:
            checks.append(
                entry(
                    sid,
                    part,
                    text,
                    check.verdict,
                    "deterministic",
                    check.rule,
                    check.reason,
                    check.source_ids,
                )
            )
            continue
        checks.append(
            entry(sid, part, text, "not_checked", "none", "needs_llm_judge", check.reason)
        )
        open_ids.append(sid)

    judge, judge_reason = "not_needed", ""
    if open_ids and use_llm:
        by_id = {c.id: c for c in checks}
        allowed = {s.id for s in sources}

        def build(ids: list[str]) -> list[BaseMessage]:
            return output_guard_messages(
                "\n".join(f"{i}: {by_id[i].text}" for i in ids),
                "\n".join(f"{c.id}: {c.text}" for c in kept),
                context.basics,
                "\n".join(f"- {c.text}" for c in removed),
            )

        outcome = ask_judge(llm, build, {i: allowed for i in open_ids})
        judge, judge_reason = outcome.status, outcome.reason
        for index, open_check in enumerate(checks):
            if open_check.id not in open_ids:
                continue
            verdict = outcome.verdicts.get(open_check.id)
            if verdict is None:
                checks[index] = open_check.model_copy(
                    update={
                        "rule": f"judge_{outcome.status}",
                        "reason": _NOT_CHECKED_REASON[outcome.status],
                    }
                )
                continue
            checks[index] = entry(
                open_check.id,
                open_check.section,
                open_check.text,
                verdict.verdict,
                "llm",
                "llm_judge",
                verdict.reason.strip(),
                verdict.source_ids,
            )
    elif open_ids:
        judge, judge_reason = "unavailable", "not_run"

    report = FactCheckReport(
        status="passed",
        judge=judge,
        judge_reason=judge_reason,
        statements=checks,
        checked_section=section,
    )
    if report.unchecked:
        report.status = "needs_review"
    elif report.flagged:
        report.status = "issues"
    return report


def issues_of(report: FactCheckReport) -> list[UnsupportedStatement]:
    """The report's flagged statements in the shape the draft review shows and the writer
    is asked to fix: the exact words and why they are not backed."""
    return [
        UnsupportedStatement(
            quote=s.text,
            reason=s.reason
            if s.verdict == "unsupported"
            else f"Says more than your approved claims: {s.reason}",
        )
        for s in report.flagged
    ]
