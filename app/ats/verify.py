# What: checks an exported file by reading it back with the same extraction code that read
#       the upload: is every line there, in the revision's order; is every approved fact
#       present; does any finding that blocks parsing remain; and what do the same
#       measurements say before and after.
# Why: "ATS-friendly export" is a claim. This module replaces it with a measured result the
#      user can inspect: e.g. "adjacent lines from different columns: 11 before, 0 after;
#      34 of 34 facts found".
# Used by: app/ats/service.py, tests/test_ats_*.py.

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.ats.checks import measure, run_checks, section_reports
from app.ats.export import export_lines
from app.ats.extract import extract_bytes
from app.ats.grounding import numbers_in
from app.ats.schema import CvFinding, CvMeasurements, CvRevisionContent, FileType

FactKind = Literal[
    "name", "email", "phone", "link", "location", "date", "figure", "experience", "education",
    "skill",
]  # fmt: skip
_DATE = re.compile(r"(?<![\w/.])(?:\d{1,2}[/.])?(?:19|20)\d{2}(?![\w/])")
_FIGURE = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*\s?%?(?![A-Za-z0-9])")
_SKILL_SPLIT = re.compile(r"\s*[,;|•·]\s*")

# The measurements shown side by side, with the wording the screen uses.
COMPARED: tuple[tuple[str, str], ...] = (
    ("columns", "Text columns"),
    ("column_switches", "Adjacent lines that come from different columns"),
    ("mixed_column_lines", "Lines joining text from two columns"),
    ("out_of_order_pairs", "Adjacent lines stored in a different order than on the page"),
    ("misfiled_lines", "Lines read under a different section heading than on the page"),
    ("tables", "Tables"),
    ("table_lines", "Lines inside tables"),
    ("text_box_lines", "Lines inside text boxes"),
    ("header_footer_lines", "Lines in the page header or footer"),
    ("contact_only_in_header_footer", "Contact details found only in a header or footer"),
    ("lines_outside_body_paragraphs", "Lines outside the normal paragraphs (Word)"),
    ("section_columns", "Word page column setting"),
    ("images", "Pictures"),
    ("nonstandard_headings", "Unusual section headings"),
    ("encoding_issues", "Characters that may not extract correctly"),
)


class CvApprovedFact(BaseModel):
    """One approved fact of a revision and whether the exported file still holds it."""

    kind: FactKind
    value: str
    found: bool = True


class CvMeasureDelta(BaseModel):
    key: str
    label: str
    before: int
    after: int


class CvExportVerification(BaseModel):
    """The measured result of re-reading one exported file."""

    file_type: FileType
    size_bytes: int
    sha256: str
    text_status: Literal["ok", "insufficient_text"]
    # Reading order: the export's paragraphs found one after the other in the re-read text.
    lines_total: int
    lines_in_order: int
    first_line_out_of_order: str | None = None
    extra_chars: int = 0  # text in the file that is not part of the revision
    order_matches: bool
    # Approved facts.
    facts_total: int
    facts_found: int
    missing_facts: list[CvApprovedFact] = Field(default_factory=list)
    # Findings on the exported file.
    blocking_findings: list[str] = Field(default_factory=list)
    remaining_findings: list[CvFinding] = Field(default_factory=list)
    core_sections_missing: list[str] = Field(default_factory=list)
    measurements: CvMeasurements
    comparison: list[CvMeasureDelta] = Field(default_factory=list)
    blocking_before: int = 0
    blocking_after: int = 0
    passed: bool


def _key(text: str) -> str:
    return "".join(text.split())


def approved_facts(content: CvRevisionContent) -> list[CvApprovedFact]:
    """The facts of a revision that an export must preserve.

    Contact details; every date and figure; each title/employer line of the experience and
    education sections; each item of the skills section. Taken from the revision's own
    text, so it holds exactly what the user approved.
    """
    facts: list[CvApprovedFact] = []

    def add(kind: FactKind, value: str | None) -> None:
        value = " ".join((value or "").split())
        if value and not any(f.kind == kind and f.value == value for f in facts):
            facts.append(CvApprovedFact(kind=kind, value=value))

    contact = content.contact
    add("name", contact.name)
    for kind, values in (
        ("email", contact.emails),
        ("phone", contact.phones),
        ("link", contact.links),
    ):
        for value in values:
            add(kind, value)
    add("location", contact.location)
    for block in content.blocks:
        dates = _DATE.findall(block.text)
        for date in dates:
            add("date", date)
        for figure in _FIGURE.findall(_DATE.sub(" ", block.text)):
            if block.kind != "contact" and numbers_in(figure):
                add("figure", figure.strip())
        if block.kind in ("heading", "name", "contact"):
            continue
        if block.section in ("experience", "education") and block.kind == "text":
            add(block.section, block.text)
        elif block.section == "skills":
            for item in _SKILL_SPLIT.split(block.text.lstrip("-•* ")):
                add("skill", item)
    return facts


def _order(expected: list[str], actual_text: str) -> tuple[int, str | None, int]:
    """(expected lines found one after the other, first line that is not, extra characters)."""
    stream = _key(actual_text)
    position = found = consumed = 0
    first_missing: str | None = None
    for line in expected:
        key = _key(line)
        at = stream.find(key, position)
        if at < 0:
            first_missing = first_missing or line
            continue
        found += 1
        consumed += len(key)
        position = at + len(key)
    return found, first_missing, max(len(stream) - consumed, 0)


def verify_export(
    content: CvRevisionContent,
    file_type: FileType,
    data: bytes,
    before: CvMeasurements,
    blocking_before: int,
) -> CvExportVerification:
    """Re-read an exported file and compare it with the revision it was written from.

    Args:
        content: the approved revision.
        data: the exported file's bytes.
        before: the measurements of the uploaded file, for the side-by-side comparison.
        blocking_before: how many findings of the upload were "blocks parsing".
    """
    extraction = extract_bytes(file_type, data)
    parser, intended = section_reports(extraction)
    after = measure(extraction, parser, intended)
    findings = run_checks(extraction, parser, intended, after)
    text = extraction.plain_text()
    expected = [line.text for line in export_lines(content)]
    in_order, first_missing, extra = _order(expected, text)
    stream = _key(text)
    facts = [
        fact.model_copy(update={"found": _key(fact.value) in stream})
        for fact in approved_facts(content)
    ]
    missing = [fact for fact in facts if not fact.found]
    blocking = [finding.title for finding in findings if finding.severity == "blocks_parsing"]
    order_matches = in_order == len(expected) and extra == 0
    return CvExportVerification(
        file_type=file_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        text_status=extraction.status,
        lines_total=len(expected),
        lines_in_order=in_order,
        first_line_out_of_order=first_missing,
        extra_chars=extra,
        order_matches=order_matches,
        facts_total=len(facts),
        facts_found=len(facts) - len(missing),
        missing_facts=missing,
        blocking_findings=blocking,
        remaining_findings=findings,
        core_sections_missing=list(after.core_sections_missing),
        measurements=after,
        comparison=[
            CvMeasureDelta(
                key=key, label=label, before=getattr(before, key), after=getattr(after, key)
            )
            for key, label in COMPARED
        ],
        blocking_before=blocking_before,
        blocking_after=len(blocking),
        passed=order_matches and not missing and not blocking and extraction.status == "ok",
    )
