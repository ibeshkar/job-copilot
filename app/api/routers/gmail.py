# What: the Gmail page endpoints: connection status, the explanation shown before connecting,
#       Google sign-in (start + callback), the offline demo mailbox, the sync window, preview /
#       import / "Sync now" as background runs, the review queue, the evidence behind a card,
#       undo, disconnect and deleting imported data.
# Why: the web app talks to the mailbox integration only through these typed endpoints.
#      Identity comes from the session (`CurrentUser`); another user's review item, card or
#      move answers 404. Subjects and sender names in the responses come from emails: they are
#      plain text for the client to render as text. No endpoint returns a token or a body.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's Gmail page and board cards.
#
# Long actions answer 202 with a `RunOut`; poll GET /runs/{id}. The `result` of a finished
# run is a `GmailPreviewOut` (preview) or a `GmailSyncResultOut` (import, sync);
# GET /gmail/preview and GET /gmail/sync/latest return the same results typed.

from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Header, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.api.security import SESSION_COOKIE
from app.config import get_settings
from app.gmail import review, service, updates
from app.gmail.schemas import (
    GmailConsentInfoOut,
    GmailDeleteDataOut,
    GmailDisconnectOut,
    GmailEvidenceListOut,
    GmailFixtureStateOut,
    GmailInterviewDecisionOut,
    GmailJobEvidenceOut,
    GmailLabelOut,
    GmailOAuthStartOut,
    GmailPreviewOut,
    GmailReviewItemOut,
    GmailReviewListOut,
    GmailReviewResolutionOut,
    GmailStatusOut,
    GmailSyncResultOut,
    GmailUndoOut,
    GmailUpdatesOut,
)
from app.gmail.sync import PREVIEW_DEFAULT_LIMIT, PREVIEW_MAX_LIMIT
from app.services import runs
from app.utils.errors import AppError
from app.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/gmail", tags=["gmail"])

IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", max_length=200)]


# ---------------------------------------------------------------- request and wrapper shapes


class GmailWindowRequest(BaseModel):
    """What the sync may look at. `window_after` defaults to the last 90 days."""

    window_after: date | None = None
    window_before: date | None = None  # exclusive; None = until now, and new mail
    label_id: str | None = Field(default=None, max_length=200)
    create_cards: bool | None = None


class GmailOAuthStartRequest(BaseModel):
    window_after: date | None = None
    window_before: date | None = None
    # The user saw GET /gmail/consent-info for this window and agreed.
    consent_acknowledged: bool = False


class GmailFixtureConnectRequest(BaseModel):
    window_after: date | None = None
    window_before: date | None = None
    consent_acknowledged: bool = False


class GmailPreviewRequest(BaseModel):
    limit: int = Field(default=PREVIEW_DEFAULT_LIMIT, ge=1, le=PREVIEW_MAX_LIMIT)


class GmailImportRequest(BaseModel):
    # May the import create one card per past application it finds (employer and role named)?
    create_cards: bool = True


class GmailReviewAcceptRequest(BaseModel):
    """Link the message to `job_id`, or set `create_card` to add a card for it."""

    job_id: int | None = None
    create_card: bool = False
    title: str = Field(default="", max_length=200)  # optional override for a new card
    company: str = Field(default="", max_length=200)


class GmailDisconnectRequest(BaseModel):
    delete_imported_data: bool = False
    delete_created_cards: bool = False  # only with delete_imported_data


class GmailPreviewStateOut(BaseModel):
    """The latest preview of the connected mailbox (None before the first one)."""

    run: RunOut | None = None
    preview: GmailPreviewOut | None = None


class GmailSyncStateOut(BaseModel):
    """The latest import or sync run of the connected mailbox."""

    run: RunOut | None = None
    result: GmailSyncResultOut | None = None


# ---------------------------------------------------------------- connection


@router.get("/status")
def get_status(_user: CurrentUser) -> GmailStatusOut:
    """Connection, window, last successful sync, next sync, reconnect state, data origin."""
    return service.status()


@router.get("/consent-info")
def get_consent_info(
    _user: CurrentUser,
    window_after: Annotated[date | None, Query()] = None,
    window_before: Annotated[date | None, Query()] = None,
) -> GmailConsentInfoOut:
    """What will be read, stored and never done, for the chosen window. Show it before
    connecting."""
    return service.consent_info(window_after, window_before)


@router.post("/oauth/start")
def start_oauth(
    body: GmailOAuthStartRequest, request: Request, _user: CurrentUser
) -> GmailOAuthStartOut:
    """Begin the Google sign-in. Returns the Google URL to open in the same tab."""
    return service.start_oauth(
        body.window_after,
        body.window_before,
        request.cookies.get(SESSION_COOKIE, ""),
        body.consent_acknowledged,
    )


def _return_url(outcome: Literal["connected", "error"], reason: str = "") -> str:
    """The web app page the browser returns to. Always a path on this origin."""
    path = get_settings().gmail_return_path
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        path = "/gmail"
    params = {"gmail": outcome} | ({"reason": reason} if reason else {})
    return f"{path}?{urlencode(params)}"


@router.get(
    "/oauth/callback",
    status_code=status.HTTP_303_SEE_OTHER,
    response_class=RedirectResponse,
    responses={303: {"description": "Back to the Gmail page with ?gmail=connected|error"}},
)
def oauth_callback(
    request: Request,
    _user: CurrentUser,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=2000)] = "",
    error: Annotated[str, Query(max_length=200)] = "",
) -> RedirectResponse:
    """Google redirects the browser here. The request can't carry the CSRF header, so it is
    protected by `state`: single use, short-lived, and bound to this user and this session."""
    if error:
        # The user declined on Google's screen (or Google reported a problem).
        return RedirectResponse(_return_url("error", "gmail_oauth_denied"), status_code=303)
    try:
        service.finish_oauth(state, code, request.cookies.get(SESSION_COOKIE, ""))
    except AppError as exc:
        logger.warning("Gmail sign-in not completed: %s", exc.code)
        return RedirectResponse(_return_url("error", exc.code), status_code=303)
    return RedirectResponse(_return_url("connected"), status_code=303)


@router.post("/fixture/connect")
def connect_fixture(body: GmailFixtureConnectRequest, _user: CurrentUser) -> GmailStatusOut:
    """Offline mode only: connect the synthetic demo mailbox (no Google account needed)."""
    return service.connect_fixture(body.window_after, body.window_before, body.consent_acknowledged)


@router.post("/fixture/advance")
def advance_fixture(_user: CurrentUser) -> GmailFixtureStateOut:
    """Offline demo only: let the next batch of synthetic mail arrive ("simulate new mail")."""
    return service.advance_fixture()


@router.get("/labels")
def list_labels(_user: CurrentUser) -> list[GmailLabelOut]:
    """The mailbox's labels, to limit the sync to one of them."""
    return service.list_labels()


@router.put("/window")
def set_window(body: GmailWindowRequest, _user: CurrentUser) -> GmailStatusOut:
    """Change the date range and label the sync may look at."""
    return service.set_window(
        body.window_after, body.window_before, body.label_id, body.create_cards
    )


# ---------------------------------------------------------------- preview, import, sync


@router.post("/preview", status_code=status.HTTP_202_ACCEPTED)
def start_preview(
    body: GmailPreviewRequest, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Preview the historical matches of the chosen window. Writes nothing about the mailbox."""
    subject = service.account_subject()
    run = runs.start(
        service.RUN_PREVIEW,
        subject,
        lambda _progress: service.preview(body.limit),
        idempotency_key=idempotency_key,
    )
    return RunOut.of(run)


def _typed(run: runs.RunView | None, model: type[BaseModel]):
    if run is None or run.status != "succeeded" or not isinstance(run.result, dict):
        return None
    return model.model_validate(run.result)


@router.get("/preview")
def get_preview(_user: CurrentUser) -> GmailPreviewStateOut:
    """The latest preview (it is deleted once the import ran)."""
    run = service.latest_run(service.RUN_PREVIEW)
    return GmailPreviewStateOut(
        run=RunOut.of(run) if run else None, preview=_typed(run, GmailPreviewOut)
    )


@router.post("/import", status_code=status.HTTP_202_ACCEPTED)
def start_import(
    body: GmailImportRequest, _user: CurrentUser, idempotency_key: IdempotencyKey = None
) -> RunOut:
    """Import the previewed window: create cards for past applications, link later messages,
    queue uncertain ones for review, and switch on the background sync."""
    subject = service.account_subject()
    run = runs.start(
        service.RUN_IMPORT,
        subject,
        lambda progress: service.import_mailbox(body.create_cards, progress),
        idempotency_key=idempotency_key,
    )
    return RunOut.of(run)


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
def sync_now(_user: CurrentUser, idempotency_key: IdempotencyKey = None) -> RunOut:
    """ "Sync now": check for new mail from the stored cursor."""
    subject = service.account_subject()
    run = runs.start(
        service.RUN_SYNC,
        subject,
        lambda progress: service.sync_now(progress),
        idempotency_key=idempotency_key,
    )
    return RunOut.of(run)


@router.get("/sync/latest")
def get_latest_sync(_user: CurrentUser) -> GmailSyncStateOut:
    """The latest import or sync run and what it did."""
    found = [service.latest_run(kind) for kind in (service.RUN_IMPORT, service.RUN_SYNC)]
    found = [run for run in found if run is not None]
    run = max(found, key=lambda r: (r.created_at is not None, r.created_at), default=None)
    return GmailSyncStateOut(
        run=RunOut.of(run) if run else None, result=_typed(run, GmailSyncResultOut)
    )


# ---------------------------------------------------------------- review, evidence, undo


@router.get("/review")
def list_review(
    _user: CurrentUser,
    item_status: Annotated[
        Literal["open", "confirmed", "dismissed", "all"], Query(alias="status")
    ] = "open",
) -> GmailReviewListOut:
    """Uncertain matches waiting for a decision (or the resolved ones)."""
    return review.list_review(None if item_status == "all" else item_status)


@router.post("/review/{item_id}/accept")
def accept_review(
    item_id: int, body: GmailReviewAcceptRequest, _user: CurrentUser
) -> GmailReviewResolutionOut:
    """Link the message to a card (or create one) and apply the stage it confirms."""
    return review.accept(
        item_id,
        job_id=body.job_id,
        create_card=body.create_card,
        title=body.title,
        company=body.company,
    )


@router.post("/review/{item_id}/reject")
def reject_review(item_id: int, _user: CurrentUser) -> GmailReviewItemOut:
    """Dismiss the message: it is linked to no card and not asked about again."""
    return review.reject(item_id)


@router.get("/evidence")
def list_evidence(
    _user: CurrentUser, limit: Annotated[int, Query(ge=1, le=review.EVIDENCE_PAGE_MAX)] = 50
) -> GmailEvidenceListOut:
    """The kept messages, newest first, each with what it did to the board."""
    return review.list_evidence(limit)


@router.get("/jobs/{job_id}/evidence")
def get_job_evidence(job_id: int, _user: CurrentUser) -> GmailJobEvidenceOut:
    """Why a card moved: the linked messages, the previous stage, the date and the reason."""
    return review.job_evidence(job_id)


@router.post("/events/{event_id}/undo")
def undo_move(event_id: int, _user: CurrentUser) -> GmailUndoOut:
    """Undo a move a message caused (the card's most recent move only)."""
    return review.undo_move(event_id)


# ---------------------------------------------------------------- the Inbox


@router.get("/updates")
def list_updates(
    _user: CurrentUser,
    tab: Literal["all", "review", "alerts"] = "all",
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=updates.PAGE_MAX)] = updates.PAGE_DEFAULT,
) -> GmailUpdatesOut:
    """The Inbox, newest first: kept messages (with their review item) and imported job-alert
    emails. Structured data only; no email body, snippet or excerpt is stored or returned."""
    return updates.list_updates(tab, cursor, limit)


@router.post("/evidence/{evidence_id}/interview/confirm")
def confirm_interview(evidence_id: int, _user: CurrentUser) -> GmailInterviewDecisionOut:
    """Make the proposed interview time the card's next action ("Interview" at that time)."""
    return updates.decide_interview(evidence_id, confirm=True)


@router.post("/evidence/{evidence_id}/interview/dismiss")
def dismiss_interview(evidence_id: int, _user: CurrentUser) -> GmailInterviewDecisionOut:
    """Dismiss the proposed interview time; the card is not changed."""
    return updates.decide_interview(evidence_id, confirm=False)


# ---------------------------------------------------------------- disconnect and delete


@router.post("/disconnect")
def disconnect(body: GmailDisconnectRequest, _user: CurrentUser) -> GmailDisconnectOut:
    """Stop the background sync, delete the tokens and revoke the access at Google."""
    return service.disconnect(body.delete_imported_data, body.delete_created_cards)


@router.delete("/data")
def delete_imported_data(
    _user: CurrentUser, delete_created_cards: Annotated[bool, Query()] = False
) -> GmailDeleteDataOut:
    """Delete what was kept about the mailbox. Cards stay unless `delete_created_cards`."""
    return service.delete_imported_data(delete_created_cards)
