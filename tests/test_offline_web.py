# What: tests for the offline web (app/offline/web.py): the company and salary search
#       answers, the demo job pages, the synthetic job ads behind "open the first one", the
#       demo seeding helper (app/offline/seed.py), and that the app's web seams use them.
# Why: in offline mode nothing may leave the machine, every result must say it is synthetic,
#      a page that is not a fixture must fail with a typed error instead of an invented page,
#      and demo data must never be loaded into an installation that talks to real providers.
# Used by: pytest.

import pytest
from sqlmodel import select

from app.config import Settings
from app.db import repo
from app.db.models import User
from app.identity import UserContext, use_user
from app.offline import OfflinePageUnavailableError, OfflineSeedRefusedError, web
from app.offline.seed import check_allowed, main, seed
from app.rag.ingest import count_chunks
from app.services import onboarding
from app.services.web_fetch import fetch_page_text
from app.tools import company as company_tool

ANDROID_AD = (
    "https://www.arbeitnow.com/jobs/companies/fixture-kranich-health-gmbh/"
    "fixture-senior-android-developer-900002"
)


def test_company_search_returns_labelled_pages_and_news() -> None:
    pages = web.search('"Kranich Health GmbH" company', 5)
    assert pages["data_origin"] == "fixture" and pages["results"]
    assert all(web.SAMPLE_LABEL in r["title"] for r in pages["results"])
    news = web.search('"Kranich Health GmbH" news', 5, topic="news")["results"]
    assert news and all(r["published_date"] for r in news)


def test_an_unknown_company_gets_no_results_not_invented_ones() -> None:
    assert web.search('"Real Corp AG" company', 5)["results"] == []


def test_salary_search_scales_with_level_and_place() -> None:
    junior = web.search("Junior AI Engineer salary Berlin", 5)["results"]
    senior = web.search("Senior AI Engineer salary Berlin", 5)["results"]
    assert junior and senior and all(web.SAMPLE_LABEL in r["title"] for r in junior + senior)
    assert junior[0]["content"] != senior[0]["content"]
    assert web.search("Underwater basket weaver salary", 5)["results"] == []


def test_demo_pages_and_sample_ads_are_served_and_nothing_else() -> None:
    for posting in web.demo_postings():
        assert posting["company"] in web.page_text(posting["url"])
    assert "Senior Android Developer" in web.page_text(ANDROID_AD)
    with pytest.raises(OfflinePageUnavailableError):
        web.page_text("https://example.com/jobs/1")


def test_the_app_seams_use_the_offline_web(offline_app) -> None:
    """With real-looking keys set, offline_app fails the test on any HTTP request."""
    assert "Kranich Health GmbH" in fetch_page_text(web.demo_postings()[0]["url"])
    with pytest.raises(OfflinePageUnavailableError):
        fetch_page_text("https://example.com/jobs/1")
    results = company_tool._tavily_search('"Kranich Health GmbH" company', 3)
    assert results["data_origin"] == "fixture" and len(results["results"]) == 3


# ---------------------------------------------------------------- demo seeding


def test_seeding_refuses_outside_offline_mode(tmp_path) -> None:
    with pytest.raises(OfflineSeedRefusedError):
        check_allowed(Settings(_env_file=None, RUNTIME_DIR=str(tmp_path)))
    check_allowed(Settings(_env_file=None, RUNTIME_DIR=str(tmp_path), JOBCOPILOT_OFFLINE=True))


def test_the_seed_command_refuses_outside_offline_mode(app_db, monkeypatch, capsys) -> None:
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    from tests.conftest import clear_app_caches

    clear_app_caches()
    assert main(["--email", "demo@example.com"]) == 1
    assert "offline mode" in capsys.readouterr().err


def test_seeding_creates_the_demo_account_once(offline_app) -> None:
    # offline_app already indexed the demo documents for the local owner; the first account
    # takes over that data (app/identity.py), so the documents are there without a re-index.
    first = seed("demo@example.com", "correct horse battery staple")
    assert first.user_created and len(first.jobs_created) == 3
    again = seed("demo@example.com")
    assert not again.user_created and again.jobs_created == [] and again.jobs_existing == 3
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == "demo@example.com")).one()
    with use_user(UserContext(id=user.id, namespace=user.namespace)):
        assert onboarding.knowledge_base_summary()[1] == len(onboarding.demo_file_names())
        assert count_chunks() > 0
        with repo.session_scope() as session:
            jobs = repo.list_jobs(session)
    assert len(jobs) == 3 and all(job.raw_text for job in jobs)  # analysis needs no download
