# What: everything the Board and Job workspace pages do with jobs: add a job and run the fit
#       analysis (with progress messages), read where a job's workflow stands (including style
#       rules learned at acceptance), resume the three reviews (fit, claim check, drafts), draft
#       versions, ratings and export, change a job's board column, delete a job.
# Why: it implements the Streamlit + LangGraph interrupt pattern (docs/ARCHITECTURE.md §4) in one
#      testable place. Pages only draw widgets and call these functions; they never touch the
#      graph or the LLM directly. Every run is wrapped in `track_run(action)` for cost tracking
#      and LangSmith metadata.
# Used by: app/ui/pages/1_board.py, app/ui/pages/2_job_workspace.py, app/agent/deps.py
#          (save_analysis_to_job, save_draft_version), tests/test_applications_service.py.

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Literal

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent import budget
from app.agent.application_graph import get_application_graph, thread_config
from app.agent.interview_graph import interview_thread_id
from app.agent.nodes.evidence import MAX_REWRITES
from app.agent.state import (
    UNKNOWN_COMPANY,
    Claim,
    ClaimReviewDecision,
    CoverLetter,
    DraftReviewDecision,
    Drafts,
    FactCheckReport,
    FitReport,
    FitReviewDecision,
    JobPosting,
    LearnedRuleRef,
    Requirement,
    ReviewAction,
    SalaryEstimate,
    UnsupportedStatement,
    as_learned_rules,
    as_review_action,
)
from app.config import PROJECT_ROOT, get_settings
from app.db import repo
from app.db.models import Draft, Job, JobStatus
from app.memory.store import get_profile
from app.prompts.provenance import current_provenance
from app.services import export
from app.services.company import forget_research
from app.services.export import ExportFile, LetterBlock
from app.services.observability import track_run
from app.utils.errors import (
    AppError,
    ConfigError,
    GuardBlockedError,
    InvalidInputError,
    NotFoundError,
    friendly_message,
)
from app.utils.logging import get_logger, log_exception
from app.validation.models import (
    ClaimEdit,
    ContextInput,
    CoverLetterInput,
    CvBulletsInput,
    InstructionInput,
    JobInput,
    NoteInput,
    RenameJobInput,
    check_input,
    validate_input,
)

logger = get_logger(__name__)

ProgressFn = Callable[[str], None]
Stage = Literal[
    "not_started", "interrupted", "fit_review", "claim_check", "draft_review", "finished", "failed"
]
REVIEW_STAGES = ("fit_review", "claim_check", "draft_review")  # interrupt payload types

SAMPLE_JOBS_DIR = PROJECT_ROOT / "data" / "samples" / "jobs"
PLACEHOLDER_TITLE = "New job"
PLACEHOLDER_COMPANY = "Analysis not finished"


# ---------------------------------------------------------------- data for the pages


# What the user can do after a failed run without repeating a finished step or a saved output.
RETRY_ACTIONS = {
    # `retry_analysis(job_id)` (the 🔁 Retry button): continues from the last saved step.
    "retry_analysis": (
        "Use Retry to continue from the last saved step. Finished steps are not run again "
        "and nothing is saved twice."
    ),
    # The review is still open: `submit_fit_review` / `submit_claim_review` / `submit_draft_review`.
    "resubmit_review": "Your review is still open: submit it again. Nothing was saved twice.",
    # `interview.retry(job_id)`: continues the interview from the last saved step.
    "retry_interview": (
        "Use Retry to continue the interview from the last saved step. Answers already "
        "scored are kept."
    ),
}
FACT_CHECK_UNAVAILABLE = (
    "The AI fact check couldn't be completed for this draft, so it is **not fact-checked**. "
    "Only the basic checks ran (removed claims, numbers, names, banned words). Please read "
    "it carefully before using it."
)


@dataclass
class RunResult:
    """Outcome of starting or resuming a run. `message` is safe to show the user.

    The fields after `message` describe a failure (they keep their defaults when `ok`):
    which step was running, what is already saved, and which action continues from there.
    """

    ok: bool
    job_id: int | None = None
    message: str = ""
    code: str = ""  # the error's stable code, e.g. "ai_rate_limited" (AppError.code)
    retryable: bool = False  # True: the same action can succeed without changing anything
    failed_step: str = ""  # the step that was running, e.g. "Writing the drafts"
    preserved: list[str] = field(default_factory=list)  # finished steps that are saved
    retry_action: str = ""  # a key of RETRY_ACTIONS, or "" if there is nothing to continue

    @property
    def explanation(self) -> str:
        """`message` plus where the run stopped, what is saved and what to do next.

        Example: "The AI service is busy, please retry. Stopped while: Writing the drafts.
        Saved so far: Posting read; 12 requirements extracted. Use Retry to continue …"
        """
        parts = [self.message]
        if self.failed_step:
            parts.append(f"Stopped while: {self.failed_step}.")
        if self.preserved and "Saved so far" not in self.message:
            parts.append(f"Saved so far: {'; '.join(self.preserved)}.")
        if self.retry_action in RETRY_ACTIONS:
            parts.append(RETRY_ACTIONS[self.retry_action])
        return " ".join(part for part in parts if part)


@dataclass
class WorkflowView:
    """Where one job's workflow stands, read from the checkpointer on every page load."""

    job_id: int
    stage: Stage
    job: JobPosting | None = None
    requirements: list[Requirement] = field(default_factory=list)
    fit: FitReport | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    review_action: ReviewAction | None = None
    extra_context: str | None = None
    rag_iterations: int = 0
    claims: list[Claim] = field(default_factory=list)
    new_facts: list[str] = field(default_factory=list)
    drafts: Drafts | None = None
    user_edits: Drafts | None = None
    guard_issues: list[UnsupportedStatement] = field(default_factory=list)
    learned_rules: list[LearnedRuleRef] = field(default_factory=list)  # learned at acceptance
    # "unavailable" = the AI fact check of the current draft gave no verdict: needs review.
    guard_status: Literal["checked", "unavailable"] | None = None
    # "skipped" = learning from the accepted edits failed (the drafts were saved anyway).
    learning_status: Literal["ok", "skipped"] | None = None
    # The runtime judge's result for the current draft: one verdict per statement with the
    # claims and evidence it was checked against; `status` "needs_review" = not fact-checked.
    # None for runs saved before it existed (then only `guard_status` is known).
    fact_check: FactCheckReport | None = None
    # True: a document search fell back to exact words only; evidence may be incomplete.
    evidence_degraded: bool = False


@dataclass
class DraftVersion:
    """One saved version of a job's drafts (a row of the Draft table).

    The fields after `created_at` say what produced it (docs/PROMPTS.md). They are None when
    unknown: versions saved before provenance was recorded, and the model fields of a
    user-edited version, which points at the AI draft it derives from (`parent_draft_id`).
    """

    version: int
    drafts: Drafts
    is_user_edited: bool
    created_at: datetime
    draft_id: int | None = None  # the row id; ratings reference it (Feedback.draft_id)
    revision_id: str | None = None  # uuid hex, never changes
    parent_draft_id: int | None = None
    model: str | None = None  # e.g. "openai/gpt-4o-mini"
    provider: str | None = None  # e.g. "openai"
    gateway: str | None = None  # "openrouter" or "offline"
    prompt_versions: dict[str, str] | None = None  # {"draft_writer": "713a…", …}
    prompt_release: str | None = None
    run_id: str | None = None  # LangSmith metadata `app_run_id` of the run that wrote it
    run_action: str | None = None  # "draft", "redraft", …
    generated_at: datetime | None = None

    @property
    def provenance_known(self) -> bool:
        """True if this version records the model and prompts that produced it."""
        return self.model is not None and self.prompt_versions is not None


@dataclass
class JobCard:
    """What a board card shows."""

    id: int
    title: str
    company: str
    status: str
    fit_score: int | None
    next_action: str | None
    next_action_date: datetime | None
    stage: Stage
    review_action: str | None
    notes: str = ""
    salary: SalaryEstimate | None = None  # the cached estimate, for the board badge


# ---------------------------------------------------------------- graph access


def get_graph() -> CompiledStateGraph:
    """The compiled application graph (built once per process). Tests replace this function."""
    return get_application_graph()


def job_config(job_id: int) -> dict:
    """The graph config (thread id) of one job's workflow run."""
    with repo.session_scope() as session:
        return thread_config(repo.get_job(session, job_id).thread_id)


# Shown in the progress box (app/ui/components.progress_status). A message ending in "…" says
# which step runs now; the others report a finished step. Steps without an entry are quick.
_RUNNING = {
    "input_guard": "Checking your input…",
    "ingest_job": "Reading the posting…",
    "extract_requirements": "Extracting the requirements…",
    "retrieve_evidence": "Searching your documents…",
    "assess_fit": "Scoring the fit…",
    "plan_claims": "Planning claims about you…",
    "remember_confirmed_facts": "Saving the facts you confirmed…",
    "draft_materials": "Writing the drafts…",
    "output_guard": "Fact-checking the drafts…",
    "learn_from_edits": "Learning from your edits…",
    "save_to_tracker": "Saving to your board…",
}
# Fixed labels of finished steps, for "what is already saved" after a stop. They hold no text
# from the posting or the user, so they are safe to show anywhere.
_STEP_DONE = {
    "input_guard": "Input checked",
    "ingest_job": "Posting read",
    "extract_requirements": "Requirements extracted",
    "retrieve_evidence": "Your documents searched",
    "assess_fit": "Fit scored",
    "plan_claims": "Claims planned",
    "remember_confirmed_facts": "Confirmed facts saved",
    "draft_materials": "Drafts written",
    "output_guard": "Drafts checked and saved",
    "save_to_tracker": "Saved to your board",
}
FIT_ANALYSIS_STEPS = 5  # input check, read posting, requirements, search documents, score
RECHECK_STEPS = 2  # search documents, score


def _running_message(node: str, state: dict) -> str | None:
    if node == "rewrite_queries":
        attempt = state.get("rag_iterations", 0) + 1
        # Same topic as the "Searched your documents" line: it's a retry, not a new step.
        return (
            "Searched your documents: nothing found for some requirements, trying other "
            f"search words ({attempt}/{MAX_REWRITES})…"
        )
    return _RUNNING.get(node)


def _progress_message(node: str, update: dict | None, retries: int = 0) -> str | None:
    """The finished-step line for a node's update (None = nothing worth a line).

    Lines share a topic (the text before ": ") when a step repeats, so the progress box
    updates the line instead of adding one (see components.step_topic).
    """
    update = update or {}
    if update.get("errors"):
        return None
    if node == "input_guard":
        return "Checked your input"
    if node == "ingest_job" and update.get("job"):
        job = update["job"]
        if job.company == UNKNOWN_COMPANY:
            return f"Read the posting: {job.title} (the company isn't named; add it with ✏️ later)"
        return f"Read the posting: {job.title} at {job.company}"
    if node == "extract_requirements":
        return f"Extracted {len(update.get('requirements', []))} requirements"
    if node == "retrieve_evidence":
        found = sum(1 for chunks in (update.get("evidence") or {}).values() if chunks)
        after = f" (after retry {retries}/{MAX_REWRITES})" if retries else ""
        return f"Searched your documents: evidence for {found} requirements{after}"
    if node == "assess_fit" and update.get("fit"):
        return f"Scored the fit: {update['fit'].score}/100"
    if node == "plan_claims":
        claims = update.get("claims", [])
        backed = sum(1 for c in claims if c.supported)
        unchecked = sum(1 for c in claims if c.support and c.support.verdict == "not_checked")
        note = f"; {unchecked} could not be fact-checked, please review" if unchecked else ""
        return f"Planned {len(claims)} claims about you ({backed} backed by your documents{note})"
    if node == "remember_confirmed_facts" and update.get("new_facts"):
        return f"Remembered {len(update['new_facts'])} fact(s) you confirmed"
    if node == "draft_materials":
        return "Wrote the drafts"
    if node == "output_guard":
        issues = update.get("guard_issues", [])
        if update.get("guard_status") == "unavailable":
            # Never reported as "passed": the AI check gave no verdict for this draft.
            return (
                "Fact check: the AI check wasn't available, so please review the draft "
                f"yourself (the basic checks found {len(issues)} issue(s))"
            )
        if not issues:
            return "Fact check: passed, every statement is backed by an approved claim"
        return f"Fact check: found {len(issues)} unsupported statement(s)"
    if node == "learn_from_edits" and update.get("learning_status") == "skipped":
        return "Learning from your edits was skipped (an AI problem); your drafts are saved"
    if node == "learn_from_edits" and update.get("learned_rules"):
        return f"Learned {len(update['learned_rules'])} style rule(s) from your edits"
    if node == "save_to_tracker":
        return "Saved to your board"
    return None


@dataclass
class _RunTrace:
    """What a run was doing, so a failure can say which step was running."""

    running: str | None = None  # the node that started last and has not finished


def _stream(
    payload: object,
    config: dict,
    on_progress: ProgressFn | None,
    action: str,
    job_id: int,
    trace: _RunTrace | None = None,
) -> None:
    """Run the graph until it pauses or ends, reporting each step as it starts and finishes.

    `action` names the run for cost tracking and LangSmith (e.g. "analyse_fit", "draft") and
    selects its budget (app/agent/budget.py): model calls, tokens, cost, time, repairs,
    fact-check requests and automatic rewrites of this one user action are limited. When a
    limit is reached the run stops with `BudgetExceededError` before the next model request;
    every finished step is in the checkpoint, so `retry_analysis` continues from there.
    """
    trace = trace or _RunTrace()
    retries = 0  # search rewrites so far, shown on the "Searched your documents" line
    with track_run(action, job_id=job_id), budget.workflow_budget(action) as running:
        for mode, chunk in get_graph().stream(payload, config, stream_mode=["tasks", "updates"]):
            if mode == "tasks":
                # A task event with "input" is a step starting (the finish event has "result").
                starting = "input" in chunk
                if starting:
                    trace.running = chunk["name"]
                message = starting and _running_message(chunk["name"], chunk["input"] or {})
                if message and on_progress:
                    on_progress(message)
                continue
            for node, values in chunk.items():
                if node == "__interrupt__":
                    continue
                if trace.running == node:
                    trace.running = None
                running.note_preserved(_STEP_DONE.get(node, ""))
                if node == "rewrite_queries":
                    retries = (values or {}).get("rag_iterations", retries)
                message = _progress_message(node, values, retries)
                if message and on_progress:
                    on_progress(message)


def _step_label(node: str | None) -> str:
    """A step's name for the user, e.g. "draft_materials" → "Writing the drafts"."""
    if not node:
        return ""
    return _RUNNING.get(node, node.replace("_", " ").capitalize()).rstrip("…")


def preserved_steps(values: dict) -> list[str]:
    """The finished work a saved state holds, as short labels (counts only, no posting text).

    Example: ["Posting read", "12 requirements extracted", "Fit scored (72/100)"].
    """
    done: list[str] = []
    if values.get("job") is not None:
        done.append("Posting read")
    if values.get("requirements"):
        done.append(f"{len(values['requirements'])} requirements extracted")
    if values.get("evidence"):
        done.append("Your documents searched")
    if values.get("fit") is not None:
        done.append(f"Fit scored ({values['fit'].score}/100)")
    if as_review_action(values.get("review_action")) is not None:
        done.append("Your fit decision")
    claims = values.get("claims") or []
    if claims:
        done.append(f"{len(claims)} claims planned")
    if any(getattr(c, "user_decision", "pending") != "pending" for c in claims):
        done.append("Your claim decisions")
    if values.get("drafts") is not None:
        done.append("Drafts written")
    if values.get("user_edits") is not None:
        done.append("Your accepted drafts")
    return done


def _failure(exc: BaseException, job_id: int | None, trace: _RunTrace | None = None) -> RunResult:
    """The result of a run that stopped with `exc`: the friendly message, the error's code,
    the step that was running, what the checkpoint already holds and how to continue.

    The retry action is read from the saved state, not guessed: a review that is still (or
    again) waiting is submitted again; a run that stopped between steps is continued with
    `retry_analysis`, which starts at the step that failed. Neither repeats a finished step.
    """
    result = RunResult(
        ok=False,
        job_id=job_id,
        message=friendly_message(exc),
        code=exc.code if isinstance(exc, AppError) else "internal_error",
        # An unknown crash may be a passing problem; a typed error says so itself.
        retryable=exc.retryable if isinstance(exc, AppError) else True,
        failed_step=_step_label(trace.running if trace else None),
    )
    if job_id is None:
        return result
    try:
        state = get_graph().get_state(job_config(job_id))
        stage = get_workflow_view(job_id).stage
    except Exception:  # reporting a failure must not hide it behind a second one
        log_exception(logger, "Could not read the saved state after a failure", job_id=job_id)
        return result
    result.preserved = preserved_steps(state.values or {})
    if stage in REVIEW_STAGES:
        result.retry_action = "resubmit_review"
    elif stage in ("interrupted", "not_started"):
        result.retry_action = "retry_analysis"
    return result


def _require_llm_key() -> None:
    if not get_settings().ai_available:
        raise ConfigError("OPENROUTER_API_KEY is not set")


# ---------------------------------------------------------------- reading state


def get_workflow_view(job_id: int) -> WorkflowView:
    """Read where a job's workflow stands. This is what makes a page refresh safe.

    Stages:
        not_started: no saved state (the run failed before its first step finished).
        fit_review / claim_check / draft_review: paused, waiting for the user's review.
        interrupted: stopped mid-way (e.g. the AI service failed); can be retried.
        failed: stopped with a user-facing error (e.g. not a job posting).
        finished: ran to the end.
    """
    state = get_graph().get_state(job_config(job_id))
    values = state.values or {}
    pending = [i.value for task in state.tasks for i in task.interrupts]

    if not values:
        stage: Stage = "not_started"
    elif values.get("errors"):
        stage = "failed"
    elif review := next(
        (p["type"] for p in pending if isinstance(p, dict) and p.get("type") in REVIEW_STAGES),
        None,
    ):
        stage = review  # the interrupt payload's type says which review the UI must show
    elif state.next:
        stage = "interrupted"
    else:
        stage = "finished"

    return WorkflowView(
        job_id=job_id,
        stage=stage,
        job=values.get("job"),
        requirements=values.get("requirements", []),
        fit=values.get("fit"),
        warnings=values.get("warnings", []),
        errors=values.get("errors", []),
        # Read through the tolerant readers: checkpoints written before these fields were
        # typed hold plain strings and dicts.
        review_action=as_review_action(values.get("review_action")),
        extra_context=values.get("extra_context"),
        rag_iterations=values.get("rag_iterations", 0),
        claims=values.get("claims", []),
        new_facts=values.get("new_facts", []),
        drafts=values.get("drafts"),
        user_edits=values.get("user_edits"),
        guard_issues=values.get("guard_issues", []),
        learned_rules=as_learned_rules(values.get("learned_rules")),
        guard_status=values.get("guard_status"),
        learning_status=values.get("learning_status"),
        fact_check=values.get("fact_check"),
        evidence_degraded=bool(values.get("evidence_degraded", False)),
    )


def save_analysis_to_job(job_id: int, job: JobPosting, fit: FitReport | None) -> None:
    """Copy the posting and fit score onto the job's row, so the board card shows them.

    A title or company the user corrected (`rename_job`) differs from the one the last analysis
    saved; it is kept, so a later step of the workflow doesn't undo the correction.
    """
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
        saved = JobPosting.model_validate_json(row.posting_json) if row.posting_json else None
        repo.update_job(
            session,
            job_id,
            title=row.title if saved and row.title != saved.title else job.title,
            company=row.company if saved and row.company != saved.company else job.company,
            url=job.source_url,
            raw_text=job.raw_text,
            posting_json=job.model_dump_json(),
            fit_score=fit.score if fit else None,
        )


def _sync_job(job_id: int) -> WorkflowView:
    view = get_workflow_view(job_id)
    if view.job is not None:
        save_analysis_to_job(job_id, view.job, view.fit)
    return view


# ---------------------------------------------------------------- actions


def add_job(raw_input: str, on_progress: ProgressFn | None = None) -> RunResult:
    """Create a job card and run the fit analysis until it pauses at the fit review.

    If the input is rejected (too short, not a job posting, unreadable link), the card is
    deleted again and the reason is returned, so the user can fix the input. If the run
    breaks for a technical reason (e.g. the AI service is down), the card stays and the
    workspace offers "🔁 Retry".

    Args:
        raw_input: a job URL or the pasted job text.
        on_progress: called with a short message after each step (for `st.status`).
    """
    # Checked before the card is created, so a bad input never shows up on the board. The
    # graph's input_guard checks the text again (defence in depth); links are SSRF-checked
    # when they're downloaded (app/guards/url_guard.py).
    job_input, errors = check_input(JobInput, {"raw_input": raw_input})
    if job_input is None:
        return RunResult(ok=False, message=errors["raw_input"], code=InvalidInputError.code)
    try:
        _require_llm_key()
    except ConfigError as exc:
        return RunResult(ok=False, message=exc.user_message, code=exc.code)

    raw = job_input.raw_input
    is_url = job_input.is_url
    with repo.session_scope() as session:
        job = repo.create_job(
            session,
            title=PLACEHOLDER_TITLE,
            company=PLACEHOLDER_COMPANY,
            url=raw if is_url else None,
            raw_text="" if is_url else raw,
        )

    trace = _RunTrace()
    try:
        _stream(
            {"raw_input": raw, "job_id": job.id},
            thread_config(job.thread_id),
            on_progress,
            "analyse_fit",
            job.id,
            trace,
        )
    except Exception as exc:
        log_exception(logger, "Analysis failed", job_id=job.id, thread_id=job.thread_id)
        return _failure(exc, job.id, trace)

    view = get_workflow_view(job.id)
    if view.errors:
        delete_job(job.id)
        return RunResult(ok=False, message=view.errors[0], code=GuardBlockedError.code)
    _sync_job(job.id)
    return RunResult(ok=True, job_id=job.id)


def retry_analysis(job_id: int, on_progress: ProgressFn | None = None) -> RunResult:
    """Continue a run that broke mid-way, from the last saved step (or from the start).

    Finished steps are in the checkpoint and are not run again. The step that failed runs
    again; the steps that write something (facts, draft versions, the board card) check
    what is already saved, so nothing is stored twice (app/agent/nodes/).

    A run with no saved step starts again from the card. A card the user added by pasting
    a link is read from that link again. A card that came from a discovered listing
    (`listing_id` set) is analysed from its stored text only: its link was written by a job
    portal, the user never typed it, so it is never downloaded (same rule as
    `start_analysis`).
    """
    trace = _RunTrace()
    try:
        _require_llm_key()
        config = job_config(job_id)
        if get_graph().get_state(config).values:
            payload: object = None  # None = "continue from the last checkpoint"
        else:
            with repo.session_scope() as session:
                row = repo.get_job(session, job_id)
            # Only a link the user typed may be downloaded; a listing's link is the portal's.
            typed_link = row.url if row.listing_id is None else None
            raw = typed_link or row.raw_text.strip()
            if not raw:
                return RunResult(
                    ok=False, job_id=job_id, message=NO_POSTING_MESSAGE, code=InvalidInputError.code
                )
            payload = {"raw_input": raw, "job_id": job_id}
        _stream(payload, config, on_progress, "retry", job_id, trace)
    except Exception as exc:
        log_exception(logger, "Retry failed", job_id=job_id)
        return _failure(exc, job_id, trace)
    _sync_job(job_id)
    return RunResult(ok=True, job_id=job_id)


NO_POSTING_MESSAGE = (
    "This job has no posting text yet. Please paste the job posting (title, tasks and "
    "requirements)."
)


def start_analysis(
    job_id: int, on_progress: ProgressFn | None = None, *, restart: bool = False
) -> RunResult:
    """Run the fit analysis for a card that already exists, until it pauses at the fit review.

    The web API creates the card first and starts the analysis as a background run
    (`add_job` does both in one call for the Streamlit dialog). What differs from `add_job`
    and `retry_analysis`:

    - The posting text on the card is analysed as it is, without any download. The card's
      link is downloaded only when the card has no text and the user typed the link
      themselves: a link that came with a discovered listing (`listing_id`) is never fetched.
    - A rejected input (not a job posting, setup missing) keeps the card. The result is
      `ok=False` and the stage is "failed"; `restart=True` forgets that attempt and starts
      again from the first step.
    - A run that already has saved steps is continued from the last one, like `retry_analysis`.
    """
    trace = _RunTrace()
    try:
        _require_llm_key()
        with repo.session_scope() as session:
            row = repo.get_job(session, job_id)
        graph = get_graph()
        config = thread_config(row.thread_id)
        if restart and graph.checkpointer is not None:
            graph.checkpointer.delete_thread(row.thread_id)
        if graph.get_state(config).values:
            payload: object = None  # continue from the last checkpoint
            action = "retry"
        else:
            typed_link = row.url if row.listing_id is None else None
            raw = row.raw_text.strip() or typed_link or ""
            if not raw:
                return RunResult(
                    ok=False, job_id=job_id, message=NO_POSTING_MESSAGE, code=InvalidInputError.code
                )
            payload = {"raw_input": raw, "job_id": job_id}
            action = "analyse_fit"
        _stream(payload, config, on_progress, action, job_id, trace)
    except Exception as exc:
        log_exception(logger, "Analysis failed", job_id=job_id)
        return _failure(exc, job_id, trace)
    view = _sync_job(job_id)
    if view.errors:
        return RunResult(
            ok=False, job_id=job_id, message=view.errors[0], code=GuardBlockedError.code
        )
    return RunResult(ok=True, job_id=job_id)


def _resume(
    job_id: int,
    stage: Stage,
    make_payload: Callable[[], dict],
    on_progress: ProgressFn | None,
    action: str,
) -> RunResult:
    """Resume a graph paused at `stage` with the user's answer (the interrupt pattern, §7).

    `make_payload` builds and validates the answer; a validation error becomes a failed result.
    `action` names the run for cost tracking, e.g. "draft".
    """
    trace = _RunTrace()
    try:
        _require_llm_key()
        payload = make_payload()
        if get_workflow_view(job_id).stage != stage:
            return RunResult(
                ok=False,
                job_id=job_id,
                message="This job isn't waiting for this review anymore.",
                code="review_not_waiting",
            )
        _stream(Command(resume=payload), job_config(job_id), on_progress, action, job_id, trace)
    except AppError as exc:
        return _failure(exc, job_id, trace)
    except Exception as exc:
        log_exception(logger, "Resume failed", job_id=job_id, stage=stage)
        return _failure(exc, job_id, trace)
    _sync_job(job_id)
    return RunResult(ok=True, job_id=job_id)


def submit_fit_review(
    job_id: int,
    action: str,
    text: str | None = None,
    on_progress: ProgressFn | None = None,
) -> RunResult:
    """Resume the paused graph with the user's fit-review decision.

    Args:
        job_id: the job whose workflow is waiting at the fit review.
        action: "continue" (go on to the claim check), "stop" or "add_context".
        text: the extra context, for "add_context".
    """

    def payload() -> dict:
        context = (
            validate_input(ContextInput, {"text": text}).text if action == "add_context" else None
        )
        return FitReviewDecision(action=action, text=context).model_dump()

    return _resume(
        job_id,
        "fit_review",
        payload,
        on_progress,
        # Each choice leads to different LLM work: re-scoring, planning claims, or none.
        {"add_context": "analyse_fit", "continue": "plan_claims"}.get(action, "fit_review"),
    )


def submit_claim_review(
    job_id: int, decisions: list[dict], on_progress: ProgressFn | None = None
) -> RunResult:
    """Resume the claim check and write the drafts.

    Args:
        job_id: the job whose workflow is waiting at the claim check.
        decisions: one {"id": "C1", "action": "approve" | "edit" | "remove", "text": ...} per
            claim. Claims left out count as removed.
    """
    review = ClaimReviewDecision.model_validate({"decisions": decisions})
    for decision in review.decisions:
        if decision.action == "edit":
            clean, errors = check_input(ClaimEdit, {"text": decision.text})
            if clean is None:
                return RunResult(
                    ok=False, job_id=job_id, message=f"{decision.id}: {errors['text']}"
                )
            decision.text = clean.text
    if not any(d.action != "remove" for d in review.decisions):
        return RunResult(
            ok=False,
            job_id=job_id,
            message="Keep at least one claim, otherwise there is nothing true to write about.",
        )
    return _resume(job_id, "claim_check", review.model_dump, on_progress, "draft")


def submit_draft_review(
    job_id: int,
    action: str,
    *,
    edited: Drafts | None = None,
    section: str | None = None,
    instruction: str | None = None,
    on_progress: ProgressFn | None = None,
) -> RunResult:
    """Resume the draft review: accept the drafts (with the user's edits) or regenerate one
    section ("cover_letter" or "cv_bullets") with an optional instruction."""

    def payload() -> dict:
        return DraftReviewDecision(
            action=action,
            edited=validate_drafts(edited) if edited is not None else None,
            section=section,
            instruction=validate_input(InstructionInput, {"instruction": instruction}).instruction
            or None,
        ).model_dump(mode="json")

    return _resume(
        job_id,
        "draft_review",
        payload,
        on_progress,
        "redraft" if action == "regenerate" else "accept_drafts",
    )


# ---------------------------------------------------------------- drafts


def validate_drafts(drafts: Drafts) -> Drafts:
    """The drafts with cleaned bullets and letter fields.

    Raises:
        InvalidInputError: {field: message}, e.g. {"cv_bullets": …, "body_paragraphs": …}.
    """
    letter = drafts.cover_letter
    bullets, bullet_errors = check_input(CvBulletsInput, {"cv_bullets": drafts.cv_bullets})
    fields, letter_errors = check_input(CoverLetterInput, letter.model_dump())
    if bullets is None or fields is None:
        raise InvalidInputError({**bullet_errors, **letter_errors})
    clean = fields.model_dump()
    for optional in ("recipient_department", "recipient_city_country"):
        clean[optional] = clean[optional] or None
    return drafts.model_copy(
        update={
            "cv_bullets": bullets.cv_bullets,
            "cover_letter": letter.model_copy(update=clean),
        }
    )


def save_draft_version(job_id: int, drafts: Drafts, is_user_edited: bool = False) -> None:
    """Save drafts as the job's next version in the Draft table, with its provenance.

    An AI draft records the running action's model, provider, prompt versions and run id
    (`track_run` collects them; unknown outside a run). A user-edited version records none of
    that: it wasn't generated. It points at the AI draft it derives from instead. A draft
    with one regenerated section ("redraft") points at the version it was regenerated from,
    because its other section was carried over from there.
    """
    provenance = None if is_user_edited else current_provenance()
    with repo.session_scope() as session:
        parent = None
        if is_user_edited:
            parent = repo.ai_source_draft_id(session, job_id)
        elif provenance is not None and provenance.action == "redraft":
            previous = repo.latest_draft(session, job_id)
            parent = previous.id if previous else None
        repo.add_draft(
            session,
            job_id,
            drafts.cv_bullets,
            drafts.cover_letter.model_dump_json(),
            is_user_edited=is_user_edited,
            provenance=provenance,
            parent_draft_id=parent,
        )


def _version(row: Draft) -> DraftVersion:
    return DraftVersion(
        version=row.version,
        drafts=Drafts(
            cv_bullets=json.loads(row.cv_bullets_json),
            cover_letter=row.cover_letter,  # JSON, or plain text in versions saved before
            used_claim_ids=[],
        ),
        is_user_edited=row.is_user_edited,
        created_at=row.created_at,
        draft_id=row.id,
        revision_id=row.revision_id,
        parent_draft_id=row.parent_draft_id,
        model=row.model,
        provider=row.provider,
        gateway=row.gateway,
        prompt_versions=json.loads(row.prompt_versions_json) if row.prompt_versions_json else None,
        prompt_release=row.prompt_release,
        run_id=row.run_id,
        run_action=row.run_action,
        generated_at=row.generated_at,
    )


def list_draft_versions(job_id: int) -> list[DraftVersion]:
    """All saved versions of a job's drafts, newest first."""
    with repo.session_scope() as session:
        return [_version(row) for row in reversed(repo.list_drafts(session, job_id))]


def latest_drafts(job_id: int) -> Drafts | None:
    """The newest saved drafts of a job (what the Documents tab shows after acceptance)."""
    with repo.session_scope() as session:
        row = repo.latest_draft(session, job_id)
        return _version(row).drafts if row else None


def save_edited_drafts(job_id: int, drafts: Drafts) -> bool:
    """Save the user's edits as a new version. Returns False if nothing changed.

    Raises:
        InvalidInputError: a bullet or letter field breaks a rule; nothing is saved.
    """
    drafts = validate_drafts(drafts)
    current = latest_drafts(job_id)
    if current is not None and (current.cv_bullets, current.cover_letter) == (
        drafts.cv_bullets,
        drafts.cover_letter,
    ):
        return False
    save_draft_version(job_id, drafts, is_user_edited=True)
    return True


def rate_drafts(
    job_id: int, target: str, rating: int, comment: str = "", draft_id: int | None = None
) -> None:
    """Save a 👍 (+1) / 👎 (-1) rating for the "letter" or the "bullets".

    The rating is linked to the exact draft revision it is about: `draft_id` if given (a
    `DraftVersion.draft_id` of this job), otherwise the job's newest saved version at this
    moment. Through that revision the rating is traceable to model, prompts and run.

    Raises:
        NotFoundError: `draft_id` isn't a draft of this job.
    """
    with repo.session_scope() as session:
        if draft_id is None:
            newest = repo.latest_draft(session, job_id)
            draft_id = newest.id if newest else None
        repo.add_feedback(session, target, rating, comment, job_id=job_id, draft_id=draft_id)


def _complete_letter(job_id: int, letter: CoverLetter) -> CoverLetter:
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
    return export.fill_missing(letter, row.title, row.company)


def cover_letter_blocks(job_id: int, letter: CoverLetter) -> list[LetterBlock]:
    """The letter's lines as the PDF shows them (for the preview on the Documents tab)."""
    return export.letter_blocks(_complete_letter(job_id, letter), get_profile())


def export_cover_letter(
    job_id: int, letter: CoverLetter, kind: Literal["pdf", "docx"]
) -> ExportFile:
    """The cover letter as a PDF or .docx download (or .txt if that export fails)."""
    return export.export_cover_letter(_complete_letter(job_id, letter), get_profile(), kind)


# ---------------------------------------------------------------- board


def list_board() -> dict[str, list[JobCard]]:
    """All jobs grouped by board column, in board order (Saved → … → Rejected)."""
    with repo.session_scope() as session:
        rows = repo.list_jobs(session)
        salaries = repo.salary_estimates(session)
    board: dict[str, list[JobCard]] = {status.value: [] for status in JobStatus}
    for row in rows:
        board[row.status].append(_card(row, salaries.get(row.id)))
    return board


def _salary(estimate_json: str | None) -> SalaryEstimate | None:
    try:
        return SalaryEstimate.model_validate_json(estimate_json) if estimate_json else None
    except ValueError:  # an older, unreadable cache entry: just no badge
        return None


def _card(row: Job, salary_json: str | None = None) -> JobCard:
    view = get_workflow_view(row.id)
    return JobCard(
        id=row.id,
        title=row.title,
        company=row.company,
        status=row.status,
        fit_score=row.fit_score,
        next_action=row.next_action,
        next_action_date=row.next_action_date,
        stage=view.stage,
        review_action=view.review_action,
        notes=row.notes,
        salary=_salary(salary_json),
    )


def list_job_choices() -> list[tuple[int, str]]:
    """(id, "Title · Company") for every job, newest first, for a job picker."""
    with repo.session_scope() as session:
        return [(j.id, f"{j.title} · {j.company}") for j in repo.list_jobs(session)]


def get_job_summary(job_id: int) -> JobCard | None:
    """The board card data for one job, or None if it was deleted."""
    with repo.session_scope() as session:
        try:
            row = repo.get_job(session, job_id)
        except NotFoundError:
            return None
    return _card(row)


def change_status(job_id: int, status: str) -> None:
    """Move a job to another board column (a manual move: it always applies and is recorded)."""
    from app.services import board

    try:
        board.transition(job_id, status, source="manual", reason="Moved by you")
    except InvalidInputError as exc:
        raise ValueError(exc.user_message) from exc  # the pre-accounts contract of this call


def rename_job(job_id: int, title: str, company: str) -> bool:
    """Correct the job's title and company (e.g. when the posting didn't name the company).

    Empty values keep the current ones. Returns False if nothing changed. The new names show
    on the board, in company research, interview prep and the exported cover letter.

    Raises:
        InvalidInputError: a name is too long.
    """
    names = validate_input(RenameJobInput, {"title": title, "company": company})
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
        title, company = names.title or row.title, names.company or row.company
        if (title, company) == (row.title, row.company):
            return False
        repo.update_job(session, job_id, title=title, company=company)
    return True


def save_notes(
    job_id: int, notes: str, next_action: str | None, next_action_date: date | None
) -> list[str]:
    """Save the job's notes and next action (shown on its board card).

    Returns:
        Warnings that didn't block saving, e.g. a due date in the past.

    Raises:
        InvalidInputError: the notes or the next action are too long.
    """
    clean = validate_input(
        NoteInput,
        {"notes": notes, "next_action": next_action, "next_action_date": next_action_date},
    )
    day = clean.next_action_date
    # SQLModel only stores timezone-aware datetimes; a due date is a day, kept as midnight UTC.
    due = datetime.combine(day, time(), tzinfo=UTC) if day else None
    with repo.session_scope() as session:
        repo.update_job(
            session,
            job_id,
            notes=clean.notes,
            next_action=clean.next_action or None,
            next_action_date=due,
        )
    return clean.warnings()


def delete_job(job_id: int) -> None:
    """Delete a job, its drafts, its saved workflow state and mock interview, and its company
    research."""
    with repo.session_scope() as session:
        thread_id = repo.get_job(session, job_id).thread_id
        repo.delete_job(session, job_id)
    # Job runs and interviews share one checkpoint file, so one checkpointer deletes both.
    checkpointer = get_graph().checkpointer
    if checkpointer is not None and thread_id:
        checkpointer.delete_thread(thread_id)
        checkpointer.delete_thread(interview_thread_id(job_id))
    forget_research(job_id)


def sample_jobs() -> dict[str, str]:
    """The 3 sample postings as {label: text}, for the "try a sample job" picker."""
    labels = {"01": "Good fit", "02": "Partial fit", "03": "Poor fit"}
    jobs = {}
    for path in sorted(Path(SAMPLE_JOBS_DIR).glob("*.md")):
        title = path.read_text().splitlines()[0].lstrip("# ").strip()
        jobs[f"{labels.get(path.name[:2], 'Sample')}: {title}"] = path.read_text()
    return jobs
