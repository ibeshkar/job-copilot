# What: tests that the workflow snapshot (`GET /jobs/{id}/workflow`) carries the runtime
#       judge's per-statement fact check: every statement with its verdict, the check that
#       decided, the claims and evidence it was checked against, the judge's state, and the
#       "needs_review" status when the AI fact check gave no verdict.
# Why: the review screen must show claim ↔ evidence ↔ verdict and must never show a draft
#      nobody could check as "passed". Drafts saved before per-statement verdicts existed
#      must still load, with the old fields only.
# Used by: pytest.

from app.agent.state import CoverLetter, Drafts, SupportVerdicts, UnsupportedStatement
from app.services import workspace_views as views
from app.services.applications import WorkflowView
from tests.api_helpers import api  # noqa: F401
from tests.graph_fakes import PARAPHRASE, answer_drafts, with_paragraph

STATEMENT_FIELDS = {
    "id",
    "section",
    "text",
    "verdict",
    "method",
    "claim_ids",
    "evidence_ids",
    "rule",
    "reason",
}


def test_a_checked_draft_lists_every_statement_with_its_evidence(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_draft_review()

    snap = api.snapshot(job_id)
    check = snap["fact_check"]
    claims = {c["id"]: c for c in snap["claims"]}

    assert check["status"] == "passed"
    assert check["judge"] == "not_needed" and check["judge_reason"] == ""
    assert check["checked_section"] is None
    assert check["statements"], check
    for statement in check["statements"]:
        assert set(statement) == STATEMENT_FIELDS
        assert statement["verdict"] in ("supported", "not_material")
        if statement["verdict"] == "supported":
            # Checked against approved claims and the evidence behind exactly those claims.
            assert statement["claim_ids"]
            cited = {
                e["chunk_id"]
                for cid in statement["claim_ids"]
                if cid in claims  # "basics" = the profile facts a letter may state
                for e in claims[cid]["evidence"]
            }
            assert set(statement["evidence_ids"]) <= cited
    sections = {s["section"] for s in check["statements"]}
    assert sections == {"cv_bullets", "cover_letter"}


def test_a_draft_the_judge_could_not_check_needs_review_not_passed(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_claim_check()
    # A writer adding a sentence in its own words: only the LLM judge can settle it.
    api.llm.responders[Drafts] = lambda messages: with_paragraph(
        answer_drafts(messages), PARAPHRASE
    )
    api.llm.responders[SupportVerdicts] = ValueError("malformed")  # first answer and repair

    decisions = [
        {"id": c["id"], "action": "approve" if c["supported"] else "reject"}
        for c in api.snapshot(job_id)["claims"]
    ]
    run = api.post_run(f"/jobs/{job_id}/workflow/claim-review", json={"decisions": decisions})
    assert run["status"] == "succeeded", run

    check = api.snapshot(job_id)["fact_check"]
    assert check["status"] == "needs_review"
    assert (check["judge"], check["judge_reason"]) == ("unavailable", "malformed_answer")
    assert "not fact-checked" in check["message"]
    unchecked = [s for s in check["statements"] if s["verdict"] == "not_checked"]
    assert [s["text"] for s in unchecked] == [PARAPHRASE]
    assert unchecked[0]["method"] == "none"


def _drafts() -> Drafts:
    letter = CoverLetter(
        recipient_company="Lumen Health",
        recipient_department=None,
        recipient_city_country="Berlin, Germany",
        recipient_name=None,
        subject="Application",
        salutation="Dear Hiring Team,",
        body_paragraphs=["Built a RAG chatbot."],
        closing="Best regards,",
        sender_name="Alex",
    )
    return Drafts(cv_bullets=["Python"], cover_letter=letter, used_claim_ids=["C1"])


def test_drafts_saved_before_per_statement_verdicts_keep_the_old_shape() -> None:
    issue = UnsupportedStatement(quote="Led a team.", reason="Not in the approved claims.")
    old_issue = WorkflowView(
        job_id=1, stage="draft_review", drafts=_drafts(), guard_issues=[issue], fact_check=None
    )
    old_unavailable = WorkflowView(
        job_id=1, stage="draft_review", drafts=_drafts(), guard_status="unavailable"
    )

    with_issue = views._fact_check(old_issue)
    unavailable = views._fact_check(old_unavailable)
    no_draft = views._fact_check(WorkflowView(job_id=1, stage="fit_review"))

    assert (with_issue.status, with_issue.issues) == ("issues", [issue])
    assert unavailable.status == "unavailable"
    assert no_draft.status == "not_run"
    for check in (with_issue, unavailable, no_draft):
        assert check.statements == [] and check.judge is None and check.checked_section is None
