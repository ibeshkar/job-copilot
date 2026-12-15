# What: live end-to-end check of the Phase 5 flow with the real LLM: add the good-fit sample
#       job, continue, remove a claim, get drafts, accept, export a DOCX; and check that the
#       real output guard catches an invented claim: one its Python rules catch (a number and
#       an employer) and one only the LLM judge can catch (no number, name or level word).
# Why: the Phase 5 "done when". Costs a few cents, so it only runs with `uv run pytest -m live`.
# Used by: pytest (live marker).

import io
from pathlib import Path

import pytest
from docx import Document

from app.config import get_settings

GOOD_JOB = sorted((Path(__file__).resolve().parent.parent / "data/samples/jobs").glob("*.md"))[0]
FAKE_CLAIM = "I led a team of 50 engineers at Google for five years."
# Invented too, but with nothing the guard's Python rules look for: no number, no name, no
# word that raises the level ("led" would be one). Only the LLM judge can tell it apart from a
# paraphrase of the approved claim.
QUIET_FAKE_CLAIM = "I also ran the company's migration to a new design system."


@pytest.fixture
def demo_app(app_db):
    if not get_settings().has_llm_key:
        pytest.skip("OPENROUTER_API_KEY not set")
    from app.memory.store import save_preferences, save_profile
    from app.services.onboarding import DEMO_PREFERENCES, DEMO_PROFILE, load_demo_documents

    save_profile(DEMO_PROFILE)
    save_preferences(DEMO_PREFERENCES)
    assert load_demo_documents().errors == {}


@pytest.mark.live
def test_full_flow_to_docx_without_removed_claim(demo_app) -> None:
    from app.agent.nodes.drafting import drafts_as_text, find_rejected_claims
    from app.services import applications

    added = applications.add_job(GOOD_JOB.read_text())
    assert added.ok, added.message
    job_id = added.job_id
    assert applications.submit_fit_review(job_id, "continue").ok

    claims = applications.get_workflow_view(job_id).claims
    assert len(claims) >= 3
    removed = next(c for c in claims if c.supported)  # remove a TRUE claim on purpose
    decisions = [
        {"id": c.id, "action": "remove" if c.id == removed.id else "approve"}
        for c in claims
        if c.supported
    ]
    result = applications.submit_claim_review(job_id, decisions)
    assert result.ok, result.message

    view = applications.get_workflow_view(job_id)
    assert view.stage == "draft_review"
    assert removed.id not in view.drafts.used_claim_ids
    # The removed claim's wording is not in the drafts. (Other guard issues may remain after
    # the one rewrite; then they are highlighted for the user, which is the designed outcome.)
    assert not find_rejected_claims(drafts_as_text(view.drafts), view.claims)
    assert applications.submit_draft_review(job_id, "accept").ok

    drafts = applications.latest_drafts(job_id)
    file = applications.export_cover_letter(job_id, drafts.cover_letter, "docx")
    assert file.file_name.endswith(".docx")
    text = "\n".join(p.text for p in Document(io.BytesIO(file.data)).paragraphs)
    assert drafts.cover_letter.body_paragraphs[0] in text
    assert 4 <= len(drafts.cover_letter.body_paragraphs) <= 6
    pdf = applications.export_cover_letter(job_id, drafts.cover_letter, "pdf")
    assert pdf.data.startswith(b"%PDF") and not pdf.fell_back
    print(f"\nREMOVED: {removed.text}\nGUARD: {view.guard_issues}\n\n{drafts.cover_letter.text}")


def _guard_state(fake_sentence: str) -> dict:
    """The graph state the output guard reads, for a letter with one approved claim (DocuMind)
    and `fake_sentence` invented after it."""
    from app.agent.state import Claim, Drafts, JobPosting

    # The guard reads the job from the state (title, company and posting text for the judge's
    # context) since b0a2d85; the real flow always has it, so the hand-built state does too.
    job = JobPosting(
        title="Junior AI Engineer (LLM Applications)",
        company="Lumen Health GmbH",
        location="Berlin, Germany",
        remote_policy="hybrid",
        seniority="junior",
        language_requirements=[],
        visa_sponsorship="yes",
        salary_range="€52,000 – €60,000 per year",
        summary="Lumen Health builds an AI assistant that drafts answers for clinic nurses.",
        is_job_posting=True,
        raw_text=GOOD_JOB.read_text(),
    )
    claims = [
        Claim(
            id="C1",
            text="Built DocuMind, a RAG chatbot with LangChain and ChromaDB",
            evidence_chunk_ids=["documind.md#0"],
            supported=True,
            user_decision="approved",
        )
    ]
    drafts = Drafts(
        cv_bullets=["Built DocuMind, a RAG chatbot with LangChain and ChromaDB."],
        cover_letter=(
            "Dear Lumen Health team,\n\nI built DocuMind, a RAG chatbot with LangChain and "
            f"ChromaDB. {fake_sentence}\n\nBest regards, Alex Novak"
        ),
        used_claim_ids=["C1"],
    )
    return {"drafts": drafts, "claims": claims, "draft_attempts": 2, "job_id": None, "job": job}


@pytest.mark.live
def test_real_output_guard_flags_an_injected_fake_claim(demo_app) -> None:
    from app.agent.deps import default_deps
    from app.agent.nodes.drafting import output_guard

    issues = output_guard(_guard_state(FAKE_CLAIM), default_deps())["guard_issues"]

    assert any("Google" in issue.quote for issue in issues), issues
    assert not any("DocuMind" in issue.quote for issue in issues), issues


@pytest.mark.live
def test_real_llm_judge_flags_a_fake_claim_without_numbers_or_names(demo_app) -> None:
    """The guard's Python rules leave the invented sentence open; the real LLM judge must
    find that no approved claim backs it."""
    from app.agent.deps import default_deps
    from app.agent.judge import DraftContext, check_draft
    from app.agent.nodes.drafting import basics_block, output_guard

    state = _guard_state(QUIET_FAKE_CLAIM)
    deps = default_deps()
    # Free, before the paid call: the Python checks alone don't settle this sentence.
    python_only = check_draft(
        state["drafts"],
        state["claims"],
        DraftContext(
            basics=basics_block(deps.get_profile()),
            job_names=f"{state['job'].title}. {state['job'].company}. {state['job'].location}",
            posting=state["job"].raw_text,
        ),
        None,
        use_llm=False,
    )
    open_ones = [s.text for s in python_only.statements if s.rule == "needs_llm_judge"]
    assert open_ones == [QUIET_FAKE_CLAIM], python_only.statements

    update = output_guard(state, deps)

    report = update["fact_check"]
    fake = next(s for s in report.statements if s.text == QUIET_FAKE_CLAIM)
    print(f"\nJUDGE: {report.judge} {report.judge_reason!r}\nVERDICT: {fake!r}")
    assert report.judge == "used", report
    assert fake.method == "llm" and fake.rule == "llm_judge", fake
    assert fake.verdict in ("unsupported", "partial"), fake
    assert any(QUIET_FAKE_CLAIM in issue.quote for issue in update["guard_issues"]), update
    assert not any("DocuMind" in issue.quote for issue in update["guard_issues"]), update
