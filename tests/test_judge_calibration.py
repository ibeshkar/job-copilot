# What: tests for the judge calibration (evals/judge_calibration.py) and its labelled set
#       (data/fixtures/evals/judge_calibration/items.json): the set is large and varied
#       enough, the agreement numbers are computed correctly, the Python checks never call a
#       labelled-unsupported claim supported, the artifact names its configuration, and the
#       paid mode refuses to start without explicit cost acceptance.
# Why: a judge is itself a classifier that can be wrong. These tests keep the measurement of
#      it honest and stop the deterministic checks from silently getting worse.
# Used by: pytest.

import json

import pytest

from evals import judge_calibration as jc

REQUIRED_CATEGORIES = {
    "paraphrase",
    "numeric_mismatch",
    "inflated_seniority",
    "wrong_employer_or_date",
    "true_but_uncited",
}


@pytest.fixture(scope="module")
def dataset() -> jc.Dataset:
    return jc.load_items()


@pytest.fixture(scope="module")
def deterministic(dataset) -> jc.Calibration:
    return jc.calibrate(dataset, "deterministic")


# ---------------------------------------------------------------- the labelled set


def test_the_set_is_large_varied_and_explained(dataset) -> None:
    items = dataset.items
    assert len(items) >= jc.MIN_ITEMS
    assert {item.category for item in items} >= REQUIRED_CATEGORIES
    assert {item.label for item in items} == set(jc.LABELS)
    assert all(item.rationale.strip() and item.evidence for item in items)
    assert {item.split for item in items} == {"dev", "holdout"}
    assert "not an independent annotator" in dataset.labelled_by


def _write_items(tmp_path, items: list[dict]):
    data = json.loads(jc.ITEMS_PATH.read_text(encoding="utf-8"))
    data["items"] = items
    path = tmp_path / "items.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_a_broken_fixture_produces_no_numbers(tmp_path) -> None:
    raw = json.loads(jc.ITEMS_PATH.read_text(encoding="utf-8"))["items"]
    with pytest.raises(ValueError):
        jc.load_items(_write_items(tmp_path, [raw[0], raw[0]]))  # a repeated id
    with pytest.raises(ValueError):
        jc.load_items(_write_items(tmp_path, [{**raw[0], "label": "mostly"}]))


# ---------------------------------------------------------------- the arithmetic


def test_kappa_and_per_class_numbers_match_a_hand_computed_example() -> None:
    pairs = [
        ("supported", "supported"),
        ("supported", "partially"),
        ("partially", "partially"),
        ("unsupported", "unsupported"),
    ]
    # Observed 3/4; chance = (2*1 + 1*2 + 1*1) / 16 = 5/16 → (0.75 - 0.3125) / 0.6875.
    assert jc.cohen_kappa(pairs) == round((0.75 - 5 / 16) / (1 - 5 / 16), 3)
    result = jc.agreement(pairs)
    assert (result.items, result.correct, result.accuracy) == (4, 3, 0.75)
    assert result.per_class["supported"] == {
        "precision": 1.0,
        "recall": 0.5,
        "labelled": 2,
        "predicted": 1,
    }
    assert result.per_class["partially"]["precision"] == 0.5
    assert (result.wrongly_supported, result.wrongly_rejected) == (0, 1)
    assert jc.cohen_kappa([]) is None
    assert jc.cohen_kappa([("supported", "supported")]) is None  # one class: undefined


# ---------------------------------------------------------------- the deterministic checks


def test_the_python_checks_never_call_an_unbacked_claim_supported(deterministic) -> None:
    assert deterministic.overall.wrongly_supported == 0
    assert deterministic.settled.wrongly_supported == 0
    # Floors at the measured values of release 2026-12-01.2 (docs/EVALUATION.md): a rule
    # change that makes the settled verdicts worse fails here.
    assert deterministic.settled.items >= 45
    assert deterministic.settled.accuracy >= 0.83
    assert deterministic.settled.binary_accuracy >= 0.97
    assert deterministic.by_split["holdout"]["settled"].accuracy >= 0.9
    assert deterministic.model_calls == 0


def test_every_disagreement_is_listed_for_inspection(deterministic, dataset) -> None:
    labels = {item.id: item.label for item in dataset.items}
    wrong = {p.item_id for p in deterministic.predictions if labels[p.item_id] != p.predicted}
    assert {d.id for d in deterministic.disagreements} == wrong
    assert all(d.claim and d.rule for d in deterministic.disagreements)
    report = jc.render(deterministic)
    assert f"Disagreements ({len(wrong)})" in report
    for miss in deterministic.disagreements:
        assert miss.claim in report


def test_the_artifact_names_its_configuration(deterministic) -> None:
    data = jc.as_json(deterministic, "2026-12-02 14:05")
    assert (data["mode"], data["kind"]) == ("deterministic", "judge_calibration")
    assert data["app_model"] == data["judge_model"] == jc.DETERMINISTIC_JUDGE
    assert data["model_calls"] == 0
    assert data["prompt_version"] and data["prompt_versions"] and data["parts"]
    assert data["dataset"]["items"] == len(deterministic.predictions)


def test_the_command_saves_a_new_artifact_each_run(tmp_path) -> None:
    assert jc.main(["--results-dir", str(tmp_path)]) == 0
    assert jc.main(["--results-dir", str(tmp_path)]) == 0
    names = sorted(p.name for p in tmp_path.glob("*.json"))
    assert len(names) == 2  # the second run in the same minute gets "-2", nothing replaced
    assert all("_judge-calibration_deterministic" in name for name in names)


# ---------------------------------------------------------------- the stand-in and the paid mode


def test_the_offline_stand_in_runs_the_products_path(dataset) -> None:
    llm = jc._offline_llm()
    if llm is None:
        pytest.skip("this build has no offline chat model")
    result = jc.calibrate(dataset, "offline", llm, "offline/fixture")
    assert result.mode == "mocked" and result.model_calls >= 1
    assert result.unsettled == 0  # every item got the product's final verdict
    assert jc.as_json(result, "2026-12-02 14:05")["app_model"] == "offline/fixture"


def test_the_live_judge_refuses_without_cost_acceptance(monkeypatch, tmp_path, capsys) -> None:
    def no_model():
        raise AssertionError("no model may be built without --accept-cost")

    monkeypatch.setattr(jc, "_live_llm", no_model)

    assert jc.main(["--judge", "live", "--results-dir", str(tmp_path)]) == 2
    assert "--accept-cost" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())
