# What: FastAPI dependencies: the signed-in user, and the CSRF check for changing requests.
# Why: identity comes from the session cookie on the server, never from a request field, and
#      is bound to the request's context so every storage call below is scoped to that user
#      (app/identity.py). Cross-site requests can send the cookie but cannot add a custom
#      header without a CORS preflight, which same-origin deployment refuses.
# Used by: every router in app/api/routers/.

from typing import Annotated

from fastapi import Depends, Request

from app.api.security import SESSION_COOKIE, user_for_token
from app.db.models import User
from app.identity import NotAuthenticatedError, UserContext, bind_user
from app.utils.errors import AppError

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "jobcopilot"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class CsrfError(AppError):
    user_message = "This request was blocked. Please reload the page and try again."
    code = "csrf_rejected"
    http_status = 403


async def require_csrf(request: Request) -> None:
    """Changing requests must carry `X-Requested-With: jobcopilot` (set by the web client)."""
    if request.method in _SAFE_METHODS:
        return
    if request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise CsrfError("missing CSRF header")


async def require_user(request: Request, _csrf: Annotated[None, Depends(require_csrf)]) -> User:
    """The signed-in account. Also makes it the acting user for the rest of the request.

    Declared `async` on purpose: it runs in the request's own task, so the context variable it
    sets is copied into the worker thread that runs a sync endpoint.

    Raises:
        NotAuthenticatedError: no valid session cookie (HTTP 401).
    """
    found = user_for_token(request.cookies.get(SESSION_COOKIE))
    if found is None:
        raise NotAuthenticatedError("no valid session")
    context, user = found
    bind_user(context)
    request.state.user = context
    return user


CurrentUser = Annotated[User, Depends(require_user)]


def user_context(request: Request) -> UserContext:
    return request.state.user
