# What: turns an extraction into the structured CV the user edits: ordered paragraphs
#       ("blocks") with stable ids, and applies edits (`Op`s) to such a CV.
# Why: the original revision must show the CV exactly as a simple parser read it (same order,
#      header and footer text included), every suggested edit must be a small, reversible
#      change to named blocks, and the export writes the blocks top to bottom. Keeping the
#      block ids stable lets any combination of accepted edits be replayed on the original.
# Used by: app/ats/suggest.py, app/ats/service.py, app/ats/export.py, app/ats/verify.py.

from app.ats.checks import is_page_number
from app.ats.schema import (
    BlockKind,
    CvBlock,
    CvBlockSection,
    CvContact,
    CvLine,
    CvRevisionContent,
    CvSectionReport,
    Extraction,
    Op,
)
from app.ats.sections import (
    detect_sections,
    find_location,
    guess_name,
    has_contact,
    heading_info,
    is_bullet,
)

# Edits are replayed in this order, whatever order the user accepted them in: first the
# reading order, then blocks that are replaced, then text changes, then additions.
OP_PRIORITY = {"reorder": 0, "replace": 1, "set_text": 2, "append": 3}


# ---------------------------------------------------------------- blocks from an upload


def _column_edges(lines: list[CvLine]) -> dict[tuple[int | None, int | None], float]:
    """The right edge of the text in each (page, column): the largest x1 found there."""
    edges: dict[tuple[int | None, int | None], float] = {}
    for line in lines:
        if line.x1 is not None and line.region == "body":
            key = (line.page, line.column)
            edges[key] = max(edges.get(key, 0.0), line.x1)
    return edges


def _continues(previous: CvLine, line: CvLine, edges: dict) -> bool:
    """True if `line` is the wrapped rest of `previous` (a PDF stores each visual line).

    Signs: same place and type style, directly below, not a new list item or heading, and
    the first word of `line` would not have fitted at the end of `previous`.
    """
    if (
        previous.x1 is None
        or line.x0 is None
        or line.x1 is None
        or previous.bottom is None
        or line.top is None
        or (previous.page, previous.region, previous.column, previous.table_id)
        != (line.page, line.region, line.column, line.table_id)
        or previous.region != "body"
        or previous.mixed_columns
        or line.mixed_columns
        or previous.bold != line.bold
        or previous.font_size != line.font_size
        or line.index != previous.index + 1
        or line.intended_index != previous.intended_index + 1
        or is_bullet(line.text)
        or heading_info(line.text) is not None
        or heading_info(previous.text) is not None
    ):
        return False
    size = line.font_size or 10.0
    if not -2.0 <= line.top - previous.bottom <= 0.8 * size:
        return False
    char_width = (line.x1 - line.x0) / max(len(line.text), 1)
    first_word = line.text.split()[0] if line.text.split() else ""
    needed = previous.x1 + char_width * (len(first_word) + 1)
    return needed > edges.get((line.page, line.column), 0.0)


def _kind(line: CvLine, name: CvLine | None) -> BlockKind:
    if name is not None and line.index == name.index:
        return "name"
    if heading_info(line.text) is not None:
        return "heading"
    if has_contact(line.text):
        return "contact"
    if line.region in ("header", "footer") and find_location(line.text):
        return "contact"
    return "bullet" if is_bullet(line.text) else "text"


def build_content(extraction: Extraction) -> CvRevisionContent:
    """The uploaded CV as blocks, in the order a simple parser reads it.

    Wrapped PDF lines are joined into one paragraph. Page numbers in a header or footer are
    left out (page furniture, not CV content). Each block remembers its source lines and its
    position in the visually intended order.
    """
    name = guess_name(extraction.intended())
    edges = _column_edges(extraction.lines)
    blocks: list[CvBlock] = []
    previous: CvLine | None = None
    for line in extraction.lines:
        if line.region in ("header", "footer") and is_page_number(line.text):
            continue
        if previous is not None and blocks and _continues(previous, line, edges):
            last = blocks[-1]
            last.text = f"{last.text} {line.text.strip()}"
            last.line_indexes.append(line.index)
        else:
            blocks.append(
                CvBlock(
                    id=f"b{len(blocks) + 1}",
                    kind=_kind(line, name),
                    text=line.text.strip(),
                    region=line.region,
                    line_indexes=[line.index],
                    table_id=line.table_id,
                    table_row=line.table_row,
                    intended_rank=line.intended_index,
                )
            )
        previous = line
    return derive(CvRevisionContent(blocks=blocks))


# ---------------------------------------------------------------- derived views


def block_lines(blocks: list[CvBlock]) -> list[CvLine]:
    """Blocks as plain lines (position = index), to reuse the section and contact detection."""
    return [CvLine(index=i, text=block.text, intended_index=i) for i, block in enumerate(blocks)]


def block_report(blocks: list[CvBlock]) -> CvSectionReport:
    return detect_sections(block_lines(blocks), "parser")


def derive(content: CvRevisionContent) -> CvRevisionContent:
    """Recompute `sections`, `contact` and each block's section from the blocks as ordered.

    A block falls under the nearest heading above it, exactly like a parser files it, so the
    original revision shows the mix-up and a reordered revision shows it resolved.
    """
    blocks = [block.model_copy(deep=True) for block in content.blocks]
    report = block_report(blocks)
    sections: list[CvBlockSection] = []
    for span in report.sections:
        for position in span.line_indexes:
            blocks[position].section = span.kind
        sections.append(
            CvBlockSection(
                kind=span.kind,
                heading=span.heading,
                block_ids=[blocks[position].id for position in span.line_indexes],
            )
        )
    named = next((block.text for block in blocks if block.kind == "name"), None)
    contact = CvContact(**{**report.contact.model_dump(), "name": named or report.contact.name})
    return CvRevisionContent(blocks=blocks, sections=sections, contact=contact)


# ---------------------------------------------------------------- applying edits


def _new_block(op: Op, index: int) -> CvBlock:
    new = op.insert[index]
    return CvBlock(id=new.id, kind=new.kind, text=new.text)


def _apply(blocks: list[CvBlock], op: Op) -> list[CvBlock]:
    by_id = {block.id: block for block in blocks}
    if op.op == "reorder":
        listed = [by_id[i] for i in op.order if i in by_id]
        chosen = {block.id for block in listed}
        return listed + [block for block in blocks if block.id not in chosen]
    if op.op == "set_text":
        if op.block_id in by_id and op.text is not None:
            block = by_id[op.block_id]
            block.text = op.text
            block.kind = op.kind or block.kind
        return blocks
    inserted = [_new_block(op, i) for i in range(len(op.insert)) if op.insert[i].id not in by_id]
    if op.op == "replace":
        removed = set(op.remove)
        first = next((i for i, block in enumerate(blocks) if block.id in removed), None)
        kept = [block for block in blocks if block.id not in removed]
        if op.after == "start":
            position = 0
        elif op.after is not None and op.after in {block.id for block in kept}:
            position = next(i for i, block in enumerate(kept) if block.id == op.after) + 1
        elif first is not None:
            position = sum(1 for block in blocks[:first] if block.id not in removed)
        else:
            position = len(kept)
        return kept[:position] + inserted + kept[position:]
    # append: at the end of the section, creating the section at the end of the CV if needed.
    report = block_report(blocks)
    last = max(
        (span.end for span in report.sections if span.kind == op.section and span.heading),
        default=None,
    )
    if last is None:
        heading = CvBlock(id=f"{op.insert[0].id}-heading", kind="heading", text=op.heading or "")
        new_heading = [heading] if heading.text and heading.id not in by_id else []
        return blocks + new_heading + inserted
    return blocks[: last + 1] + inserted + blocks[last + 1 :]


def apply_ops(content: CvRevisionContent, ops: list[Op]) -> CvRevisionContent:
    """A new CV with the edits applied; `content` itself is not changed.

    An edit that names a block which no longer exists (another accepted edit replaced it) is
    skipped rather than failing, so any combination of accepted edits can be replayed.
    """
    blocks = [block.model_copy(deep=True) for block in content.blocks]
    for op in sorted(ops, key=lambda item: OP_PRIORITY[item.op]):
        blocks = _apply(blocks, op)
    return derive(CvRevisionContent(blocks=blocks))
