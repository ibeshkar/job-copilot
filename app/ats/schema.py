# What: the data shapes of an ATS CV review: extracted lines, layout facts, sections,
#       measurements, findings, the structured CV (blocks) and edits to it.
# Why: extraction, checks, suggestions, export and verification all pass the same objects
#      around, and the API returns them unchanged, so the web screen shows exactly what was
#      measured. They are plain Pydantic models: stored as JSON, no database code here.
# Used by: every module in app/ats/, app/api/routers/ats.py.

from typing import Any, Literal

from pydantic import BaseModel, Field

FileType = Literal["pdf", "docx"]
Region = Literal["body", "header", "footer", "table", "textbox"]
Severity = Literal["blocks_parsing", "may_lose_information", "cosmetic"]
CheckKind = Literal["parseability", "tailoring"]
Confidence = Literal["high", "medium", "low"]
# How a finding gets fixed: by accepting a suggested edit, automatically by the single-column
# export (pictures, fonts and columns are not carried over), or only by the user (new file).
FixKind = Literal["suggestion", "export", "manual"]
BlockKind = Literal["name", "contact", "heading", "text", "bullet"]
SectionKind = Literal[
    "contact", "summary", "experience", "education", "skills", "languages", "certifications",
    "projects", "other",
]  # fmt: skip
CORE_SECTIONS: tuple[SectionKind, ...] = ("contact", "experience", "education", "skills")


# ---------------------------------------------------------------- extraction


class CvLine(BaseModel):
    """One line of text as a simple parser reads the file, plus where it sits on the page."""

    index: int  # position in the parser's reading order (0-based, whole document)
    text: str
    page: int | None = None  # 1-based; None for Word files (they have no fixed pages)
    region: Region = "body"
    # 0 = leftmost visual column; None = spans the page, or the position is unknown.
    column: int | None = None
    # Position in the visually intended (column-aware) order; equals `index` when they agree.
    intended_index: int = 0
    mixed_columns: bool = False  # this one line joins text from two columns
    # True if a plain-text reader returns this line (pypdf for PDF; body paragraphs for Word).
    survives_simple_parse: bool = True
    located: bool = True  # False: no page position could be matched to this line (PDF)
    x0: float | None = None
    x1: float | None = None
    top: float | None = None
    bottom: float | None = None
    font_size: float | None = None
    bold: bool = False
    heading_style: bool = False  # Word "Heading"/"Title" paragraph style
    table_id: int | None = None
    table_row: int | None = None
    table_col: int | None = None


class CvTableInfo(BaseModel):
    """A table found in the file. `layout` means it arranges whole sections side by side."""

    id: int
    page: int | None = None
    rows: int
    cols: int
    layout: bool = False
    line_indexes: list[int] = Field(default_factory=list)


class CvPageInfo(BaseModel):
    number: int
    width: float
    height: float
    text_chars: int  # non-space characters a plain-text reader returns
    columns: int = 1
    gutters: list[float] = Field(default_factory=list)  # x positions between columns
    images: int = 0
    image_coverage: float = 0.0  # share of the page area covered by pictures (0..1)
    image_only: bool = False


class FontIssues(BaseModel):
    """Characters that may not survive text extraction."""

    cid_glyphs: int = 0  # "(cid:12)" placeholders: the font has no Unicode mapping
    replacement_chars: int = 0  # U+FFFD and private-use characters
    ligatures: int = 0  # single glyphs like "ﬁ" that break word matching
    letter_spaced_lines: int = 0  # "E X P E R I E N C E"
    small_text_chars: int = 0  # characters smaller than 6 pt
    fonts_without_unicode_map: int = 0
    fonts_total: int = 0
    examples: list[str] = Field(default_factory=list)


class Extraction(BaseModel):
    """Everything read from one uploaded file."""

    file_type: FileType
    size_bytes: int
    status: Literal["ok", "insufficient_text"] = "ok"
    page_count: int | None = None
    lines: list[CvLine] = Field(default_factory=list)
    pages: list[CvPageInfo] = Field(default_factory=list)
    tables: list[CvTableInfo] = Field(default_factory=list)
    text_chars: int = 0
    images: int = 0
    text_boxes: int = 0
    section_columns: int = 1  # Word: the largest `w:cols` setting of any section
    fonts: FontIssues = Field(default_factory=FontIssues)
    unlocated_lines: int = 0

    def plain_text(self) -> str:
        """What a simple parser returns, in its reading order."""
        return "\n".join(line.text for line in self.lines if line.survives_simple_parse)

    def full_text(self) -> str:
        """Every piece of text found in the file, wherever it sits."""
        return "\n".join(line.text for line in self.lines)

    def intended(self) -> list[CvLine]:
        """The lines in the visually intended order."""
        return sorted(self.lines, key=lambda line: line.intended_index)


# ---------------------------------------------------------------- sections


class CvContact(BaseModel):
    name: str | None = None
    emails: list[str] = Field(default_factory=list)
    phones: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    location: str | None = None


class CvContactItem(BaseModel):
    """One contact detail and every place it was found."""

    kind: Literal["email", "phone", "link"]
    value: str
    line_indexes: list[int]
    regions: list[Region]
    only_in_header_footer: bool = False


class CvSectionSpan(BaseModel):
    """A section and the lines it covers (positions in the order that was analysed)."""

    kind: SectionKind
    heading: str | None = None  # the heading text found; None for the lines before any heading
    heading_standard: bool = True
    language: Literal["en", "de"] | None = None
    start: int  # position of the heading (or first line) in the analysed order
    end: int  # position of the last line, inclusive
    line_indexes: list[int] = Field(default_factory=list)  # `CvLine.index` of each covered line
    page: int | None = None


class CvHeadingCandidate(BaseModel):
    """A line that looks like a heading but is not a recognised section name."""

    line_index: int
    text: str
    page: int | None = None


class CvSectionReport(BaseModel):
    order: Literal["parser", "intended"]
    sections: list[CvSectionSpan] = Field(default_factory=list)
    contact: CvContact = Field(default_factory=CvContact)
    contact_items: list[CvContactItem] = Field(default_factory=list)
    detected: list[SectionKind] = Field(default_factory=list)
    missing_core: list[SectionKind] = Field(default_factory=list)
    nonstandard_headings: list[CvSectionSpan] = Field(default_factory=list)
    unrecognised_headings: list[CvHeadingCandidate] = Field(default_factory=list)

    def section_of(self) -> dict[int, SectionKind]:
        """`CvLine.index` → the section that line falls under."""
        return {i: span.kind for span in self.sections for i in span.line_indexes}


# ---------------------------------------------------------------- measurements and findings


class CvMeasurements(BaseModel):
    """The numbers every check is based on. Computed the same way for the uploaded file and
    for each exported file, so "before" and "after" can be compared directly."""

    text_chars: int = 0
    lines: int = 0
    columns: int = 1  # the most visual columns on any page (Word: layout-table columns)
    column_line_pairs: int = 0  # adjacent lines that both sit in a column
    column_switches: int = 0  # … of which the two lines are in different columns
    expected_column_switches: int = 0  # switches when each column is read once, top to bottom
    mixed_column_lines: int = 0  # single lines joining text from two columns
    order_pairs: int = 0  # adjacent line pairs in parser order
    out_of_order_pairs: int = 0  # … whose second line does not follow visually
    misfiled_lines: int = 0  # lines read under a different section heading than laid out
    tables: int = 0
    table_lines: int = 0
    text_boxes: int = 0
    text_box_lines: int = 0
    header_footer_lines: int = 0
    contact_items: int = 0
    contact_only_in_header_footer: int = 0
    lines_not_in_main_text: int = 0  # Word: header/footer text, stored outside the main text
    # Word: lines in tables, text boxes, headers and footers; a reader that only returns body
    # paragraphs (python-docx `Document.paragraphs`) gets none of them.
    lines_outside_body_paragraphs: int = 0
    images: int = 0
    image_only_pages: int = 0
    section_columns: int = 1
    core_sections_detected: list[SectionKind] = Field(default_factory=list)
    core_sections_missing: list[SectionKind] = Field(default_factory=list)
    nonstandard_headings: int = 0
    unrecognised_headings: int = 0
    encoding_issues: int = 0  # cid glyphs + replacement characters + ligatures
    letter_spaced_lines: int = 0
    small_text_chars: int = 0
    unlocated_lines: int = 0


class CvFindingLocation(BaseModel):
    """Where a finding is: page and line positions in the parser's reading order."""

    page: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    region: Region | None = None
    section: SectionKind | None = None


class CvFinding(BaseModel):
    """One measured problem, tied to a rubric check and to a place in the document."""

    key: str  # stable within one document, e.g. "reading_order" or "table:1"
    rubric_id: str
    kind: CheckKind = "parseability"
    severity: Severity
    title: str
    location: CvFindingLocation = Field(default_factory=CvFindingLocation)
    excerpt: str = ""  # a short quote from the document
    evidence: str  # the measured observation, in words
    measured: dict[str, Any] = Field(default_factory=dict)  # the numbers behind it
    impact: str
    fix: str
    fix_kind: FixKind = "suggestion"
    confidence: Confidence = "medium"
    uncertainty: str = ""  # what this check cannot know
    # PDF only: the page and one [x0, y0, x1, y1] rectangle per line of the excerpt, in PDF
    # points from the page's top-left corner, when the excerpt was found there exactly
    # (app/ats/boxes.py). Empty for Word files, for excerpts not found and for reviews made
    # before this was added.
    page: int | None = None
    boxes: list[list[float]] = Field(default_factory=list)


# ---------------------------------------------------------------- structured CV


class CvBlock(BaseModel):
    """One paragraph of the CV. Ids stay the same across revisions."""

    id: str
    kind: BlockKind = "text"
    text: str
    section: SectionKind | None = None
    region: Region = "body"  # where the text sat in the uploaded file
    line_indexes: list[int] = Field(default_factory=list)  # source lines of the upload
    table_id: int | None = None
    table_row: int | None = None
    intended_rank: int = 0  # position in the visually intended order of the upload


class CvBlockSection(BaseModel):
    kind: SectionKind
    heading: str | None = None
    block_ids: list[str] = Field(default_factory=list)


class CvRevisionContent(BaseModel):
    """A CV as ordered blocks. `sections` and `contact` are derived from the blocks."""

    blocks: list[CvBlock] = Field(default_factory=list)
    sections: list[CvBlockSection] = Field(default_factory=list)
    contact: CvContact = Field(default_factory=CvContact)

    def text(self) -> str:
        return "\n".join(block.text for block in self.blocks)


class NewBlock(BaseModel):
    id: str
    kind: BlockKind = "text"
    text: str


class Op(BaseModel):
    """One primitive edit. A suggestion is a list of these.

    reorder: put all blocks in `order` (ids not listed keep their relative order at the end).
    replace: remove `remove` and put `insert` where the first removed block was, or after the
             block `after` (or at the very start when `after` is "start").
    set_text: change one block's text (and kind, if given).
    append: add `insert` at the end of section `section`, creating it under `heading` if absent.
    """

    op: Literal["reorder", "replace", "set_text", "append"]
    order: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)
    insert: list[NewBlock] = Field(default_factory=list)
    after: str | None = None
    block_id: str | None = None
    text: str | None = None
    kind: BlockKind | None = None
    section: SectionKind | None = None
    heading: str | None = None


class CvGrounding(BaseModel):
    """Result of the fact-preservation check on a proposed text."""

    status: Literal["grounded", "flagged", "rejected"] = "grounded"
    # Numbers, dates and names in the proposal that no approved fact contains (→ rejected).
    unsupported: list[str] = Field(default_factory=list)
    # Ordinary new words that are not in the CV (→ flagged for the user's attention).
    new_words: list[str] = Field(default_factory=list)


class SuggestionDraft(BaseModel):
    """A proposed edit before it is stored."""

    key: str  # stable within one document; the same edit is never stored twice
    rubric_id: str
    category: CheckKind = "parseability"
    kind: Literal["layout", "wording", "tailoring"] = "layout"
    # deterministic: computed from the file; user: the user's own wording; user_confirmed:
    # built from a fact the user confirmed; ai: written by a model (always fact-checked).
    source: Literal["deterministic", "ai", "user", "user_confirmed"] = "deterministic"
    title: str
    reason: str = ""
    original_text: str
    proposed_text: str
    ops: list[Op]
    finding_key: str | None = None
    grounding: CvGrounding = Field(default_factory=CvGrounding)
