# What: the prompt change check. Compares the prompt versions computed from the code with the
#       committed manifest `app/prompts/prompts.lock.json` and fails when they differ.
# Why: a prompt change must be a decision, not an accident. Editing a template, a shared
#      fragment or the trust-boundary encoding changes versions; this check (run by pytest and
#      CI) then fails with the list of changed prompts until someone runs it with `--update`,
#      which is the moment to re-run the evaluations (docs/PROMPTS.md).
# Used by: developers and CI, from the project root:
#     uv run python -m app.prompts.check                         # exit 1 if a prompt changed
#     uv run python -m app.prompts.check --update                # accept the change
#     uv run python -m app.prompts.check --update --release 2026-12-01.1
#          tests/test_prompt_registry.py runs the same check.

import argparse
import json
import sys
from pathlib import Path

from app.prompts import registry
from app.prompts.trust import ENCODING_VERSION


def current_manifest(release: str) -> dict:
    """The manifest for the prompts as they are in the code right now."""
    versions = dict(sorted(registry.prompt_versions().items()))
    return {
        "release": release,
        "fingerprint": registry.fingerprint(versions),
        "encoding": ENCODING_VERSION,
        "prompts": versions,
        "fragments": registry.fragment_versions(),
    }


def differences(lock: dict | None, current: dict) -> list[str]:
    """Human-readable lines saying what differs between the lock and the code (empty = same).

    Example: ["changed  draft_writer: 9c1f0e2ab7d4 → 41d0c3a9e2f7",
              "fragment tone_guide changed (used by: answer_coach, copilot_system, …)"]
    """
    if lock is None:
        return ["no lock file: run with --update to create it"]
    lines: list[str] = []
    locked, now = lock.get("prompts", {}), current["prompts"]
    for prompt_id in sorted(set(locked) | set(now)):
        if prompt_id not in locked:
            lines.append(f"added    {prompt_id}: {now[prompt_id]}")
        elif prompt_id not in now:
            lines.append(f"removed  {prompt_id}: {locked[prompt_id]}")
        elif locked[prompt_id] != now[prompt_id]:
            lines.append(f"changed  {prompt_id}: {locked[prompt_id]} → {now[prompt_id]}")
    if not lines:
        return []
    # Explain the cause where it is a shared fragment, so the diff reads "why".
    locked_fragments, now_fragments = lock.get("fragments", {}), current["fragments"]
    templates = registry.load_templates()
    for name in sorted(set(locked_fragments) | set(now_fragments)):
        if locked_fragments.get(name) != now_fragments.get(name):
            users = sorted(t.id for t in templates.values() if name in t.fragment_names)
            lines.append(f"fragment {name} changed (used by: {', '.join(users) or 'nothing'})")
    return lines


def write_lock(release: str, path: Path | None = None) -> dict:
    """Write the manifest for the current prompts and return it."""
    manifest = current_manifest(release)
    target = path or registry.LOCK_PATH
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def run(update: bool = False, release: str | None = None, path: Path | None = None) -> int:
    """Check (or update) the lock. Returns the process exit code."""
    path = path or registry.LOCK_PATH
    lock = registry.load_lock(path)
    label = release or (lock or {}).get("release") or registry.UNLOCKED_RELEASE
    current = current_manifest(label)
    changes = differences(lock, current)

    if update:
        write_lock(label, path)
        print(f"Wrote {path.name}: release {label}, {len(current['prompts'])} prompts.")
        for line in changes:
            print(f"  {line}")
        return 0
    if changes:
        print("Prompt versions differ from app/prompts/prompts.lock.json:")
        for line in changes:
            print(f"  {line}")
        print(
            "If the change is intended: re-run the evaluations for the affected prompts "
            "(docs/EVALUATION.md), then accept it with\n"
            "  uv run python -m app.prompts.check --update --release <new label>"
        )
        return 1
    if release and lock and release != lock.get("release"):
        print(f"The lock's release is {lock.get('release')!r}; use --update to change it.")
        return 1
    print(f"Prompts match the lock: release {label}, {len(current['prompts'])} prompts.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check prompt versions against the lock file.")
    parser.add_argument("--update", action="store_true", help="rewrite the lock file")
    parser.add_argument("--release", help="the human-set release label, e.g. 2026-12-01.1")
    args = parser.parse_args(argv)
    return run(update=args.update, release=args.release)


if __name__ == "__main__":
    sys.exit(main())
