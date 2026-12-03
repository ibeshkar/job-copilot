# What: the application journey of one job: the snapshot the job page is drawn from, the
#       background runs that move the workflow on (start, retry, fit review, claim review,
#       draft review), draft revisions and their approval, export, ratings, "I applied with
#       this letter", company research and the salary estimate.
# Why: the workflow pauses for the user three times and may be interrupted at any point.
#      `GET /jobs/{id}/workflow` returns everything needed to continue after a browser
#      refresh or a server restart, read from saved state only (no model call). Every step
#      that calls a model is a run: 202 + RunOut, progress lines, an optional
#      Idempotency-Key. A decision is checked against the saved state before its run starts,
#      so a stale or invalid request is refused at once (409 / 422) and costs nothing.
#      An approval names one draft revision; export-as-final and mark-as-applied check it
#      on the server.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's job page.
#
# Run results (the `result` of the RunOut once it succeeded):
#   workflow steps → {"ok", "job_id", "stage", …}: read the snapshot again for the new state.
#   learn_style    → {"job_id", "rules": [{"key", "rule"}]}
#   company_research / estimate_salary → {"job_id", "kind"}: read the GET endpoint again.

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field, model_validator

from app import config as C
from app.agent.state import CompanyBrief, NormalisedSalary, SalaryEstimate
from app.api.deps import CurrentUser
from app.api.routers.jobs import TransitionOut
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.db import repo
from app.services import applications, company, draft_approval, runs, salary, workspace
from app.services import workspace_views as views
from app.services.workspace import ClaimChoice, LetterFields
from app.services.workspace_views import (
    ApprovalInfo,
    DraftRevision,
    WorkflowSnapshot,
    job_subject,
    learn_subject,
)
from app.tools.salary import DISCLAIMER

router = APIRouter(prefix="/jobs", tags=["workflow"])

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_BINARY = {"schema": {"type": "string", "format": "binary"}}
_EXPORT_RESPONSES = {
    200: {
        "description": (
            "The cover letter file. If the requested format could not be built, a plain "
            "text file is returned instead and the header `X-Export-Fallback` is `true`."
        ),
        "content": {"application/pdf": _BINARY, DOCX_MIME: _BINARY, "text/plain": _BINARY},
    }
}


# ---------------------------------------------------------------- snapshot


class WorkflowSnapshotOut(WorkflowSnapshot):
    """The snapshot plus the newest run on the job (running, finished or failed), so a
    reopened page shows the progress of a step that is still working."""

    latest_run: RunOut | None = None


@router.get("/{job_id}/workflow")
def get_workflow(job_id: int, _user: CurrentUser) -> WorkflowSnapshotOut:
    """Where this job's application stands. Read from saved state only: calling it never
    costs anything, and it returns the same answer after a refresh or a server restart."""
    snapshot = views.snapshot(job_id)
    latest = runs.latest(job_subject(job_id))
    return WorkflowSnapshotOut(
        **snapshot.model_dump(), latest_run=RunOut.of(latest) if latest else None
    )


# ---------------------------------------------------------------- workflow steps (runs)


class StartRequest(BaseModel):
    # True: forget an analysis that was stopped by a problem with the input or the setup
    # (stage "failed") and run it again from the first step.
    restart: bool = False


class FitReviewRequest(BaseModel):
    """The decision on the fit card. `text` is the extra context for "add_context"."""

    action: Literal["continue", "stop", "add_context"]
    text: str | None = Field(default=None, max_length=C.CONTEXT_MAX_CHARS * 2)


class ClaimDecisionIn(BaseModel):
    """The decision on one claim. `text` is the new wording for "edit"."""

    id: str = Field(min_length=1, max_length=20)
    action: Literal["approve", "edit", "reject"]
    text: str | None = Field(default=None, max_length=C.CLAIM_MAX_CHARS * 2)


class ClaimReviewRequest(BaseModel):
    """One decision per claim. A claim that is left out counts as rejected."""

    decisions: list[ClaimDecisionIn] = Field(max_length=200)


class CoverLetterIn(BaseModel):
    """The cover letter editor's fields. `sender_name` and `recipient_name` keep the value
    of the edited revision when left out."""

    body_paragraphs: list[str] = Field(max_length=C.LETTER_MAX_PARAGRAPHS * 4)
    recipient_company: str = Field(default="", max_length=C.COMPANY_MAX_CHARS * 2)
    recipient_department: str | None = Field(default=None, max_length=1_000)
    recipient_city_country: str | None = Field(default=None, max_length=1_000)
    recipient_name: str | None = Field(default=None, max_length=1_000)
    subject: str = Field(default="", max_length=1_000)
    salutation: str = Field(default="", max_length=1_000)
    closing: str = Field(default="", max_length=1_000)
    sender_name: str | None = Field(default=None, max_length=1_000)

    def fields(self) -> LetterFields:
        return LetterFields(**self.model_dump())


class DraftsIn(BaseModel):
    """The edited drafts: CV bullets (one per entry) and the cover letter."""

    cv_bullets: list[str] = Field(max_length=C.CV_MAX_BULLETS * 4)
    cover_letter: CoverLetterIn


class DraftReviewRequest(BaseModel):
    """The decision at the draft review.

    `revision_id` is the revision the user looked at; it must still be the newest. With
    "accept", `edited` (if sent) is saved as a new revision and that revision becomes the
    approved one. With "regenerate", `section` is rewritten following `instruction`, and
    `edited` keeps the user's changes to the other section.
    """

    action: Literal["accept", "regenerate"]
    revision_id: str = Field(min_length=1, max_length=64)
    edited: DraftsIn | None = None
    section: Literal["cover_letter", "cv_bullets"] | None = None
    instruction: str | None = Field(default=None, max_length=C.INSTRUCTION_MAX_CHARS * 2)

    @model_validator(mode="after")
    def _section_for_regenerate(self) -> "DraftReviewRequest":
        if self.action == "regenerate" and self.section is None:
            raise ValueError("Choose the section to rewrite: cover_letter or cv_bullets.")
        return self


@router.post("/{job_id}/workflow/start", status_code=status.HTTP_202_ACCEPTED)
def start_workflow(
    job_id: int,
    _user: CurrentUser,
    body: StartRequest | None = None,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Start the fit analysis (read the posting, extract requirements, search the user's
    documents, score). It pauses at the fit review."""
    restart = bool(body and body.restart)
    return launch(
        "analyse_fit",
        job_subject(job_id),
        idempotency_key,
        lambda: workspace.check_start(job_id, restart=restart),
        lambda _checked, progress: workspace.run_start(job_id, progress, restart=restart),
        join_active=True,
    )


@router.post("/{job_id}/workflow/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_workflow(
    job_id: int, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Continue a step that broke off, from the last saved step. Finished steps are not run
    again and nothing is saved twice."""
    return launch(
        "retry",
        job_subject(job_id),
        idempotency_key,
        lambda: workspace.check_retry(job_id),
        lambda _checked, progress: workspace.run_retry(job_id, progress),
        join_active=True,
    )


@router.post("/{job_id}/workflow/fit-review", status_code=status.HTTP_202_ACCEPTED)
def submit_fit_review(
    job_id: int,
    body: FitReviewRequest,
    _user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Answer the fit review: continue to the claim check, stop, or add context and
    re-check the fit."""
    return launch(
        "fit_review",
        job_subject(job_id),
        idempotency_key,
        lambda: workspace.check_fit_review(job_id, body.action, body.text),
        lambda text, progress: workspace.run_fit_review(job_id, body.action, text, progress),
    )


@router.post("/{job_id}/workflow/claim-review", status_code=status.HTTP_202_ACCEPTED)
def submit_claim_review(
    job_id: int,
    body: ClaimReviewRequest,
    _user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Answer the claim check (approve, reword or reject each claim) and write the drafts
    from the claims that were kept."""
    choices = [ClaimChoice(d.id, d.action, d.text) for d in body.decisions]
    return launch(
        "claim_review",
        job_subject(job_id),
        idempotency_key,
        lambda: workspace.check_claim_review(job_id, choices),
        lambda decisions, progress: workspace.run_claim_review(job_id, decisions, progress),
    )


@router.post("/{job_id}/workflow/draft-review", status_code=status.HTTP_202_ACCEPTED)
def submit_draft_review(
    job_id: int,
    body: DraftReviewRequest,
    _user: CurrentUser,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Answer the draft review: accept the drafts (the accepted revision becomes the
    approved one) or have one section rewritten."""
    edited = body.edited

    def check() -> workspace.DraftDecision:
        return workspace.check_draft_review(
            job_id,
            body.action,
            body.revision_id,
            bullets=edited.cv_bullets if edited else None,
            letter=edited.cover_letter.fields() if edited else None,
            section=body.section,
            instruction=body.instruction,
        )

    return launch(
        "draft_review",
        job_subject(job_id),
        idempotency_key,
        check,
        lambda decision, progress: workspace.run_draft_review(job_id, decision, progress),
    )


# ---------------------------------------------------------------- draft revisions


class DraftSaveRequest(DraftsIn):
    # The revision the editor was opened on. It must still be the newest one.
    base_revision_id: str = Field(min_length=1, max_length=64)


class DraftSaved(BaseModel):
    """The outcome of saving an edit. `saved=False`: nothing changed, `revision` is the
    unchanged newest one. `learn_run` is the background run that learns style rules from
    the edit (only for a finished application)."""

    saved: bool
    revision: DraftRevision
    approval: ApprovalInfo
    learn_run: RunOut | None = None


class LetterBlockOut(BaseModel):
    """One paragraph of the laid-out letter. `text` may contain line breaks."""

    kind: Literal[
        "name",
        "contact",
        "recipient",
        "date",
        "subject",
        "salutation",
        "body",
        "closing",
        "signature",
    ]
    text: str


class LetterLayoutOut(BaseModel):
    """The sizes the PDF uses (points; the margin in cm), so a preview can match it."""

    margin_cm: float
    body_pt: float
    name_pt: float
    contact_pt: float
    line_spacing: float
    paragraph_gap_pt: float
    block_gap_pt: float


class LetterPreview(BaseModel):
    blocks: list[LetterBlockOut]
    layout: LetterLayoutOut
    bold: list[str] = Field(default_factory=lambda: ["name", "subject"])


class LetterPreviewRequest(BaseModel):
    cover_letter: CoverLetterIn


class DraftText(BaseModel):
    """One revision as plain text, for copying."""

    revision_id: str
    text: str


def _revisions(job_id: int) -> list[DraftRevision]:
    approved = draft_approval.state(job_id).approved_revision_id
    return [views.draft_revision(v, approved) for v in applications.list_draft_versions(job_id)]


def _revision(job_id: int, revision_id: str) -> DraftRevision:
    with repo.session_scope() as session:
        row = draft_approval.find_revision(session, job_id, revision_id)
    approved = draft_approval.state(job_id).approved_revision_id
    return views.draft_revision(views.version_of_job(job_id, row.id), approved)


def _learn_run(job_id: int, key: str, work) -> RunOut | None:
    """Start the style learning that follows an edit or a rating (None without a model)."""
    if not workspace.ai_available():
        return None
    return launch("learn_style", learn_subject(job_id), key, lambda: None, work)


@router.get("/{job_id}/drafts")
def list_drafts(job_id: int, _user: CurrentUser) -> list[DraftRevision]:
    """Every saved revision of the job's drafts, newest first."""
    return _revisions(job_id)


@router.post("/{job_id}/drafts", status_code=status.HTTP_201_CREATED)
def save_draft(job_id: int, body: DraftSaveRequest, _user: CurrentUser) -> DraftSaved:
    """Save an edit as a NEW revision (revisions never change). If an older revision was
    approved, the job needs review again until the new revision is approved."""
    saved = workspace.save_revision(
        job_id, body.base_revision_id, body.cv_bullets, body.cover_letter.fields()
    )
    learn_run = None
    if saved.learn:
        revision_id = saved.revision_id
        learn_run = _learn_run(
            job_id,
            f"edit:{revision_id}",
            lambda _checked, progress: workspace.run_learn_from_edit(job_id, revision_id, progress),
        )
    return DraftSaved(
        saved=saved.saved,
        revision=_revision(job_id, saved.revision_id),
        approval=ApprovalInfo.of(draft_approval.state(job_id)),
        learn_run=learn_run,
    )


@router.post("/{job_id}/drafts/preview")
def preview_letter(job_id: int, body: LetterPreviewRequest, _user: CurrentUser) -> LetterPreview:
    """The letter as the PDF will lay it out (sender header from the profile, today's date),
    for a live preview while editing. Nothing is saved."""
    blocks = workspace.preview_letter(job_id, body.cover_letter.fields())
    return LetterPreview(
        blocks=[LetterBlockOut(kind=b.kind, text=b.text) for b in blocks],
        layout=LetterLayoutOut(**workspace.letter_layout()),
    )


@router.get("/{job_id}/drafts/{revision_id}")
def get_draft(job_id: int, revision_id: str, _user: CurrentUser) -> DraftRevision:
    return _revision(job_id, revision_id)


@router.post("/{job_id}/drafts/{revision_id}/approve")
def approve_draft(job_id: int, revision_id: str, _user: CurrentUser) -> ApprovalInfo:
    """Approve the newest revision of a finished application. An older revision can't be
    approved (409 `stale_revision`)."""
    return ApprovalInfo.of(workspace.approve_revision(job_id, revision_id))


@router.delete("/{job_id}/approval")
def revoke_approval(job_id: int, _user: CurrentUser) -> ApprovalInfo:
    """Withdraw the approval of the job's drafts."""
    return ApprovalInfo.of(draft_approval.revoke(job_id))


@router.get(
    "/{job_id}/drafts/{revision_id}/export",
    response_class=Response,
    responses=_EXPORT_RESPONSES,
)
def export_draft(
    job_id: int,
    revision_id: str,
    _user: CurrentUser,
    file_format: Annotated[Literal["pdf", "docx"], Query(alias="format")] = "pdf",
    final: Annotated[
        bool, Query(description="The file to send: only the approved revision is allowed.")
    ] = False,
) -> Response:
    """Download one revision's cover letter as PDF or Word. With `final=true` the revision
    must be the approved, newest one (409 `approval_required` otherwise)."""
    file = workspace.export_revision(job_id, revision_id, file_format, final=final)
    return Response(
        content=file.data,
        media_type=file.mime,
        headers={
            "Content-Disposition": f'attachment; filename="{file.file_name}"',
            "X-Export-Fallback": "true" if file.fell_back else "false",
            "Cache-Control": "no-store",
        },
    )


@router.get("/{job_id}/drafts/{revision_id}/text")
def draft_text(job_id: int, revision_id: str, _user: CurrentUser) -> DraftText:
    return DraftText(revision_id=revision_id, text=workspace.revision_text(job_id, revision_id))


# ---------------------------------------------------------------- ratings and "applied"


class RatingRequest(BaseModel):
    target: Literal["letter", "bullets"]
    rating: Literal[1, -1]  # +1 = thumbs up, -1 = thumbs down
    comment: str = Field(default="", max_length=C.FEEDBACK_COMMENT_MAX_CHARS * 2)


class RatingOut(BaseModel):
    """A saved rating. `revision_id` is the exact draft revision it is about (null for
    ratings of the interview or from before revisions were recorded)."""

    id: int
    target: str  # letter | bullets | interview | fit
    rating: int
    comment: str = ""
    revision_id: str | None = None
    created_at: datetime | None = None


class RatingSaved(BaseModel):
    rating: RatingOut
    # Started after a thumbs down with a comment when the same complaint may repeat.
    learn_run: RunOut | None = None


class AppliedRequest(BaseModel):
    # The approved revision the user sent.
    revision_id: str = Field(min_length=1, max_length=64)


@router.get("/{job_id}/ratings")
def list_ratings(job_id: int, _user: CurrentUser) -> list[RatingOut]:
    """The user's ratings for this job, newest first (so the page can show them again)."""
    return [RatingOut(**vars(rating)) for rating in workspace.list_ratings(job_id)]


@router.post("/{job_id}/drafts/{revision_id}/ratings", status_code=status.HTTP_201_CREATED)
def rate_draft(
    job_id: int, revision_id: str, body: RatingRequest, _user: CurrentUser
) -> RatingSaved:
    """Rate the letter or the bullets of one revision. The rating is stored with that
    revision, which records the model and prompts that produced it."""
    rating, learn = workspace.rate_revision(
        job_id, revision_id, body.target, body.rating, body.comment
    )
    learn_run = None
    if learn:
        target = body.target
        learn_run = _learn_run(
            job_id,
            f"rating:{rating.id}",
            lambda _checked, progress: workspace.run_learn_from_ratings(job_id, target, progress),
        )
    return RatingSaved(rating=RatingOut(**vars(rating)), learn_run=learn_run)


@router.post("/{job_id}/apply")
def mark_applied(job_id: int, body: AppliedRequest, _user: CurrentUser) -> TransitionOut:
    """Record "I applied with this letter": moves the card to Applied. The revision must be
    the approved, newest one (409 `approval_required` otherwise)."""
    return TransitionOut.of(workspace.mark_applied(job_id, body.revision_id))


# ---------------------------------------------------------------- company research


class WebResultOut(BaseModel):
    """One web search hit. Title and content are untrusted text from the web; `url` is for
    the user to open, the server does not fetch it."""

    title: str
    url: str
    content: str
    published: str | None = None  # ISO date, only for news


class CompanyResearchOut(BaseModel):
    company: str
    brief: CompanyBrief
    sources: list[WebResultOut]
    focus: str | None = None
    researched_at: datetime
    # News of the last 12 months, newest first; null for research saved before news existed.
    news: list[WebResultOut] | None = None


class CompanyState(BaseModel):
    """The saved company research (null if none yet) and whether research can run."""

    research: CompanyResearchOut | None = None
    available: bool  # web search is set up on this server
    company_known: bool  # the job names its company (research needs the name)
    latest_run: RunOut | None = None


class CompanyResearchRequest(BaseModel):
    focus: str | None = Field(default=None, max_length=C.FOCUS_MAX_CHARS * 2)


def _company_subject(job_id: int) -> str:
    return f"job:{job_id}:company"


def _salary_subject(job_id: int) -> str:
    return f"job:{job_id}:salary"


def _latest(subject: str) -> RunOut | None:
    latest = runs.latest(subject)
    return RunOut.of(latest) if latest else None


@router.get("/{job_id}/company")
def get_company(job_id: int, _user: CurrentUser) -> CompanyState:
    known = workspace.company_known(job_id)  # also checks that the job is the user's
    research = company.saved_research(job_id)
    out = None
    if research is not None:
        out = CompanyResearchOut(
            company=research.company,
            brief=research.brief,
            sources=[WebResultOut(**vars(s)) for s in research.sources],
            focus=research.focus,
            researched_at=research.researched_at,
            news=None
            if research.news is None
            else [WebResultOut(**vars(n)) for n in research.news],
        )
    return CompanyState(
        research=out,
        available=workspace.web_search_available(),
        company_known=known,
        latest_run=_latest(_company_subject(job_id)),
    )


@router.post("/{job_id}/company/research", status_code=status.HTTP_202_ACCEPTED)
def research_company(
    job_id: int,
    _user: CurrentUser,
    body: CompanyResearchRequest | None = None,
    idempotency_key: IdempotencyKey = None,
) -> RunOut:
    """Research the job's company on the web and write a brief (a web search and a model
    call). Read the result with `GET /jobs/{job_id}/company`."""
    focus = body.focus if body else None
    return launch(
        "company_research",
        _company_subject(job_id),
        idempotency_key,
        lambda: workspace.check_company_research(job_id, focus),
        lambda clean, progress: workspace.run_company_research(job_id, clean, progress),
        join_active=True,
    )


# ---------------------------------------------------------------- salary estimate


class SalaryState(BaseModel):
    """The saved salary estimate (null if none yet), its sources split into the ones the
    range is built from and the ones that were dropped (with the reason), and whether an
    estimate can run."""

    estimate: SalaryEstimate | None = None
    used_sources: list[NormalisedSalary] = Field(default_factory=list)
    dropped_sources: list[NormalisedSalary] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER
    available: bool
    latest_run: RunOut | None = None


@router.get("/{job_id}/salary")
def get_salary(job_id: int, _user: CurrentUser) -> SalaryState:
    workspace.company_known(job_id)  # checks that the job is the user's
    estimate = salary.saved_estimate(job_id)
    points = estimate.data_points if estimate else []
    return SalaryState(
        estimate=estimate,
        used_sources=[p for p in points if p.dropped_reason is None and not p.from_posting],
        dropped_sources=[p for p in points if p.dropped_reason is not None],
        available=workspace.web_search_available(),
        latest_run=_latest(_salary_subject(job_id)),
    )


@router.post("/{job_id}/salary/estimate", status_code=status.HTTP_202_ACCEPTED)
def estimate_salary(
    job_id: int, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Estimate the job's salary range from web data. Read the result with
    `GET /jobs/{job_id}/salary`."""
    return launch(
        "estimate_salary",
        _salary_subject(job_id),
        idempotency_key,
        lambda: workspace.check_salary_estimate(job_id),
        lambda _checked, progress: workspace.run_salary_estimate(job_id, progress),
        join_active=True,
    )
