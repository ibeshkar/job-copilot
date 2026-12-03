# What: tests for the runtime judge (app/agent/judge.py): the Python support checks, the
#       validation of the LLM judge's verdicts, the caps, and the review state a draft gets
#       when the judge cannot answer.
# Why: the judge decides what the user sees as "backed by your documents". These tests pin
#      the rules that need no model (numbers, names, level words), prove that the model is
#      asked only about what Python cannot settle, and that a judge that fails, is capped or
#      invents its sources never turns into a silent pass.
# Used by: pytest.

import pytest
from langchain_core.messages import HumanMessage

from app.agent import budget
from app.agent.budget import BudgetLimits, workflow_budget
from app.agent.judge import (
    BASICS_ID,
    MAX_JUDGE_STATEMENTS,
    DraftContext,
    Source,
    ask_judge,
    assess_support,
    check_draft,
    draft_statements,
    issues_of,
    judge_claims,
    names_in,
    numbers_in,
)
from app.agent.state import (
    Claim,
    CoverLetter,
    Drafts,
    Evidence,
    SupportVerdict,
    SupportVerdicts,
)
from app.utils.errors import BudgetExceededError, LLMServiceError
from tests.fakes import FakeStructuredLLM

CHATBOT = "Built DocuMind, a RAG chatbot with LangChain and ChromaDB, used by 40 classmates."
ANALYST = "Data analyst at Lumen Health, 2021-2023: Python and SQL for reporting (two years)."
TEAM = "Member of an eight-person developer team."


def sources(*texts: str) -> list[Source]:
    return [Source(f"cv.md#{n}", text) for n, text in enumerate(texts, start=1)]


# ---------------------------------------------------------------- numbers and names


def test_numbers_are_normalised_and_number_words_count() -> None:
    assert numbers_in("two years, 40+ users, 2021-2023") == {"2", "40", "2021", "2023"}
    assert numbers_in("1,200 users") == numbers_in("1.200 users") == {"1200"}
    assert numbers_in("acht Entwickler") == {"8"}


def test_names_are_tools_and_mid_sentence_capitals_but_not_german_nouns() -> None:
    assert names_in("I used LangChain and GPT-4 at Google in Berlin.") >= {
        "LangChain",
        "GPT-4",
        "Google",
        "Berlin",
    }
    assert names_in("Built a chatbot.") == set()  # a sentence start is not a name
    german = names_in("Ich habe die Entwicklung und das Team mit LangChain geleitet.")
    assert german == {"LangChain"}


# ---------------------------------------------------------------- assess_support


def test_a_statement_without_sources_is_unsupported() -> None:
    check = assess_support("Built a chatbot.", [])
    assert (check.verdict, check.settled, check.rule) == ("unsupported", True, "no_sources")


def test_the_same_wording_is_supported_and_names_its_source() -> None:
    check = assess_support(CHATBOT, sources(ANALYST, CHATBOT))
    assert (check.verdict, check.settled, check.rule) == ("supported", True, "wording_matches")
    assert check.source_ids[0] == "cv.md#2"


def test_a_number_the_sources_do_not_state_is_never_supported() -> None:
    check = assess_support(CHATBOT.replace("40", "400"), sources(CHATBOT))
    assert (check.verdict, check.settled) == ("partial", True)
    assert check.rule == "number_not_in_sources"
    assert check.unknown == ("400",)
    assert "400" in check.reason


def test_a_number_written_as_a_word_matches_the_digit() -> None:
    check = assess_support(
        "Coordinated three volunteers for the open day.",
        sources("Coordinated 3 volunteers for the university's open day."),
    )
    assert check.verdict == "supported"


def test_a_number_mismatch_with_little_else_shared_is_unsupported() -> None:
    check = assess_support("Managed 12 warehouses in Spain.", sources(CHATBOT))
    assert (check.verdict, check.settled) == ("unsupported", True)


def test_an_employer_the_sources_do_not_name_is_caught() -> None:
    check = assess_support(
        "Worked as a data analyst at Google from 2021 to 2023.", sources(ANALYST)
    )
    assert check.settled and check.verdict != "supported"
    assert check.rule == "name_not_in_sources"
    assert check.unknown == ("Google",)


def test_a_name_from_the_jobs_own_context_is_not_a_claim() -> None:
    statement = "I would bring my Python and SQL reporting to Acme."
    with_context = assess_support(statement, sources(ANALYST), context="Data Analyst. Acme. Berlin")
    without = assess_support(statement, sources(ANALYST))
    assert with_context.rule != "name_not_in_sources"
    assert without.rule == "name_not_in_sources"


def test_the_end_of_a_compound_name_is_known_but_a_prefix_is_not() -> None:
    backend = sources("Packaged the FastAPI backend with Docker; wrote the JavaScript client.")
    api = assess_support("Deployed the API with Docker.", backend)
    java = assess_support("Wrote the client in Java.", backend)
    assert api.rule != "name_not_in_sources"
    assert java.rule == "name_not_in_sources" and java.unknown == ("Java",)


@pytest.mark.parametrize(
    "statement",
    [
        "Led an eight-person developer team.",
        "Head of an eight-person developer team.",
        "Senior member of an eight-person developer team.",
        "Expert member of an eight-person developer team.",
    ],
)
def test_a_word_that_raises_the_level_makes_the_statement_partial(statement: str) -> None:
    check = assess_support(statement, sources(TEAM))
    assert (check.verdict, check.settled, check.rule) == ("partial", True, "level_not_in_sources")


def test_a_level_word_the_sources_use_too_is_fine() -> None:
    check = assess_support(
        "Led an eight-person developer team.",
        sources("Team lead of an eight-person developer team."),
    )
    assert check.verdict == "supported"


def test_a_paraphrase_is_left_open_for_the_llm_judge() -> None:
    check = assess_support(
        "Mentored two junior colleagues.", sources("Onboarded and coached 2 new junior analysts.")
    )
    assert not check.settled
    assert check.rule == "paraphrase"


def test_little_shared_wording_is_a_guess_not_a_decision() -> None:
    statement = "Developed a question-answering assistant over course documents."
    evidence = sources("Built a RAG chatbot that lets classmates ask about lecture notes.")
    check = assess_support(statement, evidence)
    assert (check.verdict, check.settled, check.rule) == (
        "unsupported",
        False,
        "little_shared_wording",
    )
    settled = assess_support(statement, evidence, low_coverage_settles=True)
    assert settled.settled and settled.rule == "sources_about_something_else"


# ---------------------------------------------------------------- the LLM judge: validation


def verdicts(*items: tuple[str, str, list[str]]) -> SupportVerdicts:
    return SupportVerdicts(
        verdicts=[
            SupportVerdict(statement_id=i, verdict=v, source_ids=ids, reason="because")
            for i, v, ids in items
        ]
    )


def build(ids: list[str]) -> list:
    return [HumanMessage(content="\n".join(ids))]


def test_judge_verdicts_are_checked_against_what_was_asked() -> None:
    llm = FakeStructuredLLM(
        {
            SupportVerdicts: verdicts(
                ("S1", "supported", ["C1", "C99"]),  # one invented source id: dropped
                ("S2", "supported", ["C99"]),  # only invented ids: the verdict is not trusted
                ("S3", "unsupported", []),  # "unsupported" needs no source
                ("S9", "supported", ["C1"]),  # a statement nobody asked about
                ("S1", "unsupported", []),  # a second verdict for S1: the first one stands
            )
        }
    )
    outcome = ask_judge(llm, build, {"S1": {"C1"}, "S2": {"C1"}, "S3": {"C1"}})
    assert outcome.status == "used"
    assert set(outcome.verdicts) == {"S1", "S3"}
    assert outcome.verdicts["S1"].verdict == "supported"
    assert outcome.verdicts["S1"].source_ids == ["C1"]


def test_a_malformed_judge_answer_is_unavailable_not_a_pass() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: ValueError("not the schema")})
    outcome = ask_judge(llm, build, {"S1": {"C1"}})
    assert (outcome.status, outcome.reason, outcome.verdicts) == (
        "unavailable",
        "malformed_answer",
        {},
    )


def test_the_judge_is_not_called_once_its_cap_is_reached() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: verdicts(("S1", "unsupported", []))})
    limits = budget.limits_for("draft_materials")
    capped = BudgetLimits(**{**limits.__dict__, "max_judge_calls": 0})
    with workflow_budget("draft_materials", limits=capped):
        outcome = ask_judge(llm, build, {"S1": {"C1"}})
    assert (outcome.status, outcome.reason) == ("capped", "cap_reached")
    assert llm.calls == []


def test_the_judge_cap_counts_requests_across_one_action() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: verdicts(("S1", "unsupported", []))})
    limits = budget.limits_for("draft_materials")
    one = BudgetLimits(**{**limits.__dict__, "max_judge_calls": 1})
    with workflow_budget("draft_materials", limits=one) as running:
        first = ask_judge(llm, build, {"S1": {"C1"}})
        second = ask_judge(llm, build, {"S1": {"C1"}})
        assert running.summary()["judge_calls"] == 1
    assert (first.status, second.status) == ("used", "capped")
    assert len(llm.calls) == 1


def test_many_statements_are_asked_in_bounded_requests() -> None:
    ids = [f"S{n}" for n in range(1, MAX_JUDGE_STATEMENTS + 6)]
    seen: list[int] = []

    def answer(messages) -> SupportVerdicts:
        asked = messages[0].content.split("\n")
        seen.append(len(asked))
        return verdicts(*[(i, "unsupported", []) for i in asked])

    outcome = ask_judge(
        FakeStructuredLLM({SupportVerdicts: answer}), build, {i: {"C1"} for i in ids}
    )
    assert seen == [MAX_JUDGE_STATEMENTS, 5]
    assert set(outcome.verdicts) == set(ids)


def test_a_provider_outage_during_the_judge_stops_the_run_instead_of_passing() -> None:
    def down(messages):
        raise LLMServiceError("503 from provider")

    with pytest.raises(LLMServiceError):
        ask_judge(FakeStructuredLLM({SupportVerdicts: down}), build, {"S1": {"C1"}})


def test_the_whole_actions_budget_running_out_is_raised_not_swallowed() -> None:
    def out_of_budget(messages):
        raise BudgetExceededError("stop", limit="max_llm_calls")

    with pytest.raises(BudgetExceededError):
        ask_judge(FakeStructuredLLM({SupportVerdicts: out_of_budget}), build, {"S1": {"C1"}})


# ---------------------------------------------------------------- claims against evidence


def claim(cid: str, text: str, *evidence: str, decision: str = "pending") -> Claim:
    items = [
        Evidence(chunk_id=f"cv.md#{cid}-{n}", doc_name="cv.md", snippet=snippet, relevance=0.9)
        for n, snippet in enumerate(evidence, start=1)
    ]
    return Claim(
        id=cid,
        text=text,
        evidence_chunk_ids=[e.chunk_id for e in items],
        supported=bool(items),
        user_decision=decision,
        evidence=items,
    )


def test_claims_python_can_settle_never_reach_the_model() -> None:
    llm = FakeStructuredLLM({})  # any model call would fail with a KeyError
    judged, outcome = judge_claims(
        [
            claim("C1", CHATBOT, CHATBOT),
            claim("C2", CHATBOT.replace("40", "400"), CHATBOT),
            claim("C3", "Fluent in French."),
        ],
        llm,
    )
    assert outcome is None and llm.calls == []
    by_id = {c.id: c for c in judged}
    assert (by_id["C1"].supported, by_id["C1"].support.verdict) == (True, "supported")
    assert by_id["C1"].support.method == "deterministic"
    assert by_id["C1"].support.evidence_ids == ["cv.md#C1-1"]
    assert (by_id["C2"].supported, by_id["C2"].support.verdict) == (False, "partial")
    assert by_id["C2"].support.rule == "number_not_in_sources"
    assert (by_id["C3"].supported, by_id["C3"].support.rule) == (False, "no_sources")


def test_only_the_paraphrased_claim_is_sent_to_the_judge_and_its_verdict_is_stored() -> None:
    def answer(messages) -> SupportVerdicts:
        return verdicts(("C2", "supported", ["cv.md#C2-1", "made-up#1"]))

    llm = FakeStructuredLLM({SupportVerdicts: answer})
    judged, outcome = judge_claims(
        [
            claim("C1", CHATBOT, CHATBOT),
            claim(
                "C2",
                "Mentored two junior colleagues.",
                "Onboarded and coached 2 new junior analysts.",
            ),
        ],
        llm,
    )
    assert outcome is not None and outcome.status == "used"
    assert len(llm.calls) == 1
    prompt = llm.calls[0][1][-1].content
    assert "C2: Mentored two junior colleagues." in prompt
    assert "C1:" not in prompt  # the settled claim was not sent
    support = judged[1].support
    assert (support.verdict, support.method, support.rule) == ("supported", "llm", "llm_judge")
    assert support.evidence_ids == ["cv.md#C2-1"]  # the invented id is gone
    assert judged[1].supported


def test_a_claim_the_judge_calls_unsupported_is_not_usable() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: verdicts(("C1", "unsupported", []))})
    judged, _ = judge_claims(
        [
            claim(
                "C1",
                "Mentored two junior colleagues.",
                "Onboarded and coached 2 new junior analysts.",
            )
        ],
        llm,
    )
    assert (judged[0].supported, judged[0].support.verdict) == (False, "unsupported")


def test_when_the_judge_fails_claims_are_marked_not_checked() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: ValueError("not the schema")})
    judged, outcome = judge_claims(
        [
            claim(
                "C1",
                "Mentored two junior colleagues.",
                "Onboarded and coached 2 new junior analysts.",
            ),
            claim(
                "C2",
                "Developed a question-answering assistant over course documents.",
                "Built a RAG chatbot that lets classmates ask about lecture notes.",
            ),
        ],
        llm,
    )
    assert outcome.status == "unavailable"
    close, far = judged
    assert (close.support.verdict, close.support.method) == ("not_checked", "none")
    assert close.support.rule == "judge_unavailable"
    assert "not checked" in close.support.reason
    assert close.supported  # close to its evidence: usable, shown as not checked
    assert far.support.verdict == "not_checked"
    assert not far.supported  # shares almost nothing with its evidence: not usable unchecked
    assert "shares almost nothing" in far.support.reason


def test_a_claim_that_states_a_missing_requirement_is_never_supported() -> None:
    evidence = "Built DocuMind with LangChain and deployed it with Docker."
    stated = claim(
        "C1", "Built DocuMind with LangChain and deployed it with Docker on Kubernetes.", evidence
    )
    judged, outcome = judge_claims([stated], FakeStructuredLLM({}), gaps={"R4": "Kubernetes"})
    assert outcome is None
    assert not judged[0].supported
    assert judged[0].support.verdict in ("partial", "unsupported")
    # The name check catches it first here; the gap rule covers lower-case skills.
    lower = claim(
        "C2",
        "Built data pipelines and mentored colleagues in agile delivery.",
        "Built data pipelines.",
    )
    judged, _ = judge_claims(
        [lower], FakeStructuredLLM({SupportVerdicts: verdicts()}), gaps={"R5": "agile delivery"}
    )
    assert judged[0].support.rule == "claims_a_gap"
    assert not judged[0].supported
    assert "agile delivery" in judged[0].support.reason


# ---------------------------------------------------------------- a draft against its claims

PYTHON = "Two years of Python and SQL in data analysis projects."
LED = "Led a team of five engineers."
CONTEXT = DraftContext(
    basics="Name: Alex Example. Languages: English, German. Based in / open to: Berlin.",
    job_names="Junior AI Engineer. Acme GmbH. Berlin",
    posting="Acme GmbH builds AI assistants for 300 clinics. Junior AI Engineer in Berlin.",
)


def approved() -> list[Claim]:
    return [
        claim("C1", CHATBOT, CHATBOT, decision="approved"),
        claim("C2", PYTHON, PYTHON, decision="edited"),
        claim("C3", LED, decision="removed"),
    ]


def drafts(bullets: list[str], *paragraphs: str) -> Drafts:
    return Drafts(
        cv_bullets=bullets,
        cover_letter=CoverLetter(
            recipient_company="Acme GmbH",
            recipient_department=None,
            recipient_city_country="Berlin, Germany",
            recipient_name=None,
            subject="Application: Junior AI Engineer – Acme GmbH",
            salutation="Dear Hiring Team,",
            body_paragraphs=list(paragraphs),
            closing="Kind regards,",
            sender_name="Alex Example",
        ),
        used_claim_ids=["C1", "C2"],
    )


def test_a_draft_made_of_its_approved_claims_passes_without_a_model_call() -> None:
    llm = FakeStructuredLLM({})
    draft = drafts(
        [CHATBOT, PYTHON],
        "I am excited to apply for the Junior AI Engineer role at Acme GmbH.",
        f"I {CHATBOT[0].lower()}{CHATBOT[1:]} Acme GmbH builds AI assistants for 300 clinics.",
        "I look forward to hearing from you.",
    )
    report = check_draft(draft, approved(), CONTEXT, llm)
    assert (report.status, report.judge) == ("passed", "not_needed")
    assert llm.calls == []
    assert [s.id for s in report.statements] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    by_text = {s.text: s for s in report.statements}
    assert by_text[CHATBOT].verdict == "supported"
    assert by_text[CHATBOT].claim_ids == ["C1"]
    assert by_text[CHATBOT].evidence_ids == ["cv.md#C1-1"]  # traceable to the document chunk
    assert by_text["I look forward to hearing from you."].rule == "politeness"
    assert by_text["Acme GmbH builds AI assistants for 300 clinics."].rule == "not_about_candidate"
    assert report.flagged == [] and report.unchecked == []


def test_an_inflated_number_is_flagged_without_a_model_call() -> None:
    llm = FakeStructuredLLM({})
    inflated = CHATBOT.replace("40", "400")
    report = check_draft(drafts([inflated, PYTHON]), approved(), CONTEXT, llm)
    assert (report.status, report.judge) == ("issues", "not_needed")
    flagged = report.flagged
    assert [(s.text, s.verdict, s.method, s.rule) for s in flagged] == [
        (inflated, "partial", "deterministic", "number_not_in_sources")
    ]
    assert flagged[0].claim_ids == ["C1"]
    issue = issues_of(report)[0]
    assert issue.quote == inflated and "400" in issue.reason
    assert llm.calls == []


def test_a_removed_claim_that_comes_back_is_flagged() -> None:
    report = check_draft(
        drafts([CHATBOT], "At my last job I led a team of five engineers."),
        approved(),
        CONTEXT,
        FakeStructuredLLM({}),
    )
    assert report.status == "issues"
    assert [(s.rule, s.verdict) for s in report.flagged] == [("removed_claim", "unsupported")]


def test_a_number_about_the_company_that_no_one_gave_is_not_waved_through() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: verdicts(("S2", "unsupported", []))})
    report = check_draft(
        drafts([CHATBOT], "Acme GmbH serves 9,000 clinics worldwide."), approved(), CONTEXT, llm
    )
    assert len(llm.calls) == 1  # 9,000 is in neither the posting nor a claim: the judge decides
    assert report.status == "issues"
    assert report.flagged[0].method == "llm"


def test_only_paraphrased_sentences_go_to_the_judge_and_its_verdict_names_the_claim() -> None:
    def answer(messages) -> SupportVerdicts:
        return verdicts(("S2", "supported", ["C1"]))

    llm = FakeStructuredLLM({SupportVerdicts: answer})
    paraphrase = "I created a retrieval assistant that my fellow students relied on."
    report = check_draft(drafts([CHATBOT], paraphrase), approved(), CONTEXT, llm)
    assert len(llm.calls) == 1
    prompt = llm.calls[0][1][-1].content
    assert f"S2: {paraphrase}" in prompt
    assert f"S1: {CHATBOT}" not in prompt
    assert (report.status, report.judge) == ("passed", "used")
    judged = report.statements[1]
    assert (judged.verdict, judged.method, judged.claim_ids) == ("supported", "llm", ["C1"])
    assert judged.evidence_ids == ["cv.md#C1-1"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ValueError("not the schema"), "malformed_answer"),
        (verdicts(("S2", "supported", ["C77"])), ""),  # cites a claim that doesn't exist
        (verdicts(), ""),  # no verdict for the sentence it was asked about
    ],
)
def test_a_judge_without_a_usable_verdict_leaves_the_draft_needing_review(answer, reason) -> None:
    llm = FakeStructuredLLM({SupportVerdicts: answer})
    paraphrase = "I created a retrieval assistant that my fellow students relied on."
    report = check_draft(drafts([CHATBOT], paraphrase), approved(), CONTEXT, llm)
    assert report.status == "needs_review"
    assert report.judge_reason == reason
    unchecked = report.unchecked
    assert [(s.text, s.verdict, s.method) for s in unchecked] == [
        (paraphrase, "not_checked", "none")
    ]
    assert "not checked" in unchecked[0].reason or "no verdict" in unchecked[0].reason
    assert report.statements[0].verdict == "supported"  # the Python verdicts still stand


def test_a_capped_judge_leaves_the_draft_needing_review() -> None:
    llm = FakeStructuredLLM({SupportVerdicts: verdicts(("S2", "supported", ["C1"]))})
    limits = budget.limits_for("draft_materials")
    capped = BudgetLimits(**{**limits.__dict__, "max_judge_calls": 0})
    paraphrase = "I created a retrieval assistant that my fellow students relied on."
    with workflow_budget("draft_materials", limits=capped):
        report = check_draft(drafts([CHATBOT], paraphrase), approved(), CONTEXT, llm)
    assert (report.status, report.judge, report.judge_reason) == (
        "needs_review",
        "capped",
        "cap_reached",
    )
    assert llm.calls == []
    assert report.unchecked[0].rule == "judge_capped"


def test_python_only_mode_reports_what_it_could_not_check() -> None:
    paraphrase = "I created a retrieval assistant that my fellow students relied on."
    report = check_draft(drafts([CHATBOT], paraphrase), approved(), CONTEXT, None, use_llm=False)
    assert (report.status, report.judge, report.judge_reason) == (
        "needs_review",
        "unavailable",
        "not_run",
    )


def test_one_section_can_be_checked_alone() -> None:
    draft = drafts([CHATBOT.replace("40", "400")], "I look forward to hearing from you.")
    letter = check_draft(draft, approved(), CONTEXT, FakeStructuredLLM({}), section="cover_letter")
    bullets = check_draft(draft, approved(), CONTEXT, FakeStructuredLLM({}), section="cv_bullets")
    assert (letter.status, letter.checked_section) == ("passed", "cover_letter")
    assert bullets.status == "issues"
    assert draft_statements(draft, "cv_bullets") == [("cv_bullets", CHATBOT.replace("40", "400"))]


def test_the_letter_may_state_the_basics() -> None:
    report = check_draft(
        drafts([CHATBOT], "I speak English and German and am based in Berlin."),
        approved(),
        CONTEXT,
        FakeStructuredLLM({}),
    )
    statement = report.statements[1]
    assert statement.verdict == "supported"
    assert statement.claim_ids == [BASICS_ID]
    assert statement.evidence_ids == []
