# What: the writing steps. `draft_materials` writes CV bullets and a structured cover letter
#       from the approved claims only, then fixes the letter's header fields in Python;
#       `output_guard` runs the runtime judge (app/agent/judge.py) on the new draft: Python
#       checks every statement first (removed claims, numbers, names, level words, banned
#       words) and only the sentences they cannot settle go to the LLM judge;
#       `draft_review` pauses so the user can edit, regenerate one section, or accept.
# Why: the drafting prompt never sees removed or unapproved claims, and the guard catches what
#      the writer adds on its own. If the guard still finds problems after one rewrite, they are
#      highlighted for the user instead of looping forever. If the LLM judge is needed and
#      can't give a usable verdict (malformed answer, refusal, its cap is reached), the draft
#      is not passed off as checked: the state says "unavailable" / "needs_review" and the
#      user is told to review it.
# Used by: app/agent/application_graph.py.

import re

from langgraph.types import interrupt

from app.agent import budget
from app.agent.deps import GraphDeps
from app.agent.judge import DraftContext, check_draft, issues_of
from app.agent.llm import invoke_structured
from app.agent.prompts import draft_writer_messages
from app.agent.state import (
    UNKNOWN_COMPANY,
    ApplicationState,
    Claim,
    CoverLetter,
    DraftReviewDecision,
    Drafts,
    JobPosting,
    RegenerateRequest,
    StyleRule,
    UnsupportedStatement,
    as_regenerate,
)
from app.memory.store import Profile

MAX_DRAFT_ATTEMPTS = 2  # first draft + one rewrite after the guard complains (§6.1)
SAME_AS_POSTING = "Same as the job posting"
FALLBACK_SALUTATION = "Dear Hiring Team,"
FALLBACK_SALUTATION_DE = "Sehr geehrte Damen und Herren,"
FALLBACK_CLOSING = "Kind regards,"
_GERMAN_WORDS = {"und", "ich", "die", "der", "das", "mit", "für", "nicht", "sie", "bei", "ihr"}
_ENGLISH_WORDS = {"and", "i", "the", "with", "for", "not", "you", "at", "to", "of", "your"}

# ---------------------------------------------------------------- prompt blocks


def claims_block(claims: list[Claim]) -> str:
    """The approved claims as "C1: text" lines. Removed claims are never included."""
    return "\n".join(f"{c.id}: {c.text}" for c in claims if c.kept)


def basics_block(profile: Profile | None) -> str:
    """Facts from the profile the letter may state (name, languages, locations)."""
    if profile is None:
        return "No profile saved."
    return (
        f"Name: {profile.name}. Languages: {', '.join(profile.languages) or 'not stated'}. "
        f"Based in / open to: {', '.join(profile.locations) or 'not stated'}. "
        f"Work authorisation: {profile.work_authorisation or 'not stated'}."
    )


def _gaps_block(state: ApplicationState) -> str:
    texts = {r.id: r.text for r in state["requirements"]}
    lines = []
    for m in state["fit"].matches:
        if m.status == "met":
            continue
        note = f" Honest note: {m.honest_positioning}" if m.honest_positioning else ""
        lines.append(f"{texts.get(m.requirement_id, m.requirement_id)} ({m.status}).{note}")
    return "\n".join(lines)


def drafts_as_text(drafts: Drafts, section: str | None = None) -> str:
    """Drafts as plain text: both sections, or only "cover_letter" / "cv_bullets"."""
    bullets = "CV bullets:\n" + "\n".join(f"- {b}" for b in drafts.cv_bullets)
    letter = f"Cover letter:\n{drafts.cover_letter.text}"
    if section == "cv_bullets":
        return bullets
    if section == "cover_letter":
        return letter
    return f"{bullets}\n\n{letter}"


def _clean_bullets(bullets: list[str]) -> list[str]:
    # Models sometimes add their own "- " or "• " although the list is already structured.
    cleaned = (re.sub(r"^\s*[-•*]\s*", "", b).strip() for b in bullets)
    return [b for b in cleaned if b]


def _looks_german(text: str) -> bool:
    words = re.findall(r"\w+", text.lower())
    return sum(w in _GERMAN_WORDS for w in words) > sum(w in _ENGLISH_WORDS for w in words)


def _normalised(text: str) -> str:
    return " ".join(text.lower().split())


UNNAMED_COMPANY = "a company the posting doesn't name"  # for the writer prompt only


def letter_subject(job_title: str, company: str) -> str:
    """The default subject, e.g. "Application: Data Engineer – Acme" (no dash without a company)."""
    company = "" if company == UNKNOWN_COMPANY else company.strip()
    return f"Application: {job_title} – {company}" if company else f"Application: {job_title}"


def _named_company(job: JobPosting) -> str:
    """The company's name, or "" if the posting doesn't name it (never "Unknown company")."""
    return "" if job.company == UNKNOWN_COMPANY else job.company


def finalise_letter(letter: CoverLetter, job: JobPosting, profile: Profile | None) -> CoverLetter:
    """Fix the letter's header fields in Python instead of trusting the model with them.

    A contact name is kept only if it really appears in the posting; without one the
    salutation is the generic fallback. The sender is the profile's name. Empty fields get
    sensible defaults, so the export never shows a blank subject or closing.
    """
    body = [p.strip() for p in letter.body_paragraphs if p.strip()]
    name = (letter.recipient_name or "").strip()
    if not name or _normalised(name) not in _normalised(job.raw_text):
        name = ""
    salutation = letter.salutation.strip()
    if not name or not salutation:
        german = _looks_german(" ".join(body))
        salutation = FALLBACK_SALUTATION_DE if german else FALLBACK_SALUTATION
    return CoverLetter(
        recipient_company=letter.recipient_company.strip() or _named_company(job),
        recipient_department=(letter.recipient_department or "").strip() or None,
        recipient_city_country=(letter.recipient_city_country or "").strip() or None,
        recipient_name=name or None,
        subject=letter.subject.strip() or letter_subject(job.title, job.company),
        salutation=salutation,
        body_paragraphs=body,
        closing=letter.closing.strip() or FALLBACK_CLOSING,
        sender_name=profile.name if profile else letter.sender_name.strip(),
    )


# ---------------------------------------------------------------- nodes


def draft_materials(state: ApplicationState, deps: GraphDeps) -> dict:
    """Write the drafts from the approved claims, the posting, memory and style rules.

    Three cases: a first draft; a rewrite that must drop statements the guard flagged; or a
    regenerate request for one section, where the other section is kept exactly as it was.
    """
    claims = state.get("claims", [])
    approved_ids = {c.id for c in claims if c.kept}
    preferences = deps.get_preferences()
    regenerate = as_regenerate(state.get("regenerate"))  # a dict in older checkpoints
    current = state.get("drafts")
    issues = state.get("guard_issues") or []
    job = state["job"]
    profile = deps.get_profile()
    language = (
        "the same language as the job posting"
        if preferences.letter_language == SAME_AS_POSTING
        else preferences.letter_language
    )

    answer = invoke_structured(
        deps.llm,
        Drafts,
        draft_writer_messages(
            job_summary=f"{job.title} at {_named_company(job) or UNNAMED_COMPANY} "
            f"({job.location or 'location not stated'}). "
            f"{job.summary}\n\n{job.raw_text[:6000]}",
            claims_block=claims_block(claims),
            basics_block=basics_block(profile),
            gaps_block=_gaps_block(state),
            tone=preferences.tone,
            letter_length=preferences.letter_length,
            language=language,
            style_rules=[rule.rule for rule in deps.list_style_rules()],
            fix_issues=[f'"{i.quote}" ({i.reason})' for i in issues] or None,
            regenerate=regenerate,
            current_drafts=drafts_as_text(current) if current else None,
        ),
    )
    drafts = Drafts(
        cv_bullets=_clean_bullets(answer.cv_bullets),
        cover_letter=finalise_letter(answer.cover_letter, job, profile),
        # Only ids of approved claims count; anything else the model lists is dropped.
        used_claim_ids=[i for i in dict.fromkeys(answer.used_claim_ids) if i in approved_ids],
    )
    if regenerate and current is not None:
        if regenerate.section == "cv_bullets":
            drafts = drafts.model_copy(update={"cover_letter": current.cover_letter})
        else:
            drafts = drafts.model_copy(update={"cv_bullets": current.cv_bullets})
        merged = dict.fromkeys([*current.used_claim_ids, *drafts.used_claim_ids])
        drafts = drafts.model_copy(update={"used_claim_ids": list(merged)})
    return {"drafts": drafts, "draft_attempts": state.get("draft_attempts", 0) + 1}


def find_rejected_claims(text: str, claims: list[Claim]) -> list[UnsupportedStatement]:
    """Plain-Python safety net: a removed claim's exact wording must not appear in the draft."""
    lowered = " ".join(text.lower().split())
    return [
        UnsupportedStatement(quote=c.text, reason="You removed this claim at the claim check.")
        for c in claims
        if c.user_decision == "removed" and " ".join(c.text.lower().split()) in lowered
    ]


def find_avoided_phrases(text: str, rules: list[StyleRule]) -> list[UnsupportedStatement]:
    """Plain-Python check: words the user's style rules ban (e.g. "passionate") must not appear.

    Whole words only, ignoring case, so banning "passion" doesn't flag "compassionate".
    """
    issues = []
    for rule in rules:
        for phrase in rule.avoid_phrases:
            pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, phrase.split())) + r"(?!\w)"
            if phrase.strip() and re.search(pattern, text, re.IGNORECASE):
                issues.append(
                    UnsupportedStatement(quote=phrase, reason=f"Your style rule says: {rule.rule}")
                )
    return issues


def output_guard(state: ApplicationState, deps: GraphDeps) -> dict:
    """Fact-check the new draft, statement by statement (app/agent/judge.py).

    Python checks run first and always: a removed claim that came back, a number, name or
    level word no approved claim contains, wording an approved claim covers, banned words.
    Only the sentences those checks cannot settle go to the LLM judge, in one request, if
    the workflow's cap on judge requests allows it. If the judge was needed and gave no
    usable verdict, `guard_status` is "unavailable" and the report says "needs_review": the
    draft is shown as not fact-checked, never as passed.

    If there are issues and this was the first attempt, the graph goes back to
    `draft_materials` for one rewrite (if the budget still allows a rewrite). Otherwise the
    draft goes to the user, with any remaining issues highlighted, and is saved as a new
    version in the `Draft` table. Saving is skipped if exactly this version is already the
    newest one, so repeating this step after a failure never stores the draft twice.
    """
    drafts = state["drafts"]
    claims = state.get("claims", [])
    job = state["job"]
    regenerate = as_regenerate(state.get("regenerate"))
    # After "regenerate one section", only that section is new; the other one may contain the
    # user's own edits, which are theirs to decide.
    section = regenerate.section if regenerate else None
    text = drafts_as_text(drafts, section)

    report = check_draft(
        drafts,
        claims,
        DraftContext(
            basics=basics_block(deps.get_profile()),
            job_names=f"{job.title}. {_named_company(job)}. {job.location or ''}",
            posting=job.raw_text,
        ),
        deps.llm,
        section=section,
    )
    # The whole-text checks first (a removed claim word for word, banned words), then the
    # flagged statements that say something those two did not report already.
    issues = find_rejected_claims(text, claims) + find_avoided_phrases(
        text, deps.list_style_rules()
    )
    reported = [_normalised(i.quote) for i in issues]
    for item in issues_of(report):
        quote = _normalised(item.quote)
        if quote not in reported:
            issues.append(item)
            reported.append(quote)
    if issues and report.status == "passed":
        report = report.model_copy(update={"status": "issues"})  # e.g. only a banned word

    update: dict = {
        "guard_issues": issues,
        "guard_status": "unavailable" if report.unchecked else "checked",
        "fact_check": report,
    }
    redraft = needs_redraft({**state, "guard_issues": issues})
    running = budget.current_budget()
    if redraft and running is not None and not running.allow_regeneration():
        # The cap on automatic rewrites is reached: show the draft with its issues instead.
        update["draft_attempts"] = MAX_DRAFT_ATTEMPTS
        redraft = False
    job_id = state.get("job_id")
    if not redraft and job_id is not None and not deps.draft_already_saved(job_id, drafts, False):
        deps.save_draft(job_id, drafts, False)
    return update


def needs_redraft(state: ApplicationState) -> bool:
    """Edge rule after the guard: rewrite once if it found problems, then show the user."""
    return bool(state.get("guard_issues")) and state.get("draft_attempts", 0) < MAX_DRAFT_ATTEMPTS


def draft_review(state: ApplicationState) -> dict:
    """Pause and show the drafts; continue with accept or "regenerate this section".

    Resume with `Command(resume={"action": "accept", "edited": {...}})` or
    `{"action": "regenerate", "section": "cover_letter", "instruction": "shorter"}`. Edits
    the user made in the UI are kept in both cases.

    Raises:
        pydantic.ValidationError: the resume value is not a valid DraftReviewDecision.
    """
    report = state.get("fact_check")
    answer = interrupt(
        {
            "type": "draft_review",
            "drafts": state["drafts"].model_dump(mode="json"),
            "guard_issues": [i.model_dump(mode="json") for i in state.get("guard_issues", [])],
            # "unavailable" = not fact-checked, needs the user's review. `fact_check` holds
            # one verdict per statement with the claims and evidence it was checked against.
            "guard_status": state.get("guard_status"),
            "fact_check": report.model_dump(mode="json") if report is not None else None,
            "options": ["accept", "regenerate"],
        }
    )
    decision = DraftReviewDecision.model_validate(answer)
    current = decision.edited or state["drafts"]

    if decision.action == "regenerate":
        return {
            "drafts": current,
            "regenerate": RegenerateRequest(
                section=decision.section or "cover_letter",
                instruction=decision.instruction or "",
            ),
            "draft_attempts": 0,
            "guard_issues": [],
            "fact_check": None,
        }
    return {"user_edits": current, "regenerate": None}
