# What: tests for grounded generation: the Python rules that keep the fit analysis and the
#       planned claims inside what the user's documents show (app/agent/nodes/fit.py,
#       claims.py, evidence.py).
# Why: a model can cite an id that doesn't exist, cite the profile for a skill, or call "5
#      years" met with two. None of that may raise the fit score or become a claim: a missing
#      must-have becomes a question to the user instead.
# Used by: pytest.

import pytest
from langgraph.types import Command

from app.agent.nodes.fit import PROFILE_CHUNK_ID, gap_questions, ground_status, years_in
from app.agent.state import (
    ClaimPlan,
    Evidence,
    FitAssessment,
    MatchClassification,
    PlannedClaim,
    Requirement,
    RequirementMatch,
    SupportVerdicts,
)
from tests.graph_fakes import answer_fit, fake_search, make_deps, make_llm, run


def requirement(text: str, importance: str = "must", rid: str = "R1") -> Requirement:
    return Requirement(id=rid, text=text, category="skill", importance=importance)


def chunk(snippet: str, chunk_id: str = "cv.md#0") -> Evidence:
    return Evidence(chunk_id=chunk_id, doc_name="cv.md", snippet=snippet, relevance=0.9)


PROFILE = chunk(
    "Seniority: junior. Languages: English C1, German B1. Locations: Berlin.", PROFILE_CHUNK_ID
)


# ---------------------------------------------------------------- ground_status


def test_years_are_read_from_digits_and_words() -> None:
    assert years_in("3+ years of Python, two years of SQL") == [3.0, 2.0]
    assert years_in("Python and SQL") == []


@pytest.mark.parametrize("status", ["met", "partial"])
def test_a_status_without_real_evidence_becomes_missing(status: str) -> None:
    assert ground_status(requirement("Kubernetes"), status, [])[:2] == (
        "missing",
        "no_valid_evidence",
    )


def test_missing_is_never_changed() -> None:
    assert ground_status(requirement("Kubernetes"), "missing", [chunk("Kubernetes")]) == (
        "missing",
        None,
        "",
    )


def test_the_profile_alone_does_not_prove_a_skill() -> None:
    status, rule, note = ground_status(requirement("Kubernetes"), "met", [PROFILE])
    assert (status, rule) == ("missing", "profile_does_not_show_it")
    assert "profile" in note


def test_the_profile_can_carry_what_it_really_states() -> None:
    assert ground_status(requirement("German B1"), "met", [PROFILE])[:2] == ("met", None)


def test_fewer_years_than_asked_is_partial_not_met() -> None:
    status, rule, note = ground_status(
        requirement("5 years of Python"), "met", [chunk("Two years of Python and SQL.")]
    )
    assert (status, rule) == ("partial", "fewer_years_than_asked")
    assert "5" in note and "2" in note


def test_evidence_that_states_no_duration_is_left_as_judged() -> None:
    cited = [chunk("Built data pipelines in Python.")]
    assert ground_status(requirement("5 years of Python"), "met", cited)[:2] == ("met", None)


def test_evidence_about_another_topic_does_not_count_as_full_support() -> None:
    """A wrong relevance grade let a hobby through as evidence for "Kubernetes": "met" with
    evidence that shares no word with the requirement is lowered to partial, never kept."""
    hobby = [chunk("Captain of the university chess team.", "hobbies.md#0")]
    status, rule, note = ground_status(requirement("Kubernetes"), "met", hobby)
    assert (status, rule) == ("partial", "evidence_shares_no_words")
    assert "doesn't mention" in note
    # Shared wording (also a different word form) leaves the status as the model judged it.
    pipelines = [chunk("Implemented nightly Airflow pipelines.")]
    assert ground_status(requirement("Building data pipelines"), "met", pipelines)[:2] == (
        "met",
        None,
    )
    # "partial" is not lowered further by this rule.
    assert ground_status(requirement("Kubernetes"), "partial", hobby)[:2] == ("partial", None)


def test_enough_years_stay_met_and_a_check_never_raises_a_status() -> None:
    six = [chunk("Six years of Python.")]
    assert ground_status(requirement("5 years of Python"), "met", six)[0] == "met"
    assert ground_status(requirement("5 years of Python"), "partial", six)[0] == "partial"


# ---------------------------------------------------------------- gap questions


def test_every_must_have_that_is_not_met_becomes_a_question() -> None:
    requirements = [
        requirement("Python", rid="R1"),
        requirement("Kubernetes", rid="R2"),
        requirement("Team leadership", rid="R3"),
        requirement("Rust", "nice", rid="R4"),
    ]

    def match(rid: str, status: str) -> RequirementMatch:
        return RequirementMatch(
            requirement_id=rid, status=status, evidence=[], explanation="", honest_positioning=None
        )

    questions = gap_questions(
        requirements, [match("R1", "met"), match("R2", "missing"), match("R3", "partial")]
    )
    assert [(q.requirement_id, q.status) for q in questions] == [
        ("R2", "missing"),
        ("R3", "partial"),
    ]
    assert "Kubernetes" in questions[0].question
    assert "don't show it" in questions[0].question
    assert "no draft will claim it" in questions[0].question
    assert "only part of it" in questions[1].question


# ---------------------------------------------------------------- through the graph


def overclaiming_fit(messages) -> FitAssessment:
    """A model that calls everything met: real ids where it has them, else an invented id or
    the profile."""
    honest = answer_fit(messages)
    matches = []
    for m in honest.matches:
        ids = m.supporting_chunk_ids or ["invented#1", PROFILE_CHUNK_ID]
        matches.append(
            MatchClassification(
                requirement_id=m.requirement_id,
                status="met",
                supporting_chunk_ids=ids,
                explanation="Looks fine.",
                honest_positioning=None,
            )
        )
    return honest.model_copy(update={"matches": matches})


def must_have_kubernetes():
    from tests.graph_fakes import REQUIREMENTS

    items = [r.model_copy() for r in REQUIREMENTS.requirements]
    items[2] = items[2].model_copy(update={"importance": "must"})
    return REQUIREMENTS.model_copy(update={"requirements": items})


def test_an_unsupported_met_does_not_raise_the_fit_score() -> None:
    from app.agent.state import RequirementList

    honest_graph, honest_config = run(
        make_deps(make_llm({RequirementList: must_have_kubernetes()}))
    )
    honest = honest_graph.get_state(honest_config).values["fit"]
    graph, config = run(
        make_deps(
            make_llm({RequirementList: must_have_kubernetes(), FitAssessment: overclaiming_fit})
        )
    )
    fit = graph.get_state(config).values["fit"]

    assert fit.score == honest.score < 100
    kubernetes = fit.matches[2]
    assert kubernetes.status == "missing"
    assert kubernetes.evidence == []
    assert kubernetes.grounding_rule == "profile_does_not_show_it"
    assert kubernetes.claimed_status == "met"
    assert "Downgraded" in kubernetes.explanation
    # The gap is put to the user as a question, not turned into experience.
    assert [(q.requirement_id, q.status) for q in fit.gap_questions] == [("R3", "missing")]
    assert "Kubernetes" in fit.gap_questions[0].question
    # The fit review (the first human checkpoint) carries it.
    payload = graph.get_state(config).tasks[0].interrupts[0].value
    assert payload["type"] == "fit_review"
    assert payload["fit"]["gap_questions"][0]["requirement_id"] == "R3"


def gap_filling_planner(messages) -> ClaimPlan:
    """A planner that turns the missing skill into experience, citing a real chunk."""
    return ClaimPlan(
        claims=[
            PlannedClaim(text="Two years of Python and SQL.", evidence_ids=["cv.md#0"]),
            PlannedClaim(
                text="Two years of Python and SQL, with kubernetes in production.",
                evidence_ids=["cv.md#0"],
            ),
            PlannedClaim(text="Deployed services on Kubernetes.", evidence_ids=["made-up#3"]),
        ]
    )


def test_a_missing_skill_never_becomes_a_supported_claim() -> None:
    llm = make_llm({ClaimPlan: gap_filling_planner, SupportVerdicts: SupportVerdicts(verdicts=[])})
    graph, config = run(make_deps(llm))
    graph.invoke(Command(resume={"action": "continue"}), config)
    claims = {c.text: c for c in graph.get_state(config).values["claims"]}

    backed = claims["Two years of Python and SQL."]
    assert backed.supported and backed.support.verdict == "supported"
    gap = claims["Two years of Python and SQL, with kubernetes in production."]
    assert not gap.supported
    assert gap.support.verdict in ("partial", "unsupported")
    invented = claims["Deployed services on Kubernetes."]
    assert not invented.supported
    assert invented.evidence_chunk_ids == []  # the made-up id was dropped in Python
    assert invented.support.rule == "no_sources"


# ---------------------------------------------------------------- degraded retrieval


class DegradedHits(list):
    """What the hybrid search returns when the embedding search failed (app/rag/hybrid.py)."""

    degraded = True
    degraded_message = "Meaning-based search is unavailable; matched exact words only."


def test_degraded_retrieval_is_recorded_and_warned_about_once() -> None:
    deps = make_deps()
    deps.search = lambda query, k: DegradedHits(fake_search(query, k))
    graph, config = run(deps)
    values = graph.get_state(config).values
    assert values["evidence_degraded"] is True
    assert values["warnings"].count(DegradedHits.degraded_message) == 1
    assert values["fit"] is not None  # the analysis still ran, on exact-word matches


def test_normal_retrieval_sets_no_degraded_flag() -> None:
    graph, config = run(make_deps())
    values = graph.get_state(config).values
    assert not values.get("evidence_degraded")
