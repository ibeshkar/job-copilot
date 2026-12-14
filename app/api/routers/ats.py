# What: the "ATS CV review" endpoints: upload a CV and get the review, read reviews and
#       revisions, accept or reject single edits, tailor to a saved job by answering
#       questions, approve, export with a verification report, link a revision to a board
#       card, delete.
# Why: the web app talks to the CV review only through these typed endpoints. Identity comes
#      from the session (`CurrentUser`); a document, revision, suggestion, question or job of
#      another user answers 404. Text in the responses comes from an uploaded file or a job
#      posting: it is plain text for the client to render as text, never as HTML.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's "ATS CV review" page.
#
# Every operation here is local CPU work measured in tens of milliseconds (no model, no
# network), so the endpoints answer directly instead of starting a background run.

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, status
from fastapi.routing import APIRoute

from app.api.deps import CurrentUser
from app.ats import service
from app.ats.export import DOCX_MIME, PDF_MIME
from app.ats.extract import MAX_FILE_BYTES
from app.ats.schema import FileType
from app.ats.views import (
    AtsRubricOut,
    CvDecisionOut,
    CvDocumentOut,
    CvExportReportOut,
    CvFixtureOut,
    CvFixtureRequest,
    CvJobLinkOut,
    CvJobLinkRequest,
    CvReviewOut,
    CvRevisionOut,
    CvRevisionSummaryOut,
    CvSuggestionOut,
    CvTailoringAnswerOut,
    CvTailoringAnswerRequest,
    CvTailoringOut,
    CvTailoringRequest,
    CvWordingRequest,
)

# The largest request body accepted by the upload endpoint: the 5 MB file limit plus room
# for the multipart envelope. Larger bodies are refused before they are parsed.
MAX_UPLOAD_REQUEST_BYTES = MAX_FILE_BYTES + 64 * 1024
HTTP_PAYLOAD_TOO_LARGE = 413
TOO_LARGE = "That file is larger than 5 MB. Please upload a smaller PDF or DOCX."


class _SizeLimitedRoute(APIRoute):
    """Refuses an oversized upload before the multipart body is read into a temp file.

    A declared `Content-Length` above the limit is refused at once; a body sent without one
    (chunked) is counted while it arrives and cut off at the limit.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def limited(request: Request) -> Response:
            if "multipart/form-data" in request.headers.get("content-type", ""):
                declared = request.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_UPLOAD_REQUEST_BYTES:
                    raise HTTPException(HTTP_PAYLOAD_TOO_LARGE, TOO_LARGE)
                receive, received = request._receive, 0

                async def counting() -> dict[str, Any]:
                    nonlocal received
                    message = await receive()
                    if message["type"] == "http.request":
                        received += len(message.get("body", b""))
                        if received > MAX_UPLOAD_REQUEST_BYTES:
                            raise HTTPException(HTTP_PAYLOAD_TOO_LARGE, TOO_LARGE)
                    return message

                request._receive = counting
            return await handler(request)

        return limited


router = APIRouter(prefix="/ats", tags=["ats"], route_class=_SizeLimitedRoute)


# ---------------------------------------------------------------- rubric and samples


@router.get("/rubric")
def get_rubric(_user: CurrentUser) -> AtsRubricOut:
    """The checks behind the review, each with the vendor pages it relies on and the date
    they were read. The review reports measurements; it gives no score."""
    return service.rubric()


@router.get("/fixtures")
def list_sample_cvs(_user: CurrentUser) -> list[CvFixtureOut]:
    """Synthetic sample CVs (no real person) that can be reviewed without uploading a file."""
    return service.list_fixtures()


@router.post("/fixtures/review", status_code=status.HTTP_201_CREATED)
def review_sample_cv(body: CvFixtureRequest, _user: CurrentUser) -> CvReviewOut:
    """Review one of the sample CVs. The document is labelled `data_origin: "fixture"`."""
    return service.create_review_from_fixture(body.name)


# ---------------------------------------------------------------- documents


@router.post("/documents", status_code=status.HTTP_201_CREATED)
def upload_cv(
    file: Annotated[UploadFile, File(description="The CV as a PDF or Word (.docx) file, ≤ 5 MB")],
    _user: CurrentUser,
) -> CvReviewOut:
    """Upload a CV and get its review: the text in the order a simple parser reads it, the
    order the page shows, the detected sections, measured findings with location, impact and
    fix, and the suggested edits. A file without readable text (a scan) gets
    `insufficient_text` with instructions instead."""
    data = file.file.read(MAX_FILE_BYTES + 1)  # one byte more than allowed is enough to refuse
    return service.create_review(file.filename or "", data)


@router.get("/documents")
def list_cv_documents(_user: CurrentUser) -> list[CvDocumentOut]:
    return service.list_documents()


@router.get("/documents/{document_id}")
def get_cv_review(document_id: int, _user: CurrentUser) -> CvReviewOut:
    return service.get_review(document_id)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cv_document(document_id: int, _user: CurrentUser) -> Response:
    """Delete the uploaded file, its revisions, edits, questions and exports."""
    service.delete_document(document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/documents/{document_id}/file",
    response_class=Response,
    responses={200: {"content": {PDF_MIME: {}}, "description": "The uploaded PDF"}},
)
def get_cv_original_pdf(document_id: int, _user: CurrentUser) -> Response:
    """The uploaded PDF exactly as uploaded, for the page preview (its owner only).

    Shown in the page (`inline`), never cached, and with the same headers as the exports.
    Word files answer 404: they have no fixed pages to preview.
    """
    data, file_name = service.original_pdf(document_id)
    return Response(
        content=data,
        media_type=PDF_MIME,
        headers={
            "Content-Disposition": f'inline; filename="{file_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/documents/{document_id}/revisions")
def list_cv_revisions(document_id: int, _user: CurrentUser) -> list[CvRevisionSummaryOut]:
    """Every revision, the original first. The original is never changed or removed."""
    return service.list_revisions(document_id)


# ---------------------------------------------------------------- suggested edits


@router.get("/documents/{document_id}/suggestions")
def list_cv_suggestions(document_id: int, _user: CurrentUser) -> list[CvSuggestionOut]:
    return service.list_suggestions(document_id)


@router.post("/documents/{document_id}/suggestions", status_code=status.HTTP_201_CREATED)
def propose_cv_wording(
    document_id: int, body: CvWordingRequest, _user: CurrentUser
) -> CvSuggestionOut:
    """Offer your own wording for one line. It is stored as a pending edit only if it adds
    no figure, date, name or skill that is missing from your CV and confirmed facts
    (otherwise 422 with the unsupported items)."""
    return service.propose_wording(document_id, body.block_id, body.text)


@router.post("/suggestions/{suggestion_id}/accept")
def accept_cv_suggestion(suggestion_id: int, _user: CurrentUser) -> CvDecisionOut:
    """Accept one edit. Writes a new revision; the original stays as uploaded."""
    return service.decide_suggestion(suggestion_id, accept=True)


@router.post("/suggestions/{suggestion_id}/reject")
def reject_cv_suggestion(suggestion_id: int, _user: CurrentUser) -> CvDecisionOut:
    """Reject one edit (also withdraws it if it was accepted before)."""
    return service.decide_suggestion(suggestion_id, accept=False)


# ---------------------------------------------------------------- tailoring to a job


@router.post("/documents/{document_id}/tailoring")
def tailor_cv_to_job(
    document_id: int, body: CvTailoringRequest, _user: CurrentUser
) -> CvTailoringOut:
    """Optional: compare the CV with a job on your board. Skills the posting names and the
    CV lacks come back as questions; nothing is added to the CV by this call."""
    return service.tailor_to_job(document_id, body.job_id)


@router.post("/tailoring-questions/{question_id}/answer")
def answer_tailoring_question(
    question_id: int, body: CvTailoringAnswerRequest, _user: CurrentUser
) -> CvTailoringAnswerOut:
    """Answer "do you have experience with X?". Yes saves a confirmed fact and creates a
    pending edit you can still reject; no adds nothing."""
    return service.answer_question(question_id, body.has_experience, body.detail)


# ---------------------------------------------------------------- revisions and export


@router.get("/revisions/{revision_id}")
def get_cv_revision(revision_id: int, _user: CurrentUser) -> CvRevisionOut:
    return service.get_revision(revision_id)


@router.post("/revisions/{revision_id}/approve")
def approve_cv_revision(revision_id: int, _user: CurrentUser) -> CvRevisionOut:
    """Approve exactly this revision. A later edit creates a new, unapproved revision."""
    return service.approve_revision(revision_id)


@router.post("/revisions/{revision_id}/exports", status_code=status.HTTP_201_CREATED)
def export_cv_revision(revision_id: int, _user: CurrentUser) -> CvExportReportOut:
    """Export an approved revision as single-column DOCX and text-based PDF, re-read both
    files and return the measured result (reading order, approved facts, before/after).
    409 `revision_not_approved` if the revision was not approved."""
    return service.export_revision(revision_id)


@router.get("/revisions/{revision_id}/exports")
def get_cv_export_report(revision_id: int, _user: CurrentUser) -> CvExportReportOut:
    return service.get_export_report(revision_id)


@router.get(
    "/revisions/{revision_id}/exports/{file_type}",
    response_class=Response,
    responses={200: {"content": {PDF_MIME: {}, DOCX_MIME: {}}, "description": "The file"}},
)
def download_cv_export(revision_id: int, file_type: FileType, _user: CurrentUser) -> Response:
    """Download an exported file: exactly the bytes the verification report describes."""
    data, file_name, media_type = service.export_file(revision_id, file_type)
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ---------------------------------------------------------------- link to the board


@router.post("/revisions/{revision_id}/link")
def link_cv_revision_to_job(
    revision_id: int, body: CvJobLinkRequest, _user: CurrentUser
) -> CvJobLinkOut:
    """Record on a board card which CV revision was tailored for it."""
    return service.link_revision_to_job(revision_id, body.job_id)


@router.get("/jobs/{job_id}/link")
def get_job_cv_link(job_id: int, _user: CurrentUser) -> CvJobLinkOut:
    return service.get_job_link(job_id)


@router.delete("/jobs/{job_id}/link")
def unlink_job_cv(job_id: int, _user: CurrentUser) -> CvJobLinkOut:
    return service.unlink_job(job_id)
