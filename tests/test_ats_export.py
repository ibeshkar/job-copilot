# What: tests for the export round trip of a CV revision: write DOCX and PDF
#       (app/ats/export.py), read both back with the same extraction code and verify
#       reading order, approved facts and the before/after measurements (app/ats/verify.py).
# Why: the export is offered as the fix for layout problems, so the claim is tested the way
#      a user would check it: the two-column CV's 11 column jumps must measure 0 afterwards,
#      every approved fact must still be there, and a broken export must be reported as such.

import io
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.ats import suggest
from app.ats.checks import measure, run_checks, section_reports
from app.ats.content import apply_ops, build_content
from app.ats.export import export_lines, render, to_docx, to_pdf
from app.ats.extract import extract, extract_bytes
from app.ats.schema import CvMeasurements, CvRevisionContent
from app.ats.verify import approved_facts, verify_export

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "ats"


def revised(name: str, accept: bool = True) -> tuple[CvRevisionContent, CvMeasurements, int]:
    """(the CV with every suggested edit applied, the upload's measurements, its number of
    blocking findings)."""
    extraction = extract(name, (FIXTURES / name).read_bytes())
    parser, intended = section_reports(extraction)
    before = measure(extraction, parser, intended)
    findings = run_checks(extraction, parser, intended, before)
    content = build_content(extraction)
    if accept:
        drafts = suggest.build_suggestions(extraction, content, findings)
        content = apply_ops(content, [op for draft in drafts for op in draft.ops])
    return content, before, sum(1 for f in findings if f.severity == "blocks_parsing")


@pytest.mark.parametrize("file_type", ["docx", "pdf"])
def test_round_trip_of_the_two_column_cv_measures_the_fix(file_type: str) -> None:
    content, before, blocking = revised("two_column_header_table.pdf")
    assert (before.column_switches, before.misfiled_lines, blocking) == (11, 20, 1)

    report = verify_export(content, file_type, render(content, file_type), before, blocking)

    assert report.passed and report.text_status == "ok"
    # Reading order: all 33 paragraphs come back one after the other, and nothing else.
    assert (report.lines_in_order, report.lines_total, report.extra_chars) == (33, 33, 0)
    assert report.order_matches and report.first_line_out_of_order is None
    # Approved facts: every one of them is in the re-read file.
    assert (report.facts_found, report.facts_total) == (36, 36) and report.missing_facts == []
    # Findings: the one that blocked parsing is gone, none remains.
    assert (report.blocking_before, report.blocking_after) == (1, 0)
    assert report.remaining_findings == [] and report.core_sections_missing == []
    # The same measurements, before and after.
    delta = {item.key: (item.before, item.after) for item in report.comparison}
    assert delta["columns"] == (2, 1)
    assert delta["column_switches"] == (11, 0)
    assert delta["out_of_order_pairs"] == (11, 0)
    assert delta["misfiled_lines"] == (20, 0)
    assert delta["tables"] == (1, 0) and delta["table_lines"] == (14, 0)
    assert delta["header_footer_lines"] == (3, 0)
    assert delta["contact_only_in_header_footer"] == (3, 0)
    assert delta["images"] == (1, 0) and delta["nonstandard_headings"] == (1, 0)
    assert all(item.label for item in report.comparison)


@pytest.mark.parametrize("file_type", ["docx", "pdf"])
def test_round_trip_of_the_two_column_word_file(file_type: str) -> None:
    content, before, blocking = revised("two_column_header_table.docx")

    report = verify_export(content, file_type, render(content, file_type), before, blocking)

    assert report.passed and (report.facts_found, report.facts_total) == (36, 36)
    delta = {item.key: (item.before, item.after) for item in report.comparison}
    assert delta["column_switches"] == (7, 0) and delta["misfiled_lines"] == (18, 0)
    assert delta["text_box_lines"] == (2, 0)
    assert delta["lines_outside_body_paragraphs"] == (39, 0)
    assert delta["contact_only_in_header_footer"] == (3, 0)


@pytest.mark.parametrize(
    "name",
    ["clean_single_column.pdf", "clean_single_column.docx", "german_headings.docx",
     "german_headings.pdf", "newspaper_columns.docx"],
)  # fmt: skip
def test_other_cvs_round_trip_without_loss(name: str) -> None:
    content, before, blocking = revised(name)
    for file_type in ("docx", "pdf"):
        report = verify_export(content, file_type, render(content, file_type), before, blocking)
        assert report.passed, (name, file_type, report.missing_facts)
        assert report.facts_found == report.facts_total > 20
        assert report.measurements.columns == 1 and report.measurements.section_columns == 1


def test_german_text_survives_both_exports() -> None:
    content, _before, _blocking = revised("german_headings.docx")
    for file_type in ("docx", "pdf"):
        text = extract_bytes(file_type, render(content, file_type)).plain_text()
        assert "München, Deutschland" in text and "Marktplatz Süd GmbH" in text
        assert "für 240 Filialen" in " ".join(text.split())


def test_the_exported_word_file_has_only_plain_body_paragraphs() -> None:
    content, _before, _blocking = revised("two_column_header_table.docx")
    data = to_docx(content)

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        body = archive.read("word/document.xml").decode()
    for forbidden in (
        "<w:tbl>",
        "<w:tbl ",
        "w:txbxContent",
        "<w:drawing",
        "<w:pict",
        "w:cols w:num",
    ):
        assert forbidden not in body
    assert not [n for n in names if n.startswith(("word/header", "word/footer", "word/media"))]
    extraction = extract_bytes("docx", data)
    assert {line.region for line in extraction.lines} == {"body"}
    assert extraction.tables == [] and extraction.text_boxes == 0 and extraction.images == 0
    assert [line.text for line in extraction.lines] == [line.text for line in export_lines(content)]
    assert [line.text for line in extraction.lines if line.heading_style] == [
        "Languages", "Skills", "Tools", "Profile", "Work Experience", "Education",
    ]  # fmt: skip


def test_the_exported_pdf_is_real_text_in_one_column() -> None:
    content, _before, _blocking = revised("two_column_header_table.pdf")
    data = to_pdf(content)

    reader = PdfReader(io.BytesIO(data))
    text = reader.pages[0].extract_text()
    assert text.startswith("Mira Solberg\nmira.solberg@example.com | +49 30 5550142")
    assert "Python: Advanced" in text and "Cut nightly pipeline runtime by 42%" in text
    fonts = reader.pages[0]["/Resources"]["/Font"]
    assert all("/ToUnicode" in fonts[name].get_object() for name in fonts)  # text maps to Unicode
    extraction = extract_bytes("pdf", data)
    assert [page.columns for page in extraction.pages] == [1]
    assert extraction.images == 0 and extraction.tables == []
    assert {line.region for line in extraction.lines} == {"body"}
    assert extraction.fonts.fonts_without_unicode_map == 0


def test_exports_are_reproducible_byte_for_byte() -> None:
    content, _before, _blocking = revised("clean_single_column.docx")
    assert to_docx(content) == to_docx(content)
    assert to_pdf(content) == to_pdf(content)


def test_bullets_are_written_as_plain_markers() -> None:
    content, _before, _blocking = revised("clean_single_column.docx")
    content.blocks[9].text = "• Cut nightly pipeline runtime by 42%."
    lines = export_lines(content)
    assert lines[9].kind == "bullet" and lines[9].text == "- Cut nightly pipeline runtime by 42%."
    assert not [line for line in lines if not line.text.strip()]


def test_approved_facts_cover_contact_dates_figures_jobs_and_skills() -> None:
    content, _before, _blocking = revised("clean_single_column.docx")
    facts = {(fact.kind, fact.value) for fact in approved_facts(content)}

    assert ("name", "Mira Solberg") in facts
    assert ("email", "mira.solberg@example.com") in facts
    assert ("phone", "+49 30 5550142") in facts
    assert ("link", "linkedin.com/in/mira-solberg-example") in facts
    assert ("date", "03/2021") in facts and ("date", "2016") in facts
    assert (
        ("figure", "42%") in facts and ("figure", "1,200") in facts and ("figure", "180") in facts
    )
    assert ("experience", "Senior Data Engineer") in facts
    assert ("experience", "Hafenwerk Logistics AG, Hamburg | 08/2018 - 02/2021") in facts
    assert ("education", "M.Sc. Computer Science") in facts
    assert ("skill", "Apache Airflow") in facts and ("skill", "Terraform") in facts
    assert not [value for kind, value in facts if kind == "figure" and "5550142" in value]


def test_verification_fails_when_a_fact_or_the_order_is_lost() -> None:
    content, before, blocking = revised("clean_single_column.docx")

    # A file that lacks one approved line: the revision says 42%, the file was written
    # from a copy without that bullet.
    damaged = content.model_copy(deep=True)
    damaged.blocks = [block for block in damaged.blocks if "42%" not in block.text]
    report = verify_export(content, "pdf", to_pdf(damaged), before, blocking)
    assert not report.passed and not report.order_matches
    assert report.lines_in_order == report.lines_total - 1
    assert "42%" in report.first_line_out_of_order
    assert ("figure", "42%") in {(fact.kind, fact.value) for fact in report.missing_facts}
    assert report.facts_found < report.facts_total

    # A file with the same lines in another order.
    shuffled = content.model_copy(deep=True)
    shuffled.blocks = list(reversed(shuffled.blocks))
    report = verify_export(content, "docx", to_docx(shuffled), before, blocking)
    assert not report.passed and not report.order_matches and report.missing_facts == []

    # A file with text that is not part of the revision.
    longer = content.model_copy(deep=True)
    longer.blocks.append(longer.blocks[-1].model_copy(update={"text": "Invented certificate"}))
    report = verify_export(content, "docx", to_docx(longer), before, blocking)
    assert not report.passed and report.extra_chars == len("Inventedcertificate")


def test_an_export_without_the_edits_still_keeps_every_fact_but_says_what_remains() -> None:
    # The user rejected everything: the export holds the lines in the stored (mixed) order.
    content, before, blocking = revised("two_column_header_table.pdf", accept=False)

    report = verify_export(content, "pdf", to_pdf(content), before, blocking)

    assert report.order_matches and report.missing_facts == []
    assert report.blocking_after == 0  # one column now, so nothing is interleaved
    remaining = {finding.key.split(":")[0] for finding in report.remaining_findings}
    assert "heading" in remaining  # "Where I've Worked" was not renamed
    delta = {item.key: (item.before, item.after) for item in report.comparison}
    assert delta["nonstandard_headings"] == (1, 1) and delta["column_switches"] == (11, 0)


def test_the_command_line_demo_shows_the_issue_and_the_measured_result(tmp_path, capsys) -> None:
    from app.ats import demo

    assert demo.main([str(FIXTURES / "two_column_header_table.pdf"), "--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out

    assert "[blocks_parsing] The stored text order mixes the columns (page 1, lines 4-7)" in printed
    assert "excerpt:  Skills / Profile / Skill / Level" in printed
    assert "PDF: PASSED; 33 of 33 lines in order; 36 of 36 approved facts found" in printed
    assert "Adjacent lines that come from different columns: 11 -> 0" in printed
    assert "no universal 'ATS score'" in printed
    written = sorted(path.name for path in tmp_path.iterdir())
    assert written == [
        "two_column_header_table.revised.docx",
        "two_column_header_table.revised.pdf",
    ]

    assert demo.main([str(FIXTURES / "scanned_image_only.pdf")]) == 0
    assert "No readable text: nothing to edit or export." in capsys.readouterr().out
    not_a_cv = tmp_path / "notes.txt"
    not_a_cv.write_text("hello")
    assert demo.main([str(not_a_cv)]) == 1
    assert "PDF or Word" in capsys.readouterr().err
