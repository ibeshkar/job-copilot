# What: writes an approved CV revision as a single-column Word file and a text-based PDF.
# Why: the export is the fix for most layout findings: one column, real text in a standard
#      embedded font, plain section headings, contact details in the body, and no tables,
#      text boxes, pictures or header/footer content. Both files are written from the same
#      list of lines (`export_lines`), which is also what the verification compares the
#      re-extracted files with (app/ats/verify.py).
# Used by: app/ats/service.py, app/ats/verify.py, tests/test_ats_*.py.
#
# The same revision always gives the same bytes (fixed timestamps), so a stored checksum
# identifies exactly the file that was verified.

import io
import zipfile
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from xml.sax.saxutils import escape

from docx import Document
from docx.shared import Cm, Pt, RGBColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.ats.schema import BlockKind, CvRevisionContent, FileType
from app.ats.sections import is_bullet, strip_bullet
from app.config import PROJECT_ROOT

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIME: dict[FileType, str] = {"pdf": PDF_MIME, "docx": DOCX_MIME}

FONT_DIR = PROJECT_ROOT / "app" / "assets" / "fonts"
PDF_FONT, PDF_FONT_BOLD = "LiberationSans", "LiberationSans-Bold"
DOCX_FONT = "Arial"  # same letter widths as Liberation Sans
# Wider than the 7.2% margin band in which a PDF reader looks for page headers and footers
# (app/ats/extract.py), so no line of the export can be mistaken for one.
MARGIN_CM = 2.5
BODY_PT, HEADING_PT, NAME_PT = 10.5, 12.0, 18.0
BULLET_MARK = "- "
_FIXED_TIME = datetime(2026, 1, 1)  # noqa: DTZ001 - a constant stamp, not a real time


@dataclass(frozen=True)
class ExportLine:
    """One paragraph of the exported file."""

    kind: BlockKind
    text: str


def export_lines(content: CvRevisionContent) -> list[ExportLine]:
    """The paragraphs of the export, top to bottom: the revision's blocks in their order.

    Empty blocks are left out and every list marker is written as "- " (plain text that
    every parser returns).
    """
    lines = []
    for block in content.blocks:
        text = " ".join(block.text.split())
        if not text:
            continue
        if block.kind == "bullet" or is_bullet(text):
            lines.append(ExportLine("bullet", BULLET_MARK + strip_bullet(text)))
        else:
            lines.append(ExportLine(block.kind, text))
    return lines


def export_title(content: CvRevisionContent) -> str:
    return f"CV {content.contact.name}" if content.contact.name else "CV"


# ---------------------------------------------------------------- Word


def _style_run(run, size: float, bold: bool) -> None:
    run.font.name = DOCX_FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)


def _fixed_zip(data: bytes) -> bytes:
    """Rewrite the .docx archive with constant timestamps (same input → same bytes)."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            fixed = zipfile.ZipInfo(item.filename, date_time=(2026, 1, 1, 0, 0, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(fixed, source.read(item.filename))
    return out.getvalue()


def to_docx(content: CvRevisionContent) -> bytes:
    """The revision as a single-column Word file: body paragraphs only."""
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(MARGIN_CM))
    doc.styles["Normal"].font.name = DOCX_FONT
    doc.styles["Normal"].font.size = Pt(BODY_PT)
    properties = doc.core_properties
    properties.title = export_title(content)
    properties.author = content.contact.name or ""
    properties.created = properties.modified = _FIXED_TIME
    for line in export_lines(content):
        if line.kind == "heading":
            paragraph = doc.add_heading(level=1)
            _style_run(paragraph.add_run(line.text), HEADING_PT, bold=True)
            paragraph.paragraph_format.space_before = Pt(10)
        elif line.kind == "name":
            paragraph = doc.add_paragraph()
            _style_run(paragraph.add_run(line.text), NAME_PT, bold=True)
        else:
            paragraph = doc.add_paragraph()
            _style_run(paragraph.add_run(line.text), BODY_PT, bold=False)
            if line.kind == "bullet":
                paragraph.paragraph_format.left_indent = Cm(0.4)
        paragraph.paragraph_format.space_after = Pt(2)
    buffer = io.BytesIO()
    doc.save(buffer)
    return _fixed_zip(buffer.getvalue())


# ---------------------------------------------------------------- PDF


@lru_cache
def _register_fonts() -> None:
    pdfmetrics.registerFont(TTFont(PDF_FONT, str(FONT_DIR / "LiberationSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(PDF_FONT_BOLD, str(FONT_DIR / "LiberationSans-Bold.ttf")))


def _pdf_style(kind: BlockKind) -> ParagraphStyle:
    size = {"name": NAME_PT, "heading": HEADING_PT}.get(kind, BODY_PT)
    return ParagraphStyle(
        kind,
        fontName=PDF_FONT_BOLD if kind in ("name", "heading") else PDF_FONT,
        fontSize=size,
        leading=size * 1.3,
        spaceBefore={"heading": 10.0, "contact": 3.0}.get(kind, 2.0),
        leftIndent=11.0 if kind == "bullet" else 0.0,
    )


def to_pdf(content: CvRevisionContent) -> bytes:
    """The revision as a text-based PDF: one column of real text in an embedded font."""
    _register_fonts()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN_CM * cm,
        rightMargin=MARGIN_CM * cm,
        topMargin=MARGIN_CM * cm,
        bottomMargin=MARGIN_CM * cm,
        title=export_title(content),
        author=content.contact.name or "",
        initialFontName=PDF_FONT,
        invariant=1,  # no timestamps
    )
    styles = {kind: _pdf_style(kind) for kind in ("name", "contact", "heading", "text", "bullet")}
    doc.build([Paragraph(escape(line.text), styles[line.kind]) for line in export_lines(content)])
    return buffer.getvalue()


def render(content: CvRevisionContent, file_type: FileType) -> bytes:
    return to_pdf(content) if file_type == "pdf" else to_docx(content)
