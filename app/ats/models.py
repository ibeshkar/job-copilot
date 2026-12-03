# What: the tables of the ATS CV review: uploaded CVs, their revisions, suggested edits,
#       tailoring questions and exported files.
# Why: a review must survive a page refresh and a restart, the original revision must stay
#      exactly as uploaded, and an approval must point at the one revision that was reviewed.
#      Revisions are therefore rows that are written once; only their approval may change.
# Used by: app/ats/service.py (the only reader and writer), app/db/migrations.py
#          (`MODEL_MODULES` imports this module so `create_all` creates the tables).
#
# Every row belongs to one user (`user_id`). The uploaded and exported files themselves are
# on disk under `<runtime_dir>/cv_files/<user namespace>/`, named by a random id; the
# database holds that id, never a path built from the uploaded file name.

from datetime import datetime

from sqlalchemy import UniqueConstraint, event, inspect
from sqlmodel import Field, SQLModel

from app.db.models import utc_now


class CvDocument(SQLModel, table=True):
    """One uploaded CV file and the review computed from it."""

    __tablename__ = "ats_document"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    filename: str  # shown to the user; cleaned, never used as a path
    file_type: str  # pdf | docx
    size_bytes: int
    sha256: str
    storage_name: str  # "<uuid>.<ext>" inside the user's cv_files folder
    data_origin: str = "upload"  # upload | fixture (a committed synthetic sample)
    status: str = "ok"  # ok | insufficient_text
    # ReviewData as JSON: the extraction, both section readings, measurements and findings.
    review_json: str
    original_revision_id: int | None = None
    head_revision_id: int | None = None  # the original plus every accepted edit
    created_at: datetime = Field(default_factory=utc_now)


class CvRevision(SQLModel, table=True):
    """One version of the CV's content. Written once; the original has no parent."""

    __tablename__ = "ats_revision"
    # Two decisions saved at the same moment must not both become "revision 3".
    __table_args__ = (UniqueConstraint("document_id", "number", name="uq_ats_revision_number"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    document_id: int = Field(index=True)
    parent_id: int | None = None
    number: int  # 1 = the original, then counting up per document
    kind: str = "derived"  # original | derived
    content_json: str  # CvRevisionContent as JSON
    change_note: str = ""  # what produced it, e.g. "Accepted: Move contact details …"
    suggestion_id: int | None = None  # the decision that produced it
    applied_json: str = "[]"  # ids of the suggestions whose edits this revision contains
    approved: bool = False
    approved_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


@event.listens_for(CvRevision, "before_update")
def _revision_content_is_immutable(_mapper, _connection, target: CvRevision) -> None:
    """A revision's content never changes after it was saved; a change is a new revision."""
    state = inspect(target)
    for column in ("content_json", "applied_json", "document_id", "parent_id", "kind", "number"):
        if state.attrs[column].history.has_changes():
            raise ValueError(f"CvRevision.{column} is immutable; create a new revision instead")


class CvSuggestion(SQLModel, table=True):
    """A proposed edit, shown as original text next to proposed text."""

    __tablename__ = "ats_suggestion"
    __table_args__ = (UniqueConstraint("document_id", "key", name="uq_ats_suggestion_key"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    document_id: int = Field(index=True)
    key: str  # stable within the document, e.g. "reading_order", "table:1"
    rubric_id: str
    category: str = "parseability"  # parseability | tailoring
    kind: str = "layout"  # layout | wording | tailoring
    source: str = "deterministic"  # deterministic | user | user_confirmed | ai
    title: str
    reason: str = ""
    original_text: str
    proposed_text: str
    ops_json: str  # list[Op] as JSON
    finding_key: str | None = None
    grounding_json: str = "{}"  # CvGrounding as JSON: the fact check of the proposed text
    status: str = Field(default="pending", index=True)  # pending | accepted | rejected
    decided_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class CvTailoringQuestion(SQLModel, table=True):
    """ "The posting names X, your CV does not. Do you have experience with X?" """

    __tablename__ = "ats_tailoring_question"
    __table_args__ = (
        UniqueConstraint("document_id", "job_id", "term", name="uq_ats_question_term"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    document_id: int = Field(index=True)
    job_id: int = Field(index=True)
    term: str
    status: str = "open"  # open | confirmed | denied
    fact_key: str | None = None  # the confirmed fact in the memory store
    suggestion_id: int | None = None  # the "add this skill" edit created on confirmation
    answered_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class CvExport(SQLModel, table=True):
    """An exported file of an approved revision and its verification report."""

    __tablename__ = "ats_export"
    __table_args__ = (UniqueConstraint("revision_id", "file_type", name="uq_ats_export_type"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    document_id: int = Field(index=True)
    revision_id: int = Field(index=True)
    file_type: str  # pdf | docx
    storage_name: str
    size_bytes: int
    sha256: str
    verification_json: str  # CvExportVerification as JSON
    created_at: datetime = Field(default_factory=utc_now)
