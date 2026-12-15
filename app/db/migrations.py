# What: versioned schema migrations for the app database (`data/runtime/app.db`).
# Why: `SQLModel.metadata.create_all` adds new tables but never new columns, so a database
#      created by an older version of the app would break on the first query for a new field.
#      Each migration here is a small idempotent step; `migrate()` runs the pending ones in
#      order, records them in `schema_migrations`, and copies the database file first so a bad
#      upgrade can be rolled back by restoring the copy (docs/DEPLOYMENT.md).
# Used by: app/db/repo.py (`init_db`), tests/test_migrations.py.
#
# Adding a migration: write `def _mNN_name(conn) -> None`, make it safe to run twice (use
# `add_column` / `has_column`), and append `Migration(NN, "name", _mNN_name)` to MIGRATIONS.
# Never edit or renumber a migration that has shipped.

import importlib
import importlib.util
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Connection, Engine, inspect, text
from sqlmodel import SQLModel

from app.utils.logging import get_logger

logger = get_logger(__name__)

# Every module that defines SQLModel tables. Imported before `create_all`, so their tables
# exist. Modules that are not installed in this checkout are skipped.
MODEL_MODULES = (
    "app.db.models",
    "app.ats.models",
    "app.discovery.models",
    "app.gmail.models",
)


def import_all_models() -> None:
    for module in MODEL_MODULES:
        try:
            found = importlib.util.find_spec(module) is not None
        except ModuleNotFoundError:  # the parent package doesn't exist either
            found = False
        if found:
            importlib.import_module(module)


# ---------------------------------------------------------------- helpers for migrations


def has_table(conn: Connection, table: str) -> bool:
    return inspect(conn).has_table(table)


def has_column(conn: Connection, table: str, column: str) -> bool:
    rows = conn.execute(text(f'PRAGMA table_info("{table}")')).all()
    return any(row[1] == column for row in rows)


def add_column(conn: Connection, table: str, column: str, ddl: str) -> bool:
    """`ALTER TABLE table ADD COLUMN column ddl` unless the column (or table) is absent/present.

    Example: add_column(conn, "job", "user_id", "INTEGER NOT NULL DEFAULT 1").
    Returns True if the column was added.
    """
    if not has_table(conn, table) or has_column(conn, table, column):
        return False
    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {ddl}'))
    return True


def has_index(conn: Connection, name: str) -> bool:
    row = conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = :name"), {"name": name}
    ).first()
    return row is not None


def create_index(
    conn: Connection, name: str, table: str, columns: str, unique: bool = False
) -> None:
    if has_table(conn, table) and not has_index(conn, name):
        kind = "UNIQUE INDEX" if unique else "INDEX"
        conn.execute(text(f'CREATE {kind} "{name}" ON "{table}" ({columns})'))


# ---------------------------------------------------------------- migrations


def _m01_users_and_ownership(conn: Connection) -> None:
    """Accounts: every job, document, usage row and rating gets an owner.

    All rows that existed before belong to the local user (id 1, namespace "local"), which is
    also the namespace their memory and knowledge base already use. The first account
    registered in the web app claims that user (app/api/security.py).
    """
    if not conn.execute(text('SELECT 1 FROM "user" WHERE id = 1')).first():
        conn.execute(
            text(
                'INSERT INTO "user" (id, email, display_name, password_hash, namespace, '
                "is_active, created_at) VALUES (1, 'local@localhost', 'Local user', NULL, "
                "'local', 1, :now)"
            ),
            {"now": _db_now()},
        )
    for table in ("job", "document", "usagelog", "feedback"):
        add_column(conn, table, "user_id", "INTEGER NOT NULL DEFAULT 1")
        create_index(conn, f"ix_{table}_user_id", table, "user_id")

    # File names were unique for the whole database; now they are unique per user.
    if has_index(conn, "ix_document_filename"):
        conn.execute(text('DROP INDEX "ix_document_filename"'))
    create_index(conn, "ix_document_filename", "document", "filename")
    if has_table(conn, "document") and not _has_unique_constraint(conn, "document"):
        create_index(conn, "uq_document_user_file", "document", "user_id, filename", unique=True)


def _db_now() -> str:
    """Now in the text format SQLAlchemy stores DATETIME columns in on SQLite."""
    return datetime.now(UTC).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")


def _has_unique_constraint(conn: Connection, table: str) -> bool:
    """True if `table` was created with the (user_id, filename) constraint or index."""
    if has_index(conn, "uq_document_user_file"):
        return True
    return any(
        set(c["column_names"]) == {"user_id", "filename"}
        for c in inspect(conn).get_unique_constraints(table)
    )


def _m02_board_links_and_status_source(conn: Connection) -> None:
    """Board cards link to a discovered listing and a CV revision, and remember what set
    their column (a manual move, an email, …) so late evidence can't overrule the user."""
    add_column(conn, "job", "listing_id", "INTEGER")
    add_column(conn, "job", "cv_revision_id", "INTEGER")
    add_column(conn, "job", "applied_at", "DATETIME")
    add_column(conn, "job", "status_source", "VARCHAR NOT NULL DEFAULT 'manual'")
    add_column(conn, "job", "status_changed_at", "DATETIME")
    add_column(conn, "job", "status_evidence_at", "DATETIME")
    create_index(conn, "ix_job_listing_id", "job", "listing_id")


_PROVENANCE_COLUMNS = (
    ("model", "VARCHAR"),
    ("provider", "VARCHAR"),
    ("gateway", "VARCHAR"),
    ("prompt_versions_json", "VARCHAR"),
    ("prompt_release", "VARCHAR"),
    ("run_id", "VARCHAR"),
)


def _m10_prompt_provenance(conn: Connection) -> None:
    """Drafts, interviews and ratings remember what produced or what was rated.

    The provenance of existing rows stays NULL, which reads as "unknown": the model and
    prompt versions of an old draft can't be reconstructed, so nothing is guessed. Only the
    revision id is filled in for old drafts, because it is an identifier, not a fact about
    how the draft was made.
    """
    for column, ddl in _PROVENANCE_COLUMNS:
        add_column(conn, "draft", column, ddl)
        add_column(conn, "interviewsession", column, ddl)
    add_column(conn, "draft", "run_action", "VARCHAR")
    add_column(conn, "draft", "generated_at", "DATETIME")
    add_column(conn, "draft", "parent_draft_id", "INTEGER")
    add_column(conn, "draft", "revision_id", "VARCHAR")
    if has_table(conn, "draft"):
        conn.execute(
            text(
                'UPDATE "draft" SET revision_id = lower(hex(randomblob(16))) '
                "WHERE revision_id IS NULL"
            )
        )
    create_index(conn, "ix_draft_revision_id", "draft", "revision_id", unique=True)
    create_index(conn, "ix_draft_run_id", "draft", "run_id")
    add_column(conn, "feedback", "draft_id", "INTEGER")
    add_column(conn, "feedback", "interview_session_id", "INTEGER")
    create_index(conn, "ix_feedback_draft_id", "feedback", "draft_id")


def _m11_usage_run_link(conn: Connection) -> None:
    """Usage rows remember the run they belong to and the prompts it rendered, so the cost
    and latency of a run can be joined to the draft it saved (same `run_id`).

    Existing rows keep NULL = unknown: which prompts an old action used can't be known.
    """
    add_column(conn, "usagelog", "run_id", "VARCHAR")
    add_column(conn, "usagelog", "prompt_release", "VARCHAR")
    add_column(conn, "usagelog", "prompt_versions_json", "VARCHAR")
    create_index(conn, "ix_usagelog_run_id", "usagelog", "run_id")


def _m20_usage_call_metrics(conn: Connection) -> None:
    """Usage rows also record how the model calls went: requests, retries, answers that
    failed validation, repair requests, fact-check requests, refusals and latency, plus the
    model's maker and the workflow whose budget they ran under.

    Rows saved before keep 0 / "" in the new columns, which reads as "not recorded".
    """
    for column in (
        "calls",
        "retries",
        "validation_failures",
        "repair_attempts",
        "judge_calls",
        "refusals",
        "latency_ms",
    ):
        add_column(conn, "usagelog", column, "INTEGER NOT NULL DEFAULT 0")
    add_column(conn, "usagelog", "provider", "VARCHAR NOT NULL DEFAULT ''")
    add_column(conn, "usagelog", "workflow", "VARCHAR NOT NULL DEFAULT ''")


def _m03_company_domain(conn: Connection) -> None:
    """`company_domain` and `company_domain_source` on cards and job-search listings, and
    the domain of every row saved before, found by the same rules as new rows
    (app/companies/domain.py): the posting or apply link, a Greenhouse link on the employer's
    own site, the sender domain of the card's Gmail messages; otherwise empty (initials).
    A domain already set (by the user, or by an earlier run) is kept.
    """
    from app.companies import domain as D

    for table in ("job", "discovery_listing"):
        add_column(conn, table, "company_domain", "VARCHAR")
        add_column(conn, table, "company_domain_source", "VARCHAR")

    listings: dict[int, tuple[int, str, str | None, str | None]] = {}
    if has_table(conn, "discovery_listing"):
        for row in conn.execute(
            text(
                "SELECT id, user_id, provider, canonical_url, apply_url, company_domain_source "
                "FROM discovery_listing"
            )
        ).all():
            listings[row[0]] = (row[1], row[2], row[3], row[4])
            if row[5] is not None:
                continue
            posting, greenhouse = D.listing_sources(row[2], row[3], row[4])
            choice = D.resolve(posting_urls=posting, greenhouse_url=greenhouse)
            if choice.domain:
                conn.execute(
                    text(
                        "UPDATE discovery_listing SET company_domain = :domain, "
                        "company_domain_source = :source WHERE id = :id"
                    ),
                    {"domain": choice.domain, "source": choice.source, "id": row[0]},
                )

    senders: dict[tuple[int, int], list[str]] = {}  # (job id, its owner) → sender domains
    if has_table(conn, "gmail_evidence") and has_column(conn, "gmail_evidence", "job_id"):
        for job_id, user_id, sender in conn.execute(
            text(
                "SELECT job_id, user_id, sender_domain FROM gmail_evidence "
                "WHERE job_id IS NOT NULL AND sender_domain != ''"
            )
        ).all():
            senders.setdefault((job_id, user_id), []).append(sender)

    if not has_table(conn, "job"):
        return
    has_listing_id = has_column(conn, "job", "listing_id")
    columns = "id, user_id, url, " + ("listing_id" if has_listing_id else "NULL")
    for job_id, user_id, url, listing_id in conn.execute(
        text(f"SELECT {columns} FROM job WHERE company_domain_source IS NULL")
    ).all():
        posting: list[str | None] = [url]
        greenhouse = None
        listing = listings.get(listing_id) if listing_id is not None else None
        if listing is not None and listing[0] == user_id:  # another user's listing: never
            listing_posting, greenhouse = D.listing_sources(listing[1], listing[2], listing[3])
            posting = [link for link in posting if link != greenhouse] + listing_posting
        own = senders.get((job_id, user_id), [])  # another user's messages: never
        choice = D.resolve(posting_urls=posting, greenhouse_url=greenhouse, sender_domains=own)
        if choice.domain:
            conn.execute(
                text(
                    "UPDATE job SET company_domain = :domain, company_domain_source = :source "
                    "WHERE id = :id"
                ),
                {"domain": choice.domain, "source": choice.source, "id": job_id},
            )


def _m50_saved_search_name_pin(conn: Connection) -> None:
    """`name` and `pinned` on job searches (Find jobs → Saved searches). Existing searches
    keep their criteria and results, get no name and are not pinned."""
    if not has_table(conn, "discovery_search"):
        return
    add_column(conn, "discovery_search", "name", "VARCHAR")
    add_column(conn, "discovery_search", "pinned", "BOOLEAN NOT NULL DEFAULT 0")


def _m51_alert_import_listings(conn: Connection) -> None:
    """`listing_ids_json` on imported job-alert emails: the listings each one created or
    updated, so the Inbox opens exactly them in Find jobs. Earlier imports get "[]" (the Inbox
    then opens that portal's imported alerts instead)."""
    if not has_table(conn, "discovery_alert_import"):
        return
    add_column(conn, "discovery_alert_import", "listing_ids_json", "VARCHAR NOT NULL DEFAULT '[]'")


def _m60_gmail_interview_proposal(conn: Connection) -> None:
    """The proposed interview time on Gmail evidence (the moment, its zone and whether the
    user confirmed it). Existing evidence has no proposal; nothing is re-read from the mail."""
    if not has_table(conn, "gmail_evidence"):
        return
    add_column(conn, "gmail_evidence", "interview_at", "DATETIME")
    add_column(conn, "gmail_evidence", "interview_tz", "VARCHAR")
    add_column(conn, "gmail_evidence", "interview_state", "VARCHAR")


def _m70_notifications_seen_at(conn: Connection) -> None:
    """`notifications_seen_at` on accounts: when the user last opened the header bell.
    Existing accounts get NULL (never opened: their current notifications count as unread)."""
    if not has_table(conn, "user"):
        return
    add_column(conn, "user", "notifications_seen_at", "DATETIME")


def _m52_daily_searches(conn: Connection) -> None:
    """Daily saved-search runs (P9): the schedule, lease and run log on searches, a monthly
    call counter on sources (Adzuna), stated salary and detail time on listings. Existing
    searches don't run daily; existing listings have no salary; nothing is fetched again."""
    if has_table(conn, "discovery_search"):
        for column, ddl in (
            ("daily_enabled", "BOOLEAN NOT NULL DEFAULT 0"),
            ("daily_time", "VARCHAR NOT NULL DEFAULT '07:00'"),
            ("next_run_at", "DATETIME"),
            ("last_scheduled_on", "VARCHAR"),
            ("last_new_count", "INTEGER NOT NULL DEFAULT 0"),
            ("run_log_json", "VARCHAR NOT NULL DEFAULT '[]'"),
            ("last_viewed_at", "DATETIME"),
            ("lease_owner", "VARCHAR"),
            ("lease_until", "DATETIME"),
        ):
            add_column(conn, "discovery_search", column, ddl)
    add_column(conn, "discovery_source", "calls_month", "VARCHAR")
    add_column(conn, "discovery_source", "calls_used", "INTEGER NOT NULL DEFAULT 0")
    for column, ddl in (
        ("salary_min", "FLOAT"),
        ("salary_max", "FLOAT"),
        ("salary_currency", "VARCHAR"),
        ("salary_period", "VARCHAR"),
        ("detail_fetched_at", "DATETIME"),
    ):
        add_column(conn, "discovery_listing", column, ddl)


def _m71_user_timezone(conn: Connection) -> None:
    """`timezone` on accounts (daily saved-search runs use the user's local time). Existing
    accounts get NULL: the browser's zone is stored on the next sign-in, else Europe/Berlin."""
    add_column(conn, "user", "timezone", "VARCHAR")


def _m53_remove_jobsuche_source(conn: Connection) -> None:
    """The Bundesagentur's Jobsuche is no longer a source (its terms of use, §2a(3), forbid
    automated access): each user's switch and last result for it go. Listings found through
    it before stay, with their name and credit; nothing else is touched. The listing column
    `detail_fetched_at` (migration 52) was only for this source and stays, unused."""
    if has_table(conn, "discovery_source"):
        conn.execute(text("DELETE FROM discovery_source WHERE source = 'arbeitsagentur'"))


def _m54_alert_backfill(conn: Connection) -> None:
    """`alert_backfill` on listings: jobs from job-alert emails of the mailbox's first import
    (or older than it) are never "New". Listings imported before this migration are marked
    when their first alert email arrived before the user started the mailbox import; the rest
    stay False. Nothing is deleted or fetched."""
    if not has_table(conn, "discovery_listing"):
        return
    add_column(conn, "discovery_listing", "alert_backfill", "BOOLEAN NOT NULL DEFAULT 0")
    if not has_table(conn, "gmail_account"):
        return
    conn.execute(
        text(
            "UPDATE discovery_listing SET alert_backfill = 1 "
            "WHERE source_kind = 'imported_alert' AND EXISTS ("
            "SELECT 1 FROM gmail_account a WHERE a.user_id = discovery_listing.user_id "
            "AND a.imported_at IS NOT NULL AND discovery_listing.first_seen_at < a.imported_at)"
        )
    )


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: Callable[[Connection], None]


# Version blocks: 1-9 foundation, 10-19 prompts/provenance, 20-29 usage metrics,
# 30-39 AI workflows, 40-49 ATS, 50-59 discovery, 60-69 Gmail, 70-79 API.
MIGRATIONS: list[Migration] = [
    Migration(1, "users_and_ownership", _m01_users_and_ownership),
    Migration(2, "board_links_and_status_source", _m02_board_links_and_status_source),
    Migration(10, "prompt_provenance", _m10_prompt_provenance),
    Migration(11, "usage_run_link", _m11_usage_run_link),
    Migration(20, "usage_call_metrics", _m20_usage_call_metrics),
    # Appended after 20; the runner applies pending migrations in version order.
    Migration(3, "company_domain", _m03_company_domain),
    Migration(50, "saved_search_name_pin", _m50_saved_search_name_pin),
    Migration(51, "alert_import_listings", _m51_alert_import_listings),
    Migration(60, "gmail_interview_proposal", _m60_gmail_interview_proposal),
    Migration(70, "notifications_seen_at", _m70_notifications_seen_at),
    Migration(52, "daily_searches", _m52_daily_searches),
    Migration(71, "user_timezone", _m71_user_timezone),
    Migration(53, "remove_jobsuche_source", _m53_remove_jobsuche_source),
    Migration(54, "alert_backfill", _m54_alert_backfill),
]


# ---------------------------------------------------------------- runner

_STAMP_TABLE = "schema_migrations"


def _ensure_stamp_table(conn: Connection) -> None:
    conn.execute(
        text(
            f"CREATE TABLE IF NOT EXISTS {_STAMP_TABLE} "
            "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
    )


def applied_versions(conn: Connection) -> set[int]:
    if not has_table(conn, _STAMP_TABLE):
        return set()
    return {row[0] for row in conn.execute(text(f"SELECT version FROM {_STAMP_TABLE}"))}


def _stamp(conn: Connection, migration: Migration) -> None:
    conn.execute(
        text(
            f"INSERT OR REPLACE INTO {_STAMP_TABLE} (version, name, applied_at) "
            "VALUES (:version, :name, :at)"
        ),
        {
            "version": migration.version,
            "name": migration.name,
            "at": datetime.now(UTC).isoformat(),
        },
    )


def backup_database(db_path: Path, label: str) -> Path | None:
    """Copy a SQLite file with the online backup API (safe while it is open elsewhere).

    Returns the copy's path, or None if there is nothing to copy.
    """
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = db_path.with_name(f"{db_path.name}.{label}-{stamp}.bak")
    with sqlite3.connect(db_path) as source, sqlite3.connect(target) as copy:
        source.backup(copy)
    return target


def _sorted_migrations() -> list[Migration]:
    ordered = sorted(MIGRATIONS, key=lambda m: m.version)
    versions = [m.version for m in ordered]
    if len(versions) != len(set(versions)):
        raise RuntimeError(f"Duplicate migration versions: {versions}")
    return ordered


def migrate(engine: Engine, backup: bool = True) -> list[int]:
    """Bring the database to the current schema. Returns the versions applied by this call.

    A brand-new database gets all tables from the models directly. An existing one gets the
    new tables, then each pending migration in its own transaction. A database from before
    migrations existed has no stamp table and counts as version 0.
    """
    import_all_models()
    migrations = _sorted_migrations()

    with engine.connect() as conn:
        fresh = not has_table(conn, "job")
        done = applied_versions(conn)
    pending = [m for m in migrations if m.version not in done]

    db_file = engine.url.database
    if backup and not fresh and pending and db_file and db_file != ":memory:":
        copy = backup_database(Path(db_file), f"pre-migration-v{max(done, default=0)}")
        if copy is not None:
            logger.info("Database backed up to %s before migrating", copy.name)

    SQLModel.metadata.create_all(engine)
    applied: list[int] = []
    for migration in pending:
        with engine.begin() as conn:
            _ensure_stamp_table(conn)
            # Migrations are idempotent, so they also run on a fresh database: there they
            # only seed rows (e.g. the local user), because every column already exists.
            migration.apply(conn)
            _stamp(conn, migration)
        applied.append(migration.version)
        if not fresh:
            logger.info("Applied migration %d (%s)", migration.version, migration.name)
    return applied


def schema_version(engine: Engine) -> int:
    """The highest applied migration (0 for a database from before migrations)."""
    with engine.connect() as conn:
        return max(applied_versions(conn), default=0)
