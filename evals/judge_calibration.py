# What: measures the runtime judge (app/agent/judge.py) against hand-written labels: for each
#       item "is this claim supported by the evidence it cites?" it compares the judge's
#       verdict with the label and reports accuracy, per-class precision and recall, Cohen's
#       kappa and every disagreement.
# Run: uv run python -m evals.judge_calibration                      # the Python checks only
#      uv run python -m evals.judge_calibration --judge offline      # + the offline stand-in
#      uv run python -m evals.judge_calibration --judge live --accept-cost   # + the real model
# Why: a judge is itself a classifier that can be wrong. Before a "supported" verdict is
#      trusted we want to know how often it agrees with a person, and where it doesn't. The
#      deterministic part costs nothing and is measured here in every run; the LLM part costs
#      money, so `--judge live` refuses to start unless the cost is accepted explicitly.
#      The labels are the engineer's own (data/fixtures/evals/judge_calibration/items.json),
#      not an independent annotator's: agreement with them is a sanity check, not a proof.
# Used by: developers and CI (deterministic mode); tests/test_judge_calibration.py.

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from evals.artifacts import (
    RESULTS_DIR,
    ROOT,
    artifact_name,
    code_revision,
    prompt_configuration,
    started_now,
    write_new,
)

ITEMS_PATH = ROOT / "data" / "fixtures" / "evals" / "judge_calibration" / "items.json"
LABELS = ("supported", "partially", "unsupported")
NOT_CHECKED = "not_checked"  # the judge gave no verdict (it never counts as agreement)
JudgeKind = Literal["deterministic", "offline", "live"]
JUDGES: tuple[JudgeKind, ...] = ("deterministic", "offline", "live")
MIN_ITEMS = 40
# What an artifact of `--judge deterministic` names as its model: no model at all, only the
# Python checks of app/agent/judge.py (not a provider model id).
DETERMINISTIC_JUDGE = "deterministic/python-checks"

COST_REFUSAL = (
    "Refusing to run: --judge live sends the calibration items to the real model through "
    "OpenRouter, which costs money (about two requests with the app's model). Run it again "
    "with --accept-cost if that cost is accepted."
)
_VERDICT_TO_LABEL = {"supported": "supported", "partial": "partially", "unsupported": "unsupported"}


# ---------------------------------------------------------------- the labelled items


@dataclass(frozen=True)
class Item:
    """One labelled case: a claim, the evidence it cites and the human label."""

    id: str
    category: str
    claim: str
    evidence: tuple[tuple[str, str], ...]  # (id, text)
    label: str
    rationale: str = ""
    split: str = "dev"  # "dev": rules were adjusted on these; "holdout": never used for that


@dataclass(frozen=True)
class Dataset:
    items: tuple[Item, ...]
    labelled_by: str
    labelled_on: str


def load_items(path: Path = ITEMS_PATH) -> Dataset:
    """The labelled set.

    Raises:
        ValueError: a label that is not one of LABELS, a repeated id, or an item with no
            claim (a broken fixture must not produce numbers).
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    items: list[Item] = []
    seen: set[str] = set()
    for raw in data["items"]:
        if raw["label"] not in LABELS:
            raise ValueError(f"{raw['id']}: unknown label {raw['label']!r}")
        if raw["id"] in seen or not raw["claim"].strip():
            raise ValueError(f"{raw['id']}: repeated id or empty claim")
        seen.add(raw["id"])
        items.append(
            Item(
                id=raw["id"],
                category=raw.get("category", ""),
                claim=raw["claim"],
                evidence=tuple((e["id"], e["text"]) for e in raw.get("evidence", [])),
                label=raw["label"],
                rationale=raw.get("rationale", ""),
                split=raw.get("split", "dev"),
            )
        )
    return Dataset(tuple(items), data.get("labelled_by", ""), data.get("labelled_on", ""))


# ---------------------------------------------------------------- the judge's verdicts


@dataclass(frozen=True)
class Prediction:
    """What the judge said about one item."""

    item_id: str
    predicted: str  # one of LABELS, or NOT_CHECKED
    method: str  # "deterministic" | "llm" | "none"
    rule: str
    settled: bool  # False: the Python checks could not tell (the verdict is their guess)
    reason: str = ""


def predict_deterministic(items: tuple[Item, ...]) -> list[Prediction]:
    """The Python checks alone. Items they cannot settle keep their best guess from shared
    wording and are marked `settled=False`: in the product those go to the LLM judge."""
    from app.agent.judge import Source, assess_support

    predictions = []
    for item in items:
        check = assess_support(item.claim, [Source(i, text) for i, text in item.evidence])
        predictions.append(
            Prediction(
                item.id,
                _VERDICT_TO_LABEL[check.verdict],
                "deterministic",
                check.rule,
                check.settled,
                check.reason,
            )
        )
    return predictions


def predict_pipeline(items: tuple[Item, ...], llm: Any) -> list[Prediction]:
    """The product's path: `judge_claims` (Python checks, then the LLM judge for the rest)."""
    from app.agent.judge import judge_claims
    from app.agent.state import Claim, Evidence

    claims = [
        Claim(
            id=item.id,
            text=item.claim,
            evidence_chunk_ids=[i for i, _ in item.evidence],
            supported=False,
            evidence=[
                Evidence(chunk_id=i, doc_name=i.split("#")[0], snippet=text, relevance=1.0)
                for i, text in item.evidence
            ],
        )
        for item in items
    ]
    judged, _ = judge_claims(claims, llm)
    predictions = []
    for claim in judged:
        support = claim.support
        predicted = _VERDICT_TO_LABEL.get(support.verdict, NOT_CHECKED)
        predictions.append(
            Prediction(claim.id, predicted, support.method, support.rule, True, support.reason)
        )
    return predictions


# ---------------------------------------------------------------- agreement


@dataclass
class Agreement:
    """Agreement between labels and predictions over one set of items."""

    items: int
    correct: int
    accuracy: float | None
    kappa: float | None
    per_class: dict[str, dict[str, float | int | None]]
    confusion: dict[str, dict[str, int]]  # label → predicted → count
    # The decision the product makes with a verdict: "supported" or not.
    binary_accuracy: float | None = None
    wrongly_supported: int = 0  # label says not fully supported, the judge said supported
    wrongly_rejected: int = 0  # label says supported, the judge said partial/unsupported


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa of (label, predicted) pairs: agreement beyond what the two sets of
    marginal frequencies would give by chance. None for no pairs or when chance agreement
    is already 1 (everything in one class)."""
    total = len(pairs)
    if not total:
        return None
    observed = sum(a == b for a, b in pairs) / total
    left = Counter(a for a, _ in pairs)
    right = Counter(b for _, b in pairs)
    expected = sum(left[c] * right[c] for c in set(left) | set(right)) / (total * total)
    if expected >= 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def agreement(pairs: list[tuple[str, str]]) -> Agreement:
    """Accuracy, kappa, per-class precision/recall and the confusion table of the pairs."""
    total = len(pairs)
    correct = sum(a == b for a, b in pairs)
    columns = (*LABELS, NOT_CHECKED)
    confusion = {label: {c: 0 for c in columns} for label in LABELS}
    for label, predicted in pairs:
        confusion[label][predicted] += 1
    per_class: dict[str, dict[str, float | int | None]] = {}
    for name in LABELS:
        hit = confusion[name][name]
        said = sum(confusion[label][name] for label in LABELS)
        labelled = sum(confusion[name].values())
        per_class[name] = {
            "precision": _ratio(hit, said),
            "recall": _ratio(hit, labelled),
            "labelled": labelled,
            "predicted": said,
        }
    binary = [(a == "supported", b == "supported") for a, b in pairs]
    return Agreement(
        items=total,
        correct=correct,
        accuracy=_ratio(correct, total),
        kappa=cohen_kappa(pairs),
        per_class=per_class,
        confusion=confusion,
        binary_accuracy=_ratio(sum(a == b for a, b in binary), total),
        wrongly_supported=sum(b and not a for a, b in binary),
        wrongly_rejected=sum(a and not b for a, b in binary),
    )


@dataclass
class Disagreement:
    id: str
    category: str
    label: str
    predicted: str
    method: str
    rule: str
    settled: bool
    claim: str
    reason: str


@dataclass
class Calibration:
    """One calibration run."""

    judge: JudgeKind
    mode: str  # "deterministic" (no model), "mocked" (offline stand-in) or "live"
    model: str  # the model that answered the LLM part, "" if none
    items: int
    labels: dict[str, int]
    labelled_by: str
    overall: Agreement
    settled: Agreement  # only the items the Python checks decided themselves
    unsettled: int  # items the Python checks left open
    unsettled_by_label: dict[str, int] = field(default_factory=dict)
    by_rule: dict[str, dict[str, int]] = field(default_factory=dict)  # rule → right/wrong
    # split → {"settled": Agreement, "overall": Agreement, "unsettled": n}
    by_split: dict[str, dict[str, Any]] = field(default_factory=dict)
    disagreements: list[Disagreement] = field(default_factory=list)
    predictions: list[Prediction] = field(default_factory=list)
    model_calls: int = 0  # requests the LLM part sent (always 0 for "deterministic")


def calibrate(
    dataset: Dataset, judge: JudgeKind = "deterministic", llm: Any = None, model: str = ""
) -> Calibration:
    """Run the judge over the labelled set and compare.

    Args:
        dataset: the labelled items.
        judge: "deterministic" = the Python checks alone; "offline" / "live" = the product's
            path with `llm` answering what the Python checks leave open.
        llm: the chat model for "offline" and "live".
        model: its name, for the report.
    """
    items = dataset.items
    by_id = {item.id: item for item in items}
    model_calls = 0
    if judge == "deterministic":
        predictions = predict_deterministic(items)
        mode = "deterministic"
    else:
        from app.agent.budget import open_meter

        with open_meter() as meter:
            predictions = predict_pipeline(items, llm)
        model_calls = meter.totals().calls
        mode = "live" if judge == "live" else "mocked"

    def pairs(chosen: list[Prediction]) -> list[tuple[str, str]]:
        return [(by_id[p.item_id].label, p.predicted) for p in chosen]

    decided = [p for p in predictions if p.settled and p.method == "deterministic"]
    open_items = [p for p in predictions if not p.settled]
    by_rule: dict[str, dict[str, int]] = {}
    for prediction in predictions:
        row = by_rule.setdefault(prediction.rule, {"right": 0, "wrong": 0})
        row["right" if by_id[prediction.item_id].label == prediction.predicted else "wrong"] += 1
    by_split: dict[str, dict[str, Any]] = {}
    for split in dict.fromkeys(item.split for item in items):
        chosen = [p for p in predictions if by_id[p.item_id].split == split]
        by_split[split] = {
            "settled": agreement(
                pairs([p for p in chosen if p.settled and p.method == "deterministic"])
            ),
            "overall": agreement(pairs(chosen)),
            "unsettled": sum(not p.settled for p in chosen),
        }
    disagreements = [
        Disagreement(
            id=p.item_id,
            category=by_id[p.item_id].category,
            label=by_id[p.item_id].label,
            predicted=p.predicted,
            method=p.method,
            rule=p.rule,
            settled=p.settled,
            claim=by_id[p.item_id].claim,
            reason=p.reason,
        )
        for p in predictions
        if by_id[p.item_id].label != p.predicted
    ]
    return Calibration(
        judge=judge,
        mode=mode,
        model=model,
        items=len(items),
        labels=dict(Counter(item.label for item in items)),
        labelled_by=dataset.labelled_by,
        overall=agreement(pairs(predictions)),
        settled=agreement(pairs(decided)),
        unsettled=len(open_items),
        unsettled_by_label=dict(Counter(by_id[p.item_id].label for p in open_items)),
        by_rule=dict(sorted(by_rule.items())),
        by_split=by_split,
        disagreements=disagreements,
        predictions=predictions,
        model_calls=model_calls,
    )


# ---------------------------------------------------------------- the report


def _show(value: float | None) -> str:
    return "–" if value is None else f"{value:.3f}"


def _agreement_rows(name: str, result: Agreement) -> list[str]:
    rows = [
        f"| {name} | {result.items} | {result.correct} | {_show(result.accuracy)} | "
        f"{_show(result.kappa)} | {_show(result.binary_accuracy)} | "
        f"{result.wrongly_supported} | {result.wrongly_rejected} |"
    ]
    return rows


def render(result: Calibration) -> str:
    """The run as Markdown tables (what the command prints and docs/EVALUATION.md quotes)."""
    what = {
        "deterministic": "Python checks only, no model",
        "mocked": "Python checks + the offline stand-in (not a quality measurement of a model)",
        "live": f"Python checks + the real model `{result.model}`",
    }[result.mode]
    labels = ", ".join(f"{name} {result.labels.get(name, 0)}" for name in LABELS)
    lines = [
        f"Judge calibration: {what}.",
        f"Dataset: {result.items} hand-labelled items ({labels}); "
        f"labelled by {result.labelled_by}.",
        "",
        "| Items | n | Agree | Accuracy (3 classes) | Cohen's kappa | Accuracy (supported "
        "or not) | Wrongly supported | Wrongly rejected |",
        "|---|---|---|---|---|---|---|---|",
    ]
    if result.judge == "deterministic":
        lines += _agreement_rows("Settled by the Python checks", result.settled)
        lines += _agreement_rows("All items (open ones scored by their guess)", result.overall)
        open_labels = ", ".join(
            f"{name} {result.unsettled_by_label.get(name, 0)}" for name in LABELS
        )
        lines += [
            "",
            f"Left open for the LLM judge: {result.unsettled} of {result.items} ({open_labels}).",
        ]
    else:
        lines += _agreement_rows("All items", result.overall)
        lines += _agreement_rows("Of these, settled by the Python checks", result.settled)
    key = "settled" if result.judge == "deterministic" else "overall"
    if len(result.by_split) > 1:
        lines += ["", "By split (rules were adjusted on `dev`; `holdout` was never used for that):"]
        lines += [
            "",
            "| Split | n | Agree | Accuracy (3 classes) | Cohen's kappa | Accuracy (supported "
            "or not) | Wrongly supported | Wrongly rejected | Left open |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for split, part in result.by_split.items():
            row = _agreement_rows(f"{split} ({key})", part[key])[0]
            lines.append(f"{row} {part['unsettled']} |")
    scored = result.settled if result.judge == "deterministic" else result.overall
    lines += [
        "",
        "| Class | Labelled | Predicted | Precision | Recall |",
        "|---|---|---|---|---|",
    ]
    for name in LABELS:
        row = scored.per_class[name]
        lines.append(
            f"| {name} | {row['labelled']} | {row['predicted']} | "
            f"{_show(row['precision'])} | {_show(row['recall'])} |"
        )
    lines += ["", "| Rule that decided | Agrees | Disagrees |", "|---|---|---|"]
    lines += [f"| {rule} | {c['right']} | {c['wrong']} |" for rule, c in result.by_rule.items()]
    lines += ["", f"Disagreements ({len(result.disagreements)}):"]
    for miss in result.disagreements:
        state = "" if miss.settled else " (open: a guess)"
        lines.append(
            f"- {miss.id} [{miss.category}] label {miss.label}, judge {miss.predicted} "
            f"by {miss.rule}{state}: {miss.claim}"
        )
    return "\n".join(lines)


def as_json(result: Calibration, started_at: str) -> dict:
    """The run as artifact data, with the configuration that produced it."""
    return {
        "schema": 2,
        "kind": "judge_calibration",
        "parts": ["judge_calibration"],
        "started_at": started_at,
        "mode": result.mode,
        # The judge under test is the app's model for "offline"/"live"; for "deterministic"
        # no model is involved, and the artifact says so instead of leaving the field empty.
        "app_model": result.model or DETERMINISTIC_JUDGE,
        "judge_model": result.model or DETERMINISTIC_JUDGE,
        "model_calls": result.model_calls,
        "dataset": {
            "path": str(ITEMS_PATH.relative_to(ROOT)),
            "items": result.items,
            "labels": result.labels,
            "labelled_by": result.labelled_by,
        },
        **prompt_configuration(),
        "code_revision": code_revision(),
        "judge_calibration": asdict(result),
    }


# ---------------------------------------------------------------- command line


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.judge_calibration",
        description="Compare the runtime judge with hand-written labels.",
    )
    parser.add_argument(
        "--judge",
        choices=JUDGES,
        default="deterministic",
        help="deterministic: Python checks only (default, free). offline: plus the offline "
        "stand-in. live: plus the real model (needs --accept-cost).",
    )
    parser.add_argument(
        "--accept-cost",
        action="store_true",
        help="required for --judge live: confirms that paid model requests may be made",
    )
    parser.add_argument("--items", type=Path, default=ITEMS_PATH, help="the labelled set")
    parser.add_argument(
        "--no-write", action="store_true", help="print the report without saving an artifact"
    )
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    return parser.parse_args(argv)


def _offline_llm() -> Any:
    """The offline provider's chat model, or None if this build has none."""
    try:
        from app.offline.model import OfflineChatModel
    except ImportError:
        return None
    return OfflineChatModel()


def _live_llm() -> tuple[Any, str]:
    """The app's real model (the one the runtime judge uses), at temperature 0."""
    from app.agent.llm import get_llm
    from app.config import get_settings

    settings = get_settings()
    return get_llm(temperature=0.0), settings.llm_model


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 = measured; 2 = refused or not available (nothing was measured)."""
    args = parse_args(argv)
    if args.judge == "live" and not args.accept_cost:
        print(COST_REFUSAL, file=sys.stderr)
        return 2
    # Never the owner's real data folder, and no tracing of an evaluation run.
    os.environ.setdefault("RUNTIME_DIR", tempfile.mkdtemp(prefix="jobcopilot-calibration-"))
    os.environ["LANGSMITH_TRACING"] = "false"
    dataset = load_items(args.items)
    if len(dataset.items) < MIN_ITEMS:
        print(f"The labelled set has fewer than {MIN_ITEMS} items.", file=sys.stderr)
        return 2
    llm, model = None, ""
    if args.judge == "offline":
        llm, model = _offline_llm(), "offline/fixture"
        if llm is None:
            print("This build has no offline chat model (app/offline/model.py).", file=sys.stderr)
            return 2
    elif args.judge == "live":
        llm, model = _live_llm()
    started_at = started_now()
    try:
        result = calibrate(dataset, args.judge, llm, model)
    except Exception as exc:  # outer boundary of a command: say why nothing was measured
        from app.utils.errors import AppError

        if not isinstance(exc, AppError):
            raise
        print(f"Not measured: {exc.user_message} ({exc.code})", file=sys.stderr)
        return 2
    print(render(result))
    if not args.no_write:
        data = as_json(result, started_at)
        name = artifact_name(started_at, data["prompt_version"], "judge-calibration", result.mode)
        path = write_new(args.results_dir, name, data)
        print(f"\nSaved {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
