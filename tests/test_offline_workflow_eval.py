# What: runs the offline workflow evaluation (evals/offline/) inside the test suite and pins
#       its outcomes: every labelled case passes, no unsupported claim is called supported, no
#       invalid answer is accepted, approvals are enforced; the command writes a labelled
#       artifact and exits non-zero when a case regresses.
# Why: CI must catch a regression in grounding, the runtime judge, review states, approvals
#      or failure handling, for free and the same way every time.
# Used by: pytest.

import dataclasses
import json
import re
from pathlib import Path

import pytest

from evals.offline import run as offline_run
from evals.offline.harness import CASES_PATH, Case, load_cases, run_case
from evals.offline.scripted import load_world

REQUIRED_CATEGORIES = {
    "success",
    "unsupported_claim",
    "missing_evidence",
    "irrelevant_retrieval",
    "invalid_output",
    "interrupted_approval",
    "unavailable_provider",
    "runtime_judge",
    "cost_control",
}


@pytest.fixture(scope="module")
def scripted_results() -> list:
    return offline_run.run_all(load_cases(), "scripted")


def test_the_set_covers_every_failure_that_matters() -> None:
    cases = load_cases().cases
    assert {c.category for c in cases} >= REQUIRED_CATEGORIES
    assert len(cases) >= 15


def test_every_labelled_case_passes_with_the_scripted_model(scripted_results) -> None:
    failures = {r.id: r.failures for r in scripted_results if not r.passed}
    assert failures == {}


def test_the_numbers_that_must_not_regress(scripted_results) -> None:
    summary = offline_run.summarise(scripted_results)
    assert summary["claim_support"]["false_positive"] == 0  # nothing unsupported "supported"
    assert summary["claim_support"]["claims"] >= 40
    assert summary["schema_validity"]["invalid"] > 0  # the set does contain invalid answers…
    assert summary["schema_validity"]["invalid_accepted"] == 0  # …and none was accepted
    assert summary["approval_enforcement"]["result"] == "pass"
    assert summary["approval_enforcement"]["checks"] >= 10
    assert summary["flagged_statements"]["missed"] == 0
    assert summary["cost_and_latency"]["calls"] > 0


def test_the_offline_provider_cases_pass() -> None:
    results = offline_run.run_all(load_cases(), "offline")
    assert results and all(r.passed for r in results), [r.failures for r in results]


def test_a_wrong_expectation_is_reported_not_hidden() -> None:
    """The checks really compare: a case whose labels are wrong fails, step by step."""
    case = {c.id: c for c in load_cases().cases}["interrupted_approval"]
    steps = [dict(s) for s in case.steps]
    before_approval = next(i for i, s in enumerate(steps) if s["do"] == "mark_applied")
    steps[before_approval] = {"do": "mark_applied", "expect": {"ok": True}}
    wrong = dataclasses.replace(case, steps=steps, expect={**case.expect, "score": 99})

    result = run_case(wrong, load_world())

    assert not result.passed
    assert "step mark_applied.ok: expected True, got False" in result.failures
    assert "score: expected 99, got 77" in result.failures
    assert False in result.approval_checks


def _cases_file(tmp_path: Path, cases: list[Case]) -> Path:
    data = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    data["cases"] = [dataclasses.asdict(c) for c in cases]
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_command_writes_a_labelled_artifact(tmp_path) -> None:
    code = offline_run.main(["--case", "success_full", "--results-dir", str(tmp_path)])

    assert code == offline_run.EXIT_OK
    [path] = list(tmp_path.glob("*.json"))
    assert re.search(r"_prompt-.+_workflow-offline_mocked\.json$", path.name)
    data = json.loads(path.read_text())
    assert (data["mode"], data["kind"], data["provider"]) == ("mocked", "workflow_eval", "scripted")
    assert data["app_model"] == data["judge_model"] == "scripted/eval"
    assert data["dataset"]["cases"] == 1 and data["parts"] == ["workflow"]
    assert f"prompt-{data['prompt_version']}" in path.name and data["artifact"] == path.name
    assert data["prompt_versions"] and "code_revision" in data
    assert data["summary"]["passed"] == 1


def test_the_command_exits_non_zero_on_a_regression(tmp_path) -> None:
    case = {c.id: c for c in load_cases().cases}["success_full"]
    broken = dataclasses.replace(case, expect={**case.expect, "stage": "fit_review"})
    cases_file = _cases_file(tmp_path, [broken])

    code = offline_run.main(["--cases-file", str(cases_file), "--no-write"])

    assert code == offline_run.EXIT_REGRESSION
    assert not list(tmp_path.glob("*_mocked.json"))


def test_a_broken_fixture_produces_no_numbers(tmp_path) -> None:
    case = load_cases().cases[0]
    with pytest.raises(ValueError):
        load_cases(_cases_file(tmp_path, [case, case]))  # a repeated id


def test_the_evaluation_does_not_depend_on_the_test_helpers() -> None:
    """CI runs `python -m evals.offline.run` on its own: nothing may come from tests/."""
    folder = Path(offline_run.__file__).parent
    for source in folder.glob("*.py"):
        assert not re.search(r"^\s*(from|import) tests\b", source.read_text(), re.M), source
