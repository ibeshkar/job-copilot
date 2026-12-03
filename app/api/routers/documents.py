# What: knowledge-base endpoints: upload a CV or reference documents, list them, delete one,
#       load the demo documents, and compare the list with the search index.
# Why: uploads are untrusted and embedding them costs money. The request size is bounded
#      before the body is parsed, each file is read up to the limit only, names are reduced
#      to plain file names and contents are checked before a parser sees them
#      (app/services/documents.py); the indexing runs as a background run with one progress
#      line per file. A document id of another user answers 404.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's documents and onboarding pages.

from datetime import datetime

from fastapi import APIRouter, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from starlette.datastructures import UploadFile

from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.run_helpers import IdempotencyKey, launch
from app.config import MAX_FILES_PER_UPLOAD, MAX_UPLOAD_BYTES
from app.services import documents, runs
from app.services.conflicts import PayloadTooLargeError
from app.services.workspace import require_ai

router = APIRouter(prefix="/documents", tags=["documents"])

# Every file at its limit plus room for the multipart framing.
MAX_REQUEST_BYTES = MAX_FILES_PER_UPLOAD * MAX_UPLOAD_BYTES + 1024 * 1024
FILES_FIELD = "files"

_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": [FILES_FIELD],
                    "properties": {
                        FILES_FIELD: {
                            "type": "array",
                            "maxItems": MAX_FILES_PER_UPLOAD,
                            "items": {"type": "string", "format": "binary"},
                            "description": "PDF, DOCX, MD or TXT files, 5 MB each at most.",
                        }
                    },
                }
            }
        },
    }
}


class DocumentOut(BaseModel):
    id: int
    filename: str
    doc_type: str  # cv | project | brag_doc | letter | certificate | other
    chunk_count: int
    uploaded_at: datetime | None = None


class UploadLimits(BaseModel):
    max_bytes: int
    max_files: int
    extensions: list[str]


class DocumentList(BaseModel):
    documents: list[DocumentOut]
    total_chunks: int
    limits: UploadLimits


class IndexStatusOut(BaseModel):
    """Whether the search index holds what the list says. `indexed_chunks` and `in_sync`
    are null when the index can't be read (no model key configured). `latest_run` is the
    newest upload run, so a reopened page shows its progress or its per-file errors."""

    documents: int
    chunks: int
    indexed_chunks: int | None = None
    in_sync: bool | None = None
    latest_run: RunOut | None = None


def _list() -> DocumentList:
    rows = documents.list_documents()
    return DocumentList(
        documents=[DocumentOut(**vars(row)) for row in rows],
        total_chunks=sum(row.chunk_count for row in rows),
        limits=UploadLimits(**documents.upload_limits()),
    )


@router.get("")
def list_documents(_user: CurrentUser) -> DocumentList:
    return _list()


def _start_upload(raw: list[tuple[str | None, bytes, bool]], key: str | None) -> RunOut:
    def check() -> list[documents.Upload]:
        require_ai()
        return documents.prepare(raw)

    return launch("ingest_documents", documents.DOCUMENTS_SUBJECT, key, check, documents.run_ingest)


@router.post("", status_code=status.HTTP_202_ACCEPTED, openapi_extra=_UPLOAD_BODY)
async def upload_documents(
    request: Request, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Upload documents (multipart field `files`) and index them as a background run.

    On success the run's `result` is the upload report: `added` ({file name: chunks}) and
    `errors` ({file name: message}). One bad file doesn't stop the others; the run fails
    only if no file could be added. Uploading a file name again replaces the old version.
    """
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_REQUEST_BYTES:
        megabytes = MAX_UPLOAD_BYTES // (1024 * 1024)
        raise PayloadTooLargeError(
            "Upload request too large or without a length",
            user_message=(
                f"That upload is too large. Send at most {MAX_FILES_PER_UPLOAD} files of "
                f"{megabytes} MB each."
            ),
        )
    raw: list[tuple[str | None, bytes, bool]] = []
    async with request.form(max_files=MAX_FILES_PER_UPLOAD + 1, max_fields=10) as form:
        for name, part in form.multi_items():
            if name != FILES_FIELD or not isinstance(part, UploadFile):
                continue
            data = await part.read(MAX_UPLOAD_BYTES + 1)
            too_large = len(data) > MAX_UPLOAD_BYTES
            raw.append((part.filename, b"" if too_large else data, too_large))
    return await run_in_threadpool(_start_upload, raw, idempotency_key)


@router.post("/demo", status_code=status.HTTP_202_ACCEPTED)
def load_demo_documents(_user: CurrentUser, idempotency_key: IdempotencyKey = None) -> RunOut:
    """Add the demo persona's documents (a CV, project notes, a brag doc) as a run."""
    return launch(
        "demo_documents",
        documents.DOCUMENTS_SUBJECT,
        idempotency_key,
        require_ai,
        lambda _checked, progress: documents.run_demo_documents(progress),
        join_active=True,
    )


@router.get("/index")
def index_status(_user: CurrentUser) -> IndexStatusOut:
    """Re-index status: the document list against the search index, and the newest upload
    run. Reading it never calls a model."""
    state = documents.index_status()
    latest = runs.latest(documents.DOCUMENTS_SUBJECT)
    return IndexStatusOut(**vars(state), latest_run=RunOut.of(latest) if latest else None)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, _user: CurrentUser) -> Response:
    """Remove a document and its chunks from the knowledge base."""
    documents.delete_document(document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
