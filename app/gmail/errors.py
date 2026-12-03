# What: the typed errors of the Gmail integration, each with a message that is safe to show.
# Why: the web client decides what to offer from `code`: setup instructions, a "Reconnect"
#      button, or a plain retry. Google's own error texts and tokens never reach the user.
# Used by: app/gmail/*, app/api/routers/gmail.py, tests.

from app.utils.errors import AppError, ConfigError, ExternalServiceError

SETUP_HINT = (
    "Gmail isn't set up on this server. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
    "GOOGLE_REDIRECT_URI and TOKEN_ENCRYPTION_KEY, then restart (see docs/GMAIL_SETUP.md)."
)
KEY_HINT = (
    "TOKEN_ENCRYPTION_KEY is missing or not a valid Fernet key, so mailbox tokens can't be "
    "stored safely. Generate one with "
    '`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`'
    ", put it in .env and restart (see docs/GMAIL_SETUP.md)."
)


class GmailNotConfiguredError(ConfigError):
    """Client id, client secret, redirect URI or the token encryption key is missing."""

    code = "gmail_not_configured"
    user_message = SETUP_HINT


class TokenKeyError(GmailNotConfiguredError):
    """The key that encrypts stored tokens is missing or unusable."""

    code = "gmail_token_key_missing"
    user_message = KEY_HINT


class GmailNotConnectedError(AppError):
    """The action needs a connected mailbox."""

    code = "gmail_not_connected"
    http_status = 409
    user_message = "Connect Gmail first."


class ImportRequiredError(AppError):
    """Sync was asked for before the user previewed and confirmed the import."""

    code = "gmail_import_required"
    http_status = 409
    user_message = "Preview and import your past applications first; then syncing starts."


class GmailReconnectNeededError(AppError):
    """Google no longer accepts the stored authorisation (revoked, expired, password change)."""

    code = "gmail_reconnect_needed"
    http_status = 409
    user_message = "Google no longer accepts the saved Gmail access. Please reconnect Gmail."


class GmailOAuthError(AppError):
    """The Google sign-in could not be completed."""

    code = "gmail_oauth_failed"
    http_status = 400
    user_message = "Connecting Gmail didn't work. Please start again from “Connect Gmail”."


class OAuthStateError(GmailOAuthError):
    """The `state` value is unknown, expired, already used or belongs to another session."""

    code = "gmail_oauth_state_invalid"
    user_message = (
        "This Gmail sign-in is no longer valid (it expired or was started in another "
        "browser session). Please start again from “Connect Gmail”."
    )


class ScopeMismatchError(GmailOAuthError):
    """Google granted something other than exactly read-only Gmail access."""

    code = "gmail_scope_mismatch"
    user_message = (
        "Job-Copilot needs exactly read-only Gmail access. The access Google granted was "
        "different, so it was discarded. Please connect again and leave the checkbox ticked."
    )


class AccountMismatchError(GmailOAuthError):
    """A different mailbox than the one whose imported data is still stored."""

    code = "gmail_account_mismatch"
    http_status = 409
    user_message = (
        "A different Gmail address was connected before. Delete its imported data first, "
        "then connect the new address."
    )


class GmailApiError(ExternalServiceError):
    """Gmail did not answer, or answered with an error, after the allowed retries."""

    code = "gmail_unavailable"
    user_message = "Gmail didn't respond. Nothing was lost; the sync will continue next time."


class GmailApiDisabledError(GmailNotConfiguredError):
    """The Gmail API is not enabled for the Google Cloud project."""

    code = "gmail_api_disabled"
    user_message = (
        "The Gmail API isn't enabled for this server's Google Cloud project. Enable it in "
        "the Google Cloud console (see docs/GMAIL_SETUP.md) and try again."
    )


class OfflineOnlyError(AppError):
    """The synthetic mailbox is only available in offline mode."""

    code = "gmail_fixture_unavailable"
    http_status = 409
    user_message = "The demo mailbox is only available in offline mode (JOBCOPILOT_OFFLINE=true)."


class HistoryExpiredError(Exception):
    """Internal: Gmail no longer has history from the stored cursor (HTTP 404)."""


class MessageGoneError(Exception):
    """Internal: the message was deleted between listing and reading it (HTTP 404)."""


class SyncInProgressError(AppError):
    """The mailbox is being synced (or a sync stopped half-way and must finish first)."""

    code = "gmail_sync_in_progress"
    http_status = 409
    retryable = True
    user_message = (
        "A sync of this mailbox is running or unfinished. Press “Sync now” to let it finish, "
        "then try again."
    )


class ReviewResolvedError(AppError):
    """The review item was already confirmed or dismissed."""

    code = "gmail_review_already_resolved"
    http_status = 409
    user_message = "This message was already handled."
