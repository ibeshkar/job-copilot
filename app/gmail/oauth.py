# What: Google's OAuth 2.0 authorisation-code flow for a server-side web app, asking for
#       read-only Gmail access and nothing else: build the consent URL, validate the callback,
#       exchange and refresh tokens, revoke them.
# Why: the app needs to read application mail, never to send or change it. The flow asks for
#      exactly `gmail.readonly`, and a grant that carries more or less is refused and revoked.
#      `state` is random, stored hashed and tied to the browser session that started the
#      sign-in; PKCE (S256) ties the code exchange to the same start. Tokens are encrypted
#      before they are stored and never appear in a response or a log line.
# Used by: app/gmail/service.py, app/api/routers/gmail.py, tests/test_gmail_oauth.py.
#
# Fixed endpoints (Google "Using OAuth 2.0 for Web Server Applications"):
#   https://accounts.google.com/o/oauth2/v2/auth · https://oauth2.googleapis.com/token ·
#   https://oauth2.googleapis.com/revoke

import base64
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from sqlmodel import select

from app.config import get_settings
from app.db import repo
from app.gmail import clock, crypto
from app.gmail.client import GoogleHttp
from app.gmail.crypto import TokenSet
from app.gmail.errors import (
    GmailApiError,
    GmailNotConfiguredError,
    GmailNotConnectedError,
    GmailOAuthError,
    GmailReconnectNeededError,
    OAuthStateError,
    ScopeMismatchError,
    TokenKeyError,
)
from app.gmail.models import RECONNECT_NEEDED, GmailOAuthState, aware
from app.gmail.store import get_account
from app.identity import current_user_id
from app.utils.logging import get_logger

logger = get_logger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
STATE_TTL = timedelta(minutes=10)
_EXPIRY_MARGIN = timedelta(seconds=60)


@dataclass(frozen=True)
class Configuration:
    """Whether the live Google flow can run, and which settings are missing."""

    configured: bool
    missing: tuple[str, ...]


@dataclass(frozen=True)
class Grant:
    """The result of a completed sign-in."""

    tokens: TokenSet
    scope: str
    window_after: date
    window_before: date | None


def configuration() -> Configuration:
    settings = get_settings()
    missing = [
        name
        for name, value in (
            ("GOOGLE_CLIENT_ID", settings.google_client_id),
            ("GOOGLE_CLIENT_SECRET", settings.google_client_secret),
            ("GOOGLE_REDIRECT_URI", settings.google_redirect_uri),
        )
        if not value
    ]
    if not crypto.key_configured():
        missing.append("TOKEN_ENCRYPTION_KEY")
    return Configuration(configured=not missing, missing=tuple(missing))


def require_configured() -> None:
    """Raises TokenKeyError / GmailNotConfiguredError with setup instructions."""
    missing = configuration().missing
    if "TOKEN_ENCRYPTION_KEY" in missing:
        raise TokenKeyError("token encryption key missing or invalid")
    if missing:
        raise GmailNotConfiguredError(f"missing settings: {', '.join(missing)}")


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def code_challenge(verifier: str) -> str:
    """PKCE S256: base64url(SHA-256(verifier)) without padding (RFC 7636)."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def begin(after: date, before: date | None, session_token: str) -> tuple[str, datetime]:
    """Start a sign-in for the current user. Returns (Google's consent URL, when it expires).

    Args:
        after, before: the sync window the user chose and was shown before connecting.
        session_token: the user's session cookie; the callback must arrive with the same one.

    Raises:
        GmailNotConfiguredError / TokenKeyError: the server lacks a setting.
    """
    require_configured()
    settings = get_settings()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)  # 86 characters from the unreserved set
    expires = clock.now() + STATE_TTL
    user_id = current_user_id()
    with repo.session_scope() as session:
        stale = session.exec(select(GmailOAuthState).where(GmailOAuthState.user_id == user_id))
        for row in stale.all():
            session.delete(row)  # one sign-in at a time per user; older links stop working
        session.add(
            GmailOAuthState(
                state_hash=_sha256(state),
                user_id=user_id,
                session_hash=_sha256(session_token),
                verifier_ciphertext=crypto.encrypt_text(verifier),
                window_after=after,
                window_before=before,
                created_at=clock.now(),
                expires_at=expires,
            )
        )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GMAIL_READONLY,
        "access_type": "offline",  # a refresh token, so background sync works
        "prompt": "consent",  # always show the consent screen and return a refresh token
        "include_granted_scopes": "false",  # never merge in scopes granted elsewhere
        "state": state,
        "code_challenge": code_challenge(verifier),
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}", expires


def _take_state(state: str, session_token: str) -> GmailOAuthState:
    """Look up and delete the sign-in a callback belongs to (single use).

    Raises:
        OAuthStateError: unknown, expired, another user's, or another browser session's.
    """
    with repo.session_scope() as session:
        stored = session.get(GmailOAuthState, _sha256(state)) if state else None
        if stored is None:
            raise OAuthStateError("unknown state")
        row = GmailOAuthState(**stored.model_dump())  # a copy that outlives the delete
        session.delete(stored)
    if row.user_id != current_user_id():
        raise OAuthStateError("state belongs to another user")
    if not secrets.compare_digest(row.session_hash, _sha256(session_token)):
        raise OAuthStateError("state belongs to another session")
    if aware(row.expires_at) <= clock.now():
        raise OAuthStateError("state expired")
    return row


def _tokens_from(body: dict, refresh_token: str | None = None) -> TokenSet:
    refresh = body.get("refresh_token") or refresh_token
    access = body.get("access_token")
    if not access or not refresh:
        raise GmailOAuthError(
            "token response without access or refresh token",
            user_message="Google didn't grant offline access. Remove Job-Copilot under "
            "“Third-party access” in your Google account, then connect again.",
        )
    lifetime = int(body.get("expires_in") or 3600)
    return TokenSet(access, refresh, clock.now() + timedelta(seconds=lifetime))


def _oauth_error(response) -> str:
    """The `error` code of an OAuth error answer ("invalid_grant", "invalid_client", …)."""
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("error") or "") if isinstance(body, dict) else ""


def scope_is_exact(scope: str) -> bool:
    """True only for exactly read-only Gmail: no extra scope, none missing."""
    return set(scope.split()) == {GMAIL_READONLY}


def complete(state: str, code: str, session_token: str, http: GoogleHttp | None = None) -> Grant:
    """Finish the sign-in: validate `state`, exchange the code (with the PKCE verifier), and
    check that Google granted exactly read-only access.

    Raises:
        OAuthStateError: the callback doesn't belong to a sign-in this session started.
        ScopeMismatchError: more or less than `gmail.readonly` was granted (token revoked).
        GmailOAuthError: Google refused the code.
    """
    require_configured()
    row = _take_state(state, session_token)
    if not code:
        raise GmailOAuthError("callback without a code")
    settings = get_settings()
    http = http or GoogleHttp()
    response = http.request(
        "POST",
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": settings.google_client_id or "",
            "client_secret": settings.google_client_secret.get_secret_value()
            if settings.google_client_secret
            else "",
            "redirect_uri": settings.google_redirect_uri or "",
            "code_verifier": crypto.decrypt_text(row.verifier_ciphertext),
        },
    )
    if response.status_code != 200:
        logger.warning("Google refused the authorisation code (HTTP %d)", response.status_code)
        raise GmailOAuthError("code exchange refused")
    body = response.json()
    tokens = _tokens_from(body)
    scope = str(body.get("scope") or "")
    if not scope_is_exact(scope):
        revoke(tokens.refresh_token, http)
        raise ScopeMismatchError("granted scope is not exactly gmail.readonly")
    return Grant(tokens, scope, row.window_after, row.window_before)


def refresh(tokens: TokenSet, http: GoogleHttp | None = None) -> TokenSet:
    """Get a new access token.

    Raises:
        GmailReconnectNeededError: Google answered `invalid_grant` (revoked, expired, password
            changed) or returned a different scope.
        GmailApiError: Google could not be reached.
    """
    settings = get_settings()
    response = (http or GoogleHttp()).request(
        "POST",
        TOKEN_URL,
        data={
            "grant_type": "refresh_token",
            "refresh_token": tokens.refresh_token,
            "client_id": settings.google_client_id or "",
            "client_secret": settings.google_client_secret.get_secret_value()
            if settings.google_client_secret
            else "",
        },
    )
    if response.status_code in (400, 401):
        if _oauth_error(response) == "invalid_grant":
            raise GmailReconnectNeededError("refresh token rejected")
        # invalid_client and friends: the server's own credentials are wrong.
        raise GmailNotConfiguredError(
            "client credentials rejected",
            user_message="Google rejected this server's client id or secret. Check "
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (see docs/GMAIL_SETUP.md).",
        )
    if response.status_code != 200:
        raise GmailApiError(f"token refresh answered HTTP {response.status_code}")
    body = response.json()
    if body.get("scope") and not scope_is_exact(str(body["scope"])):
        raise GmailReconnectNeededError("refreshed token has a different scope")
    return _tokens_from(body, tokens.refresh_token)


def revoke(token: str, http: GoogleHttp | None = None) -> bool:
    """Revoke a token at Google (revoking a refresh token also ends its access tokens).

    True if Google confirmed (HTTP 200) or said the token is no longer valid (HTTP 400 with
    `invalid_token`: nothing is left to revoke). False if Google could not be reached or
    answered anything else; the caller then tells the user to remove the access by hand.
    """
    try:
        response = (http or GoogleHttp(budget_seconds=10.0)).request(
            "POST", REVOKE_URL, data={"token": token}
        )
    except GmailApiError:
        return False
    if response.status_code == 200:
        return True
    return response.status_code == 400 and _oauth_error(response) == "invalid_token"


def access_token_provider(http: GoogleHttp | None = None) -> Callable[[bool], str]:
    """A function that returns a valid access token for the current user's mailbox.

    It refreshes the token when it is about to expire (or when called with True), stores the
    new one encrypted, and marks the mailbox "reconnect needed" when Google refuses.
    """

    def provide(force_refresh: bool) -> str:
        with repo.session_scope() as session:
            account = get_account(session)
            if account is None or not account.token_ciphertext:
                raise GmailNotConnectedError("no stored tokens")
            tokens = crypto.decrypt_tokens(account.token_ciphertext)
        if not force_refresh and tokens.expires_at - _EXPIRY_MARGIN > clock.now():
            return tokens.access_token
        try:
            fresh = refresh(tokens, http)
        except GmailReconnectNeededError:
            mark_reconnect_needed()
            raise
        with repo.session_scope() as session:
            account = get_account(session)
            if account is not None and account.token_ciphertext:
                account.token_ciphertext = crypto.encrypt_tokens(fresh)
                session.add(account)
        return fresh.access_token

    return provide


def mark_reconnect_needed() -> None:
    """Remember that Google rejected the stored authorisation; background sync stops."""
    with repo.session_scope() as session:
        account = get_account(session)
        if account is None:
            return
        account.status = RECONNECT_NEEDED
        account.next_sync_at = None
        account.last_error_code = GmailReconnectNeededError.code
        account.last_error_message = GmailReconnectNeededError.user_message
        account.last_error_at = clock.now()
        session.add(account)
    logger.warning("Gmail authorisation rejected; reconnect needed")
