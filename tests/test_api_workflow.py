# What: tests for the application journey endpoints: the snapshot, the runs that move the
#       workflow on, validation before a run starts, idempotency, failures and retry, draft
#       revisions and approval, export, ratings, company research and the salary estimate.
# Why: every step that calls the model costs money and may be interrupted. These tests pin
#      that a wrong request is refused before any run or model call, that a repeated request
#      returns the same run, that a failure says which step failed and how to continue, and
#      that an approval is bound to one draft revision and checked on the server.

from datetime import UTC, datetime

from app.agent.state import (
    CompanyBrief,
    Drafts,
    JobPostingExtraction,
    RequirementList,
    SalaryEstimate,
)
from app.config import get_settings
from app.db import repo
from app.db.models import Run
from app.identity import LOCAL_USER, use_user
from app.services import applications, company, salary
from app.tools.company import WebResult
from app.utils.errors import LLMServiceError
from tests.api_helpers import API, api  # noqa: F401
from tests.graph_fakes import EXTRACTION, POSTING, REQUIREMENTS, answer_drafts

LISTING_URL = "https://boards.example.com/listing/991"
TYPED_URL = "https://jobs.example.com/postings/42"


def _calls(api, schema: type) -> int:  # noqa: F811
    return api.llm.schemas_called().count(schema.__name__)


def _letter(draft: dict, **changes) -> dict:
    return {**draft["cover_letter"], **changes}


def _edit(api, job_id: int, base: dict, paragraphs: list[str]):  # noqa: F811
    return api.client.post(
        f"{API}/jobs/{job_id}/drafts",
        json={
            "base_revision_id": base["revision_id"],
            "cv_bullets": base["cv_bullets"],
            "cover_letter": _letter(base, body_paragraphs=paragraphs),
        },
    )


# ---------------------------------------------------------------- start, checks, idempotency


def test_start_is_refused_before_setup_without_a_run_or_a_model_call(api) -> None:  # noqa: F811
    job_id = api.add_job()

    response = api.client.post(f"{API}/jobs/{job_id}/workflow/start")

    error = response.json()["error"]
    assert response.status_code == 409 and error["code"] == "setup_incomplete"
    assert "profile" in error["message"]
    snap = api.snapshot(job_id)
    assert snap["stage"] == "not_started" and snap["latest_run"] is None
    assert snap["can"]["start"] is True and api.llm.calls == []


def test_the_same_idempotency_key_returns_the_same_run_and_pays_once(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.add_job()
    headers = {"Idempotency-Key": "start-click-1"}

    first = api.post_run(f"/jobs/{job_id}/workflow/start", headers=headers)
    calls = len(api.llm.calls)
    again = api.post_run(f"/jobs/{job_id}/workflow/start", headers=headers)

    assert first["status"] == "succeeded" and first["deduplicated"] is False
    assert again["id"] == first["id"] and again["deduplicated"] is True
    assert len(api.llm.calls) == calls and _calls(api, JobPostingExtraction) == 1
    # Without the key, the same request is checked against the state as it is now.
    late = api.client.post(f"{API}/jobs/{job_id}/workflow/start")
    assert late.status_code == 409 and late.json()["error"]["code"] == "conflict"
    # The key is bound to the action: the same value on another action is a new request.
    other = api.post_run(
        f"/jobs/{job_id}/workflow/fit-review", headers=headers, json={"action": "continue"}
    )
    assert other["id"] != first["id"] and other["kind"] == "fit_review"


def test_a_repeated_claim_review_writes_the_drafts_once(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_claim_check()
    claims = api.snapshot(job_id)["claims"]
    body = {"decisions": [{"id": c["id"], "action": "approve"} for c in claims if c["supported"]]}
    headers = {"Idempotency-Key": "write-drafts-1"}

    first = api.post_run(f"/jobs/{job_id}/workflow/claim-review", headers=headers, json=body)
    again = api.post_run(f"/jobs/{job_id}/workflow/claim-review", headers=headers, json=body)

    assert again["id"] == first["id"] and _calls(api, Drafts) == 1
    assert [r["version"] for r in api.snapshot(job_id)["revisions"]] == [1]


def test_decisions_are_validated_before_any_run_starts(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()
    client = api.client
    calls = len(api.llm.calls)

    no_text = client.post(
        f"{API}/jobs/{job_id}/workflow/fit-review", json={"action": "add_context"}
    )
    assert no_text.status_code == 422 and "text" in no_text.json()["error"]["fields"]
    bad_action = client.post(f"{API}/jobs/{job_id}/workflow/fit-review", json={"action": "maybe"})
    assert bad_action.status_code == 422 and "action" in bad_action.json()["error"]["fields"]
    wrong_step = client.post(f"{API}/jobs/{job_id}/workflow/claim-review", json={"decisions": []})
    assert wrong_step.status_code == 409
    assert wrong_step.json()["error"]["code"] == "not_waiting"

    api.post_run(f"/jobs/{job_id}/workflow/fit-review", json={"action": "continue"})
    calls = len(api.llm.calls)
    claims = api.snapshot(job_id)["claims"]
    unknown = client.post(
        f"{API}/jobs/{job_id}/workflow/claim-review",
        json={"decisions": [{"id": "C99", "action": "approve"}]},
    )
    assert unknown.status_code == 422 and "decisions.C99" in unknown.json()["error"]["fields"]
    none_kept = client.post(
        f"{API}/jobs/{job_id}/workflow/claim-review",
        json={"decisions": [{"id": c["id"], "action": "reject"} for c in claims]},
    )
    assert none_kept.status_code == 422 and "decisions" in none_kept.json()["error"]["fields"]
    bad_edit = client.post(
        f"{API}/jobs/{job_id}/workflow/claim-review",
        json={"decisions": [{"id": claims[0]["id"], "action": "edit", "text": "ok"}]},
    )
    assert bad_edit.status_code == 422
    assert f"decisions.{claims[0]['id']}" in bad_edit.json()["error"]["fields"]
    no_section = client.post(
        f"{API}/jobs/{job_id}/workflow/draft-review",
        json={"action": "regenerate", "revision_id": "x"},
    )
    assert no_section.status_code == 422

    snap = api.snapshot(job_id)
    assert snap["stage"] == "claim_check" and len(api.llm.calls) == calls
    assert snap["latest_run"]["kind"] == "fit_review"  # no run was created by the refusals


def test_a_decision_is_refused_while_another_step_is_running(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()
    with repo.session_scope() as session:
        session.add(
            Run(
                id="working",
                user_id=1,
                kind="analyse_fit",
                subject=f"job:{job_id}",
                status="running",
            )
        )

    decision = api.client.post(f"{API}/jobs/{job_id}/workflow/fit-review", json={"action": "stop"})
    assert decision.status_code == 409 and decision.json()["error"]["code"] == "busy"
    assert decision.json()["error"]["retryable"] is True
    assert api.snapshot(job_id)["latest_run"]["status"] == "running"
    assert api.snapshot(job_id)["stage"] == "fit_review"  # the decision was not applied


def test_fit_review_stop_and_add_context(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()

    run = api.post_run(
        f"/jobs/{job_id}/workflow/fit-review",
        json={"action": "add_context", "text": "I ran Kubernetes clusters at my last job."},
    )
    snap = api.snapshot(job_id)
    assert run["status"] == "succeeded" and snap["stage"] == "fit_review"
    assert snap["fit"]["extra_context"] == "I ran Kubernetes clusters at my last job."
    assert snap["review_action"] == "add_context"

    api.post_run(f"/jobs/{job_id}/workflow/fit-review", json={"action": "stop"})
    snap = api.snapshot(job_id)
    assert snap["stage"] == "finished" and snap["review_action"] == "stop"
    assert snap["claims"] == [] and snap["current_draft"] is None
    assert snap["can"]["edit_drafts"] is False


# ---------------------------------------------------------------- failures and retry


def test_an_outage_names_the_failed_step_and_retry_continues_from_there(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.add_job()

    def busy(_messages):
        raise LLMServiceError("503 from provider")

    api.llm.responders[RequirementList] = busy
    run = api.post_run(f"/jobs/{job_id}/workflow/start")

    assert run["status"] == "failed" and run["retryable"] is True
    assert run["error_code"] == "ai_service_unavailable"
    assert "503" not in run["error_message"]
    snap = api.snapshot(job_id)
    failure = snap["last_failure"]
    assert snap["stage"] == "interrupted" and snap["can"]["retry"] is True
    assert failure["run_id"] == run["id"] and failure["error_code"] == "ai_service_unavailable"
    assert failure["failed_step"] == "Extracting the requirements"
    assert "Posting read" in failure["preserved"]
    assert (failure["retry_action"], failure["retry_safe"]) == ("retry", True)
    assert snap["posting"]["title"] == "Junior AI Engineer"  # the finished step is kept

    api.llm.responders[RequirementList] = REQUIREMENTS  # the service is back
    retried = api.post_run(f"/jobs/{job_id}/workflow/retry")

    assert retried["status"] == "succeeded" and retried["kind"] == "retry"
    snap = api.snapshot(job_id)
    assert snap["stage"] == "fit_review" and snap["last_failure"] is None
    assert _calls(api, JobPostingExtraction) == 1  # the posting was not read a second time
    nothing = api.client.post(f"{API}/jobs/{job_id}/workflow/retry")
    assert nothing.status_code == 409 and nothing.json()["error"]["code"] == "not_waiting"


def test_a_rejected_posting_keeps_the_card_and_can_be_restarted(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.add_job()
    api.llm.responders[JobPostingExtraction] = EXTRACTION.model_copy(
        update={"is_job_posting": False}
    )

    run = api.post_run(f"/jobs/{job_id}/workflow/start")

    assert run["status"] == "failed" and run["error_code"] == "input_blocked"
    assert "doesn't look like a job posting" in run["error_message"]
    snap = api.snapshot(job_id)
    assert snap["stage"] == "failed" and snap["errors"] == [run["error_message"]]
    assert snap["last_failure"]["retry_action"] == "restart"
    assert snap["last_failure"]["retry_safe"] is False and snap["can"]["restart"] is True
    again = api.client.post(f"{API}/jobs/{job_id}/workflow/start")
    assert again.status_code == 409  # a plain start doesn't silently run it again

    api.llm.responders[JobPostingExtraction] = EXTRACTION
    restarted = api.post_run(f"/jobs/{job_id}/workflow/start", json={"restart": True})
    assert restarted["status"] == "succeeded"
    assert api.snapshot(job_id)["stage"] == "fit_review"


def test_a_run_cut_off_by_a_restart_shows_as_interrupted_and_retryable(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()
    with repo.session_scope() as session:
        session.add(
            Run(
                id="cutoff", user_id=1, kind="fit_review", subject=f"job:{job_id}", status="running"
            )
        )

    api.restart()  # startup marks runs of the old process as interrupted

    snap = api.snapshot(job_id)
    assert snap["latest_run"]["status"] == "interrupted"
    failure = snap["last_failure"]
    assert failure["error_code"] == "interrupted" and failure["retryable"] is True
    # The review is still open, so the safe way on is to submit the decision again.
    assert (failure["retry_action"], failure["retry_safe"]) == ("resubmit", True)
    run = api.post_run(f"/jobs/{job_id}/workflow/fit-review", json={"action": "continue"})
    assert run["status"] == "succeeded" and api.snapshot(job_id)["last_failure"] is None


# ---------------------------------------------------------------- links are fetched only if typed


def test_a_typed_link_is_downloaded_once_when_the_analysis_starts(api) -> None:  # noqa: F811
    api.set_up()
    fetched: list[str] = []
    api.deps.fetch_url = lambda url: fetched.append(url) or POSTING
    created = api.client.post(f"{API}/jobs", json={"url": TYPED_URL})
    job_id = created.json()["id"]
    assert fetched == []  # creating the card downloads nothing

    run = api.post_run(f"/jobs/{job_id}/workflow/start")

    assert run["status"] == "succeeded" and fetched == [TYPED_URL]
    job = api.client.get(f"{API}/jobs/{job_id}").json()
    assert job["url"] == TYPED_URL and job["posting"]["source_url"] == TYPED_URL


def test_a_discovered_listing_link_is_never_downloaded(api, monkeypatch) -> None:  # noqa: F811
    """A card saved from job discovery carries the listing's link, which the user never
    typed. No API path may download it: not start, not retry after a failure, not restart."""
    api.set_up()

    def no_fetch(url):
        raise AssertionError(f"The server tried to download {url}")

    def no_legacy_retry(*_args, **_kwargs):
        raise AssertionError("The API reached applications.retry_analysis")

    api.deps.fetch_url = no_fetch
    monkeypatch.setattr(applications, "retry_analysis", no_legacy_retry)
    with use_user(LOCAL_USER), repo.session_scope() as session:
        with_text = repo.create_job(session, title="AI Engineer", company="Acme", url=LISTING_URL)
        repo.update_job(session, with_text.id, raw_text=POSTING, listing_id=991)
        without_text = repo.create_job(session, title="Ghost", company="Acme", url=LISTING_URL)
        repo.update_job(session, without_text.id, listing_id=992)

    # 1. No text on the card: nothing to analyse, and the link is not a substitute.
    empty = api.post_run(f"/jobs/{without_text.id}/workflow/start")
    assert empty["status"] == "failed" and empty["error_code"] == "invalid_input"
    assert "no posting text" in empty["error_message"]
    retried = api.post_run(f"/jobs/{without_text.id}/workflow/retry")
    assert retried["status"] == "failed" and retried["error_code"] == "invalid_input"

    # 2. A failure before the first saved step, then retry: still the text, never the link.
    def down(_messages):
        raise LLMServiceError("503")

    api.llm.responders[JobPostingExtraction] = down
    failed = api.post_run(f"/jobs/{with_text.id}/workflow/start")
    assert failed["status"] == "failed"
    api.llm.responders[JobPostingExtraction] = EXTRACTION
    again = api.post_run(f"/jobs/{with_text.id}/workflow/retry")
    assert again["status"] == "succeeded"

    # 3. Retry on a card that never ran (no saved step at all): the text again.
    with use_user(LOCAL_USER), repo.session_scope() as session:
        fresh = repo.create_job(session, title="ML Engineer", company="Acme", url=LISTING_URL)
        repo.update_job(session, fresh.id, raw_text=POSTING, listing_id=993)
    direct = api.post_run(f"/jobs/{fresh.id}/workflow/retry")
    assert direct["status"] == "succeeded"
    assert api.snapshot(fresh.id)["stage"] == "fit_review"

    snap = api.snapshot(with_text.id)
    assert snap["stage"] == "fit_review" and snap["posting"]["source_url"] == LISTING_URL
    job = api.client.get(f"{API}/jobs/{with_text.id}").json()
    assert job["url"] == LISTING_URL and job["listing_id"] == 991  # the link stays on the card


# ---------------------------------------------------------------- drafts, approval, export


def test_regenerating_a_section_gives_a_new_revision_to_review(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_draft_review()
    first = api.snapshot(job_id)["current_draft"]

    def shorter(messages) -> Drafts:
        drafts = answer_drafts(messages)
        drafts.cover_letter.body_paragraphs = drafts.cover_letter.body_paragraphs[:1]
        return drafts

    api.llm.responders[Drafts] = shorter
    run = api.post_run(
        f"/jobs/{job_id}/workflow/draft-review",
        json={
            "action": "regenerate",
            "revision_id": first["revision_id"],
            "section": "cover_letter",
            "instruction": "shorter",
        },
    )

    snap = api.snapshot(job_id)
    assert run["status"] == "succeeded" and snap["stage"] == "draft_review"
    second = snap["current_draft"]
    assert second["version"] == 2 and second["revision_id"] != first["revision_id"]
    assert len(second["cover_letter"]["body_paragraphs"]) == 1
    assert second["cv_bullets"] == first["cv_bullets"]  # the other section is kept
    assert snap["pending"]["revision_id"] == second["revision_id"]
    assert second["provenance"]["run_action"] == "redraft"
    assert snap["approval"]["status"] == "none"  # nothing is approved before "accept"


def test_accepting_with_edits_approves_the_edited_revision(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_draft_review()
    first = api.snapshot(job_id)["current_draft"]
    edited = {
        "cv_bullets": ["- Built a RAG chatbot with LangChain and ChromaDB.", "  ", "• Python"],
        "cover_letter": _letter(first, subject="Application: AI Engineer"),
    }

    bad = api.client.post(
        f"{API}/jobs/{job_id}/workflow/draft-review",
        json={
            "action": "accept",
            "revision_id": first["revision_id"],
            "edited": {"cv_bullets": [], "cover_letter": _letter(first, body_paragraphs=[])},
        },
    )
    assert bad.status_code == 422
    assert {"cv_bullets", "body_paragraphs"} <= set(bad.json()["error"]["fields"])

    run = api.post_run(
        f"/jobs/{job_id}/workflow/draft-review",
        json={"action": "accept", "revision_id": first["revision_id"], "edited": edited},
    )

    snap = api.snapshot(job_id)
    current = snap["current_draft"]
    assert run["status"] == "succeeded" and snap["stage"] == "finished"
    assert current["is_user_edited"] is True and current["version"] == 2
    # Bullet marks and empty lines are cleaned on the server.
    assert current["cv_bullets"] == ["Built a RAG chatbot with LangChain and ChromaDB.", "Python"]
    assert current["cover_letter"]["subject"] == "Application: AI Engineer"
    assert snap["approval"]["approved_revision_id"] == current["revision_id"]
    assert [r["approved"] for r in snap["revisions"]] == [True, False]


def test_editing_after_approval_needs_a_new_review_before_export_or_apply(api) -> None:  # noqa: F811
    api.set_up()
    client = api.client
    job_id = api.to_finished()
    approved = api.snapshot(job_id)["current_draft"]
    assert api.snapshot(job_id)["approval"]["status"] == "approved"

    unchanged = _edit(api, job_id, approved, approved["cover_letter"]["body_paragraphs"])
    assert unchanged.status_code == 201 and unchanged.json()["saved"] is False
    assert unchanged.json()["revision"]["revision_id"] == approved["revision_id"]

    saved = _edit(api, job_id, approved, ["I would love to join Lumen Health."])
    edited = saved.json()["revision"]
    assert saved.json()["saved"] is True and edited["version"] == approved["version"] + 1
    assert saved.json()["approval"]["status"] == "needs_review"

    snap = api.snapshot(job_id)
    assert snap["approval"]["status"] == "needs_review"
    assert snap["approval"]["approved_revision_id"] == approved["revision_id"]
    assert snap["approval"]["current_revision_id"] == edited["revision_id"]
    assert (snap["can"]["export_final"], snap["can"]["mark_applied"]) == (False, False)
    assert snap["can"]["approve"] is True

    # Everything that relies on the approval is refused, for the old and the new revision.
    for revision in (approved, edited):
        final = client.get(
            f"{API}/jobs/{job_id}/drafts/{revision['revision_id']}/export",
            params={"final": "true"},
        )
        assert final.status_code == 409, revision["version"]
        assert final.json()["error"]["code"] == "approval_required"
        applied = client.post(
            f"{API}/jobs/{job_id}/apply", json={"revision_id": revision["revision_id"]}
        )
        assert applied.status_code == 409
        assert applied.json()["error"]["code"] == "approval_required"
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "saved"

    # A working copy of any revision can still be downloaded.
    copy = client.get(f"{API}/jobs/{job_id}/drafts/{edited['revision_id']}/export")
    assert copy.status_code == 200 and copy.content.startswith(b"%PDF")

    # Only the newest revision can be approved; an edit on a stale base is refused.
    old = client.post(f"{API}/jobs/{job_id}/drafts/{approved['revision_id']}/approve")
    assert old.status_code == 409 and old.json()["error"]["code"] == "stale_revision"
    stale_edit = _edit(api, job_id, approved, ["Written in an old tab."])
    assert stale_edit.status_code == 409
    assert stale_edit.json()["error"]["code"] == "stale_revision"

    now = client.post(f"{API}/jobs/{job_id}/drafts/{edited['revision_id']}/approve").json()
    assert now["status"] == "approved" and now["approved_revision_id"] == edited["revision_id"]
    word = client.get(
        f"{API}/jobs/{job_id}/drafts/{edited['revision_id']}/export",
        params={"final": "true", "format": "docx"},
    )
    assert word.status_code == 200 and word.content.startswith(b"PK")
    assert word.headers["x-export-fallback"] == "false"
    assert "CoverLetter_" in word.headers["content-disposition"]
    applied = client.post(f"{API}/jobs/{job_id}/apply", json={"revision_id": edited["revision_id"]})
    assert applied.json()["applied"] is True
    history = client.get(f"{API}/jobs/{job_id}/history").json()
    assert history[0]["reason"] == f"You applied with cover letter version {edited['version']}"

    revoked = client.delete(f"{API}/jobs/{job_id}/approval").json()
    assert revoked["status"] == "none"


def test_revisions_are_immutable_and_readable(api) -> None:  # noqa: F811
    api.set_up()
    client = api.client
    job_id = api.to_finished()
    first = api.snapshot(job_id)["current_draft"]
    _edit(api, job_id, first, ["A completely new letter."])

    listed = client.get(f"{API}/jobs/{job_id}/drafts").json()
    assert [r["version"] for r in listed] == [2, 1]
    assert listed[1]["cover_letter"] == first["cover_letter"]  # the first revision is unchanged
    assert listed[1]["provenance"]["prompt_versions"]  # an AI draft records what produced it
    assert listed[0]["provenance"]["model"] is None  # a user edit has no model of its own

    text = client.get(f"{API}/jobs/{job_id}/drafts/{first['revision_id']}/text").json()["text"]
    assert "CV BULLETS" in text and "COVER LETTER" in text
    preview = client.post(
        f"{API}/jobs/{job_id}/drafts/preview",
        json={"cover_letter": _letter(first, body_paragraphs=["Hello."])},
    ).json()
    kinds = [b["kind"] for b in preview["blocks"]]
    assert kinds[0] == "name" and "body" in kinds and preview["layout"]["body_pt"] == 11.0
    missing = client.get(f"{API}/jobs/{job_id}/drafts/{'f' * 32}")
    assert missing.status_code == 404


def test_an_edit_teaches_a_style_rule_that_can_be_undone(api) -> None:  # noqa: F811
    api.set_up()
    client = api.client
    job_id = api.to_finished()
    current = api.snapshot(job_id)["current_draft"]
    paragraphs = current["cover_letter"]["body_paragraphs"]

    # The scripted style learner bans every long word the user deleted.
    saved = _edit(api, job_id, current, [p.replace("LangChain", "tools") for p in paragraphs])

    learn = saved.json()["learn_run"]
    assert learn["status"] == "succeeded" and learn["kind"] == "learn_style"
    rules = learn["result"]["rules"]
    assert [r["rule"] for r in rules] == ["Avoid the word 'langchain'"]
    snap = api.snapshot(job_id)
    assert snap["learned_rules"] == rules
    memory = client.get(f"{API}/insights/memory").json()
    assert [r["rule"] for r in memory["style_rules"]] == ["Avoid the word 'langchain'"]
    assert memory["style_rules"][0]["source"] == "edit_diff"

    undone = client.post(f"{API}/insights/style-rules/{rules[0]['key']}/undo")
    assert undone.status_code == 204
    assert api.snapshot(job_id)["learned_rules"] == []


def test_ratings_are_bound_to_the_revision_and_complaints_teach_a_rule(api) -> None:  # noqa: F811
    api.set_up()
    client = api.client
    job_id = api.to_finished()
    revision = api.snapshot(job_id)["current_draft"]["revision_id"]
    path = f"{API}/jobs/{job_id}/drafts/{revision}/ratings"

    up = client.post(path, json={"target": "bullets", "rating": 1})
    assert up.status_code == 201 and up.json()["learn_run"] is None
    assert up.json()["rating"]["revision_id"] == revision
    first = client.post(path, json={"target": "letter", "rating": -1, "comment": "Too formal"})
    assert first.json()["learn_run"] is None  # one complaint is not a pattern yet
    second = client.post(path, json={"target": "letter", "rating": -1, "comment": "Too formal!"})
    assert second.json()["learn_run"]["kind"] == "learn_style"
    assert second.json()["learn_run"]["status"] == "succeeded"

    listed = client.get(f"{API}/jobs/{job_id}/ratings").json()
    assert [(r["target"], r["rating"]) for r in listed] == [
        ("letter", -1),
        ("letter", -1),
        ("bullets", 1),
    ]
    assert {r["revision_id"] for r in listed} == {revision}

    bad = client.post(path, json={"target": "letter", "rating": 5})
    assert bad.status_code == 422 and "rating" in bad.json()["error"]["fields"]
    long = client.post(path, json={"target": "letter", "rating": -1, "comment": "x" * 400})
    assert long.status_code == 422 and "comment" in long.json()["error"]["fields"]
    unknown = client.post(
        f"{API}/jobs/{job_id}/drafts/{'e' * 32}/ratings", json={"target": "letter", "rating": 1}
    )
    assert unknown.status_code == 404


# ---------------------------------------------------------------- two users


def test_user_b_cannot_read_or_drive_user_a_workflow(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_finished()
    before = api.snapshot(job_id)
    revision = before["current_draft"]
    run_id = before["latest_run"]["id"]
    bob = api.second_user()
    api.set_up(bob)
    calls = len(api.llm.calls)
    rev = revision["revision_id"]
    draft_body = {
        "base_revision_id": rev,
        "cv_bullets": ["Stolen"],
        "cover_letter": _letter(revision, body_paragraphs=["Stolen."]),
    }

    attempts = [
        bob.get(f"{API}/jobs/{job_id}/workflow"),
        bob.post(f"{API}/jobs/{job_id}/workflow/start"),
        bob.post(f"{API}/jobs/{job_id}/workflow/start", json={"restart": True}),
        bob.post(f"{API}/jobs/{job_id}/workflow/retry"),
        bob.post(f"{API}/jobs/{job_id}/workflow/fit-review", json={"action": "stop"}),
        bob.post(f"{API}/jobs/{job_id}/workflow/claim-review", json={"decisions": []}),
        bob.post(
            f"{API}/jobs/{job_id}/workflow/draft-review",
            json={"action": "accept", "revision_id": rev},
        ),
        bob.get(f"{API}/jobs/{job_id}/drafts"),
        bob.post(f"{API}/jobs/{job_id}/drafts", json=draft_body),
        bob.post(
            f"{API}/jobs/{job_id}/drafts/preview", json={"cover_letter": draft_body["cover_letter"]}
        ),
        bob.get(f"{API}/jobs/{job_id}/drafts/{rev}"),
        bob.get(f"{API}/jobs/{job_id}/drafts/{rev}/text"),
        bob.get(f"{API}/jobs/{job_id}/drafts/{rev}/export"),
        bob.get(f"{API}/jobs/{job_id}/drafts/{rev}/export", params={"final": "true"}),
        bob.post(f"{API}/jobs/{job_id}/drafts/{rev}/approve"),
        bob.delete(f"{API}/jobs/{job_id}/approval"),
        bob.post(
            f"{API}/jobs/{job_id}/drafts/{rev}/ratings", json={"target": "letter", "rating": 1}
        ),
        bob.get(f"{API}/jobs/{job_id}/ratings"),
        bob.post(f"{API}/jobs/{job_id}/apply", json={"revision_id": rev}),
        bob.get(f"{API}/jobs/{job_id}/company"),
        bob.post(f"{API}/jobs/{job_id}/company/research"),
        bob.get(f"{API}/jobs/{job_id}/salary"),
        bob.post(f"{API}/jobs/{job_id}/salary/estimate"),
        bob.get(f"{API}/runs/{run_id}"),
    ]
    for response in attempts:
        assert response.status_code == 404, f"{response.request.method} {response.request.url}"
        assert response.json()["error"]["code"] == "not_found"

    # Bob's own job (another id) can't be combined with Alice's revision either.
    bob_job = api.to_finished(bob)
    crossed = [
        bob.get(f"{API}/jobs/{bob_job}/drafts/{rev}"),
        bob.get(f"{API}/jobs/{bob_job}/drafts/{rev}/export"),
        bob.post(f"{API}/jobs/{bob_job}/drafts/{rev}/approve"),
        bob.post(f"{API}/jobs/{bob_job}/apply", json={"revision_id": rev}),
        bob.post(f"{API}/jobs/{bob_job}/drafts", json=draft_body),
    ]
    assert [r.status_code for r in crossed] == [404] * len(crossed)

    assert api.snapshot(job_id) == before  # nothing of Alice's changed
    assert api.client.get(f"{API}/jobs/{job_id}/ratings").json() == []
    assert len(api.llm.calls) > calls  # (Bob's own workflow did run)


# ---------------------------------------------------------------- company and salary

BRIEF = CompanyBrief(
    summary="Lumen Health builds AI for clinics.",
    products=["Clinic assistant"],
    tech_stack=["Python"],
    culture=["Remote-friendly"],
    talking_points=["Their clinic assistant"],
)
SOURCES = [WebResult("About Lumen", "https://lumen.example/about", "<b>AI</b> for clinics.")]


def test_company_research_runs_once_and_is_read_from_the_saved_brief(api, monkeypatch) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()
    searches: list[tuple] = []
    monkeypatch.setattr(
        company, "search_company", lambda name, focus: searches.append((name, focus)) or SOURCES
    )
    monkeypatch.setattr(company, "search_news", lambda name, today: [])
    monkeypatch.setattr(company, "get_llm", lambda: api.llm)
    api.llm.responders[CompanyBrief] = BRIEF
    client = api.client

    empty = client.get(f"{API}/jobs/{job_id}/company").json()
    assert empty == {"research": None, "available": True, "company_known": True, "latest_run": None}

    headers = {"Idempotency-Key": "research-1"}
    body = {"focus": "tech stack"}
    run = api.post_run(f"/jobs/{job_id}/company/research", headers=headers, json=body)
    again = api.post_run(f"/jobs/{job_id}/company/research", headers=headers, json=body)

    assert run["status"] == "succeeded" and again["id"] == run["id"]
    assert searches == [("Lumen Health", "tech stack")]  # one paid search
    state = client.get(f"{API}/jobs/{job_id}/company").json()
    assert state["research"]["brief"]["summary"] == "Lumen Health builds AI for clinics."
    assert state["research"]["focus"] == "tech stack"
    # Web text is passed on as plain text; the client renders it as text.
    assert state["research"]["sources"][0]["content"] == "<b>AI</b> for clinics."
    assert state["latest_run"]["id"] == run["id"]

    long_focus = client.post(f"{API}/jobs/{job_id}/company/research", json={"focus": "x" * 300})
    assert long_focus.status_code == 422 and "focus" in long_focus.json()["error"]["fields"]


def test_company_research_needs_a_company_name_and_web_search(api, monkeypatch) -> None:  # noqa: F811
    job_id = api.add_job()  # not analysed: the company is not known yet

    unnamed = api.client.post(f"{API}/jobs/{job_id}/company/research")
    assert unnamed.status_code == 409 and "name" in unnamed.json()["error"]["message"]

    # Settings would fall back to the developer's .env, so remove the key on the object.
    monkeypatch.setattr(get_settings(), "tavily_api_key", None)
    state = api.client.get(f"{API}/jobs/{job_id}/company").json()
    assert state["available"] is False
    for path in ("company/research", "salary/estimate"):
        refused = api.client.post(f"{API}/jobs/{job_id}/{path}")
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "feature_unavailable"


def test_salary_estimate_is_a_run_and_sources_are_split(api, monkeypatch) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_fit_review()
    point = {"amount": 55000, "currency": "EUR", "period": "yearly", "basis": "gross"}
    point |= {"role": "AI Engineer", "location": "Berlin"}
    estimate = SalaryEstimate(
        status="ok",
        low=50000,
        typical=55000,
        high=60000,
        confidence="medium",
        data_points=[
            {"point": {**point, "source_url": "https://pay.example/a"}, "yearly_gross": 55000},
            {
                "point": {**point, "source_url": "https://pay.example/b"},
                "dropped_reason": "outlier",
            },
            {"point": {**point, "source_url": "job posting"}, "from_posting": True},
        ],
        estimated_at=datetime(2026, 11, 1, tzinfo=UTC),
    )

    def fake_estimate(job: int) -> SalaryEstimate:
        with repo.session_scope() as session:
            repo.save_salary_estimate(session, job, estimate.model_dump_json())
        return estimate

    monkeypatch.setattr(salary, "estimate_for_job", fake_estimate)

    run = api.post_run(f"/jobs/{job_id}/salary/estimate")

    state = api.client.get(f"{API}/jobs/{job_id}/salary").json()
    assert run["status"] == "succeeded" and run["kind"] == "estimate_salary"
    assert (state["estimate"]["low"], state["estimate"]["high"]) == (50000, 60000)
    assert [s["point"]["source_url"] for s in state["used_sources"]] == ["https://pay.example/a"]
    assert [s["dropped_reason"] for s in state["dropped_sources"]] == ["outlier"]
    assert state["disclaimer"] and state["available"] is True
    card = api.client.get(f"{API}/jobs/{job_id}").json()
    assert card["salary"] == {
        "status": "ok",
        "currency": "EUR",
        "low": 50000,
        "typical": 55000,
        "high": 60000,
    }


# ---------------------------------------------------------------- real background threads


def test_a_background_run_works_as_the_user_who_started_it(api, monkeypatch) -> None:  # noqa: F811
    """With runs in worker threads (as in production) the request returns at once and the
    work happens later, in another thread, for the user who started it and nobody else."""
    from concurrent.futures import ThreadPoolExecutor

    from app.services import runs

    api.set_up()
    bob = api.second_user()
    api.set_up(bob)
    job_id = api.add_job()
    worker = ThreadPoolExecutor(max_workers=1)
    gate = worker.submit(lambda: None)  # (keeps the order: the run starts after the request)
    monkeypatch.setattr(runs, "_executor", worker)
    monkeypatch.setattr(get_settings(), "runs_inline", False)

    started = api.post_run(f"/jobs/{job_id}/workflow/start")
    gate.result(timeout=30)
    worker.submit(lambda: None).result(timeout=60)  # the single worker has finished the run
    worker.shutdown()

    assert started["status"] in ("queued", "running") and started["result"] is None
    done = api.client.get(f"{API}/runs/{started['id']}").json()
    assert done["status"] == "succeeded", done
    assert done["progress"][-1].startswith("Scored the fit")
    snap = api.snapshot(job_id)
    assert snap["stage"] == "fit_review" and snap["latest_run"]["id"] == started["id"]
    # Evidence came from the starter's own documents, and the run is invisible to Bob.
    assert snap["fit"]["requirements"][0]["evidence"][0]["doc_name"] == "synthetic_cv.md"
    assert bob.get(f"{API}/runs/{started['id']}").status_code == 404
    assert bob.get(f"{API}/jobs").json() == []
