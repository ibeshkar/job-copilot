# What: tests for the one place model objects are created (`build_chat_model` and
#       `build_embeddings` in app/agent/llm.py) and for offline mode at that seam.
# Why: the provider must be chosen in exactly one function, so the offline provider
#      (app/offline/) is plugged in there without touching a caller. Offline mode never
#      falls back to the paid provider, even with a key configured.
# Used by: pytest.

import re

import httpx
import pytest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.agent import budget
from app.agent import llm as llm_module
from app.agent.llm import (
    get_embeddings,
    get_llm,
    invoke_chat,
    invoke_structured,
)
from app.agent.prompts import topic_guard_messages
from app.agent.state import TopicCheck
from app.config import PROJECT_ROOT, Settings
from app.offline import OFFLINE_MODEL_ID, OfflineChatModel, OfflineEmbeddings
from app.utils.errors import ConfigError
from tests.fakes import FakeStructuredLLM

ASK = [HumanMessage("Is this about jobs?")]


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_model_objects_are_created_in_one_module_only() -> None:
    """Every other module asks `get_llm()` / `get_embeddings()`."""
    pattern = re.compile(r"\b(ChatOpenAI|OpenAIEmbeddings)\(")
    creators = [
        str(path.relative_to(PROJECT_ROOT))
        for path in (PROJECT_ROOT / "app").rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]

    assert creators == ["app/agent/llm.py"]
    source = (PROJECT_ROOT / "app/agent/llm.py").read_text(encoding="utf-8")
    assert len(pattern.findall(source)) == 2  # one chat model, one embedding model


def test_with_a_key_the_openrouter_client_is_built_without_sdk_retries() -> None:
    model = get_llm(settings(openrouter_api_key="test-key-not-real"), model="openai/gpt-4o")

    assert isinstance(model, ChatOpenAI)
    assert (model.model_name, model.max_retries) == ("openai/gpt-4o", 0)
    embeddings = get_embeddings(settings(openrouter_api_key="test-key-not-real"))
    assert isinstance(embeddings, OpenAIEmbeddings) and embeddings.request_timeout == 30


def test_without_a_key_and_not_offline_there_is_no_model(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)  # a library may have loaded .env
    monkeypatch.delenv("JOBCOPILOT_OFFLINE", raising=False)
    with pytest.raises(ConfigError):
        get_llm(settings())
    with pytest.raises(ConfigError):
        get_embeddings(settings())


def test_offline_mode_never_builds_the_paid_client_even_with_a_key(monkeypatch) -> None:
    """Offline mode answers with the local provider (app/offline/). With a key configured it
    still builds no provider client and sends no HTTP request."""

    def no_client(*args, **kwargs):
        raise AssertionError("offline mode built a paid provider client")

    def no_request(self, request):
        raise AssertionError(f"offline mode sent a request to {request.url.host}")

    monkeypatch.setattr(ChatOpenAI, "__init__", no_client)
    monkeypatch.setattr(OpenAIEmbeddings, "__init__", no_client)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_request)
    offline = settings(JOBCOPILOT_OFFLINE=True, openrouter_api_key="sk-or-v1-looks-real")

    model = get_llm(offline)
    embeddings = get_embeddings(offline)

    assert isinstance(model, OfflineChatModel) and isinstance(embeddings, OfflineEmbeddings)
    assert model.model_name == OFFLINE_MODEL_ID  # not a provider model id: a local stand-in
    with budget.open_meter() as meter:
        verdict = invoke_structured(
            model, TopicCheck, topic_guard_messages("How do I prepare for an interview?", "")
        )
        reply = invoke_chat(model.bind_tools([]), ASK)
    assert isinstance(verdict, TopicCheck) and reply.content
    assert meter.totals().calls == 2  # offline calls still count in the workflow budget
    assert len(embeddings.embed_query("python")) == len(embeddings.embed_documents(["sql"])[0])


def test_offline_mode_needs_no_key() -> None:
    assert get_llm(settings(JOBCOPILOT_OFFLINE=True)) is not None


def test_an_offline_provider_plugs_in_at_the_seam(monkeypatch) -> None:
    """What the later offline provider does: return its model from `_offline_chat_model`.
    Callers and `invoke_structured` need no change, and the budget still counts its calls."""
    verdict = TopicCheck(on_topic=True, reason="fixture")
    local_model = FakeStructuredLLM({TopicCheck: verdict})
    asked: dict = {}

    def offline_model(settings, *, model, temperature, max_tokens):
        asked.update(model=model, temperature=temperature, max_tokens=max_tokens)
        return local_model

    monkeypatch.setattr(llm_module, "_offline_chat_model", offline_model)
    offline = settings(JOBCOPILOT_OFFLINE=True, default_model="openai/gpt-4o-mini")

    model = get_llm(offline, temperature=0.0)
    with budget.open_meter() as meter:
        answer = invoke_structured(model, TopicCheck, ASK)

    assert model is local_model and answer == verdict
    assert asked == {
        "model": "openai/gpt-4o-mini",
        "temperature": 0.0,
        "max_tokens": offline.max_tokens,
    }
    assert meter.totals().calls == 1
