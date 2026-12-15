# What: tests for the redesign's mockup fixture (app/offline/seed_mockup.py): it loads data
#       shaped like the six reference images through the app's own services, offline, and a
#       second run adds nothing.
# Why: every redesign phase compares its pages with the reference images on this data. The
#      comparison is only fair if the data has the mockups' structure (stage counts, an
#      interview date, review items, ~24 search results, a CV with its contact details in the
#      page header, saved chats with a salary and a company answer), and the seed must be
#      safe to run again on the same data folder.
# Used by: pytest.

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import SQLModel, func, select

from app.ats.models import CvDocument, CvRevision, CvSuggestion
from app.ats.service import get_review
from app.db import repo
from app.db.models import ApplicationEvent, ChatThread, Document, Job, User
from app.discovery.models import AlertImport, JobListing, SearchRecord
from app.gmail.models import GmailAccount, GmailEvidence, GmailReviewItem, aware
from app.identity import UserContext, use_user
from app.offline.seed_mockup import main, seed_mockup
from app.services import copilot

EMAIL = "mockup@example.com"
TABLES: list[type[SQLModel]] = [
    Job,
    ApplicationEvent,
    Document,
    ChatThread,
    GmailAccount,
    GmailEvidence,
    GmailReviewItem,
    JobListing,
    AlertImport,
    SearchRecord,
    CvDocument,
    CvRevision,
    CvSuggestion,
]


def _counts() -> dict[str, int]:
    with repo.session_scope() as session:
        return {
            table.__name__: session.exec(select(func.count()).select_from(table)).one()
            for table in TABLES
        }


def _user() -> UserContext:
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == EMAIL)).one()
    return UserContext(id=user.id, namespace=user.namespace)


def test_the_mockup_seed_refuses_outside_offline_mode(app_db, monkeypatch, capsys) -> None:
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    from tests.conftest import clear_app_caches

    clear_app_caches()
    assert main(["--email", EMAIL]) == 1
    assert "offline mode" in capsys.readouterr().err


@pytest.fixture
def seeded(offline_app):
    """The mockup fixture loaded once, and the report of a second run on the same data."""
    first = seed_mockup(EMAIL, "correct horse battery staple")
    before = _counts()
    second = seed_mockup(EMAIL)
    return first, second, before, _counts()


def test_a_second_run_creates_no_duplicates(seeded) -> None:
    first, second, before, after = seeded
    assert first.user_created and first.cards_created == 9 and len(first.chats_created) == 4
    assert not second.user_created
    assert second.cards_created == 0 and second.cards_existing == 9
    assert second.mailbox == "already imported"
    assert set(second.alerts.values()) == {"already imported"}
    assert second.search_existing and second.search_results == first.search_results
    assert second.cv_existing and second.cv_document_id == first.cv_document_id
    assert second.chats_created == [] and second.chats_existing == 4
    assert second.documents_added == {}
    assert after == before


def test_the_board_has_the_mockups_stages(seeded) -> None:
    with use_user(_user()), repo.session_scope() as session:
        jobs = repo.list_jobs(session)
    assert Counter(job.status for job in jobs) == {
        "saved": 2,
        "applied": 3,
        "interview": 2,
        "offer": 1,
        "rejected": 1,
    }
    interviews = [job for job in jobs if job.status == "interview"]
    assert sum(job.next_action_date is not None for job in interviews) == 1
    assert all(job.posting_json for job in jobs)  # location and work mode for the cards
    assert len({job.company for job in jobs}) == 9


def test_the_inbox_has_one_move_two_reviews_and_one_alert(seeded) -> None:
    first = seeded[0]
    assert first.mailbox == (
        "1 card(s) moved, 2 message(s) need your review, 1 job alert(s) sent to discovery"
    )
    with use_user(_user()), repo.session_scope() as session:
        moves = session.exec(
            select(ApplicationEvent).where(ApplicationEvent.source == "gmail")
        ).all()
        reviews = session.exec(
            select(GmailReviewItem).where(GmailReviewItem.status == "open")
        ).all()
        linkedin = session.exec(select(AlertImport).where(AlertImport.portal == "linkedin")).all()
    assert [(m.from_status, m.to_status) for m in moves] == [("applied", "interview")]
    assert len(reviews) == 2
    assert len(linkedin) == 1


def test_the_reference_search_finds_about_24_jobs_from_four_sources(seeded) -> None:
    assert seeded[0].search_results == 24
    with use_user(_user()), repo.session_scope() as session:
        listings = session.exec(select(JobListing)).all()
    assert {row.data_origin for row in listings} == {"fixture"}
    assert {row.provider for row in listings} == {"arbeitnow", "linkedin", "stepstone", "xing"}


def test_the_reference_search_is_checked_daily_with_some_jobs_new(seeded) -> None:
    """P9: the screenshots show a saved daily search whose newest jobs are New."""
    from app.discovery import daily
    from app.discovery.models import SearchRecord

    with use_user(_user()), repo.session_scope() as session:
        record = session.exec(select(SearchRecord).where(SearchRecord.pinned)).one()
        unseen = daily.unseen_count(session, record)
        assert record.daily_enabled and record.daily_time == "07:00"
        assert 0 < unseen < record.total
        assert [entry.new for entry in daily.run_log(record)] == [unseen]


def test_the_cv_has_its_contact_details_only_in_the_page_header(seeded) -> None:
    with use_user(_user()):
        review = get_review(seeded[0].cv_document_id)
    assert review.document.data_origin == "fixture"
    assert len(review.pages) == 2
    assert "header_footer_contact" in {finding.key for finding in review.findings}


def test_the_saved_chats_include_a_salary_estimate_and_company_research(seeded) -> None:
    with use_user(_user()):
        threads = copilot.list_threads()
        answers = {
            thread.title: " ".join(
                turn.text for turn in copilot.get_history(thread.id) if turn.role == "assistant"
            )
            for thread in threads
        }
    assert len(threads) == 4
    salary = next(text for title, text in answers.items() if title.startswith("What salary"))
    assert "Salary estimate" in salary and "Range" in salary
    company = answers["Tell me about Kranich Health GmbH"]
    assert "synthetic sample" in company and "kranich-health.example" in company


# A frozen clock like the visual tests' (09:00 UTC), on a day far from any real run.
FROZEN = datetime(2025, 3, 10, 9, 0, tzinfo=UTC)


def test_every_time_in_the_data_counts_from_the_frozen_clock(offline_app) -> None:
    """The Inbox order and every stamp follow `now`, not the hour the seed runs at: the
    fixture's own times, and the ones the app's services stamp while importing the data."""
    import app.db.models as models
    from app.gmail.updates import list_updates

    seed_mockup(EMAIL, "correct horse battery staple", now=FROZEN)

    with use_user(_user()):
        inbox = list_updates(limit=20).items
    day, yesterday = FROZEN.replace(hour=0), FROZEN.replace(hour=0) - timedelta(days=1)
    assert [(row.kind, row.date) for row in inbox] == [
        ("message", day.replace(hour=7, minute=24)),  # the interview invitation, "today 07:24"
        ("message", day.replace(hour=6, minute=47)),
        ("alert", FROZEN - timedelta(hours=4)),  # Stepstone, "4 hours ago"
        ("message", yesterday.replace(hour=15, minute=5)),
        ("alert", yesterday.replace(hour=7, minute=2)),  # LinkedIn, through the mailbox
        ("alert", FROZEN - timedelta(hours=26)),  # XING
    ]

    stamped = []  # what the services wrote while the seed ran
    with use_user(_user()), repo.session_scope() as session:
        account = session.exec(select(GmailAccount)).one()
        stamped += [account.connected_at, account.imported_at, account.fixture_anchor]
        stamped += [row.processed_at for row in session.exec(select(GmailEvidence)).all()]
        stamped += [row.created_at for row in session.exec(select(GmailReviewItem)).all()]
        stamped += [row.imported_at for row in session.exec(select(AlertImport)).all()]
        stamped += [
            row.created_at
            for row in session.exec(
                select(ApplicationEvent).where(ApplicationEvent.source == "gmail")
            ).all()
        ]
        stamped += [row.created_at for row in session.exec(select(CvDocument)).all()]
        stamped += [row.updated_at for row in session.exec(select(ChatThread)).all()]
        stamped += [session.exec(select(SearchRecord)).one().created_at]
    off_clock = [at for at in stamped if not FROZEN <= aware(at) < FROZEN + timedelta(minutes=10)]
    assert stamped and not off_clock, off_clock

    # The seeded daily run counts as today's: the next one is tomorrow at 07:00 Berlin, also
    # when the API recomputes it early in the morning of that day (it did at 07:00).
    from app.discovery import daily

    with use_user(_user()), repo.session_scope() as session:
        record = session.exec(select(SearchRecord)).one()
        zone = daily.user_timezone(session, record.user_id)
        assert record.last_scheduled_on == "2025-03-10"
        for hour in (0, 5, 6, 9, 22):  # UTC: 01:00, 06:00, 07:00, 10:00, 23:00 in Berlin
            planned = daily.next_run(record, zone, FROZEN.replace(hour=hour, minute=30))
            assert planned.astimezone(ZoneInfo(zone)).date() == date(2025, 3, 11), hour
        assert aware(record.next_run_at).astimezone(ZoneInfo(zone)).hour == 7

    # Afterwards the app has its real clock again.
    assert models.datetime is datetime
    assert abs(models.utc_now() - datetime.now(UTC)) < timedelta(seconds=5)
