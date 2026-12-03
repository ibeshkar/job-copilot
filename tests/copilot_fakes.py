# What: a ready-made offline "world" for the copilot chat: helpers to script tool calls, a fake
#       research_company tool, a builder for CopilotDeps with the real tracker tools, and
#       `FakeWeb`, a tiny offline internet (pages, DNS, a log of every request) behind the
#       real, hardened download code.
# Why: the copilot graph, service and UI tests all need the same scripted conversations, e.g.
#      "research the company for my newest job and move it to Applied". The security tests
#      must prove that a blocked download made zero HTTP requests, so every request that
#      reaches the (mock) HTTP transport is recorded.
# Used by: tests/test_copilot_graph.py, tests/test_copilot_service.py, tests/test_ui_pages.py,
#          tests/test_copilot_url_fetch.py, tests/test_fetch_security.py.

import itertools
from collections.abc import Callable

import httpx
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool, tool

from app.agent.copilot_graph import CopilotDeps
from app.db import repo
from app.memory.store import Preferences, Profile
from app.services.web_fetch import fetch_page_text
from app.tools.job_posting import build_fetch_job_posting_tool
from app.tools.registry import ALL_TOOLS, APPROVAL_TOOLS
from app.tools.tracker import describe_update
from tests.fakes import FakeStructuredLLM, FakeToolLLM
from tests.graph_fakes import EXTRACTION, POSTING

PUBLIC_IP = "93.184.216.34"

_ids = itertools.count(1)
RESEARCH_RESULT = (
    "<untrusted_web_content>[1] Lumen Health builds AI for clinics.</untrusted_web_content>"
)


def calls(*pairs: tuple[str, dict]) -> AIMessage:
    """An AI message that asks for tools, e.g. calls(("get_applications", {}))."""
    return AIMessage(
        "",
        tool_calls=[{"name": n, "args": a, "id": f"call_{next(_ids)}"} for n, a in pairs],
    )


@tool("research_company", description="fake web research")
def fake_research_company(company: str, focus: str | None = None) -> str:
    return RESEARCH_RESULT


def make_copilot_deps(
    llm: FakeToolLLM, extra_tools: dict | None = None, profile: Profile | None = None
) -> CopilotDeps:
    tools = {**ALL_TOOLS, "research_company": fake_research_company, **(extra_tools or {})}
    profile = profile or Profile(name="Alex Novak", target_roles=["AI Engineer"])
    return CopilotDeps(
        llm=llm,
        tools=tools,
        approval_tools=APPROVAL_TOOLS,
        describe_action=lambda name, args: (
            describe_update(**args) if name == "update_tracker" else name
        ),
        get_profile=lambda: profile,
        get_preferences=Preferences,
        today=lambda: "2026-10-28",
    )


def posting_page(text: str = POSTING) -> str:
    """A job page as HTML, long enough to pass the job-text guard after extraction."""
    return f"<html><body><article><h1>Junior AI Engineer</h1><p>{text}</p></article></body></html>"


class FakeWeb:
    """An offline internet for download tests.

    `pages` maps a URL to HTML, to an `httpx.Response` factory, or to a function of the
    request. `dns` maps a host name to its IP addresses (or to a function, for answers that
    change between calls); unknown hosts resolve to one public address. Every request that
    reaches the HTTP transport is recorded: `requests` holds the URL as the server sees it
    (host from the Host header), `connections` the IP address it was sent to.
    """

    def __init__(self, pages: dict | None = None, dns: dict | None = None) -> None:
        self.pages = dict(pages or {})
        self.dns = dict(dns or {})
        self.requests: list[str] = []
        self.connections: list[str] = []
        self.sni: list[str | None] = []
        self.lookups: list[str] = []

    def resolve(self, host: str) -> list[str]:
        self.lookups.append(host)
        answer = self.dns.get(host, [PUBLIC_IP])
        return list(answer(host) if callable(answer) else answer)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = f"{request.url.scheme}://{request.headers['host']}{request.url.raw_path.decode()}"
        self.requests.append(url)
        self.connections.append(request.url.host)
        self.sni.append(request.extensions.get("sni_hostname"))
        page = self.pages.get(url)
        if page is None:
            return httpx.Response(404, text="not found")
        if callable(page):
            return page(request)
        return httpx.Response(200, html=page)

    def fetch(self, url: str, **kwargs) -> str:
        """`fetch_page_text` with this fake internet behind the real destination checks."""
        return fetch_page_text(
            url, transport=httpx.MockTransport(self.handler), resolver=self.resolve, **kwargs
        )


def fetch_tool(fetch: Callable[[str], str]) -> BaseTool:
    """The real fetch_job_posting tool with a fake downloader and a scripted extraction."""
    return build_fetch_job_posting_tool(
        fetch=fetch, llm=FakeStructuredLLM({type(EXTRACTION): EXTRACTION})
    )


ALL_ON = list(ALL_TOOLS)


def two_jobs() -> tuple[int, int]:
    """An older and a newer job on the board; returns (old_id, new_id)."""
    with repo.session_scope() as session:
        old = repo.create_job(session, title="Data Engineer", company="Northwind").id
        new = repo.create_job(session, title="Junior AI Engineer", company="Lumen Health").id
    return old, new


def research_and_move_script(new_id: int) -> list:
    """The Phase 6 "done when": look up the board, research the company, move the job."""
    return [
        calls(("get_applications", {})),
        calls(("research_company", {"company": "Lumen Health"})),
        calls(("update_tracker", {"job_id": new_id, "status": "applied"})),
        AIMessage("Lumen Health builds AI for clinics. I moved the job to Applied."),
    ]
