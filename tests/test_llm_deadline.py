# What: tests for the outbound-call policy of app/agent/llm.py (review finding C): one retry
#       owner, a bounded number of requests, one end-to-end deadline per logical call that
#       also covers the waits and the schema repair, a per-request timeout taken from what is
#       left of it, and one typed error per kind of failure.
# Why: the old code could send 12 requests of 60 s each for one call (SDK retry × tenacity ×
#      schema retry) and never interrupted a request in flight. These tests run the REAL
#      client stack (LangChain → openai SDK → httpx) against a mock transport and a fake
#      clock, so they prove what goes over the wire without a network or a real sleep.
# Used by: pytest.

import logging
import threading
from concurrent.futures import TimeoutError as FutureTimeoutError

import httpx
import pytest
from langchain_core.messages import HumanMessage

from app.agent import budget
from app.agent import llm as llm_module
from app.agent.llm import HARD_TIMEOUT_GRACE_SECONDS, get_llm, invoke_chat, invoke_structured
from app.agent.state import TopicCheck
from app.config import get_settings
from app.utils.deadline import Deadline
from app.utils.errors import (
    KEY_REJECTED_MESSAGE,
    NETWORK_MESSAGE,
    NO_CREDIT_MESSAGE,
    PERMISSION_MESSAGE,
    AppError,
    BudgetExceededError,
    ConfigError,
    DeadlineExceededError,
    LLMAuthError,
    LLMInvalidRequestError,
    LLMRefusalError,
    LLMServiceError,
    ModelConfigError,
    OutputTruncatedError,
    RateLimitedError,
    StructuredOutputError,
    friendly_message,
)
from tests.fakes import FakeClock, FakeProvider, completion, provider_error

ASK = [HumanMessage("Is this about jobs?")]
GOOD = '{"on_topic": true, "reason": "about a job"}'
MALFORMED = '{"on_topic": "CANDIDATE-SECRET-TEXT", "reason": 5}'
EXPECTED = TopicCheck(on_topic=True, reason="about a job")


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    """A fake clock behind the module's clock and sleep: no test here really waits."""
    fake = FakeClock()
    monkeypatch.setattr(llm_module, "_clock", fake)
    monkeypatch.setattr(llm_module, "_sleep", fake.sleep)
    for name in (
        "LLM_CALL_DEADLINE_SECONDS",
        "LLM_ATTEMPT_TIMEOUT_SECONDS",
        "LLM_MAX_ATTEMPTS",
        "LLM_MAX_REPAIRS",
        "JOBCOPILOT_OFFLINE",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield fake
    get_settings.cache_clear()


def ask(provider: FakeProvider, **kwargs) -> TopicCheck:
    return invoke_structured(provider.chat_model(), TopicCheck, ASK, **kwargs)


# ---------------------------------------------------------------- the policy in numbers


def test_policy_defaults_are_bounded() -> None:
    settings = get_settings()

    assert settings.llm_max_attempts == 3 and settings.llm_max_repairs == 1
    assert settings.llm_attempt_timeout_seconds <= settings.llm_call_deadline_seconds
    # Every limit of every workflow budget is a positive, finite number.
    for workflow in ("analyse_fit", "draft", "chat", "interview", "help_bot", "anything-else"):
        limits = budget.limits_for(workflow)
        assert all(0 < value < 10**7 for value in vars(limits).values())


def test_the_sdk_does_not_retry_and_gets_the_attempt_timeout(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    monkeypatch.delenv("JOBCOPILOT_OFFLINE", raising=False)
    get_settings.cache_clear()
    try:
        model = get_llm()
        assert model.max_retries == 0  # our code is the one retry owner
        assert model.request_timeout == get_settings().llm_attempt_timeout_seconds
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------- retries


def test_a_transient_failure_is_retried_and_then_succeeds(clock) -> None:
    provider = FakeProvider([provider_error(503), completion(GOOD)], clock)

    assert ask(provider) == EXPECTED
    assert len(provider.requests) == 2
    assert clock.sleeps == [0.5]  # one backoff, taken from the fake clock


def test_retries_stop_at_the_attempt_bound(clock) -> None:
    provider = FakeProvider([provider_error(500)], clock)

    with pytest.raises(LLMServiceError) as caught:
        ask(provider)

    assert len(provider.requests) == 3  # llm_max_attempts, not 3 × 2 × 2
    assert clock.sleeps == [0.5, 1.0]
    assert caught.value.retryable and caught.value.code == "ai_service_unavailable"


def test_no_connection_is_retried_then_reported_as_a_network_problem(clock) -> None:
    provider = FakeProvider([httpx.ConnectError("no route")], clock)

    with pytest.raises(LLMServiceError) as caught:
        ask(provider)

    assert len(provider.requests) == 3
    assert caught.value.user_message == NETWORK_MESSAGE


def test_worst_case_is_four_requests_per_logical_call(clock) -> None:
    """Transient failures and a malformed answer together: the repair gets no fresh retry
    allowance. (Before: 2 SDK tries × 3 tenacity attempts × 2 schema attempts = 12.)"""
    script = [
        provider_error(500),
        provider_error(500),
        completion(MALFORMED),  # attempt 3 answers, but not in the schema
        provider_error(500),  # the repair request fails: no retries are left for it
    ]
    provider = FakeProvider(script, clock)

    with pytest.raises(LLMServiceError):
        ask(provider)

    settings = get_settings()
    assert len(provider.requests) == settings.llm_max_attempts + settings.llm_max_repairs == 4


# ---------------------------------------------------------------- the deadline


def test_each_request_gets_its_timeout_from_what_is_left_of_the_deadline(clock) -> None:
    """The value that reaches httpx shrinks as the budget is used up: this is what cuts off
    a request in flight, not a check between attempts."""
    provider = FakeProvider([provider_error(500)], clock, seconds_per_request=10)

    with pytest.raises(LLMServiceError):
        ask(provider, deadline=Deadline(30, clock=clock))

    # 30 s left → 30; after 10 s in flight + 0.5 s backoff → 19.5; then 10 + 1.0 → 8.5.
    assert provider.timeouts == pytest.approx([30, 19.5, 8.5])
    # The third request would have taken 10 s; its 8.5 s timeout cut it off in flight, so
    # attempts + waits + time inside the requests end exactly on the 30 s budget.
    assert clock.now - 1000.0 == pytest.approx(30)


def test_the_attempt_timeout_is_capped_and_then_follows_the_remaining_budget(clock) -> None:
    provider = FakeProvider([provider_error(500)], clock, seconds_per_request=55)

    with pytest.raises(AppError):
        ask(provider)  # default deadline 120 s, at most 60 s per request

    # 120 s: 60 (cap) → 55 s used + 0.5 s wait → 60 (cap; 64.5 left) → … → 8.5 left.
    assert provider.timeouts == pytest.approx([60, 60, 8.5])
    assert clock.now - 1000.0 == pytest.approx(get_settings().llm_call_deadline_seconds)


def test_the_deadline_cuts_the_retries_short(clock) -> None:
    provider = FakeProvider([provider_error(500)], clock, seconds_per_request=9.8)

    with pytest.raises(DeadlineExceededError) as caught:
        ask(provider, deadline=Deadline(10, clock=clock))

    assert len(provider.requests) == 1  # no time left for the backoff and a second request
    assert clock.sleeps == []
    assert caught.value.code == "deadline_exceeded" and caught.value.retryable


def test_no_request_is_sent_once_the_deadline_has_passed(clock) -> None:
    deadline = Deadline(5, clock=clock)
    clock.advance(6)
    provider = FakeProvider([completion(GOOD)], clock)

    with pytest.raises(DeadlineExceededError):
        ask(provider, deadline=deadline)

    assert provider.requests == []


def test_a_request_that_outlives_its_timeout_is_abandoned(clock, monkeypatch) -> None:
    """The HTTP timeout applies per read, so a provider that keeps trickling bytes could
    hold a request open. The backstop stops waiting after timeout + grace; the whole call
    still ends within the deadline plus one grace period."""
    release = threading.Event()
    waited: list[float] = []

    def hang(number: int, body: dict) -> httpx.Response:
        release.wait(5)  # "in flight" until the test lets go
        return completion(GOOD)

    def give_up_waiting(outcome, seconds: float):
        waited.append(seconds)
        clock.advance(seconds)  # the time really spent waiting
        raise FutureTimeoutError

    monkeypatch.setattr(llm_module, "_wait_for", give_up_waiting)
    provider = FakeProvider([hang], clock)
    try:
        with pytest.raises(AppError) as caught:
            ask(provider, deadline=Deadline(20, clock=clock))
    finally:
        release.set()

    assert waited[0] == pytest.approx(20 + HARD_TIMEOUT_GRACE_SECONDS)
    assert len(waited) == 1  # the budget is gone: no second attempt
    assert isinstance(caught.value, DeadlineExceededError | LLMServiceError)
    assert clock.now - 1000.0 <= 20 + HARD_TIMEOUT_GRACE_SECONDS


def test_a_call_never_outlives_its_workflow_time_budget(clock) -> None:
    provider = FakeProvider([completion(GOOD)], clock)
    limits = budget.limits_for("draft")
    short = type(limits)(**{**vars(limits), "max_seconds": 7.0})

    with budget.workflow_budget("draft", limits=short, clock=clock):
        clock.advance(3)
        assert ask(provider) == EXPECTED

    assert provider.timeouts == pytest.approx([4.0])  # 7 s budget − 3 s already used


# ---------------------------------------------------------------- rate limits


def test_rate_limit_waits_as_long_as_the_provider_asks(clock) -> None:
    provider = FakeProvider([provider_error(429, {"retry-after": "7"}), completion(GOOD)], clock)

    assert ask(provider) == EXPECTED
    assert clock.sleeps == [7.0]


def test_rate_limit_with_a_wait_longer_than_the_budget_fails_fast(clock) -> None:
    provider = FakeProvider([provider_error(429, {"retry-after": "300"})], clock)

    with pytest.raises(RateLimitedError) as caught:
        ask(provider)

    assert len(provider.requests) == 1 and clock.sleeps == []  # no pointless waiting
    assert caught.value.retry_after_seconds == 300
    assert "300 seconds" in caught.value.user_message
    assert (caught.value.code, caught.value.http_status) == ("ai_rate_limited", 429)


def test_rate_limit_that_never_clears_ends_as_rate_limited(clock) -> None:
    provider = FakeProvider([provider_error(429)], clock)

    with pytest.raises(RateLimitedError):
        ask(provider)

    assert len(provider.requests) == 3


# ---------------------------------------------------------------- errors that are not retried


@pytest.mark.parametrize(
    ("status", "error", "message"),
    [
        (401, LLMAuthError, KEY_REJECTED_MESSAGE),
        (403, LLMAuthError, PERMISSION_MESSAGE),
        (402, LLMAuthError, NO_CREDIT_MESSAGE),
        (400, LLMInvalidRequestError, LLMInvalidRequestError.user_message),
        (422, LLMInvalidRequestError, LLMInvalidRequestError.user_message),
        (404, ModelConfigError, None),
    ],
)
def test_errors_that_would_fail_again_are_sent_exactly_once(clock, status, error, message) -> None:
    provider = FakeProvider([provider_error(status)], clock)

    with pytest.raises(error) as caught:
        ask(provider)

    assert len(provider.requests) == 1 and clock.sleeps == []
    assert not caught.value.retryable
    if message is not None:
        assert caught.value.user_message == message


def test_rejected_key_is_a_configuration_error(clock) -> None:
    with pytest.raises(ConfigError) as caught:  # existing callers catch ConfigError
        ask(FakeProvider([provider_error(401)], clock))

    assert caught.value.code == "ai_auth_failed"


def test_a_400_about_an_unsupported_capability_is_a_model_configuration_error(clock) -> None:
    answer = provider_error(400, message="response_format json_schema is not supported")
    provider = FakeProvider([answer], clock)

    with pytest.raises(ModelConfigError) as caught:
        ask(provider)

    assert len(provider.requests) == 1
    assert "openai/gpt-4o-mini" in caught.value.user_message


@pytest.mark.parametrize(
    "answer",
    [
        completion(None, refusal="I can't help with that."),
        completion("", finish_reason="content_filter"),
    ],
    ids=["refusal-field", "content-filter"],
)
def test_a_refusal_is_not_retried_and_not_repaired(clock, answer) -> None:
    provider = FakeProvider([answer], clock)

    with budget.open_meter() as meter, pytest.raises(LLMRefusalError) as caught:
        ask(provider)

    assert len(provider.requests) == 1
    assert (caught.value.code, caught.value.retryable) == ("ai_refused", False)
    assert meter.totals().refusals == 1 and meter.totals().repair_attempts == 0


def test_an_answer_cut_off_at_the_token_limit_is_not_asked_again(clock) -> None:
    provider = FakeProvider([completion('{"on_topic": tr', finish_reason="length")], clock)

    with pytest.raises(OutputTruncatedError) as caught:
        ask(provider)

    assert len(provider.requests) == 1
    assert isinstance(caught.value, StructuredOutputError)  # existing handlers still match
    assert caught.value.code == "ai_output_truncated"


# ---------------------------------------------------------------- malformed output and repair


def test_a_malformed_answer_gets_one_repair_inside_the_same_deadline(clock) -> None:
    provider = FakeProvider([completion(MALFORMED)], clock, seconds_per_request=20)

    with budget.open_meter() as meter, pytest.raises(StructuredOutputError) as caught:
        ask(provider, deadline=Deadline(50, clock=clock))

    assert len(provider.requests) == 2  # the answer and ONE repair
    # The repair's timeout is what the first request left over: no fresh budget.
    assert provider.timeouts == pytest.approx([50, 30])
    repair_messages = provider.requests[1][1]["messages"]
    assert "did not match" in repair_messages[-1]["content"]
    used = meter.totals()
    assert (used.calls, used.validation_failures, used.repair_attempts) == (2, 2, 1)
    assert caught.value.code == "ai_output_invalid"


def test_a_repair_that_succeeds_returns_the_valid_answer(clock) -> None:
    provider = FakeProvider([completion(MALFORMED), completion(GOOD)], clock)

    with budget.open_meter() as meter:
        assert ask(provider) == EXPECTED

    assert (meter.totals().validation_failures, meter.totals().repair_attempts) == (1, 1)


def test_no_repair_when_the_deadline_is_used_up(clock) -> None:
    provider = FakeProvider([completion(MALFORMED)], clock, seconds_per_request=30)

    with pytest.raises(DeadlineExceededError):
        ask(provider, deadline=Deadline(30, clock=clock))

    assert len(provider.requests) == 1


def test_the_repair_is_paid_from_the_same_workflow_budget(clock) -> None:
    provider = FakeProvider([completion(MALFORMED)], clock)
    limits = budget.limits_for("draft")
    one_call = type(limits)(**{**vars(limits), "max_model_calls": 1})

    with (
        budget.workflow_budget("draft", limits=one_call, clock=clock) as running,
        pytest.raises(BudgetExceededError) as caught,
    ):
        ask(provider)

    assert len(provider.requests) == 1  # the repair was refused before it was sent
    assert caught.value.limit == "max_model_calls"
    assert running.summary()["validation_failures"] == 1


def test_the_cap_on_repairs_stops_a_model_that_keeps_answering_badly(clock) -> None:
    provider = FakeProvider([completion(MALFORMED)], clock)
    limits = budget.limits_for("draft")
    no_repairs = type(limits)(**{**vars(limits), "max_repairs": 0})

    with (
        budget.workflow_budget("draft", limits=no_repairs, clock=clock),
        pytest.raises(BudgetExceededError) as caught,
    ):
        ask(provider)

    assert caught.value.limit == "max_repairs" and len(provider.requests) == 1


def test_tokens_of_failed_answers_count_towards_the_cost_budget(clock) -> None:
    provider = FakeProvider([completion(MALFORMED, usage=(1000, 500))], clock)

    with budget.workflow_budget("draft", clock=clock) as running, pytest.raises(AppError):
        ask(provider)

    summary = running.summary()
    assert (summary["input_tokens"], summary["output_tokens"]) == (2000, 1000)
    assert summary["estimated_cost_usd"] == pytest.approx((2000 * 0.15 + 1000 * 0.60) / 1e6)


# ---------------------------------------------------------------- the chat path


def test_chat_calls_follow_the_same_deadline_and_retry_rules(clock) -> None:
    provider = FakeProvider(
        [provider_error(502), completion("Hello!")], clock, seconds_per_request=5
    )

    answer = invoke_chat(provider.chat_model(), ASK, deadline=Deadline(40, clock=clock))

    assert answer.content == "Hello!"
    assert provider.timeouts == pytest.approx([40, 34.5])


def test_chat_refusal_and_auth_errors_are_typed(clock) -> None:
    with pytest.raises(LLMRefusalError):
        invoke_chat(FakeProvider([completion(None, refusal="No.")], clock).chat_model(), ASK)
    with pytest.raises(LLMAuthError):
        invoke_chat(FakeProvider([provider_error(401)], clock).chat_model(), ASK)


# ---------------------------------------------------------------- messages and logs


@pytest.mark.parametrize(
    "error",
    [
        LLMInvalidRequestError("x"),
        LLMAuthError("x"),
        ModelConfigError("x"),
        LLMRefusalError("x"),
        StructuredOutputError("x"),
        OutputTruncatedError("x"),
        RateLimitedError("x", retry_after_seconds=12),
        LLMServiceError("x"),
        DeadlineExceededError("x"),
        BudgetExceededError("x", limit="max_model_calls", preserved=["Posting read"]),
    ],
    ids=lambda e: type(e).__name__,
)
def test_every_typed_error_has_a_code_a_status_and_a_friendly_message(error) -> None:
    assert friendly_message(error) == error.user_message
    assert error.user_message and error.user_message != "x"
    assert error.code != AppError.code and 400 <= error.http_status < 600
    assert isinstance(error.retryable, bool)


def test_error_codes_are_distinct_per_failure_kind() -> None:
    kinds = [
        LLMInvalidRequestError,
        LLMAuthError,
        ModelConfigError,
        LLMRefusalError,
        StructuredOutputError,
        OutputTruncatedError,
        RateLimitedError,
        LLMServiceError,
        DeadlineExceededError,
        BudgetExceededError,
    ]

    assert len({kind.code for kind in kinds}) == len(kinds)


def test_a_failed_structured_answer_is_logged_without_its_content(clock, caplog) -> None:
    provider = FakeProvider([completion(MALFORMED)], clock)

    with caplog.at_level(logging.DEBUG, logger="app"), pytest.raises(StructuredOutputError):
        ask(provider)

    lines = [r.getMessage() for r in caplog.records if "Structured output invalid" in r.message]
    assert len(lines) == 2
    for line in lines:
        assert "schema=TopicCheck" in line and "model=openai/gpt-4o-mini" in line
        assert "method=json_schema" in line and "ValidationError" in line
        assert f"answer_chars={len(MALFORMED)}" in line or "answer_chars=0" in line
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert all(" prompt=" in line for line in lines)  # the prompt's id@version, or "unknown"
    assert "CANDIDATE-SECRET-TEXT" not in everything  # the raw answer never reaches the log
    assert "Is this about jobs?" not in everything  # nor does the prompt


def test_retry_log_lines_name_the_error_type_only(clock, caplog) -> None:
    secret = "the provider echoed CANDIDATE-SECRET-TEXT"
    provider = FakeProvider([provider_error(500, message=secret), completion(GOOD)], clock)

    with caplog.at_level(logging.DEBUG, logger="app"):
        assert ask(provider) == EXPECTED

    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert "(status=500)" in everything and "attempt 1, retrying in 0.5s" in everything
    assert "CANDIDATE-SECRET-TEXT" not in everything


def test_the_log_line_names_the_prompt_by_id_and_version(clock, caplog) -> None:
    from app.agent.prompts import topic_guard_messages
    from app.prompts.provenance import last_render

    messages = topic_guard_messages("Is this about jobs?", "")
    rendered = last_render()
    provider = FakeProvider([completion(MALFORMED), completion(GOOD)], clock)

    with caplog.at_level(logging.DEBUG, logger="app"):
        assert invoke_structured(provider.chat_model(), TopicCheck, messages) == EXPECTED

    [line] = [r.getMessage() for r in caplog.records if "Structured output invalid" in r.message]
    assert rendered is not None
    assert f"prompt={rendered.prompt_id}@{rendered.version}" in line
    assert "Is this about jobs?" not in line
