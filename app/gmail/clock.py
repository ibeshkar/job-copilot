# What: the current time, as one function the whole Gmail package asks.
# Why: sync cadence, token expiry and sign-in expiry depend on "now". Tests replace `_now` to
#      move time forward without sleeping.
# Used by: app/gmail/*, tests/test_gmail_*.py.

from datetime import UTC, datetime


def _now() -> datetime:
    return datetime.now(UTC)


def now() -> datetime:
    """Timezone-aware UTC now (tests monkeypatch `_now`)."""
    return _now()
