# What: tests that `applications.retry_analysis` never downloads the link of a card that came
#       from job discovery (`Job.listing_id` set), and still re-reads a link the user typed.
# Why: a discovered listing's link is written by a job portal; the user never typed it. The
#      server only downloads URLs the user supplied themselves (docs/SECURITY.md). Retry used
#      to start a run without saved steps from `row.url or row.raw_text`, which would have
#      fetched the portal's link. The fetch stub here fails the test the moment it is called.
# Used by: pytest.

import pytest

from app.agent.state import JobPostingExtraction
from app.db import repo
from app.services import applications
from app.utils.errors import InvalidInputError, LLMServiceError
from tests.graph_fakes import EXTRACTION, POSTING, make_llm

LISTING_URL = "https://jobs.portal.example/listing/4711?utm_source=alert"
TYPED_URL = "https://careers.lumen.example/jobs/junior-ai-engineer"


DOWNLOADS: list[str] = []  # every URL the fetch stub was asked for (must stay empty)


def _no_fetch(url: str) -> str:
    # The service turns any exception of a run into a failed result, so the call is recorded
    # as well: the tests assert on this list, not only on the result.
    DOWNLOADS.append(url)
    raise AssertionError(f"retry_analysis tried to download {url}")


@pytest.fixture(autouse=True)
def _no_downloads():
    DOWNLOADS.clear()
    yield
    assert DOWNLOADS == [], f"a discovered listing's link was downloaded: {DOWNLOADS}"


def _card(*, url: str | None, raw_text: str, listing_id: int | None) -> int:
    """A board card with no saved workflow state, as discovery (or the web API) creates it."""
    with repo.session_scope() as session:
        job = repo.create_job(session, title="AI Engineer", company="Acme", url=url)
        repo.update_job(session, job.id, raw_text=raw_text, listing_id=listing_id)
        return job.id


def _stage(job_id: int) -> str:
    return applications.get_workflow_view(job_id).stage


def test_retry_analyses_a_discovered_listing_from_its_stored_text_only(fake_app) -> None:
    fake_app.fetch_url = _no_fetch
    job_id = _card(url=LISTING_URL, raw_text=POSTING, listing_id=991)
    assert _stage(job_id) == "not_started"  # no saved step: retry starts from the card

    result = applications.retry_analysis(job_id)

    assert result.ok
    view = applications.get_workflow_view(job_id)
    assert view.stage == "fit_review"
    assert view.job.raw_text == POSTING.strip()
    assert view.job.source_url is None  # the run was given text, not a link
    # The extraction prompt got the stored text.
    prompts = [
        msgs[-1].content for name, msgs in fake_app.llm.calls if name == "JobPostingExtraction"
    ]
    assert len(prompts) == 1 and "Lumen Health" in prompts[0]


def test_retry_of_a_listing_without_text_stops_instead_of_using_the_link(fake_app) -> None:
    fake_app.fetch_url = _no_fetch
    job_id = _card(url=LISTING_URL, raw_text="", listing_id=992)

    result = applications.retry_analysis(job_id)

    assert not result.ok
    assert (result.message, result.code) == (
        applications.NO_POSTING_MESSAGE,
        InvalidInputError.code,
    )
    assert fake_app.llm.calls == []  # no model call either
    assert _stage(job_id) == "not_started"


def test_retry_after_an_early_failure_still_uses_the_listing_text(fake_app) -> None:
    """The first attempt broke before any step was saved; the retry starts from the card."""
    fake_app.fetch_url = _no_fetch
    job_id = _card(url=LISTING_URL, raw_text=POSTING, listing_id=993)

    def down(_messages):
        raise LLMServiceError("503")

    fake_app.llm = make_llm({JobPostingExtraction: down})
    assert not applications.start_analysis(job_id).ok
    fake_app.llm = make_llm({JobPostingExtraction: EXTRACTION})

    result = applications.retry_analysis(job_id)

    assert result.ok and _stage(job_id) == "fit_review"
    with repo.session_scope() as session:
        row = repo.get_job(session, job_id)
    assert (row.listing_id, row.raw_text) == (993, POSTING.strip())


def test_retry_still_reads_a_link_the_user_typed(fake_app) -> None:
    """The unchanged case: without `listing_id` the card's link is the user's own input."""
    fetched: list[str] = []

    def fetch(url: str) -> str:
        fetched.append(url)
        return POSTING

    fake_app.fetch_url = fetch
    job_id = _card(url=TYPED_URL, raw_text="", listing_id=None)

    result = applications.retry_analysis(job_id)

    assert result.ok and fetched == [TYPED_URL]
    assert applications.get_workflow_view(job_id).job.source_url == TYPED_URL
