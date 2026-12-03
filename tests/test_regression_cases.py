# What: tests of the path from a user's rating to a shared regression case
#       (app/services/regression_cases.py, evals/regression.py): the identifier scrubber, the
#       candidate written to the runtime folder, the operator's promote / reject step, the
#       command line and the "Delete all my data" hook.
# Why: a regression case is made of one person's letter. These tests pin down what must be
#      gone before it is shared (names, e-mail, phone, links, employers), what must survive
#      (numbers, years, tools, sentence ends: the things a failure depends on), and that
#      nothing reaches the shared evaluation data without an explicit, reviewed promotion.
#      Everything runs on a temporary database and folder; no model is called.
# Used by: pytest.

import json
import re
from pathlib import Path

import pytest

from app.agent.state import Claim, CoverLetter, Evidence
from app.api import security
from app.config import PROJECT_ROOT, get_settings
from app.db import repo
from app.identity import UserContext, use_user
from app.memory import store
from app.memory.store import Profile
from app.services import applications, learning, my_data
from app.services import regression_cases as cases
from app.services.regression_cases import (
    KnownIdentifiers,
    RegressionCase,
    Scrubber,
    residual_identifiers,
    scrub,
)
from app.utils.errors import InvalidInputError, NotFoundError, ReviewRequiredError
from evals import regression as cli
from tests.graph_fakes import POSTING, make_llm

ALICE = UserContext(id=11, namespace="ualice")
BOB = UserContext(id=12, namespace="ubob")

PROFILE = Profile(
    name="Alex Novak",
    target_roles=["Junior AI Engineer"],
    locations=["Berlin", "Remote (EU)"],
    languages=["English C1"],
    email="alex.novak@example.com",
    phone="+4915112345678",
    linkedin="https://www.linkedin.com/in/alex-novak",
    city="Berlin, Germany",
)
LETTER = CoverLetter(
    recipient_company="Lumen Health",
    recipient_department=None,
    recipient_city_country="Berlin, Germany",
    recipient_name="Maria Schmidt",
    subject="Application: Junior AI Engineer – Lumen Health",
    salutation="Dear Maria Schmidt,",
    body_paragraphs=[
        "I built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 400 classmates.",
        "At Brightside Analytics GmbH I led a team of five engineers from 2021 to 2023. "
        "Lumen Health in Berlin is where I want to work next.",
        "You can reach me at alex.novak@example.com or +49 151 12345678.",
    ],
    closing="Kind regards,",
    sender_name="Alex Novak",
)
BULLETS = [
    "Built a RAG chatbot with LangChain and ChromaDB, used by 400 classmates",
    "Two years of Python and SQL at Brightside Analytics",
]
COMPLAINT = "It says 400 classmates, it was 40. Alex never led a team at Brightside Analytics."
CLAIMS = [
    Claim(
        id="C1",
        text="Built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 40 classmates",
        evidence_chunk_ids=["documind.md#0"],
        supported=True,
        user_decision="approved",
        evidence=[
            Evidence(
                chunk_id="documind.md#0",
                doc_name="documind.md",
                snippet="DocuMind was built during an internship at Brightside Analytics GmbH.",
                relevance=0.9,
            )
        ],
    ),
    Claim(
        id="C2",
        text="Led a team of five engineers at Brightside Analytics",
        evidence_chunk_ids=[],
        supported=False,
        user_decision="removed",
    ),
]
# The exact top-level keys of a shared case (the schema the offline replay reads).
CASE_KEYS = {
    "schema",
    "id",
    "kind",
    "target",
    "source",
    "complaint",
    "claims",
    "draft",
    "corrected",
    "placeholders",
    "review",
    "expected",
}
# Every identifier of the synthetic person above; none may be in a case file.
IDENTIFIERS = [
    "Alex",
    "Novak",
    "Maria",
    "Schmidt",
    "Lumen",
    "Brightside",
    "Berlin",
    "example.com",
    "linkedin",
    "12345678",
]


@pytest.fixture(autouse=True)
def shared_dir(tmp_path, monkeypatch) -> Path:
    """The "shared evaluation data" of a test: a temporary folder, never the repository's."""
    folder = tmp_path / "shared-evals"
    monkeypatch.setattr(cases, "PROMOTED_DIR", folder)
    return folder


@pytest.fixture
def workflow(monkeypatch) -> None:
    """The job's saved workflow state without a graph: two claims, one company text."""
    snippets = [ev.snippet for claim in CLAIMS for ev in claim.evidence]
    monkeypatch.setattr(
        cases, "_workflow", lambda job_id: (CLAIMS, ["Lumen Health", *snippets], ["Berlin"])
    )


def _rate(rating: int = -1, comment: str = COMPLAINT, target: str = "letter") -> tuple[int, int]:
    """A job with one AI draft and one rating of it. Returns (job id, feedback id)."""
    with repo.session_scope() as session:
        job = repo.create_job(session, title="Junior AI Engineer", company="Lumen Health")
        draft = repo.add_draft(session, job.id, BULLETS, LETTER.model_dump_json())
        row = repo.add_feedback(session, target, rating, comment, job_id=job.id, draft_id=draft.id)
        return job.id, row.id


def _candidate() -> cases.Candidate:
    store.save_profile(PROFILE)
    return cases.create_candidate(_rate()[1])


def _files() -> list[Path]:
    root = cases.candidates_root()
    return sorted(root.glob("*/reg-*.json")) if root.exists() else []


# ---------------------------------------------------------------- the scrubber


@pytest.mark.parametrize(
    "text",
    [
        "alex.novak+jobs@example.com",
        "+49 151 12345678",
        "+49 (0)30 1234-5678",
        "0049 30 1234567",
        "0151 12345678",
        "0151/12345678",
        "(030) 123 45 67",
        "030-1234567",
        "(555) 123-4567",
        "https://github.com/alexnovak/documind?tab=readme",
        "www.alexnovak.dev",
        "linkedin.com/in/alex-novak",
        "alexnovak.de",
        "@alexnovak",
    ],
)
def test_contact_details_are_removed_by_their_shape(text: str) -> None:
    cleaned = scrub(f"Reach me: {text} please.")

    assert cleaned in ("Reach me: <EMAIL> please.", "Reach me: <PHONE> please.") or (
        cleaned == "Reach me: <URL> please."
    )
    assert residual_identifiers(cleaned) == []


@pytest.mark.parametrize(
    "text",
    [
        "Worked there 2019-2023 and again in 2024.",
        "Grew usage by 40% to 10,000 users in 2 years.",
        "Used by 40 classmates; cut latency from 900 ms to 120 ms.",
        "Salary 55.000 € to 65.000 €, or €60,000.",
        "From 01/02/2024, 01.02.2024 and 05/2020-06/2021.",
        "3.5 years, 120.000-150.000 rows, 1,000,000 requests.",
        "Built with LangChain, ChromaDB, Python, Node.js, ASP.NET and @types/node.",
        "Worked as Senior SE and ran AB tests, e.g. for the U.S. market.",
    ],
)
def test_numbers_years_and_tools_survive(text: str) -> None:
    assert scrub(text) == text
    assert residual_identifiers(text) == []


def test_known_names_are_replaced_as_whole_words_only() -> None:
    scrubber = Scrubber(KnownIdentifiers(names=("Alex Novak", "Ms. Maria Schmidt", "Mark Stone")))

    cleaned = scrubber.scrub(
        "Alex Novak, Alex's mentor Maria Schmidt and NOVAK met Mark. Alexander, Novakova and "
        "Schmidtke did not. That hit the mark."
    )

    assert cleaned == (
        "<PERSON_1>, <PERSON_1>'s mentor <PERSON_2> and <PERSON_1> met <PERSON_3>. Alexander, "
        "Novakova and Schmidtke did not. That hit the mark."
    )
    assert scrubber.placeholders["PERSON"] == 3


def test_the_same_entity_gets_the_same_placeholder_in_every_field() -> None:
    known = KnownIdentifiers(names=("Alex Novak",), employers=("Lumen Health",), places=("Berlin",))
    scrubber = Scrubber(known)

    letter = scrubber.scrub("I, Alex Novak, want to join Lumen Health in Berlin.")
    comment = scrubber.scrub("Too formal for lumen health. Novak would not write that.")

    assert letter == "I, <PERSON_1>, want to join <EMPLOYER_1> in <PLACE_1>."
    assert comment == "Too formal for <EMPLOYER_1>. <PERSON_1> would not write that."
    assert scrubber.placeholders == {
        "PERSON": 1,
        "EMPLOYER": 1,
        "PLACE": 1,
        "EMAIL": 0,
        "PHONE": 0,
        "URL": 0,
    }
    # Deterministic: a second scrubber gives the same text.
    assert Scrubber(known).scrub("I, Alex Novak, want to join Lumen Health in Berlin.") == letter


def test_a_company_named_with_its_legal_form_is_removed_everywhere() -> None:
    scrubber = Scrubber()
    scrubber.learn("DocuMind was built at Brightside Analytics GmbH.")  # e.g. the evidence

    cleaned = scrubber.scrub(
        "At Brightside Analytics GmbH I led a team. Brightside Analytics used Python. "
        "Later I joined Northwind Ltd."
    )

    assert cleaned == (
        "At <EMPLOYER_1> I led a team. <EMPLOYER_1> used Python. Later I joined <EMPLOYER_2>."
    )


def test_an_unlisted_company_without_a_legal_form_is_not_guessed() -> None:
    # The documented limit: no guessing on capitalised words, so tools survive, and so does
    # an employer nobody listed. This is why a person reads every case before promoting it.
    text = "I used LangChain at Globex for two years."

    assert scrub(text) == text
    assert scrub(text, employers=["Globex"]) == "I used LangChain at <EMPLOYER_1> for two years."


def test_places_languages_and_sentence_ends_are_handled() -> None:
    cleaned = scrub(
        "I live in Berlin, Germany. German is my second language. See https://alex.dev/cv. Thanks!",
        places=["Berlin, Germany (hybrid)"],
    )

    assert cleaned == (
        "I live in <PLACE_1>, <PLACE_2>. German is my second language. See <URL>. Thanks!"
    )


def test_residual_identifiers_names_kinds_never_values() -> None:
    known = KnownIdentifiers(names=("Alex Novak",), employers=("Lumen Health",), places=("Berlin",))
    text = "Novak (alex@example.com, 0151 12345678, alex.dev) joined Lumen Health in Berlin."

    kinds = residual_identifiers(text, known)

    assert kinds == ["email", "employer", "person", "phone", "place", "url"]
    assert residual_identifiers("Joined Acme Robotics Inc. in 2021.") == ["employer"]
    assert residual_identifiers("<PERSON_1> joined <EMPLOYER_1> in 2021.", known) == []


# ---------------------------------------------------------------- creating a candidate


def test_a_thumbs_down_becomes_an_anonymised_candidate_in_the_runtime_folder(
    app_db, workflow
) -> None:
    store.save_profile(PROFILE)
    job_id, feedback_id = _rate()

    candidate = cases.create_candidate(feedback_id)

    [path] = _files()
    assert path == get_settings().runtime_dir / "regression_candidates" / "local" / path.name
    assert path.stem == candidate.id and re.fullmatch(r"reg-[0-9a-f]{12}", candidate.id)
    raw = path.read_text()
    data = json.loads(raw)
    assert set(data) == CASE_KEYS | {"source_key", "known_hashes"}
    assert (data["schema"], data["kind"], data["target"]) == (1, "draft_feedback", "letter")
    assert data["source"] == {
        "rating": -1,
        "is_correction": False,
        "model": None,  # the draft was saved outside a run: provenance unknown, not invented
        "prompt_release": None,
        "prompt_versions": None,
        "month": data["source"]["month"],
    }
    assert re.fullmatch(r"\d{4}-\d{2}", data["source"]["month"])
    assert data["review"] == {"status": "pending", "reviewer": "", "reviewed_at": "", "note": ""}
    assert data["expected"] == {"flagged_sentences": []}
    assert data["corrected"] is None

    # No identifier of the person, the recipient or the employers is left in the file …
    for identifier in IDENTIFIERS:
        assert identifier.lower() not in raw.lower(), identifier
    # … and what the failure depends on is: the numbers, the tools, the claim ids.
    assert data["complaint"] == (
        "It says 400 classmates, it was 40. <PERSON_1> never led a team at <EMPLOYER_1>."
    )
    assert data["draft"]["letter_paragraphs"] == [
        "I built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 400 classmates.",
        "At <EMPLOYER_1> I led a team of five engineers from 2021 to 2023. <EMPLOYER_2> in "
        "<PLACE_1> is where I want to work next.",
        "You can reach me at <EMAIL> or <PHONE>.",
    ]
    assert data["draft"]["cv_bullets"][1] == "Two years of Python and SQL at <EMPLOYER_1>"
    assert data["claims"] == [
        {
            "id": "C1",
            "text": "Built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 40 "
            "classmates",
            "decision": "approved",
            "supported": True,
        },
        {
            "id": "C2",
            "text": "Led a team of five engineers at <EMPLOYER_1>",
            "decision": "removed",
            "supported": False,
        },
    ]
    assert data["placeholders"] == {
        "PERSON": 1,
        "EMPLOYER": 2,
        "PLACE": 1,
        "EMAIL": 1,
        "PHONE": 1,
        "URL": 0,
    }
    # No record ids either: the only link back is a salted hash.
    assert str(feedback_id) != data["source_key"] and len(data["source_key"]) == 20
    assert not {"user_id", "job_id", "draft_id", "revision_id", "feedback_id"} & set(
        re.findall(r'"(\w+)":', raw)
    )
    assert job_id > 0


def test_creating_the_candidate_twice_returns_the_first_one(app_db, workflow) -> None:
    store.save_profile(PROFILE)
    _, feedback_id = _rate()

    first = cases.create_candidate(feedback_id)
    second = cases.create_candidate(feedback_id)

    assert second.id == first.id
    assert len(_files()) == 1


def test_another_users_rating_is_not_found_and_nothing_is_written(app_db, workflow) -> None:
    with use_user(ALICE):
        _, feedback_id = _rate()

    with use_user(BOB), pytest.raises(NotFoundError):
        cases.create_candidate(feedback_id)

    assert _files() == []
    with use_user(ALICE):
        candidate = cases.create_candidate(feedback_id)
    assert [p.parent.name for p in _files()] == ["ualice"]
    assert candidate.review.status == "pending"


def test_a_thumbs_up_is_not_a_failure(app_db, workflow) -> None:
    _, feedback_id = _rate(rating=1, comment="great")

    with pytest.raises(InvalidInputError, match="thumbs-down or a corrected draft"):
        cases.create_candidate(feedback_id)

    assert _files() == []


def test_a_corrected_draft_qualifies_and_the_correction_is_scrubbed_too(app_db, workflow) -> None:
    store.save_profile(PROFILE)
    job_id, feedback_id = _rate(rating=1, comment="")
    fixed = LETTER.model_copy(
        update={
            "body_paragraphs": [
                "I built DocuMind, a RAG chatbot, used by 40 classmates.",
                "Lumen Health in Berlin is where I, Alex, want to work next.",
            ]
        }
    )
    with repo.session_scope() as session:
        ai_draft = repo.latest_draft(session, job_id)
        repo.add_draft(
            session,
            job_id,
            BULLETS[:1],
            fixed.model_dump_json(),
            is_user_edited=True,
            parent_draft_id=ai_draft.id,
        )

    candidate = cases.create_candidate(feedback_id)

    assert candidate.source.is_correction and candidate.source.rating == 1
    assert candidate.corrected is not None
    assert candidate.corrected.letter_paragraphs == [
        "I built DocuMind, a RAG chatbot, used by 40 classmates.",
        "<EMPLOYER_2> in <PLACE_1> is where I, <PERSON_1>, want to work next.",
    ]
    assert candidate.corrected.cv_bullets == BULLETS[:1]


def test_only_a_rating_of_a_saved_draft_can_become_a_case(app_db, workflow) -> None:
    with repo.session_scope() as session:
        job = repo.create_job(session, title="AI Engineer", company="Lumen Health")
        fit = repo.add_feedback(session, "fit", -1, "wrong score", job_id=job.id)
        unlinked = repo.add_feedback(session, "letter", -1, "too long", job_id=job.id)

    for feedback_id in (fit.id, unlinked.id):
        with pytest.raises(InvalidInputError, match="saved letter or bullets"):
            cases.create_candidate(feedback_id)
    with pytest.raises(NotFoundError):
        cases.create_candidate(99_999)


def test_candidate_from_the_real_workflow_keeps_claims_and_provenance(fake_app) -> None:
    job_id = applications.add_job(POSTING).job_id
    assert applications.submit_fit_review(job_id, "continue").ok
    decisions = [
        {"id": "C1", "action": "approve"},
        {"id": "C2", "action": "approve"},
        {"id": "C3", "action": "remove"},
    ]
    assert applications.submit_claim_review(job_id, decisions).ok
    applications.rate_drafts(job_id, "letter", -1, "Mentions Lumen Health GmbH twice")
    with repo.session_scope() as session:
        [rating] = repo.list_feedback(session, "letter")

    candidate = cases.create_candidate(rating.id)

    assert [(c.id, c.decision, c.supported) for c in candidate.claims] == [
        ("C1", "approved", True),
        ("C2", "approved", True),
        ("C3", "removed", False),
    ]
    assert candidate.draft.letter_paragraphs  # the body of the rated revision
    assert candidate.source.prompt_versions and "draft_writer" in candidate.source.prompt_versions
    assert candidate.source.prompt_release
    assert candidate.complaint == "Mentions <EMPLOYER_1> twice"
    assert "Lumen" not in _files()[0].read_text()


# ---------------------------------------------------------------- review: promote / reject


def test_promote_writes_the_reviewed_case_to_the_shared_data(app_db, workflow, shared_dir) -> None:
    candidate = _candidate()
    flagged = "I built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 400 classmates."

    path = cases.promote(
        candidate.id,
        reviewer="QA Reviewer",
        flagged_sentences=[flagged, "At <EMPLOYER_1> I led a team of five engineers"],
        note="Inflated number and a removed claim.",
    )

    assert path == shared_dir / f"{candidate.id}.json"
    data = json.loads(path.read_text())
    assert set(data) == CASE_KEYS  # no source key, no hashes: nothing links back
    assert data["review"]["status"] == "promoted" and data["review"]["reviewer"] == "QA Reviewer"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["review"]["reviewed_at"])
    assert data["expected"]["flagged_sentences"] == [
        flagged,
        "At <EMPLOYER_1> I led a team of five engineers",
    ]
    [loaded] = cases.load_promoted()
    assert isinstance(loaded, RegressionCase) and loaded.id == candidate.id
    # The local copy remembers the decision, so the case can't be promoted twice.
    assert cases.get_candidate(candidate.id).review.status == "promoted"
    assert cases.list_candidates() == []
    with pytest.raises(InvalidInputError, match="already promoted"):
        cases.promote(candidate.id, reviewer="QA Reviewer")


def test_promote_needs_a_reviewer(app_db, workflow, shared_dir) -> None:
    candidate = _candidate()

    with pytest.raises(InvalidInputError, match="reviewed this case"):
        cases.promote(candidate.id, reviewer="  ")

    assert not shared_dir.exists()
    assert cases.get_candidate(candidate.id).review.status == "pending"


def test_promote_refuses_a_case_that_still_shows_an_identifier(
    app_db, workflow, shared_dir
) -> None:
    candidate = _candidate()
    [path] = _files()
    data = json.loads(path.read_text())
    data["complaint"] += " Write to someone.else@example.org."  # edited by hand after scrubbing
    data["draft"]["cv_bullets"][0] += " at Northwind Trading Ltd"
    path.write_text(json.dumps(data))

    with pytest.raises(ReviewRequiredError) as refused:
        cases.promote(candidate.id, reviewer="QA Reviewer")

    assert refused.value.problems == {
        "complaint": ["email"],
        "draft.cv_bullets[0]": ["employer"],
    }
    assert "someone.else" not in str(refused.value) and "Northwind" not in str(refused.value)
    assert not shared_dir.exists()
    assert cases.get_candidate(candidate.id).review.status == "pending"


def test_promote_catches_a_scrubbed_name_that_comes_back_in_the_note(
    app_db, workflow, shared_dir
) -> None:
    candidate = _candidate()

    with pytest.raises(ReviewRequiredError) as refused:
        cases.promote(candidate.id, reviewer="QA Reviewer", note="Novak's letter for Lumen Health")

    assert refused.value.problems == {"review.note": ["employer", "person"]}
    assert not shared_dir.exists()
    # The names themselves are not stored next to the case, only salted hashes.
    raw = _files()[0].read_text()
    assert "Novak" not in raw and "Lumen" not in raw


def test_flagged_sentences_must_come_from_the_scrubbed_draft(app_db, workflow, shared_dir) -> None:
    candidate = _candidate()

    with pytest.raises(InvalidInputError, match="not in the case's draft"):
        cases.promote(
            candidate.id, reviewer="QA Reviewer", flagged_sentences=["A sentence I typed myself."]
        )

    assert not shared_dir.exists()


def test_promote_never_overwrites_an_existing_case(app_db, workflow, shared_dir) -> None:
    candidate = _candidate()
    shared_dir.mkdir()
    existing = shared_dir / f"{candidate.id}.json"
    existing.write_text("{}")

    with pytest.raises(InvalidInputError, match="exists already"):
        cases.promote(candidate.id, reviewer="QA Reviewer")

    assert existing.read_text() == "{}"
    assert cases.get_candidate(candidate.id).review.status == "pending"


def test_reject_empties_the_candidate_and_keeps_the_decision(app_db, workflow, shared_dir) -> None:
    store.save_profile(PROFILE)
    _, feedback_id = _rate()
    candidate = cases.create_candidate(feedback_id)

    rejected = cases.reject(candidate.id, "QA Reviewer", "Too specific to one person.")

    assert rejected.review.status == "rejected"
    assert (rejected.complaint, rejected.claims, rejected.draft.letter_paragraphs) == ("", [], [])
    assert cases.list_candidates() == [] and len(cases.list_candidates(None)) == 1
    with pytest.raises(InvalidInputError, match="already rejected"):
        cases.promote(candidate.id, reviewer="QA Reviewer")
    assert cases.create_candidate(feedback_id).id == candidate.id  # not offered again
    assert not shared_dir.exists()


def test_unknown_and_malformed_ids_are_not_found(app_db) -> None:
    for candidate_id in ("reg-000000000000", "../../etc/passwd", ""):
        with pytest.raises(NotFoundError):
            cases.get_candidate(candidate_id)


# ---------------------------------------------------------------- nothing is automatic


def test_no_application_code_promotes_a_case() -> None:
    """`promote` is called from the operator's command line and from nowhere else."""
    imports = re.compile(r"^\s*(?:from|import)\s[^\n]*\bregression_cases\b", re.MULTILINE)
    importers = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for folder in ("app", "evals", "scripts")
        for path in (PROJECT_ROOT / folder).rglob("*.py")
        if imports.search(path.read_text(encoding="utf-8"))
    }
    callers = {
        name
        for name in importers
        if re.search(r"\bpromote\(", (PROJECT_ROOT / name).read_text(encoding="utf-8"))
    }

    assert callers == {"evals/regression.py"}
    # Inside the app only "Delete all my data" imports the module, and it only deletes.
    assert {name for name in importers if name.startswith("app/")} == {"app/services/my_data.py"}
    my_data_source = (PROJECT_ROOT / "app/services/my_data.py").read_text(encoding="utf-8")
    assert "promote" not in my_data_source


def test_rating_and_learning_create_no_candidate_and_share_nothing(
    app_db, workflow, shared_dir
) -> None:
    job_id, _ = _rate()
    applications.rate_drafts(job_id, "letter", -1, "far too long")
    applications.rate_drafts(job_id, "letter", -1, "too long again")

    learned = learning.learn_from_ratings("letter", llm=make_llm())

    assert isinstance(learned, list)
    assert _files() == [] and not shared_dir.exists()


def test_delete_all_my_data_removes_only_my_candidates(app_db, workflow, shared_dir) -> None:
    assert my_data._delete_my_regression_candidates in my_data.DELETE_HOOKS
    with use_user(ALICE):
        _, alice_feedback = _rate()
        promoted = cases.create_candidate(alice_feedback)
        _, second_feedback = _rate(comment="too long")
        cases.create_candidate(second_feedback)
    with use_user(BOB):
        _, bob_feedback = _rate()
        bobs = cases.create_candidate(bob_feedback)
    shared = cases.promote(promoted.id, reviewer="QA Reviewer")

    with use_user(ALICE):
        my_data._delete_my_regression_candidates()

    assert [c.id for c in cases.list_candidates(None)] == [bobs.id]
    assert shared.exists()  # anonymised and shared: no longer linked to anyone
    with use_user(ALICE):
        assert cases.delete_candidates_for_current_user() == 0


# ---------------------------------------------------------------- the command line


def test_cli_walks_from_a_rating_to_a_promoted_case(app_db, workflow, shared_dir, capsys) -> None:
    user = security.create_user("operator.test@example.com", "correct horse battery")
    with use_user(UserContext(id=user.id, namespace=user.namespace)):
        store.save_profile(PROFILE)
        _, feedback_id = _rate()

    assert cli.main(["candidate", "--feedback-id", str(feedback_id), "--user", user.email]) == 0
    [candidate] = cases.list_candidates()
    assert candidate.id in capsys.readouterr().out

    assert cli.main(["list"]) == 0
    listing = capsys.readouterr().out
    assert candidate.id in listing and "pending" in listing

    assert cli.main(["show", candidate.id]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert set(shown) == CASE_KEYS and "Novak" not in json.dumps(shown)

    assert cli.main(["promote", candidate.id, "--reviewer", ""]) == 1  # nobody reviewed it
    assert not shared_dir.exists()
    flag = shown["draft"]["cv_bullets"][0]
    assert cli.main(["promote", candidate.id, "--reviewer", "QA Reviewer", "--flag", flag]) == 0
    assert str(shared_dir / f"{candidate.id}.json") in capsys.readouterr().out
    assert cases.load_promoted()[0].expected.flagged_sentences == [flag]

    assert cli.main(["promote", candidate.id, "--reviewer", "QA Reviewer"]) == 1  # only once
    assert cli.main(["list"]) == 0
    assert "No candidates waiting for review." in capsys.readouterr().out


def test_cli_refuses_unknown_users_ids_and_other_users_ratings(app_db, workflow, capsys) -> None:
    user = security.create_user("operator.test@example.com", "correct horse battery")
    with use_user(ALICE):
        _, feedback_id = _rate()

    assert cli.main(["candidate", "--feedback-id", "1", "--user", "nobody@example.com"]) == 1
    assert cli.main(["candidate", "--feedback-id", str(feedback_id), "--user", user.email]) == 1
    assert cli.main(["show", "reg-000000000000"]) == 1
    assert cli.main(["reject", "reg-000000000000", "--reviewer", "QA Reviewer"]) == 1
    assert _files() == []
    assert "no longer exists" in capsys.readouterr().err


def test_cli_reject_shares_nothing(app_db, workflow, shared_dir, capsys) -> None:
    candidate = _candidate()

    assert cli.main(["reject", candidate.id, "--reviewer", "QA Reviewer", "--note", "no"]) == 0

    assert "nothing was shared" in capsys.readouterr().out
    assert cases.get_candidate(candidate.id).review.status == "rejected"
    assert not shared_dir.exists()


# ---------------------------------------------------------------- the committed cases


def test_committed_regression_cases_are_valid_reviewed_and_free_of_identifiers() -> None:
    folder = PROJECT_ROOT / "data" / "fixtures" / "evals" / "regression"
    found = cases.load_promoted(folder)

    assert found, "the synthetic example case is missing"
    for case in found:
        assert case.review.status == "promoted" and case.review.reviewer
        for field, text in case.texts():
            assert residual_identifiers(text) == [], f"{case.id} {field}"
        draft = [*case.draft.cv_bullets, *case.draft.letter_paragraphs]
        for sentence in case.expected.flagged_sentences:
            assert any(sentence in text for text in draft), f"{case.id}: {sentence}"
