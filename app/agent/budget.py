# What: `workflow_budget("analyse_fit")`, the limits of ONE user action (model calls, tokens,
#       estimated cost, wall-clock time, schema repairs, judge calls, automatic rewrites), and
#       `Meter`, the per-model counters every model call reports to (calls, tokens, latency,
#       retries, validation failures, repair attempts, judge calls, refusals, estimated cost).
# Why: a retry loop bounds one call; nothing bounded a whole action. A posting with many
#      requirements, a model that keeps answering badly or a provider that is slow could make
#      one click cost many times what the user expects. The budget is checked before every
#      request, so the action stops at a clear point with everything finished so far saved.
# Used by: app/agent/llm.py (checks and records every request), app/agent/nodes/drafting.py
#          (judge and rewrite caps), app/services/* (open one budget per user action),
#          app/services/usage.py (persists the counters per action and model).
#
# Wrapping an action (the chat service does the same around its graph run):
#     with track_run("chat", thread_id=...), workflow_budget("chat"):
#         graph.stream(...)

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field, fields

from app.config import (
    WORKFLOW_BUDGET_DEFAULTS,
    WORKFLOW_BUDGET_LIMITS,
    Settings,
    get_settings,
    price_for,
)
from app.utils.deadline import Deadline
from app.utils.errors import BudgetExceededError, ConfigError

UNKNOWN_MODEL = "unknown"
MAX_LATENCY_SAMPLES = 200  # per model and meter; enough for a p95, bounded in memory


# ---------------------------------------------------------------- limits


@dataclass(frozen=True)
class BudgetLimits:
    """The limits of one user action. See WORKFLOW_BUDGET_LIMITS in app/config.py."""

    max_model_calls: int
    max_total_tokens: int
    max_cost_usd: float
    max_seconds: float
    max_repairs: int
    max_judge_calls: int
    max_regenerations: int


def limits_for(workflow: str, settings: Settings | None = None) -> BudgetLimits:
    """The limits of a workflow: code defaults, then the settings' overrides.

    Order (later wins): defaults "*", defaults[workflow], settings "*", settings[workflow].

    Raises:
        ConfigError: WORKFLOW_BUDGETS names a limit that doesn't exist or a negative value.
    """
    overrides = (settings or get_settings()).workflow_budgets
    merged: dict[str, float] = {}
    for source in (WORKFLOW_BUDGET_DEFAULTS, overrides):
        for key in ("*", workflow):
            merged.update(source.get(key, {}))
    unknown = sorted(set(merged) - set(WORKFLOW_BUDGET_LIMITS))
    negative = sorted(k for k, v in merged.items() if v < 0)
    if unknown or negative:
        raise ConfigError(
            f"WORKFLOW_BUDGETS: unknown limits {unknown}, negative limits {negative}",
            user_message=(
                "The usage limits are misconfigured (WORKFLOW_BUDGETS in .env). Allowed "
                f"limits: {', '.join(WORKFLOW_BUDGET_LIMITS)}."
            ),
        )
    return BudgetLimits(
        max_model_calls=int(merged["max_model_calls"]),
        max_total_tokens=int(merged["max_total_tokens"]),
        max_cost_usd=float(merged["max_cost_usd"]),
        max_seconds=float(merged["max_seconds"]),
        max_repairs=int(merged["max_repairs"]),
        max_judge_calls=int(merged["max_judge_calls"]),
        max_regenerations=int(merged["max_regenerations"]),
    )


# ---------------------------------------------------------------- counters


def estimated_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated price of a call in US dollars; 0.0 for a model without a price entry."""
    prices = price_for(model)
    if prices is None:
        return 0.0
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000


@dataclass
class ModelStats:
    """What one model did inside a meter's scope."""

    calls: int = 0  # requests sent to the model, retries and repairs included
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0  # summed over all calls
    retries: int = 0  # requests repeated after a transient failure
    validation_failures: int = 0  # answers that didn't match the schema
    repair_attempts: int = 0  # requests that asked the model to fix such an answer
    judge_calls: int = 0  # fact-checker requests
    refusals: int = 0  # answers the model or its content filter declined
    cost_usd: float = 0.0  # estimated from MODEL_PRICING
    latencies_ms: list[int] = field(default_factory=list)  # one entry per call (bounded)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: "ModelStats") -> None:
        for item in fields(self):
            if item.name == "latencies_ms":
                self.latencies_ms.extend(other.latencies_ms)
            else:
                setattr(self, item.name, getattr(self, item.name) + getattr(other, item.name))


class Meter:
    """Thread-safe per-model counters (graph nodes may run on worker threads)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.models: dict[str, ModelStats] = {}
        self.workflow: str | None = None  # the budget the calls ran under, when there was one

    def _stats(self, model: str | None) -> ModelStats:
        return self.models.setdefault(model or UNKNOWN_MODEL, ModelStats())

    def record_call(
        self,
        model: str | None,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        latency_ms: int = 0,
        judge: bool = False,
        repair: bool = False,
    ) -> None:
        with self._lock:
            stats = self._stats(model)
            stats.calls += 1
            stats.input_tokens += input_tokens
            stats.output_tokens += output_tokens
            stats.latency_ms += latency_ms
            if len(stats.latencies_ms) < MAX_LATENCY_SAMPLES:
                stats.latencies_ms.append(latency_ms)
            stats.judge_calls += int(judge)
            stats.repair_attempts += int(repair)
            stats.cost_usd += estimated_cost_usd(
                model or UNKNOWN_MODEL, input_tokens, output_tokens
            )

    def record_retry(self, model: str | None) -> None:
        with self._lock:
            self._stats(model).retries += 1

    def record_validation_failure(self, model: str | None) -> None:
        with self._lock:
            self._stats(model).validation_failures += 1

    def record_refusal(self, model: str | None) -> None:
        with self._lock:
            self._stats(model).refusals += 1

    def totals(self) -> ModelStats:
        """All models added up."""
        total = ModelStats()
        with self._lock:
            for stats in self.models.values():
                total.add(stats)
        return total

    def snapshot(self) -> dict[str, ModelStats]:
        """A copy of the per-model counters, safe to read while calls still run."""
        with self._lock:
            copies = {}
            for model, stats in self.models.items():
                copy = ModelStats()
                copy.add(stats)
                copies[model] = copy
            return copies


# ---------------------------------------------------------------- the budget

_LIMIT_WORDS = {
    "max_model_calls": "{limit} AI requests",
    "max_total_tokens": "{limit:,} tokens",
    "max_cost_usd": "an estimated ${limit:.2f}",
    "max_seconds": "{limit:.0f} seconds",
    "max_repairs": "{limit} attempts to fix a malformed AI answer",
    "max_judge_calls": "{limit} fact-check requests",
    "max_regenerations": "{limit} automatic rewrites",
}


class WorkflowBudget:
    """The running budget of one user action. Created by `workflow_budget()`."""

    def __init__(
        self,
        workflow: str,
        limits: BudgetLimits,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.workflow = workflow
        self.limits = limits
        self.deadline = Deadline(limits.max_seconds, clock=clock)
        self.meter = Meter()
        self.meter.workflow = workflow
        self.regenerations = 0
        self.preserved: list[str] = []  # finished steps, e.g. "Extracted 3 requirements"
        self._lock = threading.Lock()

    # -- bookkeeping by the caller

    def note_preserved(self, label: str) -> None:
        """Remember a finished step, so a later stop can say what is already saved."""
        with self._lock:
            if label and label not in self.preserved:
                self.preserved.append(label)

    def allow_regeneration(self) -> bool:
        """Count one automatic rewrite; False (and nothing counted) once the cap is reached."""
        with self._lock:
            if self.regenerations >= self.limits.max_regenerations:
                return False
            self.regenerations += 1
            return True

    def judge_available(self) -> bool:
        """True while another fact-checker request fits the budget."""
        return self.meter.totals().judge_calls < self.limits.max_judge_calls

    # -- the check before every request

    def _stop(self, limit: str) -> BudgetExceededError:
        value = getattr(self.limits, limit)
        words = _LIMIT_WORDS[limit].format(limit=value)
        with self._lock:
            preserved = list(self.preserved)
        saved = f" Saved so far: {'; '.join(preserved)}." if preserved else ""
        return BudgetExceededError(
            f"workflow {self.workflow!r} reached {limit}={value}",
            user_message=(
                f"This action reached its limit of {words} and was stopped before spending "
                f"more. Everything finished so far is saved.{saved} Continue to pick up from "
                "the last saved step."
            ),
            limit=limit,
            preserved=preserved,
        )

    def check_call(self, *, judge: bool = False, repair: bool = False) -> None:
        """Called before every request to the model.

        Raises:
            BudgetExceededError: a limit is reached; `.limit` names it and `.preserved`
                lists the steps finished so far.
        """
        used = self.meter.totals()
        if self.deadline.expired:
            raise self._stop("max_seconds")
        if used.calls >= self.limits.max_model_calls:
            raise self._stop("max_model_calls")
        if used.total_tokens >= self.limits.max_total_tokens:
            raise self._stop("max_total_tokens")
        if used.cost_usd >= self.limits.max_cost_usd:
            raise self._stop("max_cost_usd")
        if repair and used.repair_attempts >= self.limits.max_repairs:
            raise self._stop("max_repairs")
        if judge and used.judge_calls >= self.limits.max_judge_calls:
            raise self._stop("max_judge_calls")

    def summary(self) -> dict:
        """The counters as plain data (for logs, run results and the API)."""
        used = self.meter.totals()
        return {
            "workflow": self.workflow,
            "model_calls": used.calls,
            "input_tokens": used.input_tokens,
            "output_tokens": used.output_tokens,
            "estimated_cost_usd": round(used.cost_usd, 6),
            "latency_ms": used.latency_ms,
            "retries": used.retries,
            "validation_failures": used.validation_failures,
            "repair_attempts": used.repair_attempts,
            "judge_calls": used.judge_calls,
            "refusals": used.refusals,
            "regenerations": self.regenerations,
            "elapsed_seconds": round(self.deadline.elapsed, 3),
        }


_current_budget: ContextVar[WorkflowBudget | None] = ContextVar("job_copilot_budget", default=None)
_current_meter: ContextVar[Meter | None] = ContextVar("job_copilot_meter", default=None)


def current_budget() -> WorkflowBudget | None:
    """The budget of the user action that is running, or None outside of one."""
    return _current_budget.get()


@contextmanager
def workflow_budget(
    workflow: str,
    *,
    limits: BudgetLimits | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[WorkflowBudget]:
    """Open the budget of one user action; every model call inside checks and fills it.

    A budget opened inside another one joins the outer budget: the user action that started
    first owns the limits (e.g. a salary estimate run by the chat counts against the chat).

    Example:
        with workflow_budget("analyse_fit") as budget:
            graph.stream(...)
        print(budget.summary())

    Raises:
        ConfigError: the limits in the settings are invalid.
    """
    outer = _current_budget.get()
    if outer is not None:
        yield outer
        return
    budget = WorkflowBudget(workflow, limits or limits_for(workflow), clock=clock)
    token = _current_budget.set(budget)
    try:
        yield budget
    finally:
        # ValueError: a generator holding the budget was closed from another context; the
        # variable dies with that context anyway.
        with suppress(ValueError):
            _current_budget.reset(token)


@contextmanager
def open_meter() -> Iterator[Meter]:
    """Collect the counters of every model call inside the block (used by `track_usage`).

    Meters nest like the token counter: a call is counted by the innermost meter only.
    """
    meter = Meter()
    token = _current_meter.set(meter)
    try:
        yield meter
    finally:
        with suppress(ValueError):
            _current_meter.reset(token)


# ---------------------------------------------------------------- reporting from model calls


def _targets() -> list[Meter]:
    budget, meter = _current_budget.get(), _current_meter.get()
    if meter is not None and meter.workflow is None and budget is not None:
        meter.workflow = budget.workflow
    return [m for m in (budget.meter if budget else None, meter) if m is not None]


def check_call(*, judge: bool = False, repair: bool = False) -> None:
    """Check the running budget before a request (no budget open = nothing to check).

    Raises:
        BudgetExceededError: see `WorkflowBudget.check_call`.
    """
    budget = _current_budget.get()
    if budget is not None:
        budget.check_call(judge=judge, repair=repair)


def record_call(
    model: str | None,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: int = 0,
    judge: bool = False,
    repair: bool = False,
) -> None:
    """Count one finished request (successful or not) in the budget and the usage meter."""
    for meter in _targets():
        meter.record_call(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            judge=judge,
            repair=repair,
        )


def record_retry(model: str | None) -> None:
    for meter in _targets():
        meter.record_retry(model)


def record_validation_failure(model: str | None) -> None:
    for meter in _targets():
        meter.record_validation_failure(model)


def record_refusal(model: str | None) -> None:
    for meter in _targets():
        meter.record_refusal(model)


def remaining_seconds() -> float | None:
    """Wall-clock time left in the running budget, or None outside of one."""
    budget = _current_budget.get()
    return None if budget is None else budget.deadline.remaining


def note_preserved(label: str) -> None:
    """Tell the running budget that a step finished (no budget open = ignored)."""
    budget = _current_budget.get()
    if budget is not None:
        budget.note_preserved(label)
