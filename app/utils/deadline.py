# What: `Deadline`, one time budget for a whole operation, and `call_with_retries`, the single
#       retry loop outbound calls share.
# Why: a retry decorator that only checks elapsed time between attempts cannot stop a request
#      that is already in flight, and stacked retries (SDK × decorator × caller) multiply.
#      Here one owner retries; every attempt gets its timeout from what is left of the budget,
#      and the wait between attempts is also taken from it, so the operation ends on time.
# Used by: app/agent/llm.py (model calls and structured-output repairs), app/tools/company.py
#          (Tavily), app/discovery/ (job feeds), app/gmail/ (mailbox API), tests (fake clock).

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

# Defined with the other typed errors; imported here so `from app.utils.deadline import
# DeadlineExceededError` keeps working.
from app.utils.errors import DeadlineExceededError

__all__ = ["Deadline", "DeadlineExceededError", "backoff_seconds", "call_with_retries"]

T = TypeVar("T")


@dataclass
class Deadline:
    """A time budget that starts when it is created.

    Example:
        deadline = Deadline(30)
        client.get(url, timeout=deadline.attempt_timeout(cap=10))

    `clock` is injectable so tests can advance time without sleeping.
    """

    budget_seconds: float
    clock: Callable[[], float] = time.monotonic
    started_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.started_at = self.clock()

    @property
    def elapsed(self) -> float:
        return self.clock() - self.started_at

    @property
    def remaining(self) -> float:
        return max(0.0, self.budget_seconds - self.elapsed)

    @property
    def expired(self) -> bool:
        return self.remaining <= 0.0

    def attempt_timeout(self, cap: float | None = None, floor: float = 0.05) -> float:
        """The timeout for the next attempt: what is left, at most `cap`.

        Raises:
            DeadlineExceededError: less than `floor` seconds are left (not worth starting).
        """
        left = self.remaining
        if left < floor:
            raise DeadlineExceededError(f"deadline of {self.budget_seconds}s exceeded")
        return left if cap is None else min(left, cap)

    def check(self) -> None:
        """Raise DeadlineExceededError if the budget is used up."""
        self.attempt_timeout()


def backoff_seconds(
    attempt: int, base: float = 0.5, cap: float = 8.0, jitter: float = 0.0
) -> float:
    """Exponential backoff before retry number `attempt` (1-based): base, 2·base, 4·base, …"""
    wait = min(cap, base * (2 ** (attempt - 1)))
    return wait + (random.uniform(0, jitter * wait) if jitter else 0.0)


def call_with_retries(
    call: Callable[[float], T],
    *,
    deadline: Deadline,
    max_attempts: int = 3,
    is_transient: Callable[[BaseException], bool],
    attempt_timeout_cap: float | None = None,
    retry_after: Callable[[BaseException], float | None] = lambda _exc: None,
    backoff: Callable[[int], float] = backoff_seconds,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
) -> T:
    """Run `call(timeout)` until it succeeds, within `max_attempts` and the deadline.

    Args:
        call: does one attempt; must pass `timeout` to the underlying client so an in-flight
            request is cut off when the budget ends.
        deadline: the end-to-end budget (attempts + waits).
        max_attempts: total attempts, including the first.
        is_transient: True for errors worth retrying (timeouts, 429, 5xx). Others re-raise at once.
        attempt_timeout_cap: the most one attempt may take.
        retry_after: seconds the server asked us to wait (e.g. a 429 `Retry-After`), or None.
        backoff: wait before retry n (1-based) when the server gave no hint.
        sleep: injectable for tests.
        on_retry: called as (attempt just failed, error, wait) for metrics/logging.

    Raises:
        DeadlineExceededError: no time left for another attempt or its wait.
        The last error: attempts ran out, or the error is not transient.
    """
    attempt = 0
    while True:
        attempt += 1
        timeout = deadline.attempt_timeout(attempt_timeout_cap)
        try:
            return call(timeout)
        except BaseException as exc:
            if not isinstance(exc, Exception) or not is_transient(exc) or attempt >= max_attempts:
                raise
            hinted = retry_after(exc)
            wait = hinted if hinted is not None else backoff(attempt)
            if wait >= deadline.remaining:
                raise DeadlineExceededError(
                    f"no time left to retry after attempt {attempt}"
                ) from exc
            if on_retry is not None:
                on_retry(attempt, exc, wait)
            sleep(wait)
