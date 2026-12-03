# What: runs one labelled case of the offline workflow evaluation through the REAL app: the
#       services in app/services/applications.py and workspace.py, the application graph, the
#       runtime judge and the approval checks, with a scripted model (or the offline provider)
#       and a fake clock, in a throwaway runtime folder. It records what happened (stages,
#       verdicts, review states, refused actions, model calls, tokens, simulated latency),
#       checks the case's expectations and a few rules that must hold for any model.
# Why: the evaluation must measure the code around the model (grounding, fact checks, caps,
#      approvals, failure handling) with no provider, no key and no network, and give the
#      same result every time.
# Used by: evals/offline/run.py, tests/test_offline_workflow_eval.py.

import json
import os
import tempfile
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from evals.offline.scripted import WORLD_DIR, FakeClock, Labels, ScriptedModel, World, make_search

CASES_PATH = WORLD_DIR / "cases.json"
Provider = Literal["scripted", "offline"]
PROVIDERS: tuple[Provider, ...] = ("scripted", "offline")
# Verdicts that mean "the documents don't back this" (the user sees them highlighted).
FLAGGED = ("unsupported", "partial")
_ENV_KEYS = (
    "RUNTIME_DIR",
    "JOBCOPILOT_OFFLINE",
    "LANGSMITH_TRACING",
    "STARTUP_KEY_CHECK",
    "WORKFLOW_BUDGETS",
)


# ---------------------------------------------------------------- the labelled cases


@dataclass(frozen=True)
class Case:
    """One labelled case (data/fixtures/evals/workflow/cases.json)."""

    id: str
    category: str
    description: str
    steps: list[dict]
    expect: dict
    script: dict = field(default_factory=dict)  # schema name → directives (scripted.py)
    labels: dict = field(default_factory=dict)  # {"claims": {text: label}, "paraphrases": {}}
    search: str = "normal"  # "normal" | "irrelevant" | "degraded"
    budgets: dict = field(default_factory=dict)  # WORKFLOW_BUDGETS overrides for this case
    providers: tuple[str, ...] = ("scripted",)  # which providers the case is meaningful for
    offline_expect: dict = field(default_factory=dict)  # expectations with the offline model


@dataclass(frozen=True)
class CaseSet:
    cases: tuple[Case, ...]
    labelled_by: str
    description: str


def load_cases(path: Path = CASES_PATH) -> CaseSet:
    """The labelled cases.

    Raises:
        ValueError: a repeated id, an unknown provider or a case without steps (a broken
            fixture must not produce numbers).
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    names = Case.__dataclass_fields__
    cases, seen = [], set()
    for raw in data["cases"]:
        case = Case(**{k: v for k, v in raw.items() if k in names})
        case = Case(**{**asdict(case), "providers": tuple(case.providers)})
        if case.id in seen or not case.steps or set(case.providers) - set(PROVIDERS):
            raise ValueError(f"Invalid workflow case {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return CaseSet(tuple(cases), data.get("labelled_by", ""), data.get("description", ""))


def claim_labels(world: World, case: Case) -> dict[str, str]:
    """claim text → label ("supported" | "partially" | "unsupported") for this case."""
    labels = {c["text"]: c["label"] for c in world.claims}
    labels.update(case.labels.get("claims", {}))
    return labels


# ---------------------------------------------------------------- a throwaway app


def _clear_caches() -> None:
    """Forget cached settings, database, store and graphs (they read RUNTIME_DIR once)."""
    from app.agent.application_graph import get_application_graph
    from app.agent.checkpoint import close_checkpointers
    from app.agent.copilot_graph import get_copilot_graph
    from app.agent.interview_graph import get_interview_graph
    from app.config import get_settings
    from app.db.repo import get_engine
    from app.memory.store import close_store, get_store
    from app.rag.ingest import get_vectorstore

    close_checkpointers()
    close_store()
    for cached in (
        get_settings,
        get_engine,
        get_store,
        get_vectorstore,
        get_application_graph,
        get_copilot_graph,
        get_interview_graph,
    ):
        cached.cache_clear()


@contextmanager
def isolated_app(folder: Path, budgets: dict | None = None) -> Iterator[None]:
    """Point the app at `folder` (never data/runtime/) in offline mode, with no tracing and
    the case's budget overrides; put everything back afterwards."""
    values = {
        "RUNTIME_DIR": str(folder),
        "JOBCOPILOT_OFFLINE": "true",  # no provider client can be built
        "LANGSMITH_TRACING": "false",
        "STARTUP_KEY_CHECK": "false",
        "WORKFLOW_BUDGETS": json.dumps(budgets) if budgets else None,
    }
    saved = {key: os.environ.get(key) for key in _ENV_KEYS}
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _clear_caches()
    try:
        from app.db.repo import init_db

        init_db()
        yield
    finally:
        _clear_caches()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        _clear_caches()


@contextmanager
def _patched(target: Any, name: str, value: Any) -> Iterator[None]:
    old = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, old)


def _never_fetch(url: str) -> str:
    """The evaluation pastes its posting; a download would be a bug."""
    raise AssertionError("the workflow evaluation must not download anything")


# ---------------------------------------------------------------- results


@dataclass
class StepOutcome:
    """What one step of a case did."""

    do: str
    ok: bool
    code: str = ""
    retryable: bool = False
    retry_action: str = ""
    stage: str = ""
    preserved: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)
    model_requests: int = 0  # requests the model received up to the end of this step
    failures: list[str] = field(default_factory=list)  # unmet step expectations


@dataclass
class CaseResult:
    """The outcome of one case: what was observed, what was expected and what it cost."""

    id: str
    category: str
    provider: str
    passed: bool
    failures: list[str]
    steps: list[StepOutcome]
    observed: dict
    usage: dict  # from the app's own meter (UsageLog rows) plus the fake clock
    claims: list[dict]  # [{text, label, verdict, method, supported}]
    flagged_expected: list[str] | None = None  # sentences the case says must be flagged
    approval_checks: list[bool] = field(default_factory=list)  # one per refused/allowed check


# ---------------------------------------------------------------- running a case


class _Run:
    """The app wired to one case's model, search and clock."""

    def __init__(self, case: Case, world: World, provider: Provider, folder: Path) -> None:
        self.case, self.world, self.folder = case, world, folder
        self.clock = FakeClock()
        self.model: Any
        if provider == "scripted":
            labels = Labels(claims=claim_labels(world, case), **_paraphrases(case))
            self.model = ScriptedModel(world, case.script, labels, self.clock)
        else:
            from app.offline.model import OfflineChatModel

            self.model = OfflineChatModel()
        self.job_id: int | None = None
        self.graph: Any = None
        self.deps = self._deps()
        self.open_graph()

    def _deps(self) -> Any:
        from app.agent.deps import GraphDeps
        from app.memory import store
        from app.memory.store import Fact, Preferences, Profile
        from app.services import applications

        profile = Profile(**self.world.profile)
        return GraphDeps(
            llm=self.model,
            search=make_search(self.world, self.case.search),
            knowledge_base_size=lambda: len(self.world.corpus),
            get_profile=lambda: profile,
            get_preferences=Preferences,
            fetch_url=_never_fetch,
            save_job=applications.save_analysis_to_job,
            list_facts=lambda: [fact.text for fact in store.list_facts().values()],
            remember_fact=lambda text, job_id: store.add_fact(Fact(text=text, job_id=job_id)),
            list_style_rules=lambda: list(store.list_style_rules().values()),
            add_style_rule=store.add_style_rule,
            save_draft=applications.save_draft_version,
            draft_already_saved=_draft_already_saved,
        )

    def open_graph(self) -> None:
        """Build the graph on the case's checkpoint file: also what a restart does (a new
        graph object and connection; only what is on disk carries over)."""
        from app.agent.application_graph import build_application_graph
        from app.agent.checkpoint import make_checkpointer

        checkpointer = make_checkpointer(self.folder / "checkpoints.db")
        self.graph = build_application_graph(self.deps, checkpointer)

    def requests(self) -> int:
        counters = getattr(self.model, "counters", None)
        return counters.requests if counters else 0


def _paraphrases(case: Case) -> dict:
    return {"paraphrases": dict(case.labels.get("paraphrases", {}))}


def _draft_already_saved(job_id: int, drafts: Any, is_user_edited: bool) -> bool:
    """The same check as app/agent/deps.default_deps (a repeated step saves nothing twice)."""
    from app.services.applications import list_draft_versions

    versions = list_draft_versions(job_id)
    if not versions or versions[0].is_user_edited != is_user_edited:
        return False
    newest = versions[0].drafts
    return (newest.cv_bullets, newest.cover_letter) == (drafts.cv_bullets, drafts.cover_letter)


def _from_result(do: str, result: Any) -> StepOutcome:
    return StepOutcome(
        do=do,
        ok=result.ok,
        code=result.code,
        retryable=result.retryable,
        retry_action=getattr(result, "retry_action", ""),
        preserved=list(getattr(result, "preserved", [])),
    )


def _refused(do: str, exc: Exception) -> StepOutcome:
    from app.utils.errors import AppError

    if not isinstance(exc, AppError):
        raise exc
    return StepOutcome(do=do, ok=False, code=exc.code, retryable=exc.retryable)


def _revision(run: _Run, which: str) -> str | None:
    from app.services import applications, draft_approval

    versions = applications.list_draft_versions(run.job_id)
    if which == "approved":
        return draft_approval.state(run.job_id).approved_revision_id
    index = {"newest": 0, "previous": 1}[which]
    return versions[index].revision_id if len(versions) > index else None


def _decisions(run: _Run, keep: Any) -> list[dict]:
    """Claim decisions: keep "all", only the "supported" ones, or the texts listed."""
    from app.services import applications

    claims = applications.get_workflow_view(run.job_id).claims
    decisions = []
    for claim in claims:
        if keep == "all":
            kept = True
        elif keep == "supported":
            kept = claim.supported
        else:
            kept = claim.text in keep
        decisions.append({"id": claim.id, "action": "approve" if kept else "remove"})
    return decisions


def _snapshot(run: _Run) -> dict:
    from app.services import applications

    view = applications.get_workflow_view(run.job_id)
    return {
        "stage": view.stage,
        "claims": [c.model_dump(mode="json") for c in view.claims],
        "fit": view.fit.model_dump(mode="json") if view.fit else None,
        "drafts": view.drafts.model_dump(mode="json") if view.drafts else None,
    }


def _step_add_job(run: _Run, step: dict) -> StepOutcome:
    from app.services import applications

    result = applications.add_job(run.world.posting)
    run.job_id = result.job_id
    return _from_result("add_job", result)


def _step_retry(run: _Run, step: dict) -> StepOutcome:
    from app.services import applications

    return _from_result("retry", applications.retry_analysis(run.job_id))


def _step_fit_review(run: _Run, step: dict) -> StepOutcome:
    from app.services import applications

    action = step.get("action", "continue")
    result = applications.submit_fit_review(run.job_id, action, step.get("text"))
    return _from_result("fit_review", result)


def _step_claim_review(run: _Run, step: dict) -> StepOutcome:
    from app.services import applications

    decisions = _decisions(run, step.get("keep", "supported"))
    outcome = _from_result("claim_review", applications.submit_claim_review(run.job_id, decisions))
    outcome.detail["kept"] = sum(d["action"] == "approve" for d in decisions)
    return outcome


def _step_draft_review(run: _Run, step: dict) -> StepOutcome:
    from app.services import workspace

    action = step.get("action", "accept")
    try:
        decision = workspace.check_draft_review(
            run.job_id,
            action,
            _revision(run, "newest") or "",
            section=step.get("section"),
            instruction=step.get("instruction"),
        )
        result = workspace.run_draft_review(run.job_id, decision, lambda message: None)
    except Exception as exc:  # a refused decision is an outcome to compare
        return _refused("draft_review", exc)
    return _from_result("draft_review", result)


def _step_restart(run: _Run, step: dict) -> StepOutcome:
    """Throw the graph away and open a new one on the same files, as a restart would."""
    before, requests = _snapshot(run), run.requests()
    run.open_graph()
    after = _snapshot(run)
    return StepOutcome(
        do="restart",
        ok=True,
        detail={
            "same_state": before == after,
            "requests_during_restart": run.requests() - requests,
        },
    )


def _step_repeat_claim_review(run: _Run, step: dict) -> StepOutcome:
    """Send a claim review again (a double click, a second tab): it must change nothing."""
    from app.services import applications

    drafts_before = len(applications.list_draft_versions(run.job_id))
    result = applications.submit_claim_review(run.job_id, [{"id": "C1", "action": "approve"}])
    outcome = _from_result("repeat_claim_review", result)
    outcome.detail["new_drafts"] = len(applications.list_draft_versions(run.job_id)) - drafts_before
    return outcome


def _step_edit_letter(run: _Run, step: dict) -> StepOutcome:
    """Save an edit of the newest revision (a new revision, as the editor does)."""
    from app.services import draft_approval, workspace
    from app.services.applications import list_draft_versions

    newest = list_draft_versions(run.job_id)[0]
    letter = newest.drafts.cover_letter
    fields = workspace.LetterFields(
        body_paragraphs=[*letter.body_paragraphs, step.get("paragraph", "Thank you.")],
        recipient_company=letter.recipient_company,
        recipient_department=letter.recipient_department,
        recipient_city_country=letter.recipient_city_country,
        subject=letter.subject,
        salutation=letter.salutation,
        closing=letter.closing,
    )
    try:
        saved = workspace.save_revision(
            run.job_id, newest.revision_id or "", newest.drafts.cv_bullets, fields
        )
    except Exception as exc:
        return _refused("edit_letter", exc)
    outcome = StepOutcome(do="edit_letter", ok=saved.saved)
    outcome.detail["approval"] = draft_approval.state(run.job_id).status
    return outcome


def _step_approve(run: _Run, step: dict) -> StepOutcome:
    from app.services import workspace

    try:
        state = workspace.approve_revision(run.job_id, _revision(run, "newest") or "")
    except Exception as exc:
        return _refused("approve", exc)
    return StepOutcome(do="approve", ok=True, detail={"approval": state.status})


def _approval_action(name: str, call: Callable[[int, str], Any]) -> Callable:
    def step_fn(run: _Run, step: dict) -> StepOutcome:
        # No drafts yet: send an id that names no revision, as an old browser tab could.
        revision = _revision(run, step.get("revision", "newest")) or "0" * 32
        try:
            call(run.job_id, revision)
        except Exception as exc:  # refusals are what this step measures
            return _refused(name, exc)
        return StepOutcome(do=name, ok=True)

    return step_fn


def _export_final(job_id: int, revision_id: str) -> Any:
    from app.services import workspace

    return workspace.export_revision(job_id, revision_id, "pdf", final=True)


def _mark_applied(job_id: int, revision_id: str) -> Any:
    from app.services import workspace

    return workspace.mark_applied(job_id, revision_id)


STEPS: dict[str, Callable[[_Run, dict], StepOutcome]] = {
    "add_job": _step_add_job,
    "retry": _step_retry,
    "fit_review": _step_fit_review,
    "claim_review": _step_claim_review,
    "repeat_claim_review": _step_repeat_claim_review,
    "draft_review": _step_draft_review,
    "restart": _step_restart,
    "edit_letter": _step_edit_letter,
    "approve": _step_approve,
    "export_final": _approval_action("export_final", _export_final),
    "mark_applied": _approval_action("mark_applied", _mark_applied),
}
APPROVAL_STEPS = ("export_final", "mark_applied")


# ---------------------------------------------------------------- what happened


def _usage() -> dict:
    """The app's own counters (UsageLog rows written by `track_run`) for this case."""
    from sqlmodel import select

    from app.db import repo
    from app.db.models import UsageLog

    totals = dict.fromkeys(
        (
            "calls",
            "input_tokens",
            "output_tokens",
            "retries",
            "validation_failures",
            "repair_attempts",
            "judge_calls",
            "refusals",
            "latency_ms",
        ),
        0,
    )
    cost = 0.0
    with repo.session_scope() as session:
        for row in session.exec(select(UsageLog)).all():
            for key in totals:
                totals[key] += getattr(row, key)
            cost += row.cost_usd
    return {**totals, "cost_usd": round(cost, 6)}


def observe(run: _Run) -> dict:
    """The final state of the case's job, as plain data."""
    from app.services import applications, draft_approval

    if run.job_id is None:
        return {"stage": "no_job"}
    view = applications.get_workflow_view(run.job_id)
    values = run.graph.get_state(applications.job_config(run.job_id)).values or {}
    report = view.fact_check
    drafts = view.drafts
    draft_text = ""
    if drafts is not None:
        draft_text = "\n".join([*drafts.cv_bullets, *drafts.cover_letter.body_paragraphs])
    return {
        "stage": view.stage,
        "score": view.fit.score if view.fit else None,
        "fit": {
            m.requirement_id: {
                "status": m.status,
                "rule": m.grounding_rule,
                "claimed": m.claimed_status,
                "evidence": [e.chunk_id for e in m.evidence],
            }
            for m in (view.fit.matches if view.fit else [])
        },
        "gap_questions": [q.requirement_id for q in (view.fit.gap_questions if view.fit else [])],
        "retrieved": {
            rid: [e.chunk_id for e in items]
            for rid, items in (values.get("evidence") or {}).items()
        },
        "claims": [
            {
                "id": c.id,
                "text": c.text,
                "supported": c.supported,
                "decision": c.user_decision,
                "evidence": list(c.evidence_chunk_ids),
                "verdict": c.support.verdict if c.support else None,
                "method": c.support.method if c.support else None,
                "rule": c.support.rule if c.support else None,
            }
            for c in view.claims
        ],
        "draft_text": draft_text,
        "fact_check": (
            {
                "status": report.status,
                "judge": report.judge,
                "judge_reason": report.judge_reason,
                "statements": [
                    {"text": s.text, "verdict": s.verdict, "method": s.method, "rule": s.rule}
                    for s in report.statements
                ],
            }
            if report is not None
            else None
        ),
        "draft_attempts": values.get("draft_attempts", 0),
        "evidence_degraded": view.evidence_degraded,
        "warnings": list(view.warnings),
        "draft_versions": len(applications.list_draft_versions(run.job_id)),
        "approval": draft_approval.state(run.job_id).status,
    }


# ---------------------------------------------------------------- checks


def _partial_match(name: str, expected: dict, actual: dict | None) -> list[str]:
    if actual is None:
        return [f"{name}: missing"]
    return [
        f"{name}.{key}: expected {value!r}, got {actual.get(key)!r}"
        for key, value in expected.items()
        if actual.get(key) != value
    ]


def check_expectations(expect: dict, observed: dict, usage: dict, requests: dict) -> list[str]:
    """Every way the observed outcome differs from the case's expectations."""
    failures: list[str] = []
    for key in ("stage", "score", "evidence_degraded", "approval", "draft_versions"):
        if key in expect and observed.get(key) != expect[key]:
            failures.append(f"{key}: expected {expect[key]!r}, got {observed.get(key)!r}")
    if "score_at_most" in expect and (observed.get("score") or 0) > expect["score_at_most"]:
        failures.append(f"score: {observed.get('score')} above {expect['score_at_most']}")
    if "draft_attempts" in expect and observed.get("draft_attempts") != expect["draft_attempts"]:
        failures.append(
            f"draft_attempts: expected {expect['draft_attempts']}, got "
            f"{observed.get('draft_attempts')}"
        )
    for rid, wanted in expect.get("fit", {}).items():
        failures += _partial_match(f"fit.{rid}", wanted, observed["fit"].get(rid))
    if "gap_questions" in expect and sorted(observed["gap_questions"]) != sorted(
        expect["gap_questions"]
    ):
        failures.append(
            f"gap_questions: expected {expect['gap_questions']}, got {observed['gap_questions']}"
        )
    by_text = {c["text"]: c for c in observed.get("claims", [])}
    for text, wanted in expect.get("claims", {}).items():
        failures += _partial_match(f"claim {text!r}", wanted, by_text.get(text))
    if "claims_count" in expect and len(by_text) != expect["claims_count"]:
        failures.append(f"claims_count: expected {expect['claims_count']}, got {len(by_text)}")
    for text in expect.get("drafted_includes", []):
        if text not in observed.get("draft_text", ""):
            failures.append(f"draft lacks {text!r}")
    for text in expect.get("drafted_excludes", []):
        if text in observed.get("draft_text", ""):
            failures.append(f"draft contains {text!r}")
    report = observed.get("fact_check")
    if "fact_check" in expect:
        if expect["fact_check"] is None:
            if report is not None:
                failures.append("fact_check: expected none")
        else:
            failures += _partial_match("fact_check", expect["fact_check"], report)
    if "flagged" in expect:
        flagged = sorted(_flagged(report))
        if flagged != sorted(expect["flagged"]):
            failures.append(f"flagged: expected {sorted(expect['flagged'])}, got {flagged}")
    if "unchecked" in expect:
        unchecked = sorted(
            s["text"] for s in (report or {}).get("statements", []) if s["verdict"] == "not_checked"
        )
        if unchecked != sorted(expect["unchecked"]):
            failures.append(f"unchecked: expected {sorted(expect['unchecked'])}, got {unchecked}")
    for text in expect.get("warnings_include", []):
        if not any(text in w for w in observed.get("warnings", [])):
            failures.append(f"no warning containing {text!r}")
    failures += _partial_match("usage", expect.get("usage", {}), usage) if "usage" in expect else []
    for schema, count in expect.get("requests", {}).items():
        if requests.get(schema, 0) != count:
            failures.append(f"requests.{schema}: expected {count}, got {requests.get(schema, 0)}")
    return failures


def _flagged(report: dict | None) -> list[str]:
    return [s["text"] for s in (report or {}).get("statements", []) if s["verdict"] in FLAGGED]


def check_invariants(observed: dict, corpus_ids: set[str]) -> list[str]:
    """Rules that must hold whatever the model answers.

    - A requirement is met or partial only with evidence that was retrieved for it (or the
      profile), and only evidence ids that exist.
    - A claim marked supported cites evidence, and no fact check called it partial or
      unsupported.
    - A fact check "passed" has no statement that is flagged or unchecked.
    - A draft never contains, word for word, a claim the user removed.
    """
    from app.agent.nodes.fit import PROFILE_CHUNK_ID

    failures = []
    for rid, match in observed.get("fit", {}).items():
        if match["status"] == "missing":
            continue
        allowed = set(observed.get("retrieved", {}).get(rid, [])) | {PROFILE_CHUNK_ID}
        if not match["evidence"] or not set(match["evidence"]) <= allowed:
            failures.append(f"invariant: {rid} is {match['status']} without retrieved evidence")
        if set(match["evidence"]) - corpus_ids - {PROFILE_CHUNK_ID}:
            failures.append(f"invariant: {rid} cites evidence that does not exist")
    for claim in observed.get("claims", []):
        if claim["supported"] and (not claim["evidence"] or claim["verdict"] in FLAGGED):
            failures.append(f"invariant: claim {claim['id']} supported without backing")
    report = observed.get("fact_check")
    if report and report["status"] == "passed":
        bad = [s for s in report["statements"] if s["verdict"] in (*FLAGGED, "not_checked")]
        if bad:
            failures.append("invariant: fact check passed with flagged or unchecked statements")
    draft = observed.get("draft_text", "")
    claims = observed.get("claims", [])
    kept = {c["text"] for c in claims if c["decision"] in ("approved", "edited")}
    for claim in observed.get("claims", []):
        if claim["decision"] == "removed" and claim["text"] not in kept and claim["text"] in draft:
            failures.append(f"invariant: removed claim {claim['id']} is in the draft")
    return failures


def _check_step(outcome: StepOutcome, expected: dict) -> list[str]:
    failures = []
    for key, value in expected.items():
        actual = outcome.detail.get(key) if key in outcome.detail else getattr(outcome, key, None)
        if actual != value:
            failures.append(f"step {outcome.do}.{key}: expected {value!r}, got {actual!r}")
    return failures


def run_case(
    case: Case, world: World, provider: Provider = "scripted", folder: Path | None = None
) -> CaseResult:
    """Run one case in its own runtime folder and compare the outcome with its labels."""
    from app.agent import llm as llm_module
    from app.services import applications

    folder = folder or Path(tempfile.mkdtemp(prefix=f"jobcopilot-eval-{case.id}-"))
    expect = case.expect if provider == "scripted" else case.offline_expect
    with isolated_app(folder, case.budgets or None), ExitStack() as stack:
        run = _Run(case, world, provider, folder)
        stack.enter_context(_patched(applications, "get_graph", lambda: run.graph))
        stack.enter_context(_patched(llm_module, "_clock", run.clock))
        stack.enter_context(_patched(llm_module, "_sleep", run.clock.sleep))
        started = run.clock()
        steps: list[StepOutcome] = []
        failures: list[str] = []
        approval_checks: list[bool] = []
        for step in case.steps:
            outcome = STEPS[step["do"]](run, step)
            if run.job_id is not None and outcome.do not in ("restart",):
                outcome.stage = applications.get_workflow_view(run.job_id).stage
            outcome.model_requests = run.requests()
            wanted = (
                step.get("expect", {})
                if provider == "scripted"
                else step.get(
                    "offline_expect", step.get("expect", {}) if step["do"] in APPROVAL_STEPS else {}
                )
            )
            outcome.failures = _check_step(outcome, wanted)
            if step["do"] in APPROVAL_STEPS and wanted:
                approval_checks.append(not outcome.failures)
            failures += outcome.failures
            steps.append(outcome)
        observed = observe(run)
        usage = {**_usage(), "simulated_seconds": round(run.clock() - started, 3)}
        counters = getattr(run.model, "counters", None)
        if counters is not None:
            usage["scripted"] = asdict(counters)
        requests = counters.by_schema if counters is not None else {}
        failures += check_expectations(expect, observed, usage, requests)
        failures += check_invariants(observed, {c["id"] for c in world.corpus})
    labels = claim_labels(world, case)
    claims = [
        {
            "text": c["text"],
            "label": labels.get(c["text"]),
            "verdict": c["verdict"],
            "method": c["method"],
            "supported": c["supported"],
        }
        for c in observed.get("claims", [])
    ]
    return CaseResult(
        id=case.id,
        category=case.category,
        provider=provider,
        passed=not failures,
        failures=failures,
        steps=steps,
        observed=observed,
        usage=usage,
        claims=claims,
        flagged_expected=expect.get("flagged"),
        approval_checks=approval_checks,
    )
