# What: the offline fact check, the rule behind the `SupportVerdicts` schema. The app's own
#       Python checks (app/agent/judge.py) settle most statements; what they cannot settle
#       (a claim or a draft sentence worded differently from its sources) is sent to "the
#       LLM judge", and in offline mode that is this rule. It answers the two prompts that
#       ask for a verdict: a planned claim against the evidence it cites, and a sentence of
#       a draft against the approved claims and the basic profile facts.
# Why: the checker must be stricter than the writer and independent of it. It reads only the
#      statement and its sources: a tool, a number or a level word the sources don't contain
#      is never "supported", a sentence that repeats a removed claim is "unsupported", and
#      when in doubt the lower verdict wins. A verdict cites only source ids it was given,
#      because the app drops every other id (and then treats the statement as not checked).
# Used by: app/offline/model.py.

import re
from dataclasses import dataclass

from app.agent.judge import BASICS_ID, Source, assess_support
from app.agent.state import SupportVerdict, SupportVerdicts
from app.offline.text import SKILLS, Prompt, content_terms, overlap, terms
from app.offline.writing import NONE_MARKERS, bulleted, lines_with_ids

RANK = {"unsupported": 0, "partial": 1, "supported": 2}
BACKS_SHARE = 0.34  # a source sharing this much of a statement's terms is cited for it
MOSTLY_NEW = 0.5  # above this share of new terms nothing backs the statement
SOME_NEW = 0.2  # above this share the sources show only part of it
REPEATS_REMOVED = 0.7  # share of a removed claim's terms that makes a sentence "the same"

# What marks a sentence as being about the application itself, not about the candidate.
_ABOUT_APPLYING = re.compile(
    r"^(?:i am writing to apply|i'm applying|i am applying|i'd like to apply|i would like to apply|"
    r"please accept (?:my|this) application|please consider this application|application for|"
    r"this (?:letter )?is an application|i would welcome|i'd welcome|"
    r"i would be glad to talk|i look forward|thank you|dear |kind regards|best regards|"
    r"sincerely|the points below|the following points|i'm excited about|i am excited about|"
    r"hiermit bewerbe ich mich|ich bewerbe mich|bewerbung a(?:ls|uf)|dies ist eine bewerbung|"
    r"über die einladung|über eine rückmeldung|ich freue mich|vielen dank|sehr geehrte|"
    r"guten tag|mit freundlichen grüßen|die folgenden punkte|nachfolgend die punkte)",
    re.IGNORECASE,
)
# Words the fixed sentences around a claim use; they add no fact.
_FILLER = set(
    terms(
        "from my background languages documents show also relevant here include point bring "
        "addition aus meinem werdegang meine sprachen unterlagen belegt bringe mit ebenfalls "
        "außerdem"
    )
)
# Words that make a statement bigger than the source it rests on.
_BIGGER = set(terms("led expert senior principal architect managed head award won fluent"))
_CLAIM_LINE = re.compile(r"^(.*?)\s*\(cites: ([^()]*)\)\s*$", re.DOTALL)
_EVIDENCE_LINE = re.compile(r"^\[([^\]]+)\] \([^)]*\) ?(.*)$")


@dataclass(frozen=True)
class _Finding:
    """What the rule says about one statement, before it becomes a `SupportVerdict`."""

    verdict: str
    source_ids: list[str]
    reason: str


def _facts(text: str) -> set[str]:
    """What a text states: its content words and its numbers, as comparable terms."""
    return content_terms(text) | {term for term in terms(text) if term[:1].isdigit()}


def _lower(first: str, second: str) -> str:
    """The stricter of two verdicts ("if unsure, choose the lower verdict")."""
    return first if RANK[first] <= RANK[second] else second


def _evidence(block: str) -> dict[str, str]:
    """ "[id] (doc name) snippet" lines as {id: snippet}; other lines continue the last."""
    found: dict[str, str] = {}
    last = None
    for line in block.splitlines():
        match = _EVIDENCE_LINE.match(line)
        if match:
            last = match.group(1)
            found[last] = match.group(2).strip()
        elif last is not None and line.strip():
            found[last] = f"{found[last]} {line.strip()}"
    return found


def _compare(statement: str, sources: list[Source], allowed_new: set[str]) -> _Finding:
    """Compare what a statement states with what its sources state.

    A new tool, number or level word is never backed: "partial" if the sources cover the
    rest, else "unsupported". Otherwise the share of new terms decides, and the answer of
    the app's own wording check (`assess_support`) can only lower the verdict.
    """
    stated = _facts(statement) - allowed_new
    if not sources:
        return _Finding("unsupported", [], "It cites no source.")
    if not stated:
        return _Finding("supported", [sources[0].id], "It states nothing beyond its sources.")
    backed = set().union(*(_facts(source.text) for source in sources))
    new = stated - backed
    share_new = len(new) / len(stated)
    ranked = sorted(sources, key=lambda s: overlap(stated, _facts(s.text)), reverse=True)
    cited = [s.id for s in ranked if overlap(stated, _facts(s.text)) >= BACKS_SHARE]

    hard = new & (SKILLS | _BIGGER) or any(term[:1].isdigit() for term in new)
    if hard:
        verdict = "partial" if share_new <= MOSTLY_NEW and cited else "unsupported"
        reason = "It names a tool, number or level that its sources don't contain."
    elif share_new > MOSTLY_NEW or not cited:
        verdict, reason = "unsupported", "Its sources are about something else."
    elif share_new > SOME_NEW:
        verdict, reason = "partial", "Its sources show only part of it."
    else:
        verdict, reason = "supported", "Its sources say the same in other words."

    check = assess_support(statement, sources, low_coverage_settles=False)
    if check.settled and RANK[check.verdict] < RANK[verdict]:
        verdict, reason = _lower(verdict, check.verdict), check.reason
    return _Finding(verdict, [] if verdict == "unsupported" else cited, reason)


# ---------------------------------------------------------------- claims against evidence


def _judge_claims(prompt: Prompt) -> SupportVerdicts:
    """One verdict per "C1: claim (cites: ids)" line, against the evidence that line cites."""
    evidence = _evidence(prompt.block("candidate_evidence"))
    verdicts: list[SupportVerdict] = []
    for claim_id, line in lines_with_ids(prompt.block("approved_claims")).items():
        match = _CLAIM_LINE.match(line)
        text = match.group(1) if match else line
        cites = [i.strip() for i in match.group(2).split(",")] if match else []
        sources = [Source(i, evidence[i]) for i in cites if i in evidence]
        finding = _compare(text, sources, set())
        verdicts.append(
            SupportVerdict(
                statement_id=claim_id,
                verdict=finding.verdict,
                source_ids=finding.source_ids,
                reason=finding.reason,
            )
        )
    return SupportVerdicts(verdicts=verdicts)


# ---------------------------------------------------------------- a draft against its claims


def _repeats_removed(stated: set[str], removed: list[str], backed: set[str]) -> bool:
    """True when the sentence says what a removed claim said and no approved claim says."""
    for claim in removed:
        claim_facts = _facts(claim)
        if len(claim_facts) < 2 or claim_facts <= backed:
            continue
        if overlap(claim_facts, stated) >= REPEATS_REMOVED:
            return True
    return False


def _judge_sentence(
    sentence: str, claims: list[Source], basics: str, removed: list[str]
) -> _Finding:
    """The verdict for one sentence of a draft."""
    sources = [*claims, Source(BASICS_ID, basics)] if basics.strip() else list(claims)
    backed = set().union(set(), *(_facts(source.text) for source in sources))
    stated = _facts(sentence) - _FILLER
    if _repeats_removed(stated, removed, backed):
        return _Finding("unsupported", [], "It says what a claim you removed says.")
    if _ABOUT_APPLYING.match(sentence.strip()) and not (stated - backed) & (SKILLS | _BIGGER):
        # Motivation or politeness: nothing checkable about the candidate. The prompt asks
        # for "supported" citing the basics in that case.
        return _Finding("supported", [BASICS_ID], "It is about the application, not about you.")
    return _compare(sentence, sources, _FILLER)


def _judge_draft(prompt: Prompt) -> SupportVerdicts:
    """One verdict per "S1: sentence" line of the draft."""
    claims_block = prompt.block("approved_claims")
    kept = {} if claims_block.strip() in NONE_MARKERS else lines_with_ids(claims_block)
    claims = [Source(claim_id, text) for claim_id, text in kept.items()]
    basics = prompt.get("candidate_basics")
    removed_block = prompt.get("rejected_claims")
    removed = [] if removed_block.strip() in NONE_MARKERS else bulleted(removed_block)
    verdicts: list[SupportVerdict] = []
    for sentence_id, sentence in lines_with_ids(prompt.block("draft")).items():
        finding = _judge_sentence(sentence, claims, basics, removed)
        verdicts.append(
            SupportVerdict(
                statement_id=sentence_id,
                verdict=finding.verdict,
                source_ids=finding.source_ids,
                reason=finding.reason,
            )
        )
    return SupportVerdicts(verdicts=verdicts)


def judge_support(prompt: Prompt) -> SupportVerdicts:
    """The fact check's answer: a draft's sentences if the prompt has a <draft> block,
    else the planned claims against the evidence they cite."""
    if "draft" in prompt.blocks:
        return _judge_draft(prompt)
    prompt.block("candidate_evidence")  # not one of the two prompts → typed error
    return _judge_claims(prompt)
