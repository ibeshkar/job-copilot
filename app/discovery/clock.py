# What: the current time, as one function job discovery's schedule asks.
# Why: daily saved-search runs depend on "now" (is a run due, when is the next one). Tests
#      replace `_now` to move time forward without sleeping, like app/gmail/clock.py.
# Used by: app/discovery/daily.py, app/discovery/scheduler.py, app/discovery/service.py,
#          tests/test_discovery_daily.py.

from datetime import UTC, datetime


def _now() -> datetime:
    return datetime.now(UTC)


def now() -> datetime:
    """Timezone-aware UTC now (tests monkeypatch `_now`)."""
    return _now()
