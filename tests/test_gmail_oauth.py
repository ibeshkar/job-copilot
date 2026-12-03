# What: tests for the Google sign-in: token encryption at rest, the exact read-only scope,
#       `state` + PKCE validation, refresh, revoke, and failing closed without an encryption
#       key.
# Why: this is the security boundary of the mailbox integration. A stolen database must not
#      contain a usable token, a callback must belong to the session that started the sign-in,
#      and a grant that carries more or less than `gmail.readonly` must be thrown away.
#      Google is an in-memory stub (tests/gmail_fakes.py); the live flow is NOT exercised.

import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from sqlmodel import select

from app.config import PROJECT_ROOT
from app.db import repo
from app.gmail import crypto, oauth, service
from app.gmail.crypto import TokenSet
from app.gmail.errors import (
    AccountMismatchError,
    GmailNotConfiguredError,
    GmailOAuthError,
    GmailReconnectNeededError,
    OAuthStateError,
    ScopeMismatchError,
    TokenKeyError,
)
from app.gmail.models import RECONNECT_NEEDED, GmailAccount, GmailEvidence, GmailOAuthState
from app.identity import UserContext, use_user
from tests.gmail_fakes import FERNET_KEY, REDIRECT_URI, START, GoogleStub, install_clock

ALICE = UserContext(id=21, namespace="ualice")
BOB = UserContext(id=22, namespace="ubob")
SESSION = "session-cookie-of-alice"
AFTER = (START - timedelta(days=90)).date()


@pytest.fixture
def live(app_db, monkeypatch):
    """A server configured for the live Google flow, with Google replaced by a stub."""
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("JOBCOPILOT_OFFLINE", "false")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-value")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", FERNET_KEY)
    clear_app_caches()
    stub = GoogleStub()
    monkeypatch.setattr(service, "google_http", stub.http)
    stub.clock = install_clock(monkeypatch)
    return stub


def begin(session_token: str = SESSION) -> tuple[str, dict[str, str]]:
    """Start a sign-in; returns (the state value, the consent URL's parameters)."""
    url, _expires = oauth.begin(AFTER, None, session_token)
    params = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
    return params["state"], params | {"_url": url}


# ---------------------------------------------------------------- encryption at rest


def test_tokens_round_trip_and_the_ciphertext_shows_nothing(live) -> None:
    tokens = TokenSet("access-token-value", "refresh-token-value", START)

    ciphertext = crypto.encrypt_tokens(tokens)

    assert "access-token-value" not in ciphertext and "refresh-token-value" not in ciphertext
    assert crypto.decrypt_tokens(ciphertext) == tokens
    assert "access-token-value" not in repr(tokens) and "refresh-token-value" not in repr(tokens)


def test_a_changed_ciphertext_or_another_key_is_rejected(live, monkeypatch) -> None:
    from tests.conftest import clear_app_caches

    ciphertext = crypto.encrypt_text("refresh-token-value")
    with pytest.raises(GmailReconnectNeededError):
        crypto.decrypt_text(ciphertext[:-4] + "AAAA")

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    clear_app_caches()
    with pytest.raises(GmailReconnectNeededError):
        crypto.decrypt_text(ciphertext)


@pytest.mark.parametrize("key", ["", "not-a-fernet-key"])
def test_without_a_usable_key_connecting_fails_closed(live, monkeypatch, key: str) -> None:
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", key)
    clear_app_caches()

    assert "TOKEN_ENCRYPTION_KEY" in oauth.configuration().missing
    with use_user(ALICE), pytest.raises(TokenKeyError) as caught:
        service.start_oauth(AFTER, None, SESSION, acknowledged=True)

    assert caught.value.code == "gmail_token_key_missing" and caught.value.http_status == 503
    assert "TOKEN_ENCRYPTION_KEY" in caught.value.user_message
    with pytest.raises(TokenKeyError):
        crypto.encrypt_text("anything")  # nothing can be stored unencrypted instead
    assert live.requests == []


def test_missing_client_settings_are_named(live, monkeypatch) -> None:
    from tests.conftest import clear_app_caches

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "")
    clear_app_caches()

    assert set(oauth.configuration().missing) == {"GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"}
    with use_user(ALICE), pytest.raises(GmailNotConfiguredError) as caught:
        service.start_oauth(AFTER, None, SESSION, acknowledged=True)
    assert caught.value.code == "gmail_not_configured"
    assert service.status().configured is False


# ---------------------------------------------------------------- the consent URL


def test_the_consent_url_asks_for_exactly_read_only_access(live) -> None:
    with use_user(ALICE):
        _state, params = begin()

    url = urlsplit(params["_url"])
    assert (url.scheme, url.netloc, url.path) == (
        "https",
        "accounts.google.com",
        "/o/oauth2/v2/auth",
    )
    assert params["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    assert params["response_type"] == "code" and params["access_type"] == "offline"
    assert params["redirect_uri"] == REDIRECT_URI  # the configured one, never from a request
    assert params["include_granted_scopes"] == "false"
    assert params["code_challenge_method"] == "S256" and len(params["code_challenge"]) == 43
    assert len(params["state"]) >= 32


def test_no_other_google_scope_appears_anywhere_in_the_integration() -> None:
    """The source itself: `gmail.readonly` is the only scope; no send or modify permission."""
    sources = [*Path(PROJECT_ROOT / "app" / "gmail").glob("*.py")]
    sources.append(PROJECT_ROOT / "app" / "api" / "routers" / "gmail.py")
    scopes: set[str] = set()
    for path in sources:
        text = path.read_text(encoding="utf-8")
        scopes |= set(re.findall(r"googleapis\.com/auth/([\w.]+)", text))
        assert "https://mail.google.com" not in text, path  # the full-access scope
    assert scopes == {"gmail.readonly"}
    assert oauth.scope_is_exact(oauth.GMAIL_READONLY)


def test_the_start_requires_the_explanation_to_be_acknowledged(live) -> None:
    from app.utils.errors import InvalidInputError

    with use_user(ALICE), pytest.raises(InvalidInputError) as caught:
        service.start_oauth(AFTER, None, SESSION, acknowledged=False)
    assert "consent_acknowledged" in caught.value.errors


def test_state_and_verifier_are_not_stored_in_the_clear(live) -> None:
    with use_user(ALICE):
        state, params = begin()
    with repo.session_scope() as session:
        row = session.exec(select(GmailOAuthState)).one()
        assert row.state_hash != state and len(row.state_hash) == 64
        assert row.session_hash != SESSION and row.user_id == ALICE.id
        verifier = crypto.decrypt_text(row.verifier_ciphertext)
    assert verifier not in row.verifier_ciphertext
    assert oauth.code_challenge(verifier) == params["code_challenge"]


# ---------------------------------------------------------------- the callback


def test_the_code_is_exchanged_with_the_pkce_verifier_and_the_fixed_redirect(live) -> None:
    with use_user(ALICE):
        state, params = begin()
        grant = oauth.complete(state, live.code, SESSION, live.http())

    form = live.token_forms[0]
    assert form["grant_type"] == "authorization_code" and form["code"] == live.code
    assert form["redirect_uri"] == REDIRECT_URI
    assert oauth.code_challenge(form["code_verifier"]) == params["code_challenge"]
    assert grant.scope == oauth.GMAIL_READONLY and grant.window_after == AFTER
    assert grant.tokens.expires_at == START + timedelta(seconds=3600)


def test_a_callback_must_belong_to_the_session_and_user_that_started_it(live) -> None:
    with use_user(ALICE):
        state, _ = begin()
        with pytest.raises(OAuthStateError):
            oauth.complete("made-up-state", live.code, SESSION, live.http())
        with pytest.raises(OAuthStateError):
            oauth.complete("", live.code, SESSION, live.http())

    with use_user(ALICE):
        with pytest.raises(OAuthStateError):  # the right state, another browser session
            oauth.complete(state, live.code, "session-cookie-of-someone-else", live.http())
        with pytest.raises(OAuthStateError):  # and that attempt used the state up
            oauth.complete(state, live.code, SESSION, live.http())

    with use_user(ALICE):
        state, _ = begin()
    with use_user(BOB), pytest.raises(OAuthStateError):  # another signed-in user
        oauth.complete(state, live.code, SESSION, live.http())

    assert live.token_forms == []  # Google was never asked for a token


def test_a_state_expires_and_works_only_once(live) -> None:
    with use_user(ALICE):
        state, _ = begin()
        live.clock.advance(minutes=11)
        with pytest.raises(OAuthStateError):
            oauth.complete(state, live.code, SESSION, live.http())

        state, _ = begin()
        oauth.complete(state, live.code, SESSION, live.http())
        with pytest.raises(OAuthStateError):
            oauth.complete(state, live.code, SESSION, live.http())  # replay
    assert len(live.token_forms) == 1


def test_a_new_sign_in_invalidates_the_previous_link(live) -> None:
    with use_user(ALICE):
        first, _ = begin()
        second, _ = begin()
        with pytest.raises(OAuthStateError):
            oauth.complete(first, live.code, SESSION, live.http())
        assert oauth.complete(second, live.code, SESSION, live.http()).scope


@pytest.mark.parametrize(
    "granted",
    [
        "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.metadata",
        "https://mail.google.com/",
        "",
    ],
    ids=["more", "another", "full-access", "none"],
)
def test_a_grant_that_is_not_exactly_read_only_is_revoked_and_refused(live, granted) -> None:
    live.scope = granted
    with use_user(ALICE):
        state, _ = begin()
        with pytest.raises(ScopeMismatchError):
            service.finish_oauth(state, live.code, SESSION)

        assert live.revoked == ["rt-1"]
        assert service.status().state == "not_connected"
    with repo.session_scope() as session:
        assert session.exec(select(GmailAccount)).first() is None


def test_a_refused_code_connects_nothing(live) -> None:
    with use_user(ALICE):
        state, _ = begin()
        with pytest.raises(GmailOAuthError):
            service.finish_oauth(state, "wrong-code", SESSION)
        assert service.status().connected is False


# ---------------------------------------------------------------- stored account


def connect(live) -> None:
    state, _ = begin()
    service.finish_oauth(state, live.code, SESSION)


def test_connecting_stores_only_encrypted_tokens(live, app_db) -> None:
    with use_user(ALICE):
        connect(live)
        status = service.status()

    assert status.connected and status.data_origin == "live" and status.configured
    assert status.email_masked == "m•••@example.com" and status.scope == oauth.GMAIL_READONLY
    assert "at-1" not in status.model_dump_json() and "rt-1" not in status.model_dump_json()
    with repo.session_scope() as session:
        account = session.exec(select(GmailAccount)).one()
        assert account.user_id == ALICE.id and account.window_after == AFTER
        assert "rt-1" not in account.token_ciphertext and "at-1" not in account.token_ciphertext
        assert crypto.decrypt_tokens(account.token_ciphertext).refresh_token == "rt-1"
        assert session.exec(select(GmailOAuthState)).first() is None  # the state was used up
    # Nothing in the database files contains a token in the clear.
    for path in app_db.glob("*.db*"):
        content = path.read_bytes()
        assert b"rt-1" not in content and b"at-1" not in content, path.name
        assert b"client-secret-value" not in content


def test_an_expired_access_token_is_refreshed_and_stored_encrypted(live) -> None:
    with use_user(ALICE):
        connect(live)
        provide = oauth.access_token_provider(live.http())
        assert provide(False) == "at-1"

        live.clock.advance(hours=2)
        assert provide(False) == "at-2"

        form = live.token_forms[-1]
        assert form["grant_type"] == "refresh_token" and form["refresh_token"] == "rt-1"
        with repo.session_scope() as session:
            stored = crypto.decrypt_tokens(
                session.exec(select(GmailAccount)).one().token_ciphertext
            )
        assert (stored.access_token, stored.refresh_token) == ("at-2", "rt-1")


def test_invalid_grant_marks_the_mailbox_reconnect_needed(live) -> None:
    with use_user(ALICE):
        connect(live)
        live.clock.advance(hours=2)
        live.refresh_error = "invalid_grant"

        with pytest.raises(GmailReconnectNeededError):
            oauth.access_token_provider(live.http())(False)

        status = service.status()
        assert status.state == RECONNECT_NEEDED and status.reconnect_needed
        assert status.next_sync_at is None and status.last_error.code == "gmail_reconnect_needed"

        # Reconnecting the same mailbox makes it usable again.
        live.refresh_error = None
        connect(live)
        assert service.status().connected


def test_a_refresh_that_returns_another_scope_is_refused(live) -> None:
    with use_user(ALICE):
        connect(live)
        live.scope = "https://www.googleapis.com/auth/gmail.modify"
        tokens = TokenSet("at-1", "rt-1", START)
        with pytest.raises(GmailReconnectNeededError):
            oauth.refresh(tokens, live.http())


def test_revoke_reports_whether_google_confirmed(live) -> None:
    assert oauth.revoke("rt-1", live.http()) is True
    live.revoke_status = 400  # "invalid_token": nothing left to revoke
    assert oauth.revoke("rt-1", live.http()) is True
    live.revoke_error = "invalid_request"  # any other refusal is not a confirmation
    assert oauth.revoke("rt-1", live.http()) is False
    live.revoke_status = 503
    assert oauth.revoke("rt-1", live.http()) is False
    assert all(r.url.host == "oauth2.googleapis.com" for r in live.requests)


def test_disconnect_revokes_at_google_and_deletes_the_tokens(live) -> None:
    with use_user(ALICE):
        connect(live)
        result = service.disconnect()

        assert result.revoked is True and result.tokens_deleted
        assert live.revoked == ["rt-1"]
        assert result.status.state == "disconnected" and not result.status.connected
    with repo.session_scope() as session:
        account = session.exec(select(GmailAccount)).one()
        assert account.token_ciphertext is None and account.next_sync_at is None


def test_disconnect_deletes_the_tokens_even_when_google_is_unreachable(live) -> None:
    with use_user(ALICE):
        connect(live)
        live.revoke_status = 503
        result = service.disconnect()

    assert result.revoked is False and result.tokens_deleted
    assert "Google account" in result.message
    with repo.session_scope() as session:
        assert session.exec(select(GmailAccount)).one().token_ciphertext is None


def test_another_mailbox_is_refused_while_the_first_ones_data_is_kept(live) -> None:
    with use_user(ALICE):
        connect(live)
        with repo.session_scope() as session:
            account = session.exec(select(GmailAccount)).one()
            account.email = "someone.else@example.com"  # as if another address was connected
            session.add(account)
            session.add(
                GmailEvidence(
                    user_id=ALICE.id,
                    account_id=account.id,
                    message_id="m1",
                    thread_id="t1",
                    internal_date=START,
                    direction="received",
                    kind="application_received",
                )
            )
        state, _ = begin()
        with pytest.raises(AccountMismatchError):
            service.finish_oauth(state, live.code, SESSION)
        assert live.revoked == ["rt-1"]  # the new grant was not kept
