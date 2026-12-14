# What: tests for the rule-based mail classifier (German and English) and its extraction of
#       employer, role and requisition id.
# Why: the classifier decides what may move a board card. These tables pin the safety rules:
#      a rejection needs explicit words (silence is never one), a recruiter's interest is not
#      an application, a conditional "we will invite you if…" is a receipt, and portal mail
#      that is not a receipt is a job alert, never evidence.

from datetime import UTC, datetime

import pytest

from app.gmail import classify as C
from app.gmail.classify import MailFacts, classify, domain_of, extract_req_id

ME = "mira.sandhof@example.com"
WHEN = datetime(2026, 5, 1, 9, 0, tzinfo=UTC)


def mail(
    subject: str,
    body: str | None = "",
    sender: str = "Recruiting <jobs@nordwind-logistik.example>",
    *,
    sent_to: str | None = None,
    snippet: str = "",
) -> MailFacts:
    """A message for the classifier. `sent_to` makes it a message the user wrote."""
    name, _, address = sender.rpartition("<")
    return MailFacts(
        message_id="m1",
        thread_id="t1",
        internal_date=WHEN,
        from_name="Mira Sandhof" if sent_to else name.strip(),
        from_address=ME if sent_to else address.rstrip(">"),
        to_addresses=(sent_to or ME,),
        subject=subject,
        snippet=snippet,
        is_sent=sent_to is not None,
        body=body,
    )


# ---------------------------------------------------------------- kinds, DE + EN

GERMAN = [
    (
        "sent application",
        mail(
            "Bewerbung als Data Engineer (m/w/d)",
            "Sehr geehrte Damen und Herren,\nhiermit bewerbe ich mich als Data Engineer.",
            sent_to="jobs@nordwind-logistik.example",
        ),
        C.APPLICATION_SENT,
    ),
    (
        "receipt",
        mail(
            "Eingangsbestätigung Ihrer Bewerbung",
            "vielen Dank für Ihre Bewerbung als Data Engineer. Wir melden uns bei Ihnen.",
        ),
        C.APPLICATION_RECEIVED,
    ),
    (
        "interview",
        mail(
            "Einladung zum Vorstellungsgespräch",
            "wir möchten Sie gerne persönlich kennenlernen. Bitte nennen Sie uns Termine.",
        ),
        C.INTERVIEW_INVITATION,
    ),
    (
        "rejection",
        mail(
            "Ihre Bewerbung als Data Engineer",
            "leider müssen wir Ihnen mitteilen, dass wir uns für andere Bewerber "
            "entschieden haben.",
        ),
        C.REJECTION,
    ),
    (
        "rejection by subject",
        mail("Absage zu Ihrer Bewerbung", "vielen Dank für Ihr Interesse."),
        C.REJECTION,
    ),
    (
        "offer",
        mail(
            "Vertragsangebot – Data Engineer",
            "wir freuen uns, Ihnen ein Angebot unterbreiten zu können.",
        ),
        C.OFFER,
    ),
    (
        "recruiter",
        mail(
            "Spannende Position als Data Engineer",
            "ich bin auf Ihr Profil aufmerksam geworden. Hätten Sie Interesse?",
            sender="Mara Lindqvist <mara@talentbruecke.example>",
        ),
        C.RECRUITER_OUTREACH,
    ),
    (
        "job alert",
        mail(
            "Ihr JobAgent: 2 neue Jobs für Data Engineer",
            "Ihr JobAgent hat neue Jobs gefunden.",
            sender="StepStone JobAgent <jobagent@stepstone.de>",
        ),
        C.JOB_ALERT,
    ),
    (
        "unrelated",
        mail(
            "Ihre Rechnung für Oktober",
            "Ihre Rechnung liegt im Kundenportal bereit.",
            sender="Stadtwerke <rechnung@stadtwerke-lindenau.example>",
        ),
        C.OTHER,
    ),
]

ENGLISH = [
    (
        "sent application",
        mail(
            "Application for Senior Backend Engineer",
            "Dear hiring team,\nI am writing to apply for the Senior Backend Engineer role.",
            sent_to="careers@tidewater-labs.example",
        ),
        C.APPLICATION_SENT,
    ),
    (
        "receipt",
        mail(
            "Thank you for applying to Tidewater Labs",
            "We received your application for the Data Analyst position.",
            sender="Tidewater Labs Careers <careers@tidewater-labs.example>",
        ),
        C.APPLICATION_RECEIVED,
    ),
    (
        "interview",
        mail(
            "Next steps for your application",
            "Thank you for applying. We would like to invite you to a video interview "
            "with the team.",
        ),
        C.INTERVIEW_INVITATION,
    ),
    (
        "rejection",
        mail(
            "Update on your application",
            "Unfortunately, we have decided to move forward with other candidates.",
        ),
        C.REJECTION,
    ),
    (
        "offer",
        mail(
            "Your offer from Tidewater Labs",
            "We are pleased to offer you the position of Data Analyst.",
        ),
        C.OFFER,
    ),
    (
        "recruiter",
        mail(
            "Exciting opportunity: Staff Engineer",
            "I came across your profile and think you could be a great fit for my client. "
            "The interview process is short.",
            sender="Jonas Petrak <jonas@hartwell-search.example>",
        ),
        C.RECRUITER_OUTREACH,
    ),
    (
        "job alert",
        mail(
            "3 new jobs for “Data Engineer” in Berlin",
            "Your job alert for Data Engineer in Berlin",
            sender="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
        ),
        C.JOB_ALERT,
    ),
    (
        "unrelated",
        mail(
            "This week: an interview with a marine biologist",
            "Unfortunately we had to postpone last week's episode. Special offer inside.",
            sender="Podcast Weekly <hello@podcast-weekly.example>",
        ),
        C.OTHER,
    ),
]


@pytest.mark.parametrize(("name", "facts", "kind"), GERMAN, ids=[c[0] for c in GERMAN])
def test_german_messages_are_classified(name, facts, kind) -> None:
    assert classify(facts).kind == kind


@pytest.mark.parametrize(("name", "facts", "kind"), ENGLISH, ids=[c[0] for c in ENGLISH])
def test_english_messages_are_classified(name, facts, kind) -> None:
    assert classify(facts).kind == kind


def test_stage_confirming_kinds_map_to_board_stages_and_others_to_none() -> None:
    assert C.STAGE_OF_KIND == {
        C.APPLICATION_SENT: "applied",
        C.APPLICATION_RECEIVED: "applied",
        C.INTERVIEW_INVITATION: "interview",
        C.OFFER: "offer",
        C.REJECTION: "rejected",
    }
    for kind in (C.RECRUITER_OUTREACH, C.JOB_ALERT, C.OTHER):
        assert kind not in C.STAGE_OF_KIND


def test_every_result_lists_the_words_that_matched() -> None:
    result = classify(GERMAN[2][1])
    assert result.clear and result.confidence >= C.CLEAR_CONFIDENCE
    assert "subject: einladung zum vorstellungsgespräch" in result.signals
    assert all(len(signal) <= C.SIGNAL_MAX_CHARS + len("subject: ") for signal in result.signals)


def test_signals_keep_the_rule_wording_and_cut_the_message_words() -> None:
    """A phrase with free words ("video", a role, a company) keeps only the rule's words."""
    interview = classify(
        mail("Your application", "We would like to invite you to a video interview.")
    )
    assert "body: invite you to a … interview" in interview.signals
    offer = classify(
        mail("Ihre Bewerbung", "Wir möchten Ihnen die Stelle als Senior Android Engineer anbieten.")
    )
    assert "body: ihnen die stelle als … anbieten" in offer.signals
    signals = interview.signals + offer.signals
    assert not any(word in s for s in signals for word in ("video", "android", "senior"))


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("subject: interview invitation", "subject: interview invitation"),
        ("body: invite you to a video interview", "body: invite you to a … interview"),
        ("body: invite you to a … interview", "body: invite you to a … interview"),
        (
            "body: ihnen die stelle als senior android engineer anbieten",
            "body: ihnen die stelle als … anbieten",
        ),
        ("body: einladung zum persönlichen gespräch", "body: einladung zum … gespräch"),
        ("body: hello, this is not a rule", None),  # no phrase matches it whole: dropped
        ("body: interview with kranich health", None),
        ("header: interview", None),
        ("interview", None),
    ],
)
def test_stored_signals_are_read_back_as_rule_phrases(stored: str, shown: str | None) -> None:
    assert C.rule_phrase(stored) == shown


def test_rule_phrases_keep_order_and_drop_duplicates_and_junk() -> None:
    stored = [
        "subject: interview",
        "body: invite you to a video interview",
        "body: invite you to an onsite interview",
        "body: Hi Alex, see you soon",
        42,
    ]
    assert C.rule_phrases(stored) == [  # type: ignore[arg-type]
        "subject: interview",
        "body: invite you to a … interview",
        "body: invite you to an … interview",
    ]


# ---------------------------------------------------------------- safety rules


def test_silence_is_never_a_rejection() -> None:
    """A receipt that only promises an answer, and a "still deciding" note, are not rejections."""
    receipt = classify(
        mail(
            "Ihre Bewerbung bei Nordwind Logistik",
            "vielen Dank für Ihre Bewerbung. Wir prüfen Ihre Unterlagen und melden uns.",
        )
    )
    assert receipt.kind == C.APPLICATION_RECEIVED

    still_deciding = classify(
        mail(
            "Ihre Bewerbung – Zwischenstand",
            "leider dauert die Auswahl länger als geplant. Wir bitten um etwas Geduld.",
        )
    )
    # A weak word ("leider") never reaches the confidence that may move a card.
    assert not (still_deciding.kind == C.REJECTION and still_deciding.clear)


def test_a_weak_regret_word_alone_is_not_a_clear_rejection_in_english_either() -> None:
    result = classify(
        mail(
            "Your application: scheduling update",
            "Unfortunately our hiring manager is travelling, so our reply to your "
            "application will take another week.",
        )
    )
    assert not (result.kind == C.REJECTION and result.clear)


def test_recruiter_interest_is_not_an_application() -> None:
    for _name, facts, kind in (GERMAN[6], ENGLISH[5]):
        result = classify(facts)
        assert kind == C.RECRUITER_OUTREACH and result.kind == C.RECRUITER_OUTREACH
        assert result.stage is None  # it confirms no board stage


def test_a_conditional_invitation_is_a_receipt_not_an_invitation() -> None:
    german = classify(
        mail(
            "Eingangsbestätigung: Ihre Bewerbung als Machine Learning Engineer (m/w/d)",
            "vielen Dank für Ihre Bewerbung. Sollte Ihr Profil passen, laden wir Sie zu "
            "einem Gespräch ein.",
        )
    )
    english = classify(
        mail(
            "Thank you for applying to Aurelia Health",
            "We received your application. If your profile matches, we will invite you "
            "to an interview.",
        )
    )
    assert german.kind == english.kind == C.APPLICATION_RECEIVED


def test_a_reply_the_user_wrote_in_a_thread_is_not_a_new_application() -> None:
    result = classify(
        mail(
            "Re: Bewerbung als Trauzeugin ;)",
            "Haha, die Bewerbung als Trauzeugin nehme ich an.",
            sent_to="lene.brandt@example.org",
        )
    )
    assert result.kind == C.OTHER


def test_portal_mail_that_is_not_a_receipt_is_never_evidence() -> None:
    viewed = classify(
        mail(
            "Mara Lindqvist viewed your profile",
            "See who else viewed your profile this week.",
            sender="LinkedIn <notifications-noreply@linkedin.com>",
        )
    )
    alert_with_interview_word = classify(
        mail(
            "New jobs for you: Interview Coach",
            "Unfortunately one of your saved jobs expired. Offer: premium for free.",
            sender="XING Jobs <jobs@mail.xing.com>",
        )
    )
    assert viewed.kind == C.OTHER
    assert alert_with_interview_word.kind == C.JOB_ALERT


def test_a_portals_country_domain_is_a_portal_too() -> None:
    """Stepstone also writes from stepstone.at, .be, .nl, …: still an alert, never evidence."""
    alert = mail(
        "Ihr JobAgent: 2 neue Jobs für Data Engineer",
        "Ihr JobAgent hat neue Jobs gefunden. Leider ist eine Stelle nicht mehr verfügbar.",
        sender="StepStone JobAgent <jobagent@stepstone.at>",
    )
    assert classify(alert).kind == C.JOB_ALERT
    # Discovery's decision (passed in by the sync) counts even where the name gives no hint.
    renamed = mail(
        "Neue Jobs für Sie",
        "Neue Jobs für Sie: Data Engineer",
        sender="Job Agent <agent@jobs-mailer.example>",
    )
    assert classify(renamed).kind == C.OTHER
    from dataclasses import replace

    assert classify(replace(renamed, portal="stepstone")).kind == C.JOB_ALERT


def test_portal_mail_about_an_application_is_judged_by_the_board_rules() -> None:
    """A portal sends alerts and application mail from one address. Mail whose subject is
    about an application the user sent is never a job alert."""
    rejected = classify(
        mail(
            "Your application to Kupferwerk Analytics",
            "Unfortunately, Kupferwerk Analytics has decided not to move forward with your "
            "application for Data Scientist.\n\nNew jobs similar to Data Scientist",
            sender="LinkedIn <jobs-noreply@linkedin.com>",
        )
    )
    assert rejected.kind == C.REJECTION and rejected.clear
    assert (rejected.employer, rejected.role) == ("Kupferwerk Analytics", "Data Scientist")

    viewed = classify(
        mail(
            "Your application was viewed by Kupferwerk Analytics",
            "Kupferwerk Analytics viewed your application.\n\nNew jobs similar to Data Scientist",
            sender="LinkedIn <jobs-noreply@linkedin.com>",
        )
    )
    assert viewed.kind == C.OTHER  # confirms no stage, and is not a job alert either

    # Discovery's own check of the subject (passed in by the sync) has the same effect.
    from dataclasses import replace

    notice = mail(
        "Update zu deinem Job bei Hafenlicht Energie",
        "Neue Jobs für dich. Leider hat sich Hafenlicht Energie für andere Bewerber entschieden.",
        sender="XING Jobs <jobs@mail.xing.com>",
    )
    assert classify(notice).kind == C.JOB_ALERT
    as_application = replace(notice, portal="xing", application_subject=True)
    assert classify(as_application).kind == C.REJECTION


# ---------------------------------------------------------------- extraction


def test_a_portal_receipt_names_employer_and_role() -> None:
    result = classify(
        mail(
            "Your application was sent to Kupferwerk Analytics",
            "Your application was sent to Kupferwerk Analytics\n\nData Scientist\n"
            "Kupferwerk Analytics · Berlin\n\nSubmitted with your profile.",
            sender="LinkedIn <jobs-noreply@linkedin.com>",
        )
    )
    assert result.kind == C.APPLICATION_RECEIVED
    assert (result.employer, result.role) == ("Kupferwerk Analytics", "Data Scientist")


def test_an_ats_sender_takes_the_employer_from_the_display_name() -> None:
    result = classify(
        mail(
            "Interview invitation: Senior Data Engineer",
            "We would like to invite you to a video interview (Job ID: AH-7731).",
            sender="Aurelia Health Recruiting <no-reply@greenhouse-mail.io>",
        )
    )
    assert result.kind == C.INTERVIEW_INVITATION
    assert result.employer == "Aurelia Health" and result.sender_name == "Aurelia Health"
    assert result.role == "Senior Data Engineer" and result.req_id == "AH-7731"
    assert result.counterpart_domain == "greenhouse-mail.io"


def test_a_direct_sender_takes_the_employer_from_its_domain_and_the_role_from_the_subject():
    result = classify(GERMAN[0][1])
    assert result.employer == "Nordwind Logistik"
    assert result.role == "Data Engineer"  # the gender mark "(m/w/d)" is dropped
    assert result.counterpart_domain == "nordwind-logistik.example"
    assert result.sender_name == ""  # a display name is kept only when it is the employer


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bewerbung als ML Engineer – Referenz NR-2041", "NR-2041"),
        ("Ihre Unterlagen sind eingegangen (Referenz NR-2041).", "NR-2041"),
        ("the Senior Data Engineer role (Job ID: AH-7731)", "AH-7731"),
        ("Your offer – Senior Data Engineer (AH-7731)", "AH-7731"),
        ("Kennziffer: 2024-117", "2024-117"),
        ("Requisition R-104233 has been updated", "R-104233"),
        ("Bewerbung als Data Engineer", None),
        ("Reference check for your application", None),
    ],
)
def test_requisition_ids_are_found(text: str, expected: str | None) -> None:
    assert extract_req_id(text) == expected


def test_sender_domains_are_reduced_to_the_registrable_domain() -> None:
    assert domain_of("jobs@mail.acme.co.uk") == "acme.co.uk"
    assert domain_of("no-reply@us.greenhouse-mail.io") == "greenhouse-mail.io"
    assert domain_of("not-an-address") == ""


# ---------------------------------------------------------------- when the body is read


def test_headers_alone_decide_for_unrelated_mail_so_its_body_is_never_read() -> None:
    result = classify(
        mail(
            "Ihre Rechnung für Oktober",
            body=None,
            snippet="Guten Tag, Ihre Rechnung liegt bereit.",
            sender="Stadtwerke <rechnung@stadtwerke-lindenau.example>",
        )
    )
    assert result.kind == C.OTHER and not result.needs_body


def test_a_candidate_message_asks_for_its_body_once() -> None:
    headers_only = mail(
        "Ihre Bewerbung bei Falkenberg Systems",
        body=None,
        snippet="Sehr geehrte Frau Sandhof, vielen Dank für Ihr Interesse.",
        sender="Falkenberg Systems HR <hr@falkenberg-systems.example>",
    )
    assert classify(headers_only).needs_body

    with_body = mail(
        "Ihre Bewerbung bei Falkenberg Systems",
        "Ihre Unterlagen haben uns gut gefallen. Wir würden Sie gerne zu einem ersten "
        "Gespräch einladen.",
        sender="Falkenberg Systems HR <hr@falkenberg-systems.example>",
    )
    result = classify(with_body)
    assert result.kind == C.INTERVIEW_INVITATION and not result.needs_body
    assert result.employer == "Falkenberg Systems" and result.role is None
