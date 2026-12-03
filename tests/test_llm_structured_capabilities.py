# What: tests for review finding E at the model boundary: the capability table
#       (app/agent/model_capabilities.py), the structured-output method it selects per model,
#       strict JSON-schema compatibility of every schema the app sends, and the explicit
#       handling of unknown models, unsupported capabilities, refusals and invalid answers.
#       The same cases run once per model id the app offers (OpenAI, Anthropic, Google).
# Why: "structured output" used to mean LangChain's default method for whatever model was
#      selected. Now the method is configured from verified capabilities, and a model the
#      table doesn't know is a configuration error, never a silent fallback.
# Used by: pytest. These are OFFLINE tests against a scripted provider: they prove what the
#          app sends and how it reacts, not how a real provider answers (docs/RELIABILITY.md
#          has the live smoke-test command, which was not run).

import ast
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from pydantic import BaseModel

from app.agent import budget, model_capabilities
from app.agent import llm as llm_module
from app.agent.llm import invoke_chat, invoke_structured
from app.agent.model_capabilities import (
    CAPABILITIES_SOURCE,
    CAPABILITIES_URL,
    CAPABILITIES_VERIFIED_ON,
    MODEL_CAPABILITIES,
    ModelCapability,
    capabilities_from_listing,
    capability_for,
    differences,
    require_tools,
    strict_schema_problems,
    structured_plan,
    unverified,
)
from app.agent.state import LLM_OUTPUT_SCHEMAS, TopicCheck
from app.config import CHAT_MODELS, MODEL_PRICING, PROJECT_ROOT, get_settings
from app.utils.errors import (
    LLMRefusalError,
    ModelConfigError,
    OutputTruncatedError,
    StructuredOutputError,
)
from tests.fakes import FakeClock, FakeProvider, FakeStructuredLLM, completion

ASK = [HumanMessage("Is this about jobs? Answer in JSON.")]
GOOD_DATA = {"on_topic": True, "reason": "about a job"}
GOOD = '{"on_topic": true, "reason": "about a job"}'
MALFORMED = '{"on_topic": "perhaps"}'
EXPECTED = TopicCheck(**GOOD_DATA)


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(llm_module, "_clock", fake)
    monkeypatch.setattr(llm_module, "_sleep", fake.sleep)
    get_settings.cache_clear()
    yield fake
    get_settings.cache_clear()


def use_capability(monkeypatch, capability: ModelCapability) -> None:
    monkeypatch.setitem(MODEL_CAPABILITIES, capability.model, capability)


# ---------------------------------------------------------------- the table


def test_the_table_covers_exactly_the_models_the_app_offers() -> None:
    assert set(MODEL_CAPABILITIES) == set(CHAT_MODELS)
    assert all(model in MODEL_PRICING for model in MODEL_CAPABILITIES)  # cost is known too
    assert {cap.provider for cap in MODEL_CAPABILITIES.values()} == {
        "openai",
        "anthropic",
        "google",
    }


def test_every_entry_says_when_and_where_it_was_verified() -> None:
    for cap in MODEL_CAPABILITIES.values():
        assert cap.verified and cap.verified_on == CAPABILITIES_VERIFIED_ON
        assert CAPABILITIES_URL in cap.source == CAPABILITIES_SOURCE
        # Strict JSON schema is only configured where the listing shows it is supported.
        assert cap.structured_method == "json_schema" and cap.strict
        assert cap.supports_structured_outputs and cap.supports_response_format


def test_a_listing_is_turned_into_the_conservative_method_per_model() -> None:
    listing = {
        "data": [
            {
                "id": "a/strict",
                "supported_parameters": [
                    "structured_outputs",
                    "response_format",
                    "tools",
                    "tool_choice",
                ],
            },
            {"id": "a/tools-only", "supported_parameters": ["tools", "tool_choice"]},
            {"id": "a/json-only", "supported_parameters": ["response_format"]},
        ]
    }

    found = capabilities_from_listing(
        listing, ["a/strict", "a/tools-only", "a/json-only", "a/gone"]
    )

    assert (found["a/strict"].structured_method, found["a/strict"].strict) == (
        "json_schema",
        True,
    )
    assert (found["a/tools-only"].structured_method, found["a/tools-only"].strict) == (
        "function_calling",
        False,
    )
    assert (found["a/json-only"].structured_method, found["a/json-only"].strict) == (
        "json_mode",
        False,
    )
    # Not listed = could not be verified: marked so, with the conservative method.
    assert not found["a/gone"].verified and found["a/gone"].source == "unverified"
    assert found["a/gone"].structured_method == "function_calling"


def test_differences_reports_a_table_that_went_stale() -> None:
    everything = ["structured_outputs", "response_format", "tools", "tool_choice"]
    current = {"data": [{"id": m, "supported_parameters": everything} for m in CHAT_MODELS]}
    assert differences(current) == []

    stale = {"data": [dict(entry) for entry in current["data"][1:]]}
    stale["data"][0]["supported_parameters"] = ["tools", "tool_choice"]
    lines = differences(stale)

    assert any("no longer listed" in line for line in lines)
    assert any(stale["data"][0]["id"] in line for line in lines)


# ---------------------------------------------------------------- strict schemas


@pytest.mark.parametrize("schema", LLM_OUTPUT_SCHEMAS, ids=lambda s: s.__name__)
def test_every_llm_output_schema_can_be_enforced_strictly(schema, clock) -> None:
    """No defaults, every field required, no free-form objects: the provider can enforce
    the whole schema. Checked on the JSON schema that really goes over the wire."""
    assert strict_schema_problems(schema) == []

    provider = FakeProvider([completion(None, refusal="stop here")], clock)
    with pytest.raises(LLMRefusalError):
        invoke_structured(provider.chat_model(), schema, ASK)
    wire = provider.requests[0][1]["response_format"]["json_schema"]
    assert wire["strict"] is True and wire["name"] == schema.__name__

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                yield node
            for value in node.values():
                yield from objects(value)
        elif isinstance(node, list):
            for item in node:
                yield from objects(item)

    found = list(objects(wire["schema"]))
    assert found
    for obj in found:
        assert obj.get("additionalProperties") is False
        assert set(obj.get("required", [])) == set(obj.get("properties", {}))


def test_every_structured_call_in_the_app_uses_a_listed_schema() -> None:
    """A new `invoke_structured(llm, NewSchema, …)` must add NewSchema to
    LLM_OUTPUT_SCHEMAS, so the strict-compatibility test above covers it."""
    listed = {schema.__name__ for schema in LLM_OUTPUT_SCHEMAS}
    used: dict[str, str] = {}
    for path in (PROJECT_ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "invoke_structured"
                and len(node.args) >= 2
            ):
                schema = node.args[1]
                assert isinstance(schema, ast.Name), f"{path}: schema must be named directly"
                used[schema.id] = str(Path(path).relative_to(PROJECT_ROOT))

    assert len(used) >= 15  # the scan really found the call sites
    assert set(used) <= listed, f"not in LLM_OUTPUT_SCHEMAS: {set(used) - listed}"
    assert listed <= set(used), f"listed but never used: {listed - set(used)}"


def test_strict_problems_are_named() -> None:
    class Loose(BaseModel):
        note: str = ""
        extras: dict[str, str]
        maybe: int | None = None

    problems = " | ".join(strict_schema_problems(Loose))

    assert "default" in problems and "not required" in problems and "free-form" in problems


def test_a_schema_that_cannot_be_strict_is_refused_before_any_request(clock) -> None:
    class Loose(BaseModel):
        note: str = ""

    provider = FakeProvider([completion('{"note": "x"}')], clock)

    with pytest.raises(ModelConfigError) as caught:
        invoke_structured(provider.chat_model(), Loose, ASK)

    assert provider.requests == []
    assert "no AI request was sent" in caught.value.user_message


# ---------------------------------------------------------------- unknown / unsupported


def test_an_unknown_model_is_a_configuration_error_not_a_fallback(clock) -> None:
    provider = FakeProvider([completion(GOOD)], clock)

    with pytest.raises(ModelConfigError) as caught:
        invoke_structured(provider.chat_model("acme/brand-new-model"), TopicCheck, ASK)

    assert provider.requests == []  # nothing was sent with a guessed method
    assert caught.value.code == "model_configuration_error" and not caught.value.retryable
    assert "acme/brand-new-model" in caught.value.user_message
    with pytest.raises(ModelConfigError):
        capability_for(None)


def test_a_method_the_model_does_not_support_is_a_configuration_error(monkeypatch, clock) -> None:
    broken = ModelCapability(
        model="openai/gpt-4o-mini",
        structured_method="json_schema",
        strict=True,
        supports_structured_outputs=False,  # …but the model can't do it
        supports_response_format=True,
        supports_tools=True,
        verified=True,
        verified_on=CAPABILITIES_VERIFIED_ON,
        source=CAPABILITIES_SOURCE,
    )
    use_capability(monkeypatch, broken)
    provider = FakeProvider([completion(GOOD)], clock)

    with pytest.raises(ModelConfigError):
        invoke_structured(provider.chat_model(), TopicCheck, ASK)
    with pytest.raises(ModelConfigError):
        structured_plan("openai/gpt-4o-mini")

    assert provider.requests == []


def test_tools_are_refused_for_a_model_without_tool_support(monkeypatch, clock) -> None:
    no_tools = ModelCapability(
        model="openai/gpt-4o-mini",
        structured_method="json_mode",
        strict=False,
        supports_structured_outputs=False,
        supports_response_format=True,
        supports_tools=False,
        verified=True,
        verified_on=CAPABILITIES_VERIFIED_ON,
        source=CAPABILITIES_SOURCE,
    )
    use_capability(monkeypatch, no_tools)

    @tool
    def lookup(query: str) -> str:
        """Look something up."""
        return query

    provider = FakeProvider([completion("hi")], clock)

    with pytest.raises(ModelConfigError):
        invoke_chat(provider.chat_model().bind_tools([lookup]), ASK)
    with pytest.raises(ModelConfigError):
        require_tools("openai/gpt-4o-mini")

    assert provider.requests == []
    # Without tools the same model may still chat.
    assert invoke_chat(provider.chat_model(), ASK).content == "hi"


def test_a_test_double_that_names_a_real_model_follows_the_table_too(monkeypatch) -> None:
    """Only objects that talk to no provider skip the table; naming a known model opts in."""
    seen: dict = {}

    class Double:
        model_name = "openai/gpt-4o-mini"

        def with_structured_output(self, schema, **options):
            seen.update(options)

            class _Runnable:
                def invoke(self, messages):
                    return {"raw": "ok", "parsed": EXPECTED, "parsing_error": None}

            return _Runnable()

    assert invoke_structured(Double(), TopicCheck, ASK) == EXPECTED
    assert (seen["method"], seen["strict"], seen["include_raw"]) == ("json_schema", True, True)
    assert 0 < seen["timeout"] <= get_settings().llm_attempt_timeout_seconds


# ---------------------------------------------------------------- never accept a bad answer


def test_plain_data_from_a_client_must_still_pass_the_schema() -> None:
    answers = iter([{"on_topic": "perhaps"}, GOOD_DATA])
    llm = FakeStructuredLLM({TopicCheck: lambda messages: next(answers)})

    assert invoke_structured(llm, TopicCheck, ASK) == EXPECTED  # validated, after a repair
    assert len(llm.calls) == 2


def test_an_empty_answer_is_a_failure_not_a_success() -> None:
    class Empty:
        calls = 0

        def with_structured_output(self, schema, include_raw=False):
            outer = self

            class _Runnable:
                def invoke(self, messages):
                    outer.calls += 1
                    return {"raw": "", "parsed": None, "parsing_error": None}

            return _Runnable()

    llm = Empty()
    with pytest.raises(StructuredOutputError):
        invoke_structured(llm, TopicCheck, ASK)
    assert llm.calls == 2


# ---------------------------------------------------------------- the same cases per model


@pytest.fixture(params=CHAT_MODELS)
def model(request) -> str:
    return request.param


def test_the_request_uses_the_configured_method(model, clock) -> None:
    provider = FakeProvider([completion(GOOD, model=model)], clock)

    assert invoke_structured(provider.chat_model(model), TopicCheck, ASK) == EXPECTED

    body = provider.requests[0][1]
    plan = structured_plan(model)
    assert body["model"] == model
    assert (plan.method, plan.strict) == ("json_schema", True)
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["name"] == "TopicCheck"
    assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    assert "tools" not in body


def test_a_malformed_answer_is_repaired_once(model, clock) -> None:
    provider = FakeProvider([completion(MALFORMED, model=model), completion(GOOD)], clock)

    with budget.open_meter() as meter:
        assert invoke_structured(provider.chat_model(model), TopicCheck, ASK) == EXPECTED

    stats = meter.snapshot()[model]  # counted under the model that was asked
    assert (stats.calls, stats.validation_failures, stats.repair_attempts) == (2, 1, 1)
    assert stats.cost_usd > 0 and len(stats.latencies_ms) == 2


def test_two_malformed_answers_end_in_a_typed_error(model, clock) -> None:
    provider = FakeProvider([completion(MALFORMED, model=model)], clock)

    with budget.open_meter() as meter, pytest.raises(StructuredOutputError):
        invoke_structured(provider.chat_model(model), TopicCheck, ASK)

    assert len(provider.requests) == 2
    assert meter.snapshot()[model].validation_failures == 2


def test_a_refusal_is_reported_as_a_refusal(model, clock) -> None:
    provider = FakeProvider([completion(None, refusal="I can't.", model=model)], clock)

    with budget.open_meter() as meter, pytest.raises(LLMRefusalError):
        invoke_structured(provider.chat_model(model), TopicCheck, ASK)

    assert len(provider.requests) == 1 and meter.snapshot()[model].refusals == 1


def test_a_cut_off_answer_is_reported_as_cut_off(model, clock) -> None:
    provider = FakeProvider([completion('{"on_to', finish_reason="length", model=model)], clock)

    with pytest.raises(OutputTruncatedError):
        invoke_structured(provider.chat_model(model), TopicCheck, ASK)

    assert len(provider.requests) == 1


# ---------------------------------------------------------------- the other two methods


def test_function_calling_is_used_for_a_model_that_could_not_be_verified(
    monkeypatch, model, clock
) -> None:
    use_capability(monkeypatch, unverified(model))
    provider = FakeProvider(
        [
            completion(tool_call=("TopicCheck", {"on_topic": "perhaps"}), model=model),
            completion(tool_call=("TopicCheck", GOOD_DATA), model=model),
        ],
        clock,
    )

    assert invoke_structured(provider.chat_model(model), TopicCheck, ASK) == EXPECTED

    body = provider.requests[0][1]
    assert not structured_plan(model).verified and not structured_plan(model).strict
    assert "response_format" not in body
    assert body["tools"][0]["function"]["name"] == "TopicCheck"
    assert body["tool_choice"]["function"]["name"] == "TopicCheck"
    assert len(provider.requests) == 2  # the invalid tool arguments were repaired, not accepted


def test_json_mode_validates_the_answer_in_python(monkeypatch, model, clock) -> None:
    json_only = ModelCapability(
        model=model,
        structured_method="json_mode",
        strict=True,  # ignored: JSON mode has no schema to enforce
        supports_structured_outputs=False,
        supports_response_format=True,
        supports_tools=False,
        verified=True,
        verified_on=CAPABILITIES_VERIFIED_ON,
        source=CAPABILITIES_SOURCE,
    )
    use_capability(monkeypatch, json_only)
    provider = FakeProvider([completion(MALFORMED, model=model), completion(GOOD)], clock)

    assert invoke_structured(provider.chat_model(model), TopicCheck, ASK) == EXPECTED

    body = provider.requests[0][1]
    assert body["response_format"] == {"type": "json_object"}
    assert not structured_plan(model).strict
    assert len(provider.requests) == 2


def test_the_reverification_command_sends_no_key_and_no_app_name() -> None:
    """`python -m app.agent.model_capabilities` reads a public listing: the request must not
    carry credentials or anything that identifies the installation."""
    source = Path(model_capabilities.__file__).read_text(encoding="utf-8")
    call = source.split("def main()")[1]

    assert "httpx.get(CAPABILITIES_URL, timeout=20)" in call
    assert "Authorization" not in call.replace("No Authorization header", "")
    assert "api_key" not in call and "User-Agent" not in call
