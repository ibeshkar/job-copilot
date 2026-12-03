# What: reads an uploaded CV (PDF or DOCX) twice: once the way a simple parser does (the
#       stored text order) and once with layout awareness (where each line sits on the
#       page, which column, table, text box, header or footer it belongs to).
# Why: an applicant tracking system files what its parser returns, not what the page looks
#      like. Comparing the two readings shows, with numbers, where a layout scrambles the
#      text: columns read row by row, contact details outside the body, text in pictures.
#      The same code re-reads the files this app exports, to verify the fix (app/ats/verify.py).
# Used by: app/ats/service.py, app/ats/verify.py, tests/test_ats_*.py.
#
# "Simple parser" means: pypdf's `extract_text()` for PDF (the text in the order it is stored
# in the file) and the text of `word/document.xml` in document order for Word files.
# No OCR: a page that is only a picture yields no text, and the review says so.

import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
from lxml import etree
from pypdf import PdfReader

from app.ats.schema import CvLine, CvPageInfo, CvTableInfo, Extraction, FileType, FontIssues, Region
from app.ats.sections import heading_info, is_letter_spaced
from app.rag.ingest import _MAGIC, MAX_FILE_BYTES  # the same limits as every other upload
from app.utils.errors import DocumentError

ALLOWED_EXTENSIONS: dict[str, FileType] = {".pdf": "pdf", ".docx": "docx"}
# Fewer characters than this in the whole file is not a CV a parser can use.
MIN_TEXT_CHARS = 100
MAX_PAGES = 30
# A page counts as "only a picture" when images cover half of it and it has almost no text.
IMAGE_ONLY_COVERAGE = 0.5
IMAGE_ONLY_MAX_CHARS = 20
# Text in the top or bottom 7.2% of a page (about 2.1 cm on A4) sits where word processors
# put page headers and footers. A PDF does not record whether it really was one.
MARGIN_BAND = 0.072
MARGIN_GAP_PT = 12.0  # … and it must be clearly separated from the body text
SMALL_TEXT_PT = 6.0
MIN_GUTTER_PT = 9.0
MIN_COLUMN_ROWS = 4
MIN_COLUMN_SHARE = 0.12  # each column must hold this share of the page's characters
# Word files are zip archives; refuse ones that unpack to an absurd size.
MAX_DOCX_UNPACKED = 60 * 1024 * 1024
MAX_DOCX_ENTRIES = 2000

_LIGATURES = re.compile("[\ufb00-\ufb06]")  # ff, fi, fl, ffi, ffl, long st, st
_REPLACEMENT = re.compile("[\ufffd\ue000-\uf8ff]")  # U+FFFD and the private-use area
_CID = re.compile(r"\(cid:\d+\)")


def _key(text: str) -> str:
    """Text without any whitespace: how lines from two readers are compared."""
    return "".join(text.split())


def count_chars(text: str) -> int:
    return len(_key(text))


# ---------------------------------------------------------------- upload checks


def validate_upload(filename: str, data: bytes) -> FileType:
    """Check type, size and first bytes of an uploaded CV.

    Raises:
        DocumentError: not a PDF/DOCX, empty, over 5 MB, or the content does not match the
            extension (a renamed file). The message is safe to show.
    """
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentError(
            f"Unsupported CV type: {ext!r}",
            user_message="Please upload your CV as a PDF or Word (.docx) file.",
        )
    if not data:
        raise DocumentError("Empty CV upload", user_message="That file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError(
            f"CV too large: {len(data)} bytes",
            user_message="That file is larger than 5 MB. Please upload a smaller PDF or DOCX.",
        )
    if not data.startswith(_MAGIC[ext]):
        raise DocumentError(
            f"Wrong content for {ext}",
            user_message=f"That file isn't really a {ext[1:].upper()} file. Is it renamed?",
        )
    return ALLOWED_EXTENSIONS[ext]


def extract(filename: str, data: bytes) -> Extraction:
    """Read an uploaded CV with layout awareness.

    Raises:
        DocumentError: the upload is not allowed (see `validate_upload`), is damaged,
            password-protected or has too many pages.
    """
    file_type = validate_upload(filename, data)
    return extract_bytes(file_type, data)


def extract_bytes(file_type: FileType, data: bytes) -> Extraction:
    """Read file bytes of a known type (also used to re-read this app's own exports)."""
    try:
        return _extract_pdf(data) if file_type == "pdf" else _extract_docx(data)
    except DocumentError:
        raise
    except Exception as exc:  # the parsers raise many different errors on damaged files
        raise DocumentError(
            f"Could not read {file_type} upload: {type(exc).__name__}",
            user_message="I couldn't read that file. Is it damaged? Try exporting it again.",
        ) from exc


def _finish(extraction: Extraction) -> Extraction:
    extraction.text_chars = count_chars(extraction.plain_text())
    if extraction.text_chars < MIN_TEXT_CHARS:
        extraction.status = "insufficient_text"
    extraction.unlocated_lines = sum(1 for line in extraction.lines if not line.located)
    return extraction


def _font_examples(lines: list[str], issues: FontIssues) -> None:
    """Count characters in the parser's text that may not survive, with short examples."""
    for text in lines:
        ligatures = len(_LIGATURES.findall(text))
        replaced = len(_REPLACEMENT.findall(text))
        cids = len(_CID.findall(text))
        spaced = is_letter_spaced(text)
        issues.ligatures += ligatures
        issues.replacement_chars += replaced
        issues.cid_glyphs += cids
        issues.letter_spaced_lines += int(spaced)
        if (ligatures or replaced or cids or spaced) and len(issues.examples) < 5:
            issues.examples.append(text.strip()[:80])


# ---------------------------------------------------------------- PDF


@dataclass
class _Segment:
    """A run of words on one visual line with no large gap inside."""

    x0: float
    x1: float
    top: float
    bottom: float
    text: str
    size: float
    bold: bool
    row: int = 0
    region: Region = "body"
    column: int | None = None
    table: tuple[int, int, int] | None = None  # (table id, row, column)
    key: str = ""
    consumed: int = 0
    used: bool = False
    rank: int = 0  # position in the visually intended order of the page


def _segments(words: list[dict]) -> list[_Segment]:
    """Group words into visual rows, then split each row where a wide gap separates text."""
    rows: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        if rows and abs(word["bottom"] - rows[-1][-1]["bottom"]) <= 3.0:
            rows[-1].append(word)
        else:
            rows.append([word])
    segments: list[_Segment] = []
    for row_number, row in enumerate(rows):
        row.sort(key=lambda w: w["x0"])
        current: list[dict] = []
        for word in row:
            size = float(word.get("size") or 10.0)
            if current and word["x0"] - current[-1]["x1"] > max(8.0, 0.9 * size):
                segments.append(_segment(current, row_number))
                current = []
            current.append(word)
        if current:
            segments.append(_segment(current, row_number))
    return segments


def _segment(words: list[dict], row: int) -> _Segment:
    text = " ".join(word["text"] for word in words)
    fonts = [str(word.get("fontname") or "").lower() for word in words]
    return _Segment(
        x0=min(w["x0"] for w in words),
        x1=max(w["x1"] for w in words),
        top=min(w["top"] for w in words),
        bottom=max(w["bottom"] for w in words),
        text=text,
        size=max(float(w.get("size") or 0.0) for w in words),
        bold=all(any(mark in font for mark in ("bold", "black", "heavy")) for font in fonts),
        row=row,
        key=_key(text),
    )


def _mark_margins(segments: list[_Segment], height: float) -> None:
    """Label text in the top/bottom margin band as header/footer when a clear gap separates
    it from the body. A full page of text that merely starts high is left as body."""
    top_limit, bottom_limit = MARGIN_BAND * height, (1 - MARGIN_BAND) * height
    upper = [s for s in segments if s.bottom <= top_limit]
    lower = [s for s in segments if s.top >= bottom_limit]
    middle = [s for s in segments if s.bottom > top_limit and s.top < bottom_limit]
    if not middle:
        return
    if upper and min(s.top for s in middle) - max(s.bottom for s in upper) >= MARGIN_GAP_PT:
        for segment in upper:
            segment.region = "header"
    if lower and min(s.top for s in lower) - max(s.bottom for s in middle) >= MARGIN_GAP_PT:
        for segment in lower:
            segment.region = "footer"


def _empty_runs(cover: list[int], limit: int) -> list[tuple[int, int]]:
    """Index ranges [start, end) where at most `limit` segments cover the bin."""
    runs, start = [], None
    for i, count in enumerate([*cover, limit + 1]):
        if count <= limit and start is None:
            start = i
        elif count > limit and start is not None:
            runs.append((start, i))
            start = None
    return runs


def _find_gutters(segments: list[_Segment]) -> list[tuple[float, float]]:
    """The empty vertical strips that separate text columns on a page (x-position clustering).

    A strip counts only if both sides hold several rows and a real share of the page's
    text, and the two sides overlap vertically. Right-aligned dates next to job titles do
    not qualify: they hold too little text.
    """
    body = [s for s in segments if s.region == "body"]
    if len({s.row for s in body}) < 2 * MIN_COLUMN_ROWS:
        return []
    x_min, x_max = min(s.x0 for s in body), max(s.x1 for s in body)
    width, step = x_max - x_min, 2.0
    if width < 200:
        return []
    cover = [0] * (int(width / step) + 1)
    for segment in body:
        first = int((segment.x0 - x_min) / step)
        last = min(len(cover), math.ceil((segment.x1 - x_min) / step))
        for i in range(first, last):
            cover[i] += 1
    total_chars = sum(len(s.key) for s in body) or 1
    gutters = []
    for start, end in _empty_runs(cover, 0):
        left_edge, right_edge = x_min + start * step, x_min + end * step
        centre = (left_edge + right_edge) / 2
        if right_edge - left_edge < MIN_GUTTER_PT:
            continue
        if not x_min + 0.15 * width <= centre <= x_min + 0.85 * width:
            continue
        left = [s for s in body if s.x1 <= left_edge + step]
        right = [s for s in body if s.x0 >= right_edge - step]
        if min(len({s.row for s in left}), len({s.row for s in right})) < MIN_COLUMN_ROWS:
            continue
        share = min(sum(len(s.key) for s in left), sum(len(s.key) for s in right)) / total_chars
        overlap = min(max(s.bottom for s in left), max(s.bottom for s in right)) - max(
            min(s.top for s in left), min(s.top for s in right)
        )
        if share >= MIN_COLUMN_SHARE and overlap >= 40:
            gutters.append((left_edge, right_edge))
    return gutters


def _assign_columns(segments: list[_Segment], gutters: list[tuple[float, float]]) -> None:
    if not gutters:
        return
    for segment in segments:
        if segment.region != "body":
            continue
        if any(segment.x0 < g0 - 3 and segment.x1 > g1 + 3 for g0, g1 in gutters):
            segment.column = None  # a line across the columns
            continue
        centre = (segment.x0 + segment.x1) / 2
        segment.column = sum(1 for g0, g1 in gutters if centre > (g0 + g1) / 2)


def _mark_tables(segments: list[_Segment], page, first_id: int, number: int) -> list[CvTableInfo]:
    """Find ruled tables (pdfplumber) and label the text inside them."""
    tables: list[CvTableInfo] = []
    for found in page.find_tables():
        rows = [row for row in found.rows if any(cell is not None for cell in row.cells)]
        cols = max((sum(cell is not None for cell in row.cells) for row in rows), default=0)
        if len(rows) < 2 or cols < 2:
            continue  # a frame around text is not a table
        table_id = first_id + len(tables)
        x0, top, x1, bottom = found.bbox
        inside = False
        for segment in segments:
            cx, cy = (segment.x0 + segment.x1) / 2, (segment.top + segment.bottom) / 2
            if not (x0 <= cx <= x1 and top <= cy <= bottom) or segment.region != "body":
                continue
            inside = True
            segment.region = "table"
            segment.table = (table_id, *_cell_of(rows, cx, cy))
        if inside:
            tables.append(CvTableInfo(id=table_id, page=number, rows=len(rows), cols=cols))
    return tables


def _cell_of(rows: list, cx: float, cy: float) -> tuple[int, int]:
    for r, row in enumerate(rows):
        for c, cell in enumerate(row.cells):
            if cell is not None and cell[0] <= cx <= cell[2] and cell[1] <= cy <= cell[3]:
                return r, c
    return 0, 0


def _rank_visually(segments: list[_Segment], has_columns: bool) -> None:
    """Number the segments in the order a person reads the page: header, then the body
    with each column read top to bottom before the next, then the footer. A line that
    spans the columns ends the column block above it."""

    def reading(segment: _Segment) -> tuple[int, float]:
        return (segment.row, segment.x0)

    header = sorted((s for s in segments if s.region == "header"), key=reading)
    footer = sorted((s for s in segments if s.region == "footer"), key=reading)
    body = sorted((s for s in segments if s.region in ("body", "table")), key=reading)
    ordered: list[_Segment] = []
    if has_columns:
        pending: list[_Segment] = []
        for segment in body:
            if segment.column is None:
                ordered += sorted(pending, key=lambda s: (s.column, s.row, s.x0))
                pending = []
                ordered.append(segment)
            else:
                pending.append(segment)
        ordered += sorted(pending, key=lambda s: (s.column, s.row, s.x0))
    else:
        ordered = body
    for rank, segment in enumerate([*header, *ordered, *footer]):
        segment.rank = rank


def _locate(key: str, segments: list[_Segment]) -> list[_Segment]:
    """The page segments that hold one line of the parser's text (matched without spaces).

    Tries: the whole line is one segment; the line joins several segments (a parser put
    text from two places on one line); the line is part of a segment (the parser broke a
    visual line). An empty list means the line could not be placed.
    """
    for segment in segments:
        if not segment.used and segment.consumed == 0 and segment.key == key:
            segment.used = True
            return [segment]
    chosen: list[_Segment] = []
    position = 0
    while position < len(key):
        best = None
        for segment in segments:
            if segment.used or segment.consumed or segment in chosen or not segment.key:
                continue
            if key.startswith(segment.key, position) and (
                best is None or len(segment.key) > len(best.key)
            ):
                best = segment
        if best is None:
            break
        chosen.append(best)
        position += len(best.key)
    if chosen and position == len(key):
        for segment in chosen:
            segment.used = True
        return chosen
    for segment in segments:
        if not segment.used and segment.key.startswith(key, segment.consumed):
            segment.consumed += len(key)
            segment.used = segment.consumed >= len(segment.key)
            return [segment]
    return []


def _pdf_line(text: str, page: int, found: list[_Segment]) -> tuple[CvLine, float]:
    """Build a `CvLine` from the parser's text and the segments it was matched to. Also returns
    the visual rank used to sort lines into the intended order."""
    if not found:
        return CvLine(index=0, text=text, page=page, located=False), -1.0
    first = found[0]
    columns = {s.column for s in found if s.column is not None}
    table = first.table or (None, None, None)
    line = CvLine(
        index=0,
        text=text,
        page=page,
        region=first.region,
        column=first.column if first.column is not None else min(columns, default=None),
        mixed_columns=len(columns) > 1,
        x0=round(min(s.x0 for s in found), 1),
        x1=round(max(s.x1 for s in found), 1),
        top=round(min(s.top for s in found), 1),
        bottom=round(max(s.bottom for s in found), 1),
        font_size=round(max(s.size for s in found), 1) or None,
        bold=all(s.bold for s in found),
        table_id=table[0],
        table_row=table[1],
        table_col=table[2],
    )
    return line, float(first.rank)


def _image_coverage(page) -> float:
    area = float(page.width * page.height) or 1.0
    covered = 0.0
    for image in page.images:
        width = min(image["x1"], page.width) - max(image["x0"], 0)
        height = min(image["bottom"], page.height) - max(image["top"], 0)
        covered += max(width, 0) * max(height, 0)
    return min(covered / area, 1.0)


def _fonts_without_unicode(reader: PdfReader) -> tuple[int, int]:
    """(composite fonts without a Unicode map, all fonts). Such fonts yield unreadable text."""
    seen: dict[str, bool] = {}
    for page in reader.pages:
        try:
            fonts = page["/Resources"]["/Font"]
            for name in fonts:
                font = fonts[name].get_object()
                composite = str(font.get("/Subtype")) in ("/Type0", "/Type3")
                seen[str(font.get("/BaseFont", name))] = composite and "/ToUnicode" not in font
        except (KeyError, TypeError, AttributeError):
            continue  # a page without fonts (a scan) or with unusual resources
    return sum(seen.values()), len(seen)


def _extract_pdf(data: bytes) -> Extraction:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise DocumentError(
            "Encrypted PDF",
            user_message="That PDF is password-protected. Please upload a copy without a "
            "password; applicant tracking systems cannot open protected files either.",
        )
    if len(reader.pages) > MAX_PAGES:
        raise DocumentError(
            f"PDF has {len(reader.pages)} pages",
            user_message=f"That PDF has more than {MAX_PAGES} pages. Please upload only your CV.",
        )
    extraction = Extraction(file_type="pdf", size_bytes=len(data), page_count=len(reader.pages))
    keyed: list[tuple[tuple[int, float, int], CvLine]] = []
    parser_lines: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for number, (page, raw_page) in enumerate(zip(pdf.pages, reader.pages, strict=False), 1):
            raw_lines = [t.strip() for t in (raw_page.extract_text() or "").split("\n")]
            raw_lines = [text for text in raw_lines if text]
            parser_lines += raw_lines
            words = page.extract_words(extra_attrs=["size", "fontname"])
            segments = _segments(words)
            _mark_margins(segments, float(page.height))
            gutters = _find_gutters(segments)
            _assign_columns(segments, gutters)
            extraction.tables += _mark_tables(segments, page, len(extraction.tables) + 1, number)
            _rank_visually(segments, bool(gutters))
            by_rank = sorted(segments, key=lambda s: s.rank)

            previous_rank = -1.0
            for text in raw_lines:
                line, rank = _pdf_line(text, number, _locate(_key(text), by_rank))
                previous_rank = rank if line.located else previous_rank
                keyed.append(((number, previous_rank, len(keyed)), line))

            chars = count_chars(" ".join(raw_lines))
            coverage = _image_coverage(page)
            extraction.pages.append(
                CvPageInfo(
                    number=number,
                    width=round(float(page.width), 1),
                    height=round(float(page.height), 1),
                    text_chars=chars,
                    columns=len(gutters) + 1,
                    gutters=[round((g0 + g1) / 2, 1) for g0, g1 in gutters],
                    images=len(page.images),
                    image_coverage=round(coverage, 3),
                    image_only=coverage >= IMAGE_ONLY_COVERAGE and chars <= IMAGE_ONLY_MAX_CHARS,
                )
            )
            extraction.images += len(page.images)
            extraction.fonts.small_text_chars += sum(
                1
                for char in page.chars
                if char.get("size", 99) < SMALL_TEXT_PT and char["text"].strip()
            )
            extraction.fonts.cid_glyphs += sum(len(_CID.findall(w["text"])) for w in words)

    for index, (_sort_key, line) in enumerate(keyed):
        line.index = index
    for intended, (_sort_key, line) in enumerate(sorted(keyed, key=lambda item: item[0])):
        line.intended_index = intended
    extraction.lines = [line for _sort_key, line in keyed]
    for table in extraction.tables:
        table.line_indexes = [line.index for line in extraction.lines if line.table_id == table.id]
    _font_examples(parser_lines, extraction.fonts)
    missing, total = _fonts_without_unicode(reader)
    extraction.fonts.fonts_without_unicode_map, extraction.fonts.fonts_total = missing, total
    return _finish(extraction)


# ---------------------------------------------------------------- DOCX

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_V = "urn:schemas-microsoft-com:vml"


def _w(tag: str) -> str:
    return f"{{{_W}}}{tag}"


_TXBX, _FALLBACK = _w("txbxContent"), f"{{{_MC}}}Fallback"
_HEADING_STYLES = ("heading", "title", "berschrift", "titel")


def _parse_xml(data: bytes):
    """Parse a part of the Word file without resolving entities or touching the network."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    return etree.fromstring(data, parser)


def _own_text(paragraph) -> str:
    """The paragraph's text, without text boxes anchored in it or fallback copies."""
    parts: list[str] = []

    def walk(node) -> None:
        for child in node:
            if child.tag in (_TXBX, _FALLBACK):
                continue
            if child.tag == _w("t"):
                parts.append(child.text or "")
            elif child.tag == _w("tab"):
                parts.append(" ")
            elif child.tag in (_w("br"), _w("cr")):
                parts.append("\n")
            else:
                walk(child)

    walk(paragraph)
    return "".join(parts)


def _has_ancestor(node, tag: str, stop) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not stop:
        if parent.tag == tag:
            return True
        parent = parent.getparent()
    return False


def _text_boxes(paragraph) -> list:
    """Text boxes anchored in a paragraph (one copy each; Word stores a second, older-format
    copy as a fallback)."""
    boxes = [box for box in paragraph.iter(_TXBX) if not _has_ancestor(box, _TXBX, paragraph)]
    modern = [box for box in boxes if not _has_ancestor(box, _FALLBACK, paragraph)]
    return modern or boxes


@dataclass
class _Cell:
    """Where a line sits in tables: the innermost table cell and the outermost table."""

    table_id: int
    row: int
    col: int
    outer_id: int
    outer_col: int


@dataclass
class _DocxWalker:
    """Collects the lines of a Word part in document order."""

    lines: list[CvLine] = field(default_factory=list)
    cells: list[_Cell | None] = field(default_factory=list)  # parallel to `lines`
    tables: dict[int, CvTableInfo] = field(default_factory=dict)
    nested: set[int] = field(default_factory=set)  # outer tables that contain another table
    text_boxes: int = 0
    small_chars: int = 0

    def block(self, node, region: Region, cell: _Cell | None) -> None:
        if node.tag == _w("p"):
            self._paragraph(node, region, cell)
        elif node.tag == _w("tbl"):
            self._table(node, region, cell)
        elif node.tag == _w("sdt"):  # a content control: read what it wraps
            content = node.find(_w("sdtContent"))
            for child in content if content is not None else []:
                self.block(child, region, cell)

    def _paragraph(self, node, region: Region, cell: _Cell | None) -> None:
        style = node.find(f"{_w('pPr')}/{_w('pStyle')}")
        style_name = (style.get(_w("val")) or "").lower() if style is not None else ""
        runs = [run for run in node.iter(_w("r")) if not _has_ancestor(run, _TXBX, node)]
        with_text = [run for run in runs if any(t.text for t in run.iter(_w("t")))]
        sizes = [self._size(run) for run in with_text]
        for run, size in zip(with_text, sizes, strict=True):
            if size is not None and size < SMALL_TEXT_PT:
                self.small_chars += count_chars("".join(t.text or "" for t in run.iter(_w("t"))))
        line_region: Region = "table" if cell is not None and region == "body" else region
        for text in _own_text(node).split("\n"):
            if not text.strip():
                continue
            self.lines.append(
                CvLine(
                    index=0,
                    text=text.strip(),
                    region=line_region,
                    survives_simple_parse=region in ("body", "textbox"),
                    font_size=max((s for s in sizes if s), default=None),
                    bold=bool(with_text) and all(self._bold(run) for run in with_text),
                    heading_style=style_name.startswith(_HEADING_STYLES),
                    table_id=cell.table_id if cell else None,
                    table_row=cell.row if cell else None,
                    table_col=cell.col if cell else None,
                )
            )
            self.cells.append(cell)
        for box in _text_boxes(node):
            self.text_boxes += 1
            for child in box:
                self.block(child, "textbox" if region == "body" else region, cell)

    @staticmethod
    def _size(run) -> float | None:
        size = run.find(f"{_w('rPr')}/{_w('sz')}")
        try:
            return int(size.get(_w("val"))) / 2 if size is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _bold(run) -> bool:
        bold = run.find(f"{_w('rPr')}/{_w('b')}")
        return bold is not None and bold.get(_w("val"), "1") not in ("0", "false")

    def _table(self, node, region: Region, outer: _Cell | None) -> None:
        table_id = len(self.tables) + 1
        rows = node.findall(_w("tr"))
        cols = max((len(row.findall(_w("tc"))) for row in rows), default=0)
        self.tables[table_id] = CvTableInfo(id=table_id, rows=len(rows), cols=cols)
        if outer is not None:
            self.nested.add(outer.outer_id)
        for r, row in enumerate(rows):
            for c, cell_node in enumerate(row.findall(_w("tc"))):
                cell = _Cell(
                    table_id=table_id,
                    row=r,
                    col=c,
                    outer_id=outer.outer_id if outer else table_id,
                    outer_col=outer.outer_col if outer else c,
                )
                for child in cell_node:
                    self.block(child, region, cell)


def _is_layout_table(table: CvTableInfo, walker: _DocxWalker) -> bool:
    """True if a table arranges whole parts of the CV side by side (a sidebar layout),
    rather than listing data. Signs: another table inside it, or section headings in more
    than one of its columns."""
    if table.cols < 2:
        return False
    if table.id in walker.nested:
        return True
    heading_columns = {
        cell.outer_col
        for line, cell in zip(walker.lines, walker.cells, strict=True)
        if cell is not None and cell.outer_id == table.id and heading_info(line.text)
    }
    return len(heading_columns) >= 2


def _check_archive(archive: zipfile.ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_DOCX_ENTRIES or sum(i.file_size for i in infos) > MAX_DOCX_UNPACKED:
        raise DocumentError(
            "DOCX unpacks too large",
            user_message="That Word file is unusually large inside. Please save it again "
            "from Word or Google Docs and upload the new copy.",
        )
    if "word/document.xml" not in archive.namelist():
        raise DocumentError(
            "No word/document.xml",
            user_message="That file isn't a Word document. Please upload a .docx or PDF.",
        )


def _extract_docx(data: bytes) -> Extraction:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        _check_archive(archive)
        root = _parse_xml(archive.read("word/document.xml"))
        names = sorted(archive.namelist())
        margins: list[tuple[Region, object]] = [
            (region, _parse_xml(archive.read(name)))
            for region, prefix in (("header", "word/header"), ("footer", "word/footer"))
            for name in names
            if name.startswith(prefix) and name.endswith(".xml")
        ]

    def read_margin(region: Region) -> list[CvLine]:
        walker = _DocxWalker()
        for part_region, part in margins:
            if part_region == region:
                for child in part:
                    walker.block(child, region, None)
        unique: dict[str, CvLine] = {}  # first-page and default headers often repeat the text
        for line in walker.lines:
            line.table_id = line.table_row = line.table_col = None
            unique.setdefault(line.text, line)
        return list(unique.values())

    body = _DocxWalker()
    body_node = root.find(_w("body"))
    for child in body_node if body_node is not None else []:
        body.block(child, "body", None)

    layout_ids = {t.id for t in body.tables.values() if _is_layout_table(t, body)}
    first_line: dict[int, int] = {}
    for position, cell in enumerate(body.cells):
        if cell is not None and cell.outer_id in layout_ids:
            first_line.setdefault(cell.outer_id, position)
            body.lines[position].column = cell.outer_col
    # Intended order: a layout table is read column by column; everything else as stored.
    order = sorted(
        range(len(body.lines)),
        key=lambda i: (
            (first_line[body.cells[i].outer_id], body.cells[i].outer_col, i)
            if body.cells[i] is not None and body.cells[i].outer_id in layout_ids
            else (i, -1, i)
        ),
    )
    headers, footers = read_margin("header"), read_margin("footer")
    lines = [*headers, *body.lines, *footers]
    for index, line in enumerate(lines):
        line.index = index
    for rank, position in enumerate(order):
        body.lines[position].intended_index = len(headers) + rank
    for line in headers + footers:
        line.intended_index = line.index

    tables = []
    for table in body.tables.values():
        table.layout = table.id in layout_ids
        table.line_indexes = [line.index for line in body.lines if line.table_id == table.id]
        if table.line_indexes:
            tables.append(table)
    drawn = [*root.iter(f"{{{_A}}}blip"), *root.iter(f"{{{_V}}}imagedata")]
    pictures = [node for node in drawn if not _has_ancestor(node, _FALLBACK, root)]
    columns = [
        int(cols.get(_w("num"), "1") or 1)
        for cols in root.iter(_w("cols"))
        if (cols.get(_w("num"), "1") or "1").isdigit()
    ]
    extraction = Extraction(
        file_type="docx",
        size_bytes=len(data),
        lines=lines,
        tables=tables,
        images=len(pictures),
        text_boxes=body.text_boxes,
        section_columns=max(columns, default=1),
    )
    extraction.fonts.small_text_chars = body.small_chars
    _font_examples([line.text for line in lines], extraction.fonts)
    return _finish(extraction)
