# What: tests for the web search call path (Tavily, app/tools/company.py) under review
#       finding C: one retry owner, a deadline that covers attempts and waits, a timeout per
#       request taken from what is left, and typed errors, with "nothing found" kept apart
#       from "the search failed".
# Why: the search used to go through a client that sent its request with no timeout at all
#      (a hung provider blocked the action forever), never retried, turned every failure into
#      the same error and an empty result into a silent "no results".
# Used by: pytest. Offline: httpx's mock transport and a fake clock; no network, no sleeping.

import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.agent import budget
from app.config import get_settings
from app.tools import company
from app.tools.company import TAVILY_SEARCH_URL, search_news, web_search
from app.tools.salary import run_searches
from app.utils.errors import (
    ConfigError,
    ExternalServiceError,
    SearchAuthError,
    SearchRateLimitedError,
    SearchRequestError,
    friendly_message,
)
from tests.fakes import FakeClock

KEY = "tvly-test-key-0123456789"
HIT = {"title": "Lumen Health", "url": "https://lumen.example/about", "content": "We build AI."}


class FakeTavily:
    """Tavily's search endpoint on a mock transport. `script` works like FakeProvider's."""

    def __init__(self, script: list, clock: FakeClock, seconds_per_request: float = 0.0) -> None:
        self.script = list(script)
        self.clock = clock
        self.seconds_per_request = seconds_per_request
        self.requests: list[httpx.Request] = []
        self.timeouts: list[float] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        timeout = request.extensions["timeout"]["read"]
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.seconds_per_request > timeout:  # the client cuts a slow request off
            self.clock.advance(timeout)
            raise httpx.ReadTimeout("timed out", request=request)
        self.clock.advance(self.seconds_per_request)
        entry = self.script[min(len(self.requests), len(self.script)) - 1]
        if isinstance(entry, Exception):
            raise entry
        return entry

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))


def found(*results: dict) -> httpx.Response:
    return httpx.Response(200, json={"results": list(results)})


def failed(status: int, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json={"detail": {"error": "nope"}}, headers=headers or {})


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(company, "_clock", fake)
    monkeypatch.setattr(company, "_sleep", fake.sleep)
    monkeypatch.setenv("TAVILY_API_KEY", KEY)
    for name in (
        "SEARCH_DEADLINE_SECONDS",
        "SEARCH_ATTEMPT_TIMEOUT_SECONDS",
        "SEARCH_MAX_ATTEMPTS",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield fake
    get_settings.cache_clear()


def serve(monkeypatch, clock, script: list, seconds_per_request: float = 0.0) -> FakeTavily:
    tavily = FakeTavily(script, clock, seconds_per_request)
    monkeypatch.setattr(company, "_http_client", tavily.client)
    return tavily


# ---------------------------------------------------------------- the request


def test_a_search_sends_one_bounded_request(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [found(HIT)])

    results = web_search("Lumen Health company", 3, ["lumen.example"])

    assert [(r.title, r.url) for r in results] == [("Lumen Health", HIT["url"])]
    [request] = tavily.requests
    assert str(request.url) == TAVILY_SEARCH_URL and request.method == "POST"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "query": "Lumen Health company",
        "max_results": 3,
        "topic": "general",
        "include_domains": ["lumen.example"],
    }
    settings = get_settings()
    assert tavily.timeouts == [settings.search_attempt_timeout_seconds]  # never unbounded


def test_news_search_asks_for_the_past_year(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [found()])

    assert search_news("Lumen Health") == []

    body = json.loads(tavily.requests[0].content)
    assert (body["topic"], body["time_range"]) == ("news", "year")


def test_nothing_found_is_an_empty_list_not_an_error(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [found()])

    assert web_search("a company nobody wrote about") == []
    assert len(tavily.requests) == 1  # an empty answer is an answer: no retry


@pytest.mark.parametrize("missing", [None, SecretStr(""), SecretStr("  ")])
def test_a_missing_key_is_a_configuration_error_and_sends_nothing(
    monkeypatch, clock, missing
) -> None:
    tavily = serve(monkeypatch, clock, [found(HIT)])
    # Settings would fall back to the developer's .env, so remove the key on the object.
    monkeypatch.setattr(get_settings(), "tavily_api_key", missing)

    with pytest.raises(ConfigError) as caught:
        web_search("anything")

    assert tavily.requests == [] and "TAVILY_API_KEY" in caught.value.user_message


# ---------------------------------------------------------------- retries and the deadline


def test_a_transient_failure_is_retried_once(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(503), found(HIT)])

    assert len(web_search("Lumen Health")) == 1
    assert len(tavily.requests) == 2 and clock.sleeps == [0.5]


def test_retries_stop_at_the_attempt_bound(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(500)])

    with pytest.raises(ExternalServiceError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == get_settings().search_max_attempts == 2
    assert caught.value.retryable and "try again later" in caught.value.user_message
    assert not isinstance(caught.value, SearchRateLimitedError | SearchRequestError)


def test_each_request_gets_its_timeout_from_what_is_left(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(502)], seconds_per_request=8)
    monkeypatch.setenv("SEARCH_MAX_ATTEMPTS", "3")
    get_settings.cache_clear()

    with pytest.raises(ExternalServiceError):
        web_search("Lumen Health")  # 20 s for the whole search, at most 10 s per request

    # 10 (cap) → 8 s used + 0.5 s wait → 10 (11.5 left) → 8 + 1.0 → 2.5 left: cut off there.
    assert tavily.timeouts == pytest.approx([10, 10, 2.5])
    assert clock.now - 1000.0 == pytest.approx(get_settings().search_deadline_seconds)


def test_a_slow_provider_cannot_hold_the_search_longer_than_its_deadline(
    monkeypatch, clock
) -> None:
    tavily = serve(monkeypatch, clock, [found(HIT)], seconds_per_request=3600)

    with pytest.raises(ExternalServiceError) as caught:
        web_search("Lumen Health")

    assert tavily.timeouts == pytest.approx([10, 9.5])  # every request had a timeout
    assert clock.now - 1000.0 <= get_settings().search_deadline_seconds
    assert caught.value.code == "external_service_unavailable"


def test_no_connection_is_retried_then_reported_as_unreachable(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [httpx.ConnectError("no route")])

    with pytest.raises(ExternalServiceError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == 2
    assert "internet connection" in caught.value.user_message


def test_the_search_stays_inside_the_workflow_time_budget(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [found(HIT)])
    limits = budget.limits_for("company_research")
    short = type(limits)(**{**vars(limits), "max_seconds": 4.0})

    with budget.workflow_budget("company_research", limits=short, clock=clock):
        clock.advance(1)
        web_search("Lumen Health")

    assert tavily.timeouts == pytest.approx([3.0])


# ---------------------------------------------------------------- typed errors


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_is_not_retried(monkeypatch, clock, status) -> None:
    tavily = serve(monkeypatch, clock, [failed(status)])

    with pytest.raises(SearchAuthError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == 1 and clock.sleeps == []
    assert isinstance(caught.value, ConfigError) and not caught.value.retryable
    assert "TAVILY_API_KEY" in caught.value.user_message


@pytest.mark.parametrize("status", [400, 422])
def test_a_rejected_query_is_not_retried(monkeypatch, clock, status) -> None:
    tavily = serve(monkeypatch, clock, [failed(status)])

    with pytest.raises(SearchRequestError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == 1
    assert (caught.value.code, caught.value.retryable) == ("search_request_rejected", False)


def test_a_rate_limit_waits_as_asked_and_then_succeeds(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(429, {"retry-after": "4"}), found(HIT)])

    assert len(web_search("Lumen Health")) == 1
    assert clock.sleeps == [4.0] and len(tavily.requests) == 2


def test_a_rate_limit_longer_than_the_budget_fails_fast(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(429, {"retry-after": "120"})])

    with pytest.raises(SearchRateLimitedError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == 1 and clock.sleeps == []
    assert caught.value.retry_after_seconds == 120
    assert (caught.value.code, caught.value.http_status) == ("search_rate_limited", 429)


def test_a_used_up_plan_is_reported_as_such_without_retrying(monkeypatch, clock) -> None:
    tavily = serve(monkeypatch, clock, [failed(432)])

    with pytest.raises(SearchRateLimitedError) as caught:
        web_search("Lumen Health")

    assert len(tavily.requests) == 1
    assert "quota" in caught.value.user_message


def test_an_unreadable_answer_is_a_failure_not_an_empty_result(monkeypatch, clock) -> None:
    serve(monkeypatch, clock, [httpx.Response(200, text="<html>gateway</html>")])
    with pytest.raises(ExternalServiceError):
        web_search("Lumen Health")

    serve(monkeypatch, clock, [httpx.Response(200, json={"results": "none"})])
    with pytest.raises(ExternalServiceError):
        web_search("Lumen Health")


def test_errors_and_logs_never_contain_the_key(monkeypatch, clock, caplog) -> None:
    serve(monkeypatch, clock, [failed(500)])

    with caplog.at_level(logging.DEBUG, logger="app"), pytest.raises(ExternalServiceError) as e:
        web_search("Lumen Health")

    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "retrying in 0.5s" in text
    assert KEY not in text and KEY not in str(e.value) and KEY not in friendly_message(e.value)
    assert e.value.__cause__ is None  # the transport error (with its headers) isn't chained


# ---------------------------------------------------------------- callers


def test_salary_searches_survive_one_failed_search_but_not_a_rejected_key(
    monkeypatch, clock
) -> None:
    queries = [("role salary Berlin", None), ("role Gehalt Berlin", None)]
    serve(monkeypatch, clock, [failed(500), failed(500), found(HIT)])

    assert [r.url for r in run_searches(queries)] == [HIT["url"]]  # one failed, one worked

    tavily = serve(monkeypatch, clock, [failed(401)])
    with pytest.raises(SearchAuthError):
        run_searches(queries)
    assert len(tavily.requests) == 1  # a rejected key is not tried once per query
