# What: offline tests for the evaluation suite in evals/: the datasets are valid, the plain-Python
#       scoring (precision/recall, score spread, ranking) is right, the drafting case reaches
#       the real drafting node with only approved claims, the DeepEval judge adapter works with
#       a fake model, our faithfulness prompt is the one DeepEval uses, the report keeps the
#       hand-written parts of docs/EVALUATION.md, and every result artifact names the
#       configuration that produced it (models, prompt release and versions, live or mocked).
# Why: the real evaluation costs money and runs rarely (evals/run_evals.py). These checks make
#      sure a broken dataset, formula or report template is caught by plain `pytest`.
# Used by: pytest.

import json
import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.agent.state import Drafts
from app.services.onboarding import DEMO_PREFERENCES, DEMO_PROFILE
from evals.data import (
    LabelledRequirement,
    load_chat_questions,
    load_drafting_cases,
    load_labelled_postings,
)
from evals.judge import CANDIDATE_CLAIMS_PROMPT, OpenRouterJudge, make_judge, make_metrics
from evals.report import (
    END_MARKER,
    START_MARKER,
    EvalRun,
    artifact_name,
    render_results,
    run_as_json,
    write_report,
)
from evals.runners import (
    ChatResult,
    DraftResult,
    MetricResult,
    drafting_state,
    faithfulness_context,
    write_drafts,
)
from evals.scoring import (
    ScoreSpread,
    matches_label,
    micro_average,
    ranking_holds,
    score_extraction,
)
from tests.fakes import FakeStructuredLLM

SQL = LabelledRequirement(label="Advanced SQL", keywords=["sql"])
PYTHON = LabelledRequirement(label="Python", keywords=["python"])
GERMAN = LabelledRequirement(label="German C1", keywords=["german", "deutsch"])

# ---------------------------------------------------------------- datasets


def test_labelled_postings_are_complete() -> None:
    postings = load_labelled_postings()
    assert 8 <= len(postings) <= 10
    assert len({p.id for p in postings}) == len(postings)
    for posting in postings:
        assert len(posting.text) > 300, posting.id  # the file exists and is a real posting
        assert posting.must


def test_drafting_cases_have_approved_and_removed_claims() -> None:
    cases = load_drafting_cases()
    assert len(cases) == 5
    for case in cases:
        assert case.approved and case.removed
        assert case.posting_text
        assert not set(case.approved) & set(case.removed)


def test_chat_questions_load() -> None:
    assert len(load_chat_questions()) >= 5


# ---------------------------------------------------------------- extraction scoring


def test_matches_label_ignores_case_and_pads_edges() -> None:
    assert matches_label("Strong SQL skills", SQL)
    assert not matches_label("Strong Python", SQL)
    r_label = LabelledRequirement(label="R", keywords=[" r "])
    assert matches_label("R", r_label)  # padding lets a one-letter keyword match alone
    assert not matches_label("React", r_label)


def test_split_requirements_are_all_correct() -> None:
    # "SQL and Python" split into two items: both match a label, nothing is extra.
    score = score_extraction("job", [SQL, PYTHON], ["Good SQL", "Python 3", "Advanced SQL"])
    assert score.precision == 1.0
    assert score.recall == 1.0
    assert score.extra_predictions == []


def test_extra_missed_and_demoted_requirements() -> None:
    score = score_extraction(
        "job", [SQL, PYTHON, GERMAN], ["SQL", "Team player"], predicted_nices=["Some German"]
    )
    assert score.precision == 0.5  # "Team player" is not a labelled must-have
    assert score.recall == pytest.approx(1 / 3)
    assert score.extra_predictions == ["Team player"]
    assert score.missed_labels == ["Python", "German C1"]
    assert score.demoted_labels == ["German C1"]  # found, but with the wrong importance


def test_no_predictions_means_full_precision_zero_recall() -> None:
    score = score_extraction("job", [SQL], [])
    assert score.precision == 1.0
    assert score.recall == 0.0
    assert score.f1 == 0.0


def test_micro_average_counts_every_requirement_once() -> None:
    a = score_extraction("a", [SQL], ["SQL", "Fluff"])  # 1 of 2 right, 1 of 1 found
    b = score_extraction("b", [SQL, PYTHON], ["SQL"])  # 1 of 1 right, 1 of 2 found
    precision, recall, f1 = micro_average([a, b])
    assert precision == pytest.approx(2 / 3)
    assert recall == pytest.approx(2 / 3)
    assert f1 == pytest.approx(2 / 3)


# ---------------------------------------------------------------- fit-score consistency


def test_score_spread() -> None:
    spread = ScoreSpread("job", [70, 74, 72])
    assert spread.mean == 72
    assert spread.range == 4
    assert spread.stdev == pytest.approx(1.633, abs=0.001)
    assert ScoreSpread("job", [80]).stdev == 0.0


def test_ranking_needs_every_run_in_order() -> None:
    good, partial, poor = (
        ScoreSpread("g", [80, 85]),
        ScoreSpread("p", [50, 60]),
        ScoreSpread("x", [20, 30]),
    )
    assert ranking_holds([good, partial, poor])
    # The averages are still in order, but one partial run beat one good run.
    assert not ranking_holds([ScoreSpread("g", [80, 85]), ScoreSpread("p", [50, 81]), poor])
    assert not ranking_holds([good, ScoreSpread("p", []), poor])


# ---------------------------------------------------------------- drafting runner


def test_drafting_case_reaches_the_real_node_without_removed_claims() -> None:
    case = load_drafting_cases()[0]
    llm = FakeStructuredLLM(
        {
            Drafts: Drafts(
                cv_bullets=["- Built DocuMind"],
                cover_letter="Dear team,\n\nI built DocuMind.",
                used_claim_ids=["C1", "X1"],
            )
        }
    )
    result = write_drafts(llm, case, DEMO_PROFILE, DEMO_PREFERENCES)

    assert result.error == ""
    assert result.cv_bullets == ["Built DocuMind"]  # the node's own clean-up ran
    assert result.words == 5
    assert not result.removed_claim_leaked
    prompt = "\n".join(str(m.content) for m in llm.calls[0][1])
    assert case.approved[0] in prompt
    assert case.removed[0] not in prompt
    assert case.gaps[0].honest_positioning in prompt


def test_removed_claim_in_the_letter_is_reported() -> None:
    case = load_drafting_cases()[0]
    leaked = Drafts(cv_bullets=[], cover_letter=f"Also: {case.removed[0]}.", used_claim_ids=[])
    result = write_drafts(FakeStructuredLLM({Drafts: leaked}), case, DEMO_PROFILE, DEMO_PREFERENCES)
    assert result.removed_claim_leaked


def test_drafting_state_marks_claims() -> None:
    state = drafting_state(load_drafting_cases()[1])
    decisions = {c.user_decision for c in state["claims"]}
    assert decisions == {"approved", "removed"}
    assert [m.status for m in state["fit"].matches] == ["missing", "missing", "missing"]


def test_faithfulness_context_leaves_out_removed_claims() -> None:
    case = load_drafting_cases()[0]
    context = "\n".join(faithfulness_context(case, DEMO_PROFILE))
    assert all(claim in context for claim in case.approved)
    assert case.removed[0] not in context
    assert "Alex Novak is applying for the Junior AI Engineer" in context


# ---------------------------------------------------------------- the DeepEval judge


class _Verdict(BaseModel):
    verdict: str


class _FakeJudgeLLM:
    """Answers structured requests with a fixed object, or fails them, and text with "{}"."""

    def __init__(self, structured_fails: bool = False) -> None:
        self.structured_fails = structured_fails

    def with_structured_output(self, schema):
        fails = self.structured_fails

        class _Runnable:
            def invoke(self, prompt):
                if fails:
                    raise ValueError("schema not supported")
                return schema(verdict="yes")

        return _Runnable()

    def invoke(self, prompt):
        class _Message:
            content = '{"verdict": "no"}'

        return _Message()


def test_judge_returns_schema_objects() -> None:
    judge = OpenRouterJudge(_FakeJudgeLLM(), "openai/gpt-4.1-mini")
    assert judge.generate("prompt", schema=_Verdict) == _Verdict(verdict="yes")
    assert judge.get_model_name() == "openai/gpt-4.1-mini (via OpenRouter)"


def test_judge_falls_back_to_json_text() -> None:
    judge = OpenRouterJudge(_FakeJudgeLLM(structured_fails=True), "m")
    assert judge.generate("prompt", schema=_Verdict) == '{"verdict": "no"}'
    assert judge.generate("prompt") == '{"verdict": "no"}'


def test_faithfulness_uses_our_candidate_facts_prompt() -> None:
    metrics = make_metrics(make_judge(_FakeJudgeLLM(), "m"))
    assert set(metrics) == {"faithfulness", "answer_relevancy", "tailoring"}
    # The override hook is the fragile part of DeepEval's API, so check the real render path.
    prompt = metrics["faithfulness"]._get_prompt("generate_claims", actual_output="LETTER")
    assert prompt == CANDIDATE_CLAIMS_PROMPT.format(actual_output="LETTER")
    assert "opinions, motivation" in prompt


# ---------------------------------------------------------------- the report


def _sample_run() -> EvalRun:
    good = MetricResult(score=0.95, passed=True, reason="All backed.")
    return EvalRun(
        started_at="2026-10-29 12:00",
        app_model="openai/gpt-4o-mini",
        judge_model="openai/gpt-4.1-mini",
        prompt_version="test",
        extraction=[score_extraction("job_a", [SQL, PYTHON], ["SQL", "Fluff | pipe"])],
        drafting=[
            DraftResult("case_a", "letter", [], 120, False, good, good),
            DraftResult("case_b", error="StructuredOutputError: cut off"),
        ],
        chat=[ChatResult("Q?", "A.", ["search_my_experience"], good)],
        consistency=[ScoreSpread("good", [80, 82]), ScoreSpread("poor", [30, 30])],
        costs={"extraction (app)": {"tokens": 1234, "cost_usd": 0.0012}},
    )


def test_render_results_has_every_section() -> None:
    text = render_results(_sample_run())
    for heading in ("### Summary", "per posting", "per case", "per question", "consistency"):
        assert heading in text
    assert "0.50 / 0.50 / 0.50 ❌" in text  # precision / recall / F1 below target
    assert "Drafting failed: StructuredOutputError" in text
    assert "Fluff / pipe" in text  # a pipe would break the Markdown table
    assert "| Fit score | Every run ranks good > partial > poor | ✅ |" in text
    assert "1,234" in text


def test_skipped_parts_are_left_out() -> None:
    run = _sample_run()
    run.drafting = run.chat = None
    text = render_results(run)
    assert "Drafting" not in text
    assert "Copilot chat" not in text


def test_write_report_keeps_the_hand_written_text(tmp_path) -> None:
    doc = tmp_path / "EVALUATION.md"
    doc.write_text(f"# Evaluation\nIntro.\n{START_MARKER}\nold results\n{END_MARKER}\nAnalysis.\n")
    json_path = tmp_path / "results" / "latest.json"

    write_report(_sample_run(), doc, json_path)

    text = doc.read_text()
    assert text.startswith("# Evaluation\nIntro.\n")
    assert text.endswith(f"{END_MARKER}\nAnalysis.\n")
    assert "old results" not in text
    assert "### Summary" in text
    assert '"extraction_micro"' in json_path.read_text()


def test_write_report_appends_without_markers(tmp_path) -> None:
    doc = tmp_path / "EVALUATION.md"
    doc.write_text("# Evaluation\n")
    write_report(_sample_run(), doc, tmp_path / "latest.json")
    assert doc.read_text().count(START_MARKER) == 1


# ---------------------------------------------------------------- which configuration?

RESULTS_DIR = Path(__file__).resolve().parent.parent / "evals" / "results"


def _configured_run() -> EvalRun:
    run = _sample_run()
    run.drafting = run.consistency = None
    run.prompt_version = "2026-12-01.1+d824aadd"
    run.app_provider = run.judge_provider = "openai"
    run.gateway = "openrouter"
    run.app_temperature = 0.2
    run.prompt_versions = {"requirements_extraction": "59a258a7810d", "topic_guard": "0a92"}
    run.prompts_used = {"extraction (app)": {"requirements_extraction": "59a258a7810d"}}
    run.code_revision = "473dc85-dirty"
    return run


def test_the_report_names_the_configuration_that_produced_the_numbers() -> None:
    text = render_results(_configured_run())

    assert "### Configuration of this run" in text
    assert "| Run | 2026-10-29 12:00, **live** |" in text
    assert "| App model | `openai/gpt-4o-mini` (provider `openai`, via openrouter) |" in text
    assert "| Prompt release | `2026-12-01.1+d824aadd` |" in text
    assert "| Code revision | `473dc85-dirty` |" in text
    assert (
        "| Prompts rendered: extraction (app) | `requirements_extraction` `59a258a7810d` |" in text
    )
    assert (
        "| Raw results | `evals/results/2026-10-29_1200_prompt-2026-12-01.1+d824aadd_"
        "extraction+chat.json` |" in text
    )


def test_a_mocked_run_is_labelled_everywhere() -> None:
    run = _configured_run()
    run.mode = "mocked"

    assert artifact_name(run).endswith("_extraction+chat_mocked.json")
    text = render_results(run)
    assert "**mocked** (stand-in answers: not a quality measurement)" in text
    assert "Mode: mocked." in text
    assert run_as_json(run)["mode"] == "mocked"


def test_a_run_without_recorded_prompt_versions_says_so() -> None:
    text = render_results(_sample_run())  # as artifacts from before the registry look

    assert "| Per-prompt versions | not recorded for this run |" in text


def test_the_artifact_holds_the_whole_configuration() -> None:
    data = run_as_json(_configured_run())

    assert data["schema"] == 2 and data["parts"] == ["extraction", "chat"]
    assert data["artifact"] == artifact_name(_configured_run())
    assert (data["mode"], data["app_provider"], data["gateway"]) == ("live", "openai", "openrouter")
    assert data["prompt_version"] == "2026-12-01.1+d824aadd"
    assert data["prompt_versions"]["requirements_extraction"] == "59a258a7810d"
    assert data["prompts_used"] == {"extraction (app)": {"requirements_extraction": "59a258a7810d"}}
    assert data["code_revision"] == "473dc85-dirty"
    json.dumps(data)  # plain data


def test_a_later_run_never_replaces_an_earlier_artifact(tmp_path) -> None:
    doc = tmp_path / "EVALUATION.md"
    latest = tmp_path / "results" / "latest.json"
    full, partial = _configured_run(), _configured_run()
    partial.chat = None
    partial.started_at = "2026-10-29 12:20"

    first = write_report(full, doc, latest)
    second = write_report(partial, doc, latest)
    again = write_report(partial, doc, latest)  # the same minute, the same parts

    assert first.name == "2026-10-29_1200_prompt-2026-12-01.1+d824aadd_extraction+chat.json"
    assert second.name == "2026-10-29_1220_prompt-2026-12-01.1+d824aadd_extraction.json"
    assert again.name == second.name.replace(".json", "-2.json")
    assert json.loads(first.read_text())["chat"] is not None  # the full run's output is kept
    assert json.loads(latest.read_text())["artifact"] == again.name
    assert json.loads(latest.read_text())["chat"] is None


def test_run_mode_is_decided_from_the_model_object() -> None:
    from langchain_openai import ChatOpenAI

    from evals.run_evals import run_mode

    real = ChatOpenAI(model="openai/gpt-4o-mini", api_key="test-key", base_url="http://localhost")
    assert run_mode(real) == "live"
    assert run_mode(FakeStructuredLLM({})) == "mocked"


def test_committed_artifacts_name_their_configuration() -> None:
    """Every file in evals/results/ says which prompt release produced it and how."""
    artifacts = sorted(RESULTS_DIR.glob("*.json"))
    assert artifacts
    for path in artifacts:
        data = json.loads(path.read_text())
        assert data.get("prompt_version"), path.name
        # "transcribed": summary numbers copied from the doc; the raw output was not kept.
        # "deterministic": a judge calibration of the Python checks alone. No model was
        # involved, so the artifact must name that judge and record zero model requests.
        assert data.get("mode") in ("live", "mocked", "transcribed", "deterministic"), path.name
        if data["mode"] == "deterministic":
            from evals.judge_calibration import DETERMINISTIC_JUDGE

            assert data.get("kind") == "judge_calibration", path.name
            assert data.get("judge_model") == DETERMINISTIC_JUDGE, path.name
            assert data.get("app_model") == DETERMINISTIC_JUDGE, path.name
            assert data.get("model_calls") == 0, path.name
            assert path.name.endswith("_deterministic.json"), path.name
        assert data.get("app_model") and data.get("parts"), path.name
        if path.name != "latest.json":
            assert data["artifact"] == path.name
            assert f"prompt-{data['prompt_version']}" in path.name
    latest = json.loads((RESULTS_DIR / "latest.json").read_text())
    assert (RESULTS_DIR / latest["artifact"]).exists()  # "latest" points at a named artifact


def test_the_doc_admits_it_when_the_shipped_prompts_were_not_measured() -> None:
    """The review finding this guards: results measured with one prompt version were quoted
    for an app that shipped another. If no committed live artifact was produced with the
    prompt release this code ships, docs/EVALUATION.md must say so in plain words."""
    from app.prompts import registry

    shipped = registry.release_label()
    measured = [
        path.name
        for path in RESULTS_DIR.glob("*.json")
        if (data := json.loads(path.read_text())).get("prompt_version") == shipped
        and data.get("mode") == "live"
    ]
    doc = (RESULTS_DIR.parent.parent / "docs" / "EVALUATION.md").read_text()

    if not measured:
        assert "have NOT been re-measured" in doc
    # Every artifact the doc names exists.
    for name in set(re.findall(r"evals/results/([\w.+-]+\.json)", doc)):
        assert (RESULTS_DIR / name).exists(), name


# ---------------------------------------------------------------- the judge model's retries


def test_judge_model_is_built_with_sdk_retries(monkeypatch) -> None:
    """DeepEval calls the judge model directly, outside `invoke_structured`, which owns the
    retries of the app's own calls. `get_llm()` defaults to no SDK retries, so the judge must
    ask for them, or one 429 during an evaluation fails a whole metric."""
    from langchain_openai import ChatOpenAI

    from app.agent.llm import get_llm
    from app.config import Settings
    from evals.judge import JUDGE_MAX_RETRIES, judge_llm

    settings = Settings(openrouter_api_key="sk-or-test-not-real", JOBCOPILOT_OFFLINE=False)

    judge = judge_llm("openai/gpt-4.1-mini", settings)  # building a client sends nothing

    assert isinstance(judge, ChatOpenAI)
    assert JUDGE_MAX_RETRIES == 2 and judge.max_retries == 2
    assert (judge.model_name, judge.temperature, judge.max_tokens) == (
        "openai/gpt-4.1-mini",
        0.0,
        4000,
    )
    # The app's own model keeps the SDK's retries off: `invoke_*` are its one retry owner.
    assert get_llm(settings).max_retries == 0


def test_both_evaluation_entry_points_build_the_judge_through_judge_llm() -> None:
    """`run_evals.py` and the `metrics` fixture of evals/conftest.py must not create the judge
    with a bare `get_llm(...)` again (that is how the retries got lost)."""
    evals_dir = RESULTS_DIR.parent
    for name in ("run_evals.py", "conftest.py"):
        source = (evals_dir / name).read_text()
        assert "judge_llm(" in source, name
        bare = [
            line.strip()
            for line in source.splitlines()
            if "get_llm(" in line and "judge" in line.lower() and "judge_llm(" not in line
        ]
        assert bare == [], f"{name}: {bare}"
