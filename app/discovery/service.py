# What: everything the Jobs page does: source setup, search, the listing store with
#       de-duplication, manual entries, fixture alert import, and the user's actions on a
#       listing (open it, review a CV against it, save it to the board, follow the application
#       link, confirm an application).
# Why: one place owns the rules that keep discovery honest: every listing says where it came
#      from and whether it is live or fixture data; a source that fails does not hide the
#      others; the server hands a validated link to the browser and never requests it;
#      opening an application link records only that it was opened, and a board card becomes
#      "Applied" only when the user confirms (or when the mailbox sync finds evidence).
# Used by: app/api/routers/discovery.py, app/discovery/alerts.py (`upsert_listing`).
#
# All functions act for the current user (app/identity.py). Another user's listing or search
# answers NotFoundError, like a missing one.

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import case, func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.companies.service import refresh_listing_domain
from app.config import get_settings
from app.db import repo
from app.db.models import Document, Job, JobStatus, utc_now
from app.discovery import clock, dedupe, derive, links, matching, portals, skills
from app.discovery.adapters import adzuna, arbeitnow, arbeitsagentur, greenhouse
from app.discovery.adapters.base import FIXTURE_DIR, FetchResult, RawListing
from app.discovery.errors import (
    BoardNotFoundError,
    FixturesOnlyOfflineError,
    LinkUnavailableError,
)
from app.discovery.matching import Match, SearchCriteria
from app.discovery.models import (
    DESCRIPTION_MAX_CHARS,
    SOURCE_KINDS,
    AlertImport,
    JobListing,
    SearchRecord,
    SourceState,
)
from app.discovery.schemas import (
    AlertFixtureImportOut,
    AlertFixtureResultOut,
    AppliedOut,
    AttributionOut,
    GreenhouseSetupOut,
    GroupMemberOut,
    InterpretedOut,
    LinkOut,
    ListingActionsOut,
    ListingDetailOut,
    ListingOut,
    ListingPageOut,
    ManualEntryOut,
    PortalLinkOut,
    RunSourceOut,
    SalaryOut,
    SaveOut,
    SearchPageOut,
    SearchResultOut,
    SearchRunOut,
    SearchSummaryOut,
    SkillCheckItemOut,
    SkillEvidenceOut,
    SkillsCheckOut,
    SourceErrorOut,
    SourceOut,
    SourcesOut,
    SourceStatusOut,
)
from app.identity import current_namespace, current_user_id
from app.services import board
from app.utils.deadline import Deadline
from app.utils.errors import AppError, DeadlineExceededError, InvalidInputError, NotFoundError
from app.utils.logging import get_logger
from app.validation.validators import clean_line, clean_multiline

logger = get_logger(__name__)

EXCERPT_CHARS = 400
MAX_PAGE_SIZE = 50
MAX_BOARDS = 20
MAX_SAVED_SEARCHES = 50  # unpinned searches kept; older ones are pruned
MAX_PINNED_SEARCHES = 20
SEARCH_NAME_MAX_CHARS = 80
SKILLS_NOTE = "Word match against your documents. The full fit analysis checks evidence."
PER_SOURCE_SECONDS = 15.0  # one source's share of a search's deadline
BOARD_CHECK_SECONDS = 8.0  # "does this company board exist?" when the user adds one
NO_COMPANY = "Company not provided"
APPLY_NOTE = (
    "Opening this link does not mark the application as sent. Confirm it after you applied."
)
OPEN_NOTE = "This link is opened by your browser. The app does not load the page."
MANUAL_ATTRIBUTION = AttributionOut(name="Manual entry", url="", text="Added by you.")
SAVED_SOURCE_NAME = "Imported alerts and manual entries"

ProgressFn = Callable[[str], None]


# ---------------------------------------------------------------- adapters (replaceable in tests)


def _arbeitnow() -> arbeitnow.ArbeitnowAdapter:
    settings = get_settings()
    return arbeitnow.ArbeitnowAdapter(
        offline=settings.offline_mode, cache_seconds=settings.discovery_cache_seconds
    )


def _greenhouse() -> greenhouse.GreenhouseAdapter:
    settings = get_settings()
    return greenhouse.GreenhouseAdapter(
        offline=settings.offline_mode, cache_seconds=settings.discovery_cache_seconds
    )


def _adzuna() -> adzuna.AdzunaAdapter:
    settings = get_settings()
    key = settings.adzuna_app_key
    return adzuna.AdzunaAdapter(
        app_id=settings.adzuna_app_id,
        app_key=key.get_secret_value() if key else None,
        country=settings.adzuna_country,
        pages=settings.adzuna_pages,
        offline=settings.offline_mode,
        cache_seconds=settings.discovery_cache_seconds,
    )


def _arbeitsagentur() -> arbeitsagentur.ArbeitsagenturAdapter:
    settings = get_settings()
    return arbeitsagentur.ArbeitsagenturAdapter(
        pages=settings.arbeitsagentur_pages,
        min_interval=settings.arbeitsagentur_min_interval_seconds,
        offline=settings.offline_mode,
        cache_seconds=settings.discovery_cache_seconds,
    )


def _origin() -> str:
    return "fixture" if get_settings().offline_mode else "live"


def _aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; they were stored as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# ---------------------------------------------------------------- sources


def _state(session: Session, source: str, scope: str = "", *, create: bool = True):
    """The current user's row for one source (created with defaults on first use)."""
    user_id = current_user_id()
    row = session.exec(
        select(SourceState).where(
            SourceState.user_id == user_id,
            SourceState.source == source,
            SourceState.scope == scope,
        )
    ).first()
    if row is None and create:
        row = SourceState(user_id=user_id, source=source, scope=scope)
        session.add(row)
        session.flush()
    return row


# ---------------------------------------------------------------- Adzuna's monthly budget

SERVER_USER = 0  # the user id of server-wide rows (Adzuna's call budget)
BUDGET_SCOPE = "budget"


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def _next_month(now: datetime) -> str:
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return f"{year:04d}-{month:02d}-01"


def _budget_row(session: Session) -> SourceState:
    row = session.exec(
        select(SourceState).where(
            SourceState.user_id == SERVER_USER,
            SourceState.source == adzuna.SOURCE,
            SourceState.scope == BUDGET_SCOPE,
        )
    ).first()
    if row is None:
        row = SourceState(user_id=SERVER_USER, source=adzuna.SOURCE, scope=BUDGET_SCOPE)
        try:
            with session.begin_nested():
                session.add(row)
        except IntegrityError:  # another worker created it a moment ago
            return _budget_row(session)
    return row


def adzuna_calls_used(now: datetime | None = None) -> int:
    """Adzuna calls the server made this month (UTC)."""
    month = _month(now or clock.now())
    with repo.session_scope() as session:
        row = _budget_row(session)
        return row.calls_used if row.calls_month == month else 0


def take_adzuna_call() -> bool:
    """Count one Adzuna call against this month's budget, before it is made.

    One atomic UPDATE, so workers and parallel searches can never spend more than the
    budget together. A new month starts again at zero. False: the budget is used up.
    """
    now = clock.now()
    month, budget = _month(now), get_settings().adzuna_monthly_calls
    with repo.session_scope() as session:
        row_id = _budget_row(session).id
        session.flush()
        same_month = SourceState.calls_month == month
        result = session.execute(
            update(SourceState)
            .where(
                SourceState.id == row_id,
                or_(
                    col(SourceState.calls_month).is_(None),
                    SourceState.calls_month != month,
                    SourceState.calls_used < budget,
                ),
            )
            .values(
                calls_used=case((same_month, SourceState.calls_used + 1), else_=1),
                calls_month=month,
            )
        )
        return result.rowcount == 1


def _stored_backoff(session: Session, source: str) -> datetime | None:
    """The latest back-off any user's row of a source still has (they share the provider),
    so a restart does not forget that the provider asked to wait."""
    latest = session.exec(
        select(func.max(SourceState.backoff_until)).where(SourceState.source == source)
    ).one()
    return _aware(latest)


def _honour_backoff(session: Session, source: str, backoff: dict[str, datetime]) -> None:
    stored = _stored_backoff(session, source)
    if stored is not None and stored > clock.now():
        current = backoff.get(source)
        if current is None or current < stored:
            backoff[source] = stored


def _boards(session: Session) -> list[SourceState]:
    query = (
        select(SourceState)
        .where(SourceState.user_id == current_user_id(), SourceState.source == "greenhouse")
        .order_by(SourceState.scope)
    )
    return list(session.exec(query).all())


def _attribution(source: str) -> AttributionOut:
    if source not in portals.CATALOGUE:
        return MANUAL_ATTRIBUTION
    info = portals.CATALOGUE[source]
    return AttributionOut(name=info.name, url=info.site_url, text=info.attribution)


def _source_out(session: Session, source: str, row: SourceState | None) -> SourceOut:
    info = portals.CATALOGUE[source]
    out = SourceOut(
        id=source,
        source=source,
        name=info.name,
        integration=info.integration,
        access=info.access,
        coverage=info.coverage,
        attribution=_attribution(source),
        permitted_use=info.permitted_use,
        docs_url=info.docs_url,
        verified_on=info.verified_on,
        access_verified=info.access_verified,
        missing_credentials=info.missing_credentials,
        data_origin=_origin(),
        terms_url=info.terms_url,
        off_by_default=source == arbeitsagentur.SOURCE,
    )
    if info.integration == "live_search":
        default = source != arbeitsagentur.SOURCE  # the Bundesagentur is off until switched on
        out.enabled = default if row is None else row.enabled
        if source == adzuna.SOURCE:
            settings, now = get_settings(), clock.now()
            out.configured = settings.has_adzuna_key
            out.calls_used = adzuna_calls_used(now)
            out.calls_budget = settings.adzuna_monthly_calls
            out.budget_resets_on = _next_month(now)
        if row is not None:
            out.last_success_at = _aware(row.last_success_at)
            out.last_result_count = row.last_count
            out.last_error = row.last_error
            out.last_error_at = _aware(row.last_error_at)
            out.backoff_until = _aware(row.backoff_until)
        if source == "greenhouse" and row is not None:
            out.id = f"greenhouse:{row.scope}"
            out.board_token = row.scope
            out.company = row.label
            out.name = f"{row.label or row.scope} (Greenhouse board)"
            out.coverage = greenhouse.coverage(row.label, row.scope)
    else:
        out.alerts_opt_in = bool(row and row.alerts_enabled)
        out.alerts_opt_in_at = _aware(row.alerts_enabled_at) if row else None
        out.alert_help_url = info.alert_help_url
        out.alert_settings_url = info.alert_settings_url
        out.alert_settings_path = info.alert_settings_path
        out.alert_senders = list(info.alert_senders)
        out.last_alert_at = _aware(
            session.exec(
                select(func.max(AlertImport.received_at)).where(
                    AlertImport.user_id == current_user_id(), AlertImport.portal == source
                )
            ).one()
        )
        out.alert_listing_count = session.exec(
            select(func.count())
            .select_from(JobListing)
            .where(
                JobListing.user_id == current_user_id(),
                JobListing.provider == source,
                JobListing.source_kind == "imported_alert",
            )
        ).one()
    return out


def list_sources() -> SourcesOut:
    """Every source with its access status, coverage, attribution, last fetch and opt-ins."""
    with repo.session_scope() as session:
        sources = [
            _source_out(session, source, _state(session, source, create=False))
            for source in ("arbeitnow", adzuna.SOURCE, arbeitsagentur.SOURCE)
        ]
        sources += [_source_out(session, "greenhouse", row) for row in _boards(session)]
        sources += [
            _source_out(session, portal, _state(session, portal, create=False))
            for portal in portals.PORTALS
        ]
    info = portals.CATALOGUE["greenhouse"]
    offline = get_settings().offline_mode
    return SourcesOut(
        offline_mode=offline,
        data_origin=_origin(),
        sources=sources,
        greenhouse=GreenhouseSetupOut(
            docs_url=info.docs_url,
            coverage=info.coverage,
            token_pattern=greenhouse.BOARD_TOKEN.pattern,
            token_hint=(
                "The company's name in its Greenhouse careers link, e.g. "
                "boards.greenhouse.io/<name>."
            ),
            fixture_boards=greenhouse.fixture_boards() if offline else [],
        ),
    )


def set_source_enabled(source: str, enabled: bool) -> SourceOut:
    """Switch a live source without a scope (Arbeitnow, Adzuna, Bundesagentur) on or off for
    the current user's searches. The Bundesagentur starts off.

    Raises:
        NotFoundError: not a source that can be switched this way.
    """
    if source not in SWITCHABLE_SOURCES:
        raise NotFoundError(f"Source {source!r} cannot be switched here")
    with repo.session_scope() as session:
        row = _state(session, source)
        row.enabled = enabled
        session.add(row)
        return _source_out(session, source, row)


SWITCHABLE_SOURCES = ("arbeitnow", adzuna.SOURCE, arbeitsagentur.SOURCE)


def add_greenhouse_board(board_token: str) -> SourceOut:
    """Add a company's Greenhouse board as a source, after checking that it exists.

    The check is one request to Greenhouse's fixed endpoint for that board (offline mode:
    the fixture boards). If Greenhouse cannot be reached the board is added anyway and the
    next search reports its status.

    Raises:
        InvalidInputError: the token has other characters than letters, digits, "-", "_".
        BoardNotFoundError: Greenhouse has no public board with this token.
    """
    token = clean_line(board_token)
    if not greenhouse.valid_board_token(token):
        raise InvalidInputError(
            {"board_token": "Use the board name from the careers link: letters, digits, - or _."}
        )
    with repo.session_scope() as session:
        existing = _state(session, "greenhouse", token, create=False)
        if existing is None and len(_boards(session)) >= MAX_BOARDS:
            raise InvalidInputError({"board_token": f"At most {MAX_BOARDS} company boards."})
    result = _greenhouse().fetch(token, Deadline(BOARD_CHECK_SECONDS))
    if isinstance(result.error, BoardNotFoundError):
        raise result.error
    with repo.session_scope() as session:
        row = _state(session, "greenhouse", token)
        row.enabled = True
        _record_fetch(row, result)
        session.add(row)
        return _source_out(session, "greenhouse", row)


def _board(session: Session, board_token: str) -> SourceState:
    row = _state(session, "greenhouse", clean_line(board_token), create=False)
    if row is None:
        raise NotFoundError(f"Greenhouse board {board_token!r} not found")
    return row


def set_board_enabled(board_token: str, enabled: bool) -> SourceOut:
    with repo.session_scope() as session:
        row = _board(session, board_token)
        row.enabled = enabled
        session.add(row)
        return _source_out(session, "greenhouse", row)


def remove_greenhouse_board(board_token: str) -> None:
    """Remove a company board from the sources. Listings already found stay."""
    with repo.session_scope() as session:
        session.delete(_board(session, board_token))


def set_alert_opt_in(portal: str, enabled: bool) -> SourceOut:
    """Switch the import of one portal's job-alert emails on or off (independent per portal).

    Raises:
        NotFoundError: not LinkedIn, Stepstone, XING or Indeed.
    """
    if portal not in portals.PORTALS:
        raise NotFoundError(f"Portal {portal!r} not found")
    with repo.session_scope() as session:
        row = _state(session, portal)
        if row.alerts_enabled != enabled:
            row.alerts_enabled = enabled
            row.alerts_enabled_at = utc_now() if enabled else None
        session.add(row)
        return _source_out(session, portal, row)


def _record_fetch(row: SourceState, result: FetchResult) -> None:
    """Keep a source's last result for the setup screen."""
    now = utc_now()
    if result.label:
        row.label = result.label
    row.backoff_until = result.backoff_until
    if result.status in ("ok", "partial"):
        row.last_success_at = result.fetched_at or now
        row.last_count = len(result.listings)
    if result.status == "ok":
        row.last_error = row.last_error_at = None
    else:
        row.last_error = result.message[:300]
        row.last_error_at = now


# ---------------------------------------------------------------- the listing store


def _own_listing(session: Session, listing_id: int) -> JobListing:
    row = session.get(JobListing, listing_id)
    if row is None or row.user_id != current_user_id():
        raise NotFoundError(f"Listing {listing_id} not found")
    return row


def _tags(row: JobListing) -> list[str]:
    try:
        tags = json.loads(row.tags_json or "[]")
    except ValueError:
        return []
    return [tag for tag in tags if isinstance(tag, str)] if isinstance(tags, list) else []


def _seen(row: JobListing) -> datetime:
    """When the role appeared: its posting date, or when we first saw it."""
    return _aware(row.posted_at or row.first_seen_at)


def _find_group(session: Session, row: JobListing) -> int | None:
    """The cross-posting group this new listing belongs to, if any (app/discovery/dedupe.py)."""
    if not row.norm_company or not row.norm_title:
        return None
    candidates = session.exec(
        select(JobListing)
        .where(
            JobListing.user_id == row.user_id,
            JobListing.norm_company == row.norm_company,
            JobListing.norm_title == row.norm_title,
            JobListing.id != row.id,
            col(JobListing.group_locked).is_(False),
        )
        .order_by(JobListing.id)
    ).all()
    for other in candidates:
        if dedupe.same_role(
            company_a=row.norm_company,
            title_a=row.norm_title,
            location_a=row.location,
            seen_a=_seen(row),
            company_b=other.norm_company,
            title_b=other.norm_title,
            location_b=other.location,
            seen_b=_seen(other),
        ):
            return other.group_id or other.id
    return None


def upsert_listing(
    session: Session,
    raw: RawListing,
    *,
    source_kind: str,
    seen_at: datetime | None = None,
    fetched_at: datetime | None = None,
) -> tuple[JobListing, bool]:
    """Store a listing for the current user. Returns (row, created).

    Exact duplicate (same provider job id, or the same validated canonical link): the
    existing row is refreshed, keeping what the user did with it. Otherwise a new row is
    added and, if another source already lists the same role, joined to that group.
    The caller commits.
    """
    user_id = current_user_id()
    now = seen_at or utc_now()
    row = session.exec(
        select(JobListing).where(
            JobListing.user_id == user_id,
            JobListing.provider == raw.provider,
            JobListing.provider_job_id == raw.provider_job_id,
        )
    ).first()
    if row is None and raw.canonical_url:
        row = session.exec(
            select(JobListing).where(
                JobListing.user_id == user_id, JobListing.canonical_url == raw.canonical_url
            )
        ).first()
    tags = json.dumps(list(raw.tags), ensure_ascii=False)
    if row is None:
        row = JobListing(
            user_id=user_id,
            provider=raw.provider,
            provider_job_id=raw.provider_job_id,
            scope=raw.scope,
            source_kind=source_kind,
            data_origin=raw.data_origin,
            title=raw.title,
            company=raw.company,
            location=raw.location,
            remote=raw.remote,
            seniority=raw.seniority,
            language=raw.language,
            language_source=raw.language_source,
            posted_at=raw.posted_at,
            description=raw.description[:DESCRIPTION_MAX_CHARS],
            tags_json=tags,
            canonical_url=raw.canonical_url,
            apply_url=raw.apply_url,
            link_status=raw.link_status,
            norm_company=dedupe.normalise_company(raw.company),
            norm_title=dedupe.normalise_title(raw.title),
            first_seen_at=now,
            last_seen_at=now,
            fetched_at=fetched_at,
            salary_min=raw.salary_min,
            salary_max=raw.salary_max,
            salary_currency=raw.salary_currency,
            salary_period=raw.salary_period,
        )
        refresh_listing_domain(row)
        session.add(row)
        session.flush()
        row.group_id = _find_group(session, row) or row.id
        session.add(row)
        return row, True

    # Refresh: newer provider data wins where it says something; user actions stay.
    row.title = raw.title or row.title
    row.company = raw.company or row.company
    row.location = raw.location or row.location
    row.remote = raw.remote if raw.remote != "unknown" else row.remote
    row.seniority = raw.seniority or row.seniority
    if raw.language:
        row.language, row.language_source = raw.language, raw.language_source
    row.posted_at = raw.posted_at or row.posted_at
    if raw.description:
        row.description = raw.description[:DESCRIPTION_MAX_CHARS]
    if raw.tags:
        row.tags_json = tags
    if raw.canonical_url:
        row.canonical_url, row.link_status = raw.canonical_url, raw.link_status
    row.apply_url = raw.apply_url or row.apply_url
    if raw.salary_min is not None or raw.salary_max is not None:
        row.salary_min, row.salary_max = raw.salary_min, raw.salary_max
        row.salary_currency, row.salary_period = raw.salary_currency, raw.salary_period
    row.data_origin = raw.data_origin
    row.norm_company = dedupe.normalise_company(row.company)
    row.norm_title = dedupe.normalise_title(row.title)
    row.last_seen_at = max(_aware(row.last_seen_at), _aware(now))
    row.fetched_at = fetched_at or row.fetched_at
    row.seen_count += 1
    refresh_listing_domain(row)
    session.add(row)
    return row, False


def _members(session: Session, group_ids: set[int]) -> dict[int, list[JobListing]]:
    """Every listing of the given groups, by group id."""
    if not group_ids:
        return {}
    rows = session.exec(
        select(JobListing)
        .where(JobListing.user_id == current_user_id(), col(JobListing.group_id).in_(group_ids))
        .order_by(JobListing.id)
    ).all()
    grouped: dict[int, list[JobListing]] = {}
    for row in rows:
        grouped.setdefault(row.group_id, []).append(row)
    return grouped


def _provider_name(row: JobListing) -> str:
    if row.provider == "greenhouse":
        return f"{row.company or row.scope} (Greenhouse board)"
    info = portals.CATALOGUE.get(row.provider)
    return info.name if info else "Manual entry"


def _not_provided(row: JobListing) -> list[str]:
    missing = [
        name
        for name in ("company", "location", "seniority", "language", "posted_at")
        if getattr(row, name) is None
    ]
    if row.remote == "unknown":
        missing.append("remote")
    if not row.description:
        missing.append("description")
    if row.canonical_url is None:
        missing.append("original_url")
    if row.apply_url is None:
        missing.append("apply_url")
    return missing


def _card(session: Session, row: JobListing) -> Job | None:
    """The listing's board card, or None if it has none (any more).

    The link must hold in both directions (`Job.listing_id` points back): SQLite can give the
    id of a deleted card to a new, unrelated one, and that card must never be taken for this
    listing's.
    """
    if row.saved_job_id is None:
        return None
    job = session.get(Job, row.saved_job_id)
    if job is None or job.user_id != row.user_id or job.listing_id != row.id:
        return None
    return job


def _board_status(session: Session, row: JobListing) -> str | None:
    """The column of the listing's board card, or None if it has none (any more)."""
    job = _card(session, row)
    return job.status if job is not None else None


def _listing_fields(session: Session, row: JobListing, members: list[JobListing]) -> dict:
    status = _board_status(session, row)
    excerpt = " ".join(row.description.split())
    if len(excerpt) > EXCERPT_CHARS:
        excerpt = excerpt[: EXCERPT_CHARS - 1].rstrip() + "…"
    return {
        "id": row.id,
        "provider": row.provider,
        "provider_name": _provider_name(row),
        "source_kind": row.source_kind,
        "data_origin": row.data_origin,
        "coverage_note": (
            greenhouse.coverage(row.company, row.scope) if row.provider == "greenhouse" else None
        ),
        "attribution": _attribution(row.provider),
        "title": row.title,
        "company": row.company,
        "company_domain": row.company_domain,
        "location": row.location,
        "remote": row.remote,
        "seniority": row.seniority,
        "language": row.language,
        "language_source": row.language_source,
        "posted_at": _aware(row.posted_at),
        "first_seen_at": _aware(row.first_seen_at),
        "last_seen_at": _aware(row.last_seen_at),
        "fetched_at": _aware(row.fetched_at),
        "description_excerpt": excerpt,
        "has_description": bool(row.description),
        "tags": json.loads(row.tags_json or "[]"),
        "original_url": row.canonical_url,
        "original_host": links.link_host(row.canonical_url),
        "apply_url": row.apply_url,
        "link_status": row.link_status,
        "not_provided": _not_provided(row),
        "group_id": row.group_id or row.id,
        "group_size": max(1, len(members)),
        "other_sources": [
            GroupMemberOut(
                listing_id=m.id,
                provider=m.provider,
                provider_name=_provider_name(m),
                source_kind=m.source_kind,
                data_origin=m.data_origin,
                original_url=m.canonical_url,
                posted_at=_aware(m.posted_at),
                last_seen_at=_aware(m.last_seen_at),
            )
            for m in members
            if m.id != row.id
        ],
        "salary": _salary(row, members),
        "actions": ListingActionsOut(
            opened_at=_aware(row.opened_at),
            apply_link_opened_at=_aware(row.apply_link_opened_at),
            saved_job_id=row.saved_job_id if status is not None else None,
            saved_at=_aware(row.saved_at) if status is not None else None,
            applied_confirmed_at=_aware(row.applied_confirmed_at),
            board_status=status,
        ),
    }


def _salary(row: JobListing, members: list[JobListing]) -> SalaryOut | None:
    """The salary a source stated: this listing's own, else one from another source of the
    same role (named in `source`, so the card says where it comes from)."""
    for listing in (row, *members):
        if listing.salary_min is not None or listing.salary_max is not None:
            return SalaryOut(
                min=listing.salary_min,
                max=listing.salary_max,
                currency=listing.salary_currency,
                period=listing.salary_period,
                source=_provider_name(listing),
            )
    return None


def _listing_out(session: Session, row: JobListing, members=None) -> ListingOut:
    if members is None:
        members = _members(session, {row.group_id or row.id}).get(row.group_id or row.id, [])
    return ListingOut(**_listing_fields(session, row, members))


def _page_numbers(total: int, page: int, page_size: int) -> tuple[int, int, int]:
    """(page, page_size, pages) with safe bounds."""
    size = max(1, min(page_size, MAX_PAGE_SIZE))
    pages = max(1, -(-total // size))
    return max(1, min(page, pages)), size, pages


def list_listings(
    *,
    source_kind: str | None = None,
    provider: str | None = None,
    data_origin: str | None = None,
    saved: bool | None = None,
    q: str | None = None,
    alert_import: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ListingPageOut:
    """The user's stored listings, most recently seen first, with label filters.

    Args:
        source_kind: live_search | imported_alert | manual_entry.
        provider: arbeitnow | greenhouse | linkedin | stepstone | xing | manual.
        data_origin: live | fixture.
        saved: True = only listings on the board; False = only those not on it.
        q: words that must appear in the title or company.
        alert_import: only the listings this imported alert email created or updated.

    Raises:
        InvalidInputError: unknown label.
        NotFoundError: `alert_import` is not one of the user's imports.
    """
    if source_kind is not None and source_kind not in SOURCE_KINDS:
        raise InvalidInputError({"source_kind": "Unknown label."})
    with repo.session_scope() as session:
        query = select(JobListing).where(JobListing.user_id == current_user_id())
        if alert_import is not None:
            imported = session.get(AlertImport, alert_import)
            if imported is None or imported.user_id != current_user_id():
                raise NotFoundError("No such alert import.")
            ids = [i for i in json.loads(imported.listing_ids_json or "[]") if isinstance(i, int)]
            query = query.where(col(JobListing.id).in_(ids))
        if source_kind:
            query = query.where(JobListing.source_kind == source_kind)
        if provider:
            query = query.where(JobListing.provider == provider)
        if data_origin:
            query = query.where(JobListing.data_origin == data_origin)
        if saved is not None:
            on_board = (
                select(Job.id)
                .where(Job.id == JobListing.saved_job_id, Job.listing_id == JobListing.id)
                .exists()
            )
            query = query.where(on_board if saved else ~on_board)
        for word in clean_line(q or "").split()[:5]:
            like = f"%{word}%"
            query = query.where(
                or_(col(JobListing.title).ilike(like), col(JobListing.company).ilike(like))
            )
        total = session.exec(select(func.count()).select_from(query.subquery())).one()
        page, size, pages = _page_numbers(total, page, page_size)
        rows = session.exec(
            query.order_by(col(JobListing.last_seen_at).desc(), col(JobListing.id).desc())
            .offset((page - 1) * size)
            .limit(size)
        ).all()
        members = _members(session, {row.group_id or row.id for row in rows})
        items = [_listing_out(session, r, members.get(r.group_id or r.id, [])) for r in rows]
    return ListingPageOut(items=items, total=total, page=page, page_size=size, pages=pages)


DETAILS_SECONDS = 8.0


def _fetch_details(listing_id: int) -> None:
    """A Bundesagentur listing's posting text, fetched once, when the user opens or saves it.

    The search only lists titles; the text of one posting is asked for only for a listing the
    user chose, so the app never collects postings in bulk. A failure leaves the listing as it
    was (the next open tries again); it never blocks opening or saving.
    """
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        if row.provider != arbeitsagentur.SOURCE or row.detail_fetched_at is not None:
            return
        refnr = row.provider_job_id
    adapter = _arbeitsagentur()
    with repo.session_scope() as session:
        _honour_backoff(session, arbeitsagentur.SOURCE, adapter.backoff)
    try:
        text = adapter.details(refnr, Deadline(DETAILS_SECONDS))
    except AppError as exc:
        logger.info("Jobsuche details not loaded: %s", type(exc).__name__)
        return
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        if text:
            row.description = text
            if not row.language:
                row.language = "de"
        row.detail_fetched_at = utc_now()
        session.add(row)


def get_listing(listing_id: int) -> ListingDetailOut:
    """One listing with its full description and the other sources of the same role.

    Opening a Bundesagentur listing loads its posting text the first time (`_fetch_details`).
    """
    _fetch_details(listing_id)
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        members = _members(session, {row.group_id or row.id}).get(row.group_id or row.id, [])
        fields = _listing_fields(session, row, members)
        return ListingDetailOut(**fields, description=row.description)


def _leave_group(session: Session, row: JobListing) -> None:
    """Take a listing out of its group; if it was the group's first, the rest regroup."""
    old = row.group_id
    if old != row.id:
        return
    rest = session.exec(
        select(JobListing)
        .where(
            JobListing.user_id == row.user_id,
            JobListing.group_id == old,
            JobListing.id != row.id,
        )
        .order_by(JobListing.id)
    ).all()
    for other in rest:
        other.group_id = rest[0].id
        session.add(other)


def ungroup(listing_id: int) -> ListingOut:
    """Split a listing off its cross-posting group (the grouping was wrong). It stays alone."""
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        _leave_group(session, row)
        row.group_id, row.group_locked = row.id, True
        session.add(row)
        session.flush()
        return _listing_out(session, row)


def group_with(listing_id: int, other_listing_id: int) -> ListingOut:
    """Put a listing into another listing's group (the user says they are the same role).

    Raises:
        NotFoundError: either listing is missing or someone else's.
        InvalidInputError: both ids are the same listing.
    """
    if listing_id == other_listing_id:
        raise InvalidInputError({"with_listing_id": "Choose a different listing."})
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        other = _own_listing(session, other_listing_id)
        _leave_group(session, row)
        row.group_id, row.group_locked = other.group_id or other.id, False
        session.add(row)
        session.flush()
        return _listing_out(session, row)


def delete_listing(listing_id: int) -> None:
    """Remove a listing from discovery. A board card saved from it stays on the board."""
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        _leave_group(session, row)
        job_id = row.saved_job_id
        session.delete(row)
        session.flush()
        linked = job_id is not None and repo.owns_job(session, job_id)
        if linked and repo.get_job(session, job_id).listing_id == listing_id:
            repo.update_job(session, job_id, listing_id=None)


# ---------------------------------------------------------------- search


def _match_raw(criteria: SearchCriteria, read, raw: RawListing, now: datetime) -> Match | None:
    return matching.match(
        criteria,
        title=raw.title,
        location=raw.location,
        remote=raw.remote,
        seniority=raw.seniority,
        language=raw.language,
        posted_at=raw.posted_at,
        description=raw.description,
        tags=raw.tags,
        now=now,
        interpreted=read,
        near=raw.near,
    )


def _match_row(criteria: SearchCriteria, read, row: JobListing, now: datetime) -> Match | None:
    return matching.match(
        criteria,
        title=row.title,
        location=row.location,
        remote=row.remote,
        seniority=row.seniority,
        language=row.language,
        posted_at=row.posted_at,
        description=row.description,
        tags=json.loads(row.tags_json or "[]"),
        now=now,
        interpreted=read,
    )


def _status_out(
    result: FetchResult, source_id: str, name: str, coverage: str, criteria, matched: int
) -> SourceStatusOut:
    error = None
    if result.error is not None:
        error = SourceErrorOut(
            code=result.error.code,
            message=result.message or result.error.user_message,
            retryable=result.error.retryable,
            retry_at=getattr(result.error, "retry_at", None),
        )
    return SourceStatusOut(
        source_id=source_id,
        source=result.source,
        name=name,
        status=result.status,
        message=result.message,
        error=error,
        fetched_at=result.fetched_at,
        from_cache=result.from_cache,
        backoff_until=result.backoff_until,
        fetched_count=len(result.listings),
        matched_count=matched,
        data_origin=result.data_origin if result.listings else None,
        coverage=coverage,
        attribution=_attribution(result.source),
        filter_gaps=matching.source_gaps(result.source, criteria),
    )


def _sort_key(item: tuple[Match, datetime | None, str]):
    found, posted, title = item
    return (-found.score, -(posted.timestamp() if posted else 0.0), title.lower())


def run_search(
    criteria: SearchCriteria,
    on_progress: ProgressFn | None = None,
    *,
    page_size: int = 20,
    search_id: int | None = None,
) -> SearchPageOut:
    """Search the enabled sources, store the matches and return the first page.

    Two searches of one user can find the same new listing at the same moment; the second
    one to store it then runs once more (the provider pages are cached, so nothing is
    downloaded again) and updates the row the first one created.

    `search_id`: store the result in this saved search (a daily run, "Run now") instead of
    the search found by the criteria.
    """
    try:
        return _run_search(criteria, on_progress, page_size=page_size, search_id=search_id)
    except IntegrityError:
        logger.info("Search stored a listing at the same time as another one; running again")
        return _run_search(criteria, on_progress, page_size=page_size, search_id=search_id)


def _run_search(
    criteria: SearchCriteria,
    on_progress: ProgressFn | None,
    *,
    page_size: int,
    search_id: int | None = None,
) -> SearchPageOut:
    """One pass of `run_search`.

    Each live source gets a share of one overall deadline. A source that fails, is rate
    limited or delivers only some pages is reported in `sources` and the other sources'
    results are returned (`partial`). Matches are stored as listings (bounded), exact
    duplicates refreshed, cross-postings grouped; one card per group is returned. The search
    itself is saved, so further pages come from `search_page` without another fetch.
    """
    progress = on_progress or (lambda _message: None)
    settings = get_settings()
    now = clock.now()
    read = matching.interpret(criteria)
    deadline = Deadline(settings.discovery_search_deadline_seconds)

    feed, search_api, jobsuche = _arbeitnow(), _adzuna(), _arbeitsagentur()
    with repo.session_scope() as session:
        use_arbeitnow = _state(session, "arbeitnow").enabled
        adzuna_row = _state(session, adzuna.SOURCE, create=False)
        # Without the server's key Adzuna is "Not configured" and not asked, also offline
        # (offline, a configured Adzuna answers from its fixture and counts no call).
        use_adzuna = (adzuna_row is None or adzuna_row.enabled) and search_api.configured
        jobsuche_row = _state(session, arbeitsagentur.SOURCE, create=False)
        use_jobsuche = jobsuche_row is not None and jobsuche_row.enabled
        boards = [(b.scope, b.label) for b in _boards(session) if b.enabled]
        # A provider's "wait until" survives a restart: the adapters start from it.
        _honour_backoff(session, arbeitnow.SOURCE, feed.backoff)
        _honour_backoff(session, adzuna.SOURCE, search_api.backoff)
        _honour_backoff(session, arbeitsagentur.SOURCE, jobsuche.backoff)

    def share() -> Deadline:
        return Deadline(min(deadline.remaining, PER_SOURCE_SECONDS))

    fetched: list[tuple[str, str, FetchResult]] = []  # (source id, scope, result)
    if use_arbeitnow:
        progress("Asking Arbeitnow for its newest ads…")
        result = feed.fetch(share(), max_pages=settings.discovery_arbeitnow_pages)
        fetched.append(("arbeitnow", "", result))
    if use_adzuna:
        progress("Searching Adzuna…")
        result = search_api.fetch(criteria, share(), take_call=take_adzuna_call)
        fetched.append((adzuna.SOURCE, "", result))
    if use_jobsuche:
        progress("Searching the Jobsuche of the Bundesagentur für Arbeit…")
        result = jobsuche.fetch(criteria, share())
        fetched.append((arbeitsagentur.SOURCE, "", result))
    for token, label in boards:
        progress(f"Reading the Greenhouse board of {label or token}…")
        if deadline.expired:
            result = FetchResult(source="greenhouse", scope=token, status="skipped")
            result.message = "Skipped: the search ran out of time before this source."
            result.error = DeadlineExceededError("search deadline", user_message=result.message)
        else:
            budget = Deadline(min(deadline.remaining, PER_SOURCE_SECONDS))
            result = _greenhouse().fetch(token, budget)
        fetched.append((f"greenhouse:{token}", token, result))

    progress("Matching and de-duplicating…")
    statuses: list[SourceStatusOut] = []
    candidates: list[tuple[Match, datetime | None, str, RawListing, datetime | None]] = []
    for source_id, scope, result in fetched:
        matches = [
            (found, raw)
            for raw in result.listings
            if (found := _match_raw(criteria, read, raw, now)) is not None
        ]
        candidates += [(m, raw.posted_at, raw.title, raw, result.fetched_at) for m, raw in matches]
        if result.source == "greenhouse":
            label = result.label or dict(boards).get(scope)
            name = f"{label or scope} (Greenhouse board)"
            coverage = greenhouse.coverage(label, scope)
        else:
            info = portals.CATALOGUE[result.source]
            name, coverage = info.name, info.coverage
        statuses.append(_status_out(result, source_id, name, coverage, criteria, len(matches)))

    candidates.sort(key=lambda c: _sort_key(c[:3]))
    scored: dict[int, Match] = {}
    with repo.session_scope() as session:
        for _source_id, scope, result in fetched:
            row = _state(session, result.source, scope)
            _record_fetch(row, result)
            session.add(row)
        for status in statuses:
            source, _, scope = status.source_id.partition(":")
            status.last_success_at = _aware(_state(session, source, scope).last_success_at)
        for found, _posted, _title, raw, fetched_at in candidates[: settings.discovery_max_results]:
            row, _created = upsert_listing(
                session, raw, source_kind="live_search", seen_at=now, fetched_at=fetched_at
            )
            scored[row.id] = found
        if criteria.include_saved_listings:
            saved_rows = session.exec(
                select(JobListing).where(
                    JobListing.user_id == current_user_id(),
                    col(JobListing.source_kind).in_(("imported_alert", "manual_entry")),
                )
            ).all()
            saved_matches = 0
            for row in saved_rows:
                found = _match_row(criteria, read, row, now)
                if found is not None and row.id not in scored:
                    scored[row.id] = found
                    saved_matches += 1
            statuses.append(
                SourceStatusOut(
                    source_id="saved",
                    source="saved",
                    name=SAVED_SOURCE_NAME,
                    status="ok",
                    fetched_count=len(saved_rows),
                    matched_count=saved_matches,
                    coverage="Jobs from your imported alert emails and your manual entries.",
                    filter_gaps=matching.source_gaps("saved", criteria),
                )
            )
        session.flush()

        # One card per cross-posting group: the best-scored listing speaks for the group.
        rows = {
            row.id: row
            for row in session.exec(
                select(JobListing).where(col(JobListing.id).in_(list(scored)))
            ).all()
        }
        best: dict[int, int] = {}
        order = sorted(
            scored, key=lambda i: _sort_key((scored[i], _aware(rows[i].posted_at), rows[i].title))
        )
        for listing_id in order:
            best.setdefault(rows[listing_id].group_id or listing_id, listing_id)
        items = [
            {
                "id": listing_id,
                "score": scored[listing_id].score,
                "matched": scored[listing_id].matched,
                "unknown": scored[listing_id].unknown,
            }
            for listing_id in order
            if best[rows[listing_id].group_id or listing_id] == listing_id
        ]
        origins = {s.data_origin for s in statuses if s.data_origin}
        origins |= {rows[item["id"]].data_origin for item in items}
        live_statuses = [s for s in statuses if s.source != "saved"]
        notes = _notes(criteria, live_statuses)
        record = _save_search(
            session,
            criteria,
            {
                "items": items,
                "sources": [s.model_dump(mode="json") for s in statuses],
                "notes": notes,
                "partial": any(s.status != "ok" for s in live_statuses),
                "enabled": [s.source_id for s in live_statuses],
            },
            data_origin="mixed" if len(origins) > 1 else next(iter(origins), "none"),
            now=now,
            search_id=search_id,
        )
        session.flush()
        return _search_page(session, record, 1, page_size)


def _notes(criteria: SearchCriteria, live: list[SourceStatusOut]) -> list[str]:
    """Plain sentences about what this search could not do."""
    notes: list[str] = []
    if not live:
        notes.append("No live source is enabled. Enable Arbeitnow or add a company board.")
    if criteria.include_unknown and (
        criteria.seniority or criteria.language or criteria.posted_within_days
        or criteria.work_modes or criteria.remote_in or matching.interpret(criteria).seniority
    ):  # fmt: skip
        notes.append(
            "Listings that do not state a filtered detail are included and marked "
            '"not provided". Switch off "include unknown" to hide them.'
        )
    notes.append(
        "LinkedIn, Stepstone and XING are not searched live (no API available to this app). "
        "Use the portal links to continue there, or import their job-alert emails."
    )
    return notes


def _save_search(
    session: Session,
    criteria: SearchCriteria,
    result: dict,
    *,
    data_origin: str,
    now: datetime,
    search_id: int | None = None,
) -> SearchRecord:
    user_id = current_user_id()
    key = matching.criteria_hash(criteria)
    if search_id is not None:
        record = _own_search(session, search_id)
    else:
        record = session.exec(
            select(SearchRecord).where(
                SearchRecord.user_id == user_id, SearchRecord.criteria_hash == key
            )
        ).first()
    if record is None:
        record = SearchRecord(user_id=user_id, criteria_hash=key, criteria_json="", run_count=0)
    record.criteria_json = criteria.model_dump_json()
    record.result_json = json.dumps(result, ensure_ascii=False)
    record.total = len(result["items"])
    record.data_origin = data_origin
    record.run_count += 1
    record.last_run_at = now
    session.add(record)
    session.flush()
    # Keep the newest searches only; a pinned (saved) search is never pruned.
    old = session.exec(
        select(SearchRecord)
        .where(SearchRecord.user_id == user_id, col(SearchRecord.pinned).is_(False))
        .order_by(col(SearchRecord.last_run_at).desc(), col(SearchRecord.id).desc())
        .offset(MAX_SAVED_SEARCHES)
    ).all()
    for stale in old:
        session.delete(stale)
    return record


def _own_search(session: Session, search_id: int) -> SearchRecord:
    record = session.get(SearchRecord, search_id)
    if record is None or record.user_id != current_user_id():
        raise NotFoundError(f"Search {search_id} not found")
    return record


def _search_page(
    session: Session, record: SearchRecord, page: int, page_size: int, *, new_only: bool = False
) -> SearchPageOut:
    from app.discovery import daily

    criteria = SearchCriteria.model_validate_json(record.criteria_json)
    stored = json.loads(record.result_json or "{}")
    items = stored.get("items", [])
    # "New": jobs the user hadn't seen before and hasn't looked at in this saved search yet.
    fresh = set(daily.new_since(session, record, record.last_viewed_at)) if record.pinned else set()
    if new_only:
        items = [item for item in items if item["id"] in fresh]
    page, size, pages = _page_numbers(len(items), page, page_size)
    window = items[(page - 1) * size : page * size]
    rows = {
        row.id: row
        for row in session.exec(
            select(JobListing).where(
                JobListing.user_id == record.user_id,
                col(JobListing.id).in_([item["id"] for item in window]),
            )
        ).all()
    }
    members = _members(session, {row.group_id or row.id for row in rows.values()})
    results = [
        SearchResultOut(
            listing=_listing_out(session, rows[i["id"]], members.get(rows[i["id"]].group_id, [])),
            score=i["score"],
            matched=i["matched"],
            unknown=i["unknown"],
            is_new=i["id"] in fresh,
        )
        for i in window
        if i["id"] in rows  # a listing the user deleted since the search ran
    ]
    read = matching.interpret(criteria)
    return SearchPageOut(
        search_id=record.id,
        criteria=criteria,
        query=matching.describe(criteria),
        interpreted=InterpretedOut(role_terms=list(read.role_terms), seniority=read.seniority),
        ran_at=_aware(record.last_run_at),
        data_origin=record.data_origin,
        partial=bool(stored.get("partial")),
        enabled_sources=stored.get("enabled", []),
        sources=[SourceStatusOut.model_validate(s) for s in stored.get("sources", [])],
        results=results,
        total=len(items),
        page=page,
        page_size=size,
        pages=pages,
        portal_links=portal_links(criteria),
        notes=stored.get("notes", []),
        new_count=len(fresh),
        new_only=new_only,
        last_viewed_at=_aware(record.last_viewed_at),
    )


def search_page(
    search_id: int, page: int = 1, page_size: int = 20, *, new_only: bool = False
) -> SearchPageOut:
    """A page of a stored search's results (no provider request). `new_only`: only the
    results marked "New".

    Raises:
        NotFoundError: no such search for this user.
    """
    with repo.session_scope() as session:
        record = _own_search(session, search_id)
        return _search_page(session, record, page, page_size, new_only=new_only)


def _summary(session: Session, record: SearchRecord) -> SearchSummaryOut:
    from app.discovery import daily

    criteria = SearchCriteria.model_validate_json(record.criteria_json)
    stored = json.loads(record.result_json or "{}")
    return SearchSummaryOut(
        id=record.id,
        criteria=criteria,
        query=matching.describe(criteria),
        name=record.name,
        pinned=record.pinned,
        total=record.total,
        data_origin=record.data_origin,
        run_count=record.run_count,
        created_at=_aware(record.created_at),
        last_run_at=_aware(record.last_run_at),
        daily_enabled=record.daily_enabled,
        daily_time=record.daily_time,
        timezone=daily.user_timezone(session, record.user_id),
        next_run_at=_aware(record.next_run_at),
        last_new_count=record.last_new_count,
        unseen_count=daily.unseen_count(session, record) if record.pinned else 0,
        last_viewed_at=_aware(record.last_viewed_at),
        runs=[SearchRunOut(**vars(entry)) for entry in daily.run_log(record)],
        run_sources=[
            RunSourceOut(
                source_id=str(source.get("source_id", "")),
                name=str(source.get("name", "")),
                status=str(source.get("status", "")),
                message=str(source.get("message") or ""),
            )
            for source in stored.get("sources", [])
            if isinstance(source, dict)
        ],
        daily_limit=get_settings().discovery_max_daily_searches,
    )


def list_searches() -> list[SearchSummaryOut]:
    """The user's searches: saved (pinned) ones first, then the others; each group most
    recently run first."""
    with repo.session_scope() as session:
        records = session.exec(
            select(SearchRecord)
            .where(SearchRecord.user_id == current_user_id())
            .order_by(
                col(SearchRecord.pinned).desc(),
                col(SearchRecord.last_run_at).desc(),
                col(SearchRecord.id).desc(),
            )
        ).all()
        return [_summary(session, record) for record in records]


_UNSET = object()


def update_search(
    search_id: int, *, name: object = _UNSET, pinned: object = _UNSET
) -> SearchSummaryOut:
    """Save (pin), rename or unpin one of the user's searches. Only the given fields change.

    `name` "" or None removes the name (the search is shown by its query).

    Raises:
        NotFoundError: no such search for this user.
        InvalidInputError: the name is too long, or too many searches are pinned.
    """
    with repo.session_scope() as session:
        record = _own_search(session, search_id)
        if name is not _UNSET:
            cleaned = clean_line(name or "")
            if len(cleaned) > SEARCH_NAME_MAX_CHARS:
                raise InvalidInputError(
                    {"name": f"A search name can have at most {SEARCH_NAME_MAX_CHARS} characters."}
                )
            record.name = cleaned or None
        if pinned is not _UNSET and bool(pinned) != record.pinned:
            if pinned:
                count = session.exec(
                    select(func.count())
                    .select_from(SearchRecord)
                    .where(
                        SearchRecord.user_id == record.user_id,
                        col(SearchRecord.pinned).is_(True),
                    )
                ).one()
                if count >= MAX_PINNED_SEARCHES:
                    raise InvalidInputError(
                        {
                            "pinned": f"You can save at most {MAX_PINNED_SEARCHES} searches. "
                            "Remove one you no longer need first."
                        }
                    )
            record.pinned = bool(pinned)
            if not record.pinned:
                from app.discovery import daily

                daily.stop_daily(session, record)  # only a saved search runs daily
        session.add(record)
        session.flush()
        return _summary(session, record)


def search_summary(search_id: int) -> SearchSummaryOut:
    """One of the user's searches with its daily-run status.

    Raises:
        NotFoundError: no such search for this user.
    """
    with repo.session_scope() as session:
        return _summary(session, _own_search(session, search_id))


def delete_search(search_id: int) -> None:
    with repo.session_scope() as session:
        session.delete(_own_search(session, search_id))


def portal_links(criteria: SearchCriteria) -> list[PortalLinkOut]:
    """ "Continue searching on the portal" links for the user to open. Never fetched."""
    return [
        PortalLinkOut(portal=p.portal, name=p.name, url=p.url, note=p.note)
        for p in portals.portal_links(criteria)
    ]


def search_subject(criteria: SearchCriteria) -> str:
    """The run subject of a search: the same criteria never run twice at once."""
    return f"discovery:search:{matching.criteria_hash(criteria)}"


# ---------------------------------------------------------------- quick skills check


def _knowledge_chunks():
    """Every chunk of the current user's knowledge base, read without an embedding function:
    the skills check must never call a model or an embedding provider."""
    from app.rag.ingest import collection_name, make_vectorstore
    from app.rag.retriever import _read_chunks

    settings = get_settings()
    store = make_vectorstore(None, settings.chroma_dir, collection_name(current_namespace()))
    return _read_chunks(store)


def skills_check(listing_id: int) -> SkillsCheckOut:
    """Which of a listing's skills appear word for word in the user's own documents.

    Lexical only (app/discovery/skills.py): no model or embedding call. Cached per listing
    content and knowledge-base content.

    Raises:
        NotFoundError: no such listing for this user.
    """
    user_id = current_user_id()
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        title, description = row.title, row.description or ""
        tags = _tags(row)
        documents = {
            doc.filename: doc.id
            for doc in session.exec(select(Document).where(Document.user_id == user_id)).all()
        }
    chunks = _knowledge_chunks()
    key = skills.CACHE.key(
        user_id, listing_id, skills.listing_fingerprint(title, description, tags), chunks
    )
    result = skills.CACHE.get(key)
    if result is None:
        result = skills.check(skills.listing_skills(title, description, tags), chunks)
        skills.CACHE.put(key, result)
    items = []
    for item in result.skills:
        evidence = None
        if item.evidence is not None:
            evidence = SkillEvidenceOut(
                chunk_id=item.evidence.chunk_id,
                doc_name=item.evidence.doc_name,
                document_id=documents.get(item.evidence.doc_name),
                snippet=item.evidence.snippet,
            )
        items.append(
            SkillCheckItemOut(
                skill=item.skill, source=item.source, status=item.status, evidence=evidence
            )
        )
    return SkillsCheckOut(
        listing_id=listing_id,
        has_documents=result.chunks_indexed > 0,
        chunks_indexed=result.chunks_indexed,
        skills=items,
        note=SKILLS_NOTE,
    )


# ---------------------------------------------------------------- manual entry and fixtures


def add_manual(
    *,
    title: str,
    company: str,
    url: str | None = None,
    apply_url: str | None = None,
    location: str | None = None,
    description: str | None = None,
) -> ManualEntryOut:
    """Add a role by hand, labelled "manual_entry". Nothing is fetched.

    A LinkedIn, Stepstone or XING job link is stored in its canonical form, so an entry for
    a job that an alert already brought in updates that listing instead of duplicating it.

    Raises:
        InvalidInputError: {field: message} for an empty title or company, a link that is
            not a public https link, or text that is too long.
    """
    errors: dict[str, str] = {}
    title, company = clean_line(title), clean_line(company)
    if not 2 <= len(title) <= 200:
        errors["title"] = "Please enter the job title (2 to 200 characters)."
    if not 2 <= len(company) <= 200:
        errors["company"] = "Please enter the company (2 to 200 characters)."
    location = clean_line(location) or None
    if location and len(location) > 200:
        errors["location"] = "The location is too long (max 200 characters)."
    text = clean_multiline(description)
    if len(text) > DESCRIPTION_MAX_CHARS:
        errors["description"] = f"The job text is too long (max {DESCRIPTION_MAX_CHARS:,})."
    link = link_status = None
    if clean_line(url):
        portal_job = links.detect_portal_job(clean_line(url))
        link = portal_job[1].url if portal_job else links.public_https_url(clean_line(url))
        if link is None:
            errors["url"] = "Please enter a full https:// link to the posting."
    apply_link = None
    if clean_line(apply_url):
        apply_link = links.public_https_url(clean_line(apply_url))
        if apply_link is None:
            errors["apply_url"] = "Please enter a full https:// application link."
    if errors:
        raise InvalidInputError(errors)
    link_status = "ok" if link else "missing"
    basis = link or f"{derive.fold(title)}|{derive.fold(company)}|{derive.fold(location or '')}"
    raw = RawListing(
        provider="manual",
        provider_job_id="m-" + hashlib.sha256(basis.encode()).hexdigest()[:24],
        title=title,
        company=company,
        location=location,
        remote=derive.remote_mode(title, location),
        seniority=derive.seniority(title),
        description=text,
        canonical_url=link,
        apply_url=apply_link,
        link_status=link_status,
        data_origin="live",
    )
    with repo.session_scope() as session:
        row, created = upsert_listing(session, raw, source_kind="manual_entry")
        session.flush()
        return ManualEntryOut(listing=_listing_out(session, row), created=created)


def import_alert_fixtures(only: list[str] | None = None) -> AlertFixtureImportOut:
    """Import the committed synthetic alert emails (offline mode only), labelled fixture.

    A portal whose alert import is not switched on is reported as "opt_in_required" and
    nothing of it is imported: the opt-in applies to fixtures as it does to a real mailbox.

    Raises:
        FixturesOnlyOfflineError: not in offline mode.
    """
    from app.discovery import alerts

    if not get_settings().offline_mode:
        raise FixturesOnlyOfflineError("fixture alert import outside offline mode")
    folder = FIXTURE_DIR / "alerts"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    results: list[AlertFixtureResultOut] = []
    for entry in manifest["emails"]:
        portal = entry["portal"]
        if only and portal not in only:
            continue
        out = AlertFixtureResultOut(
            portal=portal,
            message_id=entry["message_id"],
            subject=entry["subject"],
            language=entry["language"],
            status="opt_in_required",
        )
        results.append(out)
        if not alerts.alerts_enabled(portal):
            continue
        email = alerts.AlertEmail(
            message_id=entry["message_id"],
            sender=entry["sender"],
            subject=entry["subject"],
            received_at=datetime.fromisoformat(entry["received_at"]),
            html=(folder / entry["html"]).read_text(encoding="utf-8") if entry.get("html") else "",
            text=(folder / entry["text"]).read_text(encoding="utf-8") if entry.get("text") else "",
        )
        done = alerts.import_alert(portal, email, data_origin="fixture")
        if done.already_imported:
            out.status = "already_imported"
        elif done.reason:  # e.g. a confirmation of an application: evidence, not an alert
            out.status = "not_an_alert"
        else:
            out.status = "imported"
        out.created, out.updated = done.created, done.updated
        out.skipped, out.flagged = done.skipped, done.flagged
    return AlertFixtureImportOut(
        results=results,
        created=sum(r.created for r in results),
        updated=sum(r.updated for r in results),
    )


# ---------------------------------------------------------------- actions


def open_original(listing_id: int) -> LinkOut:
    """The validated link of the original posting, and a note that the user opened it.

    The server does not request the link.

    Raises:
        NotFoundError: no such listing for this user.
        LinkUnavailableError: the listing has no verified link.
    """
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        if not row.canonical_url:
            raise LinkUnavailableError(f"listing {listing_id} has no link")
        row.opened_at = utc_now()
        session.add(row)
        session.flush()
        return LinkOut(
            url=row.canonical_url,
            host=links.link_host(row.canonical_url),
            kind="original",
            is_posting_page=True,
            note=OPEN_NOTE,
            listing=_listing_out(session, row),
        )


def open_apply_link(listing_id: int) -> LinkOut:
    """The application link (or, if the source has none, the posting page) for the browser.

    Records only that the link was opened. The board card is NOT moved to Applied: that
    needs `confirm_applied` or matching email evidence.

    Raises:
        NotFoundError: no such listing for this user.
        LinkUnavailableError: the listing has no verified link.
    """
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        url = row.apply_url or row.canonical_url
        if not url:
            raise LinkUnavailableError(f"listing {listing_id} has no link")
        row.apply_link_opened_at = utc_now()
        session.add(row)
        session.flush()
        return LinkOut(
            url=url,
            host=links.link_host(url),
            kind="apply",
            is_posting_page=row.apply_url is None,
            note=APPLY_NOTE,
            listing=_listing_out(session, row),
        )


def _save(session: Session, row: JobListing) -> tuple[Job, bool]:
    """The listing's board card, created if needed. Returns (job, created)."""
    existing = _card(session, row)
    if existing is not None:
        return existing, False
    previous = row.saved_job_id  # a card that was deleted since
    listing_id = row.id
    job = repo.create_job(
        session,
        title=row.title,
        company=row.company or NO_COMPANY,
        url=row.canonical_url,
        raw_text=row.description,
        status=JobStatus.SAVED.value,
    )
    job = repo.update_job(session, job.id, listing_id=listing_id)
    # Claim the listing for this card only if no other request did so in the meantime
    # (a double click): the loser removes its card and returns the winner's.
    slot = col(JobListing.saved_job_id)
    claimed = session.exec(
        update(JobListing)
        .where(
            col(JobListing.id) == listing_id,
            slot.is_(None) if previous is None else or_(slot.is_(None), slot == previous),
        )
        .values(saved_job_id=job.id, saved_at=utc_now())
    )
    session.commit()
    session.refresh(row)
    if claimed.rowcount == 0:
        repo.delete_job(session, job.id)
        session.commit()
        return repo.get_job(session, row.saved_job_id), False
    return job, True


def save_to_board(listing_id: int) -> SaveOut:
    """Save a listing as a board card in "Saved" (idempotent: saving twice gives one card).

    The card links back (`Job.listing_id`) and carries the listing's description as its job
    text, so the fit analysis and CV review can start from `job_id` without fetching.

    Raises:
        NotFoundError: no such listing for this user.
    """
    _fetch_details(listing_id)
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        job, created = _save(session, row)
        return SaveOut(
            job_id=job.id,
            created=created,
            board_status=job.status,
            has_posting_text=bool(job.raw_text),
            posting_text_chars=len(job.raw_text or ""),
            listing=_listing_out(session, row),
        )


def confirm_applied(listing_id: int) -> AppliedOut:
    """The user confirms they submitted the application: the card moves to Applied.

    Saves the listing to the board first if it is not there. A card that is already past
    "Saved" (Applied, Interview, …) is not moved back; the confirmation is still recorded.

    Raises:
        NotFoundError: no such listing for this user.
    """
    with repo.session_scope() as session:
        row = _own_listing(session, listing_id)
        job, _created = _save(session, row)
        row.applied_confirmed_at = utc_now()
        session.add(row)
        if job.status == JobStatus.SAVED.value:
            moved = board.transition(
                job.id,
                JobStatus.APPLIED.value,
                source="discovery",
                reason=f"You confirmed that you applied ({_provider_name(row)} listing).",
                session=session,
            )
        else:
            moved = board.Transition(
                False,
                job.id,
                job.status,
                job.status,
                "The card is already past Saved, so it was not moved.",
            )
        session.flush()
        return AppliedOut(
            job_id=job.id,
            moved=moved.applied,
            from_status=moved.from_status,
            to_status=moved.to_status if moved.applied else moved.from_status,
            reason=moved.reason,
            event_id=moved.event_id,
            listing=_listing_out(session, row),
        )


# ---------------------------------------------------------------- delete my data


def delete_all_for_current_user() -> None:
    """Remove every discovery row of the current user ("Delete all my data")."""
    user_id = current_user_id()
    with repo.session_scope() as session:
        for model in (JobListing, SourceState, SearchRecord, AlertImport):
            for row in session.exec(select(model).where(model.user_id == user_id)).all():
                session.delete(row)
    logger.info("Discovery data of user %d deleted", user_id)
