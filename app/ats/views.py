# What: the shapes the ATS CV review API returns and accepts.
# Why: the web client is generated from the OpenAPI schema, so every response is a named,
#      typed model. Text fields that come from an uploaded CV or a job posting are plain
#      text for the client to render as text, never as HTML.
# Used by: app/ats/service.py (builds them), app/api/routers/ats.py (returns them).

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.ats.rubric import AtsRubricCheck, AtsRubricSource
from app.ats.schema import (
    CheckKind,
    CvBlockSection,
    CvContact,
    CvFinding,
    CvGrounding,
    CvLine,
    CvMeasurements,
    CvPageInfo,
    CvRevisionContent,
    CvSectionReport,
    CvTableInfo,
    Extraction,
    FileType,
)
from app.ats.verify import CvExportVerification

DataOrigin = Literal["upload", "fixture"]
SuggestionStatus = Literal["pending", "accepted", "rejected"]
QuestionStatus = Literal["open", "confirmed", "denied"]


class ReviewData(BaseModel):
    """What is stored per uploaded file (CvDocument.review_json)."""

    extraction: Extraction
    sections_parser: CvSectionReport
    sections_intended: CvSectionReport
    measurements: CvMeasurements
    findings: list[CvFinding] = Field(default_factory=list)


class AtsRubricOut(BaseModel):
    """The checks, the vendor pages behind them and what the review does not claim."""

    disclaimer: str
    checks: list[AtsRubricCheck]
    sources: list[AtsRubricSource]


class CvDocumentOut(BaseModel):
    id: int
    filename: str
    file_type: FileType
    size_bytes: int
    status: Literal["ok", "insufficient_text"]
    data_origin: DataOrigin
    page_count: int | None = None
    created_at: datetime
    original_revision_id: int | None = None
    head_revision_id: int | None = None
    approved_revision_id: int | None = None  # the newest approved revision, if any
    findings_blocking: int = 0
    findings_may_lose_information: int = 0
    findings_cosmetic: int = 0
    suggestions_pending: int = 0


class CvInsufficientTextOut(BaseModel):
    """Shown instead of sections and edits when the file has no usable text layer."""

    message: str
    how_to_fix: list[str]
    text_chars: int
    pages: int
    image_only_pages: list[int] = Field(default_factory=list)


class CvSuggestionOut(BaseModel):
    """One proposed edit: original text next to the proposed text, decided individually."""

    id: int
    document_id: int
    key: str
    rubric_id: str
    category: CheckKind  # parseability | tailoring
    kind: Literal["layout", "wording", "tailoring"]
    source: Literal["deterministic", "ai", "user", "user_confirmed"]
    title: str
    reason: str
    original_text: str
    proposed_text: str
    finding_key: str | None = None
    grounding: CvGrounding
    status: SuggestionStatus
    decided_at: datetime | None = None


class CvRevisionSummaryOut(BaseModel):
    id: int
    document_id: int
    number: int
    kind: Literal["original", "derived"]
    parent_id: int | None = None
    change_note: str = ""
    suggestion_id: int | None = None
    is_head: bool = False
    approved: bool = False
    approved_at: datetime | None = None
    created_at: datetime
    linked_job_ids: list[int] = Field(default_factory=list)
    exported: list[FileType] = Field(default_factory=list)


class CvRevisionOut(CvRevisionSummaryOut):
    """A revision with its content: ordered blocks, the sections and the contact details."""

    content: CvRevisionContent
    text: str  # the blocks as plain text, one per line
    contact: CvContact
    sections: list[CvBlockSection]


class CvReviewOut(BaseModel):
    """Everything the "ATS CV review" screen shows for one uploaded file."""

    document: CvDocumentOut
    disclaimer: str
    insufficient_text: CvInsufficientTextOut | None = None
    # What survived parsing: every line in the order a simple parser reads the file …
    reading_order: list[CvLine]
    # … and the same lines in the order the page shows them (column-aware).
    intended_order: list[CvLine]
    pages: list[CvPageInfo]
    tables: list[CvTableInfo]
    sections_parser: CvSectionReport
    sections_intended: CvSectionReport
    measurements: CvMeasurements
    findings: list[CvFinding]
    suggestions: list[CvSuggestionOut]
    rubric: AtsRubricOut
    original_revision: CvRevisionOut | None = None
    head_revision: CvRevisionOut | None = None


class CvDecisionOut(BaseModel):
    """The result of accepting or rejecting one edit."""

    suggestion: CvSuggestionOut
    # The current revision after the decision. A new one when the content changed.
    revision: CvRevisionOut
    revision_created: bool
    original_revision_id: int
    suggestions_pending: int


class CvWordingRequest(BaseModel):
    """The user's own wording for one block of the current revision."""

    block_id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=2_000)


class CvTailoringRequest(BaseModel):
    job_id: int


class CvTailoringQuestionOut(BaseModel):
    id: int
    document_id: int
    job_id: int
    term: str
    question: str
    status: QuestionStatus
    suggestion_id: int | None = None
    answered_at: datetime | None = None


class CvTailoringOut(BaseModel):
    """Optional tailoring to one job. Separate from parseability; nothing is added silently."""

    document_id: int
    job_id: int
    job_title: str
    job_company: str
    terms_source: Literal["posting_text", "none"]
    terms_found: list[str]  # listed skill terms the posting names
    in_cv: list[str]
    confirmed_earlier: list[str]  # only in facts the user confirmed before
    questions: list[CvTailoringQuestionOut]
    note: str


class CvTailoringAnswerRequest(BaseModel):
    has_experience: bool
    # Optional: where the experience comes from, in the user's words. Stored with the fact.
    detail: str = Field(default="", max_length=400)


class CvTailoringAnswerOut(BaseModel):
    question: CvTailoringQuestionOut
    # The "add this skill" edit, present after a confirmation. It is pending: accept or reject it.
    suggestion: CvSuggestionOut | None = None
    fact_saved: bool = False


class CvExportFileOut(BaseModel):
    file_type: FileType
    file_name: str
    size_bytes: int
    sha256: str
    download_path: str  # relative to the API root, e.g. /api/v1/ats/revisions/7/exports/pdf
    verification: CvExportVerification


class CvExportReportOut(BaseModel):
    """Both exported files of an approved revision with their measured verification."""

    revision_id: int
    document_id: int
    passed: bool  # both files: order kept, every approved fact found, nothing blocks parsing
    files: list[CvExportFileOut]
    # Parseability edits that were not accepted: the export keeps what the user decided.
    not_applied: list[str] = Field(default_factory=list)
    summary: str
    created_at: datetime


class CvJobLinkRequest(BaseModel):
    job_id: int


class CvJobLinkOut(BaseModel):
    job_id: int
    job_title: str
    job_company: str
    cv_revision_id: int | None
    document_id: int | None = None
    revision_approved: bool = False


class CvFixtureOut(BaseModel):
    """A committed synthetic sample CV (no real person) for the offline demo."""

    name: str
    file_type: FileType
    title: str
    description: str


class CvFixtureRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
