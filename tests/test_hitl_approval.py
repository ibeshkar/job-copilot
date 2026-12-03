# What: the human-in-the-loop rule at service level (app/services/workspace.py and
#       draft_approval.py, no HTTP): a draft is approved by accepting it; an edit after that
#       makes a new revision and the job "needs review"; until the new revision is approved,
#       exporting as final and "I applied with this letter" are refused for every revision.
# Why: the API test (tests/test_api_workflow.py) proves the endpoints; this proves the rule
#      lives in the services, so any other caller (Streamlit, a CLI, a background run) gets
#      the same refusal.
# Used by: pytest.

import pytest

from app.db import repo
from app.services import applications, draft_approval, workspace
from app.services.conflicts import ApprovalRequiredError, StaleRevisionError
from tests.graph_fakes import POSTING


def _newest(job_id: int) -> applications.DraftVersion:
    return applications.list_draft_versions(job_id)[0]


def _to_draft_review() -> int:
    job_id = applications.add_job(POSTING).job_id
    assert applications.submit_fit_review(job_id, "continue").ok
    claims = applications.get_workflow_view(job_id).claims
    decisions = [{"id": c.id, "action": "approve" if c.supported else "remove"} for c in claims]
    assert applications.submit_claim_review(job_id, decisions).ok
    assert applications.get_workflow_view(job_id).stage == "draft_review"
    return job_id


def _accept(job_id: int) -> None:
    decision = workspace.check_draft_review(job_id, "accept", _newest(job_id).revision_id)
    assert workspace.run_draft_review(job_id, decision, lambda message: None).ok


def _edit(job_id: int, paragraph: str) -> workspace.SavedRevision:
    newest = _newest(job_id)
    letter = newest.drafts.cover_letter
    fields = workspace.LetterFields(
        body_paragraphs=[*letter.body_paragraphs, paragraph],
        recipient_company=letter.recipient_company,
        subject=letter.subject,
        salutation=letter.salutation,
        closing=letter.closing,
    )
    return workspace.save_revision(job_id, newest.revision_id, newest.drafts.cv_bullets, fields)


def _status(job_id: int) -> str:
    with repo.session_scope() as session:
        return repo.get_job(session, job_id).status


def test_nothing_relies_on_a_draft_before_the_user_accepts_it(fake_app) -> None:
    job_id = _to_draft_review()
    revision = _newest(job_id).revision_id

    assert draft_approval.state(job_id).status == "none"
    with pytest.raises(ApprovalRequiredError):
        workspace.export_revision(job_id, revision, "pdf", final=True)
    with pytest.raises(ApprovalRequiredError):
        workspace.mark_applied(job_id, revision)
    assert _status(job_id) == "saved"


def test_an_edit_after_approval_needs_a_new_review_before_export_or_apply(fake_app) -> None:
    job_id = _to_draft_review()
    _accept(job_id)
    approved = _newest(job_id).revision_id
    assert draft_approval.state(job_id).status == "approved"
    assert workspace.export_revision(job_id, approved, "pdf", final=True)

    saved = _edit(job_id, "I would love to join Lumen Health.")

    edited = saved.revision_id
    assert saved.saved and edited != approved
    state = draft_approval.state(job_id)
    assert (state.status, state.approved_revision_id) == ("needs_review", approved)
    assert state.current_revision_id == edited
    # Everything that relies on the approval is refused, for the old and the new revision.
    for revision in (approved, edited):
        with pytest.raises(ApprovalRequiredError) as refused:
            workspace.export_revision(job_id, revision, "pdf", final=True)
        assert refused.value.code == "approval_required"
        with pytest.raises(ApprovalRequiredError):
            workspace.mark_applied(job_id, revision)
    assert "edited after you approved it" in refused.value.user_message
    assert _status(job_id) == "saved"
    # A working copy can still be downloaded; the old revision can no longer be approved.
    assert workspace.export_revision(job_id, edited, "pdf", final=False)
    with pytest.raises(StaleRevisionError):
        workspace.approve_revision(job_id, approved)

    assert workspace.approve_revision(job_id, edited).status == "approved"

    assert workspace.export_revision(job_id, edited, "pdf", final=True)
    with pytest.raises(ApprovalRequiredError):
        workspace.export_revision(job_id, approved, "pdf", final=True)  # not the approved one
    assert workspace.mark_applied(job_id, edited).applied
    assert _status(job_id) == "applied"


def test_saving_the_same_text_again_keeps_the_approval(fake_app) -> None:
    job_id = _to_draft_review()
    _accept(job_id)
    newest = _newest(job_id)
    letter = newest.drafts.cover_letter
    fields = workspace.LetterFields(
        body_paragraphs=list(letter.body_paragraphs),
        recipient_company=letter.recipient_company,
        recipient_city_country=letter.recipient_city_country,
        subject=letter.subject,
        salutation=letter.salutation,
        closing=letter.closing,
    )

    saved = workspace.save_revision(job_id, newest.revision_id, newest.drafts.cv_bullets, fields)

    assert not saved.saved and saved.revision_id == newest.revision_id
    assert draft_approval.state(job_id).status == "approved"
