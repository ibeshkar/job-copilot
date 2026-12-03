# What: encrypts and decrypts the OAuth tokens (and the PKCE verifier) before they touch the
#       database, with Fernet and the server's `TOKEN_ENCRYPTION_KEY`.
# Why: a copy of the database file must not be enough to read someone's mailbox. Fernet is
#      authenticated encryption (AES-128-CBC + HMAC-SHA256), so a tampered value is rejected
#      instead of decrypted to garbage.
# Used by: app/gmail/oauth.py, tests/test_gmail_oauth.py.

import json
from dataclasses import dataclass, field
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.gmail.errors import GmailReconnectNeededError, TokenKeyError


@dataclass(frozen=True)
class TokenSet:
    """The tokens of one mailbox. `repr` hides the values so they can't land in a log."""

    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: datetime


def _fernet() -> Fernet:
    """The cipher for stored secrets.

    Raises:
        TokenKeyError: the key is not set or is not a valid Fernet key.
    """
    key = get_settings().token_encryption_key
    if key is None:
        raise TokenKeyError("TOKEN_ENCRYPTION_KEY is not set")
    try:
        return Fernet(key.get_secret_value().encode())
    except (ValueError, TypeError) as exc:
        raise TokenKeyError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key") from exc


def key_configured() -> bool:
    """True when a usable encryption key is set."""
    try:
        _fernet()
    except TokenKeyError:
        return False
    return True


def encrypt_text(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt_text(ciphertext: str) -> str:
    """Raises GmailReconnectNeededError if the value was written with another key or changed."""
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise GmailReconnectNeededError("stored secret can't be decrypted") from exc


def encrypt_tokens(tokens: TokenSet) -> str:
    payload = {
        "access_token": tokens.access_token,
        "refresh_token": tokens.refresh_token,
        "expires_at": tokens.expires_at.isoformat(),
    }
    return encrypt_text(json.dumps(payload))


def decrypt_tokens(ciphertext: str) -> TokenSet:
    data = json.loads(decrypt_text(ciphertext))
    return TokenSet(
        access_token=data["access_token"],
        refresh_token=data["refresh_token"],
        expires_at=datetime.fromisoformat(data["expires_at"]),
    )
