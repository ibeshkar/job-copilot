# What: tests for LangSmith wiring, run metadata and the startup key check
#       (app/services/observability.py).
# Why: tracing must only switch on with a key, every run must carry `prompt_version` and
#      `action`, and a missing, rejected or unreachable key must each give a clear banner.
# Used by: pytest.

import os

import httpx
import langsmith
import pytest
from pydantic import SecretStr

from app.agent.prompts import PROMPT_VERSION, job_extraction_messages
from app.config import Settings, get_settings
from app.prompts import provenance, registry
from app.services import observability
from app.services.observability import check_llm_key, configure_tracing, run_metadata, track_run


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_tracing_needs_flag_and_key(monkeypatch) -> None:
    # Registered with monkeypatch, so the test restores them afterwards.
    for name in ("TRACING", "API_KEY", "PROJECT", "HIDE_INPUTS", "HIDE_OUTPUTS"):
        monkeypatch.setenv(f"LANGSMITH_{name}", "")

    assert configure_tracing(_settings(langsmith_tracing=True)) is False
    assert os.environ["LANGSMITH_TRACING"] == "false"

    on = _settings(
        langsmith_tracing=True,
        langsmith_api_key=SecretStr("lsv2-test"),
        langsmith_project="demo",
        langsmith_hide_inputs=True,
    )
    assert configure_tracing(on) is True
    assert os.environ["LANGSMITH_PROJECT"] == "demo"
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == "true"
    configure_tracing(_settings(langsmith_tracing=False))
    assert os.environ["LANGSMITH_TRACING"] == "false"


def test_runs_carry_prompt_version_and_action(app_db) -> None:
    """Inside track_run, LangSmith's tracing context holds our metadata and tag.

    LangChain copies this context onto every LangSmith trace started inside the block
    (graph runs, LLM calls, tools), so traces can be filtered by action or prompt version.
    """
    with track_run("draft", job_id=3):
        context = langsmith.get_tracing_context()
        run = provenance.current_run()

    assert context["metadata"] == {
        "prompt_version": PROMPT_VERSION,
        "prompt_versions": registry.prompt_versions(),
        "action": "draft",
        "app_run_id": run.run_id,
        "model": get_settings().default_model,
        "provider": get_settings().default_model.split("/")[0],
        "job_id": 3,
    }
    assert context["tags"] == ["draft"]
    assert not langsmith.get_tracing_context()["metadata"]  # cleared after the block
    assert provenance.current_run() is None


def test_prompt_version_is_the_release_label_with_a_content_fingerprint() -> None:
    label, _, fingerprint = PROMPT_VERSION.partition("+")

    assert label == registry.load_lock()["release"]
    assert fingerprint == registry.fingerprint()
    assert set(run_metadata("chat")["prompt_versions"]) == set(registry.prompt_ids())
    assert "app_run_id" not in run_metadata("chat")  # only inside track_run


def test_track_run_records_the_prompts_an_action_renders(app_db) -> None:
    with track_run("draft", job_id=3):
        job_extraction_messages("A posting")
        record = provenance.current_provenance()

    assert record.action == "draft"
    assert record.prompt_versions == {"job_extraction": registry.prompt_version("job_extraction")}
    assert record.prompt_release == PROMPT_VERSION
    assert (record.gateway, record.provider) == ("openrouter", record.model.split("/")[0])


def test_offline_mode_is_recorded_as_offline_not_as_a_provider(app_db, monkeypatch) -> None:
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    get_settings.cache_clear()

    with track_run("draft"):
        record = provenance.current_provenance()

    assert (record.model, record.provider, record.gateway) == (
        "offline/fixture",
        "offline",
        "offline",
    )


def _fake_get(status: int | None):
    def get(url, headers, timeout):
        if status is None:
            raise httpx.ConnectError("offline")
        assert url.endswith("/key") and headers["Authorization"].startswith("Bearer ")
        return httpx.Response(status, request=httpx.Request("GET", url))

    return get


@pytest.mark.parametrize(
    ("status", "ok", "words"),
    [(200, True, ""), (401, False, "rejected"), (None, False, "can't reach")],
)
def test_key_check(monkeypatch, status, ok, words) -> None:
    monkeypatch.setattr(observability.httpx, "get", _fake_get(status))
    settings = _settings(openrouter_api_key=SecretStr("sk-or-x"), startup_key_check=True)

    result = check_llm_key(settings)

    assert result.ok is ok
    assert words in result.message


def test_key_check_without_key_needs_no_network(monkeypatch) -> None:
    monkeypatch.setattr(observability.httpx, "get", _fake_get(None))

    result = check_llm_key(_settings(openrouter_api_key=None))

    assert not result.ok and "No OpenRouter API key" in result.message
