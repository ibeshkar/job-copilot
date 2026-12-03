# What: the principal journey through the API, end to end and offline: upload a synthetic CV,
#       add a job from pasted text, analyse the fit, review the evidence, correct one claim,
#       get the drafts, edit them (a new revision), approve that revision, restart the
#       server, and find everything exactly as it was without another model call.
# Why: this is the vertical slice the web app is built on (Job-Copilot-Production-Review.md
#      §5). Only the model and the embeddings are scripted; routers, services, graphs,
#      checkpoints, the database and the knowledge base are the real ones.

from tests.api_helpers import API, CV_FILES, PROFILE, api  # noqa: F401
from tests.graph_fakes import POSTING, UNSUPPORTED_CLAIM

CORRECTED_CLAIM = "Mentored two junior engineers on Python code reviews."


def test_principal_journey_survives_a_restart_without_new_model_calls(api) -> None:  # noqa: F811
    client = api.client

    # 1. First run: nothing is set up yet, and the API says which step comes next.
    onboarding = client.get(f"{API}/profile/onboarding").json()
    assert onboarding["is_ready"] is False and onboarding["next_step"] == "profile"

    # 2. Profile and a synthetic CV (an upload is a run with a line of progress per file).
    assert client.put(f"{API}/profile", json=PROFILE).status_code == 200
    upload = client.post(f"{API}/documents", files=CV_FILES)
    assert upload.status_code == 202
    report = upload.json()
    assert report["status"] == "succeeded" and report["kind"] == "ingest_documents"
    assert report["result"]["added"] == {"synthetic_cv.md": 1, "documind_project.md": 1}
    assert "Added synthetic_cv.md (1 chunks)" in report["progress"]
    assert client.get(f"{API}/profile/onboarding").json()["is_ready"] is True

    # 3. A job from pasted text: no model call, no download.
    calls_before = len(api.llm.calls)
    created = client.post(f"{API}/jobs", json={"text": POSTING})
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert created.json()["stage"] == "not_started"
    assert len(api.llm.calls) == calls_before

    # 4. Start the workflow: it pauses at the fit review.
    run = api.post_run(f"/jobs/{job_id}/workflow/start")
    assert run["status"] == "succeeded" and run["result"]["stage"] == "fit_review"
    assert any(line.startswith("Scored the fit") for line in run["progress"])

    # 5. The snapshot shows requirement ↔ evidence ↔ gaps, from the uploaded documents.
    snap = api.snapshot(job_id)
    assert snap["stage"] == "fit_review" and snap["pending"]["kind"] == "fit_review"
    fit = snap["fit"]
    by_text = {r["text"]: r for r in fit["requirements"]}
    python = by_text["Python"]
    assert python["status"] == "met"
    assert python["evidence"][0]["doc_name"] == "synthetic_cv.md"
    assert python["evidence"][0]["chunk_id"] == "synthetic_cv.md#0"
    assert "Python" in python["evidence"][0]["snippet"]
    assert by_text["Built a RAG chatbot"]["evidence"][0]["doc_name"] == "documind_project.md"
    gap = by_text["Kubernetes"]
    assert gap["status"] == "missing" and gap["evidence"] == []
    assert gap["honest_positioning"]  # a gap is named and positioned honestly, not invented
    assert fit["gaps"] == [gap["id"]] and fit["counts"]["missing"] == 1
    assert snap["latest_run"]["id"] == run["id"]

    # 6. Continue to the claim check: the pending decision lists the claims to decide.
    api.post_run(f"/jobs/{job_id}/workflow/fit-review", json={"action": "continue"})
    snap = api.snapshot(job_id)
    assert snap["stage"] == "claim_check" and snap["pending"]["kind"] == "claim_check"
    claims = {c["text"]: c for c in snap["claims"]}
    unsupported = claims[UNSUPPORTED_CLAIM]
    assert unsupported["supported"] is False and unsupported["evidence"] == []
    backed = [c for c in snap["claims"] if c["supported"]]
    assert backed and all(c["evidence"][0]["doc_name"] for c in backed)
    assert snap["pending"]["claim_ids"] == [c["id"] for c in snap["claims"]]

    # 7. Correct the claim the documents don't back, keep the backed ones, write the drafts.
    decisions = [{"id": c["id"], "action": "approve"} for c in backed]
    decisions.append({"id": unsupported["id"], "action": "edit", "text": CORRECTED_CLAIM})
    run = api.post_run(f"/jobs/{job_id}/workflow/claim-review", json={"decisions": decisions})
    assert run["status"] == "succeeded" and run["result"]["stage"] == "draft_review"
    snap = api.snapshot(job_id)
    decided = {c["id"]: c for c in snap["claims"]}
    assert decided[unsupported["id"]]["user_decision"] == "edited"
    assert decided[unsupported["id"]]["text"] == CORRECTED_CLAIM
    assert snap["new_facts"] == [CORRECTED_CLAIM]  # the user vouched for it: remembered
    first = snap["current_draft"]
    assert first["version"] == 1 and first["is_user_edited"] is False
    assert CORRECTED_CLAIM in first["cover_letter"]["body_paragraphs"]
    assert UNSUPPORTED_CLAIM not in str(first)
    assert snap["pending"] == {
        **snap["pending"],
        "kind": "draft_review",
        "revision_id": first["revision_id"],
    }
    assert snap["fact_check"]["status"] == "passed"
    assert snap["approval"]["status"] == "none"

    # 8. Edit the draft: a NEW revision; the first one is unchanged.
    letter = dict(first["cover_letter"])
    letter["body_paragraphs"] = [*letter["body_paragraphs"], "I can start in January."]
    saved = client.post(
        f"{API}/jobs/{job_id}/drafts",
        json={
            "base_revision_id": first["revision_id"],
            "cv_bullets": first["cv_bullets"],
            "cover_letter": letter,
        },
    )
    assert saved.status_code == 201, saved.text
    second = saved.json()["revision"]
    assert saved.json()["saved"] is True
    assert second["revision_id"] != first["revision_id"] and second["version"] == 2
    assert second["is_user_edited"] is True
    unchanged = client.get(f"{API}/jobs/{job_id}/drafts/{first['revision_id']}").json()
    assert unchanged["cover_letter"] == first["cover_letter"]

    # 9. Accept: the approval is bound to the revision that was reviewed (the edited one).
    stale = client.post(
        f"{API}/jobs/{job_id}/workflow/draft-review",
        json={"action": "accept", "revision_id": first["revision_id"]},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    run = api.post_run(
        f"/jobs/{job_id}/workflow/draft-review",
        json={"action": "accept", "revision_id": second["revision_id"]},
    )
    assert run["status"] == "succeeded" and run["result"]["stage"] == "finished"
    snap = api.snapshot(job_id)
    assert snap["stage"] == "finished" and snap["pending"] is None
    assert snap["approval"]["status"] == "approved"
    assert snap["approval"]["approved_revision_id"] == second["revision_id"]
    assert snap["current_draft"]["revision_id"] == second["revision_id"]
    assert [r["version"] for r in snap["revisions"]] == [2, 1]
    assert snap["can"]["export_final"] is True and snap["can"]["mark_applied"] is True

    # 10. Restart the server on the same data: the same snapshot, and no model was called.
    before = api.snapshot(job_id)
    calls = len(api.llm.calls)
    client = api.restart()
    after = api.snapshot(job_id)
    assert after == before
    assert client.get(f"{API}/jobs/{job_id}").json()["stage"] == "finished"
    assert len(api.llm.calls) == calls

    # 11. The approved revision can be exported as final and used to mark the job applied.
    final = client.get(
        f"{API}/jobs/{job_id}/drafts/{second['revision_id']}/export",
        params={"format": "pdf", "final": "true"},
    )
    assert final.status_code == 200 and final.content.startswith(b"%PDF")
    applied = client.post(f"{API}/jobs/{job_id}/apply", json={"revision_id": second["revision_id"]})
    assert applied.status_code == 200 and applied.json()["applied"] is True
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "applied"
