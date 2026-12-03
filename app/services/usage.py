# What: token, cost and call accounting. `track_usage("draft")` wraps one user action, counts
#       the tokens of every LLM call inside it, prices them with MODEL_PRICING, collects the
#       call metrics (requests, retries, validation failures, repairs, fact-check requests,
#       refusals, latency) and saves one UsageLog row per model. Also: session totals, the
#       per-action report, the per-model and per-workflow metrics, and the budget warning
#       for the sidebar.
# Why: LLM calls cost money. The user sees what each action and the whole session cost, and
#      the developer settings show which actions are the expensive ones. The call metrics
#      show how each model behaves: how often its answers fail validation, how often it has
#      to be asked again, how slow it is.
# Used by: app/services/applications.py, app/services/copilot.py, app/services/company.py,
#          app/main.py (sidebar badge), app/ui/pages/9_dev_settings.py, the API.

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.tracers.context import register_configure_hook

from app.agent.budget import UNKNOWN_MODEL, Meter, ModelStats, open_meter
from app.config import MODEL_PRICING, price_for
from app.db import repo
from app.utils.logging import get_logger, log_exception

__all__ = [
    "MODEL_PRICING",
    "ModelMetrics",
    "Usage",
    "budget_warning",
    "cost_usd",
    "last_action",
    "metrics_by_model",
    "metrics_by_workflow",
    "price_for",
    "track_usage",
    "usage_report",
    "usage_since",
]

logger = get_logger(__name__)

BUDGET_WARNING_SHARE = 0.8  # warn at 80% of the session budget (§9)

# LangChain adds the handler in this variable to every LLM call made while it is set,
# including calls inside graph nodes that run in other threads (LangGraph copies the context).
# Registered once here; `get_usage_metadata_callback()` would register a new hook per call.
_current_handler: ContextVar[UsageMetadataCallbackHandler | None] = ContextVar(
    "job_copilot_usage", default=None
)
register_configure_hook(_current_handler, inheritable=True)


@dataclass
class Usage:
    """Tokens and cost of one action or a whole session."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def label(self) -> str:
        """Short text for the UI, e.g. "12.4k tokens · $0.0062"."""
        tokens = self.total_tokens
        amount = f"{tokens / 1000:.1f}k" if tokens >= 1000 else str(tokens)
        return f"{amount} tokens · ${self.cost_usd:.4f}"


# ---------------------------------------------------------------- prices


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Price of one call in US dollars (0.0 for a model with unknown prices)."""
    prices = price_for(model)
    if prices is None:
        logger.warning("No price for model %r; counting its cost as $0", model)
        return 0.0
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000


# ---------------------------------------------------------------- tracking


def _provider(model: str) -> str:
    """The model's maker from an OpenRouter id: "openai/gpt-4o-mini" → "openai"."""
    return model.split("/", 1)[0] if "/" in model else ""


def _metered(reported: str, metered: dict[str, ModelStats]) -> str | None:
    """The meter's name for a model the provider reported, or None if it wasn't metered.

    The meter knows the id we asked for ("openai/gpt-4o-mini"); the provider may answer with
    a dated or prefix-less name ("gpt-4o-mini-2024-07-18"). The longest id the reported name
    starts with wins; a single metered model is taken to be the one that answered.
    """
    if reported in metered:
        return reported
    names = [
        name
        for name in metered
        if name != UNKNOWN_MODEL
        and (reported.startswith(name) or reported.startswith(name.split("/", 1)[-1]))
    ]
    if names:
        return max(names, key=len)
    return next(iter(metered)) if len(metered) == 1 else None


def _save(action: str, handler: UsageMetadataCallbackHandler, meter: Meter, usage: Usage) -> None:
    """Price the counted tokens, fill `usage` and write one UsageLog row per model.

    Tokens come from LangChain's callback (it also sees calls made without our wrappers);
    the call metrics come from the meter. A model that was called but returned no token
    counts (every request failed) still gets a row, so its retries and failures are kept.
    """
    metered = meter.snapshot()
    workflow = meter.workflow or action
    rows: list[tuple[str, int, int, ModelStats, str]] = []
    for model, meta in handler.usage_metadata.items():
        name = _metered(model, metered)
        stats = metered.pop(name) if name is not None else ModelStats()
        # The meter also saw answers that were billed but then rejected (e.g. failed schema
        # validation), which never reach the callback: the larger count is the true one.
        tokens = (
            max(int(meta.get("input_tokens", 0)), stats.input_tokens),
            max(int(meta.get("output_tokens", 0)), stats.output_tokens),
        )
        rows.append((model, *tokens, stats, _provider(name or model) or _provider(model)))
    for name, stats in metered.items():
        rows.append((name, stats.input_tokens, stats.output_tokens, stats, _provider(name)))

    for model, input_tokens, output_tokens, stats, provider in rows:
        cost = cost_usd(model, input_tokens, output_tokens) if input_tokens + output_tokens else 0.0
        usage.input_tokens += input_tokens
        usage.output_tokens += output_tokens
        usage.cost_usd += cost
        with repo.session_scope() as session:
            repo.log_usage(
                session,
                action,
                model,
                input_tokens,
                output_tokens,
                cost,
                calls=stats.calls,
                retries=stats.retries,
                validation_failures=stats.validation_failures,
                repair_attempts=stats.repair_attempts,
                judge_calls=stats.judge_calls,
                refusals=stats.refusals,
                latency_ms=stats.latency_ms,
                provider=provider,
                workflow=workflow,
            )


@contextmanager
def track_usage(action: str) -> Iterator[Usage]:
    """Count the tokens and call metrics of every LLM call inside the `with` block and log
    them as `action`.

    The yielded `Usage` is filled in when the block ends, also if it ends with an error
    (tokens spent before a failure still cost money).

    Example:
        with track_usage("draft") as usage:
            graph.invoke(...)
        print(usage.label())
    """
    usage = Usage()
    handler = UsageMetadataCallbackHandler()
    token = _current_handler.set(handler)
    with open_meter() as meter:
        try:
            yield usage
        finally:
            # ValueError: a streaming generator was closed from another context; the variable
            # dies with that context anyway.
            with suppress(ValueError):
                _current_handler.reset(token)
            try:
                _save(action, handler, meter, usage)
            except Exception:  # accounting must never break the user's action
                log_exception(logger, "Could not save token usage", action=action)


# ---------------------------------------------------------------- reports


def usage_since(since: datetime | None = None) -> Usage:
    """Total usage since a moment (e.g. the start of the browser session), or of all time."""
    with repo.session_scope() as session:
        input_tokens, output_tokens, cost = repo.usage_totals(session, since)
    return Usage(input_tokens, output_tokens, cost)


def last_action() -> tuple[str, Usage] | None:
    """The most recent logged action and its usage, e.g. ("analyse_fit", Usage(...))."""
    with repo.session_scope() as session:
        row = repo.latest_usage(session)
    if row is None:
        return None
    return row.action, Usage(row.input_tokens, row.output_tokens, row.cost_usd)


def usage_report(since: datetime | None = None) -> list[dict]:
    """One row per action for the developer settings table, most expensive first."""
    with repo.session_scope() as session:
        by_action = repo.usage_by_action(session, since)
    rows = [
        {
            "action": action,
            "calls": data["calls"],
            "input tokens": data["input_tokens"],
            "output tokens": data["output_tokens"],
            "cost (USD)": round(data["cost_usd"], 6),
        }
        for action, data in by_action.items()
    ]
    return sorted(rows, key=lambda row: row["cost (USD)"], reverse=True)


@dataclass
class ModelMetrics:
    """How one model (or one workflow) behaved, summed over the logged actions."""

    name: str  # the model id, or the workflow name
    provider: str  # the model's maker; "" for a workflow row
    calls: int  # requests, retries and repairs included (0 = rows from before metrics)
    input_tokens: int
    output_tokens: int
    cost_usd: float
    retries: int
    validation_failures: int
    repair_attempts: int
    judge_calls: int
    refusals: int
    latency_ms: int  # summed over the calls

    @property
    def average_latency_ms(self) -> float | None:
        """Mean time per request, or None when no calls were recorded."""
        return round(self.latency_ms / self.calls, 1) if self.calls else None

    @property
    def validation_failure_rate(self) -> float | None:
        """Share of requests whose answer failed validation, or None without calls."""
        return round(self.validation_failures / self.calls, 4) if self.calls else None


def _metrics(group_by: str, since: datetime | None) -> list[ModelMetrics]:
    with repo.session_scope() as session:
        grouped = repo.usage_metrics(session, group_by, since)
    rows = [
        ModelMetrics(
            name=name,
            provider=_provider(name) if group_by == "model" else "",
            calls=data["calls"],
            input_tokens=data["input_tokens"],
            output_tokens=data["output_tokens"],
            cost_usd=round(data["cost_usd"], 6),
            retries=data["retries"],
            validation_failures=data["validation_failures"],
            repair_attempts=data["repair_attempts"],
            judge_calls=data["judge_calls"],
            refusals=data["refusals"],
            latency_ms=data["latency_ms"],
        )
        for name, data in grouped.items()
    ]
    return sorted(rows, key=lambda row: (row.cost_usd, row.calls), reverse=True)


def metrics_by_model(since: datetime | None = None) -> list[ModelMetrics]:
    """Calls, tokens, cost, latency, retries, validation failures, repair attempts,
    fact-check requests and refusals per model, most expensive first.

    Example: metrics_by_model()[0].validation_failure_rate → 0.0417
    """
    return _metrics("model", since)


def metrics_by_workflow(since: datetime | None = None) -> list[ModelMetrics]:
    """The same metrics per workflow (the user action whose budget the calls ran under)."""
    return _metrics("workflow", since)


def budget_warning(session_usage: Usage, budget_tokens: int) -> str | None:
    """A warning once the session has used 80% of its token budget (None below that)."""
    if budget_tokens <= 0:
        return None
    share = session_usage.total_tokens / budget_tokens
    if share >= 1:
        return (
            f"This session went over its budget of {budget_tokens:,} tokens. Consider pausing; "
            "the limit is SESSION_TOKEN_BUDGET in .env."
        )
    if share >= BUDGET_WARNING_SHARE:
        return f"This session has used {share:.0%} of its {budget_tokens:,}-token budget."
    return None
