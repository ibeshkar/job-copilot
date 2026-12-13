# What: the write side of the job workspace for the web API: create a card from pasted text
#       or a typed link, edit it, run each workflow step as one background action (start,
#       retry, the three reviews), save an edited draft as a new revision, approve a revision,
#       export, rate, mark as applied, and the company and salary look-ups.
# Why: the Streamlit pages did parts of this themselves (which claims were ticked, how the
#      letter form becomes a letter, save-then-learn, rate-then-learn). The web API needs
#      those rules on the server, each step checked before it starts (so a wrong request is
#      refused at once instead of becoming a failed run) and reported with a typed result.
#      The graph is only reached through app/services/applications.py.
# Used by: app/api/routers/jobs.py, app/api/routers/workflow.py, tests.

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from sqlmodel import select

from app.agent.state import UNKNOWN_COMPANY, CoverLetter, Drafts
from app.companies import service as companies
from app.config import get_settings
from app.db import repo
from app.db.models import Draft, Feedback, JobStatus, utc_now
from app.services import applications, board, company, draft_approval, export, learning, salary
from app.services.applications import ProgressFn, RunResult
from app.services.conflicts import (
    ConflictError,
    FeatureUnavailableError,
    NotWaitingError,
    SetupIncompleteError,
    StaleRevisionError,
    error_for_message,
)
from app.services.export import LAYOUT, ExportFile, LetterBlock
from app.services.readiness import get_setup_status
from app.services.workspace_views import aware, version_of_job
from app.utils.errors import ConfigError, InvalidInputError
from app.validation import validators as V
from app.validation.models import (
    ClaimEdit,
    CompanyFocusInput,
    ContextInput,
    FeedbackCommentInput,
    InstructionInput,
    RenameJobInput,
    check_input,
    validate_input,
)

LINK_IN_TEXT_MESSAGE = (
    "This looks like a link, not a posting. Enter it in the link field, or paste the posting's "
    "text here."
)
NOTHING_TO_ADD_MESSAGE = "Please paste the job posting, or enter a link to it."
KEEP_ONE_CLAIM_MESSAGE = "Keep at least one claim, otherwise there is nothing true to write about."
NO_DRAFTS_MESSAGE = "There are no drafts to edit yet. They appear after the claim check."
COMPANY_UNKNOWN_MESSAGE = "The posting doesn't name the company. Add its name to the job first."
WEB_SEARCH_MESSAGE = "This needs web search, which isn't set up on this server."
_BULLET_MARKS = "-•*"


# ---------------------------------------------------------------- what the server can do


def ai_available() -> bool:
    """True if model calls can run: a provider key, or offline mode with its stand-ins."""
    settings = get_settings()
    return settings.has_llm_key or settings.offline_mode


def web_search_available() -> bool:
    """True if company research and salary estimates can run (they search the web)."""
    settings = get_settings()
    return (settings.has_tavily_key and settings.has_llm_key) or settings.offline_mode


def require_ai() -> None:
    """Refuse at once when no model is configured (instead of starting a run that fails).

    Raises:
        ConfigError: no provider key and not in offline mode.
    """
    if not ai_available():
        raise ConfigError("No LLM key configured")


def require_setup() -> None:
    """Refuse an analysis that can only fail: it needs a profile and at least one document.

    Raises:
        SetupIncompleteError: the profile or the documents are missing.
    """
    status = get_setup_status()
    if not status.is_ready:
        raise SetupIncompleteError(
            "Setup incomplete", user_message=status.message.replace("**", "")
        )


# ---------------------------------------------------------------- job cards


# Stages a card can only reach after an application was sent: adding a card there needs the
# date the user applied (typed by them; nothing is inferred from a link being opened).
STAGES_AFTER_APPLYING = frozenset(
    {JobStatus.APPLIED.value, JobStatus.INTERVIEW.value, JobStatus.OFFER.value}
)
APPLIED_AT_MISSING_MESSAGE = "Enter the date you applied."
APPLIED_AT_FUTURE_MESSAGE = "The date you applied can't be in the future."
APPLIED_AT_SAVED_MESSAGE = "A saved job has no application date. Choose another stage."


def _applied_day(value: date) -> datetime:
    """A typed application day as a stored datetime. Noon UTC keeps the same calendar day in
    every time zone from UTC-11 to UTC+11, so the card shows the day the user typed."""
    return datetime.combine(value, time(12), tzinfo=UTC)


def _stage_errors(stage: str, applied_at: date | None) -> dict[str, str]:
    errors: dict[str, str] = {}
    if stage not in {status.value for status in JobStatus}:
        allowed = ", ".join(status.value for status in JobStatus)
        return {"stage": f"Unknown stage {stage!r}. Allowed: {allowed}."}
    if applied_at is None:
        if stage in STAGES_AFTER_APPLYING:
            errors["applied_at"] = APPLIED_AT_MISSING_MESSAGE
    elif stage == JobStatus.SAVED.value:
        errors["applied_at"] = APPLIED_AT_SAVED_MESSAGE
    # One day of slack: the user's "today" may already be tomorrow in UTC.
    elif applied_at > datetime.now(UTC).date() + timedelta(days=1):
        errors["applied_at"] = APPLIED_AT_FUTURE_MESSAGE
    return errors


def create_job(
    *,
    text: str | None = None,
    url: str | None = None,
    title: str = "",
    company: str = "",
    stage: str = JobStatus.SAVED.value,
    applied_at: date | None = None,
) -> int:
    """Create a card from a pasted posting, or from a link the user typed. No model call and
    no download happen here; the analysis is a separate step (`run_start`).

    Args:
        text: the pasted posting. With text, `url` is only kept as the card's link: it is
            never downloaded.
        url: the posting's link. Without text, the analysis downloads this link (the user
            typing it into the add-job form is the authorisation for exactly that).
        title, company: optional names; the analysis fills them in otherwise.
        stage: the column the card starts in ("saved" by default). A later column is reached
            through the board service, so the move is in the card's history and undoable.
        applied_at: the day the user applied, as they typed it. Required for Applied,
            Interview and Offer, optional for Rejected, refused for Saved.

    Returns:
        The new job's id.

    Raises:
        InvalidInputError: {field: message} for `text`, `url`, `title` or `company`.
    """
    errors: dict[str, str] = {}
    clean_text, clean_url = "", ""
    has_text = bool(V.clean_multiline(text))
    if has_text:
        if V.looks_like_url(text or ""):
            errors["text"] = LINK_IN_TEXT_MESSAGE
        else:
            try:
                clean_text = V.job_text(text)
            except ValueError as exc:
                errors["text"] = str(exc)
    try:
        clean_url = V.url(url, label="job link")
    except ValueError as exc:
        errors["url"] = str(exc)
    if not has_text and not clean_url and "url" not in errors:
        errors["text"] = NOTHING_TO_ADD_MESSAGE
    names, name_errors = check_input(RenameJobInput, {"title": title, "company": company})
    errors.update(name_errors)
    errors.update(_stage_errors(stage, applied_at))
    if errors or names is None:
        raise InvalidInputError(errors)
    with repo.session_scope() as session:
        job = repo.create_job(
            session,
            title=names.title or applications.PLACEHOLDER_TITLE,
            company=names.company or applications.PLACEHOLDER_COMPANY,
            url=clean_url or None,
            raw_text=clean_text,
        )
        job_id = job.id
        if stage != JobStatus.SAVED.value:
            board.transition(
                job_id,
                stage,
                source="manual",
                reason="Added in this stage by you.",
                session=session,
            )
        if applied_at is not None:
            job.applied_at = _applied_day(applied_at)
            session.add(job)
        return job_id


def update_job(
    job_id: int,
    *,
    title: str | None = None,
    company: str | None = None,
    notes: str | None = None,
    next_action: str | None = None,
    next_action_date: date | None = None,
    company_domain: str | None = None,
    changed: set[str],
) -> list[str]:
    """Change the card's names, notes and next action, and the employer's domain its logo
    uses. Only the fields named in `changed` are written; the others keep their value.

    `company_domain`: a domain ("acme.com") or "" (no logo) is the user's own choice and is
    never replaced; None goes back to the domain found automatically.

    Returns:
        Warnings that didn't block saving, e.g. a due date in the past.

    Raises:
        NotFoundError: no such job for this user.
        InvalidInputError: a value is too long, or the domain is not a bare domain.
    """
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
        if "company_domain" in changed:
            try:
                companies.set_user_domain(session, row, company_domain)
            except ValueError as exc:
                raise InvalidInputError({"company_domain": str(exc)}) from exc
            row.updated_at = utc_now()
            session.add(row)
            session.commit()
            session.refresh(row)
    warnings: list[str] = []
    if changed & {"title", "company"}:
        applications.rename_job(job_id, title or "", company or "")
    if changed & {"notes", "next_action", "next_action_date"}:
        due = aware(row.next_action_date)
        warnings = applications.save_notes(
            job_id,
            notes if "notes" in changed and notes is not None else row.notes,
            next_action if "next_action" in changed else row.next_action,
            next_action_date if "next_action_date" in changed else (due.date() if due else None),
            keep_time=due,
        )
    return warnings


def delete_job(job_id: int) -> None:
    """Delete a job with its drafts, approval, saved workflow, interview and research.

    Raises:
        NotFoundError: no such job for this user.
    """
    applications.delete_job(job_id)


# ---------------------------------------------------------------- workflow steps (runs)


@dataclass
class StepResult:
    """What one background workflow step reports; stored as the run's result.

    With `ok=False` the run is recorded as failed with `code`, `message` and `retryable`;
    `failed_step` and `preserved` say where it stopped and what is already saved.
    """

    ok: bool
    job_id: int
    stage: str = ""  # the workflow stage after the step
    message: str = ""
    code: str = ""
    retryable: bool = False
    failed_step: str = ""
    preserved: list[str] = field(default_factory=list)
    retry_action: str = ""


def _link(job_id: int) -> str | None:
    with repo.session_scope() as session:
        return repo.get_job(session, job_id).url


def _keep_link(job_id: int, link: str | None) -> None:
    """Put the card's link back if the step cleared it.

    The workflow copies the analysed posting onto the card, and a pasted posting has no
    source link, so the link the user (or a discovered listing) gave the card would be lost.
    """
    if not link:
        return
    with repo.session_scope() as session:
        if repo.get_job(session, job_id).url is None:
            repo.update_job(session, job_id, url=link)


def step_result(result: RunResult, job_id: int, stage: str) -> StepResult:
    """Translate a service's `RunResult` into the result a run records. `stage` is where
    the workflow (or interview) stands after the step."""
    if result.ok:
        return StepResult(ok=True, job_id=job_id, stage=stage)
    code = getattr(result, "code", "") or ""
    retryable = getattr(result, "retryable", None)
    if not code:  # a result from before failures carried a code: read it off the message
        known = error_for_message(result.message)
        code, retryable = known.code, known.retryable
    return StepResult(
        ok=False,
        job_id=job_id,
        stage=stage,
        message=result.message,
        code=code,
        retryable=bool(retryable),
        failed_step=getattr(result, "failed_step", "") or "",
        preserved=list(getattr(result, "preserved", []) or []),
        retry_action=getattr(result, "retry_action", "") or "",
    )


def _step(job_id: int, call: Callable[[], RunResult]) -> StepResult:
    """Run one service call of the workflow and translate its result."""
    link = _link(job_id)
    result = call()
    _keep_link(job_id, link)
    return step_result(result, job_id, applications.get_workflow_view(job_id).stage)


def require_stage(job_id: int, *stages: str) -> str:
    """The job's workflow stage, if it is one of `stages`.

    Raises:
        NotFoundError: no such job for this user.
        NotWaitingError: the workflow is at another stage.
    """
    stage = applications.get_workflow_view(job_id).stage
    if stage not in stages:
        raise NotWaitingError(f"Job {job_id} is at {stage}, not at {' / '.join(stages)}")
    return stage


def check_start(job_id: int, *, restart: bool = False) -> None:
    """Check that the analysis of this job can start (or restart after a rejected input).

    Raises:
        NotFoundError, ConfigError, SetupIncompleteError: see the checks.
        ConflictError: the analysis already ran (use retry or the pending review instead).
    """
    stage = applications.get_workflow_view(job_id).stage
    require_ai()
    if restart and stage != "failed":
        raise ConflictError(
            f"Job {job_id} is at {stage}",
            user_message="Only an analysis that was stopped by a problem can be restarted.",
        )
    if not restart and stage not in ("not_started", "interrupted"):
        raise ConflictError(
            f"Job {job_id} is at {stage}", user_message="This job's analysis has already run."
        )
    require_setup()


def run_start(job_id: int, on_progress: ProgressFn, *, restart: bool = False) -> StepResult:
    """Run the fit analysis until it pauses at the fit review."""
    return _step(job_id, lambda: applications.start_analysis(job_id, on_progress, restart=restart))


def check_retry(job_id: int) -> None:
    """Check that there is a broken-off run to continue.

    Raises:
        NotWaitingError: nothing stopped mid-way.
    """
    require_ai()
    require_stage(job_id, "interrupted", "not_started")


def run_retry(job_id: int, on_progress: ProgressFn) -> StepResult:
    """Continue a run that stopped mid-way from its last saved step. A run without any
    saved step starts from the posting text on the card (never from a listing's link)."""
    return _step(job_id, lambda: applications.start_analysis(job_id, on_progress))


def check_fit_review(job_id: int, action: str, text: str | None) -> str | None:
    """Validate a fit-review decision before it runs. Returns the cleaned context.

    Raises:
        NotWaitingError: the job isn't waiting at the fit review.
        InvalidInputError: "add_context" without usable text.
    """
    require_ai()
    require_stage(job_id, "fit_review")
    if action != "add_context":
        return None
    return validate_input(ContextInput, {"text": text}).text


def run_fit_review(
    job_id: int, action: str, text: str | None, on_progress: ProgressFn
) -> StepResult:
    return _step(job_id, lambda: applications.submit_fit_review(job_id, action, text, on_progress))


@dataclass
class ClaimChoice:
    """The user's decision on one claim, as the web form sends it."""

    id: str
    action: Literal["approve", "edit", "reject"]
    text: str | None = None


def check_claim_review(job_id: int, choices: list[ClaimChoice]) -> list[dict]:
    """Turn the form's choices into the workflow's decisions, checked against the claims
    that are really waiting.

    Rules: a claim that is not mentioned counts as rejected; "edit" with unchanged wording
    is an approval; an edited wording must pass the claim rules; at least one claim stays.

    Returns:
        [{"id", "action": "approve" | "edit" | "remove", "text"}] for `run_claim_review`.

    Raises:
        NotWaitingError: the job isn't waiting at the claim check.
        InvalidInputError: an unknown claim id, a bad wording, or nothing kept.
    """
    require_ai()
    require_stage(job_id, "claim_check")
    claims = {c.id: c for c in applications.get_workflow_view(job_id).claims}
    errors: dict[str, str] = {}
    decisions: list[dict] = []
    for choice in choices:
        claim = claims.get(choice.id)
        if claim is None:
            errors[f"decisions.{choice.id}"] = "This claim doesn't exist (anymore)."
            continue
        if choice.action == "reject":
            decisions.append({"id": choice.id, "action": "remove", "text": None})
            continue
        if choice.action == "edit" and V.clean_line(choice.text) != claim.text:
            clean, problems = check_input(ClaimEdit, {"text": choice.text})
            if clean is None:
                errors[f"decisions.{choice.id}"] = problems["text"]
                continue
            decisions.append({"id": choice.id, "action": "edit", "text": clean.text})
            continue
        decisions.append({"id": choice.id, "action": "approve", "text": None})
    if not errors and not any(d["action"] != "remove" for d in decisions):
        errors["decisions"] = KEEP_ONE_CLAIM_MESSAGE
    if errors:
        raise InvalidInputError(errors)
    return decisions


def run_claim_review(job_id: int, decisions: list[dict], on_progress: ProgressFn) -> StepResult:
    """Resume the claim check with checked decisions and write the drafts."""
    return _step(job_id, lambda: applications.submit_claim_review(job_id, decisions, on_progress))


# ---------------------------------------------------------------- drafts


@dataclass
class LetterFields:
    """The cover letter form. None for `sender_name` / `recipient_name` keeps the value of
    the revision that is being edited (the form doesn't show them)."""

    body_paragraphs: list[str]
    recipient_company: str = ""
    recipient_department: str | None = None
    recipient_city_country: str | None = None
    recipient_name: str | None = None
    subject: str = ""
    salutation: str = ""
    closing: str = ""
    sender_name: str | None = None


def _clean_bullets(bullets: list[str]) -> list[str]:
    """One bullet per entry: a leading "-", "•" or "*" and empty entries are dropped."""
    cleaned = [V.clean_line(b).lstrip(_BULLET_MARKS).strip() for b in bullets]
    return [b for b in cleaned if b]


def drafts_from_form(
    bullets: list[str], letter: LetterFields, base: Drafts | None = None
) -> Drafts:
    """Build `Drafts` from the editor's fields (the rules the Streamlit page applied):
    empty optional recipient lines become None, empty paragraphs are dropped, bullet marks
    are stripped. Field rules (lengths, at least one paragraph) are checked on save."""
    kept = base.cover_letter if base else None
    cover = CoverLetter(
        recipient_company=V.clean_line(letter.recipient_company),
        recipient_department=V.clean_line(letter.recipient_department) or None,
        recipient_city_country=V.clean_line(letter.recipient_city_country) or None,
        recipient_name=(
            V.clean_line(letter.recipient_name) or None
            if letter.recipient_name is not None
            else (kept.recipient_name if kept else None)
        ),
        subject=V.clean_line(letter.subject),
        salutation=V.clean_line(letter.salutation),
        body_paragraphs=[p for p in (V.clean_multiline(p) for p in letter.body_paragraphs) if p],
        closing=V.clean_line(letter.closing),
        sender_name=(
            V.clean_line(letter.sender_name)
            if letter.sender_name is not None
            else (kept.sender_name if kept else "")
        ),
    )
    return Drafts(cv_bullets=_clean_bullets(bullets), cover_letter=cover, used_claim_ids=[])


def _newest(job_id: int) -> Draft | None:
    with repo.session_scope() as session:
        repo.get_job(session, job_id)
        return repo.latest_draft(session, job_id)


def require_newest(job_id: int, revision_id: str) -> Draft:
    """The job's newest draft revision, if `revision_id` names it.

    Raises:
        NotFoundError: the job or revision is not the current user's.
        StaleRevisionError: a newer revision exists.
    """
    with repo.session_scope() as session:
        draft = draft_approval.find_revision(session, job_id, revision_id)
        newest = repo.latest_draft(session, job_id)
    if newest is None or newest.id != draft.id:
        raise StaleRevisionError(f"Revision {revision_id} is not the newest of job {job_id}")
    return draft


def _drafts_of(row: Draft) -> Drafts:
    return version_of_job(row.job_id, row.id).drafts


@dataclass
class DraftDecision:
    """A checked draft-review decision, ready for `run_draft_review`."""

    action: Literal["accept", "regenerate"]
    revision_id: str
    edited: Drafts | None = None
    section: str | None = None
    instruction: str | None = None


def check_draft_review(
    job_id: int,
    action: Literal["accept", "regenerate"],
    revision_id: str,
    *,
    bullets: list[str] | None = None,
    letter: LetterFields | None = None,
    section: str | None = None,
    instruction: str | None = None,
) -> DraftDecision:
    """Validate a draft-review decision before it runs.

    `revision_id` is the revision the user looked at; it must still be the newest one. Edits
    sent with the decision (`bullets` and `letter`) are validated here. Without them, an
    edited revision the user saved earlier is what gets accepted (or kept, when one section
    is regenerated), so edits survive a page refresh.

    Raises:
        NotWaitingError: the job isn't waiting at the draft review.
        StaleRevisionError: the user looked at an older revision.
        InvalidInputError: a bullet, a letter field or the instruction breaks a rule.
    """
    require_ai()
    require_stage(job_id, "draft_review")
    newest = require_newest(job_id, revision_id)
    edited: Drafts | None = None
    if bullets is not None and letter is not None:
        edited = applications.validate_drafts(drafts_from_form(bullets, letter, _drafts_of(newest)))
    elif newest.is_user_edited:
        edited = _drafts_of(newest)
    clean = validate_input(InstructionInput, {"instruction": instruction}).instruction or None
    return DraftDecision(action, revision_id, edited, section, clean)


def run_draft_review(job_id: int, decision: DraftDecision, on_progress: ProgressFn) -> StepResult:
    """Resume the draft review. After "accept", the newest revision (the accepted text, with
    the user's edits) becomes the approved revision."""
    require_newest(job_id, decision.revision_id)  # nothing newer arrived while this waited
    result = _step(
        job_id,
        lambda: applications.submit_draft_review(
            job_id,
            decision.action,
            edited=decision.edited,
            section=decision.section,
            instruction=decision.instruction,
            on_progress=on_progress,
        ),
    )
    if result.ok and decision.action == "accept" and result.stage == "finished":
        newest = _newest(job_id)
        if newest is not None:
            draft_approval.approve(job_id, newest.revision_id, source="draft_review")
    return result


@dataclass
class SavedRevision:
    """The outcome of saving an edit. `saved=False`: nothing changed, no new revision."""

    saved: bool
    revision_id: str
    learn: bool  # True if the edit can teach style rules (start `run_learn_from_edit`)


def save_revision(
    job_id: int, base_revision_id: str, bullets: list[str], letter: LetterFields
) -> SavedRevision:
    """Save the user's edit as a NEW revision. The edited revision itself never changes, and
    an approval stays with the revision it was given for: after this call the job needs
    review again until the new revision is approved.

    Args:
        base_revision_id: the revision the editor was opened on. It must be the newest one,
            so two tabs can't silently overwrite each other's work.

    Raises:
        NotFoundError: the job or revision is not the current user's.
        ConflictError: there are no drafts yet.
        StaleRevisionError: a newer revision exists.
        InvalidInputError: a bullet or letter field breaks a rule; nothing is saved.
    """
    stage = applications.get_workflow_view(job_id).stage
    if stage not in ("draft_review", "finished"):
        raise ConflictError(f"Job {job_id} has no drafts", user_message=NO_DRAFTS_MESSAGE)
    base = require_newest(job_id, base_revision_id)
    drafts = drafts_from_form(bullets, letter, _drafts_of(base))
    saved = applications.save_edited_drafts(job_id, drafts)
    newest = _newest(job_id)
    assert newest is not None  # `base` exists, so the job has drafts
    # During the draft review the workflow itself learns from the edits at "accept".
    return SavedRevision(saved, newest.revision_id, learn=saved and stage == "finished")


@dataclass
class LearnResult:
    """What a learning run learned: [{"key", "rule"}]; `key` undoes a rule."""

    job_id: int
    rules: list[dict[str, str]] = field(default_factory=list)


def run_learn_from_edit(job_id: int, revision_id: str, on_progress: ProgressFn) -> LearnResult:
    """Learn style rules from the difference between a revision and the one before it."""
    with repo.session_scope() as session:
        after = draft_approval.find_revision(session, job_id, revision_id)
        before = session.exec(
            select(Draft)
            .where(Draft.job_id == job_id, Draft.version < after.version)
            .order_by(Draft.version.desc())  # type: ignore[attr-defined]
        ).first()
    if before is None:
        return LearnResult(job_id)
    on_progress("Learning from your edits…")
    learned = learning.learn_from_edit(job_id, _drafts_of(before), _drafts_of(after))
    on_progress(f"Learned {len(learned)} style rule(s) from your edits")
    return LearnResult(job_id, [{"key": r.key, "rule": r.rule} for r in learned])


def approve_revision(job_id: int, revision_id: str) -> draft_approval.ApprovalState:
    """Approve the newest revision of a finished application.

    Raises:
        NotWaitingError: the drafts are still in the workflow's draft review (accept them
            there), or there is nothing to approve.
        StaleRevisionError: a newer revision exists.
    """
    require_stage(job_id, "finished")
    return draft_approval.approve(job_id, revision_id)


def preview_letter(job_id: int, letter: LetterFields) -> list[LetterBlock]:
    """The letter's lines as the PDF shows them, for a live preview while editing."""
    newest = _newest(job_id)
    base = _drafts_of(newest) if newest else None
    return applications.cover_letter_blocks(job_id, drafts_from_form([], letter, base).cover_letter)


def letter_layout() -> dict[str, float]:
    """The sizes the PDF uses (points; margin in cm), so the preview can match it."""
    return {
        "margin_cm": LAYOUT.margin_cm,
        "body_pt": LAYOUT.body_pt,
        "name_pt": LAYOUT.name_pt,
        "contact_pt": LAYOUT.contact_pt,
        "line_spacing": LAYOUT.line_spacing,
        "paragraph_gap_pt": LAYOUT.paragraph_gap_pt,
        "block_gap_pt": LAYOUT.block_gap_pt,
    }


def export_revision(
    job_id: int, revision_id: str, kind: Literal["pdf", "docx"], *, final: bool
) -> ExportFile:
    """One revision's cover letter as a PDF or Word file.

    Args:
        final: the file the user sends. Only the approved revision can be exported as
            final; any revision can be exported as a working copy.

    Raises:
        NotFoundError: the job or revision is not the current user's.
        ApprovalRequiredError: `final` and this revision is not the approved, newest one.
    """
    if final:
        draft = draft_approval.require_approved(job_id, revision_id)
    else:
        with repo.session_scope() as session:
            draft = draft_approval.find_revision(session, job_id, revision_id)
    return applications.export_cover_letter(job_id, _drafts_of(draft).cover_letter, kind)


def revision_text(job_id: int, revision_id: str) -> str:
    """One revision as plain text (bullets and letter), for copying."""
    with repo.session_scope() as session:
        draft = draft_approval.find_revision(session, job_id, revision_id)
        row = repo.get_job(session, job_id)
    return export.drafts_to_text(_drafts_of(draft), row.title, row.company)


def mark_applied(job_id: int, revision_id: str) -> board.Transition:
    """Move the card to Applied, recording which approved letter was used.

    Raises:
        ApprovalRequiredError: this revision is not the approved, newest one.
    """
    draft = draft_approval.require_approved(job_id, revision_id)
    return board.transition(
        job_id,
        "applied",
        source="manual",
        reason=f"You applied with cover letter version {draft.version}",
    )


# ---------------------------------------------------------------- ratings


@dataclass
class Rating:
    """A saved 👍 / 👎, linked to the exact revision it is about."""

    id: int
    target: str
    rating: int
    comment: str
    revision_id: str | None
    created_at: datetime | None


def _rating(row: Feedback, revisions: dict[int, str]) -> Rating:
    return Rating(
        id=row.id,
        target=row.target,
        rating=row.rating,
        comment=row.comment,
        revision_id=revisions.get(row.draft_id) if row.draft_id else None,
        created_at=aware(row.created_at),
    )


def list_ratings(job_id: int) -> list[Rating]:
    """The current user's ratings of this job's drafts and interview, newest first."""
    with repo.session_scope() as session:
        repo.get_job(session, job_id)
        revisions = {d.id: d.revision_id for d in repo.list_drafts(session, job_id)}
        rows = [r for r in repo.list_feedback(session) if r.job_id == job_id]
    return [_rating(row, revisions) for row in rows]


def rate_revision(
    job_id: int, revision_id: str, target: Literal["letter", "bullets"], rating: int, comment: str
) -> tuple[Rating, bool]:
    """Save a rating of one revision's letter or bullets.

    Returns:
        (the saved rating, whether a learning run is worth starting: a 👎 with a comment,
        when at least two such comments exist for this target).

    Raises:
        NotFoundError: the job or revision is not the current user's.
        InvalidInputError: the comment is too long.
    """
    clean = validate_input(FeedbackCommentInput, {"comment": comment}).comment
    with repo.session_scope() as session:
        draft = draft_approval.find_revision(session, job_id, revision_id)
    applications.rate_drafts(job_id, target, rating, clean, draft_id=draft.id)
    with repo.session_scope() as session:
        rows = repo.list_feedback(session, target)
    saved = next(r for r in rows if r.job_id == job_id and r.draft_id == draft.id)
    complaints = [r for r in rows if r.rating == -1 and r.comment.strip()]
    learn = rating == -1 and bool(clean) and len(complaints) >= 2
    return _rating(saved, {draft.id: draft.revision_id}), learn


def run_learn_from_ratings(job_id: int, target: str, on_progress: ProgressFn) -> LearnResult:
    """Turn a complaint that repeats in 👎 comments into a style rule."""
    on_progress("Learning from your feedback…")
    learned = learning.learn_from_ratings(target)
    on_progress(f"Learned {len(learned)} style rule(s) from your feedback")
    return LearnResult(job_id, [{"key": r.key, "rule": r.rule} for r in learned])


# ---------------------------------------------------------------- company and salary


@dataclass
class Lookup:
    """What a company or salary run reports. The page reads the saved result afterwards."""

    job_id: int
    kind: str


def _named_company(job_id: int) -> str:
    with repo.session_scope() as session:
        return repo.get_job(session, job_id).company


def company_known(job_id: int) -> bool:
    return _named_company(job_id) not in (UNKNOWN_COMPANY, applications.PLACEHOLDER_COMPANY)


def check_company_research(job_id: int, focus: str | None) -> str | None:
    """Validate a research request before it runs. Returns the cleaned focus.

    Raises:
        NotFoundError: no such job for this user.
        FeatureUnavailableError: web search isn't configured.
        ConflictError: the job has no company name yet.
        InvalidInputError: the focus is too long.
    """
    known = company_known(job_id)
    if not web_search_available():
        raise FeatureUnavailableError("No web search", user_message=WEB_SEARCH_MESSAGE)
    if not known:
        raise ConflictError("Company unknown", user_message=COMPANY_UNKNOWN_MESSAGE)
    return validate_input(CompanyFocusInput, {"focus": focus}).focus or None


def run_company_research(job_id: int, focus: str | None, on_progress: ProgressFn) -> Lookup:
    """Search the web about the job's company and save the brief.

    Raises:
        AppError: the search or the brief failed (the typed error of the message).
    """
    on_progress("Searching the web…")
    research, message = company.run_research(job_id, focus)
    if research is None:
        raise error_for_message(message)
    on_progress(f"Wrote the brief from {len(research.sources)} source(s)")
    return Lookup(job_id, "company")


def check_salary_estimate(job_id: int) -> None:
    """Raises: NotFoundError (not this user's job), FeatureUnavailableError (no web search)."""
    _named_company(job_id)
    if not web_search_available():
        raise FeatureUnavailableError("No web search", user_message=WEB_SEARCH_MESSAGE)


def run_salary_estimate(job_id: int, on_progress: ProgressFn) -> Lookup:
    """Estimate the job's salary range from web data and cache it."""
    on_progress("Searching salary data…")
    estimate, message = salary.run_estimate(job_id)
    if estimate is None:
        raise error_for_message(message)
    on_progress("Estimated the range" if estimate.status == "ok" else "Not enough data")
    return Lookup(job_id, "salary")
