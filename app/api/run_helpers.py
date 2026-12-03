# What: how a router starts a long or paid action as a background run: the optional
#       `Idempotency-Key` header, the lookup of a run that header already started, the
#       request's own checks, and the start itself.
# Why: every such endpoint must behave the same way. A repeated click or an automatic retry
#      of the same request gets the run it started the first time, even after that run
#      finished and the state it was valid for has moved on, so nothing is paid for twice.
#      A new request is checked before any run exists, so bad input is an immediate 4xx.
# Used by: app/api/routers/* (every endpoint that answers 202 with a RunOut).

from collections.abc import Callable
from typing import Annotated, Any, TypeVar

from fastapi import Header

from app.api.routers.runs import RunOut
from app.services import runs
from app.services.conflicts import BusyError
from app.services.runs import ProgressFn

T = TypeVar("T")

# Sent by the web client once per click; the same value returns the same run.
IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=200,
        description="One value per user action. Repeating it returns the same run.",
    ),
]


def scoped_key(kind: str, subject: str, key: str | None) -> str | None:
    """The stored idempotency key: the client's value, bound to this action and subject, so
    a value reused for another action never returns an unrelated run."""
    return f"{kind}:{subject}:{key}" if key else None


def launch(
    kind: str,
    subject: str,
    key: str | None,
    check: Callable[[], T],
    work: Callable[[T, ProgressFn], Any],
    *,
    join_active: bool = False,
) -> RunOut:
    """Start `work` as a background run for the signed-in user, or return the run this
    idempotency key already started.

    Args:
        kind: what the run does, e.g. "analyse_fit".
        subject: what it works on, e.g. "job:3". At most one run per subject is active.
        key: the `Idempotency-Key` header, if the client sent one.
        check: validates the request against the current state and returns what `work`
            needs. It raises typed errors (4xx); it runs only for a new request.
        work: called in the background with (what `check` returned, on_progress).
        join_active: what happens when another run on the subject is still working.
            True (actions without input of their own: start, retry, research): the run of
            the same kind that is already working is returned, marked `deduplicated`.
            False (a decision or a message): the request is refused with 409 `busy`, so a
            second, different input is never silently dropped.

    Raises:
        BusyError: another action on the subject is still running (see `join_active`).
    """
    stored = scoped_key(kind, subject, key)
    if stored is not None:
        found = runs.find_by_key(stored)
        if found is not None:
            return RunOut.of(found)
    checked = check()
    view = runs.start(
        kind, subject, lambda progress: work(checked, progress), idempotency_key=stored
    )
    if view.deduplicated:
        same_request = stored is not None and runs.find_by_key(stored) is not None
        if not same_request and not (join_active and view.kind == kind):
            raise BusyError(f"A {view.kind} run on {subject} is still active")
    return RunOut.of(view)
