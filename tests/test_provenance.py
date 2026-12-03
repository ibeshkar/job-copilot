# What: tests that a saved draft and a rating can be traced back to the model, provider,
#       prompt versions and run that produced them, and that a database from before these
#       columns existed upgrades with its history marked "unknown".
# Why: "which prompt wrote this letter the user disliked?" must have an answer for new drafts,
#      and an honest "we don't know" for old ones (never a guess). Runs the real services on
#      the offline fake graph and a temporary database.
# Used by: pytest.

import json
import sqlite3

import pytest
from sqlmodel import Session, create_engine, select

from app.agent.state import Drafts
from app.config import get_settings
from app.db import migrations, repo
from app.db.models import Draft, Feedback, InterviewSession, UsageLog
from app.identity import UserContext, use_user
from app.prompts import fragments as shared
from app.prompts import registry
from app.prompts.provenance import collect
from app.services import applications, interview
from app.utils.errors import NotFoundError
from tests.conftest import clear_app_caches
from tests.graph_fakes import POSTING, make_llm, paraphrasing_writer
from tests.test_migrations import legacy_database

KEEP_TWO = [
    {"id": "C1", "action": "approve"},
    {"id": "C2", "action": "approve"},
    {"id": "C3", "action": "remove"},
]
LONG_ANSWER = "I built a RAG chatbot with LangChain and ChromaDB that 40 classmates used."
PROVENANCE_COLUMNS = (
    "model",
    "provider",
    "gateway",
    "prompt_versions_json",
    "prompt_release",
    "run_id",
)


def _to_draft_review() -> int:
    job_id = applications.add_job(POSTING).job_id
    assert applications.submit_fit_review(job_id, "continue").ok
    assert applications.submit_claim_review(job_id, KEEP_TWO).ok
    return job_id


def _feedback() -> list[Feedback]:
    with repo.session_scope() as session:
        return list(reversed(repo.list_feedback(session)))  # oldest first


# ---------------------------------------------------------------- upgrading old databases


def test_upgrade_adds_provenance_columns_and_leaves_old_rows_unknown(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")

    applied = migrations.migrate(engine)

    assert 10 in applied
    with Session(engine) as session:
        draft = session.exec(select(Draft)).one()
        # The content is untouched and nothing about how it was made is invented.
        assert (draft.cover_letter, draft.cv_bullets_json, draft.version) == (
            "Dear team",
            '["Built X"]',
            1,
        )
        assert all(getattr(draft, column) is None for column in PROVENANCE_COLUMNS)
        assert draft.run_action is None and draft.generated_at is None
        assert draft.parent_draft_id is None
        # It does get an identity, so ratings and exports can refer to it from now on.
        assert len(draft.revision_id) == 32 and int(draft.revision_id, 16) >= 0
        rating = session.exec(select(Feedback)).one()
        assert (rating.comment, rating.draft_id, rating.interview_session_id) == (
            "too long",
            None,
            None,
        )
        revision_id = draft.revision_id

    assert migrations.migrate(engine) == []  # running it again changes nothing
    with Session(engine) as session:
        assert session.exec(select(Draft)).one().revision_id == revision_id
    with sqlite3.connect(db) as conn:
        indexes = {row[1]: row[2] for row in conn.execute("PRAGMA index_list(draft)")}
        assert indexes["ix_draft_revision_id"] == 1  # unique
        assert "ix_feedback_draft_id" in {
            row[1] for row in conn.execute("PRAGMA index_list(feedback)")
        }


def test_upgrade_leaves_old_usage_rows_without_a_run_link(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")

    assert 11 in migrations.migrate(engine)

    with Session(engine) as session:
        old = session.exec(select(UsageLog)).one()
        # Tokens and cost are kept; which run and prompts they paid for is unknown.
        assert (old.action, old.model, old.input_tokens, old.cost_usd) == (
            "draft",
            "openai/gpt-4o-mini",
            900,
            0.001,
        )
        assert (old.run_id, old.prompt_release, old.prompt_versions_json) == (None, None, None)
    with sqlite3.connect(db) as conn:
        assert "ix_usagelog_run_id" in {
            row[1] for row in conn.execute("PRAGMA index_list(usagelog)")
        }


def test_migration_10_is_idempotent_on_a_half_upgraded_database(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    with sqlite3.connect(db) as conn:  # e.g. a crash after the first ALTER TABLE
        conn.execute("ALTER TABLE draft ADD COLUMN model VARCHAR")
    engine = create_engine(f"sqlite:///{db}")

    migrations.migrate(engine)

    with Session(engine) as session:
        assert session.exec(select(Draft)).one().model is None


@pytest.fixture
def legacy_app(tmp_path, monkeypatch):
    """The app started on a populated database from before accounts and provenance."""
    legacy_database(tmp_path / "app.db")
    monkeypatch.setenv("RUNTIME_DIR", str(tmp_path))
    clear_app_caches()
    repo.init_db()
    yield tmp_path
    clear_app_caches()


def test_old_drafts_read_back_with_unknown_provenance(legacy_app) -> None:
    [old] = applications.list_draft_versions(1)

    assert (old.version, old.drafts.cv_bullets, old.is_user_edited) == (1, ["Built X"], False)
    assert not old.provenance_known
    assert (old.model, old.provider, old.gateway, old.prompt_versions) == (None, None, None, None)
    assert (old.prompt_release, old.run_id, old.run_action, old.generated_at) == (
        None,
        None,
        None,
        None,
    )
    assert old.draft_id == 1 and len(old.revision_id) == 32
    assert applications.latest_drafts(1).cover_letter.text == "Dear team"


def test_old_and_new_rows_live_side_by_side(legacy_app) -> None:
    [old_rating] = _feedback()
    assert old_rating.draft_id is None  # which version was rated back then is unknown

    applications.rate_drafts(1, "letter", 1)  # a new rating of the old draft
    edited = applications.latest_drafts(1).model_copy(update={"cv_bullets": ["Built X and Y"]})
    assert applications.save_edited_drafts(1, edited)

    assert _feedback()[-1].draft_id == 1
    newest, old = applications.list_draft_versions(1)
    assert (newest.is_user_edited, newest.parent_draft_id) == (True, old.draft_id)
    assert not newest.provenance_known and not old.provenance_known


# ---------------------------------------------------------------- drafts written by the app


def test_an_ai_draft_records_model_provider_prompts_and_run(fake_app) -> None:
    # A writer that paraphrases, so the output guard needs the LLM judge (its prompt is
    # then part of what produced the draft).
    fake_app.llm = make_llm({Drafts: paraphrasing_writer})
    job_id = _to_draft_review()

    [version] = applications.list_draft_versions(job_id)

    model = get_settings().default_model
    assert version.provenance_known
    assert (version.model, version.provider, version.gateway) == (
        model,
        model.split("/")[0],
        "openrouter",
    )
    # Exactly the prompts the "draft" action rendered, each with the version in this code.
    assert version.prompt_versions == {
        "draft_writer": registry.prompt_version("draft_writer"),
        "output_guard": registry.prompt_version("output_guard"),
    }
    assert version.prompt_release == registry.release_label()
    assert (version.run_action, version.is_user_edited) == ("draft", False)
    assert len(version.run_id) == 32 and len(version.revision_id) == 32
    assert version.generated_at is not None and version.parent_draft_id is None


def test_user_edits_point_at_the_ai_draft_and_claim_no_model(fake_app) -> None:
    job_id = _to_draft_review()
    drafts = applications.get_workflow_view(job_id).drafts
    edited = drafts.model_copy(update={"cv_bullets": ["My own bullet."]})

    assert applications.submit_draft_review(job_id, "accept", edited=edited).ok
    again = edited.model_copy(update={"cv_bullets": ["My own bullet, improved."]})
    assert applications.save_edited_drafts(job_id, again)

    third, second, first = applications.list_draft_versions(job_id)
    assert [v.is_user_edited for v in (first, second, third)] == [False, True, True]
    # Both edits derive from the one AI draft, also the edit of the edit.
    assert second.parent_draft_id == third.parent_draft_id == first.draft_id
    for edit in (second, third):
        assert not edit.provenance_known
        assert (edit.model, edit.prompt_versions, edit.run_id, edit.generated_at) == (
            None,
            None,
            None,
            None,
        )
    assert len({first.revision_id, second.revision_id, third.revision_id}) == 3


def test_a_regenerated_draft_is_a_new_run_linked_to_the_version_before(fake_app) -> None:
    job_id = _to_draft_review()

    assert applications.submit_draft_review(
        job_id, "regenerate", section="cover_letter", instruction="shorter"
    ).ok

    second, first = applications.list_draft_versions(job_id)
    assert (first.run_action, second.run_action) == ("draft", "redraft")
    assert second.run_id != first.run_id
    assert second.parent_draft_id == first.draft_id
    assert second.provenance_known and "draft_writer" in second.prompt_versions


def test_a_prompt_change_shows_up_in_the_next_draft_only(fake_app, monkeypatch) -> None:
    # A writer that paraphrases, so the output guard needs the LLM judge (its prompt is
    # then part of what produced the draft).
    fake_app.llm = make_llm({Drafts: paraphrasing_writer})
    job_id = _to_draft_review()
    monkeypatch.setitem(shared.TONE_GUIDE, "friendly", "Warm, and a little shorter.")
    registry.clear_cache()
    try:
        assert applications.submit_draft_review(
            job_id, "regenerate", section="cover_letter", instruction="shorter"
        ).ok
        second, first = applications.list_draft_versions(job_id)
    finally:
        monkeypatch.undo()
        registry.clear_cache()

    # The writer's prompt uses the tone guide, the fact-checker's doesn't.
    assert second.prompt_versions["draft_writer"] != first.prompt_versions["draft_writer"]
    assert second.prompt_versions["output_guard"] == first.prompt_versions["output_guard"]
    assert second.prompt_release != first.prompt_release


def test_saved_revisions_cannot_be_changed(fake_app) -> None:
    job_id = _to_draft_review()

    with pytest.raises(ValueError, match="can't be changed"), repo.session_scope() as session:
        row = repo.latest_draft(session, job_id)
        row.model = "someone/else"
        session.add(row)

    with repo.session_scope() as session:
        assert repo.latest_draft(session, job_id).model == get_settings().default_model


def test_a_draft_saved_outside_any_run_has_unknown_provenance(app_db) -> None:
    with repo.session_scope() as session:
        job = repo.create_job(session, title="Dev", company="Acme")
        plain = repo.add_draft(session, job.id, ["x"], "y")
        with collect("draft", model="openai/gpt-4o-mini", prompt_release="r1+abc") as run:
            run.record("draft_writer", "aaaaaaaaaaaa")
            stamped = repo.add_draft(session, job.id, ["x"], "y", provenance=run.snapshot())

    assert all(getattr(plain, column) is None for column in PROVENANCE_COLUMNS)
    assert (stamped.model, stamped.provider, stamped.run_id) == (
        "openai/gpt-4o-mini",
        "openai",
        run.run_id,
    )
    assert json.loads(stamped.prompt_versions_json) == {"draft_writer": "aaaaaaaaaaaa"}
    assert plain.revision_id != stamped.revision_id


# ---------------------------------------------------------------- usage rows


def test_usage_rows_share_the_run_id_of_the_draft_the_run_saved(fake_app) -> None:
    job_id = _to_draft_review()
    [version] = applications.list_draft_versions(job_id)

    with repo.session_scope() as session:
        rows = {row.action: row for row in session.exec(select(UsageLog)).all()}

    # One run per user action, each with its own id and exactly the prompts it rendered.
    assert set(rows) == {"analyse_fit", "plan_claims", "draft"}
    assert len({row.run_id for row in rows.values()}) == 3
    draft_usage = rows["draft"]
    assert draft_usage.run_id == version.run_id  # cost and latency join to the output
    assert draft_usage.prompt_release == version.prompt_release
    assert json.loads(draft_usage.prompt_versions_json) == version.prompt_versions
    assert json.loads(rows["plan_claims"].prompt_versions_json) == {
        "claim_planner": registry.prompt_version("claim_planner")
    }
    assert "requirements_extraction" in json.loads(rows["analyse_fit"].prompt_versions_json)


def test_usage_logged_outside_any_run_has_no_run_link(app_db) -> None:
    with repo.session_scope() as session:
        row = repo.log_usage(session, "chat", "openai/gpt-4o-mini", 10, 5, 0.0001)

    assert (row.run_id, row.prompt_release, row.prompt_versions_json) == (None, None, None)


# ---------------------------------------------------------------- ratings


def test_a_rating_references_the_exact_revision_it_is_about(fake_app) -> None:
    job_id = _to_draft_review()
    [ai_draft] = applications.list_draft_versions(job_id)

    applications.rate_drafts(job_id, "letter", -1, "too long")  # the newest version = the AI's
    drafts = applications.get_workflow_view(job_id).drafts
    edited = drafts.model_copy(update={"cv_bullets": ["My own bullet."]})
    assert applications.submit_draft_review(job_id, "accept", edited=edited).ok
    applications.rate_drafts(job_id, "bullets", 1)  # now the newest is the user's edit
    applications.rate_drafts(job_id, "letter", 1, draft_id=ai_draft.draft_id)  # explicit

    newest = applications.list_draft_versions(job_id)[0]
    assert [(f.target, f.rating, f.draft_id) for f in _feedback()] == [
        ("letter", -1, ai_draft.draft_id),
        ("bullets", 1, newest.draft_id),
        ("letter", 1, ai_draft.draft_id),
    ]
    # From the thumbs-down to the prompt that wrote the letter:
    with repo.session_scope() as session:
        rated = repo.get_draft(session, _feedback()[0].draft_id)
    assert json.loads(rated.prompt_versions_json)["draft_writer"] == registry.prompt_version(
        "draft_writer"
    )
    assert rated.model == get_settings().default_model and rated.run_id


def test_one_query_traces_a_thumbs_down_to_model_prompts_run_and_cost(fake_app) -> None:
    # A writer that paraphrases, so the output guard needs the LLM judge (its prompt is
    # then part of what produced the draft).
    fake_app.llm = make_llm({Drafts: paraphrasing_writer})
    """The query in docs/PROMPTS.md: rating → draft revision → usage of the run."""
    job_id = _to_draft_review()
    applications.rate_drafts(job_id, "letter", -1, "too long")
    [version] = applications.list_draft_versions(job_id)

    with sqlite3.connect(get_settings().app_db_path) as conn:
        [row] = conn.execute(
            "SELECT f.comment, d.version, d.model, d.provider, d.prompt_release, "
            "json_extract(d.prompt_versions_json, '$.draft_writer'), d.run_id, u.action, u.calls "
            "FROM feedback f JOIN draft d ON d.id = f.draft_id "
            "LEFT JOIN usagelog u ON u.run_id = d.run_id WHERE f.rating = -1"
        ).fetchall()

    model = get_settings().default_model
    assert row[:7] == (
        "too long",
        1,
        model,
        model.split("/")[0],
        registry.release_label(),
        registry.prompt_version("draft_writer"),
        version.run_id,
    )
    assert row[7] == "draft" and row[8] >= 2  # the writer and the fact-checker


def test_a_rating_cannot_reference_another_jobs_or_users_draft(fake_app) -> None:
    job_id = _to_draft_review()
    [version] = applications.list_draft_versions(job_id)
    with repo.session_scope() as session:
        other_job = repo.create_job(session, title="Dev", company="Acme").id

    with pytest.raises(NotFoundError):
        applications.rate_drafts(other_job, "letter", 1, draft_id=version.draft_id)
    with pytest.raises(NotFoundError):
        applications.rate_drafts(job_id, "letter", 1, draft_id=9999)
    with use_user(UserContext(id=2, namespace="u2")), repo.session_scope() as session:
        with pytest.raises(NotFoundError):
            repo.get_draft(session, version.draft_id)
        with pytest.raises(NotFoundError):
            repo.add_feedback(session, "letter", 1, job_id=job_id, draft_id=version.draft_id)
    assert _feedback() == []


def test_a_rating_before_any_draft_has_no_revision(fake_app) -> None:
    job_id = applications.add_job(POSTING).job_id

    applications.rate_drafts(job_id, "letter", 1)

    assert [f.draft_id for f in _feedback()] == [None]


# ---------------------------------------------------------------- mock interviews


def test_a_finished_interview_records_its_finishing_run_and_ratings_link_to_it(fake_app) -> None:
    job_id = applications.add_job(POSTING).job_id
    assert interview.start(job_id).ok
    interview.rate(job_id, 1)  # mid-interview: nothing is saved yet to point at
    assert interview.answer(job_id, LONG_ANSWER).ok
    assert interview.end_early(job_id).ok

    interview.rate(job_id, -1)

    with repo.session_scope() as session:
        [saved] = session.exec(select(InterviewSession)).all()
    model = get_settings().default_model
    assert (saved.model, saved.provider, saved.gateway) == (
        model,
        model.split("/")[0],
        "openrouter",
    )
    assert saved.prompt_release == registry.release_label() and len(saved.run_id) == 32
    # Only the prompts of the run that finished it (the summary). The questions and the
    # answer feedback ran in earlier actions and are not claimed here.
    assert json.loads(saved.prompt_versions_json) == {
        "interview_summary": registry.prompt_version("interview_summary")
    }
    assert [(f.rating, f.interview_session_id, f.draft_id) for f in _feedback()] == [
        (1, None, None),
        (-1, saved.id, None),
    ]
