# What: shared pytest fixtures.
# Why: tests must never touch the real data in data/runtime/. Each test gets a fresh
#      in-memory or temporary database, and the whole test run uses a temporary runtime folder.
# Used by: every test module in tests/.

import os
import tempfile
from collections.abc import Iterator

# Set before any `app` module is imported, so even import-time setup (like the log file)
# goes to a throwaway folder instead of data/runtime/.
os.environ["RUNTIME_DIR"] = tempfile.mkdtemp(prefix="job-copilot-tests-")
# No network in unit tests: skip asking OpenRouter whether the (fake) key works,
# and never send traces to LangSmith, even if .env switches tracing on.
os.environ["STARTUP_KEY_CHECK"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"
# Importing deepeval (evals/judge.py does) would copy .env, with real keys, into os.environ.
os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"

import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, create_engine  # noqa: E402

from app.db.repo import init_db  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    """Offline runs never read the developer's .env, so they pass the same way on every
    machine and in CI. Only `pytest -m live` keeps it: live tests need the real keys."""
    import re

    from app.config import Settings, get_settings

    if not re.search(r"(?<!not )\blive\b", config.getoption("markexpr") or ""):
        Settings.model_config["env_file"] = None
        get_settings.cache_clear()


def clear_app_caches() -> None:
    """Forget cached settings, engine, memory store and vector store, so the next call
    opens them again from the current RUNTIME_DIR."""
    from app.agent.application_graph import get_application_graph

    # Close the checkpoint and memory-store connections before forgetting them (and every
    # checkpointer a test opened with `make_checkpointer`), so no SQLite handle leaks.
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

    # The Streamlit app caches per process too (e.g. the key check, `st.cache_data`), and
    # AppTest runs it inside this process: forget those as well, once Streamlit is loaded.
    import sys

    if "streamlit" in sys.modules:
        import streamlit as st

        st.cache_data.clear()
        st.cache_resource.clear()


@pytest.fixture
def session() -> Iterator[Session]:
    """A database session on an empty in-memory database with all tables created."""
    # StaticPool keeps one connection, so the in-memory database lives for the whole test.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    init_db(engine)
    with Session(engine, expire_on_commit=False) as s:
        yield s


def use_fake_keys(monkeypatch: pytest.MonkeyPatch, *, tavily: bool = False) -> None:
    """Fake provider keys for a test whose code checks that a key is configured. The test
    replaces the model and the search, so nothing is ever sent with them. Forgets the cached
    settings, so the keys apply even when a fixture already loaded them."""
    from app.config import get_settings

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    if tavily:
        monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    get_settings.cache_clear()


@pytest.fixture
def vectorstore(tmp_path):
    """An empty Chroma knowledge base in a temporary folder, using offline fake embeddings."""
    from app.rag.ingest import make_vectorstore
    from tests.fakes import KeywordEmbeddings

    return make_vectorstore(KeywordEmbeddings(), tmp_path / "chroma")


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    """Point the app's settings and database at a temporary folder for this test."""
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    clear_app_caches()
    init_db()
    yield tmp_path
    clear_app_caches()


@pytest.fixture
def fake_app(app_db, monkeypatch):
    """The app wired to offline fake graphs (scripted LLM, tiny search) in a temp folder:
    the application workflow and the mock interview, sharing one checkpoint file.

    Returns the GraphDeps, so a test can swap the LLM (e.g. to simulate an outage).
    """
    from app.agent.application_graph import build_application_graph, make_checkpointer
    from app.agent.interview_graph import build_interview_graph, default_interview_deps
    from app.memory import store
    from app.services import applications, interview, learning
    from tests.graph_fakes import fake_search, make_deps

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")  # the service checks a key exists
    clear_app_caches()
    deps = make_deps()
    deps.save_job = applications.save_analysis_to_job  # write results to the temp database
    deps.save_draft = applications.save_draft_version
    deps.list_style_rules = lambda: list(store.list_style_rules().values())  # the real Store
    deps.add_style_rule = store.add_style_rule
    graph = build_application_graph(deps, make_checkpointer(app_db / "checkpoints.db"))
    monkeypatch.setattr(applications, "get_graph", lambda: graph)

    interview_deps = default_interview_deps()  # real database and Store, fake LLM and search
    interview_deps.llm = deps.llm
    interview_deps.search = fake_search
    interview_graph = build_interview_graph(
        interview_deps, make_checkpointer(app_db / "checkpoints.db")
    )
    monkeypatch.setattr(interview, "get_graph", lambda: interview_graph)
    monkeypatch.setattr(learning, "get_model", lambda: deps.llm)
    return deps


@pytest.fixture
def copilot_app(app_db, monkeypatch):
    """The chat service wired to a scripted model. Call it with the script to get the LLM.

    Example: `llm = copilot_app([AIMessage("hi")])`.
    """
    from app.agent.application_graph import make_checkpointer
    from app.agent.copilot_graph import build_copilot_graph
    from app.services import copilot
    from tests.copilot_fakes import make_copilot_deps
    from tests.fakes import FakeToolLLM

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    clear_app_caches()

    def setup(script: list, on_topic: bool | Exception = True) -> FakeToolLLM:
        llm = FakeToolLLM(script, on_topic=on_topic)
        graph = build_copilot_graph(make_copilot_deps(llm), make_checkpointer(app_db / "chat.db"))
        monkeypatch.setattr(copilot, "get_graph", lambda: graph)
        return llm

    return setup


@pytest.fixture
def offline_app(app_db, monkeypatch):
    """The real app in offline mode (JOBCOPILOT_OFFLINE=true) on a temporary runtime folder:
    the offline model, embeddings and web (app/offline/), the demo persona's documents
    indexed, runs inline. Real-looking keys are set, and any HTTP request fails the test.

    Returns the runtime folder.
    """
    import httpx

    from app.services import onboarding

    def no_request(self, request):
        raise AssertionError(f"offline mode sent a request to {request.url.host}")

    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-looks-real-but-is-not")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-looks-real-but-is-not")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_request)
    clear_app_caches()
    init_db()
    onboarding.use_demo_persona()
    yield app_db
    clear_app_caches()
