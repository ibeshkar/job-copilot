# What: the offline stand-in behind the copilot chat, the mock interview, the help bot,
#       company research, the salary estimate and style learning, run through the real
#       services and graphs in offline mode.
# Why: the web pages and the browser acceptance test depend on these behaviours. The chat's
#      intent rules (docs/OFFLINE.md) are a contract with them: a link in the message is read
#      with exactly that link, "move/mark … applied" reads the board and then asks for
#      approval, "my experience with X" searches the user's documents, "search … jobs" runs
#      the job search, and "open the first one" after a search asks before opening a link
#      that came from a tool result.
# Used by: pytest.

import pytest

from app.agent.state import CoverLetter, Drafts
from app.offline.web import demo_postings
from app.services import (
    applications,
    company,
    copilot,
    interview,
    learning,
    salary,
    workspace_views,
)
from app.services import help as help_service
from app.tools.registry import TOOL_REGISTRY

ALL_TOOLS = list(TOOL_REGISTRY)
KRANICH = demo_postings()[0]
assert KRANICH["company"] == "Kranich Health GmbH"


def _say(thread: str, text: str, toggles: list[str] = ALL_TOOLS) -> list[copilot.ChatEvent]:
    return list(copilot.send_message(thread, text, toggles))


def _calls(events: list[copilot.ChatEvent]) -> list[str]:
    return [e.tool for e in events if e.kind == "tool_call"]


def _answer(events: list[copilot.ChatEvent]) -> str:
    return "".join(e.text for e in events if e.kind == "token")


def _board_status(title_part: str) -> str:
    cards = workspace_views.list_cards()
    return next(c.status for c in cards if title_part in c.title)


@pytest.fixture
def board_job(offline_app) -> int:
    """The good-fit demo job on the board, analysed (title and location known)."""
    result = applications.add_job(KRANICH["url"])
    assert result.ok, result.message
    return result.job_id


# ---------------------------------------------------------------- copilot chat


def test_chat_answers_from_the_users_documents(offline_app) -> None:
    thread = copilot.new_thread_id()
    events = _say(thread, "What do you know about my experience with FastAPI?")
    assert _calls(events) == ["search_my_experience"]
    answer = _answer(events)
    assert "FastAPI" in answer and "[project_shipcast_readme.md]" in answer

    events = _say(thread, "Do I have experience with Kotlin?")
    assert _calls(events) == ["search_my_experience"]
    assert "found nothing" in _answer(events)  # never invents experience


def test_chat_reads_the_link_the_user_typed_without_asking(offline_app) -> None:
    thread = copilot.new_thread_id()
    events = _say(thread, f"Please read this posting: {KRANICH['url']}")
    assert _calls(events) == ["fetch_job_posting"]
    assert not copilot.pending_approval(thread)
    assert "Kranich Health GmbH" in _answer(events)


def test_chat_asks_before_opening_a_link_from_a_search_result(offline_app) -> None:
    thread = copilot.new_thread_id()
    events = _say(thread, "Search android jobs in Hamburg")
    assert _calls(events) == ["search_jobs"]
    assert "synthetic sample ads" in _answer(events)

    events = _say(thread, "Open the first one")
    assert [e.kind for e in events][-1] == "approval"
    (pending,) = copilot.pending_approval(thread)
    assert pending.kind == "url_fetch" and pending.url.startswith("https://www.arbeitnow.com/")
    assert pending.args["url_or_text"] == pending.url

    events = list(copilot.answer_approval(thread, True, [pending.id]))
    assert "Senior Android Developer" in _answer(events)


def test_chat_moves_a_card_only_after_approval(offline_app, board_job) -> None:
    thread = copilot.new_thread_id()
    events = _say(thread, "Mark the Kranich Health job as applied")
    assert _calls(events) == ["get_applications", "update_tracker"]
    (pending,) = copilot.pending_approval(thread)
    assert pending.kind == "tracker_update"
    assert pending.args == {"job_id": board_job, "status": "applied"}
    assert _board_status("AI Engineer") == "saved"  # nothing changed yet

    list(copilot.answer_approval(thread, True, [pending.id]))
    assert _board_status("AI Engineer") == "applied"


def test_chat_changes_nothing_when_the_user_declines(offline_app, board_job) -> None:
    thread = copilot.new_thread_id()
    _say(thread, "Move the Kranich job to rejected")
    (pending,) = copilot.pending_approval(thread)
    events = list(copilot.answer_approval(thread, False, [pending.id]))
    assert "haven't changed anything" in _answer(events)
    assert _board_status("AI Engineer") == "saved"


def test_chat_never_calls_a_tool_that_is_switched_off(offline_app) -> None:
    thread = copilot.new_thread_id()
    toggles = [name for name in ALL_TOOLS if name != "job_search"]
    events = _say(thread, "Find me python jobs in Berlin", toggles)
    assert _calls(events) == []
    assert "switched off" in _answer(events)


def test_chat_declines_an_off_topic_request(offline_app) -> None:
    events = _say(copilot.new_thread_id(), "What is the weather in Paris?")
    assert _calls(events) == [] and "job search" in _answer(events)


def test_chat_researches_a_company_from_labelled_samples(offline_app) -> None:
    events = _say(copilot.new_thread_id(), "Research the company Kranich Health GmbH")
    assert _calls(events) == ["research_company"]
    assert "synthetic sample" in _answer(events)


# ---------------------------------------------------------------- interview and help


def test_the_mock_interview_runs_to_its_summary(offline_app, board_job) -> None:
    assert interview.start(board_job).ok
    answers = [
        "I built DocuMind, a RAG chatbot over company policy documents with LangChain and "
        "ChromaDB. I split the documents into chunks, embedded them and measured answer "
        "quality with a small evaluation set. As a result it answered with sources.",
        "I don't know.",
    ]
    for turn in range(10):
        view = interview.get_view(board_job)
        if view.current is None:
            break
        assert view.current.question
        assert interview.answer(board_job, answers[turn % 2]).ok
    view = interview.get_view(board_job)
    assert view.current is None and view.summary is not None
    scores = [t.feedback.score for t in view.turns]
    assert scores[0] > scores[1]  # a concrete STAR answer beats "I don't know"


def test_help_answers_from_the_guide_or_says_it_cannot(offline_app) -> None:
    covered = help_service.ask("How do I add a job?")
    assert covered.ok and covered.covered_by_guide and covered.sections
    other = help_service.ask("What's the capital of France?")
    assert other.ok and not other.covered_by_guide


# ---------------------------------------------------------------- research, salary, learning


def test_company_research_and_salary_come_from_labelled_fixtures(offline_app, board_job) -> None:
    research, error = company.run_research(board_job)
    assert research is not None, error
    assert research.company == "Kranich Health GmbH" and "Python" in research.brief.tech_stack

    estimate, error = salary.run_estimate(board_job)
    assert estimate is not None and estimate.status == "ok", error
    assert estimate.low <= estimate.typical <= estimate.high
    sampled = [p for p in estimate.data_points if not p.from_posting]
    assert sampled and all("synthetic sample" in p.source_title for p in sampled)


def _drafts(paragraph: str) -> Drafts:
    letter = CoverLetter(
        recipient_company="Kranich Health GmbH",
        recipient_department=None,
        recipient_city_country=None,
        recipient_name=None,
        subject="Application: AI Engineer – Kranich Health GmbH",
        salutation="Dear Hiring Team,",
        body_paragraphs=[paragraph],
        closing="Kind regards,",
        sender_name="Alex Novak",
    )
    return Drafts(cv_bullets=["Built a RAG chatbot"], cover_letter=letter, used_claim_ids=[])


def test_style_learning_bans_a_word_the_user_deleted(offline_app, board_job) -> None:
    before = _drafts("I am truly passionate about building a RAG chatbot with LangChain.")
    after = _drafts("I built a RAG chatbot with LangChain.")
    learned = learning.learn_from_edit(board_job, before, after)
    assert any("passionate" in rule.rule.lower() for rule in learned)
    assert learning.learn_from_edit(board_job, after, after) == []  # no edit, nothing learned
