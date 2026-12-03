# What: builds the suggested edits for an uploaded CV: each one shows the original text next
#       to the proposed text and carries the primitive operations that perform it.
# Why: the user accepts or rejects edits one by one, so every edit must stand on its own and
#      must not change a fact. The layout edits here are deterministic rearrangements of the
#      CV's own text (single reading order, contact details into the body, table rows as
#      lines, standard headings). Every edit passes the fact-preservation check before it is
#      offered; one that fails is dropped, never shown.
# Used by: app/ats/service.py, tests/test_ats_*.py.

import unicodedata
from typing import Literal

from app.ats import grounding
from app.ats.checks import expand_title
from app.ats.content import apply_ops
from app.ats.schema import (
    CvBlock,
    CvFinding,
    CvRevisionContent,
    Extraction,
    NewBlock,
    Op,
    SuggestionDraft,
)
from app.ats.sections import (
    CANONICAL,
    collapse_letter_spacing,
    document_language,
    heading_info,
    is_letter_spaced,
)

CONTACT_SEPARATOR = " | "
_LIGATURE_RANGE = ("\ufb00", "\ufb06")  # the ligature glyphs ff … st
# Standard section names are layout, not facts about the user: always allowed in a proposal.
HEADING_WORDS = [name for by_language in CANONICAL.values() for name in by_language.values()]


def _text(blocks: list[CvBlock]) -> str:
    return "\n".join(block.text for block in blocks)


def _by_line(content: CvRevisionContent) -> dict[int, CvBlock]:
    """Source line index → the block that holds it."""
    return {index: block for block in content.blocks for index in block.line_indexes}


def _has_ligature(text: str) -> bool:
    return any(_LIGATURE_RANGE[0] <= ch <= _LIGATURE_RANGE[1] for ch in text)


def replace_ligatures(text: str) -> str:
    """ "proﬁcient" → "proficient": each ligature glyph becomes its letters."""
    return "".join(
        unicodedata.normalize("NFKD", ch) if _LIGATURE_RANGE[0] <= ch <= _LIGATURE_RANGE[1] else ch
        for ch in text
    )


def _reading_order(content: CvRevisionContent, finding: CvFinding | None) -> SuggestionDraft | None:
    ordered = sorted(content.blocks, key=lambda block: block.intended_rank)
    if finding is None or [b.id for b in ordered] == [b.id for b in content.blocks]:
        return None
    return SuggestionDraft(
        key="reading_order",
        rubric_id="reading_order",
        title="Read the columns one after the other",
        reason="Puts every line in the order it appears on the page: each column from top to "
        "bottom, one after the other. No text is added, removed or reworded.",
        original_text=_text(content.blocks),
        proposed_text=_text(ordered),
        ops=[Op(op="reorder", order=[block.id for block in ordered])],
        finding_key=finding.key,
    )


def _contact(content: CvRevisionContent, finding: CvFinding | None) -> SuggestionDraft | None:
    """Replace header/footer lines that carry contact details by one line under the name."""
    if finding is None:
        return None
    margin = [
        block
        for block in sorted(content.blocks, key=lambda block: block.intended_rank)
        if block.region in ("header", "footer") and block.kind == "contact"
    ]
    if not margin:
        return None
    pieces: list[str] = []
    for block in margin:
        for piece in block.text.split("|"):
            if piece.strip() and piece.strip() not in pieces:
                pieces.append(piece.strip())
    name = next((block for block in content.blocks if block.kind == "name"), None)
    line = CONTACT_SEPARATOR.join(pieces)
    return SuggestionDraft(
        key="contact_to_body",
        rubric_id="header_footer_contact",
        title="Move contact details into the body",
        reason="Writes your contact details as a normal line under your name instead of in "
        "the page header or footer. The details themselves are unchanged.",
        original_text=_text(margin),
        proposed_text=line,
        ops=[
            Op(
                op="replace",
                remove=[block.id for block in margin],
                insert=[NewBlock(id="contact-body", kind="contact", text=line)],
                after=name.id if name else "start",
            )
        ],
        finding_key=finding.key,
    )


def _table_rows(cells: list[CvBlock], columns: int) -> list[str]:
    """One line of text per table row: "Python: Advanced" (two columns) or "a | b | c"."""
    cells = sorted(cells, key=lambda block: block.intended_rank)
    rows: dict[int, list[str]] = {}
    known = all(block.table_row is not None for block in cells)
    for position, block in enumerate(cells):
        row = block.table_row if known else position // max(columns, 1)
        rows.setdefault(row, []).append(block.text)
    joiner = ": " if columns == 2 else " | "
    return [joiner.join(texts) for _row, texts in sorted(rows.items())]


def _tables(
    extraction: Extraction, content: CvRevisionContent, findings: dict[str, CvFinding]
) -> list[SuggestionDraft]:
    drafts = []
    for table in extraction.tables:
        finding = findings.get(f"table:{table.id}")
        cells = [block for block in content.blocks if block.table_id == table.id]
        if finding is None or table.layout or not cells:
            continue
        lines = _table_rows(cells, table.cols)
        new = [
            NewBlock(id=f"table{table.id}-row{number}", text=text)
            for number, text in enumerate(lines, start=1)
        ]
        drafts.append(
            SuggestionDraft(
                key=f"table:{table.id}",
                rubric_id="tables",
                title="Write the table as lines",
                reason="Turns each table row into one line of text, so values that belong "
                "together stay together. The words are unchanged.",
                original_text=_text(sorted(cells, key=lambda block: block.intended_rank)),
                proposed_text="\n".join(lines),
                ops=[Op(op="replace", remove=[block.id for block in cells], insert=new)],
                finding_key=finding.key,
            )
        )
    return drafts


def _headings(
    extraction: Extraction, content: CvRevisionContent, findings: dict[str, CvFinding]
) -> list[SuggestionDraft]:
    """Rename creative or letter-spaced section headings to the standard name."""
    drafts = []
    language = document_language(extraction.lines)
    for block in content.blocks:
        info = heading_info(block.text)
        if info is None or (info.standard and not is_letter_spaced(block.text)):
            continue
        proposal = CANONICAL[info.kind][language if info.standard else info.language]
        finding = findings.get(f"heading:{block.line_indexes[0]}") if block.line_indexes else None
        drafts.append(
            SuggestionDraft(
                key=f"heading:{block.id}",
                rubric_id="section_headings",
                kind="wording",
                title=f"Rename the heading to '{proposal}'",
                reason=f"'{block.text}' introduces your {info.kind} section. The plain name "
                "is one a parser is more likely to recognise. Only the heading changes.",
                original_text=block.text,
                proposed_text=proposal,
                ops=[Op(op="set_text", block_id=block.id, text=proposal, kind="heading")],
                finding_key=finding.key if finding else None,
            )
        )
    return drafts


def _characters(
    content: CvRevisionContent, findings: dict[str, CvFinding]
) -> list[SuggestionDraft]:
    """Letter-spaced lines and ligature glyphs written as normal text."""
    drafts = []
    spaced = [
        block
        for block in content.blocks
        if is_letter_spaced(block.text) and heading_info(block.text) is None
    ]
    for block in spaced:
        fixed = collapse_letter_spacing(block.text)
        drafts.append(
            SuggestionDraft(
                key=f"letter_spacing:{block.id}",
                rubric_id="fonts_encoding",
                kind="wording",
                title="Remove the spaces between the letters",
                reason="The line is typed with a space between every letter, which a parser "
                "reads as single letters. The letters are unchanged.",
                original_text=block.text,
                proposed_text=fixed,
                ops=[Op(op="set_text", block_id=block.id, text=fixed)],
                finding_key="letter_spacing" if "letter_spacing" in findings else None,
            )
        )
    with_ligatures = [block for block in content.blocks if _has_ligature(block.text)]
    if with_ligatures:
        drafts.append(
            SuggestionDraft(
                key="ligatures",
                rubric_id="fonts_encoding",
                kind="wording",
                title="Replace ligature characters",
                reason="Writes single glyphs such as 'ﬁ' as the letters they stand for, so "
                "the words can be matched. Nothing else changes.",
                original_text=_text(with_ligatures),
                proposed_text="\n".join(replace_ligatures(b.text) for b in with_ligatures),
                ops=[
                    Op(op="set_text", block_id=block.id, text=replace_ligatures(block.text))
                    for block in with_ligatures
                ],
                finding_key="ligatures" if "ligatures" in findings else None,
            )
        )
    return drafts


def _job_titles(
    content: CvRevisionContent, findings: dict[str, CvFinding]
) -> list[SuggestionDraft]:
    drafts = []
    by_line = _by_line(content)
    for key in findings:
        if not key.startswith("title:"):
            continue
        block = by_line.get(int(key.split(":", 1)[1]))
        if block is None:
            continue
        expanded, found = expand_title(block.text)
        drafts.append(
            SuggestionDraft(
                key=f"title:{block.id}",
                rubric_id="job_titles",
                kind="wording",
                title=f"Spell out the job title: '{expanded}'",
                reason=f"Writes {', '.join(found)} in full. Reject this if the short form is "
                "your official title.",
                original_text=block.text,
                proposed_text=expanded,
                ops=[Op(op="set_text", block_id=block.id, text=expanded)],
                finding_key=key,
            )
        )
    return drafts


def _allowed_words(draft: SuggestionDraft) -> list[str]:
    """Wording a draft may add that is not a fact about the user."""
    if draft.rubric_id == "section_headings":
        return HEADING_WORDS
    if draft.rubric_id == "job_titles":
        return [expand_title(draft.original_text)[0]]
    if draft.key == "ligatures":
        return [replace_ligatures(draft.original_text)]
    if draft.key.startswith("letter_spacing:"):
        return [collapse_letter_spacing(draft.original_text)]
    return []


def grounded(drafts: list[SuggestionDraft], approved: list[str]) -> list[SuggestionDraft]:
    """Run the fact check on every draft; keep those that are not rejected."""
    kept = []
    for draft in drafts:
        draft.grounding = grounding.check(draft.proposed_text, approved, _allowed_words(draft))
        if draft.grounding.status != "rejected":
            kept.append(draft)
    return kept


def build_suggestions(
    extraction: Extraction, content: CvRevisionContent, findings: list[CvFinding]
) -> list[SuggestionDraft]:
    """Every deterministic edit for an uploaded CV, each checked against the CV's own text.

    Nothing here calls a model. A file without usable text gets no suggestions.
    """
    if extraction.status != "ok":
        return []
    by_key = {finding.key: finding for finding in findings}
    drafts: list[SuggestionDraft] = []
    for draft in (
        _reading_order(content, by_key.get("reading_order")),
        _contact(content, by_key.get("header_footer_contact")),
    ):
        if draft is not None:
            drafts.append(draft)
    drafts += _tables(extraction, content, by_key)
    drafts += _headings(extraction, content, by_key)
    drafts += _characters(content, by_key)
    drafts += _job_titles(content, by_key)
    return grounded(drafts, [extraction.full_text()])


def wording_draft(
    content: CvRevisionContent,
    block_id: str,
    text: str,
    approved: list[str],
    source: Literal["user", "ai"] = "user",
) -> SuggestionDraft | None:
    """A reworded block as a suggestion, with its fact check. None if the block is unknown.

    This is the single entry point for free wording, whoever wrote it (the user today, a
    model later): the result always carries the fact check, and the caller must not store a
    draft whose `grounding.status` is "rejected".
    """
    block = next((b for b in content.blocks if b.id == block_id), None)
    if block is None:
        return None
    new_text = " ".join(text.split())
    draft = SuggestionDraft(
        key=f"wording:{block.id}",
        rubric_id="wording",
        category="tailoring",
        kind="wording",
        source=source,
        title="Reword this line",
        reason="Your own wording for this line. Figures, dates, names and skills must already "
        "be in your CV or in facts you confirmed.",
        original_text=block.text,
        proposed_text=new_text,
        ops=[Op(op="set_text", block_id=block.id, text=new_text)],
    )
    draft.grounding = grounding.check(new_text, approved, HEADING_WORDS)
    return draft


def skill_draft(
    content: CvRevisionContent, term: str, job_title: str, language: str, approved: list[str]
) -> SuggestionDraft:
    """Add a skill the user confirmed to the skills section (as its own line)."""
    heading = CANONICAL["skills"]["de" if language == "de" else "en"]
    slug = "".join(ch if ch.isalnum() else "-" for ch in term.casefold())
    op = Op(
        op="append",
        section="skills",
        heading=heading,
        insert=[NewBlock(id=f"skill-{slug}", text=term)],
    )
    after = apply_ops(content, [op])
    section = next((s for s in after.sections if f"skill-{slug}" in s.block_ids), None)
    by_id = {block.id: block for block in after.blocks}
    shown = [by_id[i] for i in section.block_ids if by_id[i].kind != "heading"] if section else []
    known = {block.id for block in content.blocks}
    draft = SuggestionDraft(
        key=f"skill:{slug}",
        rubric_id="job_keywords",
        category="tailoring",
        kind="tailoring",
        source="user_confirmed",
        title=f"Add '{term}' to your skills",
        reason=f"The posting '{job_title}' names {term} and you confirmed that you have "
        "this experience. Reject this edit if you would rather not list it.",
        original_text=_text([block for block in shown if block.id in known]),
        proposed_text=_text(shown),
        ops=[op],
    )
    draft.grounding = grounding.check(term, approved, HEADING_WORDS)
    return draft
