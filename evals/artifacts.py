# What: what every evaluation command needs to save its numbers: the configuration that
#       produced them (prompt release, per-prompt versions, code revision) and a writer that
#       never replaces an existing file.
# Why: a number is only useful if it can be traced to the code, the prompts and the data that
#      produced it, and if a later run can't silently wipe it out. The offline workflow
#      evaluation and the judge calibration share these rules with evals/report.py.
# Used by: evals/offline/run.py, evals/judge_calibration.py.

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "evals" / "results"


def started_now() -> str:
    """The start time as artifacts record it: "2026-12-02 14:05" (local time)."""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def code_revision() -> str | None:
    """The git commit of the code that runs ("473dc85", or "473dc85-dirty" when files differ
    from that commit). None if this isn't a git checkout. Read-only: no git state changes."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True, timeout=10
        )
        return done.stdout.strip()

    try:
        commit = git("rev-parse", "--short", "HEAD")
        changed = git("status", "--porcelain")
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{commit}-dirty" if changed else commit or None


def prompt_configuration() -> dict:
    """The prompts of the running code: release label (with fingerprint) and every version."""
    from app.prompts import registry

    return {
        "prompt_version": registry.release_label(),
        "prompt_versions": registry.prompt_versions(),
    }


def artifact_name(started_at: str, release: str, slug: str, mode: str) -> str:
    """The file name of an artifact, in the convention of evals/report.py.

    Example: "2026-12-02_1405_prompt-2026-12-01.2+3fa9c2d1_workflow-offline_mocked.json".
    Only a run against the real provider ("live") has no mode suffix.
    """
    stamp = re.sub(r"[^0-9_-]", "", started_at.replace(" ", "_").replace(":", ""))
    release = re.sub(r"[^A-Za-z0-9.+_-]", "-", release)
    suffix = "" if mode == "live" else f"_{mode}"
    return f"{stamp or 'undated'}_prompt-{release}_{slug}{suffix}.json"


def write_new(results_dir: Path, name: str, data: dict) -> Path:
    """Save `data` as a new JSON file called `name`; an existing file is never replaced.

    If the name is taken (a second run in the same minute) "-2", "-3"… is added. The file's
    own name is stored inside it as "artifact". Returns the path written.
    """
    results_dir.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        path = results_dir / (name if number == 1 else f"{Path(name).stem}-{number}.json")
        try:
            # "x" fails if the file exists, also when two runs start in the same minute.
            with path.open("x", encoding="utf-8") as handle:
                payload = {**data, "artifact": path.name}
                handle.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            return path
        except FileExistsError:
            number += 1
