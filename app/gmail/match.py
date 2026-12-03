# What: links a classified message to the user's board cards and decides what may happen:
#       move a card, create one, ask the user, or nothing.
# Why: a wrong automatic move is worse than a question. A message is applied on its own only
#      when the evidence points at exactly one card (same thread, same requisition id, or the
#      same employer and role); two open cards at one employer and no role named is a question
#      for the review queue. Pure functions, so the preview and the import decide identically.
# Used by: app/gmail/sync.py (import, sync and preview), app/gmail/review.py,
#          tests/test_gmail_match.py.

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from app.gmail.classify import (
    APPLICATION_RECEIVED,
    APPLICATION_SENT,
    KIND_LABELS,
    RECRUITER_OUTREACH,
    STAGE_OF_KIND,
)

CLEAR = "clear"
UNCERTAIN = "uncertain"
NONE = "none"

# What to do with a message.
ACTION_MOVE = "move_card"  # a clear match: let the board apply the stage it confirms
ACTION_CREATE = "create_card"  # a past application without a card: create exactly one
ACTION_REVIEW = "review"  # ask the user
ACTION_IGNORE = "ignore"  # nothing to keep

_SCORE_THREAD = 100
_SCORE_REQ_ID = 90
_SCORE_EMPLOYER = 40
_SCORE_ROLE_STRONG = 35
_SCORE_ROLE_PARTIAL = 20
_PENALTY_OTHER_ROLE = 15
_PENALTY_OTHER_REQ_ID = 40
_PENALTY_BEFORE_APPLYING = 30
_CANDIDATE_MIN = 40  # at least the employer must fit

_LEGAL_FORMS = frozenset(
    ("gmbh", "ag", "se", "kg", "kgaa", "ohg", "ug", "mbh", "co", "inc", "ltd", "llc", "plc")
    + ("corp", "corporation", "company", "group", "holding", "bv", "sarl", "sas", "spa", "ev")
)
_GENDER_MARK = re.compile(r"\(?\b[mwfdx]\s*/\s*[mwfdx](?:\s*/\s*[mwfdx])?\b\)?", re.I)
_SENIORITY = frozenset(
    ("senior", "junior", "lead", "principal", "staff", "sr", "jr", "werkstudent")
    + ("werkstudentin", "working", "student", "intern", "praktikant", "praktikantin", "trainee")
)
_ROLE_SYNONYMS = {
    "ml": "machine learning",
    "ai": "artificial intelligence",
    "ki": "artificial intelligence",
    "swe": "software engineer",
    "sre": "site reliability engineer",
    "qa": "quality assurance",
    "dev": "developer",
    "entwickler": "developer",
    "entwicklerin": "developer",
    "softwareentwickler": "software developer",
    "softwareentwicklerin": "software developer",
    "ingenieur": "engineer",
    "ingenieurin": "engineer",
}


@dataclass
class Card:
    """A board card as the matcher sees it."""

    id: int
    title: str
    company: str
    status: str
    applied_at: datetime | None = None
    created_at: datetime | None = None
    text: str = ""  # lower-cased posting text, notes and link (to find a requisition id)
    req_ids: set[str] = field(default_factory=set)  # from messages already linked
    thread_ids: set[str] = field(default_factory=set)  # threads already linked


@dataclass(frozen=True)
class Evidence:
    """The retained facts of one message (exactly what GmailEvidence stores)."""

    message_id: str
    thread_id: str
    internal_date: datetime
    kind: str
    confidence: float
    employer: str | None
    role: str | None
    req_id: str | None
    sender_domain: str


@dataclass(frozen=True)
class Candidate:
    job_id: int
    score: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class MatchResult:
    decision: str  # CLEAR | UNCERTAIN | NONE
    job_id: int | None
    candidates: tuple[Candidate, ...]
    reason: str


@dataclass(frozen=True)
class Plan:
    """What to do with a message, and why."""

    action: str
    job_id: int | None = None
    to_status: str | None = None
    reason: str = ""
    candidates: tuple[Candidate, ...] = ()
    can_create_card: bool = False


# ---------------------------------------------------------------- similarity


def company_key(name: str) -> str:
    """ "Nordlicht-Robotics GmbH & Co. KG" → "nordlicht robotics"."""
    words = re.sub(r"[^0-9a-zäöüß]+", " ", name.lower()).split()
    return " ".join(word for word in words if word not in _LEGAL_FORMS)


def company_similarity(a: str, b: str) -> float:
    """1.0 for the same company name, 0.85 when one name contains the other, else 0."""
    key_a, key_b = company_key(a), company_key(b)
    if not key_a or not key_b:
        return 0.0
    if key_a == key_b or key_a.replace(" ", "") == key_b.replace(" ", ""):
        return 1.0
    words_a, words_b = set(key_a.split()), set(key_b.split())
    smaller, larger = sorted((words_a, words_b), key=len)
    if smaller <= larger:
        return 0.85 if any(len(word) >= 3 for word in smaller) else 0.0
    ratio = SequenceMatcher(None, key_a.replace(" ", ""), key_b.replace(" ", "")).ratio()
    return ratio if ratio >= 0.9 else 0.0


def role_key(title: str) -> str:
    """ "Senior ML Engineer (m/w/d)" → "machine learning engineer": lower case, no gender
    mark, no seniority words, a few common abbreviations and German forms spelled out."""
    words = re.sub(r"[^0-9a-zäöüß+#]+", " ", _GENDER_MARK.sub(" ", title).lower()).split()
    spelled = " ".join(_ROLE_SYNONYMS.get(word, word) for word in words).split()
    return " ".join(word for word in spelled if word not in _SENIORITY)


def role_similarity(a: str, b: str) -> float:
    """How alike two job titles are (0–1): the share of words they have in common."""
    key_a, key_b = role_key(a), role_key(b)
    if not key_a or not key_b:
        return 0.0
    if key_a == key_b:
        return 1.0
    words_a, words_b = set(key_a.split()), set(key_b.split())
    jaccard = len(words_a & words_b) / len(words_a | words_b)
    typo = SequenceMatcher(None, key_a, key_b).ratio()
    return max(jaccard, typo if typo >= 0.92 else 0.0)


def _domain_name(domain: str) -> str:
    return re.sub(r"[-_]+", " ", domain.split(".")[0]) if domain else ""


# ---------------------------------------------------------------- matching


def _score(evidence: Evidence, card: Card) -> Candidate:
    score, reasons = 0, []
    if evidence.thread_id and evidence.thread_id in card.thread_ids:
        score += _SCORE_THREAD
        reasons.append("same email thread")
    if evidence.req_id:
        if evidence.req_id in card.req_ids or evidence.req_id.lower() in card.text:
            score += _SCORE_REQ_ID
            reasons.append(f"same requisition id {evidence.req_id}")
        elif card.req_ids:
            score -= _PENALTY_OTHER_REQ_ID
            reasons.append("different requisition id")

    employer_fit = max(
        company_similarity(evidence.employer or "", card.company),
        company_similarity(_domain_name(evidence.sender_domain), card.company),
    )
    if employer_fit >= 0.85:
        score += _SCORE_EMPLOYER
        reasons.append("same employer")
        if evidence.role:
            role_fit = role_similarity(evidence.role, card.title)
            if role_fit >= 0.75:
                score += _SCORE_ROLE_STRONG
                reasons.append("same role")
            elif role_fit >= 0.5:
                score += _SCORE_ROLE_PARTIAL
                reasons.append("similar role")
            elif role_fit < 0.4:
                score -= _PENALTY_OTHER_ROLE
                reasons.append("a different role is named")

    is_reply = evidence.kind not in (APPLICATION_SENT, APPLICATION_RECEIVED)
    if (
        is_reply
        and card.applied_at
        and evidence.internal_date < card.applied_at - timedelta(days=1)
    ):
        score -= _PENALTY_BEFORE_APPLYING
        reasons.append("dated before you applied")
    return Candidate(card.id, score, tuple(reasons))


def match(evidence: Evidence, cards: list[Card]) -> MatchResult:
    """Find the card a message belongs to.

    Clear: the thread or requisition id identifies one card, or employer and role do with a
    clear lead, or it is the only card at that employer. Uncertain: several cards fit about
    equally. None: no card at that employer.
    """
    scored = sorted((_score(evidence, card) for card in cards), key=lambda c: -c.score)
    candidates = tuple(c for c in scored if c.score >= _CANDIDATE_MIN)
    if not candidates:
        return MatchResult(NONE, None, (), "No card matches this message.")
    top = candidates[0]
    lead = top.score - candidates[1].score if len(candidates) > 1 else top.score
    if top.score >= _SCORE_REQ_ID and lead >= 30:
        return MatchResult(CLEAR, top.job_id, candidates, ", ".join(top.reasons))
    if top.score >= _SCORE_EMPLOYER + _SCORE_ROLE_PARTIAL and lead >= 20:
        return MatchResult(CLEAR, top.job_id, candidates, ", ".join(top.reasons))
    if len(candidates) == 1:
        return MatchResult(CLEAR, top.job_id, candidates, "the only card at this employer")
    return MatchResult(
        UNCERTAIN,
        None,
        candidates,
        f"{len(candidates)} cards at this employer fit, and the message names no role or "
        "requisition id that tells them apart.",
    )


def plan(evidence: Evidence, result: MatchResult, *, create_cards: bool) -> Plan:
    """Decide what to do with a message, given its match."""
    stage = STAGE_OF_KIND.get(evidence.kind)
    names_application = bool(evidence.employer and evidence.role)
    label = KIND_LABELS.get(evidence.kind, evidence.kind)

    if evidence.kind == RECRUITER_OUTREACH:
        # Interest from a recruiter is not an application: never a card, never a move.
        if result.decision == NONE:
            return Plan(ACTION_IGNORE, reason="Recruiter interest alone is not an application.")
        return Plan(
            ACTION_REVIEW,
            candidates=result.candidates,
            reason="A recruiter wrote about an employer on your board. It doesn't confirm a "
            "stage; link it only if it belongs to a card.",
        )
    if stage is None:
        return Plan(ACTION_IGNORE, reason="Not evidence of an application stage.")

    can_create = bool(evidence.employer)
    if evidence.confidence < 0.8:
        if result.decision == NONE and not names_application:
            return Plan(ACTION_IGNORE, reason="Too little evidence to act on or to ask about.")
        return Plan(
            ACTION_REVIEW,
            to_status=stage,
            candidates=result.candidates,
            can_create_card=can_create,
            reason=f"The wording is not clear enough to treat this as “{label}” automatically.",
        )
    if result.decision == CLEAR:
        return Plan(ACTION_MOVE, job_id=result.job_id, to_status=stage, reason=result.reason)
    if result.decision == UNCERTAIN:
        return Plan(
            ACTION_REVIEW,
            to_status=stage,
            candidates=result.candidates,
            can_create_card=can_create,
            reason=result.reason,
        )
    # No card yet.
    if evidence.kind in (APPLICATION_SENT, APPLICATION_RECEIVED):
        if names_application and create_cards:
            return Plan(
                ACTION_CREATE,
                to_status=stage,
                reason="A past application without a card: employer and role are named.",
            )
        if not can_create:
            return Plan(ACTION_IGNORE, reason="No employer could be identified.")
        return Plan(
            ACTION_REVIEW,
            to_status=stage,
            can_create_card=True,
            reason="This looks like an application without a card."
            if names_application
            else "This looks like an application, but the role could not be identified.",
        )
    if not can_create:
        return Plan(ACTION_IGNORE, reason="No employer could be identified.")
    return Plan(
        ACTION_REVIEW,
        to_status=stage,
        can_create_card=True,
        reason=f"“{label}” for an application that has no card on your board.",
    )
