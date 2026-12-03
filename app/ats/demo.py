# What: the offline acceptance demo of the ATS CV review on the command line: review a CV,
#       print the concrete issues, apply every suggested edit, export DOCX and PDF, re-read
#       both and print the measured result.
# Why: shows "a concrete issue before the edit and the measured result afterward" without a
#      browser, a database, a model or the network. It uses the same functions as the API.
# Run: uv run python -m app.ats.demo                       (the two-column sample CV)
#      uv run python -m app.ats.demo path/to/cv.pdf --out /tmp/cv-export
# Used by: docs/ATS.md, tests/test_ats_export.py.
#
# Nothing is stored: the file is read, and the two exports are written to --out if given.

import argparse
import sys
from pathlib import Path

from app.ats import suggest
from app.ats.checks import measure, run_checks, section_reports
from app.ats.content import apply_ops, build_content
from app.ats.export import render
from app.ats.extract import extract
from app.ats.rubric import DISCLAIMER
from app.ats.verify import verify_export
from app.config import PROJECT_ROOT
from app.utils.errors import DocumentError

DEFAULT_CV = PROJECT_ROOT / "data" / "fixtures" / "ats" / "two_column_header_table.pdf"


def run(path: Path, out_dir: Path | None = None) -> list[str]:
    """Review `path` and return the report as lines of text.

    Raises:
        DocumentError: the file is not an acceptable PDF or DOCX.
    """
    extraction = extract(path.name, path.read_bytes())
    parser, intended = section_reports(extraction)
    before = measure(extraction, parser, intended)
    findings = run_checks(extraction, parser, intended, before)
    lines = [f"File: {path.name} ({extraction.file_type}, {extraction.size_bytes} bytes)", ""]
    lines.append(f"BEFORE: {len(findings)} findings")
    for finding in findings:
        where = finding.location
        place = f"page {where.page}, " if where.page else ""
        if where.line_start is not None:
            place += f"lines {where.line_start}-{where.line_end}"
        lines.append(
            f"  [{finding.severity}] {finding.title} ({place.rstrip(', ') or 'whole file'})"
        )
        lines.append(f"      measured: {finding.evidence}")
        if finding.excerpt:
            lines.append(f"      excerpt:  {finding.excerpt}")
        lines.append(f"      fix:      {finding.fix}")
    if extraction.status != "ok":
        return [*lines, "", "No readable text: nothing to edit or export.", "", DISCLAIMER]

    content = build_content(extraction)
    drafts = suggest.build_suggestions(extraction, content, findings)
    lines += ["", f"EDITS: {len(drafts)} suggested, all accepted for this demo"]
    lines += [f"  - {draft.title} (fact check: {draft.grounding.status})" for draft in drafts]
    revised = apply_ops(content, [op for draft in drafts for op in draft.ops])
    blocking = sum(1 for finding in findings if finding.severity == "blocks_parsing")

    lines += ["", "AFTER: both exports re-read with the same extraction code"]
    for file_type in ("docx", "pdf"):
        data = render(revised, file_type)
        report = verify_export(revised, file_type, data, before, blocking)
        lines.append(
            f"  {file_type.upper()}: {'PASSED' if report.passed else 'FAILED'}; "
            f"{report.lines_in_order} of {report.lines_total} lines in order; "
            f"{report.facts_found} of {report.facts_total} approved facts found; "
            f"findings that block parsing: {report.blocking_before} -> {report.blocking_after}"
        )
        for item in report.comparison:
            if item.before != item.after:
                lines.append(f"      {item.label}: {item.before} -> {item.after}")
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            target = out_dir / f"{path.stem}.revised.{file_type}"
            target.write_bytes(data)
            lines.append(f"      written to {target}")
    return [*lines, "", DISCLAIMER]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline demo of the ATS CV review.")
    parser.add_argument("cv", nargs="?", type=Path, default=DEFAULT_CV, help="a PDF or DOCX file")
    parser.add_argument("--out", type=Path, default=None, help="folder for the two exports")
    args = parser.parse_args(argv)
    try:
        print("\n".join(run(args.cv, args.out)))
    except DocumentError as exc:
        print(exc.user_message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
