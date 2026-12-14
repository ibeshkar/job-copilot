# What: everything the ATS CV review does for the current user: review an uploaded CV, list
#       and read reviews and revisions, decide suggested edits, tailor to a saved job by
#       asking instead of assuming, approve, export with verification, link to a board card,
#       delete.
# Why: one place owns the rules that keep the feature honest: every row and file belongs to
#      the acting user (other users' ids answer "not found"); the original revision is never
#      changed; the current revision is always "original + accepted edits"; nothing enters a
#      revision without the fact check; only an approved revision is exported, and every
#      export is re-read and measured before it is offered.
# Used by: app/api/routers/ats.py, app/ats/__init__.py (delete hook), tests/test_ats_*.py.
#
# Privacy: CV text, file names and extracted contact details are never logged; log lines
# carry ids and counts only.

import hashlib
import json
import os
import re
import shutil
import unicodedata
import uuid
from datetime import UTC
from pathlib import Path

from sqlmodel import Session, select

from app.ats import suggest
from app.ats.boxes import locate_findings
from app.ats.checks import measure, run_checks, section_reports
from app.ats.content import apply_ops, build_content
from app.ats.errors import NoReadableTextError, ReviewLimitError, RevisionNotApprovedError
from app.ats.export import MIME, render
from app.ats.extract import ALLOWED_EXTENSIONS, extract_bytes, validate_upload
from app.ats.models import CvDocument, CvExport, CvRevision, CvSuggestion, CvTailoringQuestion
from app.ats.rubric import DISCLAIMER, RUBRIC, SOURCES
from app.ats.schema import CvGrounding, CvRevisionContent, FileType, Op, SuggestionDraft
from app.ats.sections import document_language
from app.ats.tailoring import job_terms, posting_text, split_terms
from app.ats.verify import CvExportVerification, verify_export
from app.ats.views import (
    AtsRubricOut,
    CvDecisionOut,
    CvDocumentOut,
    CvExportFileOut,
    CvExportReportOut,
    CvFixtureOut,
    CvInsufficientTextOut,
    CvJobLinkOut,
    CvReviewOut,
    CvRevisionOut,
    CvRevisionSummaryOut,
    CvSuggestionOut,
    CvTailoringAnswerOut,
    CvTailoringOut,
    CvTailoringQuestionOut,
    ReviewData,
)
from app.config import PROJECT_ROOT, get_settings
from app.db import repo
from app.db.models import Job, utc_now
from app.identity import current_namespace, current_user_id
from app.memory import store
from app.memory.store import Fact
from app.utils.errors import InvalidInputError, NotFoundError
from app.utils.logging import get_logger

logger = get_logger(__name__)

CV_DIR = "cv_files"
MAX_DOCUMENTS_PER_USER = 50
MAX_FILENAME_CHARS = 120
FIXTURE_DIR = PROJECT_ROOT / "data" / "fixtures" / "ats"
# The committed synthetic sample CVs a user may load (offline demo). Fixed names only.
FIXTURES: dict[str, tuple[str, str]] = {
    "clean_single_column.pdf": (
        "Clean single-column CV (PDF)",
        "One column, standard headings, contact details in the body.",
    ),
    "clean_single_column.docx": (
        "Clean single-column CV (Word)",
        "The same CV as a Word file.",
    ),
    "two_column_header_table.pdf": (
        "Two-column CV with header contact details and a skills table (PDF)",
        "A sidebar layout stored row by row, contact details in the page margin, a ruled "
        "table, a creative heading and a picture.",
    ),
    "two_column_header_table.docx": (
        "Two-column CV with header contact details and a skills table (Word)",
        "A layout table, contact details in the Word header and footer, a nested table, a "
        "text box and a picture.",
    ),
    "newspaper_columns.docx": (
        "Word file set to two newspaper columns",
        "The text is stored in reading order; only the page setting uses columns.",
    ),
    "german_headings.pdf": ("German CV (PDF)", "Standard German section headings."),
    "german_headings.docx": ("German CV (Word)", "Standard German section headings."),
    "scanned_image_only.pdf": (
        "Scanned CV (image only)",
        "A page that is a picture of text: no text layer to read.",
    ),
}
HOW_TO_PROVIDE_TEXT = [
    "Open the original in Word, Google Docs, Pages or your CV tool and choose 'Save as PDF' "
    "or 'Download as PDF'. That keeps the text as text.",
    "Do not use 'Print to image', a phone photo or a scanner: those produce a picture of the text.",
    "Or upload the Word file (.docx) itself.",
    "If you only have the scan, retype the CV into a document first. This review does not "
    "run text recognition (OCR) and many applicant tracking systems do not either.",
    "Quick test: open the PDF and try to select a word with the mouse. If you cannot, it "
    "is a picture.",
]
_SAFE_NAMESPACE = re.compile(r"[^A-Za-z0-9_-]")


# ---------------------------------------------------------------- files on disk


def _user_dir(create: bool = False) -> Path:
    """The acting user's folder for CV files: <runtime_dir>/cv_files/<namespace>/."""
    namespace = _SAFE_NAMESPACE.sub("_", current_namespace()) or "user"
    folder = get_settings().runtime_dir / CV_DIR / namespace
    if create:
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
    return folder


def _write_file(storage_name: str, data: bytes) -> None:
    """Write a new file readable by the app's own user only."""
    path = _user_dir(create=True) / storage_name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)


def _read_file(storage_name: str) -> bytes:
    path = _user_dir() / storage_name
    if not path.is_file():
        raise NotFoundError(f"CV file {storage_name} is missing")
    return path.read_bytes()


def _remove_file(storage_name: str) -> None:
    (_user_dir() / storage_name).unlink(missing_ok=True)


def clean_filename(filename: str) -> str:
    """The name shown for an upload: its last path part, printable characters only, at most
    120 characters. It is display text; files on disk are named by a random id.

    Example: clean_filename("..\\\\..\\\\etc/pass\\x00wd.PDF") → "passwd.PDF"
    """
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C").strip().lstrip(".")
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem.strip():
        return name[:MAX_FILENAME_CHARS]
    return f"{stem.strip()[: MAX_FILENAME_CHARS - len(ext) - 1]}.{ext}"


# ---------------------------------------------------------------- loading own rows


def _document(session: Session, document_id: int) -> CvDocument:
    """One of the current user's CV reviews (other users' ids answer "not found")."""
    row = session.get(CvDocument, document_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError(f"CV document {document_id} not found")
    return row


def _revision(session: Session, revision_id: int) -> CvRevision:
    row = session.get(CvRevision, revision_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError(f"CV revision {revision_id} not found")
    return row


def _suggestion(session: Session, suggestion_id: int) -> CvSuggestion:
    row = session.get(CvSuggestion, suggestion_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError(f"CV suggestion {suggestion_id} not found")
    return row


def _question(session: Session, question_id: int) -> CvTailoringQuestion:
    row = session.get(CvTailoringQuestion, question_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError(f"Tailoring question {question_id} not found")
    return row


def _suggestions(session: Session, document_id: int) -> list[CvSuggestion]:
    query = (
        select(CvSuggestion)
        .where(CvSuggestion.document_id == document_id)
        .where(CvSuggestion.user_id == current_user_id())
        .order_by(CvSuggestion.id)
    )
    return list(session.exec(query).all())


def _revisions(session: Session, document_id: int) -> list[CvRevision]:
    query = (
        select(CvRevision)
        .where(CvRevision.document_id == document_id)
        .where(CvRevision.user_id == current_user_id())
        .order_by(CvRevision.number)
    )
    return list(session.exec(query).all())


def _content(revision: CvRevision) -> CvRevisionContent:
    return CvRevisionContent.model_validate_json(revision.content_json)


def _review_data(document: CvDocument) -> ReviewData:
    return ReviewData.model_validate_json(document.review_json)


def _require_text(document: CvDocument) -> None:
    if document.status != "ok":
        raise NoReadableTextError(f"Document {document.id} has no readable text")


# ---------------------------------------------------------------- building responses


def rubric() -> AtsRubricOut:
    """The checks with their sources and access dates, and the disclaimer."""
    return AtsRubricOut(disclaimer=DISCLAIMER, checks=RUBRIC, sources=list(SOURCES.values()))


def _suggestion_out(row: CvSuggestion) -> CvSuggestionOut:
    return CvSuggestionOut(
        id=row.id,
        document_id=row.document_id,
        key=row.key,
        rubric_id=row.rubric_id,
        category=row.category,
        kind=row.kind,
        source=row.source,
        title=row.title,
        reason=row.reason,
        original_text=row.original_text,
        proposed_text=row.proposed_text,
        finding_key=row.finding_key,
        grounding=CvGrounding.model_validate_json(row.grounding_json),
        status=row.status,
        decided_at=row.decided_at,
    )


def _revision_summary(
    session: Session, row: CvRevision, document: CvDocument
) -> CvRevisionSummaryOut:
    jobs = session.exec(
        select(Job.id)
        .where(Job.user_id == current_user_id())
        .where(Job.cv_revision_id == row.id)
        .order_by(Job.id)
    ).all()
    exported = session.exec(
        select(CvExport.file_type)
        .where(CvExport.revision_id == row.id)
        .where(CvExport.user_id == current_user_id())
        .order_by(CvExport.file_type)
    ).all()
    return CvRevisionSummaryOut(
        id=row.id,
        document_id=row.document_id,
        number=row.number,
        kind=row.kind,
        parent_id=row.parent_id,
        change_note=row.change_note,
        suggestion_id=row.suggestion_id,
        is_head=row.id == document.head_revision_id,
        approved=row.approved,
        approved_at=row.approved_at,
        created_at=row.created_at,
        linked_job_ids=list(jobs),
        exported=list(exported),
    )


def _revision_out(session: Session, row: CvRevision, document: CvDocument) -> CvRevisionOut:
    content = _content(row)
    return CvRevisionOut(
        **_revision_summary(session, row, document).model_dump(),
        content=content,
        text=content.text(),
        contact=content.contact,
        sections=content.sections,
    )


def _document_out(
    session: Session, row: CvDocument, data: ReviewData | None = None
) -> CvDocumentOut:
    data = data or _review_data(row)
    severities = [finding.severity for finding in data.findings]
    approved = session.exec(
        select(CvRevision.id)
        .where(CvRevision.document_id == row.id)
        .where(CvRevision.approved == True)  # noqa: E712 - SQL comparison
        .order_by(CvRevision.approved_at.desc(), CvRevision.id.desc())
    ).first()
    pending = sum(1 for s in _suggestions(session, row.id) if s.status == "pending")
    return CvDocumentOut(
        id=row.id,
        filename=row.filename,
        file_type=row.file_type,
        size_bytes=row.size_bytes,
        status=row.status,
        data_origin=row.data_origin,
        page_count=data.extraction.page_count,
        created_at=row.created_at,
        original_revision_id=row.original_revision_id,
        head_revision_id=row.head_revision_id,
        approved_revision_id=approved,
        findings_blocking=severities.count("blocks_parsing"),
        findings_may_lose_information=severities.count("may_lose_information"),
        findings_cosmetic=severities.count("cosmetic"),
        suggestions_pending=pending,
    )


def _insufficient(data: ReviewData) -> CvInsufficientTextOut | None:
    extraction = data.extraction
    if extraction.status == "ok":
        return None
    pages = extraction.page_count or 1
    image_pages = [page.number for page in extraction.pages if page.image_only]
    if image_pages:
        what = "This PDF is a picture of a CV (a scan or an image export), not text."
    else:
        what = "This file holds almost no text."
    return CvInsufficientTextOut(
        message=f"{what} Its text layer has {extraction.text_chars} characters on {pages} "
        f"page{'s' if pages != 1 else ''}, so a parser has nothing to read and this review "
        "cannot show sections or suggest edits.",
        how_to_fix=HOW_TO_PROVIDE_TEXT,
        text_chars=extraction.text_chars,
        pages=pages,
        image_only_pages=image_pages,
    )


def _review_out(session: Session, document: CvDocument) -> CvReviewOut:
    data = _review_data(document)
    revisions = {row.id: row for row in _revisions(session, document.id)}
    original = revisions.get(document.original_revision_id)
    head = revisions.get(document.head_revision_id)
    extraction = data.extraction
    return CvReviewOut(
        document=_document_out(session, document, data),
        disclaimer=DISCLAIMER,
        insufficient_text=_insufficient(data),
        reading_order=extraction.lines,
        intended_order=extraction.intended(),
        pages=extraction.pages,
        tables=extraction.tables,
        sections_parser=data.sections_parser,
        sections_intended=data.sections_intended,
        measurements=data.measurements,
        findings=data.findings,
        suggestions=[_suggestion_out(row) for row in _suggestions(session, document.id)],
        rubric=rubric(),
        original_revision=_revision_out(session, original, document) if original else None,
        head_revision=_revision_out(session, head, document) if head else None,
    )


# ---------------------------------------------------------------- upload and review


def _suggestion_row(document_id: int, draft: SuggestionDraft) -> CvSuggestion:
    return CvSuggestion(
        user_id=current_user_id(),
        document_id=document_id,
        key=draft.key,
        rubric_id=draft.rubric_id,
        category=draft.category,
        kind=draft.kind,
        source=draft.source,
        title=draft.title,
        reason=draft.reason,
        original_text=draft.original_text,
        proposed_text=draft.proposed_text,
        ops_json=_ops_json(draft.ops),
        finding_key=draft.finding_key,
        grounding_json=draft.grounding.model_dump_json(),
    )


def _ops_json(ops: list[Op]) -> str:
    return json.dumps([op.model_dump(exclude_defaults=True) for op in ops])


def _ops(row: CvSuggestion) -> list[Op]:
    return [Op.model_validate(item) for item in json.loads(row.ops_json)]


def create_review(filename: str, data: bytes, data_origin: str = "upload") -> CvReviewOut:
    """Review an uploaded CV and store it with its original revision and suggested edits.

    Raises:
        DocumentError: not a PDF/DOCX, empty, over 5 MB, content does not match the type,
            damaged, password-protected, too many pages or an oversized archive.
        ReviewLimitError: the user already stores the maximum number of reviews.
    """
    shown_name = clean_filename(filename)
    file_type = validate_upload(shown_name, data)
    extraction = extract_bytes(file_type, data)
    parser, intended = section_reports(extraction)
    measurements = measure(extraction, parser, intended)
    findings = run_checks(extraction, parser, intended, measurements)
    if file_type == "pdf" and extraction.status == "ok":
        findings = locate_findings(data, findings)
    review = ReviewData(
        extraction=extraction,
        sections_parser=parser,
        sections_intended=intended,
        measurements=measurements,
        findings=findings,
    )
    storage_name = f"{uuid.uuid4().hex}.{file_type}"
    user_id = current_user_id()
    try:
        with repo.session_scope() as session:
            stored = session.exec(select(CvDocument.id).where(CvDocument.user_id == user_id)).all()
            if len(stored) >= MAX_DOCUMENTS_PER_USER:
                raise ReviewLimitError(f"User {user_id} has {len(stored)} CV documents")
            _write_file(storage_name, data)
            document = CvDocument(
                user_id=user_id,
                filename=shown_name,
                file_type=file_type,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                storage_name=storage_name,
                data_origin=data_origin,
                status=extraction.status,
                review_json=review.model_dump_json(),
            )
            session.add(document)
            session.flush()
            if extraction.status == "ok":
                content = build_content(extraction)
                original = CvRevision(
                    user_id=user_id,
                    document_id=document.id,
                    number=1,
                    kind="original",
                    content_json=content.model_dump_json(),
                    change_note="As uploaded, in the order a simple parser reads the file.",
                )
                session.add(original)
                session.flush()
                document.original_revision_id = document.head_revision_id = original.id
                for draft in suggest.build_suggestions(extraction, content, findings):
                    session.add(_suggestion_row(document.id, draft))
            session.add(document)
            session.flush()
            result = _review_out(session, document)
    except Exception:
        # Nothing was committed, so no row points at the file: do not keep it.
        _remove_file(storage_name)
        raise
    logger.info(
        "CV review %d created (%s, %d bytes, status %s, %d findings, %d suggestions)",
        result.document.id,
        file_type,
        len(data),
        extraction.status,
        len(findings),
        len(result.suggestions),
    )
    return result


def list_fixtures() -> list[CvFixtureOut]:
    """The committed synthetic sample CVs (for the offline demo)."""
    return [
        CvFixtureOut(
            name=name,
            file_type=ALLOWED_EXTENSIONS[Path(name).suffix],
            title=title,
            description=description,
        )
        for name, (title, description) in FIXTURES.items()
        if (FIXTURE_DIR / name).is_file()
    ]


def create_review_from_fixture(name: str) -> CvReviewOut:
    """Review one of the committed sample CVs. The result is labelled `data_origin="fixture"`.

    Raises:
        NotFoundError: `name` is not one of the fixed sample names.
    """
    if name not in FIXTURES or not (FIXTURE_DIR / name).is_file():
        raise NotFoundError(f"No sample CV named {name!r}")
    return create_review(name, (FIXTURE_DIR / name).read_bytes(), data_origin="fixture")


def list_documents() -> list[CvDocumentOut]:
    """The current user's CV reviews, newest first."""
    with repo.session_scope() as session:
        rows = session.exec(
            select(CvDocument)
            .where(CvDocument.user_id == current_user_id())
            .order_by(CvDocument.created_at.desc(), CvDocument.id.desc())
        ).all()
        return [_document_out(session, row) for row in rows]


def get_review(document_id: int) -> CvReviewOut:
    with repo.session_scope() as session:
        return _review_out(session, _document(session, document_id))


def list_suggestions(document_id: int) -> list[CvSuggestionOut]:
    with repo.session_scope() as session:
        _document(session, document_id)
        return [_suggestion_out(row) for row in _suggestions(session, document_id)]


def list_revisions(document_id: int) -> list[CvRevisionSummaryOut]:
    """Every revision of a CV, oldest (the original) first."""
    with repo.session_scope() as session:
        document = _document(session, document_id)
        return [
            _revision_summary(session, row, document) for row in _revisions(session, document.id)
        ]


def get_revision(revision_id: int) -> CvRevisionOut:
    with repo.session_scope() as session:
        row = _revision(session, revision_id)
        return _revision_out(session, row, _document(session, row.document_id))


# ---------------------------------------------------------------- deciding edits


def _rebuild_head(
    session: Session, document: CvDocument, note: str, suggestion_id: int | None
) -> tuple[CvRevision, bool]:
    """Make the current revision equal "original + every accepted edit".

    Returns the current revision and whether a new one was written. The edits are replayed
    on the original in the order they were accepted (and, within that, in the fixed order
    of app/ats/content.py), so accepting and rejecting in any order gives the same result.
    """
    revisions = _revisions(session, document.id)
    by_id = {row.id: row for row in revisions}
    original, head = by_id[document.original_revision_id], by_id[document.head_revision_id]
    accepted = sorted(
        (row for row in _suggestions(session, document.id) if row.status == "accepted"),
        # Stored times come back without a time zone, fresh ones carry UTC: compare bare.
        key=lambda row: ((row.decided_at or row.created_at).replace(tzinfo=None), row.id),
    )
    content = apply_ops(_content(original), [op for row in accepted for op in _ops(row)])
    content_json = content.model_dump_json()
    if content_json == head.content_json:
        return head, False
    revision = CvRevision(
        user_id=current_user_id(),
        document_id=document.id,
        parent_id=head.id,
        number=max(row.number for row in revisions) + 1,
        kind="derived",
        content_json=content_json,
        applied_json=json.dumps([row.id for row in accepted]),
        change_note=note,
        suggestion_id=suggestion_id,
    )
    session.add(revision)
    session.flush()
    document.head_revision_id = revision.id
    session.add(document)
    return revision, True


def _decision(
    session: Session, document: CvDocument, row: CvSuggestion, revision: CvRevision, created: bool
) -> CvDecisionOut:
    session.flush()
    pending = sum(1 for s in _suggestions(session, document.id) if s.status == "pending")
    return CvDecisionOut(
        suggestion=_suggestion_out(row),
        revision=_revision_out(session, revision, document),
        revision_created=created,
        original_revision_id=document.original_revision_id,
        suggestions_pending=pending,
    )


def decide_suggestion(suggestion_id: int, accept: bool) -> CvDecisionOut:
    """Accept or reject one suggested edit.

    Accepting writes a new revision (the original and every earlier revision stay as they
    are). Rejecting a pending edit changes no content; rejecting an edit that was accepted
    before writes a new revision without it. A new revision is never approved: an approval
    belongs to the revision that was reviewed.

    Raises:
        NotFoundError: the suggestion does not exist or belongs to someone else.
    """
    with repo.session_scope() as session:
        row = _suggestion(session, suggestion_id)
        document = _document(session, row.document_id)
        _require_text(document)
        new_status = "accepted" if accept else "rejected"
        was_accepted = row.status == "accepted"
        head = _revision(session, document.head_revision_id)
        if row.status == new_status:
            return _decision(session, document, row, head, created=False)
        row.status = new_status
        row.decided_at = utc_now()
        session.add(row)
        session.flush()
        created = False
        if accept or was_accepted:
            note = f"{'Accepted' if accept else 'Withdrawn'}: {row.title}"
            head, created = _rebuild_head(session, document, note, row.id)
        return _decision(session, document, row, head, created)


def _approved_texts(session: Session, document: CvDocument) -> list[str]:
    """The user's approved facts as text: the CV's own content plus confirmed facts."""
    data = _review_data(document)
    original = _revision(session, document.original_revision_id)
    confirmed = [fact.text for fact in store.list_facts().values()]
    return [data.extraction.full_text(), _content(original).text(), *confirmed]


def _upsert_suggestion(
    session: Session, document: CvDocument, draft: SuggestionDraft
) -> tuple[CvSuggestion, bool]:
    """Store a draft, replacing an earlier suggestion with the same key. Returns the row
    and whether an accepted edit was replaced (the current revision must then be rebuilt)."""
    existing = next((s for s in _suggestions(session, document.id) if s.key == draft.key), None)
    if existing is None:
        row = _suggestion_row(document.id, draft)
        session.add(row)
        session.flush()
        return row, False
    was_accepted = existing.status == "accepted"
    fresh = _suggestion_row(document.id, draft)
    for column in ("title", "reason", "original_text", "proposed_text", "ops_json", "source",
                   "grounding_json", "rubric_id", "category", "kind"):  # fmt: skip
        setattr(existing, column, getattr(fresh, column))
    existing.status, existing.decided_at = "pending", None
    session.add(existing)
    session.flush()
    return existing, was_accepted


def propose_wording(document_id: int, block_id: str, text: str) -> CvSuggestionOut:
    """Store the user's own wording for one block as a pending edit, if it passes the fact
    check. Ordinary new words are allowed and listed in `grounding.new_words`.

    Raises:
        NotFoundError: unknown document or block.
        InvalidInputError: the text adds a figure, date, name or skill that is in neither
            the CV nor a confirmed fact (`fields["text"]` lists them), or changes nothing.
    """
    with repo.session_scope() as session:
        document = _document(session, document_id)
        _require_text(document)
        head = _content(_revision(session, document.head_revision_id))
        draft = suggest.wording_draft(head, block_id, text, _approved_texts(session, document))
        if draft is None:
            raise NotFoundError(f"Block {block_id!r} not found in document {document_id}")
        if draft.proposed_text == draft.original_text:
            raise InvalidInputError({"text": "This is the same as the current text."})
        if draft.grounding.status == "rejected":
            listed = ", ".join(f"'{item}'" for item in draft.grounding.unsupported[:8])
            raise InvalidInputError(
                {
                    "text": f"Not in your CV or your confirmed facts: {listed}. A reworded "
                    "line may not add figures, dates, names or skills. If this is real "
                    "experience, add it to your confirmed facts first."
                }
            )
        row, replaced_accepted = _upsert_suggestion(session, document, draft)
        if replaced_accepted:
            _rebuild_head(session, document, f"Withdrawn: {row.title}", row.id)
        return _suggestion_out(row)


# ---------------------------------------------------------------- tailoring to a job


def _question_out(row: CvTailoringQuestion) -> CvTailoringQuestionOut:
    return CvTailoringQuestionOut(
        id=row.id,
        document_id=row.document_id,
        job_id=row.job_id,
        term=row.term,
        question=f"The posting names {row.term}; your CV does not. Do you have experience "
        f"with {row.term}? Confirm to add it to your skills, or say no to leave it out.",
        status=row.status,
        suggestion_id=row.suggestion_id,
        answered_at=row.answered_at,
    )


def _questions(session: Session, document_id: int, job_id: int) -> list[CvTailoringQuestion]:
    query = (
        select(CvTailoringQuestion)
        .where(CvTailoringQuestion.document_id == document_id)
        .where(CvTailoringQuestion.job_id == job_id)
        .where(CvTailoringQuestion.user_id == current_user_id())
        .order_by(CvTailoringQuestion.id)
    )
    return list(session.exec(query).all())


def _skill_suggestion(
    session: Session, document: CvDocument, term: str, job: Job
) -> tuple[CvSuggestion | None, bool]:
    """The pending "add this skill" edit for a confirmed term (None if the fact check fails)."""
    data = _review_data(document)
    head = _content(_revision(session, document.head_revision_id))
    draft = suggest.skill_draft(
        head,
        term,
        job.title,
        document_language(data.extraction.lines),
        _approved_texts(session, document),
    )
    if draft.grounding.status == "rejected":
        return None, False
    existing = next((s for s in _suggestions(session, document.id) if s.key == draft.key), None)
    if existing is not None and existing.status != "rejected":
        return existing, False
    return _upsert_suggestion(session, document, draft)


def tailor_to_job(document_id: int, job_id: int) -> CvTailoringOut:
    """Compare the CV with a job the user saved and ask about each skill the CV lacks.

    Nothing is added to the CV here. A skill found only in facts the user confirmed earlier
    becomes a pending edit; a skill found nowhere becomes an open question.

    Raises:
        NotFoundError: the document or the job does not exist or belongs to someone else.
    """
    with repo.session_scope() as session:
        document = _document(session, document_id)
        _require_text(document)
        job = repo.get_job(session, job_id)
        text = posting_text(job.raw_text, job.posting_json)
        terms = job_terms(text)
        head = _content(_revision(session, document.head_revision_id))
        confirmed = [fact.text for fact in store.list_facts().values()]
        cv_text = f"{_review_data(document).extraction.full_text()}\n{head.text()}"
        split = split_terms(terms, cv_text, confirmed)
        existing = {row.term: row for row in _questions(session, document.id, job.id)}
        for term in split["absent"]:
            if term not in existing:
                session.add(
                    CvTailoringQuestion(
                        user_id=current_user_id(), document_id=document.id, job_id=job.id, term=term
                    )
                )
        for term in split["confirmed"]:
            _skill_suggestion(session, document, term, job)
        session.flush()
        if not text.strip():
            note = "This job has no posting text saved, so there is nothing to compare."
        else:
            note = (
                f"Compared a fixed list of skill terms: the posting names {len(terms)} of "
                f"them, {len(split['in_cv'])} are in your CV. A term outside the list is not "
                "found, and wording that means the same thing is not matched. This is about "
                "this one job, not about whether your file can be parsed."
            )
        return CvTailoringOut(
            document_id=document.id,
            job_id=job.id,
            job_title=job.title,
            job_company=job.company,
            terms_source="posting_text" if text.strip() else "none",
            terms_found=terms,
            in_cv=split["in_cv"],
            confirmed_earlier=split["confirmed"],
            questions=[_question_out(row) for row in _questions(session, document.id, job.id)],
            note=note,
        )


def answer_question(
    question_id: int, has_experience: bool, detail: str = ""
) -> CvTailoringAnswerOut:
    """Record the user's answer to "do you have experience with X?".

    Yes: the answer is saved as a confirmed fact (memory store) and a pending edit "add X to
    your skills" is created, which the user can still reject. No: nothing is added; an edit
    from an earlier "yes" is withdrawn and its fact removed.

    Raises:
        NotFoundError: the question does not exist or belongs to someone else.
        InvalidInputError: `detail` breaks the rules for stored facts.
    """
    with repo.session_scope() as session:
        question = _question(session, question_id)
        document = _document(session, question.document_id)
        job = repo.get_job(session, question.job_id)
        new_status = "confirmed" if has_experience else "denied"
        suggestion = (
            session.get(CvSuggestion, question.suggestion_id) if question.suggestion_id else None
        )
        if question.status == new_status:
            return CvTailoringAnswerOut(
                question=_question_out(question),
                suggestion=_suggestion_out(suggestion) if suggestion and has_experience else None,
            )
        fact_saved = False
        if has_experience:
            fact_text = f"Has experience with {question.term}."
            if detail.strip():
                fact_text = f"{fact_text} {' '.join(detail.split())}"
            question.fact_key = store.add_fact(Fact(text=fact_text, job_id=job.id))
            fact_saved = True
            suggestion, _replaced = _skill_suggestion(session, document, question.term, job)
            question.suggestion_id = suggestion.id if suggestion else None
        else:
            if question.fact_key:
                store.delete_fact(question.fact_key)
                question.fact_key = None
            if suggestion is not None and suggestion.status != "rejected":
                was_accepted = suggestion.status == "accepted"
                suggestion.status, suggestion.decided_at = "rejected", utc_now()
                session.add(suggestion)
                session.flush()
                if was_accepted:
                    _rebuild_head(
                        session, document, f"Withdrawn: {suggestion.title}", suggestion.id
                    )
            suggestion = None
        question.status, question.answered_at = new_status, utc_now()
        session.add(question)
        session.flush()
        return CvTailoringAnswerOut(
            question=_question_out(question),
            suggestion=_suggestion_out(suggestion) if suggestion else None,
            fact_saved=fact_saved,
        )


# ---------------------------------------------------------------- approve, export, link


def approve_revision(revision_id: int) -> CvRevisionOut:
    """Mark one revision as reviewed and approved by the user. Later edits create a new
    revision, which is not approved until the user approves it too.

    Raises:
        NotFoundError: the revision does not exist or belongs to someone else.
        NoReadableTextError: the file has no text to approve.
    """
    with repo.session_scope() as session:
        row = _revision(session, revision_id)
        document = _document(session, row.document_id)
        _require_text(document)
        if not row.approved:
            row.approved, row.approved_at = True, utc_now()
            session.add(row)
            session.flush()
        return _revision_out(session, row, document)


def _export_name(content: CvRevisionContent, file_type: FileType) -> str:
    """E.g. "Mira_Solberg_CV.pdf": ASCII letters, digits and underscores only."""
    name = unicodedata.normalize("NFKD", content.contact.name or "")
    words = [re.sub(r"[^A-Za-z0-9]", "", word) for word in name.split()]
    stem = "_".join(word for word in words if word)[:60]
    return f"{stem + '_' if stem else ''}CV.{file_type}"


def _not_applied(session: Session, document: CvDocument, revision: CvRevision) -> list[str]:
    """Parseability edits that are not part of this revision."""
    applied = set(json.loads(revision.applied_json))
    return [
        row.title
        for row in _suggestions(session, document.id)
        if row.category == "parseability" and row.id not in applied
    ]


def _export_report(
    session: Session, document: CvDocument, revision: CvRevision, exports: list[CvExport]
) -> CvExportReportOut:
    content = _content(revision)
    files = []
    for row in sorted(exports, key=lambda item: item.file_type):
        files.append(
            CvExportFileOut(
                file_type=row.file_type,
                file_name=_export_name(content, row.file_type),
                size_bytes=row.size_bytes,
                sha256=row.sha256,
                download_path=f"/api/v1/ats/revisions/{revision.id}/exports/{row.file_type}",
                verification=CvExportVerification.model_validate_json(row.verification_json),
            )
        )
    passed = bool(files) and all(item.verification.passed for item in files)
    parts = [
        f"{item.file_type.upper()}: {item.verification.lines_in_order} of "
        f"{item.verification.lines_total} lines in order, {item.verification.facts_found} of "
        f"{item.verification.facts_total} approved facts found, "
        f"{item.verification.blocking_after} findings that block parsing "
        f"({item.verification.blocking_before} in the upload)"
        for item in files
    ]
    return CvExportReportOut(
        revision_id=revision.id,
        document_id=document.id,
        passed=passed,
        files=files,
        not_applied=_not_applied(session, document, revision),
        summary="Re-read both exported files. " + "; ".join(parts) + ".",
        # Stored in UTC; SQLite hands it back without a zone, so say which one it is.
        created_at=max(row.created_at.replace(tzinfo=UTC) for row in exports),
    )


def export_revision(revision_id: int) -> CvExportReportOut:
    """Write the approved revision as DOCX and PDF, re-read both files and store the files
    with their verification reports.

    Raises:
        NotFoundError: the revision does not exist or belongs to someone else.
        RevisionNotApprovedError: the revision was not approved.
    """
    with repo.session_scope() as session:
        revision = _revision(session, revision_id)
        document = _document(session, revision.document_id)
        _require_text(document)
        if not revision.approved:
            raise RevisionNotApprovedError(f"Revision {revision_id} is not approved")
        data = _review_data(document)
        content = _content(revision)
        blocking = sum(1 for f in data.findings if f.severity == "blocks_parsing")
        existing = {
            row.file_type: row
            for row in session.exec(
                select(CvExport)
                .where(CvExport.revision_id == revision.id)
                .where(CvExport.user_id == current_user_id())
            ).all()
        }
        stem = Path(document.storage_name).stem
        rows = []
        for file_type in ("docx", "pdf"):
            file_bytes = render(content, file_type)
            report = verify_export(content, file_type, file_bytes, data.measurements, blocking)
            storage_name = f"{stem}.r{revision.id}.export.{file_type}"
            _write_file(storage_name, file_bytes)
            row = existing.get(file_type) or CvExport(
                user_id=current_user_id(),
                document_id=document.id,
                revision_id=revision.id,
                file_type=file_type,
                storage_name=storage_name,
                size_bytes=0,
                sha256="",
                verification_json="{}",
            )
            row.storage_name, row.size_bytes, row.sha256 = (
                storage_name,
                len(file_bytes),
                report.sha256,
            )
            row.verification_json = report.model_dump_json()
            row.created_at = utc_now()
            session.add(row)
            rows.append(row)
        session.flush()
        result = _export_report(session, document, revision, rows)
    logger.info(
        "CV revision %d exported (passed=%s, %d edits not applied)",
        revision_id,
        result.passed,
        len(result.not_applied),
    )
    return result


def _exports(session: Session, revision_id: int) -> list[CvExport]:
    return list(
        session.exec(
            select(CvExport)
            .where(CvExport.revision_id == revision_id)
            .where(CvExport.user_id == current_user_id())
        ).all()
    )


def get_export_report(revision_id: int) -> CvExportReportOut:
    """The stored verification of a revision's exports.

    Raises:
        NotFoundError: unknown revision, or it has not been exported yet.
    """
    with repo.session_scope() as session:
        revision = _revision(session, revision_id)
        document = _document(session, revision.document_id)
        exports = _exports(session, revision.id)
        if not exports:
            raise NotFoundError(f"Revision {revision_id} has no export")
        return _export_report(session, document, revision, exports)


def export_file(revision_id: int, file_type: FileType) -> tuple[bytes, str, str]:
    """(bytes, file name, media type) of a stored export: exactly the file that was verified.

    Raises:
        NotFoundError: unknown revision, not exported yet, or the stored file is not the
            verified one any more.
    """
    with repo.session_scope() as session:
        revision = _revision(session, revision_id)
        row = next((e for e in _exports(session, revision.id) if e.file_type == file_type), None)
        if row is None:
            raise NotFoundError(f"Revision {revision_id} has no {file_type} export")
        data = _read_file(row.storage_name)
        if hashlib.sha256(data).hexdigest() != row.sha256:
            raise NotFoundError(f"Export {row.id} does not match its verified checksum")
        return data, _export_name(_content(revision), file_type), MIME[file_type]


def _download_name(filename: str, file_type: str) -> str:
    """The uploaded name for a download header: ASCII letters, digits, "-", "_" and "." only."""
    stem = unicodedata.normalize("NFKD", filename).rsplit(".", 1)[0]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:80]
    return f"{stem or 'CV'}.{file_type}"


def original_pdf(document_id: int) -> tuple[bytes, str]:
    """(bytes, file name) of the user's own uploaded PDF, exactly as uploaded.

    For the page preview in CV Studio. Word files have no fixed pages to preview.

    Raises:
        NotFoundError: another user's or an unknown document, a Word file, or a stored file
            that no longer matches the upload's checksum.
    """
    with repo.session_scope() as session:
        document = _document(session, document_id)
        if document.file_type != "pdf":
            raise NotFoundError(f"CV document {document_id} is not a PDF")
        data = _read_file(document.storage_name)
        if hashlib.sha256(data).hexdigest() != document.sha256:
            raise NotFoundError(f"CV document {document_id} does not match its checksum")
        return data, _download_name(document.filename, "pdf")


def _link_out(session: Session, job: Job) -> CvJobLinkOut:
    revision = session.get(CvRevision, job.cv_revision_id) if job.cv_revision_id else None
    own = revision is not None and revision.user_id == current_user_id()
    return CvJobLinkOut(
        job_id=job.id,
        job_title=job.title,
        job_company=job.company,
        cv_revision_id=job.cv_revision_id,
        document_id=revision.document_id if own else None,
        revision_approved=bool(own and revision.approved),
    )


def link_revision_to_job(revision_id: int, job_id: int) -> CvJobLinkOut:
    """Record on a board card which CV revision was tailored for it (`Job.cv_revision_id`).

    Only the user's original upload or a revision they approved can be linked: a card must
    not point at edits nobody reviewed.

    Raises:
        NotFoundError: the revision or the job does not exist or belongs to someone else.
        RevisionNotApprovedError: an edited revision that was not approved.
    """
    with repo.session_scope() as session:
        revision = _revision(session, revision_id)
        repo.get_job(session, job_id)  # someone else's job answers 404 before anything else
        if revision.kind != "original" and not revision.approved:
            raise RevisionNotApprovedError(
                f"Revision {revision_id} is not approved",
                user_message=(
                    "Approve this revision first. A job card can point at your original CV or "
                    "at a revision you reviewed and approved."
                ),
            )
        job = repo.update_job(session, job_id, cv_revision_id=revision.id)
        return _link_out(session, job)


def unlink_job(job_id: int) -> CvJobLinkOut:
    """Remove the CV revision from a board card."""
    with repo.session_scope() as session:
        job = repo.update_job(session, job_id, cv_revision_id=None)
        return _link_out(session, job)


def get_job_link(job_id: int) -> CvJobLinkOut:
    """Which CV revision a board card points at (None if none)."""
    with repo.session_scope() as session:
        return _link_out(session, repo.get_job(session, job_id))


# ---------------------------------------------------------------- deleting


def _delete_rows(session: Session, document_ids: list[int]) -> list[str]:
    """Delete every row of the given documents of the current user. Returns their files."""
    user_id = current_user_id()
    files: list[str] = []
    revision_ids: list[int] = []
    for model in (CvExport, CvTailoringQuestion, CvSuggestion, CvRevision):
        rows = session.exec(
            select(model).where(model.user_id == user_id).where(model.document_id.in_(document_ids))
        ).all()
        for row in rows:
            if isinstance(row, CvExport):
                files.append(row.storage_name)
            if isinstance(row, CvRevision):
                revision_ids.append(row.id)
            session.delete(row)
    for document in session.exec(
        select(CvDocument)
        .where(CvDocument.user_id == user_id)
        .where(CvDocument.id.in_(document_ids))
    ).all():
        files.append(document.storage_name)
        session.delete(document)
    if revision_ids:
        for job in session.exec(
            select(Job).where(Job.user_id == user_id).where(Job.cv_revision_id.in_(revision_ids))
        ).all():
            job.cv_revision_id = None  # the card stays; it just no longer points at a CV
            session.add(job)
    return files


def delete_document(document_id: int) -> None:
    """Delete a CV review: the uploaded file, its revisions, edits, questions and exports.
    Board cards that pointed at one of its revisions are kept and unlinked. Facts the user
    confirmed stay in their memory (they can be removed on the "What I know about you" page).

    Raises:
        NotFoundError: the document does not exist or belongs to someone else.
    """
    with repo.session_scope() as session:
        _document(session, document_id)
        files = _delete_rows(session, [document_id])
    for name in files:
        _remove_file(name)
    logger.info("CV review %d deleted (%d files)", document_id, len(files))


def delete_all_for_current_user() -> None:
    """ "Delete all my data": every CV review row of the current user and their file folder."""
    with repo.session_scope() as session:
        ids = session.exec(
            select(CvDocument.id).where(CvDocument.user_id == current_user_id())
        ).all()
        if ids:
            _delete_rows(session, list(ids))
    folder = _user_dir()
    if folder.is_dir():
        shutil.rmtree(folder)
    logger.info("All CV review data of user %d deleted (%d reviews)", current_user_id(), len(ids))
