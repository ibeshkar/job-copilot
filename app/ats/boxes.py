# What: where a finding's excerpt sits on a PDF page — the page number and one rectangle per
#       line of matched text — so CV Studio can highlight it on the page preview.
# Why: a finding names lines in the parser's reading order; the preview shows the page as it
#      looks. The rectangles come from pdfplumber's character positions, and only when every
#      part of the excerpt is found exactly (whole words; runs of spaces may differ). A guess
#      would highlight the wrong place, so anything less leaves the finding without boxes.
# Used by: app/ats/service.py (create_review, for PDF files, when the review runs).
#
# Coordinates are PDF points with the origin at the top-left corner of the page (pdfplumber's
# `x0`, `top`, `x1`, `bottom`), the way a page is drawn on screen: [x0, y0, x1, y1].

import io
import logging
import re
from collections.abc import Sequence

import pdfplumber

from app.ats.schema import CvFinding

logger = logging.getLogger(__name__)

# How checks join several lines into one excerpt (app/ats/checks.py, `_excerpt`).
EXCERPT_JOIN = " / "
ELLIPSIS = "…"
# Characters of one match whose tops differ by less than this are on the same line.
LINE_TOLERANCE_PT = 2.0
MAX_BOXES = 40

Box = list[float]


def _pieces(excerpt: str) -> list[tuple[str, bool]]:
    """The excerpt's parts as (text, is_prefix). A part cut with "…" is matched as a prefix."""
    parts = [part.strip() for part in excerpt.split(EXCERPT_JOIN)]
    out: list[tuple[str, bool]] = []
    for part in parts:
        if not part:
            continue
        if part.endswith(ELLIPSIS):
            part = part[: -len(ELLIPSIS)].rstrip()
            if part:
                out.append((part, True))
        else:
            out.append((part, False))
    return out


def _pattern(text: str, prefix: bool) -> str:
    """Whole words of `text`, any run of spaces between them; a prefix may end mid-word."""
    words = [re.escape(word) for word in text.split()]
    body = r"\s+".join(words)
    end = "" if prefix else r"(?!\S)"
    return r"(?<!\S)" + body + end


def _line_boxes(chars: Sequence[dict]) -> list[Box]:
    """One rectangle per line of the matched characters."""
    lines: list[list[dict]] = []
    for char in sorted(chars, key=lambda c: (float(c["top"]), float(c["x0"]))):
        if not str(char.get("text", "")).strip():
            continue
        if lines and abs(float(lines[-1][0]["top"]) - float(char["top"])) < LINE_TOLERANCE_PT:
            lines[-1].append(char)
        else:
            lines.append([char])
    return [
        [
            round(min(float(c["x0"]) for c in line), 1),
            round(min(float(c["top"]) for c in line), 1),
            round(max(float(c["x1"]) for c in line), 1),
            round(max(float(c["bottom"]) for c in line), 1),
        ]
        for line in lines
    ]


def _find_on_page(page, pieces: list[tuple[str, bool]]) -> list[Box] | None:
    """Boxes for every piece on this page, or None when one of them is not on it."""
    boxes: list[Box] = []
    for text, prefix in pieces:
        matches = page.search(_pattern(text, prefix), regex=True, case=True, return_chars=True)
        if not matches:
            return None
        boxes += [box for box in _line_boxes(matches[0]["chars"]) if box not in boxes]
    return boxes


def locate(finding: CvFinding, pdf) -> CvFinding:
    """`finding` with `page` and `boxes` set when its excerpt is found exactly on one page.

    The finding's own page is tried first, then the others in order.
    """
    pieces = _pieces(finding.excerpt)
    if not pieces:
        return finding
    numbers = list(range(1, len(pdf.pages) + 1))
    if finding.location.page in numbers:
        numbers.remove(finding.location.page)
        numbers.insert(0, finding.location.page)
    for number in numbers:
        boxes = _find_on_page(pdf.pages[number - 1], pieces)
        if boxes:
            return finding.model_copy(update={"page": number, "boxes": boxes[:MAX_BOXES]})
    return finding


def locate_findings(data: bytes, findings: list[CvFinding]) -> list[CvFinding]:
    """Every finding of a PDF with its boxes where they can be found; the others unchanged.

    A file pdfplumber cannot reopen leaves every finding without boxes (the review itself has
    already been computed from the same bytes, so this does not happen in practice).
    """
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return [locate(finding, pdf) for finding in findings]
    except Exception:  # noqa: BLE001 (highlights are optional; the review must not fail)
        logger.warning("Could not locate finding excerpts in a PDF", exc_info=True)
        return findings
