# What: GET /api/v1/search, the header's global search, through HTTP in offline mode.
# Why: the palette must find the user's applications, listings, companies, chats, saved
#      searches and CV files by name, ignore case and accents, put the best match first,
#      never return posting, message or note text, and never show another user's rows.

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session

from app.ats.models import CvDocument
from app.db import repo
from app.db.models import ChatThread, Job
from app.discovery.models import JobListing, SearchRecord
from app.services.search import fold, match_rank
from tests.test_gmail_acceptance import API, get, login, make_client, register

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
SECRET_NOTE = "Recruiter said the budget is flexible"
POSTING_TEXT = "You will build pipelines in Köln with Spark"


@pytest.fixture
def api(app_db, monkeypatch):
    with make_client(monkeypatch, JOBCOPILOT_OFFLINE="true") as client:
        yield client


def add_rows(user_id: int, prefix: str = "") -> None:
    """One of everything for `user_id`; `prefix` makes another user's rows tell apart."""
    with Session(repo.get_engine()) as session:
        session.add_all(
            [
                Job(
                    user_id=user_id,
                    title=f"{prefix}Data Engineer",
                    company=f"{prefix}Müller Analytics",
                    company_domain="mueller-analytics.example",
                    status="interview",
                    notes=SECRET_NOTE,
                    raw_text=POSTING_TEXT,
                    updated_at=NOW,
                ),
                Job(
                    user_id=user_id,
                    title=f"{prefix}Big Data Platform Lead",
                    company=f"{prefix}Nordlicht Robotics",
                    status="rejected",
                    updated_at=NOW - timedelta(days=2),
                ),
                JobListing(
                    user_id=user_id,
                    provider="manual",
                    provider_job_id=f"{prefix}m1",
                    source_kind="manual",
                    title=f"{prefix}Senior Data Engineer",
                    company=f"{prefix}Café Köln GmbH",
                    location="Köln",
                    description=POSTING_TEXT,
                ),
                ChatThread(
                    id=f"chat-{prefix.strip().lower() or 'a'}1",
                    user_id=user_id,
                    title=f"{prefix}Salary for the data role",
                ),
                SearchRecord(
                    user_id=user_id,
                    criteria_hash=f"{prefix}h1",
                    criteria_json='{"role": "Data Engineer", "locations": ["Berlin"]}',
                    total=12,
                    name=f"{prefix}Data in Berlin",
                    pinned=True,
                ),
                SearchRecord(  # not pinned: not a saved search
                    user_id=user_id,
                    criteria_hash=f"{prefix}h2",
                    criteria_json='{"role": "Data Analyst"}',
                    name=f"{prefix}Data analyst run",
                ),
                CvDocument(
                    user_id=user_id,
                    filename=f"{prefix}data-cv-2026.pdf",
                    file_type="pdf",
                    size_bytes=10,
                    sha256="x",
                    storage_name="x.pdf",
                    review_json="{}",
                ),
            ]
        )
        session.commit()


def groups(api, q: str, **params) -> dict[str, list[dict]]:
    query = "&".join(f"{key}={value}" for key, value in {"q": q, **params}.items())
    body = get(api, f"/search?{query}")
    return {group["type"]: group["results"] for group in body["groups"]}


def test_fold_and_rank_basics() -> None:
    assert fold("  Müller  STRASSE ") == "muller strasse"
    assert fold("Straße") == "strasse"
    assert match_rank("data engineer", "Data Engineer") == 0
    assert match_rank("data", "Data Engineer") == 1
    assert match_rank("data", "Big Data Engineer") == 2
    assert match_rank("ata", "Big Data Engineer") == 3
    assert match_rank("koln", "Café Köln GmbH") == 2
    assert match_rank("java", "Data Engineer") is None


def test_search_finds_every_type_grouped_with_the_page_to_open(api) -> None:
    user = register(api, "ada@example.com")
    add_rows(user)

    found = groups(api, "data")

    assert list(found) == ["job", "listing", "chat", "saved_search", "cv_document"]
    jobs = found["job"]
    # The title that starts with the query beats the one where it starts a later word.
    assert [job["label"] for job in jobs] == ["Data Engineer", "Big Data Platform Lead"]
    first = jobs[0]
    assert first["secondary"] == "Müller Analytics · Interview"
    assert first["href"] == f"/board/{first['id']}"
    assert (first["company"], first["company_domain"]) == (
        "Müller Analytics",
        "mueller-analytics.example",
    )
    assert jobs[1]["secondary"] == "Nordlicht Robotics · Closed"  # the web app's column name
    listing = found["listing"][0]
    assert listing["href"] == f"/jobs?view=saved&listing={listing['id']}"
    assert listing["secondary"] == "Café Köln GmbH · Köln"
    assert found["chat"][0]["href"] == "/chat?thread=chat-a1"
    assert [s["label"] for s in found["saved_search"]] == ["Data in Berlin"]  # pinned only
    assert found["saved_search"][0]["href"].startswith("/jobs?search=")
    assert found["saved_search"][0]["secondary"] == "Berlin · 12 results"
    cv = found["cv_document"][0]
    assert (cv["label"], cv["href"]) == ("data-cv-2026.pdf", f"/cv/{cv['id']}")


def test_search_ignores_case_and_accents(api) -> None:
    user = register(api, "ada@example.com")
    add_rows(user)

    for query in ("MULLER", "müller", "Muller anal"):
        companies = groups(api, query)["company"]
        assert [c["label"] for c in companies] == ["Müller Analytics"], query
        assert companies[0]["href"] == "/board?q=M%C3%BCller%20Analytics"
        assert companies[0]["secondary"] == "1 application"
    cafe = groups(api, "cafe koln")
    assert [c["label"] for c in cafe["company"]] == ["Café Köln GmbH"]
    assert cafe["company"][0]["secondary"] == "In job listings only"
    assert [listing["label"] for listing in cafe["listing"]] == ["Senior Data Engineer"]


def test_a_company_or_notes_match_ranks_below_a_title_match(api) -> None:
    user = register(api, "ada@example.com")
    add_rows(user)
    with Session(repo.get_engine()) as session:
        session.add(Job(user_id=user, title="Robotics Engineer", company="Acme"))
        session.commit()

    jobs = groups(api, "robotics")["job"]
    # "Robotics Engineer" (title) first, then the card at Nordlicht Robotics (company).
    assert [job["label"] for job in jobs] == ["Robotics Engineer", "Big Data Platform Lead"]
    # Notes are searched but never returned.
    notes = groups(api, "budget is flexible")["job"]
    assert [job["label"] for job in notes] == ["Data Engineer"]


def test_no_posting_message_or_note_text_is_returned(api) -> None:
    user = register(api, "ada@example.com")
    add_rows(user)

    body = api.get(f"{API}/search?q=data&limit=20").text
    assert SECRET_NOTE not in body
    assert "pipelines" not in body and "Spark" not in body
    # A word that only appears in a posting's or listing's text finds nothing.
    assert groups(api, "pipelines") == {}


def test_query_length_and_limit(api) -> None:
    user = register(api, "ada@example.com")
    add_rows(user)

    assert api.get(f"{API}/search?q=d").status_code == 422
    assert api.get(f"{API}/search?q=" + "x" * 101).status_code == 422
    assert groups(api, "%20%20") == {}  # two spaces pass the length check, then match nothing
    assert len(groups(api, "data", limit=1)["job"]) == 1
    assert api.get(f"{API}/search?q=data&limit=21").status_code == 422


def test_two_users_never_see_each_others_results(api) -> None:
    ada = register(api, "ada@example.com")
    add_rows(ada)
    bob = register(api, "bob@example.com")
    add_rows(bob, prefix="Bob ")

    bob_view = groups(api, "data", limit=20)
    labels = [r["label"] for results in bob_view.values() for r in results]
    assert labels and all(label.startswith("Bob ") or "bob" in label for label in labels)
    # Both have a "Müller Analytics"; Bob sees only his own.
    assert [c["label"] for c in groups(api, "muller analytics")["company"]] == [
        "Bob Müller Analytics"
    ]

    login(api, "ada@example.com")
    ada_view = groups(api, "data", limit=20)
    assert all(
        not r["label"].startswith("Bob ") and "bob" not in r["label"]
        for results in ada_view.values()
        for r in results
    )
    assert groups(api, "bob") == {}

    api.cookies.clear()
    assert api.get(f"{API}/search?q=data").status_code == 401
