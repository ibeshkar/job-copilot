# What: the typed errors of the ATS CV review.
# Why: each tells the user what to do next, and the API turns it into the common error shape
#      (app/api/errors.py) with a stable `code`.
# Used by: app/ats/service.py.

from app.utils.errors import AppError


class RevisionNotApprovedError(AppError):
    """An export was asked for a revision the user has not approved."""

    user_message = (
        "Approve this revision first. Only a revision you reviewed and approved is exported."
    )
    code = "revision_not_approved"
    http_status = 409
    retryable = False


class NoReadableTextError(AppError):
    """The uploaded file has no usable text, so there is nothing to edit, approve or export."""

    user_message = (
        "This file has no readable text, so there is nothing to edit or export. Upload a "
        "text-based PDF (exported from Word or Google Docs) or the .docx file."
    )
    code = "insufficient_text"
    http_status = 409
    retryable = False


class ReviewLimitError(AppError):
    """The user already stores the maximum number of CV reviews."""

    user_message = "You have reached the limit of stored CV reviews. Delete an older one first."
    code = "review_limit_reached"
    http_status = 409
    retryable = False
