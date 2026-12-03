# What: document uploads for the web API: safe file names, a look at what each file really
#       is before it is parsed, adding the files to the knowledge base as one background
#       action with a line of progress per file, the list with ids, deleting by id, and
#       whether the search index matches the list.
# Why: an upload is untrusted bytes with an untrusted name. The name is only ever a label
#      (files are never written to disk under it), but it is shown in citations and stored,
#      so it is reduced to a plain name first. The size limit is enforced while reading, and
#      a .docx is checked as a zip archive before the Word parser sees it. Embedding the
#      chunks calls a model, so the work runs in the background and reports per file.
# Used by: app/api/routers/documents.py, app/api/routers/profile.py (demo persona), tests.

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath

from sqlmodel import select

from app.config import MAX_FILES_PER_UPLOAD, MAX_UPLOAD_BYTES, UPLOAD_EXTENSIONS
from app.db import repo
from app.db.models import Document
from app.identity import current_user_id
from app.rag import ingest
from app.services import my_data, onboarding
from app.services.applications import ProgressFn
from app.services.conflicts import error_for_message
from app.services.workspace_views import aware
from app.utils.errors import DocumentError, InvalidInputError, NotFoundError
from app.validation.validators import clean_line

DOCUMENTS_SUBJECT = "documents"  # the run subject: one upload is indexed at a time
MAX_FILENAME_CHARS = 120
MAX_DOCX_UNPACKED_BYTES = 40 * 1024 * 1024  # a .docx that unpacks to more is refused
_UNSAFE = re.compile(r"[^\w .()+\-]", re.UNICODE)
_DOCX_PARTS = ("[Content_Types].xml", "word/document.xml")


def upload_limits() -> dict[str, object]:
    """The limits the upload form shows and the server enforces."""
    return {
        "max_bytes": MAX_UPLOAD_BYTES,
        "max_files": MAX_FILES_PER_UPLOAD,
        "extensions": list(UPLOAD_EXTENSIONS),
    }


def safe_filename(name: str | None) -> str:
    """A plain file name made from what the browser sent: no folders, no control or special
    characters, at most MAX_FILENAME_CHARS characters, the extension kept in lower case.

    Example: "../../etc/My CV (final).PDF" → "My CV (final).pdf"; "" → "document".
    """
    text = unicodedata.normalize("NFC", clean_line(name)).replace("\\", "/")
    base = _UNSAFE.sub("_", PurePosixPath(text).name).strip()
    stem, dot, ext = base.rpartition(".")
    if not dot:  # no extension at all
        stem, ext = base, ""
    ext = f".{ext.lower()}" if ext else ""
    stem = stem.strip(" .")[: MAX_FILENAME_CHARS - len(ext)].strip(" .") or "document"
    return f"{stem}{ext}"


def _docx_problem(data: bytes) -> str | None:
    """Why these bytes are not a Word document worth parsing (None if they look fine)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            unpacked = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, OSError, ValueError):
        return "isn't a readable Word file. Is it damaged?"
    if not all(part in names for part in _DOCX_PARTS):
        return "isn't really a Word (.docx) file. Is it renamed?"
    if unpacked > MAX_DOCX_UNPACKED_BYTES:
        return "is too large once unpacked."
    return None


def sniff(filename: str, data: bytes) -> None:
    """Check what a file really is, before any parser reads it.

    Raises:
        DocumentError: wrong extension, empty, too large, or the content doesn't match the
            extension (a renamed file, a zip that is not a Word document).
    """
    ext = PurePosixPath(filename).suffix.lower()
    if ext not in UPLOAD_EXTENSIONS:
        raise DocumentError(
            f"Unsupported type: {ext or 'none'}",
            user_message=f"{filename}: use PDF, DOCX, TXT or MD files.",
        )
    if not data:
        raise DocumentError("Empty upload", user_message=f"{filename} is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise DocumentError(
            "Upload too large",
            user_message=f"{filename} is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )
    if ext == ".docx" and data.startswith(b"PK") and (problem := _docx_problem(data)):
        raise DocumentError("Bad docx", user_message=f"{filename} {problem}")
    # The magic bytes of .pdf/.docx and binary data in text files are checked by
    # `ingest.load_text`, together with "no readable text".


@dataclass
class Upload:
    """One file of an upload, with a safe name. `problem` is set if it was refused already
    (too large to read, bad type) and then `data` is empty."""

    filename: str
    data: bytes = b""
    problem: str = ""


def prepare(files: list[tuple[str | None, bytes, bool]]) -> list[Upload]:
    """Give each uploaded file a safe, unique name and check what it is.

    Args:
        files: (name from the browser, bytes read, whether reading stopped at the limit).

    Raises:
        InvalidInputError: no file at all, or more than MAX_FILES_PER_UPLOAD.
    """
    if not files:
        raise InvalidInputError({"files": "Please choose at least one file."})
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise InvalidInputError(
            {"files": f"Please upload at most {MAX_FILES_PER_UPLOAD} files at once."}
        )
    uploads: list[Upload] = []
    taken: set[str] = set()
    for raw_name, data, truncated in files:
        name = safe_filename(raw_name)
        stem, dot, ext = name.rpartition(".")
        counter = 2
        while name.lower() in taken:  # two files that end up with the same name
            name = f"{stem}-{counter}{dot}{ext}" if dot else f"{name}-{counter}"
            counter += 1
        taken.add(name.lower())
        if truncated:
            megabytes = MAX_UPLOAD_BYTES // (1024 * 1024)
            uploads.append(Upload(name, problem=f"{name} is larger than {megabytes} MB."))
            continue
        try:
            sniff(name, data)
        except DocumentError as exc:
            uploads.append(Upload(name, problem=exc.user_message))
            continue
        uploads.append(Upload(name, data))
    return uploads


@dataclass
class IngestOutcome:
    """What an upload run reports; stored as the run's result.

    `ok` is False only when no file could be added: the run then counts as failed.
    """

    ok: bool = True
    added: dict[str, int] = field(default_factory=dict)  # file name → chunks
    errors: dict[str, str] = field(default_factory=dict)  # file name → friendly message
    message: str = ""
    code: str = ""
    retryable: bool = False


def _outcome(added: dict[str, int], errors: dict[str, str]) -> IngestOutcome:
    if added or not errors:
        return IngestOutcome(added=added, errors=errors)
    first = next(iter(errors.values()))
    known = error_for_message(first)
    unknown = known.code == "action_failed"
    return IngestOutcome(
        ok=False,
        added=added,
        errors=errors,
        message=first if len(errors) == 1 else f"None of the {len(errors)} files could be added.",
        code=DocumentError.code if unknown else known.code,
        retryable=False if unknown else known.retryable,
    )


def run_ingest(uploads: list[Upload], on_progress: ProgressFn) -> IngestOutcome:
    """Add the prepared files to the current user's knowledge base, one after the other.

    A bad file doesn't stop the others. Re-uploading a file name replaces its old chunks.
    """
    added: dict[str, int] = {}
    errors: dict[str, str] = {u.filename: u.problem for u in uploads if u.problem}
    for upload in uploads:
        if upload.problem:
            on_progress(f"Skipped {upload.filename}")
            continue
        on_progress(f"Reading and indexing {upload.filename}…")
        report = onboarding.add_documents([(upload.filename, upload.data)])
        added.update(report.added)
        errors.update(report.errors)
        if upload.filename in report.added:
            on_progress(f"Added {upload.filename} ({report.added[upload.filename]} chunks)")
        else:
            on_progress(f"Couldn't add {upload.filename}")
    return _outcome(added, errors)


def run_demo_documents(on_progress: ProgressFn) -> IngestOutcome:
    """Add the demo persona's documents (CV, project notes, brag doc)."""
    on_progress("Reading and indexing the demo documents…")
    report = onboarding.load_demo_documents()
    on_progress(f"Added {len(report.added)} demo document(s)")
    return _outcome(dict(report.added), dict(report.errors))


def run_demo_persona(on_progress: ProgressFn) -> IngestOutcome:
    """Quick start: fill in whatever is missing with the demo persona. A saved profile is
    kept, and documents are only added to an empty knowledge base."""
    on_progress("Setting up the demo persona…")
    report = onboarding.use_demo_persona()
    on_progress(f"Demo persona ready ({len(report.added)} document(s) added)")
    return _outcome(dict(report.added), dict(report.errors))


# ---------------------------------------------------------------- list, delete, index


@dataclass
class DocumentInfo:
    """One file in the current user's knowledge base."""

    id: int
    filename: str
    doc_type: str
    chunk_count: int
    uploaded_at: datetime | None


def list_documents() -> list[DocumentInfo]:
    """The current user's documents, sorted by file name."""
    with repo.session_scope() as session:
        rows = repo.list_documents(session)
    return [
        DocumentInfo(r.id, r.filename, r.doc_type, r.chunk_count, aware(r.uploaded_at))
        for r in rows
    ]


def delete_document(document_id: int) -> int:
    """Remove one of the current user's documents and its chunks. Returns the chunks removed.

    Raises:
        NotFoundError: no such document for this user.
    """
    with repo.session_scope() as session:
        row = session.exec(
            select(Document).where(
                Document.id == document_id, Document.user_id == current_user_id()
            )
        ).first()
    if row is None:
        raise NotFoundError(f"Document {document_id} not found")
    return my_data.delete_document(row.filename)


@dataclass
class IndexStatus:
    """Whether the search index holds what the document list says.

    `indexed_chunks` and `in_sync` are None when the index can't be read (no model key).
    """

    documents: int
    chunks: int
    indexed_chunks: int | None = None
    in_sync: bool | None = None


def index_status() -> IndexStatus:
    """Compare the document list with the search index. Costs nothing: no embedding call."""
    chunks, documents = onboarding.knowledge_base_summary()
    try:
        indexed = ingest.count_chunks()
    except Exception:  # no key, or the index can't be opened: the list itself still works
        return IndexStatus(documents, chunks)
    return IndexStatus(documents, chunks, indexed, indexed == chunks)
