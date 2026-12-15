# What: daily saved-search runs: switching "Check daily" on and off, the time of day in the
#       user's timezone, when the next run is due, running a saved search under a lease, and
#       counting the results that are new to the user.
# Why: new jobs should arrive every morning without the user pressing Search. The schedule lives
#      in the database (`SearchRecord.next_run_at`), so a restart keeps it; a run holds a short
#      lease (`lease_owner`, `lease_until`), so two API workers never run the same search at
#      once; a scheduled run happens at most once per local day. "New" is counted per
#      cross-posting group: the same job from Adzuna, Arbeitnow and a LinkedIn alert is
#      one card and counts once. No model is called.
# Used by: app/discovery/scheduler.py (due runs), app/api/routers/discovery.py (switch, time,
#          Run now, viewed), app/services/notifications.py (one item per run with news),
#          app/services/overview.py ("New jobs today"), app/api/routers/auth.py (timezone).

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, update
from sqlmodel import Session, col, select

from app.config import get_settings
from app.db import repo
from app.db.models import User
from app.discovery import clock
from app.discovery.matching import SearchCriteria
from app.discovery.models import JobListing, SearchRecord
from app.identity import current_user_id
from app.utils.errors import InvalidInputError, NotFoundError
from app.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_TIMEZONE = "Europe/Berlin"
DEFAULT_TIME = "07:00"
LEASE = timedelta(minutes=10)  # a run takes seconds; a crashed worker's lease ends by itself
RUN_LOG_SIZE = 14  # runs kept per search (each one with news is one notification)
TIME_FORMAT = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

Trigger = str  # "daily" | "run_now"


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# ---------------------------------------------------------------- timezone


def valid_timezone(name: str | None) -> bool:
    """An IANA zone name this machine knows ("Europe/Berlin"); not an offset or a guess."""
    if not name or len(name) > 64 or not re.fullmatch(r"[A-Za-z0-9_+\-/]+", name):
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def user_timezone(session: Session, user_id: int) -> str:
    """The user's zone, or Europe/Berlin when none is stored."""
    user = session.get(User, user_id)
    zone = user.timezone if user else None
    return zone if valid_timezone(zone) else DEFAULT_TIMEZONE


def get_timezone() -> str:
    with repo.session_scope() as session:
        return user_timezone(session, current_user_id())


def set_timezone(name: str, *, only_if_unset: bool = False) -> str:
    """Store the current user's timezone and move every daily run to the new local time.

    `only_if_unset`: the browser's zone sent with a sign-in; it never replaces one the user
    chose. Returns the zone in effect.

    Raises:
        InvalidInputError: not a known IANA zone name.
    """
    if not valid_timezone(name):
        raise InvalidInputError({"timezone": "Choose a timezone such as Europe/Berlin."})
    now = clock.now()
    with repo.session_scope() as session:
        user = session.get(User, current_user_id())
        if user is None:
            return DEFAULT_TIMEZONE
        if only_if_unset and valid_timezone(user.timezone):
            return user.timezone or DEFAULT_TIMEZONE
        user.timezone = name
        session.add(user)
        for record in _daily_records(session, user.id):
            record.next_run_at = next_run(record, name, now)
            session.add(record)
        return name


# ---------------------------------------------------------------- the schedule


def _jitter_seconds(search_id: int | None, day: date) -> int:
    """A few minutes after the chosen time, the same for one search on one day, so not every
    search asks the providers at 07:00 sharp."""
    span = get_settings().discovery_daily_jitter_minutes * 60
    if span <= 0:
        return 0
    digest = hashlib.sha256(f"{search_id}:{day.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % (span + 1)


def next_run(record: SearchRecord, zone: str, now: datetime) -> datetime:
    """When the search runs next (UTC): its time of day in `zone`, today if that time is still
    ahead and no scheduled run happened today, else tomorrow; plus the day's jitter (never past
    midnight). Daylight-saving changes follow the zone."""
    tz = ZoneInfo(zone)
    hour, minute = (int(part) for part in record.daily_time.split(":"))
    local_now = now.astimezone(tz)
    for offset in range(0, 3):
        day = local_now.date() + timedelta(days=offset)
        if record.last_scheduled_on == day.isoformat():
            continue
        planned = datetime.combine(day, time(hour, minute), tzinfo=tz)
        if planned < local_now.replace(second=0, microsecond=0):
            continue
        midnight = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tz)
        room = max(0, int((midnight - planned).total_seconds()) - 60)
        jitter = min(_jitter_seconds(record.id, day), room)
        return (planned + timedelta(seconds=jitter)).astimezone(UTC)
    raise AssertionError("unreachable: one of three days is always free")


def _daily_records(session: Session, user_id: int) -> list[SearchRecord]:
    return list(
        session.exec(
            select(SearchRecord).where(
                SearchRecord.user_id == user_id, col(SearchRecord.daily_enabled).is_(True)
            )
        ).all()
    )


def _own(session: Session, search_id: int) -> SearchRecord:
    record = session.get(SearchRecord, search_id)
    if record is None or record.user_id != current_user_id():
        raise NotFoundError(f"Search {search_id} not found")
    return record


def set_daily(search_id: int, *, enabled: bool, daily_time: str | None = None) -> SearchRecord:
    """Switch "Check daily" on or off for a saved search, or change its time.

    Switching on needs a saved (pinned) search and at most `discovery_max_daily_searches` per
    user. The first time it is switched on, its current results count as seen, so only jobs
    found from then on are "New".

    Raises:
        NotFoundError: no such search for this user.
        InvalidInputError: not saved, the limit is reached, or the time isn't HH:MM.
    """
    if daily_time is not None and not TIME_FORMAT.match(daily_time):
        raise InvalidInputError({"daily_time": "Use a time of day such as 07:00."})
    limit = get_settings().discovery_max_daily_searches
    now = clock.now()
    with repo.session_scope() as session:
        record = _own(session, search_id)
        if enabled and not record.pinned:
            raise InvalidInputError({"daily_enabled": "Save the search first."})
        if enabled and not record.daily_enabled:
            others = session.exec(
                select(func.count())
                .select_from(SearchRecord)
                .where(
                    SearchRecord.user_id == record.user_id,
                    col(SearchRecord.daily_enabled).is_(True),
                )
            ).one()
            if others >= limit:
                raise InvalidInputError(
                    {
                        "daily_enabled": f"At most {limit} searches can be checked daily. "
                        "Switch one off first."
                    }
                )
            record.last_viewed_at = record.last_viewed_at or now
        if daily_time is not None:
            record.daily_time = daily_time
        record.daily_enabled = enabled
        record.next_run_at = (
            next_run(record, user_timezone(session, record.user_id), now) if enabled else None
        )
        session.add(record)
        session.flush()
        session.refresh(record)
        session.expunge(record)
        return record


def stop_daily(session: Session, record: SearchRecord) -> None:
    """Called when a search is unsaved: a search that isn't saved doesn't run daily."""
    record.daily_enabled = False
    record.next_run_at = None


def mark_viewed(search_id: int) -> datetime:
    """The user opened the saved search: everything found so far is no longer "New"."""
    now = clock.now()
    with repo.session_scope() as session:
        record = _own(session, search_id)
        record.last_viewed_at = now
        session.add(record)
    return now


# ---------------------------------------------------------------- new results


# A job from the mailbox's alert backlog was known before tracking began: earlier than any
# "since", so it is never New, and neither is the same job from another source.
KNOWN_BEFORE_TRACKING = datetime.min.replace(tzinfo=UTC)


def group_first_seen(session: Session, record: SearchRecord) -> dict[int, tuple[datetime, bool]]:
    """For every result card of the search: (when its cross-posting group was first seen by
    this user, whether any listing of the group is on the board). A group with a listing from
    the alert backlog (`alert_backfill`) counts as seen before tracking began."""
    items = json.loads(record.result_json or "{}").get("items", [])
    ids = [item["id"] for item in items]
    if not ids:
        return {}
    rows = session.exec(
        select(JobListing).where(JobListing.user_id == record.user_id, col(JobListing.id).in_(ids))
    ).all()
    groups = {row.group_id or row.id for row in rows}
    members: dict[int, list[JobListing]] = {}
    for member in session.exec(
        select(JobListing).where(
            JobListing.user_id == record.user_id, col(JobListing.group_id).in_(groups)
        )
    ).all():
        members.setdefault(member.group_id or member.id, []).append(member)
    out: dict[int, tuple[datetime, bool]] = {}
    for row in rows:
        group = members.get(row.group_id or row.id) or [row]
        first = min(
            KNOWN_BEFORE_TRACKING if member.alert_backfill else aware(member.first_seen_at)
            for member in group
        )
        on_board = any(member.saved_job_id is not None for member in group)
        out[row.id] = (first, on_board)
    return out


def new_since(session: Session, record: SearchRecord, since: datetime | None) -> list[int]:
    """The result cards whose job the user had not seen before `since` and hasn't put on the
    board. Nothing is new without a `since`."""
    if since is None:
        return []
    since = aware(since)
    return [
        listing_id
        for listing_id, (first, on_board) in group_first_seen(session, record).items()
        if first > since and not on_board
    ]


def unseen_count(session: Session, record: SearchRecord) -> int:
    """New since the user last opened the search (the "New" badges)."""
    return len(new_since(session, record, record.last_viewed_at))


# ---------------------------------------------------------------- running


@dataclass
class RunOutcome:
    search_id: int
    trigger: Trigger
    new_count: int
    total: int
    status: str  # ok | partial | failed


def _take_lease(search_id: int, owner: str, trigger: Trigger, now: datetime) -> bool:
    """Atomically take the search's lease. A daily run also needs the run to be due: of two
    workers that both saw it due, exactly one changes the row."""
    conditions = [
        SearchRecord.id == search_id,
        SearchRecord.user_id == current_user_id(),
        or_(col(SearchRecord.lease_until).is_(None), col(SearchRecord.lease_until) < now),
    ]
    if trigger == "daily":
        conditions += [
            col(SearchRecord.daily_enabled).is_(True),
            col(SearchRecord.next_run_at).is_not(None),
            col(SearchRecord.next_run_at) <= now,
        ]
    with repo.session_scope() as session:
        taken = session.exec(
            update(SearchRecord)
            .where(*conditions)
            .values(lease_owner=owner, lease_until=now + LEASE)
        )
        return taken.rowcount == 1


def _release_lease(search_id: int, owner: str) -> None:
    with repo.session_scope() as session:
        session.exec(
            update(SearchRecord)
            .where(SearchRecord.id == search_id, SearchRecord.lease_owner == owner)
            .values(lease_owner=None, lease_until=None)
        )


def run_saved_search(
    search_id: int,
    *,
    trigger: Trigger,
    owner: str | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> RunOutcome | None:
    """Run a saved search with its stored criteria, as the current user, and record the run.

    Returns None when another worker holds the search or (for a daily run) it isn't due any
    more. A daily run moves the schedule to the next day even when the run fails, so a search
    runs at most once per day.

    Raises:
        NotFoundError: no such search for this user (a "Run now").
        AppError: the run itself failed (recorded in the run log first).
    """
    from app.discovery import service

    owner = owner or f"run-{uuid.uuid4().hex[:12]}"
    now = clock.now()
    with repo.session_scope() as session:
        record = _own(session, search_id)
        criteria = SearchCriteria.model_validate_json(record.criteria_json)
        previous_run = aware(record.last_run_at)
    if not _take_lease(search_id, owner, trigger, now):
        return None
    status, total, new_ids = "failed", 0, []
    try:
        page = service.run_search(criteria, on_progress, search_id=search_id)
        status = "partial" if page.partial else "ok"
        with repo.session_scope() as session:
            record = _own(session, search_id)
            total = record.total
            new_ids = new_since(session, record, previous_run)
        return RunOutcome(search_id, trigger, len(new_ids), total, status)
    finally:
        _finish(search_id, owner, trigger, now, status, len(new_ids), total)


def _finish(
    search_id: int,
    owner: str,
    trigger: Trigger,
    started: datetime,
    status: str,
    new: int,
    total: int,
) -> None:
    with repo.session_scope() as session:
        record = session.get(SearchRecord, search_id)
        if record is not None:
            entry = {
                "at": clock.now().isoformat(),
                "trigger": trigger,
                "new": new,
                "total": total,
                "status": status,
            }
            log = [entry, *_run_log(record)][:RUN_LOG_SIZE]
            record.run_log_json = json.dumps(log)
            if status != "failed":
                record.last_new_count = new
            if trigger == "daily":
                zone = user_timezone(session, record.user_id)
                record.last_scheduled_on = started.astimezone(ZoneInfo(zone)).date().isoformat()
                if record.daily_enabled:
                    record.next_run_at = next_run(record, zone, clock.now())
            session.add(record)
    _release_lease(search_id, owner)


def _run_log(record: SearchRecord) -> list[dict]:
    try:
        log = json.loads(record.run_log_json or "[]")
    except ValueError:
        return []
    return [entry for entry in log if isinstance(entry, dict)] if isinstance(log, list) else []


@dataclass
class RunLogEntry:
    at: datetime
    trigger: str
    new: int
    total: int
    status: str


def run_log(record: SearchRecord) -> list[RunLogEntry]:
    """The newest runs first (daily and "Run now")."""
    out = []
    for entry in _run_log(record):
        try:
            out.append(
                RunLogEntry(
                    at=aware(datetime.fromisoformat(entry["at"])),
                    trigger=str(entry.get("trigger", "daily")),
                    new=int(entry.get("new", 0)),
                    total=int(entry.get("total", 0)),
                    status=str(entry.get("status", "ok")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


# ---------------------------------------------------------------- what other pages show


@dataclass
class DailyNews:
    """One scheduled run that found jobs the user hadn't seen (one notification)."""

    search_id: int
    name: str
    at: datetime
    new: int


def _name(record: SearchRecord) -> str:
    from app.discovery import matching

    if record.name:
        return record.name
    try:
        return matching.describe(SearchCriteria.model_validate_json(record.criteria_json))
    except ValueError:
        return "Saved search"


def has_run_log(record: SearchRecord) -> bool:
    return bool(_run_log(record))


def daily_news(session: Session, user_id: int) -> list[DailyNews]:
    """Every scheduled run with new jobs in the kept run log: one entry per run, so the same
    run is the same notification after a restart, and a run with no new job is none."""
    records = session.exec(
        select(SearchRecord).where(
            SearchRecord.user_id == user_id, col(SearchRecord.pinned).is_(True)
        )
    ).all()
    return [
        DailyNews(record.id, _name(record), entry.at, entry.new)
        for record in records
        for entry in run_log(record)
        if entry.trigger == "daily" and entry.new > 0 and entry.status != "failed"
    ]


def new_jobs_today(session: Session, user_id: int, now: datetime) -> tuple[int, int | None]:
    """("New jobs today" on the Overview) the jobs still marked New in the saved searches that
    ran today in the user's timezone, and the search with the most of them."""
    zone = ZoneInfo(user_timezone(session, user_id))
    today = now.astimezone(zone).date()
    best, best_count, total = None, 0, 0
    for record in session.exec(
        select(SearchRecord).where(
            SearchRecord.user_id == user_id, col(SearchRecord.pinned).is_(True)
        )
    ).all():
        last = aware(record.last_run_at)
        if last is None or last.astimezone(zone).date() != today:
            continue
        count = unseen_count(session, record)
        total += count
        if count > best_count:
            best, best_count = record.id, count
    return total, best
