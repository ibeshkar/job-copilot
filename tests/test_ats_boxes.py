# What: tests of where a finding sits on a PDF page (app/ats/boxes.py). The API side (boxes
#       in the stored review, the uploaded PDF for the preview) is in tests/test_ats_api.py.
# Why: a highlight on the page is a claim about the document: it must sit on the excerpt's
#      exact text or not be drawn at all, and the original file must reach its owner only.

import io

import pdfplumber
import pytest

from app.ats.boxes import _pieces, locate, locate_findings
from app.ats.checks import measure, run_checks, section_reports
from app.ats.extract import extract_bytes
from app.ats.schema import CvFinding, CvFindingLocation
from tests.test_ats_api import FIXTURES

TWO_COLUMN = "two_column_header_table.pdf"


def findings_of(name: str) -> dict[str, CvFinding]:
    data = (FIXTURES / name).read_bytes()
    extraction = extract_bytes("pdf", data)
    parser, intended = section_reports(extraction)
    measurements = measure(extraction, parser, intended)
    found = locate_findings(data, run_checks(extraction, parser, intended, measurements))
    return {finding.key: finding for finding in found}


def finding(excerpt: str, page: int | None = 1) -> CvFinding:
    return CvFinding(
        key="test",
        rubric_id="reading_order",
        severity="cosmetic",
        title="Test",
        location=CvFindingLocation(page=page),
        excerpt=excerpt,
        evidence="",
        impact="",
        fix="",
    )


def inside(box: list[float], width: float = 595.3, height: float = 841.9) -> bool:
    x0, y0, x1, y1 = box
    return 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height


def test_header_and_footer_contact_details_are_boxed_in_the_page_margins():
    contact = findings_of(TWO_COLUMN)["header_footer_contact"]
    assert contact.page == 1
    assert len(contact.boxes) == 2  # one line in the header band, one in the footer band
    top, bottom = contact.boxes
    assert all(inside(box) for box in contact.boxes)
    assert top[1] < 60  # the top 7 % of an A4 page
    assert bottom[3] > 841.9 - 60
    assert top[2] - top[0] > 100  # the whole line, not one word


def test_two_column_reading_order_boxes_each_line_on_its_own_and_whole_words_only():
    order = findings_of(TWO_COLUMN)["reading_order"]
    assert order.excerpt == "Skills / Profile / Skill / Level"
    assert order.page == 1
    assert len(order.boxes) == 4
    skills, profile, skill, level = order.boxes
    # "Skills" (left column) and "Profile" (right column) sit on the same line, side by side.
    assert skills[1] == profile[1] and skills[2] < profile[0]
    # "Skill" is the table's header cell, not the first five letters of "Skills".
    assert skill[1] > skills[3]
    assert level[0] > skill[2]


def test_every_box_of_the_fixture_is_on_its_page():
    for found in findings_of(TWO_COLUMN).values():
        if found.boxes:
            assert found.page == 1
            assert all(inside(box) for box in found.boxes)
        else:
            assert found.page is None


def test_an_excerpt_that_is_not_on_the_page_gets_no_box():
    data = (FIXTURES / TWO_COLUMN).read_bytes()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        assert locate(finding("Words that are not in this CV"), pdf).boxes == []
        # One part missing is enough: a partial highlight would point at the wrong place.
        missing_part = locate(finding("Skills / Words that are not in this CV"), pdf)
        assert (missing_part.page, missing_part.boxes) == (None, [])
        # A part of a word is not an exact match.
        assert locate(finding("Skil"), pdf).boxes == []
        assert locate(finding(""), pdf).boxes == []


def test_a_cut_excerpt_matches_its_start_and_the_finding_page_comes_first():
    data = (FIXTURES / TWO_COLUMN).read_bytes()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        cut = locate(finding("mira.solberg@exam…"), pdf)
        assert cut.page == 1 and len(cut.boxes) == 1
    assert _pieces("a / b c… / ") == [("a", False), ("b c", True)]


@pytest.mark.parametrize("name", ["clean_single_column.pdf", "german_headings.pdf"])
def test_clean_samples_still_review_without_errors(name):
    for found in findings_of(name).values():
        assert all(inside(box) for box in found.boxes)


def test_a_line_repeated_in_the_excerpt_is_boxed_once():
    data = (FIXTURES / TWO_COLUMN).read_bytes()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        once = locate(finding("Skills"), pdf)
        twice = locate(finding("Skills / Profile / Skills"), pdf)
    assert len(once.boxes) == 1
    assert len(twice.boxes) == 2 and twice.boxes[0] == once.boxes[0]
