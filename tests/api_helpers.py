# What: an offline "world" for the API tests: the FastAPI app on a temporary runtime folder,
#       wired to the scripted model of tests/graph_fakes.py, fake embeddings and the real
#       storage (database, memory store, Chroma, checkpoints on disk), plus helpers to sign
#       users in, upload documents and simulate a server restart.
# Why: the API tests exercise the real routers, services, graphs and persistence; only the
#      model, the embeddings and the web are replaced. Nothing here can reach the network:
#      every place that would build a real model client is replaced by one that fails.
# Used by: tests/test_api_*.py (import the `api` fixture from here).

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import clear_app_caches
from tests.fakes import FakeStructuredLLM, FakeToolLLM, KeywordEmbeddings
from tests.graph_fakes import POSTING, make_llm

HEADERS = {"X-Requested-With": "jobcopilot"}
PASSWORD = "correct horse battery"
API = "/api/v1"

PROFILE = {
    "name": "Alex Novak",
    "email": "alex.novak@example.com",
    "target_roles": ["Junior AI Engineer"],
    "seniority": "junior",
    "locations": ["Berlin"],
    "languages": ["English C1"],
}
# A synthetic CV and a project note: together they back "Python" and "Built a RAG chatbot",
# and say nothing about Kubernetes (the gap of the sample posting).
SYNTHETIC_CV = b"Alex Novak. Two years of Python and SQL in data teams. Berlin."
SYNTHETIC_PROJECT = b"DocuMind project: built a RAG chatbot with LangChain and ChromaDB."
CV_FILES = [
    ("files", ("synthetic_cv.md", SYNTHETIC_CV, "text/markdown")),
    ("files", ("documind_project.md", SYNTHETIC_PROJECT, "text/markdown")),
]


def _no_real_model(*_args, **_kwargs):
    raise AssertionError("A test tried to build a real model client")


@dataclass
class ApiWorld:
    """The running test API. `llm` is the scripted model every workflow uses; its `calls`
    list shows what was asked, so a test can prove that nothing was paid for twice."""

    runtime_dir: Path
    monkeypatch: pytest.MonkeyPatch
    llm: FakeStructuredLLM = field(default_factory=make_llm)
    chat_llm: FakeToolLLM = field(default_factory=lambda: FakeToolLLM([]))
    chat_tools: dict = field(default_factory=dict)  # extra or replaced copilot tools
    client: TestClient | None = None
    _context: TestClient | None = None

    # ------------------------------------------------------------ wiring

    def _wire_graphs(self) -> None:
        """Build the three graphs on fresh connections to the checkpoint files in the
        runtime folder (what a newly started server process does)."""
        from app.agent.application_graph import build_application_graph
        from app.agent.checkpoint import deny_foreign_threads, make_checkpointer
        from app.agent.copilot_graph import build_copilot_graph
        from app.agent.interview_graph import build_interview_graph, default_interview_deps
        from app.memory import store
        from app.memory.store import Fact
        from app.rag.ingest import count_chunks
        from app.rag.retriever import search_evidence
        from app.services import applications, copilot, interview
        from tests.copilot_fakes import make_copilot_deps
        from tests.graph_fakes import make_deps

        def draft_already_saved(job_id: int, drafts, is_user_edited: bool) -> bool:
            versions = applications.list_draft_versions(job_id)
            if not versions or versions[0].is_user_edited != is_user_edited:
                return False
            newest = versions[0].drafts
            return (newest.cv_bullets, newest.cover_letter) == (
                drafts.cv_bullets,
                drafts.cover_letter,
            )

        # The scripted model with the real storage of the signed-in user.
        deps = make_deps(llm=self.llm)
        deps.search = lambda query, k: search_evidence(query, k=k)
        deps.knowledge_base_size = count_chunks
        deps.get_profile = store.get_profile
        deps.get_preferences = store.get_preferences
        deps.save_job = applications.save_analysis_to_job
        deps.save_draft = applications.save_draft_version
        deps.draft_already_saved = draft_already_saved
        deps.list_facts = lambda: [fact.text for fact in store.list_facts().values()]
        deps.remember_fact = lambda text, job_id: store.add_fact(Fact(text=text, job_id=job_id))
        deps.list_style_rules = lambda: list(store.list_style_rules().values())
        deps.add_style_rule = store.add_style_rule
        self.deps = deps

        checkpoints = self.runtime_dir / "checkpoints.db"
        graph = build_application_graph(
            deps, make_checkpointer(checkpoints, thread_guard=deny_foreign_threads)
        )
        self.monkeypatch.setattr(applications, "get_graph", lambda: graph)

        interview_deps = default_interview_deps()
        interview_deps.llm = self.llm
        interview_deps.search = lambda query, k: search_evidence(query, k=k)
        interview_graph = build_interview_graph(
            interview_deps, make_checkpointer(checkpoints, thread_guard=deny_foreign_threads)
        )
        self.monkeypatch.setattr(interview, "get_graph", lambda: interview_graph)

        chat_graph = build_copilot_graph(
            make_copilot_deps(self.chat_llm, extra_tools=self.chat_tools),
            make_checkpointer(checkpoints, thread_guard=deny_foreign_threads),
        )
        self.monkeypatch.setattr(copilot, "get_graph", lambda: chat_graph)

    def start(self) -> TestClient:
        """Start the API (runs its startup) and return a client without a session."""
        from app.api.main import create_app

        clear_app_caches()
        self._wire_graphs()
        self._context = TestClient(create_app(), headers=HEADERS)
        self.client = self._context.__enter__()
        return self.client

    def stop(self) -> None:
        if self._context is not None:
            self._context.__exit__(None, None, None)
            self._context = None
        clear_app_caches()

    def restart(self) -> TestClient:
        """Stop the server and start a new one on the same runtime folder. The browser's
        session cookie survives, like a browser that stays open across a deployment."""
        cookies = dict(self.client.cookies) if self.client is not None else {}
        self.stop()
        client = self.start()
        for name, value in cookies.items():
            client.cookies.set(name, value)
        return client

    def use_chat_tools(self, tools: dict) -> None:
        """Replace copilot tools (e.g. the job-posting tool with an offline internet) and
        rebuild the graphs on the same data."""
        self.chat_tools = dict(tools)
        self._wire_graphs()

    def chat_script(self, *answers) -> None:
        """What the scripted chat model answers next, one entry per model call."""
        self.chat_llm.script = list(answers)

    # ------------------------------------------------------------ users

    def register(self, email: str, client: TestClient | None = None) -> dict:
        client = client or self.client
        response = client.post(f"{API}/auth/register", json={"email": email, "password": PASSWORD})
        assert response.status_code == 201, response.text
        return response.json()

    def second_user(self, email: str = "bob@example.com") -> TestClient:
        """Another signed-in browser on the same server."""
        other = TestClient(self.client.app, headers=HEADERS)
        self.register(email, other)
        return other

    def anonymous(self) -> TestClient:
        """A browser without a session."""
        return TestClient(self.client.app, headers=HEADERS)

    # ------------------------------------------------------------ common steps

    def set_up(self, client: TestClient | None = None) -> None:
        """Save a profile and upload the synthetic CV, so a job can be analysed."""
        client = client or self.client
        assert client.put(f"{API}/profile", json=PROFILE).status_code == 200
        run = client.post(f"{API}/documents", files=CV_FILES)
        assert run.status_code == 202, run.text
        assert run.json()["status"] == "succeeded", run.text

    def add_job(self, client: TestClient | None = None, text: str = POSTING) -> int:
        client = client or self.client
        response = client.post(f"{API}/jobs", json={"text": text})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def post_run(self, path: str, client: TestClient | None = None, **kwargs) -> dict:
        """POST an endpoint that starts a run; the run ran inline, so it is finished."""
        client = client or self.client
        response = client.post(f"{API}{path}", **kwargs)
        assert response.status_code == 202, response.text
        return response.json()

    def snapshot(self, job_id: int, client: TestClient | None = None) -> dict:
        client = client or self.client
        response = client.get(f"{API}/jobs/{job_id}/workflow")
        assert response.status_code == 200, response.text
        return response.json()

    def to_fit_review(self, client: TestClient | None = None) -> int:
        """A job analysed up to the fit review."""
        job_id = self.add_job(client)
        run = self.post_run(f"/jobs/{job_id}/workflow/start", client)
        assert run["status"] == "succeeded", run
        return job_id

    def to_claim_check(self, client: TestClient | None = None) -> int:
        job_id = self.to_fit_review(client)
        run = self.post_run(
            f"/jobs/{job_id}/workflow/fit-review", client, json={"action": "continue"}
        )
        assert run["status"] == "succeeded", run
        return job_id

    def to_draft_review(self, client: TestClient | None = None) -> int:
        job_id = self.to_claim_check(client)
        claims = self.snapshot(job_id, client)["claims"]
        decisions = [
            {"id": c["id"], "action": "approve" if c["supported"] else "reject"} for c in claims
        ]
        run = self.post_run(
            f"/jobs/{job_id}/workflow/claim-review", client, json={"decisions": decisions}
        )
        assert run["status"] == "succeeded", run
        return job_id

    def to_finished(self, client: TestClient | None = None) -> int:
        job_id = self.to_draft_review(client)
        revision = self.snapshot(job_id, client)["current_draft"]["revision_id"]
        run = self.post_run(
            f"/jobs/{job_id}/workflow/draft-review",
            client,
            json={"action": "accept", "revision_id": revision},
        )
        assert run["status"] == "succeeded", run
        return job_id


@pytest.fixture
def api(tmp_path, monkeypatch) -> Iterator[ApiWorld]:
    """The API with one signed-in user (the first account, which owns the local data).

    Registration stays open, so tests can add a second user with `api.second_user()`.
    """
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    # Fake keys: features are "configured", and a real key from .env can never be used.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")

    from app.rag import ingest
    from app.services import company, help, learning

    monkeypatch.setattr(ingest, "get_embeddings", lambda _settings: KeywordEmbeddings())
    world = ApiWorld(tmp_path, monkeypatch)
    monkeypatch.setattr(learning, "get_model", lambda: world.llm)
    for module in (company, help, learning):
        monkeypatch.setattr(module, "get_llm", _no_real_model)

    world.start()
    world.register("alice@example.com")
    try:
        yield world
    finally:
        world.stop()
