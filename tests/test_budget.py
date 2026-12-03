# What: tests for workflow budgets (app/agent/budget.py), the per-model counters every model
#       call reports to, and how those counters are saved and reported (app/services/usage.py,
#       `UsageLog`, migration 20).
# Why: a retry loop bounds one call; the budget bounds one user action (calls, tokens, cost,
#      time, repairs, fact checks, rewrites) and the counters show per model how often answers
#      fail validation, need a repair, get refused, and how slow and expensive they are.
# Used by: pytest. Offline: a fake clock and a scripted provider, no network, no sleeping.

import sqlite3
import threading
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import HumanMessage
from sqlmodel import Session, create_engine, select

from app.agent import budget
from app.agent import llm as llm_module
from app.agent.budget import BudgetLimits, Meter, limits_for, workflow_budget
from app.agent.llm import invoke_structured
from app.agent.state import GuardReport, TopicCheck
from app.config import WORKFLOW_BUDGET_DEFAULTS, WORKFLOW_BUDGET_LIMITS, get_settings
from app.db import migrations, repo
from app.db.models import UsageLog
from app.services import usage
from app.services.observability import track_run
from app.utils.errors import (
    BudgetExceededError,
    ConfigError,
    LLMRefusalError,
    LLMServiceError,
)
from tests.fakes import FakeClock, FakeProvider, FakeStructuredLLM, completion, provider_error
from tests.test_migrations import legacy_database

ASK = [HumanMessage("Is this about jobs?")]
GOOD = '{"on_topic": true, "reason": "about a job"}'
MALFORMED = '{"on_topic": "perhaps"}'
VERDICT = TopicCheck(on_topic=True, reason="ok")


def limits(**overrides: float) -> BudgetLimits:
    base = {
        "max_model_calls": 100,
        "max_total_tokens": 10**6,
        "max_cost_usd": 100.0,
        "max_seconds": 1000.0,
        "max_repairs": 100,
        "max_judge_calls": 100,
        "max_regenerations": 100,
    }
    return BudgetLimits(**{**base, **overrides})


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(llm_module, "_clock", fake)
    monkeypatch.setattr(llm_module, "_sleep", fake.sleep)
    monkeypatch.delenv("WORKFLOW_BUDGETS", raising=False)
    get_settings.cache_clear()
    yield fake
    get_settings.cache_clear()


def double(answer=VERDICT, schema=TopicCheck) -> FakeStructuredLLM:
    return FakeStructuredLLM({schema: answer})


# ---------------------------------------------------------------- limits


def test_every_workflow_has_every_limit(clock) -> None:
    assert set(WORKFLOW_BUDGET_DEFAULTS["*"]) == set(WORKFLOW_BUDGET_LIMITS)
    for workflow in [*WORKFLOW_BUDGET_DEFAULTS, "an_action_added_later"]:
        found = limits_for(workflow)
        assert all(getattr(found, name) >= 0 for name in WORKFLOW_BUDGET_LIMITS)
    # A workflow's own entry overrides single limits and inherits the rest.
    assert limits_for("analyse_fit").max_model_calls == 40
    assert limits_for("analyse_fit").max_repairs == limits_for("draft").max_repairs


def test_settings_override_the_defaults(clock, monkeypatch) -> None:
    monkeypatch.setenv(
        "WORKFLOW_BUDGETS", '{"*": {"max_cost_usd": 0.05}, "chat": {"max_model_calls": 2}}'
    )
    get_settings.cache_clear()

    assert limits_for("draft").max_cost_usd == 0.05
    assert (limits_for("chat").max_model_calls, limits_for("chat").max_cost_usd) == (2, 0.05)
    assert limits_for("draft").max_model_calls == 12  # untouched default


@pytest.mark.parametrize(
    "bad", ['{"draft": {"max_typo": 1}}', '{"draft": {"max_model_calls": -1}}']
)
def test_invalid_limits_are_a_configuration_error(clock, monkeypatch, bad) -> None:
    monkeypatch.setenv("WORKFLOW_BUDGETS", bad)
    get_settings.cache_clear()

    with pytest.raises(ConfigError) as caught:
        limits_for("draft")

    assert "WORKFLOW_BUDGETS" in caught.value.user_message


# ---------------------------------------------------------------- each limit stops the action


def test_the_call_limit_stops_before_the_next_request(clock) -> None:
    llm = double()

    with workflow_budget("draft", limits=limits(max_model_calls=2), clock=clock) as running:
        invoke_structured(llm, TopicCheck, ASK)
        invoke_structured(llm, TopicCheck, ASK)
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(llm, TopicCheck, ASK)

    assert len(llm.calls) == 2  # the third request was never sent
    assert caught.value.limit == "max_model_calls"
    assert "2 AI requests" in caught.value.user_message
    assert (caught.value.code, caught.value.http_status) == ("budget_exceeded", 429)
    assert running.summary()["model_calls"] == 2


def test_the_token_limit_counts_input_and_output(clock) -> None:
    provider = FakeProvider([completion(GOOD, usage=(700, 400))], clock)
    model = provider.chat_model()

    with workflow_budget("draft", limits=limits(max_total_tokens=1000), clock=clock):
        invoke_structured(model, TopicCheck, ASK)  # 1100 tokens: over the limit now
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(model, TopicCheck, ASK)

    assert caught.value.limit == "max_total_tokens" and len(provider.requests) == 1


def test_the_cost_limit_uses_the_price_table(clock) -> None:
    # gpt-4o: $2.50 / 1M input and $10 / 1M output → this answer costs $0.035.
    provider = FakeProvider([completion(GOOD, usage=(10_000, 1_000), model="openai/gpt-4o")], clock)
    model = provider.chat_model("openai/gpt-4o")

    with workflow_budget("draft", limits=limits(max_cost_usd=0.03), clock=clock) as running:
        invoke_structured(model, TopicCheck, ASK)
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(model, TopicCheck, ASK)

    assert caught.value.limit == "max_cost_usd"
    assert running.summary()["estimated_cost_usd"] == pytest.approx(0.035)
    assert "$0.03" in caught.value.user_message


def test_the_time_limit_covers_the_whole_action(clock) -> None:
    llm = double()

    with workflow_budget("draft", limits=limits(max_seconds=30), clock=clock):
        invoke_structured(llm, TopicCheck, ASK)
        clock.advance(31)  # time spent anywhere in the action counts, not only in requests
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(llm, TopicCheck, ASK)

    assert caught.value.limit == "max_seconds" and len(llm.calls) == 1


def test_the_judge_limit_only_stops_fact_check_requests(clock) -> None:
    report = GuardReport(unsupported=[])
    llm = FakeStructuredLLM({GuardReport: report, TopicCheck: VERDICT})

    with workflow_budget("draft", limits=limits(max_judge_calls=1), clock=clock) as running:
        invoke_structured(llm, GuardReport, ASK, purpose="judge")
        assert not running.judge_available()
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(llm, GuardReport, ASK, purpose="judge")
        invoke_structured(llm, TopicCheck, ASK)  # other requests are still allowed

    assert caught.value.limit == "max_judge_calls"
    assert running.summary()["judge_calls"] == 1 and running.summary()["model_calls"] == 2


def test_the_rewrite_limit_is_counted_by_the_budget(clock) -> None:
    with workflow_budget("draft", limits=limits(max_regenerations=1), clock=clock) as running:
        assert running.allow_regeneration()
        assert not running.allow_regeneration()

    assert running.summary()["regenerations"] == 1


def test_the_message_says_what_was_saved(clock) -> None:
    llm = double()

    with workflow_budget("draft", limits=limits(max_model_calls=0), clock=clock) as running:
        running.note_preserved("Posting read")
        running.note_preserved("Requirements extracted")
        running.note_preserved("Posting read")  # once is enough
        with pytest.raises(BudgetExceededError) as caught:
            invoke_structured(llm, TopicCheck, ASK)

    assert caught.value.preserved == ["Posting read", "Requirements extracted"]
    assert "Saved so far: Posting read; Requirements extracted." in caught.value.user_message
    assert "Continue to pick up from the last saved step" in caught.value.user_message


# ---------------------------------------------------------------- scope


def test_no_budget_means_no_limit_and_no_error(clock) -> None:
    assert budget.current_budget() is None and budget.remaining_seconds() is None

    assert invoke_structured(double(), TopicCheck, ASK) == VERDICT


def test_a_nested_action_joins_the_budget_of_the_action_that_started_first(clock) -> None:
    llm = double()

    with workflow_budget("chat", limits=limits(max_model_calls=1), clock=clock) as outer:
        with workflow_budget("estimate_salary") as inner:  # e.g. a tool run by the chat
            assert inner is outer
            invoke_structured(llm, TopicCheck, ASK)
        assert budget.current_budget() is outer  # the inner block did not close it
        with pytest.raises(BudgetExceededError):
            invoke_structured(llm, TopicCheck, ASK)

    assert budget.current_budget() is None


def test_budgets_of_different_threads_do_not_mix(clock) -> None:
    seen: dict[str, object] = {}

    def other_user() -> None:
        seen["inside"] = budget.current_budget()

    with workflow_budget("draft", limits=limits(), clock=clock):
        worker = threading.Thread(target=other_user)
        worker.start()
        worker.join()

    assert seen["inside"] is None  # a context variable, not a global


# ---------------------------------------------------------------- counters per model


def test_counters_are_kept_per_model(clock) -> None:
    mini = FakeProvider([completion(MALFORMED), completion(GOOD)], clock, seconds_per_request=2)
    claude = FakeProvider(
        [
            provider_error(503),
            completion(None, refusal="No.", model="anthropic/claude-haiku-5.5"),
        ],
        clock,
        seconds_per_request=3,
    )

    with budget.open_meter() as meter:
        invoke_structured(mini.chat_model(), TopicCheck, ASK)
        with pytest.raises(LLMRefusalError):
            invoke_structured(claude.chat_model("anthropic/claude-haiku-5.5"), TopicCheck, ASK)

    stats = meter.snapshot()
    a, b = stats["openai/gpt-4o-mini"], stats["anthropic/claude-haiku-5.5"]
    assert (a.calls, a.validation_failures, a.repair_attempts, a.retries) == (2, 1, 1, 0)
    assert (a.latency_ms, a.latencies_ms) == (4000, [2000, 2000])
    assert (a.input_tokens, a.output_tokens) == (20, 10) and a.cost_usd > 0
    assert (b.calls, b.retries, b.refusals, b.validation_failures) == (2, 1, 1, 0)
    assert b.latency_ms == 6000
    total = meter.totals()
    assert (total.calls, total.retries, total.refusals) == (4, 1, 1)


def test_the_meter_is_safe_to_fill_from_several_threads() -> None:
    meter = Meter()

    def work() -> None:
        for _ in range(500):
            meter.record_call("m", input_tokens=1, latency_ms=1)
            meter.record_retry("m")

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    stats = meter.snapshot()["m"]
    assert (stats.calls, stats.retries, stats.input_tokens) == (4000, 4000, 4000)
    assert len(stats.latencies_ms) == budget.MAX_LATENCY_SAMPLES  # bounded in memory


# ---------------------------------------------------------------- saved and reported


def test_an_action_saves_its_call_metrics_per_model(app_db, clock) -> None:
    provider = FakeProvider(
        [provider_error(500), completion(MALFORMED), completion(GOOD)],
        clock,
        seconds_per_request=1.5,
    )

    with track_run("analyse_fit", job_id=1), workflow_budget("analyse_fit", clock=clock):
        invoke_structured(provider.chat_model(), TopicCheck, ASK)

    with repo.session_scope() as session:
        [row] = session.exec(select(UsageLog)).all()
    assert (row.action, row.workflow, row.model) == (
        "analyse_fit",
        "analyse_fit",
        "openai/gpt-4o-mini",
    )
    assert row.provider == "openai"
    assert (row.calls, row.retries, row.validation_failures, row.repair_attempts) == (3, 1, 1, 1)
    assert row.latency_ms == 4500
    # Both answers were billed, also the one that failed validation.
    assert (row.input_tokens, row.output_tokens) == (20, 10)
    assert row.cost_usd == pytest.approx((20 * 0.15 + 10 * 0.60) / 1e6)


def test_a_model_whose_every_request_failed_still_gets_a_row(app_db, clock) -> None:
    provider = FakeProvider([provider_error(500)], clock)

    with pytest.raises(LLMServiceError), track_run("draft"):
        invoke_structured(provider.chat_model(), TopicCheck, ASK)

    [row] = usage.metrics_by_model()
    assert (row.name, row.calls, row.retries, row.cost_usd) == ("openai/gpt-4o-mini", 3, 2, 0.0)


def test_metrics_by_model_and_by_workflow(app_db, clock) -> None:
    mini = FakeProvider([completion(MALFORMED), completion(GOOD)], clock, seconds_per_request=1)
    gemini = FakeProvider(
        [completion(GOOD, model="google/gemini-3.1-flash-lite", usage=(100, 50))],
        clock,
        seconds_per_request=4,
    )
    judge = FakeProvider([completion('{"unsupported": []}')], clock)

    with track_run("draft"), workflow_budget("draft", clock=clock):
        invoke_structured(mini.chat_model(), TopicCheck, ASK)
        invoke_structured(judge.chat_model(), GuardReport, ASK, purpose="judge")
    with track_run("help_bot"), workflow_budget("help_bot", clock=clock):
        invoke_structured(gemini.chat_model("google/gemini-3.1-flash-lite"), TopicCheck, ASK)

    by_model = {row.name: row for row in usage.metrics_by_model()}
    mini_row = by_model["openai/gpt-4o-mini"]
    assert (mini_row.provider, mini_row.calls) == ("openai", 3)
    assert (mini_row.validation_failures, mini_row.repair_attempts, mini_row.judge_calls) == (
        1,
        1,
        1,
    )
    assert mini_row.validation_failure_rate == pytest.approx(1 / 3, abs=1e-4)
    assert mini_row.average_latency_ms == pytest.approx(2000 / 3, abs=0.1)
    gemini_row = by_model["google/gemini-3.1-flash-lite"]
    assert (gemini_row.provider, gemini_row.calls, gemini_row.average_latency_ms) == (
        "google",
        1,
        4000.0,
    )
    assert gemini_row.cost_usd == pytest.approx((100 * 0.25 + 50 * 1.50) / 1e6)

    by_workflow = {row.name: row for row in usage.metrics_by_workflow()}
    assert set(by_workflow) == {"draft", "help_bot"}
    assert by_workflow["draft"].calls == 3 and by_workflow["help_bot"].calls == 1

    later = datetime.now(UTC) + timedelta(minutes=1)
    assert usage.metrics_by_model(since=later) == []


def test_the_existing_reports_still_add_up(app_db, clock) -> None:
    provider = FakeProvider([completion(GOOD, usage=(1000, 500))], clock)

    with track_run("draft") as counted:
        invoke_structured(provider.chat_model(), TopicCheck, ASK)

    assert (counted.input_tokens, counted.output_tokens) == (1000, 500)
    assert usage.usage_since().total_tokens == 1500
    assert usage.last_action()[0] == "draft"
    [row] = usage.usage_report()
    assert (row["action"], row["calls"], row["input tokens"]) == ("draft", 1, 1000)
    assert usage.budget_warning(usage.usage_since(), 1600) is not None


def test_usage_rows_from_before_the_metrics_stay_valid(tmp_path) -> None:
    """Migration 20 adds the columns with defaults; an old row reads as "not recorded"."""
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")

    migrations.migrate(engine)
    migrations.migrate(engine)  # running it again changes nothing

    with Session(engine) as session:
        [row] = session.exec(select(UsageLog)).all()
        assert (row.action, row.input_tokens, row.cost_usd) == ("draft", 900, 0.001)
        assert (row.calls, row.retries, row.validation_failures, row.repair_attempts) == (0,) * 4
        assert (row.judge_calls, row.refusals, row.latency_ms) == (0, 0, 0)
        assert (row.provider, row.workflow) == ("", "")
        grouped = repo.usage_metrics(session, "model")
    assert grouped["openai/gpt-4o-mini"]["rows"] == 1
    assert grouped["openai/gpt-4o-mini"]["calls"] == 0
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(usagelog)")}
    assert {"calls", "retries", "validation_failures", "repair_attempts", "latency_ms"} <= columns
    assert 20 in {m.version for m in migrations.MIGRATIONS}


def test_metrics_are_scoped_to_the_current_user(app_db, clock) -> None:
    from app.identity import UserContext, use_user

    provider = FakeProvider([completion(GOOD)], clock)
    with track_run("draft"):
        invoke_structured(provider.chat_model(), TopicCheck, ASK)

    assert len(usage.metrics_by_model()) == 1
    with use_user(UserContext(id=999, namespace="u999")):
        assert usage.metrics_by_model() == [] and usage.metrics_by_workflow() == []
