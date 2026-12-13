# What: the read side of the job workspace for the web API: board cards, one job's details,
#       and the workflow snapshot (stage, pending decision, fit with evidence, claims, draft
#       revisions, approval, learned rules, last failure). Typed Pydantic models, so the web
#       client is generated from them.
# Why: the Streamlit pages assembled these views from several services and from browser
#      session state. The web app must show the same page after a refresh or a server
#      restart, so one function reads everything from what is saved (checkpoint, database,
#      run records) and never calls a model.
# Used by: app/services/workspace.py, app/api/routers/jobs.py, workflow.py, tests.

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.agent.state import (
    UNKNOWN_COMPANY,
    Claim,
    CoverLetter,
    Evidence,
    FactCheckReport,
    JobPosting,
    LanguageRequirement,
    RedFlag,
    SalaryEstimate,
    UnsupportedStatement,
)
from app.db import repo
from app.db.models import Job, JobStatus
from app.discovery.models import JobListing
from app.identity import current_user_id
from app.services import applications, draft_approval, learning, runs
from app.services.applications import REVIEW_STAGES, DraftVersion, Stage, WorkflowView
from app.services.draft_approval import ApprovalState, ApprovalStatus
from app.utils.errors import NotFoundError

FIT_STRONG, FIT_PARTIAL = 80, 60  # the score bands of the fit card
FitBand = Literal["strong", "partial", "weak"]
WorkMode = Literal["onsite", "hybrid", "remote", "unknown"]
WORK_MODES: frozenset[str] = frozenset({"onsite", "hybrid", "remote"})
MatchStatus = Literal["met", "partial", "missing", "not_assessed"]
STATUS_LABELS = {
    JobStatus.SAVED.value: "Saved",
    JobStatus.APPLIED.value: "Applied",
    JobStatus.INTERVIEW.value: "Interview",
    JobStatus.OFFER.value: "Offer",
    JobStatus.REJECTED.value: "Rejected",
}


def job_subject(job_id: int) -> str:
    """The run subject of a job's workflow (one active run per subject)."""
    return f"job:{job_id}"


def learn_subject(job_id: int) -> str:
    """The run subject of the style learning that follows an edit or a rating of a job."""
    return f"job:{job_id}:learn"


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def fit_band(score: int | None) -> FitBand | None:
    """The fit card's band: 80+ strong, 60+ partial, otherwise weak (None without a score)."""
    if score is None:
        return None
    if score >= FIT_STRONG:
        return "strong"
    return "partial" if score >= FIT_PARTIAL else "weak"


# ---------------------------------------------------------------- cards and job details


class SalaryBadge(BaseModel):
    """The cached salary estimate in the size of a card badge."""

    status: Literal["ok", "not_enough_data"]
    currency: str = "EUR"
    low: int | None = None
    typical: int | None = None
    high: int | None = None


class JobCard(BaseModel):
    """One card on the board."""

    id: int
    title: str
    company: str
    company_known: bool  # False while the posting named no company (the user can set it)
    status: str  # saved | applied | interview | offer | rejected
    stage: Stage  # where the application workflow stands
    waiting_for_you: bool  # the workflow is paused at a review
    fit_score: int | None = None
    fit_band: FitBand | None = None
    review_action: str | None = None  # the user's choice at the fit review
    next_action: str | None = None
    next_action_date: date | None = None
    # The due date with its time, only when a time was set (not just a day). UTC.
    next_action_at: datetime | None = None
    notes: str = ""
    salary: SalaryBadge | None = None
    # Where the job is: from the analysed posting, else from the job-search listing it was
    # saved from. None / "unknown" when neither says.
    location: str | None = None
    work_mode: WorkMode = "unknown"
    company_domain: str | None = None  # the employer's web domain, for its logo
    # Where the domain came from: user | posting | greenhouse | gmail (None: not found)
    company_domain_source: str | None = None
    url: str | None = None  # the posting's link, for the user to open
    listing_id: int | None = None  # the discovered listing this card was saved from
    cv_revision_id: int | None = None  # the CV revision tailored for it
    status_source: str = "manual"
    status_changed_at: datetime | None = None
    applied_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BoardColumn(BaseModel):
    status: str
    label: str
    cards: list[JobCard]


class Board(BaseModel):
    """All of the user's cards, grouped by column in board order."""

    columns: list[BoardColumn]
    total: int


class PostingView(BaseModel):
    """The structured posting. Every text in it comes from the posting: plain text only."""

    title: str
    company: str
    location: str | None = None
    remote_policy: str = "unknown"
    seniority: str = "unknown"
    language_requirements: list[LanguageRequirement] = Field(default_factory=list)
    visa_sponsorship: str = "unknown"
    salary_range: str | None = None
    summary: str = ""
    source_url: str | None = None


class JobDetail(JobCard):
    """One job with its posting. `raw_text` is the posting as pasted or downloaded:
    untrusted plain text, to be rendered as text."""

    raw_text: str = ""
    posting: PostingView | None = None


def _badge(estimate: SalaryEstimate | None) -> SalaryBadge | None:
    if estimate is None:
        return None
    return SalaryBadge(
        status=estimate.status,
        currency=estimate.currency,
        low=estimate.low,
        typical=estimate.typical,
        high=estimate.high,
    )


def _salary(estimate_json: str | None) -> SalaryEstimate | None:
    try:
        return SalaryEstimate.model_validate_json(estimate_json) if estimate_json else None
    except ValueError:  # an older, unreadable cache entry: just no badge
        return None


def _work_mode(value: str | None) -> WorkMode:
    return value if value in WORK_MODES else "unknown"  # type: ignore[return-value]


def _where(posting: JobPosting | None, listing: JobListing | None) -> tuple[str | None, WorkMode]:
    """Location and work mode: the posting's when it states them, else the listing's."""
    location = (posting.location or "").strip() if posting else ""
    mode = _work_mode(posting.remote_policy) if posting else "unknown"
    if listing is not None:
        location = location or (listing.location or "").strip()
        mode = mode if mode != "unknown" else _work_mode(listing.remote)
    return location or None, mode


def _listings(session: Session, rows: list[Job]) -> dict[int, JobListing]:
    """The job-search listings the cards were saved from (the current user's only)."""
    ids = {row.listing_id for row in rows if row.listing_id is not None}
    if not ids:
        return {}
    query = select(JobListing).where(
        col(JobListing.id).in_(ids), JobListing.user_id == current_user_id()
    )
    return {listing.id: listing for listing in session.exec(query).all() if listing.id}


def _timed(due: datetime | None) -> datetime | None:
    """The due date and time, when a time was set. A due day alone is kept as midnight UTC
    (applications.save_notes), so midnight means "no time"."""
    if due is None or (due.hour, due.minute, due.second) == (0, 0, 0):
        return None
    return due


def _card_fields(
    row: Job,
    view: WorkflowView,
    salary_json: str | None,
    listing: JobListing | None = None,
) -> dict:
    due = aware(row.next_action_date)
    location, work_mode = _where(view.job or _stored_posting(row), listing)
    return {
        "id": row.id,
        "title": row.title,
        "company": row.company,
        "company_known": row.company not in (UNKNOWN_COMPANY, applications.PLACEHOLDER_COMPANY),
        "status": row.status,
        "stage": view.stage,
        "waiting_for_you": view.stage in REVIEW_STAGES,
        "fit_score": row.fit_score,
        "fit_band": fit_band(row.fit_score),
        "review_action": view.review_action,
        "next_action": row.next_action,
        "next_action_date": due.date() if due else None,
        "next_action_at": _timed(due),
        "notes": row.notes,
        "salary": _badge(_salary(salary_json)),
        "location": location,
        "work_mode": work_mode,
        "company_domain": row.company_domain,
        "company_domain_source": row.company_domain_source,
        "url": row.url,
        "listing_id": row.listing_id,
        "cv_revision_id": row.cv_revision_id,
        "status_source": row.status_source,
        "status_changed_at": aware(row.status_changed_at),
        "applied_at": aware(row.applied_at),
        "created_at": aware(row.created_at),
        "updated_at": aware(row.updated_at),
    }


def list_cards(status: str | None = None) -> list[JobCard]:
    """The current user's cards, newest first, optionally of one column.

    Raises:
        ValueError: `status` is not a board column.
    """
    with repo.session_scope() as session:
        rows = repo.list_jobs(session, status)
        salaries = repo.salary_estimates(session)
        listings = _listings(session, rows)
    return [
        JobCard(
            **_card_fields(
                row,
                applications.get_workflow_view(row.id),
                salaries.get(row.id),
                listings.get(row.listing_id) if row.listing_id is not None else None,
            )
        )
        for row in rows
    ]


def board() -> Board:
    """All cards grouped by column, in board order (Saved → … → Rejected)."""
    cards = list_cards()
    columns = [
        BoardColumn(
            status=status.value,
            label=STATUS_LABELS[status.value],
            cards=[card for card in cards if card.status == status.value],
        )
        for status in JobStatus
    ]
    return Board(columns=columns, total=len(cards))


def _posting(job: JobPosting | None, row: Job) -> PostingView | None:
    if job is None:
        return None
    return PostingView(
        **job.model_dump(exclude={"raw_text", "source_url", "is_job_posting"}),
        source_url=row.url or job.source_url,
    )


def _stored_posting(row: Job) -> JobPosting | None:
    try:
        return JobPosting.model_validate_json(row.posting_json) if row.posting_json else None
    except ValueError:
        return None


def job_detail(job_id: int) -> JobDetail:
    """One of the current user's jobs.

    Raises:
        NotFoundError: no such job for this user.
    """
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
        salary_json = repo.get_salary_estimate(session, job_id)
        listing = _listings(session, [row]).get(row.listing_id or 0)
    view = applications.get_workflow_view(job_id)
    return JobDetail(
        **_card_fields(row, view, salary_json, listing),
        raw_text=row.raw_text,
        posting=_posting(view.job or _stored_posting(row), row),
    )


# ---------------------------------------------------------------- workflow snapshot


class RequirementFit(BaseModel):
    """One requirement of the posting next to what the user's documents show for it."""

    id: str
    text: str
    category: str
    importance: Literal["must", "nice"]
    status: MatchStatus
    explanation: str = ""
    # For a gap (partial or missing): an honest way to address it. Never an invented skill.
    honest_positioning: str | None = None
    # The supporting passages: `chunk_id` is the source id, `doc_name` the file, `snippet`
    # the quote. Empty for a missing requirement.
    evidence: list[Evidence] = Field(default_factory=list)


class FitCounts(BaseModel):
    met: int = 0
    partial: int = 0
    missing: int = 0
    must_gaps: int = 0  # "must" requirements that are not met


class FitView(BaseModel):
    """The fit assessment: every requirement with its evidence, and the gaps."""

    score: int
    band: FitBand
    strengths_summary: str
    red_flags: list[RedFlag]
    questions_to_ask_employer: list[str]
    requirements: list[RequirementFit]
    gaps: list[str]  # ids of the requirements that are partial or missing
    counts: FitCounts
    extra_context: str | None = None  # what the user added at the fit review
    search_rounds: int = 0  # how often the evidence search was repeated with other words


class ClaimView(BaseModel):
    """A statement about the candidate that a draft may use, with the evidence it cites."""

    id: str
    text: str
    supported: bool  # backed by the user's documents (checked in code, not by the model)
    user_decision: Literal["pending", "approved", "edited", "removed"]
    kept: bool
    evidence: list[Evidence] = Field(default_factory=list)


class PendingDecision(BaseModel):
    """What the workflow is waiting for. Submit it with the matching resume endpoint."""

    kind: Literal["fit_review", "claim_check", "draft_review"]
    title: str
    instructions: str
    options: list[str]
    claim_ids: list[str] = Field(default_factory=list)  # claim_check: the claims to decide
    revision_id: str | None = None  # draft_review: the revision under review


class DraftProvenance(BaseModel):
    """What produced an AI draft. All None when unknown (older drafts, user edits)."""

    model: str | None = None
    provider: str | None = None
    gateway: str | None = None
    prompt_release: str | None = None
    prompt_versions: dict[str, str] | None = None
    run_id: str | None = None
    run_action: str | None = None
    generated_at: datetime | None = None


class DraftRevisionSummary(BaseModel):
    """One saved revision of a job's drafts. A revision never changes once saved."""

    revision_id: str
    version: int  # counts up from 1 per job
    is_user_edited: bool
    created_at: datetime | None = None
    approved: bool = False  # this is the revision the user approved


class DraftRevision(DraftRevisionSummary):
    cv_bullets: list[str]
    cover_letter: CoverLetter
    provenance: DraftProvenance = Field(default_factory=DraftProvenance)


class FactCheckStatement(BaseModel):
    """The runtime judge's verdict on one statement of the draft (app/agent/judge.py).

    verdict: supported / partial / unsupported (against the approved claims), not_material
    (says nothing checkable about the candidate) or not_checked (needed the AI fact check,
    which gave no verdict: the user must read it). method: which check decided.
    """

    id: str  # "S1", "S2", … in the order of the draft
    section: Literal["cv_bullets", "cover_letter"]
    text: str
    verdict: Literal["supported", "partial", "unsupported", "not_material", "not_checked"]
    method: Literal["deterministic", "llm", "none"]
    claim_ids: list[str] = Field(default_factory=list)  # approved claims it maps to
    evidence_ids: list[str] = Field(default_factory=list)  # evidence behind those claims
    rule: str = ""  # e.g. "number_not_in_sources", "removed_claim", "llm_judge"
    reason: str = ""


class FactCheck(BaseModel):
    """The fact check of the newest AI draft.

    status:
        passed: every statement about the candidate is backed by an approved claim.
        issues: at least one statement is not (listed in `issues`, flagged in `statements`).
        needs_review: some statements could not be checked (the AI fact check was
            unavailable or capped): "not fact-checked, needs your review". Never "passed".
        unavailable: the same for drafts saved before per-statement verdicts existed.
        not_run: there is no draft yet.
    `statements`, `judge`, `judge_reason` and `checked_section` are empty for drafts saved
    before per-statement verdicts existed.
    """

    status: Literal["passed", "issues", "needs_review", "unavailable", "not_run"]
    issues: list[UnsupportedStatement] = Field(default_factory=list)
    message: str = ""
    statements: list[FactCheckStatement] = Field(default_factory=list)
    # The selective LLM judge: not_needed (Python settled everything), used, unavailable
    # (no usable answer), capped (the workflow's cap on fact-check requests was reached).
    judge: Literal["not_needed", "used", "unavailable", "capped"] | None = None
    judge_reason: str = ""  # e.g. "malformed_answer", "refused", "cap_reached"
    checked_section: Literal["cv_bullets", "cover_letter"] | None = None  # only one was new


class ApprovalInfo(BaseModel):
    """Which revision is approved. "needs_review" = a newer revision exists than the approved
    one: export as final and "applied with this letter" are refused until it is approved."""

    status: ApprovalStatus
    approved_revision_id: str | None = None
    approved_version: int | None = None
    approved_at: datetime | None = None
    current_revision_id: str | None = None

    @classmethod
    def of(cls, state: ApprovalState) -> "ApprovalInfo":
        return cls(
            status=state.status,
            approved_revision_id=state.approved_revision_id,
            approved_version=state.approved_version,
            approved_at=state.approved_at,
            current_revision_id=state.current_revision_id,
        )


class LearnedRuleView(BaseModel):
    """A style rule learned from this job's edits or ratings; `key` undoes it."""

    key: str
    rule: str


class FailureInfo(BaseModel):
    """The last action on this job that did not finish, and how to continue."""

    run_id: str
    kind: str
    error_code: str
    message: str
    failed_step: str = ""  # the step that was running, e.g. "Writing the drafts"
    preserved: list[str] = Field(default_factory=list)  # finished steps that are saved
    retryable: bool = False
    # True: repeating `retry_action` continues from the last saved step; no finished step
    # runs again and nothing is saved twice.
    retry_safe: bool = False
    retry_action: Literal["retry", "resubmit", "restart", "none"] = "none"
    failed_at: datetime | None = None


class AllowedActions(BaseModel):
    """What the page may offer right now (the server checks each action again)."""

    start: bool = False
    retry: bool = False
    restart: bool = False
    fit_review: bool = False
    claim_review: bool = False
    draft_review: bool = False
    edit_drafts: bool = False
    approve: bool = False
    export_final: bool = False
    mark_applied: bool = False


class WorkflowSnapshot(BaseModel):
    """Everything the job page needs to continue after a refresh or a restart."""

    job_id: int
    title: str
    company: str
    status: str
    stage: Stage
    pending: PendingDecision | None = None
    posting: PostingView | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    fit: FitView | None = None
    review_action: str | None = None
    claims: list[ClaimView] = Field(default_factory=list)
    claims_reviewed: bool = False
    new_facts: list[str] = Field(default_factory=list)  # remembered at the claim check
    current_draft: DraftRevision | None = None  # the newest revision
    revisions: list[DraftRevisionSummary] = Field(default_factory=list)  # newest first
    fact_check: FactCheck = Field(default_factory=lambda: FactCheck(status="not_run"))
    approval: ApprovalInfo = Field(default_factory=lambda: ApprovalInfo(status="none"))
    learned_rules: list[LearnedRuleView] = Field(default_factory=list)
    learning_skipped: bool = False  # learning from the accepted edits failed; drafts are saved
    last_failure: FailureInfo | None = None
    can: AllowedActions = Field(default_factory=AllowedActions)


def fit_view(view: WorkflowView) -> FitView | None:
    """Join the requirements with their matches, so each row shows requirement, status,
    evidence and (for a gap) the honest positioning together."""
    fit = view.fit
    if fit is None:
        return None
    matches = {m.requirement_id: m for m in fit.matches}
    rows: list[RequirementFit] = []
    for requirement in view.requirements:
        match = matches.get(requirement.id)
        rows.append(
            RequirementFit(
                id=requirement.id,
                text=requirement.text,
                category=requirement.category,
                importance=requirement.importance,
                status=match.status if match else "not_assessed",
                explanation=match.explanation if match else "",
                honest_positioning=match.honest_positioning if match else None,
                evidence=list(match.evidence) if match else [],
            )
        )
    counts = FitCounts(
        met=sum(1 for r in rows if r.status == "met"),
        partial=sum(1 for r in rows if r.status == "partial"),
        missing=sum(1 for r in rows if r.status == "missing"),
        must_gaps=sum(1 for r in rows if r.importance == "must" and r.status != "met"),
    )
    return FitView(
        score=fit.score,
        band=fit_band(fit.score) or "weak",
        strengths_summary=fit.strengths_summary,
        red_flags=list(fit.red_flags),
        questions_to_ask_employer=list(fit.questions_to_ask_employer),
        requirements=rows,
        gaps=[r.id for r in rows if r.status in ("partial", "missing")],
        counts=counts,
        extra_context=view.extra_context,
        search_rounds=view.rag_iterations,
    )


def claim_view(claim: Claim) -> ClaimView:
    return ClaimView(
        id=claim.id,
        text=claim.text,
        supported=claim.supported,
        user_decision=claim.user_decision,
        kept=claim.kept,
        evidence=list(claim.evidence),
    )


def revision_summary(version: DraftVersion, approved_revision_id: str | None) -> dict:
    return {
        "revision_id": version.revision_id or "",
        "version": version.version,
        "is_user_edited": version.is_user_edited,
        "created_at": aware(version.created_at),
        "approved": bool(version.revision_id) and version.revision_id == approved_revision_id,
    }


def draft_revision(version: DraftVersion, approved_revision_id: str | None = None) -> DraftRevision:
    return DraftRevision(
        **revision_summary(version, approved_revision_id),
        cv_bullets=version.drafts.cv_bullets,
        cover_letter=version.drafts.cover_letter,
        provenance=DraftProvenance(
            model=version.model,
            provider=version.provider,
            gateway=version.gateway,
            prompt_release=version.prompt_release,
            prompt_versions=version.prompt_versions,
            run_id=version.run_id,
            run_action=version.run_action,
            generated_at=aware(version.generated_at),
        ),
    )


def version_of_job(job_id: int, draft_id: int) -> DraftVersion:
    """One saved revision of a job as the service's DraftVersion (letter parsed, provenance).

    Raises:
        NotFoundError: the job is not the current user's, or the draft is not one of its.
    """
    for version in applications.list_draft_versions(job_id):
        if version.draft_id == draft_id:
            return version
    raise NotFoundError(f"Draft {draft_id} not found for job {job_id}")


_PENDING_TEXT = {
    "fit_review": (
        "Review the fit",
        "Check the requirements, the evidence from your documents and the gaps. Continue to "
        "the claim check, add context I missed and re-check, or stop if the job isn't a fit.",
        ["continue", "add_context", "stop"],
    ),
    "claim_check": (
        "Check the claims about you",
        "Approve, reword or reject each statement. Only the ones you keep are used in the "
        "drafts; statements without evidence are yours to confirm.",
        ["approve", "edit", "reject"],
    ),
    "draft_review": (
        "Review the drafts",
        "Edit the CV bullets and the cover letter if you like, then accept this version, or "
        "ask for one section to be rewritten.",
        ["accept", "regenerate"],
    ),
}


def _pending(view: WorkflowView, current: DraftRevision | None) -> PendingDecision | None:
    if view.stage not in REVIEW_STAGES:
        return None
    title, instructions, options = _PENDING_TEXT[view.stage]
    return PendingDecision(
        kind=view.stage,
        title=title,
        instructions=instructions,
        options=options,
        claim_ids=[c.id for c in view.claims] if view.stage == "claim_check" else [],
        revision_id=current.revision_id if current and view.stage == "draft_review" else None,
    )


def _fact_check(view: WorkflowView) -> FactCheck:
    if view.drafts is None:
        return FactCheck(status="not_run")
    issues = list(view.guard_issues)
    report = getattr(view, "fact_check", None)
    if report is not None:  # per-statement verdicts of the runtime judge
        return _fact_check_report(report, issues)
    if getattr(view, "guard_status", None) == "unavailable":
        message = applications.FACT_CHECK_UNAVAILABLE.replace("**", "")
        return FactCheck(status="unavailable", issues=issues, message=message)
    if issues:
        return FactCheck(
            status="issues",
            issues=issues,
            message=f"The fact check found {len(issues)} statement(s) no approved claim backs.",
        )
    return FactCheck(
        status="passed", message="Fact check passed: every statement is backed by a claim."
    )


def _fact_check_report(report: FactCheckReport, issues: list[UnsupportedStatement]) -> FactCheck:
    """The API shape of a `FactCheckReport` (the old fields stay filled for older clients)."""
    statements = [FactCheckStatement.model_validate(s.model_dump()) for s in report.statements]
    if report.status == "needs_review":
        unchecked = len(report.unchecked)
        message = applications.FACT_CHECK_UNAVAILABLE.replace("**", "")
        if unchecked:
            message += f" {unchecked} statement(s) could not be checked."
    elif report.status == "issues":
        flagged = len(report.flagged) or len(issues)
        message = f"The fact check found {flagged} statement(s) no approved claim backs."
    else:
        message = "Fact check passed: every statement is backed by a claim."
    return FactCheck(
        status=report.status,
        issues=issues,
        message=message,
        statements=statements,
        judge=report.judge,
        judge_reason=report.judge_reason,
        checked_section=report.checked_section,
    )


def learned_rules(job_id: int, view: WorkflowView) -> list[LearnedRuleView]:
    """The style rules this job taught the app that still exist: learned when the drafts
    were accepted (graph state) and by later edits and ratings (their run records)."""
    found: list = list(view.learned_rules)  # typed refs, or dicts in older checkpoints
    for run in runs.history(learn_subject(job_id), limit=50):
        result = run.result if isinstance(run.result, dict) else {}
        found += [r for r in result.get("rules") or [] if isinstance(r, dict)]
    seen: set[str] = set()
    views: list[LearnedRuleView] = []
    for rule in learning.still_saved(found):
        if rule.key not in seen:
            seen.add(rule.key)
            views.append(LearnedRuleView(key=rule.key, rule=rule.rule))
    return views


def _failed_step(run: runs.RunView) -> tuple[str, list[str]]:
    """(the step that was running, the finished steps) of a run that stopped.

    The services report both in the run's result; older results only have the progress
    lines, where a line ending in "…" is a step that started.
    """
    result = run.result if isinstance(run.result, dict) else {}
    step = str(result.get("failed_step") or "")
    preserved = [str(p) for p in result.get("preserved") or []]
    if not step and run.progress and run.progress[-1].endswith("…"):
        step = run.progress[-1].rstrip("…")
    if not preserved:
        preserved = [line for line in run.progress if not line.endswith("…")]
    return step, preserved


def last_failure(job_id: int, stage: Stage) -> FailureInfo | None:
    """The newest run on the job, if it failed or was cut off by a restart.

    The retry action is read from the saved stage, not from the failed run: a review that
    is still waiting is submitted again, a run that stopped between steps is continued, and
    a rejected input is corrected and restarted.
    """
    run = runs.latest(job_subject(job_id))
    if run is None or run.status not in ("failed", "interrupted"):
        return None
    step, preserved = _failed_step(run)
    if stage in REVIEW_STAGES:
        action = "resubmit"
    elif stage in ("interrupted", "not_started"):
        action = "retry"
    elif stage == "failed":
        action = "restart"
    else:
        action = "none"
    return FailureInfo(
        run_id=run.id,
        kind=run.kind,
        error_code=run.error_code or "action_failed",
        message=run.error_message or "",
        failed_step=step,
        preserved=preserved,
        retryable=run.retryable,
        retry_safe=action in ("retry", "resubmit"),
        retry_action=action,
        failed_at=aware(run.finished_at),
    )


def _allowed(
    view: WorkflowView, approval: ApprovalState, has_drafts: bool, has_input: bool
) -> AllowedActions:
    stage = view.stage
    return AllowedActions(
        start=stage == "not_started" and has_input,
        retry=stage == "interrupted",
        restart=stage == "failed",
        fit_review=stage == "fit_review",
        claim_review=stage == "claim_check",
        draft_review=stage == "draft_review",
        edit_drafts=has_drafts and stage in ("draft_review", "finished"),
        approve=has_drafts and stage == "finished" and approval.status != "approved",
        export_final=approval.status == "approved",
        mark_applied=approval.status == "approved",
    )


def snapshot(job_id: int) -> WorkflowSnapshot:
    """Where one job's application stands, read only from saved state (no model call).

    Raises:
        NotFoundError: no such job for this user.
    """
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
    view = applications.get_workflow_view(job_id)
    versions = applications.list_draft_versions(job_id)  # newest first
    approval = draft_approval.state(job_id)
    approved_id = approval.approved_revision_id
    current = draft_revision(versions[0], approved_id) if versions else None
    reviewed = any(c.user_decision != "pending" for c in view.claims)
    return WorkflowSnapshot(
        job_id=job_id,
        title=row.title,
        company=row.company,
        status=row.status,
        stage=view.stage,
        pending=_pending(view, current),
        posting=_posting(view.job or _stored_posting(row), row),
        warnings=list(view.warnings),
        errors=list(view.errors),
        fit=fit_view(view),
        review_action=view.review_action,
        claims=[claim_view(c) for c in view.claims],
        claims_reviewed=reviewed,
        new_facts=list(view.new_facts),
        current_draft=current,
        revisions=[DraftRevisionSummary(**revision_summary(v, approved_id)) for v in versions],
        fact_check=_fact_check(view),
        approval=ApprovalInfo.of(approval),
        learned_rules=learned_rules(job_id, view),
        learning_skipped=getattr(view, "learning_status", None) == "skipped",
        last_failure=last_failure(job_id, view.stage),
        can=_allowed(view, approval, bool(versions), bool(row.raw_text.strip() or row.url)),
    )
