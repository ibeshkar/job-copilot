# What: "What I know about you": everything the app remembers about the signed-in user
#       (profile, preferences, confirmed facts, learned style rules, documents) with edit,
#       delete and undo, the usage and cost summary, and "Delete all my data".
# Why: users stay in control of what is remembered and can see what their actions cost.
#      Every item lives in the user's own memory namespace, so a key of another user simply
#      does not exist here (404). Deleting everything needs the word DELETE in the request
#      body, checked on the server.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's memory and usage pages.

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from app import config as C
from app.api.deps import CurrentUser
from app.api.routers.documents import DocumentOut
from app.config import get_settings
from app.memory import store
from app.memory.store import Preferences, Profile
from app.services import documents, learning, my_data, usage
from app.services.conflicts import ConfirmationRequiredError
from app.utils.errors import NotFoundError

router = APIRouter(prefix="/insights", tags=["insights"])

CONFIRM_WORD = "DELETE"


class FactOut(BaseModel):
    """A fact about the user they confirmed at a claim check."""

    key: str
    text: str
    job_id: int | None = None  # the job whose claim check produced it
    created_at: datetime


class StyleRuleOut(BaseModel):
    """A writing rule. `source`: edit_diff (learned from an edit), rating (learned from
    repeated feedback) or explicit (typed by the user). `avoid_phrases` are exact words the
    rule bans; drafts are checked for them in code."""

    key: str
    rule: str
    source: Literal["edit_diff", "explicit", "rating"]
    created_at: datetime
    avoid_phrases: list[str] = Field(default_factory=list)


class Memory(BaseModel):
    """Everything remembered about the user."""

    profile: Profile | None
    preferences: Preferences
    facts: list[FactOut]  # oldest first
    style_rules: list[StyleRuleOut]  # oldest first
    documents: list[DocumentOut]
    is_empty: bool


class TextIn(BaseModel):
    text: str = Field(max_length=max(C.FACT_MAX_CHARS, C.STYLE_RULE_MAX_CHARS) * 2)


class UsageOut(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_usd: float
    label: str  # e.g. "12.4k tokens · $0.0062"

    @classmethod
    def of(cls, value: usage.Usage) -> "UsageOut":
        return cls(
            input_tokens=value.input_tokens,
            output_tokens=value.output_tokens,
            total_tokens=value.total_tokens,
            cost_usd=round(value.cost_usd, 6),
            label=value.label(),
        )


class ActionUsage(BaseModel):
    """Usage of one kind of action (e.g. "analyse_fit"), summed."""

    action: str
    runs: int  # logged rows: one per action and model
    input_tokens: int
    output_tokens: int
    cost_usd: float


class MetricsOut(BaseModel):
    """How one model (or one workflow) behaved, summed. `calls` is 0 for usage logged
    before call metrics were recorded."""

    name: str
    provider: str = ""
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    retries: int
    validation_failures: int
    repair_attempts: int
    judge_calls: int
    refusals: int
    latency_ms: int
    average_latency_ms: float | None = None
    validation_failure_rate: float | None = None

    @classmethod
    def of(cls, row: usage.ModelMetrics) -> "MetricsOut":
        return cls(
            **vars(row),
            average_latency_ms=row.average_latency_ms,
            validation_failure_rate=row.validation_failure_rate,
        )


class LastAction(BaseModel):
    action: str
    usage: UsageOut


class UsageSummary(BaseModel):
    """The user's own usage. `period` covers the time since `since` (all time if left out);
    the budget warning compares `period` with the session token budget."""

    since: datetime | None = None
    period: UsageOut
    all_time: UsageOut
    last_action: LastAction | None = None
    token_budget: int
    budget_warning: str | None = None
    by_action: list[ActionUsage]  # most expensive first
    by_model: list[MetricsOut]
    by_workflow: list[MetricsOut]


class DeleteAllRequest(BaseModel):
    confirm: str = Field(max_length=20)


class DeleteAllOut(BaseModel):
    deleted: bool = True
    message: str = (
        "Everything stored about you was deleted. Your account is still there; "
        "you can set it up again."
    )


def _fact(key: str, fact: store.Fact) -> FactOut:
    return FactOut(key=key, text=fact.text, job_id=fact.job_id, created_at=fact.created_at)


def _rule(key: str, rule) -> StyleRuleOut:
    return StyleRuleOut(key=key, **rule.model_dump())


def _own_fact(key: str) -> None:
    if key not in store.list_facts():
        raise NotFoundError(f"Fact {key} not found")


def _own_rule(key: str) -> None:
    if key not in store.list_style_rules():
        raise NotFoundError(f"Style rule {key} not found")


@router.get("/memory")
def get_memory(_user: CurrentUser) -> Memory:
    data = my_data.load()
    return Memory(
        profile=data.profile,
        preferences=data.preferences,
        facts=[_fact(key, fact) for key, fact in data.facts.items()],
        style_rules=[_rule(key, rule) for key, rule in data.style_rules.items()],
        documents=[DocumentOut(**vars(d)) for d in documents.list_documents()],
        is_empty=data.is_empty,
    )


@router.patch("/facts/{key}")
def update_fact(key: str, body: TextIn, _user: CurrentUser) -> FactOut:
    """Reword a confirmed fact."""
    _own_fact(key)
    my_data.update_fact(key, body.text)
    facts = store.list_facts()
    if key not in facts:  # an empty text deletes the fact
        raise NotFoundError(f"Fact {key} was deleted")
    return _fact(key, facts[key])


@router.delete("/facts/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fact(key: str, _user: CurrentUser) -> Response:
    _own_fact(key)
    my_data.delete_fact(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/style-rules", status_code=status.HTTP_201_CREATED)
def add_style_rule(body: TextIn, _user: CurrentUser) -> StyleRuleOut:
    """Add a writing rule in the user's own words, e.g. "Never use the word 'passionate'"."""
    key = my_data.add_style_rule(body.text)
    return _rule(key, store.list_style_rules()[key])


@router.patch("/style-rules/{key}")
def update_style_rule(key: str, body: TextIn, _user: CurrentUser) -> StyleRuleOut:
    """Reword a style rule. Banned words the new wording no longer mentions are dropped."""
    _own_rule(key)
    my_data.update_style_rule(key, body.text)
    rules = store.list_style_rules()
    if key not in rules:  # an empty text deletes the rule
        raise NotFoundError(f"Style rule {key} was deleted")
    return _rule(key, rules[key])


@router.delete("/style-rules/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_style_rule(key: str, _user: CurrentUser) -> Response:
    _own_rule(key)
    my_data.delete_style_rule(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/style-rules/{key}/undo", status_code=status.HTTP_204_NO_CONTENT)
def undo_learned_rule(key: str, _user: CurrentUser) -> Response:
    """Undo a rule the app just learned from an edit or a rating: the rule is forgotten.
    The keys come from the job snapshot's `learned_rules` and from learning runs."""
    _own_rule(key)
    learning.undo(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/usage")
def get_usage(
    _user: CurrentUser,
    since: Annotated[
        datetime | None, Query(description="Start of the period, e.g. when the user signed in")
    ] = None,
) -> UsageSummary:
    """Tokens and estimated cost of the user's own AI actions."""
    budget = get_settings().session_token_budget
    period = usage.usage_since(since)
    last = usage.last_action()
    return UsageSummary(
        since=since,
        period=UsageOut.of(period),
        all_time=UsageOut.of(usage.usage_since(None)),
        last_action=LastAction(action=last[0], usage=UsageOut.of(last[1])) if last else None,
        token_budget=budget,
        budget_warning=usage.budget_warning(period, budget) if since is not None else None,
        by_action=[
            ActionUsage(
                action=row["action"],
                runs=row["calls"],
                input_tokens=row["input tokens"],
                output_tokens=row["output tokens"],
                cost_usd=row["cost (USD)"],
            )
            for row in usage.usage_report(since)
        ],
        by_model=[MetricsOut.of(row) for row in usage.metrics_by_model(since)],
        by_workflow=[MetricsOut.of(row) for row in usage.metrics_by_workflow(since)],
    )


@router.post("/delete-all")
def delete_all_my_data(body: DeleteAllRequest, _user: CurrentUser) -> DeleteAllOut:
    """Delete everything stored about the user: memory, documents, jobs, drafts, chats,
    interviews, usage, runs, and the data of the mailbox, CV-review and job-discovery
    features. The account and the sign-in stay. `confirm` must be the word DELETE."""
    if body.confirm != CONFIRM_WORD:
        raise ConfirmationRequiredError("Delete-all without confirmation")
    my_data.delete_all_data()
    return DeleteAllOut()
