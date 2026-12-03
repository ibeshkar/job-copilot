# What: tests for reading a CV the way a simple parser does (app/ats/extract.py), finding its
#       sections (sections.py), measuring and flagging problems (checks.py) and the rubric.
# Why: every finding the review shows must be a measurement of the uploaded file. These tests
#      pin the numbers for the committed synthetic CVs (data/fixtures/ats/): a clean CV has
#      no blocking finding, a two-column CV shows exactly how its text is mixed, and a scan
#      is reported as having no text instead of crashing.

import io
import zipfile
from pathlib import Path

import pytest
from docx import Document

from app.ats import rubric
from app.ats.checks import expand_title, is_page_number, measure, run_checks, section_reports
from app.ats.extract import (
    MAX_DOCX_ENTRIES,
    MAX_FILE_BYTES,
    extract,
    extract_bytes,
    validate_upload,
)
from app.ats.schema import CORE_SECTIONS, CvFinding, CvMeasurements, Extraction
from app.ats.sections import find_phones, heading_info, is_letter_spaced
from app.utils.errors import DocumentError

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "fixtures" / "ats"


def review(name: str) -> tuple[Extraction, CvMeasurements, dict[str, CvFinding]]:
    """Extraction, measurements and findings (by key) of a committed fixture."""
    extraction = extract(name, (FIXTURES / name).read_bytes())
    parser, intended = section_reports(extraction)
    measurements = measure(extraction, parser, intended)
    findings = run_checks(extraction, parser, intended, measurements)
    return extraction, measurements, {finding.key: finding for finding in findings}


# ---------------------------------------------------------------- clean CVs


@pytest.mark.parametrize("name", ["clean_single_column.pdf", "clean_single_column.docx"])
def test_a_clean_cv_has_all_core_sections_and_no_finding(name: str) -> None:
    extraction, measurements, findings = review(name)
    parser, _intended = section_reports(extraction)

    assert extraction.status == "ok"
    assert set(CORE_SECTIONS) <= set(parser.detected)
    assert parser.missing_core == []
    assert parser.contact.name == "Mira Solberg"
    assert parser.contact.emails == ["mira.solberg@example.com"]
    assert parser.contact.phones == ["+49 30 5550142"]
    assert parser.contact.links == ["linkedin.com/in/mira-solberg-example"]
    assert findings == {}
    assert measurements.columns == 1 and measurements.column_switches == 0
    assert measurements.out_of_order_pairs == 0 and measurements.tables == 0
    # The parser's order and the visual order agree line by line.
    assert [line.index for line in extraction.intended()] == [
        line.index for line in extraction.lines
    ]


def test_section_spans_carry_the_heading_and_their_lines() -> None:
    extraction, _measurements, _findings = review("clean_single_column.pdf")
    parser, _intended = section_reports(extraction)
    by_kind = {span.kind: span for span in parser.sections}

    experience = by_kind["experience"]
    assert experience.heading == "Work Experience" and experience.heading_standard
    assert experience.page == 1 and experience.language == "en"
    texts = [extraction.lines[i].text for i in experience.line_indexes]
    assert texts[1] == "Senior Data Engineer"
    assert any("Hafenwerk Logistics AG" in text for text in texts)
    assert by_kind["skills"].start > by_kind["education"].start


@pytest.mark.parametrize("name", ["german_headings.pdf", "german_headings.docx"])
def test_german_headings_are_recognised(name: str) -> None:
    extraction, _measurements, findings = review(name)
    parser, _intended = section_reports(extraction)

    assert parser.missing_core == []
    headings = {span.kind: (span.heading, span.language) for span in parser.sections}
    assert headings["experience"] == ("Berufserfahrung", "de")
    assert headings["education"] == ("Ausbildung", "de")
    assert headings["skills"] == ("Kenntnisse", "de")
    assert headings["languages"] == ("Sprachen", "de")
    assert parser.contact.name == "Jonas Winterfeld"
    assert not [f for f in findings.values() if f.severity == "blocks_parsing"]


# ---------------------------------------------------------------- the two-column CV


def test_two_column_pdf_shows_how_the_stored_order_mixes_the_columns() -> None:
    extraction, measurements, findings = review("two_column_header_table.pdf")

    # The measurement: 11 of 40 adjacent line pairs jump between the columns; reading each
    # column once needs a single jump.
    assert measurements.columns == 2
    assert (measurements.column_switches, measurements.column_line_pairs) == (11, 40)
    assert measurements.expected_column_switches == 1
    assert measurements.misfiled_lines == 20

    finding = findings["reading_order"]
    assert finding.rubric_id == "reading_order" and finding.kind == "parseability"
    assert finding.severity == "blocks_parsing"
    assert "11 of 40 line pairs" in finding.evidence
    assert finding.measured["column_switches"] == 11
    # Exact place and a short quote: the first lines where the two columns alternate.
    assert finding.location.page == 1
    assert (finding.location.line_start, finding.location.line_end) == (4, 7)
    assert finding.excerpt == "Skills / Profile / Skill / Level"
    assert [extraction.lines[i].column for i in range(4, 8)] == [0, 1, 0, 0]
    assert finding.impact and finding.fix and finding.uncertainty
    assert finding.confidence == "medium"  # columns in a PDF are detected by a heuristic

    # "What survived parsing" differs from what the page shows.
    stored = [line.text for line in extraction.lines]
    shown = [line.text for line in extraction.intended()]
    assert stored != shown and sorted(stored) == sorted(shown)
    assert shown.index("Languages") < shown.index("Profile") < shown.index("Education")
    assert stored.index("Profile") < stored.index("Python")  # the mix-up, as stored


def test_two_column_pdf_flags_header_contact_table_columns_and_heading() -> None:
    extraction, measurements, findings = review("two_column_header_table.pdf")

    contact = findings["header_footer_contact"]
    assert contact.severity == "may_lose_information"
    assert "mira.solberg@example.com" in contact.evidence
    assert "0 of 3 contact details are in the body" in contact.evidence
    assert contact.location.region == "header" and contact.location.page == 1
    assert "mira.solberg@example.com" in contact.excerpt
    assert contact.confidence == "low" and "does not record" in contact.uncertainty
    assert measurements.contact_only_in_header_footer == 3

    table = findings["table:1"]
    assert table.rubric_id == "tables"
    assert table.measured == {"rows": 7, "cols": 2, "lines": 14}
    assert table.excerpt == "Skill / Level / Python / Advanced"
    assert (table.location.line_start, table.location.line_end) == (6, 19)

    columns = findings["columns:page1"]
    assert columns.measured["columns"] == 2 and columns.fix_kind == "export"

    heading = findings["heading:23"]
    assert heading.excerpt == "Where I've Worked" and heading.location.section == "experience"
    assert extraction.lines[23].text == "Where I've Worked"

    assert findings["graphics"].severity == "cosmetic"
    assert {f.rubric_id for f in findings.values()} <= set(rubric.RUBRIC_BY_ID)


def test_two_column_word_file_is_read_from_its_structure() -> None:
    extraction, measurements, findings = review("two_column_header_table.docx")

    assert findings["reading_order"].severity == "blocks_parsing"
    assert findings["reading_order"].confidence == "high"  # a layout table, not a heuristic
    assert (measurements.column_switches, measurements.expected_column_switches) == (7, 1)
    layout = findings["layout_table:1"]
    assert layout.measured["cols"] == 2 and layout.rubric_id == "columns"
    assert findings["table:2"].measured == {"rows": 7, "cols": 2, "lines": 14}

    # Header and footer text is stored outside the main text: a simple parser misses it.
    margin = [line for line in extraction.lines if line.region in ("header", "footer")]
    assert [line.survives_simple_parse for line in margin] == [False, False]
    assert "mira.solberg@example.com" not in extraction.plain_text()
    assert "mira.solberg@example.com" in extraction.full_text()
    contact = findings["header_footer_contact"]
    assert contact.confidence == "high" and "Word page header/footer" in contact.evidence

    boxes = findings["text_boxes"]
    assert boxes.measured == {"text_boxes": 1, "lines": 2}
    assert boxes.excerpt == "Languages / English (C1), German (B2)"
    assert measurements.lines_outside_body_paragraphs == 39
    assert extraction.images == 1


def test_word_newspaper_columns_are_reported_without_claiming_a_mix_up() -> None:
    _extraction, measurements, findings = review("newspaper_columns.docx")

    assert list(findings) == ["section_columns"]
    assert findings["section_columns"].severity == "may_lose_information"
    assert "no mixing was measured" in findings["section_columns"].evidence
    assert measurements.section_columns == 2 and measurements.column_switches == 0


# ---------------------------------------------------------------- scanned PDF


def test_a_scanned_pdf_yields_insufficient_text_and_one_clear_finding() -> None:
    extraction, measurements, findings = review("scanned_image_only.pdf")

    assert extraction.status == "insufficient_text"
    assert extraction.text_chars == 0 and extraction.lines == []
    assert extraction.pages[0].image_only and extraction.pages[0].image_coverage >= 0.5
    assert measurements.image_only_pages == 1
    assert list(findings) == ["image_only"]
    finding = findings["image_only"]
    assert finding.severity == "blocks_parsing" and finding.fix_kind == "manual"
    assert "0 characters on 1 page" in finding.evidence
    assert "Save as PDF" in finding.fix and ".docx" in finding.fix
    assert "OCR" in finding.impact


# ---------------------------------------------------------------- headings and contact


@pytest.mark.parametrize(
    ("text", "kind", "language", "standard"),
    [
        ("Work Experience", "experience", "en", True),
        ("EDUCATION:", "education", "en", True),
        ("Berufserfahrung", "experience", "de", True),
        ("Kenntnisse und Fähigkeiten", "skills", "de", True),
        ("Aus- und Weiterbildung", "education", "de", True),
        ("Sprachkenntnisse", "languages", "de", True),
        ("Where I've Worked", "experience", "en", False),
        ("S K I L L S", "skills", "en", True),
        ("Skills & Tools", "skills", "en", True),
    ],
)
def test_heading_info_knows_english_and_german_names(text, kind, language, standard) -> None:
    info = heading_info(text)
    assert (info.kind, info.language, info.standard) == (kind, language, standard)


@pytest.mark.parametrize(
    "text",
    ["Lebenslauf", "Curriculum Vitae", "- Skills", "Mira Solberg", "Senior Data Engineer", ""],
)
def test_other_lines_are_not_headings(text: str) -> None:
    assert heading_info(text) is None


def test_phone_numbers_are_not_confused_with_dates() -> None:
    assert find_phones("+49 30 5550142 | 03/2021 - Present") == ["+49 30 5550142"]
    assert find_phones("2016 - 2018") == []
    assert find_phones("08/2018 - 02/2021") == []
    assert find_phones("Tel. (030) 555 01 42") == ["(030) 555 01 42"]


def test_small_helpers() -> None:
    assert is_letter_spaced("E X P E R I E N C E") and not is_letter_spaced("A B C")
    assert is_page_number("Seite 1 von 2") and is_page_number("- 2 -")
    assert not is_page_number("2 years of Python")
    assert expand_title("Sr. Account Exec") == ("Senior Account Executive", ["Sr.", "Exec"])
    assert expand_title("Data Engineer") == ("Data Engineer", [])


def _docx(build) -> bytes:
    document = Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_creative_spaced_and_abbreviated_lines_become_findings() -> None:
    def build(doc) -> None:
        doc.add_paragraph("Ada Example")
        doc.add_paragraph("ada@example.com | +49 30 5550100")
        doc.add_paragraph("E X P E R I E N C E")
        doc.add_paragraph("Sr. Account Exec")
        doc.add_paragraph("Example GmbH | 2019 - 2023")
        doc.add_paragraph("- Proﬁcient in oﬃce tools.")
        doc.add_paragraph("Education")
        doc.add_paragraph("B.A. History, Example University | 2015 - 2018")

    extraction = extract_bytes("docx", _docx(build))
    parser, intended = section_reports(extraction)
    measurements = measure(extraction, parser, intended)
    findings = {f.key: f for f in run_checks(extraction, parser, intended, measurements)}

    assert findings["heading:2"].excerpt == "E X P E R I E N C E"
    assert "space between every letter" in findings["heading:2"].evidence
    assert findings["letter_spacing"].measured == {"letter_spaced_lines": 1}
    assert findings["title:3"].measured == {"abbreviations": ["Sr.", "Exec"]}
    assert "Senior Account Executive" in findings["title:3"].fix
    assert findings["ligatures"].measured == {"ligatures": 2}
    missing = findings["missing_sections"]
    assert missing.measured["missing"] == ["skills"] and "'Skills'" in missing.fix
    assert missing.fix_kind == "manual"


# ---------------------------------------------------------------- upload validation


def test_upload_validation_refuses_wrong_type_size_and_content() -> None:
    pdf = (FIXTURES / "clean_single_column.pdf").read_bytes()
    docx = (FIXTURES / "clean_single_column.docx").read_bytes()

    assert validate_upload("cv.PDF", pdf) == "pdf"
    assert validate_upload("cv.docx", docx) == "docx"
    for name, data, expected in [
        ("cv.txt", b"plain text", "PDF or Word"),
        ("cv.exe", pdf, "PDF or Word"),
        ("cv", pdf, "PDF or Word"),
        ("cv.pdf", b"", "empty"),
        ("cv.pdf", docx, "isn't really a PDF"),  # a renamed Word file
        ("cv.docx", pdf, "isn't really a DOCX"),
        ("cv.pdf", b"<html><script>alert(1)</script></html>", "isn't really a PDF"),
        ("cv.pdf", b"%PDF" + b"0" * MAX_FILE_BYTES, "larger than 5 MB"),
    ]:
        with pytest.raises(DocumentError) as caught:
            validate_upload(name, data)
        assert expected in caught.value.user_message


def test_damaged_files_give_a_friendly_error_not_a_crash() -> None:
    for name, data in [
        ("cv.pdf", b"%PDF-1.7 this is not a real pdf"),
        ("cv.docx", b"PK\x03\x04 not a real archive"),
    ]:
        with pytest.raises(DocumentError) as caught:
            extract(name, data)
        assert "couldn't read that file" in caught.value.user_message


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_a_zip_bomb_dressed_as_a_word_file_is_refused_before_unpacking() -> None:
    # 80 MB of zeros compress to a few kilobytes: far below the 5 MB upload limit.
    bomb = _zip({"word/document.xml": b"<w/>", "word/media/big.bin": b"\0" * (80 * 1024 * 1024)})
    assert len(bomb) < MAX_FILE_BYTES
    with pytest.raises(DocumentError) as caught:
        extract("cv.docx", bomb)
    assert "unusually large inside" in caught.value.user_message

    many = _zip({f"word/part{i}.xml": b"x" for i in range(MAX_DOCX_ENTRIES + 1)})
    with pytest.raises(DocumentError) as caught:
        extract("cv.docx", many)
    assert "unusually large inside" in caught.value.user_message


def test_a_zip_that_is_not_a_word_file_is_refused() -> None:
    with pytest.raises(DocumentError) as caught:
        extract("cv.docx", _zip({"evil.sh": b"rm -rf /", "../../etc/passwd": b"x"}))
    assert "isn't a Word document" in caught.value.user_message


def test_xml_entities_in_a_word_file_are_not_expanded() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
        b'<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>&b;&x;</w:t></w:r></w:p></w:body></w:document>"
    )
    extraction = extract("cv.docx", _zip({"word/document.xml": bomb}))
    assert extraction.status == "insufficient_text"
    assert "root:" not in extraction.full_text() and "aaaa" not in extraction.full_text()


def test_a_password_protected_pdf_is_explained() -> None:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(FIXTURES / "clean_single_column.pdf").pages:
        writer.add_page(page)
    writer.encrypt("secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(DocumentError) as caught:
        extract("cv.pdf", buffer.getvalue())
    assert "password-protected" in caught.value.user_message


# ---------------------------------------------------------------- rubric


def test_every_parseability_check_cites_a_vendor_page_with_an_access_date() -> None:
    required = {
        "reading_order", "columns", "tables", "header_footer_contact", "section_headings",
        "image_only", "text_boxes", "file_type",
    }  # fmt: skip
    assert required <= set(rubric.RUBRIC_BY_ID)
    for check in rubric.RUBRIC:
        assert check.measures and check.impact and check.fix
        if check.kind == "tailoring":
            assert check.sources == [] and "No vendor source" in check.note
            continue
        assert check.sources, check.id
        for source in check.sources:
            assert source.url.startswith("https://") and source.statement
            assert source.accessed == "2026-12-01"
            assert rubric.SOURCES[source.source_id].url == source.url
    cited = {source.source_id for check in rubric.RUBRIC for source in check.sources}
    assert cited == set(rubric.SOURCES)
    assert rubric.SOURCES["greenhouse"].url.endswith("200989175-Unsuccessful-resume-parse")


def test_the_review_promises_no_score_and_no_interview() -> None:
    assert "no universal 'ATS score'" in rubric.DISCLAIMER
    assert "does not guarantee an interview" in rubric.DISCLAIMER
    numeric_fields = set(CvMeasurements.model_fields)
    assert not {name for name in numeric_fields if "score" in name}
    assert "score" not in CvFinding.model_fields


def test_committed_fixtures_are_what_the_generator_builds(tmp_path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_fixtures", FIXTURES / "build_fixtures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for built in module.build_all(tmp_path):
        committed = FIXTURES / built.name
        assert committed.is_file(), built.name
        # Same text and layout facts (bytes can differ between library versions).
        ours = extract(built.name, built.read_bytes())
        theirs = extract(built.name, committed.read_bytes())
        assert [line.text for line in ours.lines] == [line.text for line in theirs.lines]
        assert ours.status == theirs.status and len(ours.tables) == len(theirs.tables)
