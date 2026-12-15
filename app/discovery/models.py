# What: the tables of job discovery: listings, per-source state, searches, imported alerts.
# Why: a discovered role must keep where it came from (provider, link, live or fixture, when
#      it was last seen) and what the user did with it, so the Jobs page can label every card
#      honestly and "Applied" is only ever set by an explicit confirmation.
# Used by: app/discovery/service.py (the only writer), app/db/migrations.py (`MODEL_MODULES`
#          imports this module so `create_all` creates the tables).
#
# Every row belongs to one user (`user_id`). A value the source did not give is NULL; the API
# reports it as "not provided" and never fills it with a guess.

from datetime import datetime
from typing import Literal

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.db.models import utc_now

# How a listing reached the app.
SourceKind = Literal["live_search", "imported_alert", "manual_entry"]
# Real provider data, or the committed synthetic fixtures (offline mode, tests, demo).
DataOrigin = Literal["live", "fixture"]
RemoteMode = Literal["remote", "hybrid", "onsite", "unknown"]

SOURCE_KINDS: tuple[str, ...] = ("live_search", "imported_alert", "manual_entry")
DATA_ORIGINS: tuple[str, ...] = ("live", "fixture")
REMOTE_MODES: tuple[str, ...] = ("remote", "hybrid", "onsite", "unknown")

DESCRIPTION_MAX_CHARS = 20_000  # plain text kept per listing (fits the board's 30,000 limit)


class JobListing(SQLModel, table=True):
    """One role from one source, as one user saw it.

    The same role from two sources is two rows with the same `group_id` (a cross-posting
    group), so each source keeps its own link and freshness. The same role from the same
    source again (same provider job id, or the same validated link) updates this row.
    """

    __tablename__ = "discovery_listing"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "provider", "provider_job_id", name="uq_discovery_listing_provider_job"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    # arbeitnow | greenhouse | linkedin | stepstone | xing | manual
    provider: str = Field(index=True)
    # The provider's own id. Greenhouse: "<board>:<job post id>". Without one (a manual entry,
    # an alert card whose link could not be read) a stable hash of the card.
    provider_job_id: str
    scope: str = ""  # Greenhouse: the company's board token; otherwise ""
    source_kind: str = Field(index=True)  # SourceKind
    data_origin: str = "live"  # DataOrigin

    title: str
    company: str | None = None
    location: str | None = None
    remote: str = "unknown"  # RemoteMode
    seniority: str | None = None  # intern | junior | mid | senior | lead, from the title only
    language: str | None = None  # "en", "de", …
    language_source: str | None = None  # "provider" | "detected" (from the description)
    posted_at: datetime | None = None
    description: str = ""  # plain text, at most DESCRIPTION_MAX_CHARS
    tags_json: str = "[]"

    # Links. Only validated https links are stored (app/discovery/links.py); the server
    # never requests them.
    canonical_url: str | None = Field(default=None, index=True)
    apply_url: str | None = None
    # ok | missing (the source gave none) | rejected (not https / not the portal's domain) |
    # unresolved (a tracking link that would need a network call to resolve)
    link_status: str = "ok"

    # Cross-posting group: the id of the group's first listing (its own id when alone).
    group_id: int | None = Field(default=None, index=True)
    group_locked: bool = False  # the user split it off; never regroup automatically
    norm_company: str = Field(default="", index=True)
    norm_title: str = Field(default="", index=True)
    # The employer's web domain from the listing's links, for its logo (app/companies/domain.py)
    company_domain: str | None = None
    company_domain_source: str | None = None  # posting | greenhouse
    # Salary only when the provider states it (Adzuna: `salary_is_predicted` is "0"); never a
    # prediction or an estimate. Shown with its source.
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None  # "EUR"
    salary_period: str | None = None  # "year"

    # Seen in a job-alert email from the mailbox's first import, or in one older than that
    # import: a backlog the user had before tracking began, so its job is never "New"
    # (app/discovery/daily.py). Later alerts leave it False.
    alert_backfill: bool = False

    # Freshness.
    first_seen_at: datetime = Field(default_factory=utc_now)
    last_seen_at: datetime = Field(default_factory=utc_now)
    fetched_at: datetime | None = None  # when the provider data behind this row was fetched
    seen_count: int = 1

    # What the user did (all user-initiated; none of these marks the card Applied by itself).
    opened_at: datetime | None = None
    apply_link_opened_at: datetime | None = None
    saved_job_id: int | None = Field(default=None, index=True)  # the board card (`Job.id`)
    saved_at: datetime | None = None
    applied_confirmed_at: datetime | None = None


class SourceState(SQLModel, table=True):
    """One user's setting and last result for one source.

    `source` is arbeitnow | greenhouse | linkedin | stepstone | xing; `scope` is the
    Greenhouse board token (one row per company board), otherwise "".
    """

    __tablename__ = "discovery_source"
    __table_args__ = (
        UniqueConstraint("user_id", "source", "scope", name="uq_discovery_source_scope"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    source: str = Field(index=True)
    scope: str = ""
    label: str | None = None  # Greenhouse: the company name the board reported
    enabled: bool = True
    # Portals only: the independent opt-in to import that portal's job-alert emails.
    alerts_enabled: bool = False
    alerts_enabled_at: datetime | None = None
    last_success_at: datetime | None = None
    last_count: int | None = None
    last_error: str | None = None  # safe to show
    last_error_at: datetime | None = None
    backoff_until: datetime | None = None  # rate limited: no request before this time
    # Calls counted against a monthly budget (Adzuna; one row for the whole server, user 0,
    # because the key is the server's): the month ("2026-12") and the calls made in it.
    calls_month: str | None = None
    calls_used: int = 0
    created_at: datetime = Field(default_factory=utc_now)


class SearchRecord(SQLModel, table=True):
    """A search the user ran: the criteria, when it ran and its (bounded) ordered results.

    One row per distinct set of criteria; running the same search again refreshes it (and
    keeps its name and pin). A pinned search is a "saved search": it is listed first and never
    pruned with the oldest searches.
    """

    __tablename__ = "discovery_search"
    __table_args__ = (
        UniqueConstraint("user_id", "criteria_hash", name="uq_discovery_search_criteria"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    criteria_hash: str
    criteria_json: str
    result_json: str = "{}"  # ordered results (listing id, score, notes) + per-source status
    total: int = 0
    data_origin: str = "live"
    run_count: int = 1
    created_at: datetime = Field(default_factory=utc_now)
    last_run_at: datetime = Field(default_factory=utc_now)
    name: str | None = None  # the user's name for it; None: shown as its query
    pinned: bool = False
    # Daily runs (app/discovery/scheduler.py). Only a saved (pinned) search can run daily.
    daily_enabled: bool = False
    daily_time: str = "07:00"  # local time of the user's timezone, HH:MM
    next_run_at: datetime | None = None  # UTC; NULL when daily runs are off
    last_scheduled_on: str | None = None  # the local date of the last scheduled run
    # Results first seen in the newest run (counted per cross-posting group, so the same job
    # from three sources counts once). `run_log_json`: the newest runs, newest first:
    # [{"at", "trigger": "daily"|"run_now", "new", "total", "status"}].
    last_new_count: int = 0
    run_log_json: str = "[]"
    last_viewed_at: datetime | None = None  # "New" = first seen after this
    # Two API workers never run the same search at once: the run holds this lease.
    lease_owner: str | None = None
    lease_until: datetime | None = None


class AlertImport(SQLModel, table=True):
    """One imported job-alert email (never its body), so the same message imports once."""

    __tablename__ = "discovery_alert_import"
    __table_args__ = (
        UniqueConstraint("user_id", "portal", "message_id", name="uq_discovery_alert_message"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    portal: str
    message_id: str
    received_at: datetime | None = None
    data_origin: str = "live"
    created: int = 0
    updated: int = 0
    skipped: int = 0
    # The listings this email created or updated (ids), so the Inbox can open exactly them in
    # Find jobs. Imports made before migration 51 have none ("[]").
    listing_ids_json: str = "[]"
    imported_at: datetime = Field(default_factory=utc_now)
