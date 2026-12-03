# What: everything the Gmail page does about the connection itself, for the current user:
#       status, the explanation shown before connecting, Google sign-in start and finish, the
#       offline demo mailbox, the sync window, preview / import / sync, disconnect and deleting
#       imported data.
# Why: the API layer stays thin and every rule lives in one place: nothing is read before the
#      user saw what will be read, tokens are stored only encrypted, disconnecting always
#      removes the tokens (even when Google can't be reached to revoke them), and offline mode
#      never contacts Google.
# Used by: app/api/routers/gmail.py, app/gmail/scheduler.py, app/gmail/__init__.py (the
#          "Delete all my data" hook), tests/test_gmail_*.py.

import dataclasses
from datetime import date, timedelta

from sqlmodel import Session, func, select

from app.config import get_settings
from app.db import repo
from app.db.models import Run
from app.gmail import clock, crypto, oauth, sync
from app.gmail.client import GmailClient, GoogleHttp, HttpGmailClient
from app.gmail.errors import (
    AccountMismatchError,
    GmailReconnectNeededError,
    OfflineOnlyError,
    SyncInProgressError,
    TokenKeyError,
)
from app.gmail.fixture_client import FixtureGmailClient, load_mailbox, max_step
from app.gmail.models import (
    CONNECTED,
    DISCONNECTED,
    ORIGIN_FIXTURE,
    ORIGIN_LIVE,
    PHASE_IDLE,
    RECONNECT_NEEDED,
    GmailAccount,
    GmailEvidence,
    GmailOAuthState,
    GmailReviewItem,
    aware,
)
from app.gmail.schemas import (
    GmailConsentInfoOut,
    GmailDeleteDataOut,
    GmailDisconnectOut,
    GmailFixtureStateOut,
    GmailLabelOut,
    GmailOAuthStartOut,
    GmailPreviewOut,
    GmailStatusOut,
    GmailSyncErrorOut,
    GmailSyncResultOut,
)
from app.gmail.store import get_account, require_connected
from app.identity import current_user_id
from app.services import runs
from app.utils.errors import AppError, InvalidInputError
from app.utils.logging import get_logger

logger = get_logger(__name__)

RUN_PREVIEW = "gmail_preview"
RUN_IMPORT = "gmail_import"
RUN_SYNC = "gmail_sync"
DEFAULT_WINDOW_DAYS = 90
MAX_WINDOW_DAYS = 730  # how far back a sync window may reach
SCHEDULED_BUDGET_SECONDS = 120.0  # one background sync of one mailbox

SCOPE_TITLE = "Read-only access to Gmail"


def google_http() -> GoogleHttp:
    """The bounded sender for Google's endpoints (tests replace it with a mock transport)."""
    return GoogleHttp()


# ---------------------------------------------------------------- small helpers


def mask_email(address: str) -> str:
    """ "mira.sandhof@example.com" → "m•••@example.com"."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}•••@{domain}" if domain else "•••"


def run_subject(account_id: int) -> str:
    """The subject of every run on a mailbox: at most one of them is active at a time."""
    return f"gmail:{account_id}"


def _lease_active(account: GmailAccount) -> bool:
    until = aware(account.lease_until)
    return until is not None and until > clock.now()


def _has_imported_data(session: Session, account: GmailAccount) -> bool:
    if account.imported_at is not None:
        return True
    found = session.exec(
        select(GmailEvidence.id).where(GmailEvidence.account_id == account.id).limit(1)
    ).first()
    return found is not None


def _count(session: Session, model, *where) -> int:
    return int(session.exec(select(func.count()).select_from(model).where(*where)).one())


def check_window(after: date | None, before: date | None) -> tuple[date, date | None]:
    """Validate the sync window. `after` defaults to the last DEFAULT_WINDOW_DAYS days.

    Raises:
        InvalidInputError: a date in the future, an empty range or a start too far back.
    """
    today = clock.now().date()
    after = after or today - timedelta(days=DEFAULT_WINDOW_DAYS)
    errors: dict[str, str] = {}
    if after > today:
        errors["window_after"] = "The start date can't be in the future."
    elif after < today - timedelta(days=MAX_WINDOW_DAYS):
        errors["window_after"] = f"The start date can be at most {MAX_WINDOW_DAYS} days back."
    if before is not None and before <= after:
        errors["window_before"] = "The end date must be after the start date."
    if errors:
        raise InvalidInputError(errors)
    return after, before


def _window_text(after: date, before: date | None) -> str:
    until = f"until {before.isoformat()} (exclusive)" if before else "until now, and new mail"
    return f"Mail from {after.isoformat()} {until}"


def _reset_cursor(account: GmailAccount) -> None:
    """Forget the sync position and the import: the mailbox is connected, nothing imported."""
    account.history_id = account.history_page_token = account.pending_history_id = None
    account.sync_phase, account.sync_mode = PHASE_IDLE, ""
    account.listing_query_index, account.listing_page_token, account.listing_after = 0, None, None
    account.imported_at = account.next_sync_at = None
    account.last_sync_at = account.last_success_at = None
    account.last_error_code = account.last_error_message = account.last_error_at = None
    account.lease_owner = account.lease_until = None


# ---------------------------------------------------------------- status and consent


def status() -> GmailStatusOut:
    """The connection as the Gmail page shows it. Never contains a token."""
    settings = get_settings()
    config = oauth.configuration()
    out = GmailStatusOut(
        state="not_connected",
        connected=False,
        reconnect_needed=False,
        configured=config.configured,
        missing_settings=list(config.missing),
        offline_mode=settings.offline_mode,
        fixture_available=settings.offline_mode,
        sync_interval_minutes=settings.gmail_sync_interval_minutes,
    )
    with repo.session_scope() as session:
        account = get_account(session)
        if account is None:
            return out
        out.state = (
            account.status if account.status in (CONNECTED, RECONNECT_NEEDED) else ("disconnected")
        )
        out.connected = account.status == CONNECTED
        out.reconnect_needed = account.status == RECONNECT_NEEDED
        out.data_origin = account.data_origin
        out.email_masked = mask_email(account.email)
        out.scope = account.scope or None
        out.window_after, out.window_before = account.window_after, account.window_before
        out.label_id, out.label_name = account.label_id, account.label_name
        out.create_cards = account.create_cards
        out.imported = account.imported_at is not None
        out.imported_at = aware(account.imported_at)
        out.syncing = _lease_active(account)
        out.last_sync_at = aware(account.last_sync_at)
        out.last_success_at = aware(account.last_success_at)
        out.next_sync_at = aware(account.next_sync_at)
        if account.last_error_code:
            out.last_error = GmailSyncErrorOut(
                code=account.last_error_code,
                message=account.last_error_message or AppError.user_message,
                at=aware(account.last_error_at),
            )
        out.evidence_count = _count(session, GmailEvidence, GmailEvidence.account_id == account.id)
        out.review_open = _count(
            session,
            GmailReviewItem,
            GmailReviewItem.account_id == account.id,
            GmailReviewItem.status == "open",
        )
        out.has_imported_data = _has_imported_data(session, account)
        if account.data_origin == ORIGIN_FIXTURE:
            out.fixture = _fixture_state(account)
        account_id = account.id
    latest = runs.latest(run_subject(account_id))
    if latest is not None and latest.active:
        out.active_run_id, out.syncing = latest.id, True
    return out


def consent_info(after: date | None = None, before: date | None = None) -> GmailConsentInfoOut:
    """What connecting means, for the chosen window. Shown before any connection is made."""
    after, before = check_window(after, before)
    offline = get_settings().offline_mode
    return GmailConsentInfoOut(
        data_origin=ORIGIN_FIXTURE if offline else ORIGIN_LIVE,
        scope=oauth.GMAIL_READONLY,
        scope_title=SCOPE_TITLE,
        summary=(
            "Offline mode: a synthetic demo mailbox with invented people and employers is "
            "connected. Google is not contacted."
            if offline
            else "Job-Copilot asks Google for read-only access to your Gmail. It can read "
            "messages; it cannot send, delete or change anything. Google's consent screen "
            "describes this access as “View your email messages and settings”."
        ),
        what_is_read=[
            "Only messages that match fixed searches for job applications (German and "
            "English): applications you sent, receipts, interview invitations, offers and "
            "rejections, inside the dates below.",
            "First the headers (sender, recipient, subject, date). The text of a message is "
            "read only when the headers look like application mail, to find the employer, "
            "the role and a reference number.",
            "Job-alert emails from LinkedIn, Stepstone or XING only if you switched on alert "
            "import for that portal in job discovery.",
        ],
        what_is_stored=[
            "Per job-related message: Gmail's message and thread id, the date, the sender's "
            "domain, the subject (at most 200 characters), the kind of message, the few words "
            "that led to that decision, employer, role and reference number, and the card it "
            "belongs to.",
            "The access tokens, encrypted, on this server. They are never shown or logged.",
        ],
        what_never_happens=[
            "No message text and no attachment is stored. Attachments are never downloaded.",
            "Nothing is stored about mail that is not about your applications.",
            "No email content is sent to an AI model: messages are classified by fixed rules "
            "on this server.",
            "No email is sent, deleted, archived or labelled: the access is read-only.",
            "No reply for a long time is never treated as a rejection.",
        ],
        processing="Fixed rules on this server (German and English). No AI model reads mail.",
        window_after=after,
        window_before=before,
        window_text=_window_text(after, before),
        how_to_disconnect=(
            "“Disconnect” revokes the access at Google and deletes the tokens here; "
            "“Delete imported data” removes what was kept about your messages. You can also "
            "remove the access in your Google account under “Third-party apps & services”."
        ),
    )


# ---------------------------------------------------------------- connecting


def start_oauth(
    after: date | None, before: date | None, session_token: str, acknowledged: bool
) -> GmailOAuthStartOut:
    """Begin the Google sign-in for the chosen window.

    Raises:
        InvalidInputError: the explanation was not acknowledged, or the window is invalid.
        GmailNotConfiguredError / TokenKeyError: the server is not set up for Gmail.
        OfflineOnlyError: offline mode never contacts Google.
    """
    if not acknowledged:
        raise InvalidInputError(
            {"consent_acknowledged": "Please read and confirm what will be accessed first."}
        )
    if get_settings().offline_mode:
        raise OfflineOnlyError(
            "live sign-in in offline mode",
            user_message="Offline mode doesn't contact Google. Connect the demo mailbox instead.",
        )
    after, before = check_window(after, before)
    url, expires = oauth.begin(after, before, session_token)
    return GmailOAuthStartOut(authorization_url=url, expires_at=expires)


def _connect(
    session: Session,
    *,
    email: str,
    origin: str,
    scope: str,
    after: date,
    before: date | None,
    token_ciphertext: str | None,
) -> GmailAccount:
    """Create the user's mailbox row or reconnect the existing one (same mailbox keeps its
    cursor and imported data; a different mailbox is refused while old data exists)."""
    now = clock.now()
    account = get_account(session)
    if account is None:
        account = GmailAccount(
            user_id=current_user_id(), email=email, data_origin=origin, window_after=after
        )
    elif account.data_origin != origin or account.email.lower() != email.lower():
        if _has_imported_data(session, account):
            raise AccountMismatchError("another mailbox's data is still stored")
        _reset_cursor(account)
        account.email, account.data_origin = email, origin
        account.label_id = account.label_name = None
        account.fixture_step, account.fixture_anchor = 0, None
    account.status = CONNECTED
    account.scope = scope
    account.token_ciphertext = token_ciphertext
    account.window_after, account.window_before = after, before
    account.connected_at = account.updated_at = now
    account.last_error_code = account.last_error_message = account.last_error_at = None
    account.lease_owner = account.lease_until = None
    if origin == ORIGIN_FIXTURE and account.fixture_anchor is None:
        account.fixture_anchor = now
    if account.imported_at is not None:
        account.next_sync_at = now  # background sync resumes after a reconnect
    session.add(account)
    return account


def finish_oauth(state: str, code: str, session_token: str) -> GmailStatusOut:
    """Complete the Google sign-in: validate the callback, check the scope, store the tokens
    encrypted. A grant that can't be stored is revoked, never kept.

    Raises:
        OAuthStateError, ScopeMismatchError, GmailOAuthError, AccountMismatchError,
        GmailNotConfiguredError, GmailApiError.
    """
    http = google_http()
    grant = oauth.complete(state, code, session_token, http)
    try:
        profile = HttpGmailClient(lambda _force: grant.tokens.access_token, http).get_profile()
        with repo.session_scope() as session:
            _connect(
                session,
                email=profile.email,
                origin=ORIGIN_LIVE,
                scope=grant.scope,
                after=grant.window_after,
                before=grant.window_before,
                token_ciphertext=crypto.encrypt_tokens(grant.tokens),
            )
    except AppError:
        oauth.revoke(grant.tokens.refresh_token, http)
        raise
    logger.info("Gmail connected (read-only)")
    return status()


def connect_fixture(after: date | None, before: date | None, acknowledged: bool) -> GmailStatusOut:
    """Offline mode: connect the synthetic mailbox. No Google account, no network, no tokens.

    Raises:
        OfflineOnlyError: the server is not in offline mode.
        InvalidInputError: the explanation was not acknowledged, or the window is invalid.
    """
    if not get_settings().offline_mode:
        raise OfflineOnlyError("fixture mailbox outside offline mode")
    if not acknowledged:
        raise InvalidInputError(
            {"consent_acknowledged": "Please read and confirm what will be accessed first."}
        )
    after, before = check_window(after, before)
    with repo.session_scope() as session:
        _connect(
            session,
            email=load_mailbox()["profile"]["emailAddress"],
            origin=ORIGIN_FIXTURE,
            scope=oauth.GMAIL_READONLY,
            after=after,
            before=before,
            token_ciphertext=None,
        )
    return status()


def _fixture_state(account: GmailAccount) -> GmailFixtureStateOut:
    last = max_step()
    return GmailFixtureStateOut(
        step=account.fixture_step, max_step=last, more_mail=account.fixture_step < last
    )


def advance_fixture() -> GmailFixtureStateOut:
    """Offline demo: let the next batch of synthetic mail "arrive". The next sync finds it."""
    with repo.session_scope() as session:
        account = require_connected(session)
        if account.data_origin != ORIGIN_FIXTURE or not get_settings().offline_mode:
            raise OfflineOnlyError("not a fixture mailbox")
        account.fixture_step = min(account.fixture_step + 1, max_step())
        session.add(account)
        return _fixture_state(account)


# ---------------------------------------------------------------- the mailbox client


def make_client(account: GmailAccount) -> GmailClient:
    """The mailbox behind an account: the synthetic one in offline mode, Gmail otherwise.

    Raises:
        OfflineOnlyError: a demo mailbox outside offline mode, or a real one inside it
            (offline mode never contacts Google).
    """
    offline = get_settings().offline_mode
    if account.data_origin == ORIGIN_FIXTURE:
        if not offline:
            raise OfflineOnlyError("fixture mailbox outside offline mode")
        return FixtureGmailClient(
            step=account.fixture_step, anchor=aware(account.fixture_anchor) or clock.now()
        )
    if offline:
        raise OfflineOnlyError(
            "live mailbox in offline mode",
            user_message="Offline mode doesn't contact Google, so your mailbox isn't synced.",
        )
    http = google_http()
    return HttpGmailClient(oauth.access_token_provider(http), http)


def _current_client() -> tuple[GmailAccount, GmailClient]:
    with repo.session_scope() as session:
        account = require_connected(session)
        session.expunge(account)
    return account, make_client(account)


def list_labels() -> list[GmailLabelOut]:
    """The mailbox's labels, for the "limit to a label" picker."""
    _account, client = _current_client()
    return [
        GmailLabelOut(id=label.id, name=label.name, type=label.type, data_origin=client.data_origin)
        for label in client.list_labels()
    ]


def set_window(
    after: date | None,
    before: date | None,
    label_id: str | None,
    create_cards: bool | None = None,
) -> GmailStatusOut:
    """Change what the sync may look at: the dates and, optionally, one Gmail label.

    Applies to the next preview and import and to new mail. Evidence already imported stays.

    Raises:
        InvalidInputError: invalid dates, or a label the mailbox doesn't have.
        SyncInProgressError: a sync is running or stopped half-way.
    """
    after, before = check_window(after, before)
    account, client = _current_client()
    label_name = None
    if label_id:
        names = {label.id: label.name for label in client.list_labels()}
        if label_id not in names:
            raise InvalidInputError({"label_id": "This mailbox has no such label."})
        label_name = names[label_id]
    with repo.session_scope() as session:
        account = require_connected(session)
        if account.sync_phase != PHASE_IDLE or _lease_active(account):
            raise SyncInProgressError("window change during a sync")
        account.window_after, account.window_before = after, before
        account.label_id, account.label_name = label_id or None, label_name
        if create_cards is not None:
            account.create_cards = create_cards
        account.updated_at = clock.now()
        session.add(account)
    return status()


# ---------------------------------------------------------------- preview, import, sync


def account_subject() -> str:
    """The run subject of the current user's connected mailbox.

    Raises:
        GmailNotConnectedError / GmailReconnectNeededError.
    """
    with repo.session_scope() as session:
        return run_subject(require_connected(session).id)


def preview(limit: int = sync.PREVIEW_DEFAULT_LIMIT) -> GmailPreviewOut:
    """What an import would do, without writing anything about the mailbox."""
    _account, client = _current_client()
    return GmailPreviewOut.model_validate(dataclasses.asdict(sync.preview(client, limit)))


def _delete_runs(account_id: int, kinds: tuple[str, ...]) -> None:
    """Remove finished runs of a mailbox (a preview's result lists subjects of messages)."""
    with repo.session_scope() as session:
        rows = session.exec(
            select(Run).where(
                Run.user_id == current_user_id(),
                Run.subject == run_subject(account_id),
                Run.kind.in_(kinds),
                Run.status.not_in(runs.ACTIVE),
            )
        ).all()
        for row in rows:
            session.delete(row)


def _result(stats: sync.SyncResult) -> GmailSyncResultOut:
    return GmailSyncResultOut.model_validate(dataclasses.asdict(stats))


def import_mailbox(
    create_cards: bool = True, on_progress: sync.ProgressFn | None = None
) -> GmailSyncResultOut:
    """The explicit import: a full sync of the chosen window; background sync starts after.

    The preview that preceded it is deleted: its rows are not needed once the import ran.
    """
    account, client = _current_client()
    _delete_runs(account.id, (RUN_PREVIEW,))
    stats = sync.run_sync(
        client, start_import=True, create_cards=create_cards, on_progress=on_progress
    )
    return _result(stats)


def sync_now(
    on_progress: sync.ProgressFn | None = None, budget_seconds: float = 600.0
) -> GmailSyncResultOut:
    """Check for new mail from the stored cursor ("Sync now" and the background sync)."""
    _account, client = _current_client()
    return _result(sync.run_sync(client, on_progress=on_progress, budget_seconds=budget_seconds))


def postpone_if_due() -> None:
    """After a failed background sync: make sure the mailbox is not due again at once."""
    now = clock.now()
    with repo.session_scope() as session:
        account = get_account(session)
        due = aware(account.next_sync_at) if account is not None else None
        if account is not None and due is not None and due <= now:
            minutes = get_settings().gmail_sync_interval_minutes
            account.next_sync_at = now + timedelta(minutes=minutes)
            session.add(account)


def latest_run(kind: str) -> runs.RunView | None:
    """The newest preview, import or sync run of the current user's mailbox."""
    with repo.session_scope() as session:
        account = get_account(session)
        if account is None:
            return None
        subject = run_subject(account.id)
    return runs.latest(subject, kind)


# ---------------------------------------------------------------- disconnect and delete


def _stored_refresh_token(account: GmailAccount) -> str | None:
    """The refresh token to revoke, or None if there is none or it can't be decrypted."""
    if not account.token_ciphertext:
        return None
    try:
        return crypto.decrypt_tokens(account.token_ciphertext).refresh_token
    except (GmailReconnectNeededError, TokenKeyError, ValueError, KeyError):
        return None


def _drop_tokens(session: Session, account: GmailAccount) -> None:
    account.token_ciphertext = None
    account.status = DISCONNECTED
    account.next_sync_at = None  # the background sync skips this mailbox from now on
    account.lease_owner = account.lease_until = None
    account.updated_at = clock.now()
    session.add(account)
    for row in session.exec(
        select(GmailOAuthState).where(GmailOAuthState.user_id == account.user_id)
    ).all():
        session.delete(row)


def _delete_data(session: Session, account: GmailAccount, delete_created_cards: bool):
    """Delete evidence, review items and the cursor. Returns (evidence, review items, cards)."""
    evidence = session.exec(
        select(GmailEvidence).where(GmailEvidence.account_id == account.id)
    ).all()
    created = sorted({row.job_id for row in evidence if row.created_card and row.job_id})
    items = session.exec(
        select(GmailReviewItem).where(GmailReviewItem.account_id == account.id)
    ).all()
    for row in [*items, *evidence]:
        session.delete(row)
    for row in session.exec(
        select(Run).where(Run.user_id == account.user_id, Run.subject == run_subject(account.id))
    ).all():
        session.delete(row)
    _reset_cursor(account)
    if account.status == DISCONNECTED:
        session.delete(account)  # nothing is left to keep the row for
    else:
        session.add(account)
    session.flush()
    cards = 0
    if delete_created_cards:
        for job_id in created:
            if repo.owns_job(session, job_id):
                repo.delete_job(session, job_id)
                cards += 1
    return len(evidence), len(items), cards


def delete_imported_data(delete_created_cards: bool = False) -> GmailDeleteDataOut:
    """Delete what was kept about the mailbox: evidence, review items, previews, the cursor.

    Cards stay on the board unless `delete_created_cards` is set, which removes the cards the
    import created. A connected mailbox stays connected ("not imported yet"); a disconnected
    one is forgotten entirely.

    Raises:
        SyncInProgressError: a sync holds the mailbox right now.
    """
    with repo.session_scope() as session:
        account = get_account(session)
        counts = (0, 0, 0)
        if account is not None:
            if _lease_active(account):
                raise SyncInProgressError("delete during a sync")
            counts = _delete_data(session, account, delete_created_cards)
    logger.info("Imported Gmail data deleted (%d evidence rows)", counts[0])
    return GmailDeleteDataOut(
        evidence_deleted=counts[0],
        review_items_deleted=counts[1],
        cards_deleted=counts[2],
        status=status(),
    )


def disconnect(delete_data: bool = False, delete_created_cards: bool = False) -> GmailDisconnectOut:
    """Disconnect the mailbox: delete the tokens here, stop the background sync, and revoke
    the access at Google. Imported data stays unless `delete_data` is set.

    The tokens are deleted first and for certain; revoking is then attempted with a short
    time limit. If Google can't be reached, the answer says so (`revoked=False`).
    """
    with repo.session_scope() as session:
        account = get_account(session)
        refresh_token = _stored_refresh_token(account) if account is not None else None
        had_tokens = account is not None and account.token_ciphertext is not None
        if account is not None:
            _drop_tokens(session, account)
    revoked = oauth.revoke(refresh_token, google_http()) if refresh_token else None
    deleted = delete_imported_data(delete_created_cards) if delete_data else None
    if revoked is False:
        message = (
            "Disconnected and the saved access deleted. Google couldn't be reached to revoke "
            "it: please also remove Job-Copilot in your Google account under “Third-party "
            "apps & services”."
        )
    elif had_tokens and revoked is None:
        message = (
            "Disconnected and the saved access deleted. It could not be read to revoke it at "
            "Google: please also remove Job-Copilot in your Google account."
        )
    else:
        message = "Disconnected. Background sync is off and the saved access is deleted."
    logger.info("Gmail disconnected (revoked=%s)", revoked)
    return GmailDisconnectOut(
        revoked=revoked,
        tokens_deleted=True,
        data_deleted=deleted,
        message=message,
        status=status(),
    )


def delete_everything() -> None:
    """ "Delete all my data": revoke the access, then remove every Gmail row of the user."""
    with repo.session_scope() as session:
        account = get_account(session)
        refresh_token = _stored_refresh_token(account) if account is not None else None
        if account is not None:
            _drop_tokens(session, account)
            _delete_data(session, account, delete_created_cards=False)
    if refresh_token:
        oauth.revoke(refresh_token, google_http())
