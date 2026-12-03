# What: the `fetch_job_posting` tool: reads a job posting from pasted text, or from a URL that
#       the user pasted or approved, and returns its key facts marked as untrusted content.
# Why: in the chat, users often paste a link and ask "is this for me?". The tool reuses the
#      same guards and extraction prompt as the application workflow. Two rules make it safe
#      against a posting or web page that tries to steer the model (docs/SECURITY.md):
#      1. The tool cannot choose what it downloads. It only fetches the one URL the copilot
#         graph's tool step authorised (`url_authorization.fetch_grant`): a URL from the
#         user's own latest message, or one the user approved on the approval card. Pasted
#         text is never fetched, whatever links it contains.
#      2. Everything derived from the posting (title, summary, warnings) goes back to the
#         model inside <untrusted_web_content>, so it is read as data.
# Used by: app/tools/registry.py (copilot chat), app/agent/copilot_graph.py (tool step).

from collections.abc import Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from app.agent.llm import get_llm, invoke_structured
from app.agent.prompts import TOOL_DESCRIPTIONS, job_extraction_messages, wrap
from app.agent.state import JobPostingExtraction
from app.guards.input_guard import check_job_text, looks_like_url
from app.guards.url_authorization import granted_url
from app.services.web_fetch import fetch_page_text
from app.utils.errors import GuardBlockedError

FETCH_TOOL_NAME = "fetch_job_posting"
NOT_A_POSTING = "This doesn't look like a job posting."
NOT_ON_BOARD_NOTE = (
    "Note: this job is not on the board yet. Add it on the Board page to run the full fit analysis."
)


class FetchJobPostingArgs(BaseModel):
    url_or_text: str = Field(description="A job ad URL (http/https) or the full posting text")


def posting_url(url_or_text: object) -> str | None:
    """The URL if the tool argument is a single link, None if it is pasted text.

    The copilot graph and the tool both use this one rule, so they can never disagree about
    whether a call needs the network. Text that merely *contains* links is text.
    """
    if not isinstance(url_or_text, str):
        return None
    raw = url_or_text.strip()
    return raw if looks_like_url(raw) else None


def read_job_posting(
    url_or_text: str,
    llm: BaseChatModel | None = None,
    fetch: Callable[[str], str] = fetch_page_text,
) -> str:
    """Download (only if the argument is a URL), check and extract a posting.

    Returns:
        The posting's facts inside <untrusted_web_content> tags, followed by a note from
        the app. Pasted text makes no network call.

    Raises:
        GuardBlockedError: unsafe or unauthorised URL, or text too short/long.
        FetchError: the page couldn't be read (the user should paste the text instead).
    """
    url = posting_url(url_or_text)
    text = fetch(url) if url is not None else url_or_text.strip()
    check = check_job_text(text)
    if not check.allowed:
        raise GuardBlockedError(check.reason, user_message=check.reason)

    job = invoke_structured(llm or get_llm(), JobPostingExtraction, job_extraction_messages(text))
    if not job.is_job_posting:
        return NOT_A_POSTING
    languages = ", ".join(str(lang) for lang in job.language_requirements) or "none stated"
    facts = [
        f"Title: {job.title}",
        f"Company: {job.company}",
        f"Location: {job.location or 'not stated'} ({job.remote_policy})",
        f"Seniority: {job.seniority}",
        f"Languages: {languages}",
        f"Visa sponsorship: {job.visa_sponsorship}",
        f"Salary: {job.salary_range or 'not stated'}",
        f"Summary: {job.summary}",
        *check.warnings,  # they quote phrases from the posting
    ]
    # Titles and the summary were written from the posting: data for the model, like the
    # posting itself. Only the note is the app speaking.
    return f"{wrap('untrusted_web_content', chr(10).join(facts))}\n{NOT_ON_BOARD_NOTE}"


def build_fetch_job_posting_tool(
    fetch: Callable[[str], str] = fetch_page_text, llm: BaseChatModel | None = None
) -> BaseTool:
    """The tool the model can call. `fetch` and `llm` are replaced in tests.

    Whatever `fetch` is, it only ever receives the URL the tool step granted
    (`granted_url` raises otherwise), so the model's argument alone never causes a download.
    """

    def authorised_fetch(url: str) -> str:
        return fetch(granted_url(url))

    @tool(
        FETCH_TOOL_NAME,
        description=TOOL_DESCRIPTIONS[FETCH_TOOL_NAME],
        args_schema=FetchJobPostingArgs,
    )
    def fetch_job_posting(url_or_text: str) -> str:
        return read_job_posting(url_or_text, llm=llm, fetch=authorised_fetch)

    return fetch_job_posting


fetch_job_posting = build_fetch_job_posting_tool()
