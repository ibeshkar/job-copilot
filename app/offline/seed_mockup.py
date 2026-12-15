# What: loads the redesign's "mockup fixture" for one account in offline mode: synthetic data
#       with the same structure as the six reference images in docs/design/reference/
#       (board, job search, CV Studio, inbox, chat), with invented companies.
# Run: RUNTIME_DIR=<folder> JOBCOPILOT_OFFLINE=true \
#        uv run python -m app.offline.seed_mockup --email demo@example.com --password-stdin
#      Add `--now 2026-12-15T09:00:00Z` to count every time in the data from that moment
#      instead of the real time (the visual tests do, so their screenshots don't depend on
#      the hour; see "frozen clock" below).
# Why: every redesign phase compares its pages with the reference images. That only works
#      when the app shows data shaped like the mockups: 2 saved, 3 applied, 2 interview,
#      1 offer and 1 rejected card; about 24 results for the reference search; a two-page CV
#      with its contact details in the page header; an inbox with one automatic interview
#      move, two messages to review and one job alert; four saved chats. The data goes in
#      through the app's own services (board moves, mailbox sync, alert import, job search,
#      CV review, chat), so it looks exactly like data a user produced. Like app.offline.seed,
#      it refuses to run outside offline mode, writes only under RUNTIME_DIR, and running it
#      again changes nothing that is already there.
# Used by: docs/OFFLINE.md ("Mockup fixture"), docs/design/PROGRESS.md,
#          web/e2e/design-baseline.spec.ts, tests/test_offline_seed_mockup.py.

import argparse
import getpass
import importlib
import json
import pkgutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlmodel import select

import app
from app.agent.state import JobPosting
from app.config import PROJECT_ROOT, get_settings
from app.db import repo
from app.db.models import ApplicationEvent, ChatThread, Document, Job, User, utc_now
from app.identity import UserContext, current_user_id, use_user
from app.offline import seed
from app.utils.errors import AppError

MOCKUP_DIR = PROJECT_ROOT / "data" / "fixtures" / "mockup"
CV_FILE = "Android_Engineer_CV.pdf"
ALERT_PORTALS = ("linkedin", "stepstone", "xing")
MAILBOX_WINDOW_DAYS = 60


@dataclass
class MockupReport:
    """What one run did. "existing" counts parts that were already there and left alone."""

    email: str
    user_created: bool = False
    profile_set: bool = False
    documents_added: dict[str, int] = field(default_factory=dict)  # file name → chunks
    cards_created: int = 0
    cards_existing: int = 0
    mailbox: str = ""  # the sync summary, or why it was skipped
    alerts: dict[str, str] = field(default_factory=dict)  # message id → status
    search_results: int = 0
    search_existing: bool = False
    cv_document_id: int | None = None
    cv_existing: bool = False
    chats_created: list[str] = field(default_factory=list)  # titles
    chats_existing: int = 0


def _read_json(name: str) -> dict:
    return json.loads((MOCKUP_DIR / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- frozen clock
#
# The visual tests compare screenshots of this data, so its times must not depend on the hour
# the seed runs. The fixture gives most times relative to "now" (saved 3 days ago, an alert 4
# hours ago) and the mailbox gives times of day ("today 07:24"); with the real clock as "now",
# a morning run and an evening run order the Inbox differently. So the whole seed runs on one
# frozen clock, `now`: the fixture's own times and every time the app's services stamp while
# they import the data (the mailbox sync, the alert imports, the search, the CV review, the
# chats). The visual run passes a fixed time of day (scripts/visual_baselines.sh) and pins the
# browser's clock to it (web/e2e/visual.spec.ts).
#
# How: every `datetime` and `date` name in the app's modules is swapped, for the seed only,
# for a subclass whose now() / today() run from `now` on and return real datetimes; and
# `isinstance` answers as for the real classes. Library code keeps the real clock (its stamps
# are not shown: e.g. LangGraph's checkpoint times).


class _Clock:
    offset = timedelta(0)  # frozen "now" minus the real one, while the seed runs


class _RealType(type):
    """`isinstance(x, datetime)` in app code also holds for the real class's instances."""

    _real: type

    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, cls._real)

    def __subclasscheck__(cls, sub: type) -> bool:
        return issubclass(sub, cls._real)


class _FrozenDatetime(datetime, metaclass=_RealType):
    _real = datetime

    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return datetime.now(tz) + _Clock.offset

    @classmethod
    def utcnow(cls):  # type: ignore[override]
        return datetime.now(UTC).replace(tzinfo=None) + _Clock.offset

    @classmethod
    def today(cls):  # type: ignore[override]
        return datetime.now() + _Clock.offset


class _FrozenDate(date, metaclass=_RealType):
    _real = date

    @classmethod
    def today(cls):  # type: ignore[override]
        return (datetime.now() + _Clock.offset).date()


# Serialisers that store a class by name find the standard one.
for _cls, _name in ((_FrozenDatetime, "datetime"), (_FrozenDate, "date")):
    _cls.__module__, _cls.__name__, _cls.__qualname__ = "datetime", _name, _name


def _app_modules() -> list:
    """Every module of the app, imported now: one imported later would keep the real clock."""
    for info in pkgutil.walk_packages(app.__path__, "app."):
        importlib.import_module(info.name)
    return [module for name, module in sys.modules.items() if name.split(".")[0] == "app"]


def _swap(modules: list, swaps: dict[type, type]) -> None:
    for module in modules:
        for name, value in list(vars(module).items()):
            if isinstance(value, type) and value in swaps:
                setattr(module, name, swaps[value])


@contextmanager
def _frozen_clock(now: datetime) -> Iterator[None]:
    """While inside, the app's clock reads `now` at entry and runs on from there."""
    modules = [module for module in _app_modules() if module.__name__ != __name__]
    _Clock.offset = now - datetime.now(UTC)
    _swap(modules, {datetime: _FrozenDatetime, date: _FrozenDate})
    try:
        yield
    finally:
        _swap(modules, {_FrozenDatetime: datetime, _FrozenDate: date})
        _Clock.offset = timedelta(0)


# ---------------------------------------------------------------- persona


def _persona(report: MockupReport) -> None:
    """A profile when there is none, and the mockup CV in the knowledge base."""
    from app.memory.store import Profile, get_profile, save_preferences, save_profile
    from app.services import onboarding

    if get_profile() is None:
        save_profile(
            Profile(
                name="Alex Novak",
                target_roles=["Senior Android Engineer", "Lead Android Engineer"],
                seniority="senior",
                locations=["Berlin", "Remote (Germany)"],
                work_authorisation="EU citizen, no visa needed in the EU",
                languages=["German native", "English C1", "Czech B1"],
                salary_expectations="€80,000 – €95,000",
                email="alex.novak@example.com",
                city="Berlin, Germany",
            )
        )
        save_preferences(onboarding.DEMO_PREFERENCES)
        report.profile_set = True
    with repo.session_scope() as session:
        known = session.exec(
            select(Document).where(
                Document.user_id == current_user_id(), Document.filename == CV_FILE
            )
        ).first()
    if known is None:
        added = onboarding.add_documents([(CV_FILE, (MOCKUP_DIR / CV_FILE).read_bytes())])
        if added.errors:
            raise RuntimeError(f"Could not index the mockup CV: {added.errors}")
        report.documents_added = dict(added.added)


# ---------------------------------------------------------------- board


def _posting(card: dict) -> JobPosting:
    return JobPosting(
        title=card["title"],
        company=card["company"],
        location=card["location"],
        remote_policy=card["remote_policy"],
        seniority=card["seniority"],
        language_requirements=[],
        visa_sponsorship="unknown",
        salary_range=None,
        summary=card["summary"],
        is_job_posting=True,
        raw_text=_posting_text(card),
        source_url=card["url"],
    )


def _posting_text(card: dict) -> str:
    mode = {"onsite": "on-site", "hybrid": "hybrid", "remote": "remote"}[card["remote_policy"]]
    return (
        f"{card['title']}\nCompany: {card['company']}\nLocation: {card['location']} ({mode})\n\n"
        f"{card['summary']}\n\nMust have\n- Several years of Android development with Kotlin\n"
        "- Experience with Jetpack Compose and coroutines\n\nNice to have\n- GraphQL\n\n"
        "Synthetic sample posting (mockup fixture); the company is made up."
    )


def _board(report: MockupReport, now: datetime) -> None:
    """Nine cards in five stages, moved there through the board's own transitions and then
    dated back, so "Saved 1 day ago" and the history read like real use."""
    from app.services import board

    with repo.session_scope() as session:
        known = {job.url for job in repo.list_jobs(session)}
    for card in _read_json("board.json")["cards"]:
        if card["url"] in known:
            report.cards_existing += 1
            continue
        with repo.session_scope() as session:
            job = repo.create_job(
                session,
                title=card["title"],
                company=card["company"],
                url=card["url"],
                raw_text=_posting_text(card),
            )
            job.posting_json = _posting(card).model_dump_json()
            session.add(job)
            job_id = job.id
        moves = card["path"][1:]
        for status in moves:
            board.transition(job_id, status, source="manual", reason="Moved on the board.")
        _date_back(job_id, card, len(moves), now)
        report.cards_created += 1


def _date_back(job_id: int, card: dict, moves: int, now: datetime) -> None:
    saved = now - timedelta(days=card["saved_days_ago"])
    last = now - timedelta(days=card.get("moved_days_ago", card["saved_days_ago"]))
    step = (last - saved) / moves if moves else timedelta(0)
    with repo.session_scope() as session:
        job = session.get(Job, job_id)
        events = session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.job_id == job_id)
            .order_by(ApplicationEvent.id)  # type: ignore[arg-type]
        ).all()
        for index, event in enumerate(events, start=1):
            event.created_at = saved + step * index
            if event.to_status == "applied":
                job.applied_at = event.created_at
            session.add(event)
        job.created_at = saved
        job.status_changed_at = last
        job.updated_at = last
        if card.get("next_action"):
            day = (now + timedelta(days=card["next_action_in_days"])).date()
            hour, minute = (int(part) for part in card["next_action_time_utc"].split(":"))
            job.next_action = card["next_action"]
            job.next_action_date = datetime.combine(day, time(hour, minute), tzinfo=now.tzinfo)
        session.add(job)


# ---------------------------------------------------------------- mailbox


def _mailbox(report: MockupReport, now: datetime) -> None:
    """Connect the offline mailbox and import the mockup messages through the real sync.

    The account is the normal offline demo mailbox; only this first import reads the mockup
    mailbox. Its history ids lie far above the demo mailbox's, so a later "Sync now" (which
    reads the demo mailbox) finds no new mail until "Deliver the next sample emails" is used.
    """
    from app.discovery import service as discovery
    from app.gmail import fixture_client, service, sync
    from app.gmail.store import get_account

    for portal in ALERT_PORTALS:  # alert emails are imported only with the user's opt-in
        discovery.set_alert_opt_in(portal, True)
    with repo.session_scope() as session:
        account = get_account(session)
        if account is not None and account.imported_at is not None:
            report.mailbox = "already imported"
            return
    mailbox = fixture_client.load_mailbox(MOCKUP_DIR / "mailbox.json")
    service.connect_fixture(
        (now - timedelta(days=MAILBOX_WINDOW_DAYS)).date(), None, acknowledged=True
    )
    with repo.session_scope() as session:
        account = get_account(session)
        account.email = mailbox["profile"]["emailAddress"]
        session.add(account)
        anchor = account.fixture_anchor
    client = fixture_client.FixtureGmailClient(step=0, anchor=anchor, mailbox=mailbox)
    stats = sync.run_sync(client, start_import=True, create_cards=False)
    report.mailbox = stats.message


# ---------------------------------------------------------------- alerts and job search


def _alerts(report: MockupReport, now: datetime) -> None:
    """The Stepstone and XING alert emails (the LinkedIn one came through the mailbox)."""
    from app.discovery import alerts

    folder = MOCKUP_DIR / "alerts"
    for entry in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["emails"]:
        email = alerts.AlertEmail(
            message_id=entry["message_id"],
            sender=entry["sender"],
            subject=entry["subject"],
            received_at=now - timedelta(hours=entry["hours_ago"]),
            html="",
            text=(folder / entry["text"]).read_text(encoding="utf-8"),
        )
        done = alerts.import_alert(entry["portal"], email, data_origin="fixture")
        report.alerts[entry["message_id"]] = (
            "already imported" if done.already_imported else f"{done.created} new jobs"
        )


class _MockupArbeitnow:
    """Stands in for the Arbeitnow adapter during the seed's one search: the mockup feed
    (data/fixtures/mockup/arbeitnow_page_1.json) instead of the demo feed."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.backoff: dict[str, datetime] = {}  # the search seeds a stored back-off here

    def fetch(self, _deadline, max_pages: int = 1):
        from app.discovery.adapters import arbeitnow
        from app.discovery.adapters.base import FetchResult

        result = FetchResult(source=arbeitnow.SOURCE, data_origin="fixture", fetched_at=self.now)
        for item in _read_json("arbeitnow_page_1.json")["data"]:
            raw = dict(item)
            raw["created_at"] = int((self.now - timedelta(hours=raw.pop("hours_ago"))).timestamp())
            listing = arbeitnow.map_job(raw, data_origin="fixture")
            if listing is not None:
                result.listings.append(listing)
        result.pages = 1
        result.message = "Synthetic fixture feed (offline mode), not live Arbeitnow data."
        return result


@contextmanager
def _mockup_feed(now: datetime) -> Iterator[None]:
    from app.discovery import service

    original = service._arbeitnow
    service._arbeitnow = lambda: _MockupArbeitnow(now)  # type: ignore[assignment]
    try:
        yield
    finally:
        service._arbeitnow = original  # type: ignore[assignment]


def _search(report: MockupReport, now: datetime) -> None:
    """The reference search, run once over the mockup feed and the imported alerts."""
    from app.discovery import matching, service
    from app.discovery.models import SearchRecord

    criteria = matching.EXAMPLE_CRITERIA
    key = matching.criteria_hash(criteria)
    with repo.session_scope() as session:
        record = session.exec(
            select(SearchRecord).where(
                SearchRecord.user_id == current_user_id(), SearchRecord.criteria_hash == key
            )
        ).first()
        if record is not None:
            report.search_existing, report.search_results = True, record.total
            return
    with _mockup_feed(now):
        page = service.run_search(criteria)
    report.search_results = page.total
    _daily(page.search_id, now)


def _daily(search_id: int, now: datetime) -> None:
    """P9: the reference search is saved and checked daily at 07:00, last looked at 20 hours
    ago, and has just run. A job counts as first seen when it was posted (the feed's
    ads) or when its alert email arrived, so the ads of the last day are New and older ones are
    not, as after a real week of daily runs."""
    from app.discovery import daily, service
    from app.discovery.models import JobListing, SearchRecord

    service.update_search(search_id, pinned=True, name="Android, Berlin or remote")
    daily.set_daily(search_id, enabled=True, daily_time="07:00")
    with repo.session_scope() as session:
        for row in session.exec(
            select(JobListing).where(JobListing.user_id == current_user_id())
        ).all():
            if row.posted_at is not None and row.source_kind == "live_search":
                row.first_seen_at = min(row.first_seen_at, row.posted_at)
                session.add(row)
        record = session.get(SearchRecord, search_id)
        assert record is not None
        record.last_viewed_at = now - timedelta(hours=20)
        session.add(record)
    with repo.session_scope() as session:
        record = session.get(SearchRecord, search_id)
        assert record is not None
        ran_at = now - timedelta(minutes=1)  # "today", also when seeded just after midnight
        new = daily.unseen_count(session, record)
        record.last_run_at = ran_at
        record.last_new_count = new
        entry = {"at": ran_at.isoformat(), "trigger": "daily", "new": new,
                 "total": record.total, "status": "ok"}  # fmt: skip
        record.run_log_json = json.dumps([entry])
        # As after a real daily run (daily._finish): today's run is done, so the next one
        # is tomorrow, whatever the hour the API recomputes it at (it does when the browser
        # sends its timezone). Without this, a server clock before 07:00 planned another run
        # today: "Next check today" in the screenshots, and the scheduler would run it.
        zone = daily.user_timezone(session, record.user_id)
        record.last_scheduled_on = ran_at.astimezone(ZoneInfo(zone)).date().isoformat()
        record.next_run_at = daily.next_run(record, zone, now)
        session.add(record)


# ---------------------------------------------------------------- CV Studio


def _cv(report: MockupReport) -> None:
    from app.ats import service

    for document in service.list_documents():
        if document.filename == CV_FILE:
            report.cv_document_id, report.cv_existing = document.id, True
            return
    review = service.create_review(
        CV_FILE, (MOCKUP_DIR / CV_FILE).read_bytes(), data_origin="fixture"
    )
    report.cv_document_id = review.document.id


# ---------------------------------------------------------------- chat


def _chats(report: MockupReport) -> None:
    from app.services import chat_api, copilot

    with repo.session_scope() as session:
        titles = {
            row.title
            for row in session.exec(
                select(ChatThread).where(ChatThread.user_id == current_user_id())
            ).all()
        }
    for thread in _read_json("chats.json")["threads"]:
        title = copilot._title(thread["messages"][0])
        if title in titles:
            report.chats_existing += 1
            continue
        thread_id = chat_api.create_thread().id
        for message in thread["messages"]:
            text, toggles = chat_api.check_message(thread_id, message, None)
            turn = chat_api.run_message(thread_id, text, toggles, lambda _line: None)
            if turn.awaiting_approval:
                raise RuntimeError(f"Mockup chat {title!r} stopped for an approval")
        report.chats_created.append(title)


# ---------------------------------------------------------------- entry points


def seed_mockup(
    email: str, password: str | None = None, *, now: datetime | None = None
) -> MockupReport:
    """Load the mockup fixture for the account `email` (created with `password` if missing).

    Every time in the data is counted from `now` (default: the real time), on a clock frozen
    at `now` while the seed runs (see "frozen clock" above).

    Raises:
        OfflineSeedRefusedError: offline mode is off, a storage path lies outside
            RUNTIME_DIR, the account is missing and no password was given, or the user's
            knowledge base was indexed with another embedding model.
        InvalidInputError: the email or the password of a new account is not acceptable.
    """
    seed.check_allowed(get_settings())
    repo.init_db()
    now = (now or utc_now()).astimezone(UTC)
    with _frozen_clock(now):
        user, created = seed._account(email, password)
        report = MockupReport(email=user.email, user_created=created)
        with use_user(UserContext(id=user.id, namespace=user.namespace)):
            seed._check_index()
            _persona(report)
            _board(report, now)
            _mailbox(report, now)
            _alerts(report, now)
            _search(report, now)
            _cv(report)
            _chats(report)
    return report


def _instant(text: str) -> datetime:
    """An ISO 8601 moment with its offset ("Z" or "+01:00")."""
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise argparse.ArgumentTypeError("give the moment with its offset, e.g. ...T09:00:00Z")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.offline.seed_mockup")
    parser.add_argument("--email", required=True, help="the account to fill (created if missing)")
    parser.add_argument(
        "--password-stdin", action="store_true", help="read a new account's password from stdin"
    )
    parser.add_argument(
        "--now",
        type=_instant,
        help="count every time in the data from this moment, e.g. 2026-12-15T09:00:00Z "
        "(default: the real time); the visual tests pass a fixed time of day",
    )
    args = parser.parse_args(argv)
    try:
        seed.check_allowed(get_settings())
        repo.init_db()
        with repo.session_scope() as session:
            clean = args.email.strip().lower()
            exists = session.exec(select(User).where(User.email == clean)).first() is not None
        password = None
        if not exists:
            password = (
                sys.stdin.readline().rstrip("\n")
                if args.password_stdin
                else getpass.getpass("Password for the new demo account: ")
            )
        report = seed_mockup(args.email, password, now=args.now)
    except AppError as exc:
        print(exc.user_message, file=sys.stderr)
        return 1
    account = "created" if report.user_created else "already existed"
    print(f"Account {report.email}: {account}.")
    print(f"Board cards added: {report.cards_created} (already there: {report.cards_existing}).")
    print(f"Mailbox: {report.mailbox}")
    print(f"Alert emails: {', '.join(f'{k}: {v}' for k, v in report.alerts.items())}")
    found = "already saved" if report.search_existing else "new"
    print(f"Reference search: {report.search_results} results ({found}).")
    cv_state = "already there" if report.cv_existing else "reviewed"
    print(f"CV Studio: document {report.cv_document_id} ({cv_state}).")
    print(f"Chats added: {len(report.chats_created)} (already there: {report.chats_existing}).")
    print("All of this is synthetic mockup data (offline mode).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
