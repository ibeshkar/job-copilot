# What: account endpoints: register, sign in, sign out, who am I.
# Used by: app/api/main.py; the web app's sign-in and sign-up pages.

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.api import security
from app.api.deps import CurrentUser, require_csrf
from app.config import get_settings
from app.db import repo

router = APIRouter(prefix="/auth", tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=security.PASSWORD_MAX_CHARS)


class RegisterRequest(Credentials):
    display_name: str = Field(default="", max_length=100)


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str


class AuthStatus(BaseModel):
    """What the sign-in page needs before anyone is signed in."""

    registration_open: bool
    offline_mode: bool


def _set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        security.SESSION_COOKIE,
        token,
        max_age=settings.session_days * 24 * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _out(user) -> UserOut:
    return UserOut(id=user.id, email=user.email, display_name=user.display_name)


@router.get("/status")
def status() -> AuthStatus:
    with repo.session_scope() as session:
        is_open = security.registration_open(session)
    return AuthStatus(registration_open=is_open, offline_mode=get_settings().offline_mode)


@router.post("/register", status_code=201)
def register(
    body: RegisterRequest, response: Response, _csrf: Annotated[None, Depends(require_csrf)]
) -> UserOut:
    user = security.create_user(body.email, body.password, body.display_name)
    token, _ = security.create_session(user)
    _set_cookie(response, token)
    return _out(user)


@router.post("/login")
def login(
    body: Credentials, response: Response, _csrf: Annotated[None, Depends(require_csrf)]
) -> UserOut:
    user = security.authenticate(body.email, body.password)
    token, _ = security.create_session(user)
    _set_cookie(response, token)
    return _out(user)


@router.post("/logout", status_code=204)
def logout(
    request: Request, response: Response, _csrf: Annotated[None, Depends(require_csrf)]
) -> None:
    security.end_session(request.cookies.get(security.SESSION_COOKIE))
    response.delete_cookie(security.SESSION_COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return _out(user)
