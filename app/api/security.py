# What: accounts and sign-in sessions: password hashing, register, authenticate, session
#       tokens, sign-out, and a small login rate limit.
# Why: the web app serves several people from one self-hosted server, so each request must be
#      tied to an account on the server side. Sessions are opaque random tokens in an HttpOnly
#      cookie; the database stores only their SHA-256 hash, so a leaked database can't be
#      replayed as cookies. Passwords use scrypt from the standard library.
# Used by: app/api/deps.py, app/api/routers/auth.py, app/cli.py.

import hashlib
import hmac
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.config import get_settings
from app.db import repo
from app.db.models import LOCAL_USER_ID, AuthSession, User, utc_now
from app.identity import UserContext
from app.utils.errors import AppError, InvalidInputError
from app.validation import validators as V

SESSION_COOKIE = "jc_session"
PASSWORD_MIN_CHARS = 10
PASSWORD_MAX_CHARS = 200
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 300


class AuthError(AppError):
    """Wrong email or password, or sign-in is temporarily locked."""

    user_message = "Wrong email or password."
    code = "invalid_credentials"
    http_status = 401


class RegistrationClosedError(AppError):
    user_message = "Registration is closed on this server. Ask its administrator for an account."
    code = "registration_closed"
    http_status = 403


# ---------------------------------------------------------------- passwords


def hash_password(password: str) -> str:
    """`scrypt$<salt hex>$<hash hex>`."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), **_SCRYPT)
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def _check_credentials(email: str, password: str) -> str:
    errors: dict[str, str] = {}
    clean_email = ""
    try:
        clean_email = V.email(email)
    except ValueError as exc:
        errors["email"] = str(exc)
    if not clean_email and "email" not in errors:
        errors["email"] = "Please enter your email address."
    if not PASSWORD_MIN_CHARS <= len(password) <= PASSWORD_MAX_CHARS:
        errors["password"] = (
            f"Use a password of {PASSWORD_MIN_CHARS} to {PASSWORD_MAX_CHARS} characters."
        )
    if errors:
        raise InvalidInputError(errors)
    return clean_email


# ---------------------------------------------------------------- accounts


def _context(user: User) -> UserContext:
    return UserContext(id=user.id, namespace=user.namespace)


def registration_open(session: Session) -> bool:
    """True while nobody has an account yet, or when ALLOW_REGISTRATION is on."""
    has_account = session.exec(select(User).where(User.password_hash.is_not(None))).first()
    return has_account is None or get_settings().allow_registration


def create_user(email: str, password: str, display_name: str = "", *, force: bool = False) -> User:
    """Create an account.

    The first account claims the local user (id 1): everything stored before accounts
    existed (jobs, documents, memory) becomes theirs, so upgrading loses nothing.

    Args:
        force: skip the "registration closed" check (the admin CLI).

    Raises:
        InvalidInputError: bad email, weak password, or the email is taken.
        RegistrationClosedError: someone already has an account and registration is off.
    """
    clean_email = _check_credentials(email, password)
    name = V.clean_line(display_name)[:100]
    with repo.session_scope() as session:
        if not force and not registration_open(session):
            raise RegistrationClosedError("registration closed")
        if session.exec(select(User).where(User.email == clean_email)).first():
            raise InvalidInputError({"email": "An account with this email already exists."})
        local = session.get(User, LOCAL_USER_ID)
        if local is not None and local.password_hash is None:
            user = local  # claim the pre-accounts data
            user.email = clean_email
            user.display_name = name
        else:
            user = User(email=clean_email, display_name=name, namespace=f"u{uuid.uuid4().hex}")
        user.password_hash = hash_password(password)
        session.add(user)
        session.flush()
        session.refresh(user)
        return user


def set_password(email: str, password: str) -> None:
    """Change a password and sign the account out everywhere (admin CLI)."""
    clean_email = _check_credentials(email, password)
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == clean_email)).first()
        if user is None:
            raise InvalidInputError({"email": "No account with this email."})
        user.password_hash = hash_password(password)
        session.add(user)
        for row in session.exec(select(AuthSession).where(AuthSession.user_id == user.id)).all():
            session.delete(row)


# ---------------------------------------------------------------- sign-in

_failed: dict[str, list[float]] = {}  # email → times of recent failures (this process)


def _locked(email: str, now: float) -> bool:
    recent = [t for t in _failed.get(email, []) if now - t < LOCKOUT_SECONDS]
    _failed[email] = recent
    return len(recent) >= MAX_FAILED_LOGINS


def authenticate(email: str, password: str) -> User:
    """Check the credentials.

    The same error for an unknown email and a wrong password, and a 5-minute lock after 5
    failures per email, so the endpoint can't be used to find accounts or guess passwords.

    Raises:
        AuthError: wrong credentials, or locked.
    """
    key = email.strip().lower()
    now = time.monotonic()
    if _locked(key, now):
        raise AuthError(
            "login locked", user_message="Too many attempts. Please wait a few minutes."
        )
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == key)).first()
        stored = user.password_hash if user and user.is_active else None
    # Always run the hash, so the response time doesn't reveal whether the email exists.
    valid = verify_password(password, stored or hash_password("placeholder-password"))
    if user is None or stored is None or not valid:
        _failed.setdefault(key, []).append(now)
        raise AuthError("wrong credentials")
    _failed.pop(key, None)
    return user


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user: User) -> tuple[str, datetime]:
    """Start a session. Returns (the cookie token, when it expires)."""
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=get_settings().session_days)
    with repo.session_scope() as session:
        session.add(AuthSession(token_hash=_hash_token(token), user_id=user.id, expires_at=expires))
    return token, expires


def user_for_token(token: str | None) -> tuple[UserContext, User] | None:
    """The account behind a session cookie, or None if it is missing, unknown or expired."""
    if not token:
        return None
    with repo.session_scope() as session:
        row = session.get(AuthSession, _hash_token(token))
        if row is None:
            return None
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
        if expires <= utc_now():
            session.delete(row)
            return None
        user = session.get(User, row.user_id)
        if user is None or not user.is_active:
            return None
        return _context(user), user


def end_session(token: str | None) -> None:
    if not token:
        return
    with repo.session_scope() as session:
        row = session.get(AuthSession, _hash_token(token))
        if row is not None:
            session.delete(row)
