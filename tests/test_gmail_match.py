# What: tests for matching a classified message to board cards and for the decision that
#       follows (move, create one card, ask the user, or nothing).
# Why: a wrong automatic move is worse than a question. These tests pin which evidence is
#      enough on its own (thread, requisition id, employer + role) and which is not (two cards
#      at one employer and no role named; a recruiter's interest; unclear wording).

from datetime import UTC, datetime, timedelta

from app.gmail import classify as C
from app.gmail import match as M
from app.gmail.match import Card, Evidence, company_similarity, match, plan, role_similarity

WHEN = datetime(2026, 5, 20, 10, 0, tzinfo=UTC)


def evidence(kind: str = C.INTERVIEW_INVITATION, **fields) -> Evidence:
    base = {
        "message_id": "m1",
        "thread_id": "t-new",
        "internal_date": WHEN,
        "kind": kind,
        "confidence": 0.95,
        "employer": "Falkenberg Systems",
        "role": None,
        "req_id": None,
        "sender_domain": "falkenberg-systems.example",
    }
    return Evidence(**(base | fields))


def card(card_id: int, title: str, company: str = "Falkenberg Systems", **fields) -> Card:
    return Card(id=card_id, title=title, company=company, status="applied", **fields)


BACKEND = card(1, "Backend Engineer (m/w/d)")
PLATFORM = card(2, "Platform Engineer (m/w/d)")
OTHER_EMPLOYER = card(3, "Backend Engineer", company="Tidewater Labs")


# ---------------------------------------------------------------- similarity


def test_company_names_match_across_legal_forms_and_spelling() -> None:
    assert company_similarity("Nordlicht Robotics GmbH", "Nordlicht-Robotics") == 1.0
    assert company_similarity("Aurelia Health", "Aurelia Health Group AG") == 1.0
    assert company_similarity("Aurelia", "Aurelia Health") == 0.85
    assert company_similarity("Tidewater Labs", "Falkenberg Systems") == 0.0
    assert company_similarity("", "Falkenberg Systems") == 0.0


def test_role_titles_match_across_gender_marks_seniority_and_abbreviations() -> None:
    assert role_similarity("Senior ML Engineer (m/w/d)", "Machine Learning Engineer") == 1.0
    assert role_similarity("Softwareentwickler", "Software Developer") == 1.0
    assert role_similarity("Backend Engineer", "Platform Engineer") < 0.5
    assert role_similarity("", "Backend Engineer") == 0.0


# ---------------------------------------------------------------- match


def test_the_same_thread_identifies_the_card() -> None:
    linked = card(1, "Backend Engineer", thread_ids={"t-app"})
    result = match(evidence(thread_id="t-app"), [linked, PLATFORM])
    assert (result.decision, result.job_id) == (M.CLEAR, 1)
    assert "same email thread" in result.reason


def test_the_same_requisition_id_identifies_the_card() -> None:
    with_req = card(2, "Platform Engineer", req_ids={"FS-2210"})
    result = match(evidence(req_id="FS-2210"), [BACKEND, with_req])
    assert (result.decision, result.job_id) == (M.CLEAR, 2)
    assert "same requisition id FS-2210" in result.reason


def test_a_requisition_id_in_the_posting_text_also_counts() -> None:
    posting = card(1, "Backend Engineer", text="backend engineer ref fs-2210 berlin")
    result = match(evidence(req_id="FS-2210"), [posting, PLATFORM])
    assert (result.decision, result.job_id) == (M.CLEAR, 1)


def test_employer_and_role_identify_the_card() -> None:
    result = match(evidence(role="Platform Engineer"), [BACKEND, PLATFORM, OTHER_EMPLOYER])
    assert (result.decision, result.job_id) == (M.CLEAR, 2)
    assert "same employer" in result.reason and "same role" in result.reason


def test_the_only_card_at_an_employer_is_a_clear_match() -> None:
    result = match(evidence(), [BACKEND, OTHER_EMPLOYER])
    assert (result.decision, result.job_id) == (M.CLEAR, 1)


def test_two_cards_at_one_employer_and_no_role_named_is_uncertain() -> None:
    result = match(evidence(), [BACKEND, PLATFORM, OTHER_EMPLOYER])
    assert result.decision == M.UNCERTAIN and result.job_id is None
    assert {c.job_id for c in result.candidates} == {1, 2}  # the other employer is no candidate


def test_no_card_at_the_employer_is_no_match() -> None:
    result = match(
        evidence(employer="Kupferwerk Analytics", sender_domain="linkedin.com"), [BACKEND]
    )
    assert result.decision == M.NONE and result.candidates == ()


def test_a_reply_dated_before_the_application_counts_against_the_card() -> None:
    applied_later = card(1, "Backend Engineer", applied_at=WHEN + timedelta(days=10))
    result = match(evidence(), [applied_later])
    assert result.decision == M.NONE  # 40 for the employer, minus 30 for the date


# ---------------------------------------------------------------- plan


def decide(item: Evidence, cards: list[Card], create_cards: bool = True) -> M.Plan:
    return plan(item, match(item, cards), create_cards=create_cards)


def test_a_clear_match_moves_the_card_to_the_stage_the_message_confirms() -> None:
    decided = decide(evidence(role="Backend Engineer"), [BACKEND, PLATFORM])
    assert (decided.action, decided.job_id, decided.to_status) == (M.ACTION_MOVE, 1, "interview")


def test_an_ambiguous_same_company_reply_goes_to_review_with_both_candidates() -> None:
    decided = decide(evidence(), [BACKEND, PLATFORM])
    assert decided.action == M.ACTION_REVIEW and decided.to_status == "interview"
    assert {c.job_id for c in decided.candidates} == {1, 2}


def test_a_past_application_naming_employer_and_role_creates_one_card() -> None:
    item = evidence(C.APPLICATION_SENT, role="Data Analyst", employer="Tidewater Labs")
    decided = decide(item, [BACKEND])
    assert (decided.action, decided.to_status) == (M.ACTION_CREATE, "applied")


def test_without_permission_to_create_cards_a_past_application_is_a_question() -> None:
    item = evidence(C.APPLICATION_SENT, role="Data Analyst", employer="Tidewater Labs")
    decided = decide(item, [BACKEND], create_cards=False)
    assert decided.action == M.ACTION_REVIEW and decided.can_create_card


def test_an_application_without_a_role_is_a_question_not_a_card() -> None:
    item = evidence(C.APPLICATION_RECEIVED, employer="Tidewater Labs", sender_domain="x.example")
    decided = decide(item, [BACKEND])
    assert decided.action == M.ACTION_REVIEW and decided.can_create_card


def test_an_interview_for_an_application_without_a_card_is_a_question() -> None:
    item = evidence(employer="Kupferwerk Analytics", sender_domain="kupferwerk.example")
    decided = decide(item, [BACKEND])
    assert decided.action == M.ACTION_REVIEW  # never a card created from a reply alone


def test_recruiter_interest_never_creates_or_moves_a_card() -> None:
    unknown = evidence(C.RECRUITER_OUTREACH, employer="Hartwell Search", sender_domain="h.example")
    assert decide(unknown, [BACKEND]).action == M.ACTION_IGNORE

    about_a_card = decide(evidence(C.RECRUITER_OUTREACH), [BACKEND])
    assert about_a_card.action == M.ACTION_REVIEW
    assert about_a_card.to_status is None and not about_a_card.can_create_card


def test_unclear_wording_is_never_applied_automatically() -> None:
    weak = evidence(C.REJECTION, confidence=0.45, role="Backend Engineer")
    decided = decide(weak, [BACKEND])
    assert decided.action == M.ACTION_REVIEW and decided.to_status == "rejected"

    weak_and_unknown = evidence(
        C.REJECTION, confidence=0.45, employer=None, sender_domain="gmail.com"
    )
    assert decide(weak_and_unknown, [BACKEND]).action == M.ACTION_IGNORE


def test_job_alerts_and_unrelated_mail_lead_to_nothing_here() -> None:
    for kind in (C.JOB_ALERT, C.OTHER):
        assert decide(evidence(kind), [BACKEND]).action == M.ACTION_IGNORE
