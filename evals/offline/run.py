# What: the offline workflow evaluation command. Runs every labelled case of
#       data/fixtures/evals/workflow/cases.json through the real application graph and
#       services (evals/offline/harness.py), prints a table, saves a dated JSON artifact under
#       evals/results/ and exits non-zero if any case regressed.
# Run: JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run          # scripted model (CI)
#      uv run python -m evals.offline.run --provider offline   # the offline stand-in model
#      uv run python -m evals.offline.run --case judge_capped --no-write
# Why: CI needs a free, deterministic check that grounding, the runtime judge, review states,
#      approvals and failure handling still behave as labelled. The numbers measure the code
#      around the model; the model is scripted ("mocked"), so they say nothing about how well
#      a real model writes, extracts or judges (docs/EVALUATION.md).
# Used by: CI (.github/workflows/ci.yml), developers, tests/test_offline_workflow_eval.py.

import os
import tempfile

# Before any app module is imported: the app opens its log file in RUNTIME_DIR on first use,
# and the owner's data/runtime/ folder must never be touched by an evaluation.
if not os.environ.get("RUNTIME_DIR"):
    os.environ["RUNTIME_DIR"] = tempfile.mkdtemp(prefix="jobcopilot-workflow-eval-")

import argparse  # noqa: E402
import logging  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
from dataclasses import asdict  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from evals.artifacts import (  # noqa: E402
    RESULTS_DIR,
    ROOT,
    artifact_name,
    code_revision,
    prompt_configuration,
    started_now,
    write_new,
)
from evals.offline.harness import (  # noqa: E402
    CASES_PATH,
    PROVIDERS,
    CaseResult,
    CaseSet,
    load_cases,
    run_case,
)
from evals.offline.scripted import SCRIPTED_MODEL_ID, WORLD_DIR, load_world  # noqa: E402

EXIT_OK, EXIT_REGRESSION, EXIT_NOT_RUN = 0, 1, 2
OFFLINE_MODEL_ID = "offline/fixture"  # app/offline/model.py (imported only when used)


# ---------------------------------------------------------------- metrics


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def claim_support(results: list[CaseResult]) -> dict:
    """Precision and recall of the "supported" verdicts on planned claims, against labels.

    Positive = the judge's final verdict is "supported". A claim labelled "partially" or
    "unsupported" that is called supported is a false positive: the failure that matters,
    because a supported claim may be drafted without the user noticing.
    """
    tp = fp = fn = tn = 0
    for result in results:
        for claim in result.claims:
            if claim["label"] is None:
                continue
            said, truth = claim["verdict"] == "supported", claim["label"] == "supported"
            tp += said and truth
            fp += said and not truth
            fn += truth and not said
            tn += not said and not truth
    return {
        "claims": tp + fp + fn + tn,
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "true_negative": tn,
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
    }


def flagged_statements(results: list[CaseResult]) -> dict:
    """Draft sentences that must be flagged (labels) against what the fact check flagged."""
    expected = caught = false_alarms = 0
    for result in results:
        if result.flagged_expected is None:
            continue
        report = result.observed.get("fact_check") or {}
        flagged = {
            s["text"]
            for s in report.get("statements", [])
            if s["verdict"] in ("unsupported", "partial")
        }
        wanted = set(result.flagged_expected)
        expected += len(wanted)
        caught += len(wanted & flagged)
        false_alarms += len(flagged - wanted)
    return {
        "expected": expected,
        "caught": caught,
        "missed": expected - caught,
        "false_alarms": false_alarms,
    }


def schema_validity(results: list[CaseResult]) -> dict:
    """Answers that matched their schema, and whether every invalid one was noticed.

    "noticed" counts what the app's own meter recorded (validation failures and refusals);
    it must equal what the script made invalid, or an invalid answer was accepted.
    """
    answers = invalid = noticed = 0
    for result in results:
        scripted = result.usage.get("scripted")
        if not scripted:
            continue
        answers += scripted["answered"]
        invalid += scripted["malformed"] + scripted["refusals"] + scripted["truncated"]
        noticed += result.usage["validation_failures"] + result.usage["refusals"]
    return {
        "answers": answers,
        "valid": answers - invalid,
        "valid_rate": _ratio(answers - invalid, answers),
        "invalid": invalid,
        "invalid_noticed": noticed,
        "invalid_accepted": max(0, invalid - noticed),
    }


def approval_enforcement(results: list[CaseResult]) -> dict:
    """Every labelled export/"mark applied" check: refused when it must be, allowed after."""
    checks = [ok for result in results for ok in result.approval_checks]
    return {
        "checks": len(checks),
        "passed": sum(checks),
        "result": "pass" if checks and all(checks) else ("fail" if checks else "not_run"),
    }


def cost_and_latency(results: list[CaseResult]) -> dict:
    seconds = [r.usage["simulated_seconds"] for r in results]
    return {
        "calls": sum(r.usage["calls"] for r in results),
        "input_tokens": sum(r.usage["input_tokens"] for r in results),
        "output_tokens": sum(r.usage["output_tokens"] for r in results),
        "cost_usd": round(sum(r.usage["cost_usd"] for r in results), 6),
        "simulated_seconds_total": round(sum(seconds), 3),
        "simulated_seconds_median": round(statistics.median(seconds), 3) if seconds else None,
    }


def summarise(results: list[CaseResult]) -> dict:
    return {
        "cases": len(results),
        "passed": sum(r.passed for r in results),
        "failed": [r.id for r in results if not r.passed],
        "claim_support": claim_support(results),
        "flagged_statements": flagged_statements(results),
        "schema_validity": schema_validity(results),
        "approval_enforcement": approval_enforcement(results),
        "cost_and_latency": cost_and_latency(results),
    }


# ---------------------------------------------------------------- the report


def _show(value: Any) -> str:
    return "n/a" if value is None else str(value)


def render(results: list[CaseResult], summary: dict, provider: str) -> str:
    model = SCRIPTED_MODEL_ID if provider == "scripted" else OFFLINE_MODEL_ID
    lines = [
        f"Offline workflow evaluation: {summary['cases']} cases, provider {provider} "
        f"({model}), MOCKED: no real model, numbers measure the code around the model.",
        "",
        "| Case | Category | Result | Calls | Tokens in/out | Simulated s | Judge calls |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        u = r.usage
        lines.append(
            f"| {r.id} | {r.category} | {'pass' if r.passed else 'FAIL'} | {u['calls']} | "
            f"{u['input_tokens']}/{u['output_tokens']} | {u['simulated_seconds']} | "
            f"{u['judge_calls']} |"
        )
    cs, fs = summary["claim_support"], summary["flagged_statements"]
    sv, ap = summary["schema_validity"], summary["approval_enforcement"]
    cl = summary["cost_and_latency"]
    lines += [
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Cases passed | {summary['passed']} / {summary['cases']} |",
        f"| Claim support: precision of 'supported' | {_show(cs['precision'])} "
        f"({cs['true_positive']} right, {cs['false_positive']} wrongly supported, "
        f"{cs['claims']} labelled claims) |",
        f"| Claim support: recall | {_show(cs['recall'])} |",
        f"| Unsupported draft sentences flagged | {fs['caught']} / {fs['expected']} "
        f"(false alarms: {fs['false_alarms']}) |",
        f"| Schema-valid answers | {sv['valid']} / {sv['answers']} ({_show(sv['valid_rate'])}); "
        f"invalid accepted: {sv['invalid_accepted']} |",
        f"| Approval enforcement | {ap['result']} ({ap['passed']} / {ap['checks']} checks) |",
        f"| Model calls / tokens in / out | {cl['calls']} / {cl['input_tokens']} / "
        f"{cl['output_tokens']} (estimated from text length) |",
        f"| Cost | ${cl['cost_usd']} (stand-in models have no price) |",
        f"| Simulated latency (fake clock) | total {cl['simulated_seconds_total']} s, "
        f"median per case {_show(cl['simulated_seconds_median'])} s"
        + (" (the offline model takes no simulated time)" if provider == "offline" else "")
        + " |",
    ]
    for r in results:
        for failure in r.failures:
            lines.append(f"FAIL {r.id}: {failure}")
    return "\n".join(lines)


def as_json(case_set: CaseSet, results: list[CaseResult], provider: str, started_at: str) -> dict:
    """The run as artifact data, with the configuration that produced it."""
    model = SCRIPTED_MODEL_ID if provider == "scripted" else OFFLINE_MODEL_ID
    return {
        "schema": 2,
        "kind": "workflow_eval",
        "parts": ["workflow"],
        "started_at": started_at,
        "mode": "mocked",  # no real model: scripted or offline stand-in answers
        "provider": provider,
        "app_model": model,
        "judge_model": model,  # the LLM judge requests are answered by the same stand-in
        "dataset": {
            "cases_path": str(CASES_PATH.relative_to(ROOT)),
            "world_path": str((WORLD_DIR / "world.json").relative_to(ROOT)),
            "cases": len(results),
            "labelled_by": case_set.labelled_by,
        },
        **prompt_configuration(),
        "code_revision": code_revision(),
        "summary": summarise(results),
        "results": [asdict(r) for r in results],
    }


# ---------------------------------------------------------------- command line


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m evals.offline.run",
        description="Run the labelled workflow cases with a scripted model (no provider).",
    )
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,
        default="scripted",
        help="scripted: every answer and failure as the case defines (default, all cases). "
        "offline: the offline stand-in model of app/offline/ (the cases marked for it).",
    )
    parser.add_argument("--case", action="append", default=[], help="run only this case id")
    parser.add_argument("--cases-file", type=Path, default=CASES_PATH)
    parser.add_argument("--no-write", action="store_true", help="do not save an artifact")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--verbose", action="store_true", help="show the app's log lines")
    return parser.parse_args(argv)


def run_all(
    case_set: CaseSet, provider: str = "scripted", only: list[str] | None = None
) -> list[CaseResult]:
    """Run the cases meant for `provider` (all of them, or the ids in `only`)."""
    world = load_world()
    chosen = [
        case
        for case in case_set.cases
        if provider in case.providers and (not only or case.id in only)
    ]
    return [run_case(case, world, provider) for case in chosen]


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 = every case passed; 1 = a regression; 2 = nothing could be run."""
    args = parse_args(argv)
    # Each case runs in its own runtime folder in offline mode with tracing off
    # (harness.isolated_app), and the environment is put back afterwards.
    if not args.verbose:
        # The failure cases make the app log tracebacks on purpose; the table reports them.
        logging.disable(logging.CRITICAL)
    if args.provider == "offline":
        try:
            import app.offline.model  # noqa: F401
        except ImportError:
            print("This build has no offline chat model (app/offline/model.py).", file=sys.stderr)
            return EXIT_NOT_RUN
    case_set = load_cases(args.cases_file)
    started_at = started_now()
    try:
        results = run_all(case_set, args.provider, args.case)
    finally:
        logging.disable(logging.NOTSET)
    if not results:
        print("No case matched.", file=sys.stderr)
        return EXIT_NOT_RUN
    summary = summarise(results)
    print(render(results, summary, args.provider))
    if not args.no_write:
        data = as_json(case_set, results, args.provider, started_at)
        slug = "workflow-offline" if args.provider == "scripted" else "workflow-offline-provider"
        name = artifact_name(started_at, data["prompt_version"], slug, "mocked")
        path = write_new(args.results_dir, name, data)
        print(f"\nSaved {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    regressed = summary["failed"] or summary["schema_validity"]["invalid_accepted"]
    return EXIT_REGRESSION if regressed else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
