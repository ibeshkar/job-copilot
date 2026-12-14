# What: API-level tests of the ATS CV review (app/api/routers/ats.py, app/ats/service.py),
#       including the acceptance walk-through: upload a two-column CV, see the concrete issue,
#       accept the edits, approve, export, and read the measured result afterwards.
# Why: these are the promises the web screen relies on: the original revision is kept, edits
#      are decided one by one, only an approved revision is exported, another user's ids
#      answer 404, hostile uploads are refused, and nothing is added to a CV unless the user
#      confirmed it.

import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.ats.extract import MAX_FILE_BYTES, extract_bytes
from app.db import repo
from app.db.models import Job, User
from app.identity import UserContext, use_user
from app.memory import store

HEADERS = {"X-Requested-With": "jobcopilot"}
PASSWORD = "correct horse battery"
FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "ats"
API = "/api/v1/ats"
PDF = "application/pdf"
POSTING = (
    "Senior Android Engineer (m/w/d), Berlin or remote in Germany. You build our apps with "
    "Kotlin and Jetpack Compose, own data pipelines in Python and Kafka, and work with Git."
)


@pytest.fixture
def clients(app_db, monkeypatch):
    """Two signed-in browsers, Alice and Bob, on one API with a temporary database."""
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("RUNS_INLINE", "true")
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")
    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "true")
    from tests.conftest import clear_app_caches

    clear_app_caches()
    from app.api.main import create_app

    app = create_app()
    with TestClient(app, headers=HEADERS) as alice:
        bob = TestClient(app, headers=HEADERS)
        for browser, email in ((alice, "alice@example.com"), (bob, "bob@example.com")):
            created = browser.post(
                "/api/v1/auth/register", json={"email": email, "password": PASSWORD}
            )
            assert created.status_code == 201, created.text
        yield alice, bob


@pytest.fixture
def alice(clients) -> TestClient:
    return clients[0]


def context(email: str) -> UserContext:
    """The server-side identity of an account (to prepare or inspect its data in a test)."""
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == email)).one()
        return UserContext(id=user.id, namespace=user.namespace)


def upload(client: TestClient, name: str, data: bytes | None = None, mime: str = PDF):
    data = (FIXTURES / name).read_bytes() if data is None else data
    return client.post(f"{API}/documents", files={"file": (name, data, mime)})


def review(client: TestClient, name: str) -> dict:
    response = upload(client, name)
    assert response.status_code == 201, response.text
    return response.json()


def accept_all(client: TestClient, body: dict) -> dict:
    """Accept every suggested edit; returns the last decision."""
    decision = {}
    for suggestion in body["suggestions"]:
        answer = client.post(f"{API}/suggestions/{suggestion['id']}/accept")
        assert answer.status_code == 200, answer.text
        decision = answer.json()
    return decision


def cv_files(runtime: Path) -> list[Path]:
    return sorted(path for path in (runtime / "cv_files").rglob("*") if path.is_file())


def make_job(email: str, text: str = POSTING) -> int:
    with use_user(context(email)), repo.session_scope() as session:
        return repo.create_job(
            session, "Senior Android Engineer", "Example Mobile", raw_text=text
        ).id


# ---------------------------------------------------------------- acceptance walk-through


def test_acceptance_demo_two_column_cv_from_issue_to_measured_result(alice) -> None:
    # 1. Upload: the review shows what survived parsing and the concrete issue.
    body = review(alice, "two_column_header_table.pdf")
    document = body["document"]
    assert document["status"] == "ok" and document["data_origin"] == "upload"
    assert (document["findings_blocking"], document["suggestions_pending"]) == (1, 4)
    assert body["insufficient_text"] is None

    stored = [line["text"] for line in body["reading_order"]]
    shown = [line["text"] for line in body["intended_order"]]
    assert stored[4:8] == ["Skills", "Profile", "Skill", "Level"]  # the columns alternate
    assert shown.index("Languages") < shown.index("Profile")  # … on the page they do not
    assert body["reading_order"][5] == {
        **body["reading_order"][5],
        "index": 5, "page": 1, "region": "body", "column": 1, "intended_index": 25,
    }  # fmt: skip
    assert set(body["sections_intended"]["detected"]) >= {
        "contact", "experience", "education", "skills",
    }  # fmt: skip
    assert body["sections_intended"]["contact"]["emails"] == ["mira.solberg@example.com"]

    issue = next(f for f in body["findings"] if f["key"] == "reading_order")
    assert issue["severity"] == "blocks_parsing" and issue["kind"] == "parseability"
    assert issue["location"]["page"] == 1 and issue["location"]["line_start"] == 4
    assert issue["excerpt"] == "Skills / Profile / Skill / Level"
    assert "11 of 40 line pairs" in issue["evidence"]
    assert issue["impact"] and issue["fix"].startswith("Read the columns one after the other")
    assert body["measurements"]["column_switches"] == 11
    assert "score" not in body["measurements"] and "ATS score" in body["disclaimer"]

    cited = {s["source_id"] for check in body["rubric"]["checks"] for s in check["sources"]}
    assert "greenhouse" in cited
    assert all(source["accessed"] == "2026-12-01" for source in body["rubric"]["sources"])
    by_rubric = {check["id"] for check in body["rubric"]["checks"]}
    assert {finding["rubric_id"] for finding in body["findings"]} <= by_rubric

    # 2. Each edit shows original and proposed text side by side; accept them one by one.
    titles = [suggestion["title"] for suggestion in body["suggestions"]]
    assert titles == [
        "Read the columns one after the other",
        "Move contact details into the body",
        "Write the table as lines",
        "Rename the heading to 'Work Experience'",
    ]
    assert all(s["original_text"] != s["proposed_text"] for s in body["suggestions"])
    assert all(s["grounding"]["status"] == "grounded" for s in body["suggestions"])
    decision = accept_all(alice, body)
    head = decision["revision"]
    assert decision["suggestions_pending"] == 0 and head["number"] == 5 and head["is_head"]
    assert head["text"].splitlines()[:2] == [
        "Mira Solberg",
        "mira.solberg@example.com | +49 30 5550142 | Berlin, Germany | "
        "linkedin.com/in/mira-solberg-example",
    ]

    # 3. Only an approved revision is exported.
    refused = alice.post(f"{API}/revisions/{head['id']}/exports")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "revision_not_approved"
    approved = alice.post(f"{API}/revisions/{head['id']}/approve").json()
    assert approved["approved"] and approved["approved_at"]

    # 4. Export, and the measured result afterwards.
    exported = alice.post(f"{API}/revisions/{head['id']}/exports")
    assert exported.status_code == 201, exported.text
    report = exported.json()
    assert report["passed"] and report["not_applied"] == []
    assert report["created_at"].endswith("Z")  # UTC, like every other timestamp of the API
    assert [item["file_type"] for item in report["files"]] == ["docx", "pdf"]
    for item in report["files"]:
        check = item["verification"]
        assert check["passed"] and check["order_matches"]
        assert (check["lines_in_order"], check["lines_total"]) == (33, 33)
        assert (check["facts_found"], check["facts_total"]) == (36, 36)
        assert (check["blocking_before"], check["blocking_after"]) == (1, 0)
        delta = {row["key"]: (row["before"], row["after"]) for row in check["comparison"]}
        assert delta["column_switches"] == (11, 0) and delta["misfiled_lines"] == (20, 0)
        assert delta["contact_only_in_header_footer"] == (3, 0) and delta["tables"] == (1, 0)

        # The downloaded file is exactly the verified one, and reading it again agrees.
        download = alice.get(item["download_path"])
        assert download.status_code == 200
        assert hashlib.sha256(download.content).hexdigest() == item["sha256"]
        assert (
            f'filename="Mira_Solberg_CV.{item["file_type"]}"'
            in download.headers["content-disposition"]
        )
        assert download.headers["x-content-type-options"] == "nosniff"
        again = extract_bytes(item["file_type"], download.content)
        assert again.plain_text().startswith("Mira Solberg\nmira.solberg@example.com")
        assert max((page.columns for page in again.pages), default=1) == 1
    assert "36 of 36 approved facts found" in report["summary"]
    assert alice.get(f"{API}/revisions/{head['id']}/exports").json() == report

    # 5. The original revision is still exactly what was uploaded.
    original = alice.get(f"{API}/revisions/{document['original_revision_id']}").json()
    assert original["kind"] == "original" and original["number"] == 1
    assert original["text"] == body["original_revision"]["text"]
    assert original["text"].splitlines()[0] == "mira.solberg@example.com | +49 30 5550142"
    listed = alice.get(f"{API}/documents").json()
    assert listed[0]["approved_revision_id"] == head["id"] == listed[0]["head_revision_id"]


def test_a_clean_cv_gets_no_findings_and_can_be_exported_as_is(alice) -> None:
    body = review(alice, "clean_single_column.docx")

    assert body["findings"] == [] and body["suggestions"] == []
    assert body["sections_parser"]["missing_core"] == []
    assert set(body["sections_parser"]["detected"]) >= {
        "contact", "experience", "education", "skills",
    }  # fmt: skip
    assert [line["index"] for line in body["reading_order"]] == [
        line["index"] for line in body["intended_order"]
    ]
    revision = body["document"]["head_revision_id"]
    assert revision == body["document"]["original_revision_id"]
    assert alice.post(f"{API}/revisions/{revision}/approve").status_code == 200
    report = alice.post(f"{API}/revisions/{revision}/exports").json()
    assert report["passed"]
    assert all(f["verification"]["facts_found"] == 32 for f in report["files"])


def test_a_scanned_pdf_explains_how_to_provide_text(alice) -> None:
    body = review(alice, "scanned_image_only.pdf")

    assert body["document"]["status"] == "insufficient_text"
    explanation = body["insufficient_text"]
    assert "picture of a CV" in explanation["message"]
    assert explanation["text_chars"] == 0 and explanation["image_only_pages"] == [1]
    advice = " ".join(explanation["how_to_fix"])
    assert "Save as PDF" in advice and ".docx" in advice and "OCR" in advice
    assert [finding["key"] for finding in body["findings"]] == ["image_only"]
    assert body["reading_order"] == [] and body["suggestions"] == []
    assert body["original_revision"] is None and body["head_revision"] is None
    # Nothing to tailor, and there is no revision to approve or export.
    job_id = make_job("alice@example.com")
    tailoring = alice.post(
        f"{API}/documents/{body['document']['id']}/tailoring", json={"job_id": job_id}
    )
    assert tailoring.status_code == 409
    assert tailoring.json()["error"]["code"] == "insufficient_text"
    assert alice.get(f"{API}/documents/{body['document']['id']}/revisions").json() == []


# ---------------------------------------------------------------- deciding edits


def test_edits_are_decided_one_by_one_and_the_original_is_retained(alice) -> None:
    body = review(alice, "two_column_header_table.docx")
    document_id = body["document"]["id"]
    original_id = body["document"]["original_revision_id"]
    original = alice.get(f"{API}/revisions/{original_id}").json()
    ids = {suggestion["key"]: suggestion["id"] for suggestion in body["suggestions"]}

    # Rejecting a pending edit changes no content and writes no revision.
    rejected = alice.post(f"{API}/suggestions/{ids['heading:b23']}/reject").json()
    assert rejected["suggestion"]["status"] == "rejected" and not rejected["revision_created"]
    assert rejected["revision"]["id"] == original_id and rejected["suggestions_pending"] == 3

    # Accepting one edit writes revision 2 with only that change.
    accepted = alice.post(f"{API}/suggestions/{ids['contact_to_body']}/accept").json()
    second = accepted["revision"]
    assert accepted["revision_created"] and second["number"] == 2 and second["kind"] == "derived"
    assert second["parent_id"] == original_id and second["suggestion_id"] == ids["contact_to_body"]
    assert second["change_note"] == "Accepted: Move contact details into the body"
    assert second["text"].splitlines()[:2] == [
        "Mira Solberg",
        "mira.solberg@example.com | +49 30 5550142 | Berlin, Germany | "
        "linkedin.com/in/mira-solberg-example",
    ]
    assert "Where I've Worked" in second["text"]  # the rejected rename is not applied
    assert second["contact"]["emails"] == ["mira.solberg@example.com"]

    # Accepting the same edit again is a no-op.
    repeat = alice.post(f"{API}/suggestions/{ids['contact_to_body']}/accept").json()
    assert not repeat["revision_created"] and repeat["revision"]["id"] == second["id"]

    # An approval belongs to the reviewed revision; a later edit needs a new approval.
    assert alice.post(f"{API}/revisions/{second['id']}/approve").json()["approved"]
    third = alice.post(f"{API}/suggestions/{ids['table:2']}/accept").json()["revision"]
    assert third["number"] == 3 and not third["approved"] and third["is_head"]
    assert "Python: Advanced" in third["text"]
    assert alice.post(f"{API}/revisions/{third['id']}/exports").status_code == 409
    report = alice.post(f"{API}/revisions/{second['id']}/exports").json()
    assert report["revision_id"] == second["id"]
    assert report["not_applied"] == [
        "Read the columns one after the other",
        "Write the table as lines",
        "Rename the heading to 'Work Experience'",
    ]
    assert all(item["verification"]["missing_facts"] == [] for item in report["files"])

    # Withdrawing an accepted edit writes a new revision without it.
    withdrawn = alice.post(f"{API}/suggestions/{ids['contact_to_body']}/reject").json()
    fourth = withdrawn["revision"]
    assert withdrawn["revision_created"] and fourth["number"] == 4
    assert fourth["change_note"] == "Withdrawn: Move contact details into the body"
    assert fourth["text"].splitlines()[0].startswith("mira.solberg@example.com")
    assert "Python: Advanced" in fourth["text"]

    # Every revision is still there; the original is byte-for-byte what it was.
    revisions = alice.get(f"{API}/documents/{document_id}/revisions").json()
    assert [(r["number"], r["kind"], r["approved"], r["is_head"]) for r in revisions] == [
        (1, "original", False, False),
        (2, "derived", True, False),
        (3, "derived", False, False),
        (4, "derived", False, True),
    ]
    assert revisions[1]["exported"] == ["docx", "pdf"]
    kept = alice.get(f"{API}/revisions/{original_id}").json()
    assert not kept["is_head"] and original["is_head"]  # only "is the current one" changed
    assert {**kept, "is_head": True} == original
    statuses = {
        s["key"]: s["status"]
        for s in alice.get(f"{API}/documents/{document_id}/suggestions").json()
    }
    assert statuses == {
        "reading_order": "pending",
        "contact_to_body": "rejected",
        "table:2": "accepted",
        "heading:b23": "rejected",
    }


def test_own_wording_is_stored_only_if_it_invents_nothing(alice) -> None:
    body = review(alice, "clean_single_column.docx")
    document_id = body["document"]["id"]
    blocks = body["head_revision"]["content"]["blocks"]
    bullet = next(block for block in blocks if "42%" in block["text"])
    url = f"{API}/documents/{document_id}/suggestions"

    invented = alice.post(
        url,
        json={"block_id": bullet["id"], "text": "- Cut pipeline runtime by 70% with Snowflake."},
    )
    assert invented.status_code == 422
    error = invented.json()["error"]
    assert error["code"] == "invalid_input"
    assert "'70'" in error["fields"]["text"] and "'Snowflake'" in error["fields"]["text"]
    assert alice.get(url).json() == []  # nothing was stored

    honest = alice.post(
        url, json={"block_id": bullet["id"], "text": "- Cut nightly pipeline runtime by 42%."}
    )
    assert honest.status_code == 201
    suggestion = honest.json()
    assert suggestion["status"] == "pending" and suggestion["source"] == "user"
    assert suggestion["grounding"] == {"status": "grounded", "unsupported": [], "new_words": []}
    assert suggestion["original_text"] == bullet["text"]
    revision = alice.post(f"{API}/suggestions/{suggestion['id']}/accept").json()["revision"]
    assert "- Cut nightly pipeline runtime by 42%.\n" in revision["text"]
    assert "180 Airflow jobs" not in revision["text"]

    flagged = alice.post(
        url,
        json={"block_id": blocks[4]["id"], "text": "Data engineer building reliable pipelines."},
    ).json()
    assert flagged["grounding"]["status"] == "flagged"
    assert flagged["grounding"]["new_words"] == ["reliable"]

    assert alice.post(url, json={"block_id": "nope", "text": "Something"}).status_code == 404
    same = alice.post(url, json={"block_id": blocks[0]["id"], "text": blocks[0]["text"]})
    assert same.status_code == 422


# ---------------------------------------------------------------- tailoring to a job


def test_missing_job_skills_become_questions_and_enter_the_cv_only_after_a_yes(alice) -> None:
    body = review(alice, "clean_single_column.docx")
    document_id, head_id = body["document"]["id"], body["document"]["head_revision_id"]
    job_id = make_job("alice@example.com")
    me = context("alice@example.com")

    tailoring = alice.post(f"{API}/documents/{document_id}/tailoring", json={"job_id": job_id})
    assert tailoring.status_code == 200, tailoring.text
    result = tailoring.json()
    assert result["terms_found"] == [
        "Android", "Kotlin", "Jetpack Compose", "Python", "Kafka", "Git",
    ]  # fmt: skip
    assert result["in_cv"] == ["Python", "Kafka"] and result["confirmed_earlier"] == []
    questions = {q["term"]: q for q in result["questions"]}
    assert list(questions) == ["Android", "Kotlin", "Jetpack Compose", "Git"]
    assert all(q["status"] == "open" for q in questions.values())
    assert "Do you have experience with Kotlin?" in questions["Kotlin"]["question"]
    assert "not about whether your file can be parsed" in result["note"]
    # Asking adds nothing: no edit, no revision, no fact.
    assert alice.get(f"{API}/documents/{document_id}/suggestions").json() == []
    assert alice.get(f"{API}/documents").json()[0]["head_revision_id"] == head_id
    with use_user(me):
        assert store.list_facts() == {}

    # "No" leaves the CV alone.
    no = alice.post(
        f"{API}/tailoring-questions/{questions['Jetpack Compose']['id']}/answer",
        json={"has_experience": False},
    ).json()
    assert no["question"]["status"] == "denied" and no["suggestion"] is None
    assert not no["fact_saved"]

    # "Yes" saves a confirmed fact and offers an edit, which is still pending.
    yes = alice.post(
        f"{API}/tailoring-questions/{questions['Kotlin']['id']}/answer",
        json={"has_experience": True, "detail": "Two years of Kotlin services at Hafenwerk."},
    ).json()
    assert yes["question"]["status"] == "confirmed" and yes["fact_saved"]
    edit = yes["suggestion"]
    assert (edit["status"], edit["category"], edit["source"]) == (
        "pending",
        "tailoring",
        "user_confirmed",
    )
    assert edit["rubric_id"] == "job_keywords" and edit["grounding"]["status"] == "grounded"
    assert edit["proposed_text"].splitlines() == [
        "Python, SQL, Apache Airflow, Kafka, dbt, Terraform",
        "Kotlin",
    ]
    with use_user(me):
        facts = [fact.text for fact in store.list_facts().values()]
    assert facts == ["Has experience with Kotlin. Two years of Kotlin services at Hafenwerk."]
    assert "Kotlin" not in alice.get(f"{API}/revisions/{head_id}").json()["text"]

    accepted = alice.post(f"{API}/suggestions/{edit['id']}/accept").json()["revision"]
    lines = accepted["text"].splitlines()
    assert lines[lines.index("Kotlin") - 1].startswith("Python, SQL")
    assert "Jetpack Compose" not in accepted["text"] and "Android" not in accepted["text"]

    # Asking again creates no duplicates and now finds Kotlin in the CV.
    again = alice.post(f"{API}/documents/{document_id}/tailoring", json={"job_id": job_id}).json()
    assert "Kotlin" in again["in_cv"]
    assert [(q["term"], q["status"]) for q in again["questions"]] == [
        ("Android", "open"),
        ("Kotlin", "confirmed"),
        ("Jetpack Compose", "denied"),
        ("Git", "open"),
    ]

    # Changing the answer to "no" withdraws the edit and the fact.
    changed = alice.post(
        f"{API}/tailoring-questions/{questions['Kotlin']['id']}/answer",
        json={"has_experience": False},
    ).json()
    assert changed["question"]["status"] == "denied"
    review_now = alice.get(f"{API}/documents/{document_id}").json()
    assert "Kotlin" not in review_now["head_revision"]["text"]
    assert review_now["suggestions"][0]["status"] == "rejected"
    with use_user(me):
        assert store.list_facts() == {}


def test_a_skill_confirmed_earlier_is_offered_as_an_edit_not_added(alice) -> None:
    body = review(alice, "clean_single_column.docx")
    with use_user(context("alice@example.com")):
        store.add_fact(store.Fact(text="Has experience with Kotlin from a side project."))
    job_id = make_job("alice@example.com", "We need Kotlin and Python.")

    result = alice.post(
        f"{API}/documents/{body['document']['id']}/tailoring", json={"job_id": job_id}
    ).json()

    assert result["confirmed_earlier"] == ["Kotlin"] and result["questions"] == []
    suggestions = alice.get(f"{API}/documents/{body['document']['id']}/suggestions").json()
    assert [(s["key"], s["status"]) for s in suggestions] == [("skill:kotlin", "pending")]
    assert (
        "Kotlin"
        not in alice.get(f"{API}/documents/{body['document']['id']}").json()["head_revision"][
            "text"
        ]
    )


# ---------------------------------------------------------------- isolation


def test_another_users_ids_answer_404_everywhere(clients) -> None:
    alice, bob = clients
    body = review(alice, "two_column_header_table.pdf")
    document_id = body["document"]["id"]
    head = accept_all(alice, body)["revision"]["id"]
    suggestion_id = body["suggestions"][0]["id"]
    alice.post(f"{API}/revisions/{head}/approve")
    assert alice.post(f"{API}/revisions/{head}/exports").status_code == 201
    alice_job, bob_job = make_job("alice@example.com"), make_job("bob@example.com")
    question_id = alice.post(
        f"{API}/documents/{document_id}/tailoring", json={"job_id": alice_job}
    ).json()["questions"][0]["id"]
    bob_review = review(bob, "clean_single_column.docx")
    bob_revision = bob_review["document"]["head_revision_id"]

    wording = {"block_id": "b4", "text": "Mira Solberg"}
    attempts = [
        bob.get(f"{API}/documents/{document_id}"),
        bob.delete(f"{API}/documents/{document_id}"),
        bob.get(f"{API}/documents/{document_id}/revisions"),
        bob.get(f"{API}/documents/{document_id}/suggestions"),
        bob.post(f"{API}/documents/{document_id}/suggestions", json=wording),
        bob.post(f"{API}/documents/{document_id}/tailoring", json={"job_id": bob_job}),
        bob.post(f"{API}/suggestions/{suggestion_id}/accept"),
        bob.post(f"{API}/suggestions/{suggestion_id}/reject"),
        bob.post(f"{API}/tailoring-questions/{question_id}/answer", json={"has_experience": True}),
        bob.get(f"{API}/revisions/{head}"),
        bob.post(f"{API}/revisions/{head}/approve"),
        bob.post(f"{API}/revisions/{head}/exports"),
        bob.get(f"{API}/revisions/{head}/exports"),
        bob.get(f"{API}/revisions/{head}/exports/pdf"),
        bob.get(f"{API}/revisions/{head}/exports/docx"),
        bob.post(f"{API}/revisions/{head}/link", json={"job_id": bob_job}),
        # Bob's own CV may not be compared with or linked to Alice's job either.
        bob.post(f"{API}/revisions/{bob_revision}/link", json={"job_id": alice_job}),
        bob.post(
            f"{API}/documents/{bob_review['document']['id']}/tailoring", json={"job_id": alice_job}
        ),
        bob.get(f"{API}/jobs/{alice_job}/link"),
        bob.delete(f"{API}/jobs/{alice_job}/link"),
    ]
    assert [response.status_code for response in attempts] == [404] * len(attempts)
    assert {response.json()["error"]["code"] for response in attempts} == {"not_found"}
    assert all("Mira" not in response.text for response in attempts)

    # Each user lists only their own review; Alice's is untouched.
    assert [d["id"] for d in bob.get(f"{API}/documents").json()] == [bob_review["document"]["id"]]
    assert [d["id"] for d in alice.get(f"{API}/documents").json()] == [document_id]
    mine = alice.get(f"{API}/documents/{document_id}").json()
    assert mine["head_revision"]["id"] == head and mine["head_revision"]["approved"]
    assert all(s["status"] == "accepted" for s in mine["suggestions"])
    assert alice.get(f"{API}/revisions/{head}/exports/pdf").status_code == 200
    with use_user(context("bob@example.com")), repo.session_scope() as session:
        assert repo.get_job(session, bob_job).cv_revision_id is None
    with use_user(context("alice@example.com")):
        assert store.list_facts() == {}


def test_requests_need_a_session_and_the_csrf_header(alice) -> None:
    anonymous = TestClient(alice.app, headers=HEADERS)
    assert anonymous.get(f"{API}/documents").status_code == 401
    assert anonymous.get(f"{API}/rubric").status_code == 401
    assert upload(anonymous, "clean_single_column.pdf").status_code == 401

    no_header = alice.post(
        f"{API}/documents",
        files={"file": ("cv.pdf", (FIXTURES / "clean_single_column.pdf").read_bytes(), PDF)},
        headers={"X-Requested-With": ""},
    )
    assert no_header.status_code == 403 and no_header.json()["error"]["code"] == "csrf_rejected"
    assert alice.get(f"{API}/documents").json() == []


# ---------------------------------------------------------------- upload validation


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_bad_uploads_are_refused_and_leave_nothing_behind(alice, app_db) -> None:
    pdf = (FIXTURES / "clean_single_column.pdf").read_bytes()
    docx = (FIXTURES / "clean_single_column.docx").read_bytes()
    bomb = _zip({"word/document.xml": b"<w/>", "word/x.bin": b"\0" * (70 * 1024 * 1024)})
    cases = [
        ("cv.pdf", docx, "isn't really a PDF"),  # type sniffing: a renamed Word file
        ("cv.docx", pdf, "isn't really a DOCX"),
        ("cv.pdf", b"<html><script>alert(1)</script></html>", "isn't really a PDF"),
        ("cv.pdf", b"", "empty"),
        ("cv.txt", b"plain text", "PDF or Word"),
        ("cv.pdf.exe", pdf, "PDF or Word"),
        ("cv.pdf", b"%PDF-1.7 broken", "couldn't read that file"),
        ("cv.docx", bomb, "unusually large inside"),  # a zip bomb
        ("cv.docx", _zip({"a.txt": b"x"}), "isn't a Word document"),
        ("cv.pdf", b"%PDF" + b"0" * (MAX_FILE_BYTES - 3), "larger than 5 MB"),  # one byte over
    ]
    for name, data, message in cases:
        response = upload(alice, name, data)
        assert response.status_code == 422, (name, response.text[:200])
        error = response.json()["error"]
        assert error["code"] == "document_rejected" and message in error["message"], name
        assert not error["retryable"]

    # Far over the limit: refused before the body is parsed.
    huge = upload(alice, "cv.pdf", b"%PDF" + b"0" * (7 * 1024 * 1024))
    assert huge.status_code == 413
    assert huge.json()["error"] == {
        "code": "payload_too_large",
        "message": "That file is larger than 5 MB. Please upload a smaller PDF or DOCX.",
        "retryable": False,
    }
    missing = alice.post(f"{API}/documents", files={"other": ("cv.pdf", pdf, PDF)})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "invalid_input"

    assert alice.get(f"{API}/documents").json() == []
    assert cv_files(app_db) == []


def test_an_oversized_upload_without_a_declared_length_is_cut_off(alice) -> None:
    """A chunked body has no Content-Length: the server counts the bytes as they arrive."""
    boundary = "x-test-boundary"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="cv.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n%PDF"
    ).encode()
    sent = []

    def body():
        yield head
        for _ in range(12):  # 12 MB if nobody stops it
            sent.append(1)
            yield b"0" * (1024 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    response = alice.post(
        f"{API}/documents",
        content=body(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert alice.get(f"{API}/documents").json() == []


def test_the_number_of_stored_reviews_is_limited(alice, app_db, monkeypatch) -> None:
    from app.ats import service

    monkeypatch.setattr(service, "MAX_DOCUMENTS_PER_USER", 1)
    review(alice, "clean_single_column.pdf")

    refused = upload(alice, "clean_single_column.docx")

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "review_limit_reached"
    assert len(cv_files(app_db)) == 1  # the refused upload left no file behind


@pytest.mark.parametrize(
    ("hostile", "shown"),
    [
        ("../../../etc/passwd.pdf", "passwd.pdf"),
        ("..\\..\\windows\\system32\\evil.pdf", "evil.pdf"),
        ("/absolute/path/cv.pdf", "cv.pdf"),
        ("cv\x00\r\n.pdf", "cv.pdf"),
        (".hidden.pdf", "hidden.pdf"),
        ("<img src=x onerror=alert(1)>.pdf", "<img src=x onerror=alert(1)>.pdf"),
        ("a" * 300 + ".pdf", "a" * 116 + ".pdf"),
    ],
)
def test_hostile_file_names_never_reach_the_file_system(alice, app_db, hostile, shown) -> None:
    from app.ats.service import clean_filename

    assert clean_filename(hostile) == shown

    response = alice.post(
        f"{API}/documents",
        files={
            "file": ("placeholder.pdf", (FIXTURES / "clean_single_column.pdf").read_bytes(), PDF)
        },
    )
    assert response.status_code == 201
    from app.ats import service

    with use_user(context("alice@example.com")):
        stored = service.create_review(hostile, (FIXTURES / "clean_single_column.pdf").read_bytes())
    assert stored.document.filename == shown  # display text only; the client renders it as text

    files = cv_files(app_db)
    namespace_dir = app_db / "cv_files" / context("alice@example.com").namespace
    assert len(files) == 2 and all(path.parent == namespace_dir for path in files)
    assert all(len(path.stem) == 32 and path.suffix == ".pdf" for path in files)  # random ids
    assert all(oct(path.stat().st_mode)[-3:] == "600" for path in files)
    assert not (app_db / "etc").exists() and not list(app_db.glob("*.pdf"))


def test_the_multipart_file_name_is_cleaned_too(alice) -> None:
    data = (FIXTURES / "clean_single_column.pdf").read_bytes()
    response = alice.post(
        f"{API}/documents", files={"file": ("../../secret/My CV (final).pdf", data, PDF)}
    )
    assert response.status_code == 201
    assert response.json()["document"]["filename"] == "My CV (final).pdf"


# ---------------------------------------------------------------- board link and deletion


def test_a_revision_can_be_linked_to_a_board_card_and_deleting_the_cv_unlinks_it(
    alice, app_db
) -> None:
    body = review(alice, "two_column_header_table.docx")
    revision = accept_all(alice, body)["revision"]["id"]
    job_id = make_job("alice@example.com")
    me = context("alice@example.com")

    # Edits nobody approved can't be attached to a card; the card stays unlinked.
    refused = alice.post(f"{API}/revisions/{revision}/link", json={"job_id": job_id})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "revision_not_approved"
    assert alice.get(f"{API}/jobs/{job_id}/link").json()["cv_revision_id"] is None

    alice.post(f"{API}/revisions/{revision}/approve")
    linked = alice.post(f"{API}/revisions/{revision}/link", json={"job_id": job_id})
    assert linked.status_code == 200
    assert linked.json() == {
        "job_id": job_id,
        "job_title": "Senior Android Engineer",
        "job_company": "Example Mobile",
        "cv_revision_id": revision,
        "document_id": body["document"]["id"],
        "revision_approved": True,
    }
    with use_user(me), repo.session_scope() as session:
        assert repo.get_job(session, job_id).cv_revision_id == revision
    assert alice.get(f"{API}/revisions/{revision}").json()["linked_job_ids"] == [job_id]
    assert alice.get(f"{API}/jobs/{job_id}/link").json()["cv_revision_id"] == revision
    assert alice.post(f"{API}/revisions/{revision}/link", json={"job_id": 9999}).status_code == 404

    alice.post(f"{API}/revisions/{revision}/exports")
    assert len(cv_files(app_db)) == 3  # the upload and two exports

    assert alice.delete(f"{API}/documents/{body['document']['id']}").status_code == 204
    assert cv_files(app_db) == []
    assert alice.get(f"{API}/documents/{body['document']['id']}").status_code == 404
    assert alice.get(f"{API}/revisions/{revision}").status_code == 404
    assert alice.get(f"{API}/revisions/{revision}/exports/pdf").status_code == 404
    with use_user(me), repo.session_scope() as session:
        job = repo.get_job(session, job_id)  # the card stays, without a CV
        assert job.cv_revision_id is None and job.title == "Senior Android Engineer"

    # The original upload needs no approval: it is the user's own unedited CV.
    second = review(alice, "clean_single_column.pdf")["document"]["head_revision_id"]
    assert alice.post(f"{API}/revisions/{second}/link", json={"job_id": job_id}).status_code == 200
    unlinked = alice.delete(f"{API}/jobs/{job_id}/link").json()
    assert unlinked["cv_revision_id"] is None and unlinked["document_id"] is None


def test_delete_all_my_data_removes_cv_files_and_rows_of_that_user_only(
    clients, app_db, monkeypatch
) -> None:
    from app.ats.models import CvDocument, CvExport, CvRevision, CvSuggestion, CvTailoringQuestion
    from app.services import my_data

    alice, bob = clients
    body = review(alice, "two_column_header_table.pdf")
    head = accept_all(alice, body)["revision"]["id"]
    alice.post(f"{API}/revisions/{head}/approve")
    alice.post(f"{API}/revisions/{head}/exports")
    job_id = make_job("alice@example.com")
    alice.post(f"{API}/documents/{body['document']['id']}/tailoring", json={"job_id": job_id})
    bob_document = review(bob, "clean_single_column.docx")["document"]["id"]
    alice_ctx, bob_ctx = context("alice@example.com"), context("bob@example.com")
    assert len(cv_files(app_db)) == 4

    # The knowledge base and saved graph runs are not part of this test.
    monkeypatch.setattr(my_data, "clear_knowledge_base", lambda: None)
    monkeypatch.setattr(my_data, "_checkpointer", lambda: None)
    with use_user(alice_ctx):
        my_data.delete_all_data()

    remaining = cv_files(app_db)
    assert len(remaining) == 1 and remaining[0].parent.name == bob_ctx.namespace
    assert not (app_db / "cv_files" / alice_ctx.namespace).exists()
    with repo.session_scope() as session:
        for model in (CvDocument, CvRevision, CvSuggestion, CvTailoringQuestion, CvExport):
            owners = {row.user_id for row in session.exec(select(model)).all()}
            assert alice_ctx.id not in owners, model.__name__
        assert session.exec(select(Job).where(Job.user_id == alice_ctx.id)).all() == []
    assert alice.get(f"{API}/documents").json() == []
    assert bob.get(f"{API}/documents/{bob_document}").status_code == 200


# ---------------------------------------------------------------- samples, rubric, schema


def test_sample_cvs_are_labelled_as_fixture_data(alice) -> None:
    samples = alice.get(f"{API}/fixtures").json()
    assert {sample["name"] for sample in samples} >= {
        "clean_single_column.pdf", "two_column_header_table.pdf", "scanned_image_only.pdf",
        "german_headings.docx",
    }  # fmt: skip
    created = alice.post(f"{API}/fixtures/review", json={"name": "german_headings.docx"})
    assert created.status_code == 201
    body = created.json()
    assert body["document"]["data_origin"] == "fixture"
    assert body["sections_parser"]["contact"]["name"] == "Jonas Winterfeld"
    assert alice.post(f"{API}/fixtures/review", json={"name": "../../.env"}).status_code == 404
    assert alice.post(f"{API}/fixtures/review", json={"name": "nope.pdf"}).status_code == 404


def test_the_rubric_endpoint_lists_checks_sources_and_dates(alice) -> None:
    body = alice.get(f"{API}/rubric").json()

    assert "no universal 'ATS score'" in body["disclaimer"]
    kinds = {check["id"]: check["kind"] for check in body["checks"]}
    assert kinds["reading_order"] == "parseability" and kinds["job_keywords"] == "tailoring"
    sources = {source["id"]: source for source in body["sources"]}
    assert sources["greenhouse"]["url"] == (
        "https://support.greenhouse.io/hc/en-us/articles/200989175-Unsuccessful-resume-parse"
    )
    assert sources["greenhouse"]["accessed"] == "2026-12-01"
    assert len(sources) == 5
    header = next(check for check in body["checks"] if check["id"] == "header_footer_contact")
    assert {ref["vendor"] for ref in header["sources"]} >= {"Greenhouse", "Tellent Recruitee"}
    assert all(ref["statement"] and ref["url"] for ref in header["sources"])


def test_every_ats_operation_is_typed_in_the_openapi_schema(alice) -> None:
    schema = alice.get("/api/v1/openapi.json").json()
    operations = {
        (method, path): operation
        for path, item in schema["paths"].items()
        if path.startswith(API)
        for method, operation in item.items()
    }
    assert len(operations) == 23  # P4: GET /documents/{id}/file (the PDF preview)
    names = {operation["operationId"].split("_api_")[0] for operation in operations.values()}
    assert len(names) == len(operations)  # stable, unique function names
    assert {"upload_cv", "get_cv_review", "accept_cv_suggestion", "export_cv_revision"} <= names
    for (method, path), operation in operations.items():
        assert operation["tags"] == ["ats"]
        success = next(code for code in operation["responses"] if code.startswith("2"))
        if success == "204" or path.endswith(("/exports/{file_type}", "/file")):
            continue
        content = operation["responses"][success]["content"]["application/json"]["schema"]
        typed = content.get("$ref") or content.get("items", {}).get("$ref")
        assert typed, (method, path)
    upload_body = operations[("post", f"{API}/documents")]["requestBody"]["content"]
    assert "multipart/form-data" in upload_body
    # Model names are unique across the whole API. A clash with another router would make
    # FastAPI rename both models ("app__ats__views__…") and break the generated web client.
    assert not [name for name in schema["components"]["schemas"] if "app__ats" in name]
    assert "CvReviewOut" in schema["components"]["schemas"]


# ---------------------------------------------------------------- page preview (CV Studio)


def test_word_files_and_text_without_a_match_have_no_boxes(alice):
    word = review(alice, "two_column_header_table.docx")
    assert word["findings"], "the Word sample has findings"
    assert all(item["boxes"] == [] and item["page"] is None for item in word["findings"])


def test_the_review_stores_the_boxes_with_its_findings(alice):
    created = review(alice, "two_column_header_table.pdf")
    document_id = created["document"]["id"]
    again = alice.get(f"{API}/documents/{document_id}").json()
    contact = next(f for f in again["findings"] if f["key"] == "header_footer_contact")
    assert contact["page"] == 1 and len(contact["boxes"]) == 2
    assert again["findings"] == created["findings"]


def test_the_uploaded_pdf_is_served_inline_to_its_owner_only(clients):
    alice, bob = clients
    document_id = review(alice, "two_column_header_table.pdf")["document"]["id"]

    response = alice.get(f"{API}/documents/{document_id}/file")
    assert response.status_code == 200
    assert response.content == (FIXTURES / "two_column_header_table.pdf").read_bytes()
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == (
        'inline; filename="two_column_header_table.pdf"'
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"

    assert bob.get(f"{API}/documents/{document_id}/file").status_code == 404
    alice.cookies.clear()
    assert alice.get(f"{API}/documents/{document_id}/file").status_code == 401


def test_a_word_file_has_no_pdf_to_preview(alice):
    document_id = review(alice, "clean_single_column.docx")["document"]["id"]
    assert alice.get(f"{API}/documents/{document_id}/file").status_code == 404


def test_a_hostile_upload_name_does_not_reach_the_header(alice):
    data = (FIXTURES / "two_column_header_table.pdf").read_bytes()
    created = upload(alice, 'evil"\r\nX-Injected: 1;.pdf', data)
    assert created.status_code == 201, created.text
    response = alice.get(f"{API}/documents/{created.json()['document']['id']}/file")
    assert response.status_code == 200
    assert "x-injected" not in response.headers
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('inline; filename="') and disposition.count('"') == 2
