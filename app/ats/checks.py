# What: turns an extraction into numbers (`measure`) and the numbers into findings
#       (`run_checks`), one per concrete problem, each tied to a rubric check.
# Why: a finding must be verifiable against the uploaded file: it names the place, quotes
#      a short excerpt and states what was counted ("lines from different columns are
#      adjacent in 14 of 39 line pairs"). The same `measure` runs on the exported files, so
#      the review can show before and after with identical measurements.
# Used by: app/ats/service.py, app/ats/verify.py, tests/test_ats_*.py.

import re

from app.ats.schema import (
    CvFinding,
    CvFindingLocation,
    CvLine,
    CvMeasurements,
    CvSectionReport,
    Extraction,
    Severity,
)
from app.ats.sections import (
    CANONICAL,
    detect_sections,
    document_language,
    heading_info,
    is_bullet,
    is_letter_spaced,
)

GREENHOUSE_SIZE_LIMIT = int(2.5 * 1024 * 1024)
# Extra column switches (beyond reading each column once) from which mixed text is treated
# as blocking a reliable parse rather than as a risk.
BLOCKING_SWITCHES = 3
EXCERPT_CHARS = 160

# Abbreviations in job titles and what they stand for (Greenhouse's example: "Sr. Account Exec").
TITLE_ABBREVIATIONS: dict[str, str] = {
    "sr": "Senior", "jr": "Junior", "mgr": "Manager", "exec": "Executive", "asst": "Assistant",
    "assoc": "Associate", "dir": "Director", "dev": "Developer", "mgmt": "Management",
    "dept": "Department", "eng": "Engineer", "engr": "Engineer", "coord": "Coordinator",
    "admin": "Administrator", "acct": "Account", "svc": "Service", "ops": "Operations",
}  # fmt: skip
_ABBREVIATION = re.compile(
    r"\b(" + "|".join(TITLE_ABBREVIATIONS) + r")\b\.?(?=\s|$|[,/|)-])", re.IGNORECASE
)
_PAGE_NUMBER = re.compile(
    r"^(?:page|seite|p\.|s\.)?\s*-?\s*\d{1,2}\s*-?(?:\s*(?:of|von|/)\s*\d{1,2})?$", re.IGNORECASE
)


def is_page_number(text: str) -> bool:
    """ "Page 1", "Seite 1 von 2", "2/3", "- 1 -": page furniture, not CV content."""
    return bool(_PAGE_NUMBER.match(text.strip()))


def expand_title(text: str) -> tuple[str, list[str]]:
    """Spell out title abbreviations: "Sr. Account Exec" → ("Senior Account Executive",
    ["Sr.", "Exec"]). Text without abbreviations comes back unchanged with an empty list."""
    found: list[str] = []

    def replace(match: re.Match[str]) -> str:
        found.append(match.group(0))
        return TITLE_ABBREVIATIONS[match.group(1).lower()]

    return _ABBREVIATION.sub(replace, text), found


def is_title_line(line_text: str) -> bool:
    """A short line without list marker, digits or sentence punctuation: where titles sit."""
    text = line_text.strip()
    return (
        3 <= len(text) <= 60
        and not is_bullet(text)
        and not any(ch.isdigit() for ch in text)
        and not text.endswith((".", ";"))
    )


def section_reports(extraction: Extraction) -> tuple[CvSectionReport, CvSectionReport]:
    """Sections as a simple parser sees them, and as the page lays them out."""
    parser = [line for line in extraction.lines if line.survives_simple_parse]
    return (
        detect_sections(parser, "parser"),
        detect_sections(extraction.intended(), "intended"),
    )


# ---------------------------------------------------------------- measuring


def _switches(lines: list[CvLine]) -> tuple[int, int]:
    """(adjacent pairs of column lines, pairs whose two lines sit in different columns).
    Only lines on the same page are compared; lines spanning the page are skipped over."""
    pairs = switches = 0
    previous: CvLine | None = None
    for line in lines:
        if line.column is None or line.region in ("header", "footer"):
            continue
        if previous is not None and previous.page == line.page:
            pairs += 1
            switches += int(previous.column != line.column)
        previous = line
    return pairs, switches


def _out_of_order(lines: list[CvLine]) -> tuple[int, int]:
    """(adjacent pairs of body lines in parser order, pairs whose second line does not
    come next on the page). Header and footer text is left out: it has no place in the flow."""
    body = [line for line in lines if line.region not in ("header", "footer")]
    rank = {
        line.index: position
        for position, line in enumerate(sorted(body, key=lambda item: item.intended_index))
    }
    jumps = sum(
        1 for a, b in zip(body, body[1:], strict=False) if rank[b.index] != rank[a.index] + 1
    )
    return max(len(body) - 1, 0), jumps


def _misfiled(
    extraction: Extraction, parser: CvSectionReport, intended: CvSectionReport
) -> list[CvLine]:
    """Body lines a parser reads under a different section than the page shows."""
    read_as, laid_out = parser.section_of(), intended.section_of()
    return [
        line
        for line in extraction.lines
        if line.region not in ("header", "footer")
        and line.index in read_as
        and line.index in laid_out
        and read_as[line.index] != laid_out[line.index]
    ]


def measure(
    extraction: Extraction, parser: CvSectionReport, intended: CvSectionReport
) -> CvMeasurements:
    """Count everything the checks look at. Pure: the same file gives the same numbers."""
    lines = extraction.lines
    pairs, switches = _switches(lines)
    _expected_pairs, expected = _switches(extraction.intended())
    order_pairs, jumps = _out_of_order(lines)
    layout_columns = max((t.cols for t in extraction.tables if t.layout), default=1)
    data_tables = [t for t in extraction.tables if not t.layout]
    fonts = extraction.fonts
    return CvMeasurements(
        text_chars=extraction.text_chars,
        lines=len(lines),
        columns=max([p.columns for p in extraction.pages] + [layout_columns]),
        column_line_pairs=pairs,
        column_switches=switches,
        expected_column_switches=expected,
        mixed_column_lines=sum(1 for line in lines if line.mixed_columns),
        order_pairs=order_pairs,
        out_of_order_pairs=jumps,
        misfiled_lines=len(_misfiled(extraction, parser, intended)),
        tables=len(data_tables),
        table_lines=sum(len(t.line_indexes) for t in data_tables),
        text_boxes=extraction.text_boxes,
        text_box_lines=sum(1 for line in lines if line.region == "textbox"),
        header_footer_lines=sum(1 for line in lines if line.region in ("header", "footer")),
        contact_items=len(intended.contact_items),
        contact_only_in_header_footer=sum(
            1 for item in intended.contact_items if item.only_in_header_footer
        ),
        lines_not_in_main_text=sum(1 for line in lines if not line.survives_simple_parse),
        lines_outside_body_paragraphs=(
            sum(1 for line in lines if line.region != "body")
            if extraction.file_type == "docx"
            else 0
        ),
        images=extraction.images,
        image_only_pages=sum(1 for page in extraction.pages if page.image_only),
        section_columns=extraction.section_columns,
        core_sections_detected=[k for k in parser.detected if k not in parser.missing_core][:8],
        core_sections_missing=parser.missing_core,
        nonstandard_headings=len(parser.nonstandard_headings),
        unrecognised_headings=len(parser.unrecognised_headings),
        encoding_issues=fonts.cid_glyphs + fonts.replacement_chars + fonts.ligatures,
        letter_spaced_lines=fonts.letter_spaced_lines,
        small_text_chars=fonts.small_text_chars,
        unlocated_lines=extraction.unlocated_lines,
    )


# ---------------------------------------------------------------- findings


def _excerpt(lines: list[CvLine] | list[str]) -> str:
    texts = [line if isinstance(line, str) else line.text for line in lines]
    joined = " / ".join(text.strip() for text in texts if text.strip())
    return joined if len(joined) <= EXCERPT_CHARS else joined[: EXCERPT_CHARS - 1] + "…"


def _span(lines: list[CvLine]) -> CvFindingLocation:
    if not lines:
        return CvFindingLocation()
    return CvFindingLocation(
        page=lines[0].page,
        line_start=min(line.index for line in lines),
        line_end=max(line.index for line in lines),
        region=lines[0].region,
    )


def _plural(count: int, word: str) -> str:
    if count == 1:
        return f"{count} {word}"
    return f"{count} {word}es" if word.endswith(("x", "s")) else f"{count} {word}s"


def _insufficient_text(extraction: Extraction) -> CvFinding:
    image_pages = [page.number for page in extraction.pages if page.image_only]
    pages = extraction.page_count or 1
    if image_pages:
        evidence = (
            f"The file's text layer holds {extraction.text_chars} characters on "
            f"{_plural(pages, 'page')}; {_plural(len(image_pages), 'page')} "
            f"({', '.join(map(str, image_pages))}) {'is' if len(image_pages) == 1 else 'are'} "
            "a picture covering at least half the page, with no text."
        )
    else:
        evidence = (
            f"The file's text layer holds {extraction.text_chars} characters on "
            f"{_plural(pages, 'page')}, too few for a CV "
            f"({_plural(extraction.images, 'picture')} found)."
        )
    return CvFinding(
        key="image_only",
        rubric_id="image_only",
        severity="blocks_parsing",
        title="This file has no readable text",
        location=CvFindingLocation(page=image_pages[0] if image_pages else 1),
        evidence=evidence,
        measured={
            "text_chars": extraction.text_chars,
            "pages": pages,
            "image_only_pages": image_pages,
        },
        impact="A parser gets nothing to file: no name, contact details, jobs or skills. "
        "This review cannot show sections or suggest edits either (it does not use OCR).",
        fix="Open the original in Word, Google Docs or your CV tool and choose 'Save as "
        "PDF' / 'Download as PDF' (not 'print to image', not a scan or photo), or upload "
        "the .docx. If you only have the scan, retype it into a document first.",
        fix_kind="manual",
        confidence="high",
        uncertainty="Some applicant tracking systems run OCR on scans; many do not, and "
        "OCR output is error-prone.",
    )


def _reading_order(
    extraction: Extraction, m: CvMeasurements, misfiled: list[CvLine]
) -> CvFinding | None:
    extra = m.column_switches - m.expected_column_switches
    if extra <= 0 and m.mixed_column_lines == 0 and m.out_of_order_pairs < 3:
        return None
    column_lines = [line for line in extraction.lines if line.column is not None]
    first_switch = next(
        (
            position
            for position in range(1, len(column_lines))
            if column_lines[position].column != column_lines[position - 1].column
        ),
        0,
    )
    sample = column_lines[max(first_switch - 1, 0) : first_switch + 3] or extraction.lines[:4]
    if m.columns > 1:
        evidence = (
            "In this file's stored text order, lines from different columns are adjacent in "
            f"{m.column_switches} of {m.column_line_pairs} line pairs; reading each column "
            f"once from top to bottom needs {m.expected_column_switches}."
        )
    else:
        evidence = (
            f"{m.out_of_order_pairs} of {m.order_pairs} adjacent line pairs are stored in a "
            "different order than they appear on the page."
        )
    if m.mixed_column_lines:
        evidence += f" {_plural(m.mixed_column_lines, 'line')} join text from two columns."
    if misfiled:
        heading = _heading_above(extraction, misfiled[0])
        evidence += (
            f" {_plural(len(misfiled), 'line')} end up under a different section heading "
            f"than on the page (for example '{misfiled[0].text.strip()[:50]}' is read "
            f"under '{heading}')."
        )
    blocking = extra >= BLOCKING_SWITCHES or m.mixed_column_lines >= BLOCKING_SWITCHES
    severity: Severity = "blocks_parsing" if blocking else "may_lose_information"
    by_structure = extraction.file_type == "docx"
    return CvFinding(
        key="reading_order",
        rubric_id="reading_order",
        severity=severity,
        title="The stored text order mixes the columns",
        location=_span(sample),
        excerpt=_excerpt(sample),
        evidence=evidence,
        measured={
            "column_switches": m.column_switches,
            "column_line_pairs": m.column_line_pairs,
            "expected_column_switches": m.expected_column_switches,
            "mixed_column_lines": m.mixed_column_lines,
            "out_of_order_pairs": m.out_of_order_pairs,
            "order_pairs": m.order_pairs,
            "misfiled_lines": m.misfiled_lines,
        },
        impact="A parser that follows the stored order reads the sidebar and the main "
        "column as one mixed list, so entries are filed under the wrong heading.",
        fix="Accept 'Read the columns one after the other'. The export then holds every "
        "line once, in a single column.",
        confidence="high" if by_structure else "medium",
        uncertainty=(
            "A layout table is read row by row by readers that follow the document order."
            if by_structure
            else "Columns are detected from empty vertical strips on the page, a heuristic. "
            "Parsers that detect columns themselves may read this file in the right order."
        )
        + (
            f" {_plural(m.unlocated_lines, 'line')} could not be matched to a page position."
            if m.unlocated_lines
            else ""
        ),
    )


def _heading_above(extraction: Extraction, line: CvLine) -> str:
    for candidate in reversed(extraction.lines[: line.index]):
        if candidate.survives_simple_parse and heading_info(candidate.text):
            return candidate.text.strip()
    return "the lines before the first heading"


def _columns(extraction: Extraction, m: CvMeasurements) -> list[CvFinding]:
    findings = []
    sources_fix = "Use a single column. The export is always single-column."
    for page in extraction.pages:
        if page.columns < 2:
            continue
        on_page = [line for line in extraction.lines if line.page == page.number]
        counts = [
            sum(1 for line in on_page if line.column == column) for column in range(page.columns)
        ]
        findings.append(
            CvFinding(
                key=f"columns:page{page.number}",
                rubric_id="columns",
                severity="may_lose_information",
                title=f"Page {page.number} has {page.columns} text columns",
                location=CvFindingLocation(page=page.number),
                evidence=f"Page {page.number} has {page.columns} blocks of text side by side, "
                f"separated at x = {', '.join(f'{x:.0f} pt' for x in page.gutters)} "
                f"({' and '.join(map(str, counts))} lines).",
                measured={"columns": page.columns, "gutters": page.gutters, "lines": counts},
                impact="Columned layouts are a documented cause of partial parses.",
                fix=sources_fix,
                fix_kind="export",
                confidence="medium",
                uncertainty="Detected from an empty vertical strip between text blocks; a "
                "wide gap inside a single column can look the same.",
            )
        )
    for table in extraction.tables:
        if not table.layout:
            continue
        inside = [line for line in extraction.lines if line.index in set(table.line_indexes)]
        nested = sum(1 for line in extraction.lines if line.column is not None) - len(inside)
        findings.append(
            CvFinding(
                key=f"layout_table:{table.id}",
                rubric_id="columns",
                severity="may_lose_information",
                title=f"The page layout is a table with {table.cols} columns",
                location=_span(inside),
                excerpt=_excerpt(inside[:3]),
                evidence=f"A table with {table.rows} rows and {table.cols} columns places "
                f"whole sections side by side; {len(inside) + max(nested, 0)} lines sit inside it.",
                measured={"rows": table.rows, "cols": table.cols, "lines": len(inside)},
                impact="Readers follow a table row by row, which mixes the side-by-side "
                "sections; a reader that returns only body paragraphs returns none of it.",
                fix=sources_fix,
                fix_kind="export",
                confidence="high",
            )
        )
    if extraction.section_columns > 1:
        findings.append(
            CvFinding(
                key="section_columns",
                rubric_id="columns",
                severity="may_lose_information",
                title=f"The Word page is set to {extraction.section_columns} columns",
                evidence=f"A section of the document uses {extraction.section_columns} "
                "newspaper-style columns (`w:cols`). The text itself is stored in reading "
                "order, so no mixing was measured in this file.",
                measured={"section_columns": extraction.section_columns},
                impact="The columns appear once the file is converted to PDF or rendered by "
                "a layout-based parser, where they can be mixed.",
                fix=sources_fix,
                fix_kind="export",
                confidence="medium",
                uncertainty="The risk depends on how the receiving system converts the file.",
            )
        )
    return findings


def _tables(extraction: Extraction) -> list[CvFinding]:
    findings = []
    by_index = {line.index: line for line in extraction.lines}
    for table in extraction.tables:
        if table.layout:
            continue
        inside = [by_index[i] for i in table.line_indexes]
        where = f" on page {table.page}" if table.page else ""
        evidence = (
            f"A table with {table.rows} rows and {table.cols} columns{where} holds "
            f"{len(inside)} lines; its cells are read one per line "
            f"(for example '{_excerpt(inside[2:4] or inside[:2])}')."
        )
        if extraction.file_type == "docx":
            evidence += (
                " A reader that returns only body paragraphs (python-docx `paragraphs`) "
                "returns none of them."
            )
        findings.append(
            CvFinding(
                key=f"table:{table.id}",
                rubric_id="tables",
                severity="may_lose_information",
                title=f"Table with {table.rows} rows and {table.cols} columns",
                location=_span(inside),
                excerpt=_excerpt(inside[:4]),
                evidence=evidence,
                measured={"rows": table.rows, "cols": table.cols, "lines": len(inside)},
                impact="Values that belong together (skill and level, date and job) are "
                "split across lines, and some readers skip table text.",
                fix="Accept 'Write the table as lines' to turn each row into one line of text.",
                confidence="high" if extraction.file_type == "docx" else "medium",
                uncertainty=""
                if extraction.file_type == "docx"
                else "Only tables drawn with lines are detected in a PDF.",
            )
        )
    return findings


def _header_footer(extraction: Extraction, intended: CvSectionReport) -> list[CvFinding]:
    margin = [line for line in extraction.lines if line.region in ("header", "footer")]
    margin = [line for line in margin if not is_page_number(line.text)]
    if not margin:
        return []
    only = [item for item in intended.contact_items if item.only_in_header_footer]
    in_body = len(intended.contact_items) - len(only)
    is_docx = extraction.file_type == "docx"
    if not only:
        return [
            CvFinding(
                key="header_footer_text",
                rubric_id="header_footer_contact",
                severity="cosmetic",
                title="Text in the page header or footer",
                location=_span(margin),
                excerpt=_excerpt(margin[:3]),
                evidence=f"{_plural(len(margin), 'line')} sit in the page header or footer "
                "area. No contact detail is found only there.",
                measured={"header_footer_lines": len(margin)},
                impact="Header and footer text may be skipped by a parser.",
                fix="Keep anything a recruiter needs in the body. The export writes this "
                "text as normal lines.",
                fix_kind="export",
                confidence="high" if is_docx else "low",
            )
        ]
    kinds = {"email": "e-mail address", "phone": "phone number", "link": "link"}
    listed = ", ".join(f"{kinds[item.kind]} {item.value}" for item in only)
    carrying_indexes = {index for item in only for index in item.line_indexes}
    carrying = [line for line in margin if line.index in carrying_indexes]
    if is_docx:
        where = "the Word page header/footer, which is stored outside the main text"
    else:
        page = carrying[0].page if carrying else 1
        where = (
            f"the top or bottom margin band of page {page} (the outer 7% of the page, "
            "where page headers and footers are placed)"
        )
    return [
        CvFinding(
            key="header_footer_contact",
            rubric_id="header_footer_contact",
            severity="may_lose_information",
            title="Contact details are only in the page header or footer",
            location=_span(carrying or margin),
            excerpt=_excerpt(carrying or margin),
            evidence=f"Found only in {where}: {listed}. {in_body} of "
            f"{len(intended.contact_items)} contact details are in the body.",
            measured={
                "contact_items": len(intended.contact_items),
                "only_in_header_footer": len(only),
                "in_body": in_body,
            },
            impact="If a parser skips headers and footers, the candidate record is created "
            "without these details and a recruiter cannot reach you.",
            fix="Accept 'Move contact details into the body' to put them under your name.",
            confidence="high" if is_docx else "low",
            uncertainty=""
            if is_docx
            else "A PDF does not record whether text is a page header. A stored-order "
            "reader does return this text; the risk is with parsers that cut the margin "
            "areas, and with the Word original if it used a real header.",
        )
    ]


def _section_headings(
    extraction: Extraction, parser: CvSectionReport, intended: CvSectionReport
) -> list[CvFinding]:
    findings = []
    by_index = {line.index: line for line in extraction.lines}
    language = document_language(extraction.lines)
    in_margin_only = any(item.only_in_header_footer for item in intended.contact_items)
    missing = [kind for kind in parser.missing_core if not (kind == "contact" and in_margin_only)]
    if missing:
        names = {"contact": "contact details (e-mail or phone)"}
        wanted = [names.get(kind, f"'{CANONICAL[kind][language]}'") for kind in missing]
        seen = len([line for line in extraction.lines if line.survives_simple_parse])
        findings.append(
            CvFinding(
                key="missing_sections",
                rubric_id="section_headings",
                severity="may_lose_information",
                title="Core sections without a recognisable heading",
                evidence=f"No heading or content was recognised for: {', '.join(wanted)}. "
                f"Checked {seen} lines against English and German heading lists; found "
                f"headings for: {', '.join(parser.detected) or 'none'}.",
                measured={"missing": missing, "detected": parser.detected, "lines": seen},
                impact="Without a recognisable heading a parser may not file your jobs, "
                "degrees or skills as such.",
                fix="Add a plain heading on its own line above each part: "
                + ", ".join(w for w in wanted if w.startswith("'"))
                + "."
                if any(w.startswith("'") for w in wanted)
                else "Add your e-mail address and phone number near the top of the CV.",
                fix_kind="manual",
                confidence="medium",
                uncertainty="Headings outside the built-in English and German lists are not "
                "recognised by this check, though a parser might know them.",
            )
        )
    for span in parser.nonstandard_headings:
        line = by_index[span.line_indexes[0]]
        info = heading_info(line.text)
        proposal = info.canonical if info else CANONICAL[span.kind][language]
        spaced = is_letter_spaced(line.text)
        findings.append(
            CvFinding(
                key=f"heading:{line.index}",
                rubric_id="section_headings",
                severity="may_lose_information",
                title=f"Unusual heading: '{line.text.strip()}'",
                location=CvFindingLocation(
                    page=line.page, line_start=line.index, line_end=line.index, section=span.kind
                ),
                excerpt=line.text.strip(),
                evidence=(
                    f"The heading is typed with a space between every letter; it stands for "
                    f"the {span.kind} section."
                    if spaced
                    else f"'{line.text.strip()}' introduces the {span.kind} section "
                    f"({_plural(len(span.line_indexes) - 1, 'line')}) but is not one of the "
                    "common names for it."
                ),
                measured={"section": span.kind, "lines": len(span.line_indexes) - 1},
                impact="A parser that does not know this wording cannot tell what the lines "
                "below it are.",
                fix=f"Accept the edit to rename it to '{proposal}'.",
                confidence="medium",
                uncertainty="This review recognised the wording from its own list; whether "
                "a given parser does is not documented.",
            )
        )
    if parser.unrecognised_headings:
        shown = parser.unrecognised_headings[:5]
        first = by_index[shown[0].line_index]
        findings.append(
            CvFinding(
                key="unrecognised_headings",
                rubric_id="section_headings",
                severity="cosmetic",
                title="Heading-like lines that name no known section",
                location=CvFindingLocation(
                    page=first.page, line_start=first.index, line_end=first.index
                ),
                excerpt=_excerpt([item.text for item in shown]),
                evidence=f"{_plural(len(parser.unrecognised_headings), 'line')} look like "
                "headings (heading style, larger type or capitals) but match no section "
                "name in the English and German lists.",
                measured={"count": len(parser.unrecognised_headings)},
                impact="The lines below such a heading may stay unclassified.",
                fix="If one of these introduces your experience, education or skills, "
                "rename it to the plain section name.",
                fix_kind="manual",
                confidence="low",
                uncertainty="Company names or titles set in capitals also match this pattern.",
            )
        )
    return findings


def _text_boxes(extraction: Extraction) -> list[CvFinding]:
    inside = [line for line in extraction.lines if line.region == "textbox"]
    if not inside:
        return []
    return [
        CvFinding(
            key="text_boxes",
            rubric_id="text_boxes",
            severity="may_lose_information",
            title=f"{_plural(extraction.text_boxes, 'text box')} in the document",
            location=_span(inside),
            excerpt=_excerpt(inside[:3]),
            evidence=f"{_plural(len(inside), 'line')} sit in "
            f"{_plural(extraction.text_boxes, 'text box')}. The text is stored inside a "
            "drawing object, not in the paragraph flow; a reader that returns only body paragraphs "
            "(python-docx `paragraphs`) returns none of it.",
            measured={"text_boxes": extraction.text_boxes, "lines": len(inside)},
            impact="Text-box content may be skipped, repeated or placed away from where "
            "it appears on the page.",
            fix="Type this text as normal paragraphs. The export writes it as normal lines "
            "at the position shown in the reading order.",
            fix_kind="export",
            confidence="high",
        )
    ]


def _graphics(extraction: Extraction) -> list[CvFinding]:
    if not extraction.images:
        return []
    partial = [page.number for page in extraction.pages if page.image_only]
    covered = max((page.image_coverage for page in extraction.pages), default=0.0)
    if partial:
        return [
            CvFinding(
                key="image_only_pages",
                rubric_id="image_only",
                severity="may_lose_information",
                title="Some pages are only a picture",
                location=CvFindingLocation(page=partial[0]),
                evidence=f"{_plural(len(partial), 'page')} ({', '.join(map(str, partial))}) "
                "consist of a picture with no text; the other pages have a text layer.",
                measured={"image_only_pages": partial},
                impact="Nothing on those pages reaches a parser.",
                fix="Replace the scanned pages with text pages and export the CV again.",
                fix_kind="manual",
                confidence="high",
            )
        ]
    share = f"; the largest covers {covered:.0%} of a page" if extraction.pages else ""
    return [
        CvFinding(
            key="graphics",
            rubric_id="graphics",
            severity="cosmetic",
            title=f"{_plural(extraction.images, 'picture')} in the file",
            location=CvFindingLocation(
                page=next((p.number for p in extraction.pages if p.images), None)
            ),
            evidence=f"{_plural(extraction.images, 'picture')} found{share}. Any text inside "
            "a picture is not in the file's text.",
            measured={"images": extraction.images, "largest_coverage": round(covered, 3)},
            impact="Words that are part of a picture (logos, icons, skill charts) are not read.",
            fix="Keep facts as text. Pictures are not carried into the export.",
            fix_kind="export",
            confidence="high",
            uncertainty="This review cannot see what a picture shows.",
        )
    ]


def _fonts(extraction: Extraction) -> list[CvFinding]:
    fonts = extraction.fonts
    findings = []
    broken = fonts.cid_glyphs + fonts.replacement_chars
    if broken:
        share = broken / max(extraction.text_chars, 1)
        findings.append(
            CvFinding(
                key="unreadable_characters",
                rubric_id="fonts_encoding",
                severity="blocks_parsing" if share > 0.2 else "may_lose_information",
                title="Characters that extract as placeholders",
                excerpt=_excerpt(fonts.examples[:2]),
                evidence=f"{broken} of {extraction.text_chars} characters extract as "
                f"placeholders ({fonts.cid_glyphs} '(cid:n)' glyphs, "
                f"{fonts.replacement_chars} replacement or private-use characters); "
                f"{fonts.fonts_without_unicode_map} of {fonts.fonts_total} fonts have no "
                "Unicode map.",
                measured={
                    "cid_glyphs": fonts.cid_glyphs,
                    "replacement_chars": fonts.replacement_chars,
                    "fonts_without_unicode_map": fonts.fonts_without_unicode_map,
                },
                impact="The affected words cannot be read or matched by any parser.",
                fix="Export the CV again with a standard font (Arial, Calibri, Liberation "
                "Sans) and font embedding switched on.",
                fix_kind="manual",
                confidence="high",
            )
        )
    if fonts.ligatures:
        findings.append(
            CvFinding(
                key="ligatures",
                rubric_id="fonts_encoding",
                severity="cosmetic",
                title="Ligature characters in the text",
                excerpt=_excerpt(fonts.examples[:2]),
                evidence=f"{_plural(fonts.ligatures, 'ligature glyph')} (such as 'ﬁ' or 'ﬂ') "
                "are stored as single characters.",
                measured={"ligatures": fonts.ligatures},
                impact="A word containing a ligature does not match the same word typed "
                "normally ('proﬁcient' vs 'proficient').",
                fix="Accept 'Replace ligature characters' to write them as normal letters.",
                confidence="high",
            )
        )
    if fonts.letter_spaced_lines:
        spaced = [line for line in extraction.lines if is_letter_spaced(line.text)]
        findings.append(
            CvFinding(
                key="letter_spacing",
                rubric_id="fonts_encoding",
                severity="may_lose_information",
                title="Text typed with spaces between the letters",
                location=_span(spaced[:1]),
                excerpt=_excerpt(spaced[:2]),
                evidence=f"{_plural(len(spaced), 'line')} have a space between every letter.",
                measured={"letter_spaced_lines": len(spaced)},
                impact="'S K I L L S' is read as six one-letter words, not as 'Skills'.",
                fix="Accept the edits that write these lines without the extra spaces.",
                confidence="high",
            )
        )
    if fonts.small_text_chars:
        findings.append(
            CvFinding(
                key="small_text",
                rubric_id="fonts_encoding",
                severity="cosmetic",
                title="Very small text",
                evidence=f"{fonts.small_text_chars} characters are smaller than 6 pt.",
                measured={"small_text_chars": fonts.small_text_chars},
                impact="Tiny text is hard for people to read and is sometimes treated as "
                "hidden text.",
                fix="Use at least 9 pt. The export sets all text in a normal size.",
                fix_kind="export",
                confidence="high",
            )
        )
    return findings


def _file(extraction: Extraction) -> list[CvFinding]:
    if extraction.size_bytes <= GREENHOUSE_SIZE_LIMIT:
        return []
    size_mb = extraction.size_bytes / (1024 * 1024)
    return [
        CvFinding(
            key="file_size",
            rubric_id="file_type",
            severity="may_lose_information",
            title="Large file",
            evidence=f"The file is {size_mb:.1f} MB. Greenhouse documents that resumes over "
            "2.5 MB are not parsed.",
            measured={"size_bytes": extraction.size_bytes, "limit_bytes": GREENHOUSE_SIZE_LIMIT},
            impact="On systems with a size limit the profile fields stay empty.",
            fix="Remove pictures or export again. The export contains only text and is small.",
            fix_kind="export",
            confidence="high",
            uncertainty="Other systems have other limits.",
        )
    ]


def _job_titles(extraction: Extraction, parser: CvSectionReport) -> list[CvFinding]:
    findings = []
    by_index = {line.index: line for line in extraction.lines}
    for span in parser.sections:
        if span.kind != "experience":
            continue
        for index in span.line_indexes[1:]:
            line = by_index[index]
            expanded, found = expand_title(line.text)
            if not found or not is_title_line(line.text):
                continue
            findings.append(
                CvFinding(
                    key=f"title:{line.index}",
                    rubric_id="job_titles",
                    severity="cosmetic",
                    title=f"Abbreviated job title: '{line.text.strip()}'",
                    location=CvFindingLocation(
                        page=line.page,
                        line_start=line.index,
                        line_end=line.index,
                        section="experience",
                    ),
                    excerpt=line.text.strip(),
                    evidence=f"The line uses {_plural(len(found), 'abbreviation')} "
                    f"({', '.join(found)}).",
                    measured={"abbreviations": found},
                    impact="An abbreviated title may not be recognised as a job title.",
                    fix=f"Accept the edit to write '{expanded.strip()}'.",
                    confidence="medium",
                    uncertainty="If the abbreviation is part of your official title, keep it.",
                )
            )
    return findings


def run_checks(
    extraction: Extraction,
    parser: CvSectionReport,
    intended: CvSectionReport,
    measurements: CvMeasurements,
) -> list[CvFinding]:
    """Every finding for one file, most severe first. A file without usable text gets the
    single "no readable text" finding: nothing else can be verified on it."""
    if extraction.status == "insufficient_text":
        return [_insufficient_text(extraction), *_file(extraction)]
    findings: list[CvFinding] = []
    order = _reading_order(extraction, measurements, _misfiled(extraction, parser, intended))
    if order is not None:
        findings.append(order)
    findings += _columns(extraction, measurements)
    findings += _tables(extraction)
    findings += _header_footer(extraction, intended)
    findings += _section_headings(extraction, parser, intended)
    findings += _text_boxes(extraction)
    findings += _graphics(extraction)
    findings += _fonts(extraction)
    findings += _file(extraction)
    findings += _job_titles(extraction, parser)
    rank = {"blocks_parsing": 0, "may_lose_information": 1, "cosmetic": 2}
    return sorted(findings, key=lambda finding: rank[finding.severity])
