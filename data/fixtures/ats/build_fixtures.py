# What: builds the synthetic CV files used by the ATS review tests and the offline demo.
# Why: the checks must be tested on files with known problems (two columns read row by row,
#      contact details in the page header, a ruled skills table, a text box, a scanned page)
#      and on files without them. Every person, employer and school here is invented; the
#      e-mail addresses use example.com / example.org and the phone numbers are not assigned.
# Run: uv run python data/fixtures/ats/build_fixtures.py
#      (rewrites the files next to this script; they are committed, tests only read them)
# Used by: tests/test_ats_*.py, docs/ATS.md (offline acceptance demo).

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).resolve().parent
FONT_DIR = HERE.parents[2] / "app" / "assets" / "fonts"
FONT, FONT_BOLD = "LiberationSans", "LiberationSans-Bold"
PAGE_W, PAGE_H = A4


@dataclass(frozen=True)
class Entry:
    """One job or degree: a title line, an organisation line with dates, and bullets."""

    title: str
    organisation: str
    dates: str
    bullets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Cv:
    """A synthetic CV. The headings are data too, so one builder serves English and German."""

    name: str
    email: str
    phone: str
    link: str
    location: str
    summary: str
    jobs: tuple[Entry, ...]
    education: tuple[Entry, ...]
    skills: tuple[tuple[str, str], ...]  # (skill, level)
    languages: tuple[str, ...]
    headings: dict[str, str] = field(
        default_factory=lambda: {
            "summary": "Summary",
            "experience": "Work Experience",
            "education": "Education",
            "skills": "Skills",
            "languages": "Languages",
        }
    )

    @property
    def contact_line(self) -> str:
        return " | ".join((self.email, self.phone, self.link, self.location))


MIRA = Cv(
    name="Mira Solberg",
    email="mira.solberg@example.com",
    phone="+49 30 5550142",
    link="linkedin.com/in/mira-solberg-example",
    location="Berlin, Germany",
    summary=(
        "Data engineer with 6 years of experience building batch and streaming pipelines "
        "for logistics and analytics teams."
    ),
    jobs=(
        Entry(
            "Senior Data Engineer",
            "Nordlicht Analytics GmbH, Berlin",
            "03/2021 - Present",
            (
                "Cut nightly pipeline runtime by 42% by moving 180 Airflow jobs to "
                "incremental loads.",
                "Led a team of 4 engineers that delivered a Kafka event platform.",
            ),
        ),
        Entry(
            "Data Engineer",
            "Hafenwerk Logistics AG, Hamburg",
            "08/2018 - 02/2021",
            (
                "Built dbt models behind 35 dashboards used by 1,200 employees.",
                "Reduced cloud storage cost by 18% through partition pruning.",
            ),
        ),
    ),
    education=(
        Entry("M.Sc. Computer Science", "Lakeshore Institute of Technology", "2016 - 2018"),
        Entry("B.Sc. Information Systems", "Northfield University", "2012 - 2016"),
    ),
    skills=(
        ("Python", "Advanced"),
        ("SQL", "Advanced"),
        ("Apache Airflow", "Advanced"),
        ("Kafka", "Intermediate"),
        ("dbt", "Intermediate"),
        ("Terraform", "Basic"),
    ),
    languages=("English (C1)", "German (B2)"),
)

JONAS = Cv(
    name="Jonas Winterfeld",
    email="jonas.winterfeld@example.org",
    phone="+49 89 5550167",
    link="github.com/jonas-winterfeld-example",
    location="München, Deutschland",
    summary=(
        "Softwareentwickler mit 5 Jahren Erfahrung in der Entwicklung von Webanwendungen "
        "für Versicherungen und den Einzelhandel."
    ),
    jobs=(
        Entry(
            "Softwareentwickler Backend",
            "Alpenblick Versicherung AG, München",
            "04/2022 - heute",
            (
                "Antwortzeit der Tarif-API um 35% gesenkt durch Caching mit Redis.",
                "Migration von 12 Diensten auf Kubernetes betreut.",
            ),
        ),
        Entry(
            "Junior Softwareentwickler",
            "Marktplatz Süd GmbH, Augsburg",
            "09/2019 - 03/2022",
            ("Bestellsystem mit Java und Spring Boot für 240 Filialen weiterentwickelt.",),
        ),
    ),
    education=(Entry("B.Sc. Informatik", "Hochschule Isartal", "2015 - 2019"),),
    skills=(
        ("Java", "sehr gut"),
        ("Spring Boot", "sehr gut"),
        ("PostgreSQL", "gut"),
        ("Kubernetes", "gut"),
        ("Redis", "Grundkenntnisse"),
    ),
    languages=("Deutsch (Muttersprache)", "Englisch (C1)"),
    headings={
        "summary": "Profil",
        "experience": "Berufserfahrung",
        "education": "Ausbildung",
        "skills": "Kenntnisse",
        "languages": "Sprachen",
    },
)


# ---------------------------------------------------------------- PDF helpers


def _register_fonts() -> None:
    pdfmetrics.registerFont(TTFont(FONT, str(FONT_DIR / "LiberationSans-Regular.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_DIR / "LiberationSans-Bold.ttf")))


def _style(name: str, size: float, bold: bool = False, before: float = 0) -> ParagraphStyle:
    return ParagraphStyle(
        name,
        fontName=FONT_BOLD if bold else FONT,
        fontSize=size,
        leading=size * 1.3,
        spaceBefore=before,
    )


NAME = _style("name", 20, bold=True)
HEADING = _style("heading", 12, bold=True, before=10)
BODY = _style("body", 10)
BOLD = _style("bold", 10, bold=True, before=4)


def _p(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(text), style)


def _entry_flowables(entry: Entry) -> list:
    lines = [_p(entry.title, BOLD), _p(f"{entry.organisation} | {entry.dates}")]
    return lines + [_p(f"- {bullet}") for bullet in entry.bullets]


def _pdf(path: Path, story: list, top_cm: float, side_cm: float, title: str, first=None) -> None:
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=side_cm * cm,
        rightMargin=side_cm * cm,
        topMargin=top_cm * cm,
        bottomMargin=2 * cm,
        title=title,
        author="Synthetic fixture",
        initialFontName=FONT,
        invariant=1,  # no timestamps: rebuilding gives the same bytes
    )
    if first is None:
        doc.build(story)
    else:
        doc.build(story, onFirstPage=first, onLaterPages=first)


# ---------------------------------------------------------------- single column (clean)


def single_column_pdf(cv: Cv, path: Path) -> None:
    """One column, standard headings, contact details in the body, no tables or images."""
    story: list = [_p(cv.name, NAME), Spacer(1, 4), _p(cv.contact_line)]
    story += [_p(cv.headings["summary"], HEADING), _p(cv.summary)]
    story.append(_p(cv.headings["experience"], HEADING))
    for job in cv.jobs:
        story += _entry_flowables(job)
    story.append(_p(cv.headings["education"], HEADING))
    for degree in cv.education:
        story += _entry_flowables(degree)
    story.append(_p(cv.headings["skills"], HEADING))
    story.append(_p(", ".join(skill for skill, _level in cv.skills)))
    story.append(_p(cv.headings["languages"], HEADING))
    story.append(_p(", ".join(cv.languages)))
    _pdf(path, story, top_cm=2.3, side_cm=2.3, title=f"CV {cv.name}")


def _docx_base(cv: Cv):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(2.3))
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10)
    doc.core_properties.title = f"CV {cv.name}"
    doc.core_properties.author = "Synthetic fixture"
    return doc


def _docx_entry(container, entry: Entry) -> None:
    container.add_paragraph().add_run(entry.title).bold = True
    container.add_paragraph(f"{entry.organisation} | {entry.dates}")
    for bullet in entry.bullets:
        container.add_paragraph(f"- {bullet}")


def single_column_docx(cv: Cv, path: Path) -> None:
    doc = _docx_base(cv)
    doc.add_heading(cv.name, level=0)
    doc.add_paragraph(cv.contact_line)
    doc.add_heading(cv.headings["summary"], level=1)
    doc.add_paragraph(cv.summary)
    doc.add_heading(cv.headings["experience"], level=1)
    for job in cv.jobs:
        _docx_entry(doc, job)
    doc.add_heading(cv.headings["education"], level=1)
    for degree in cv.education:
        _docx_entry(doc, degree)
    doc.add_heading(cv.headings["skills"], level=1)
    doc.add_paragraph(", ".join(skill for skill, _level in cv.skills))
    doc.add_heading(cv.headings["languages"], level=1)
    doc.add_paragraph(", ".join(cv.languages))
    _save_docx(doc, path)


# ---------------------------------------------------------------- two columns (problematic)

# A decorative heading that parsers do not recognise as "work experience".
CREATIVE_EXPERIENCE_HEADING = "Where I've Worked"


def _avatar_png() -> bytes:
    """A small grey circle standing in for a profile photo (a graphic in the CV)."""
    image = Image.new("RGB", (120, 120), "white")
    ImageDraw.Draw(image).ellipse((6, 6, 114, 114), fill=(150, 160, 175))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def two_column_pdf(cv: Cv, path: Path) -> None:
    """A sidebar layout built as a borderless table, the way many CV templates are made.

    The file's text is stored row by row (left cell, right cell, next row …), so a reader
    that follows the stored order mixes the sidebar into the main column. The contact
    details sit in the top margin (page header area) and the skills are a ruled table.
    """
    skills = Table(
        [[_p("Skill", BOLD), _p("Level", BOLD)]] + [[_p(s), _p(lvl)] for s, lvl in cv.skills],
        colWidths=[2.9 * cm, 2.3 * cm],
    )
    skills.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    job_one, job_two = cv.jobs
    rows = [
        [_p(cv.headings["skills"], HEADING), _p("Profile", HEADING)],
        [skills, _p(cv.summary)],
        [_p(cv.headings["languages"], HEADING), _p(CREATIVE_EXPERIENCE_HEADING, HEADING)],
        [[_p(language) for language in cv.languages], _entry_flowables(job_one)],
        [_p("Tools", HEADING), _entry_flowables(job_two)],
        [[_p("Docker"), _p("Spark"), _p("AWS")], _p(cv.headings["education"], HEADING)],
        ["", [flow for degree in cv.education for flow in _entry_flowables(degree)]],
    ]
    layout = Table(rows, colWidths=[5.9 * cm, 12.1 * cm])
    layout.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (0, -1), 16),
                ("RIGHTPADDING", (1, 0), (1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    avatar = ImageReader(io.BytesIO(_avatar_png()))

    def page_header(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setFont(FONT, 9)
        canvas.drawString(1.5 * cm, PAGE_H - 1.2 * cm, f"{cv.email} | {cv.phone}")
        canvas.drawRightString(PAGE_W - 1.5 * cm, PAGE_H - 1.2 * cm, cv.location)
        canvas.drawString(1.5 * cm, 1.0 * cm, cv.link)
        canvas.drawImage(avatar, PAGE_W - 3.6 * cm, PAGE_H - 4.1 * cm, 2.0 * cm, 2.0 * cm)
        canvas.restoreState()

    story = [_p(cv.name, NAME), Spacer(1, 10), layout]
    _pdf(path, story, top_cm=2.6, side_cm=1.5, title=f"CV {cv.name}", first=page_header)


_TEXT_BOX = """
<w:r {ns} xmlns:v="urn:schemas-microsoft-com:vml">
  <w:pict>
    <v:shape type="#_x0000_t202" style="position:absolute;margin-left:300pt;margin-top:4pt;width:170pt;height:42pt">
      <v:textbox>
        <w:txbxContent>
          {paragraphs}
        </w:txbxContent>
      </v:textbox>
    </v:shape>
  </w:pict>
</w:r>
"""  # noqa: E501 - one XML attribute, kept on one line


def _text_box_run(lines: tuple[str, ...]):
    paragraphs = "".join(f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in lines)
    return parse_xml(_TEXT_BOX.format(ns=nsdecls("w"), paragraphs=paragraphs))


def two_column_docx(cv: Cv, path: Path) -> None:
    """The same sidebar CV as a Word file: a two-column layout table read row by row,
    contact details in the page header, link in the footer, a ruled skills table inside
    the sidebar, the languages in a floating text box and a picture."""
    doc = _docx_base(cv)
    section = doc.sections[0]
    section.header.paragraphs[0].text = f"{cv.email} | {cv.phone} | {cv.location}"
    section.footer.paragraphs[0].text = cv.link

    doc.add_heading(cv.name, level=0)
    box_anchor = doc.add_paragraph()
    box_anchor._p.append(_text_box_run((cv.headings["languages"], ", ".join(cv.languages))))
    doc.add_picture(io.BytesIO(_avatar_png()), width=Cm(2.0))

    job_one, job_two = cv.jobs
    layout = doc.add_table(rows=5, cols=2)
    left, right = layout.columns[0].cells, layout.columns[1].cells

    def heading(cell, text: str) -> None:
        cell.paragraphs[0].add_run(text).bold = True

    heading(left[0], cv.headings["skills"])
    heading(right[0], "Profile")
    skills = left[1].add_table(rows=len(cv.skills) + 1, cols=2)
    skills.style = "Table Grid"
    skills.cell(0, 0).text, skills.cell(0, 1).text = "Skill", "Level"
    for row, (skill, level) in enumerate(cv.skills, start=1):
        skills.cell(row, 0).text, skills.cell(row, 1).text = skill, level
    right[1].paragraphs[0].text = cv.summary
    heading(left[2], "Tools")
    heading(right[2], CREATIVE_EXPERIENCE_HEADING)
    left[3].paragraphs[0].text = "Docker"
    left[3].add_paragraph("Spark")
    left[3].add_paragraph("AWS")
    _docx_entry(right[3], job_one)
    _docx_entry(right[3], job_two)
    heading(right[4], cv.headings["education"])
    for degree in cv.education:
        _docx_entry(right[4], degree)
    _save_docx(doc, path)


def multi_column_section_docx(cv: Cv, path: Path) -> None:
    """A Word file whose section is set to two newspaper columns (`w:cols w:num="2"`)."""
    doc = _docx_base(cv)
    doc.add_heading(cv.name, level=0)
    doc.add_paragraph(cv.contact_line)
    doc.add_heading(cv.headings["experience"], level=1)
    for job in cv.jobs:
        _docx_entry(doc, job)
    doc.add_heading(cv.headings["education"], level=1)
    for degree in cv.education:
        _docx_entry(doc, degree)
    doc.add_heading(cv.headings["skills"], level=1)
    doc.add_paragraph(", ".join(skill for skill, _level in cv.skills))
    cols = doc.sections[0]._sectPr.find(qn("w:cols"))
    if cols is None:
        cols = parse_xml(f"<w:cols {nsdecls('w')}/>")
        doc.sections[0]._sectPr.append(cols)
    cols.set(qn("w:num"), "2")
    cols.set(qn("w:space"), "708")
    _save_docx(doc, path)


# ---------------------------------------------------------------- scanned (image only)


def scanned_pdf(cv: Cv, path: Path) -> None:
    """A page that is only a picture of text, like a scan or "print to image" export."""
    width, height = 1240, 1754  # A4 at 150 dpi
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    big = ImageFont.truetype(str(FONT_DIR / "LiberationSans-Bold.ttf"), 44)
    normal = ImageFont.truetype(str(FONT_DIR / "LiberationSans-Regular.ttf"), 24)
    y = 120
    draw.text((110, y), cv.name, font=big, fill=0)
    y += 80
    lines = [cv.contact_line, "", cv.headings["experience"]]
    for job in cv.jobs:
        lines += [job.title, f"{job.organisation} | {job.dates}", *job.bullets, ""]
    lines += [cv.headings["education"]] + [f"{d.title}, {d.organisation}" for d in cv.education]
    lines += ["", cv.headings["skills"], ", ".join(skill for skill, _ in cv.skills)]
    for line in lines:
        draw.text((110, y), line[:95], font=normal, fill=0)
        y += 36
    image = image.convert("1")  # black and white, like a fax-quality scan; keeps the file small
    canvas = pdf_canvas.Canvas(str(path), pagesize=A4, invariant=1)
    canvas.setTitle("Scanned CV (synthetic)")
    canvas.drawImage(ImageReader(image), 0, 0, PAGE_W, PAGE_H)
    canvas.showPage()
    canvas.save()


# ---------------------------------------------------------------- saving


def _save_docx(doc, path: Path) -> None:
    """Save with fixed zip timestamps, so rebuilding the fixtures gives the same bytes."""
    buffer = io.BytesIO()
    doc.save(buffer)
    with (
        zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as source,
        zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            fixed = zipfile.ZipInfo(item.filename, date_time=(2026, 1, 1, 0, 0, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(fixed, source.read(item.filename))


def build_all(folder: Path = HERE) -> list[Path]:
    """Write every fixture into `folder` and return the paths."""
    _register_fonts()
    builders = {
        "clean_single_column.pdf": lambda p: single_column_pdf(MIRA, p),
        "clean_single_column.docx": lambda p: single_column_docx(MIRA, p),
        "two_column_header_table.pdf": lambda p: two_column_pdf(MIRA, p),
        "two_column_header_table.docx": lambda p: two_column_docx(MIRA, p),
        "newspaper_columns.docx": lambda p: multi_column_section_docx(MIRA, p),
        "scanned_image_only.pdf": lambda p: scanned_pdf(MIRA, p),
        "german_headings.pdf": lambda p: single_column_pdf(JONAS, p),
        "german_headings.docx": lambda p: single_column_docx(JONAS, p),
    }
    paths = []
    for name, build in builders.items():
        build(folder / name)
        paths.append(folder / name)
    return paths


if __name__ == "__main__":
    for built in build_all():
        print(f"{built.name}: {built.stat().st_size} bytes")
