# What: who the current request (or script) is acting for: `current_user()`, `use_user()`.
# Why: every stored record (jobs, documents, memory, knowledge base, chats, mailbox data)
#      belongs to one user. Storage code asks this module for the owner instead of receiving
#      it from the browser, so a client can never name another user's id. The web API sets the
#      user from the session cookie; the legacy Streamlit app and scripts act as the single
#      local user that owned all data before accounts existed.
# Used by: app/db/repo.py, app/memory/store.py, app/rag/ingest.py, app/api/deps.py,
#          app/services/runs.py (copies the context into worker threads).

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.utils.errors import AppError


class NotAuthenticatedError(AppError):
    """No signed-in user where one is required."""

    user_message = "Please sign in to continue."
    code = "not_authenticated"
    http_status = 401


@dataclass(frozen=True)
class UserContext:
    """The acting user. `namespace` keys the memory store and the knowledge-base collection."""

    id: int
    namespace: str


# The owner of everything created before accounts existed (memory namespace "local", Chroma
# collection "knowledge_base", jobs without a user). Migration 1 creates this row.
LOCAL_USER = UserContext(id=1, namespace="local")

_current: ContextVar[UserContext | None] = ContextVar("job_copilot_user", default=None)
_strict = False


def set_strict_identity(strict: bool) -> None:
    """In strict mode (the web API) code without a signed-in user fails instead of silently
    acting as the local user. Streamlit, scripts and unit tests run non-strict."""
    global _strict
    _strict = strict


def current_user() -> UserContext:
    """The acting user.

    Raises:
        NotAuthenticatedError: strict mode and no user was set for this context.
    """
    user = _current.get()
    if user is not None:
        return user
    if _strict:
        raise NotAuthenticatedError("No user in context")
    return LOCAL_USER


def current_user_id() -> int:
    return current_user().id


def current_namespace() -> str:
    return current_user().namespace


@contextmanager
def use_user(user: UserContext) -> Iterator[UserContext]:
    """Act as `user` inside the block (API requests, background jobs, tests)."""
    token = _current.set(user)
    try:
        yield user
    finally:
        _current.reset(token)


def bind_user(user: UserContext) -> None:
    """Set the user for the rest of the current context (an async request task).

    Unlike `use_user` there is no reset: the context dies with the request.
    """
    _current.set(user)
