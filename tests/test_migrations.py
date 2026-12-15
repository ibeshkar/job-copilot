# What: tests for the schema migrations (app/db/migrations.py).
# Why: upgrading must keep a populated database from before accounts existed: every row gets
#      the local owner, new columns appear, and running the upgrade twice changes nothing.

import sqlite3

from sqlmodel import Session, create_engine, select

from app.db import migrations
from app.db.models import LOCAL_USER_ID, Document, Draft, Job, User

# The schema the app shipped with before migrations (copied from a real database).
LEGACY_SCHEMA = """
CREATE TABLE job (id INTEGER NOT NULL, title VARCHAR NOT NULL, company VARCHAR NOT NULL,
  url VARCHAR, raw_text VARCHAR NOT NULL, posting_json VARCHAR, status VARCHAR NOT NULL,
  fit_score INTEGER, thread_id VARCHAR, notes VARCHAR NOT NULL, next_action VARCHAR,
  next_action_date DATETIME, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
  PRIMARY KEY (id));
CREATE INDEX ix_job_thread_id ON job (thread_id);
CREATE INDEX ix_job_status ON job (status);
CREATE TABLE document (id INTEGER NOT NULL, filename VARCHAR NOT NULL, doc_type VARCHAR NOT NULL,
  chunk_count INTEGER NOT NULL, uploaded_at DATETIME NOT NULL, PRIMARY KEY (id));
CREATE UNIQUE INDEX ix_document_filename ON document (filename);
CREATE TABLE usagelog (id INTEGER NOT NULL, action VARCHAR NOT NULL, model VARCHAR NOT NULL,
  input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, cost_usd FLOAT NOT NULL,
  created_at DATETIME NOT NULL, PRIMARY KEY (id));
CREATE TABLE draft (id INTEGER NOT NULL, job_id INTEGER NOT NULL, version INTEGER NOT NULL,
  cv_bullets_json VARCHAR NOT NULL, cover_letter VARCHAR NOT NULL, is_user_edited BOOLEAN NOT NULL,
  created_at DATETIME NOT NULL, PRIMARY KEY (id), FOREIGN KEY(job_id) REFERENCES job (id));
CREATE TABLE feedback (id INTEGER NOT NULL, job_id INTEGER, target VARCHAR NOT NULL,
  rating INTEGER NOT NULL, comment VARCHAR NOT NULL, created_at DATETIME NOT NULL,
  PRIMARY KEY (id), FOREIGN KEY(job_id) REFERENCES job (id));
CREATE TABLE interviewsession (id INTEGER NOT NULL, job_id INTEGER NOT NULL,
  qa_json VARCHAR NOT NULL, overall_score FLOAT, created_at DATETIME NOT NULL, PRIMARY KEY (id));
CREATE TABLE salarycache (job_id INTEGER NOT NULL, estimate_json VARCHAR NOT NULL,
  created_at DATETIME NOT NULL, PRIMARY KEY (job_id));
INSERT INTO job VALUES (1, 'AI Engineer', 'Lumen Health', NULL, 'text', NULL, 'applied', 82,
  'job-1', 'my notes', NULL, NULL, '2026-10-30 10:00:00.000000', '2026-10-30 10:00:00.000000');
INSERT INTO job VALUES (2, 'Data Engineer', 'Acme', NULL, 'text', NULL, 'saved', NULL,
  'job-2', '', NULL, NULL, '2026-10-31 10:00:00.000000', '2026-10-31 10:00:00.000000');
INSERT INTO document VALUES (1, 'cv.md', 'cv', 7, '2026-10-29 09:00:00.000000');
INSERT INTO draft VALUES (1, 1, 1, '["Built X"]', 'Dear team', 0, '2026-10-30 11:00:00.000000');
INSERT INTO usagelog VALUES (1, 'draft', 'openai/gpt-4o-mini', 900, 300, 0.001,
  '2026-10-30 11:00:00.000000');
INSERT INTO feedback VALUES (1, 1, 'letter', -1, 'too long', '2026-10-30 12:00:00.000000');
"""


def legacy_database(path) -> None:
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_SCHEMA)


def test_upgrading_a_populated_legacy_database_keeps_every_row(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")

    applied = migrations.migrate(engine)

    assert applied == [m.version for m in sorted(migrations.MIGRATIONS, key=lambda m: m.version)]
    with Session(engine) as session:
        jobs = session.exec(select(Job).order_by(Job.id)).all()
        assert [(j.title, j.status, j.fit_score, j.notes) for j in jobs] == [
            ("AI Engineer", "applied", 82, "my notes"),
            ("Data Engineer", "saved", None, ""),
        ]
        assert {j.user_id for j in jobs} == {LOCAL_USER_ID}
        assert {j.status_source for j in jobs} == {"manual"}
        assert session.exec(select(Document)).one().user_id == LOCAL_USER_ID
        assert session.exec(select(Draft)).one().cover_letter == "Dear team"
        local = session.get(User, LOCAL_USER_ID)
        # Nobody can sign in as the local user until the first registration claims it.
        assert local.namespace == "local" and local.password_hash is None


def test_upgrade_makes_a_backup_copy_first(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)

    migrations.migrate(create_engine(f"sqlite:///{db}"))

    backups = list(tmp_path.glob("app.db.pre-migration-v0-*.bak"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as conn:  # the copy is the database as it was before
        columns = [row[1] for row in conn.execute("PRAGMA table_info(job)")]
        assert "user_id" not in columns
        assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 2


def test_migrating_twice_changes_nothing(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)

    assert migrations.migrate(engine) == []
    assert len(list(tmp_path.glob("*.bak"))) == 1  # no second backup when nothing is pending


def test_file_names_become_unique_per_user_not_globally(tmp_path) -> None:
    db = tmp_path / "app.db"
    legacy_database(db)
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)

    with Session(engine) as session:
        session.add(Document(user_id=2, filename="cv.md", doc_type="cv", chunk_count=1))
        session.commit()  # another user may have their own cv.md
        assert len(session.exec(select(Document)).all()) == 2


def test_a_fresh_database_is_stamped_with_every_migration(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")

    migrations.migrate(engine)

    assert migrations.schema_version(engine) == max(m.version for m in migrations.MIGRATIONS)
    assert list(tmp_path.glob("*.bak")) == []
    with Session(engine) as session:
        assert session.get(User, LOCAL_USER_ID) is not None


def test_migration_versions_are_unique() -> None:
    versions = [m.version for m in migrations.MIGRATIONS]
    assert len(versions) == len(set(versions))


def test_company_domain_upgrade_fills_in_old_jobs_and_listings(tmp_path) -> None:
    """A populated database from before P3 (no domain columns) gets them, and every old card
    and listing gets the domain the rules allow; the others keep initials (empty)."""
    from datetime import UTC, datetime

    from app.discovery.models import JobListing
    from app.gmail.models import GmailEvidence

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    when = datetime(2026, 12, 1, tzinfo=UTC)
    with Session(engine) as session:
        for user in (2, 3):
            session.add(User(id=user, email=f"u{user}@example.com", namespace=f"u{user}"))
        own_site = JobListing(
            user_id=2,
            provider="greenhouse",
            provider_job_id="tw:1",
            source_kind="live_search",
            title="Android",
            canonical_url="https://careers.tidewater-labs.com/jobs?gh_jid=1",
        )
        bobs = JobListing(
            user_id=3,
            provider="arbeitnow",
            provider_job_id="a:1",
            source_kind="live_search",
            title="Android",
            canonical_url="https://jobs.bobs-employer.de/1",
        )
        session.add_all([own_site, bobs])
        session.flush()
        jobs = [
            Job(
                user_id=2, title="Android", company="Wellenreiter", url="https://wellenreiter.de/1"
            ),
            Job(
                user_id=2,
                title="Android",
                company="Tidewater",
                listing_id=own_site.id,
                url="https://careers.tidewater-labs.com/jobs?gh_jid=1",
            ),
            Job(user_id=2, title="Android", company="Nordlicht"),
            Job(
                user_id=2,
                title="Android",
                company="Kontor",
                url="https://kontor.myworkdayjobs.com/1",
            ),
            Job(user_id=2, title="Android", company="Bobs", listing_id=bobs.id),
            Job(user_id=2, title="Android", company="Plain"),
        ]
        session.add_all(jobs)
        session.flush()
        for job, sender, user in (
            (jobs[2], "nordlicht-mobility.com", 2),
            (jobs[5], "greenhouse-mail.io", 2),
            (jobs[4], "bobs-employer.de", 3),  # another user's message on this id: never
        ):
            session.add(
                GmailEvidence(
                    user_id=user,
                    account_id=1,
                    message_id=f"m{job.id}-{user}",
                    thread_id="t",
                    internal_date=when,
                    direction="received",
                    sender_domain=sender,
                    kind="interview_invitation",
                    job_id=job.id,
                )
            )
        session.commit()
        ids = [job.id for job in jobs]
    # Back to the schema before P3: no domain columns, migration 3 not applied.
    with sqlite3.connect(db) as conn:
        for table in ("job", "discovery_listing"):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN company_domain")
            conn.execute(f"ALTER TABLE {table} DROP COLUMN company_domain_source")
        conn.execute("DELETE FROM schema_migrations WHERE version = 3")

    assert migrations.migrate(engine) == [3]

    with Session(engine) as session:
        got = [
            (job.company_domain, job.company_domain_source)
            for job in (session.get(Job, job_id) for job_id in ids)
        ]
        listings = session.exec(select(JobListing).order_by(JobListing.id)).all()
    assert got == [
        ("wellenreiter.de", "posting"),
        ("tidewater-labs.com", "greenhouse"),
        ("nordlicht-mobility.com", "gmail"),
        (None, None),  # Workday link: initials
        (None, None),  # another user's listing and message: never read
        (None, None),  # an ATS sender only: initials
    ]
    assert [(row.company_domain, row.company_domain_source) for row in listings] == [
        ("tidewater-labs.com", "greenhouse"),
        ("bobs-employer.de", "posting"),
    ]
    assert migrations.migrate(engine) == []  # idempotent: nothing pending afterwards


def test_saved_search_upgrade_keeps_every_search_unnamed_and_unpinned(tmp_path) -> None:
    """A populated database from before P4 (no `name`/`pinned` on searches) gets both
    columns; every search keeps its criteria, results and run count, unnamed and unpinned."""
    from app.discovery.models import SearchRecord

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    with Session(engine) as session:
        for user, key in ((2, "a"), (3, "b")):
            session.add(User(id=user, email=f"u{user}@example.com", namespace=f"u{user}"))
            session.add(
                SearchRecord(
                    user_id=user,
                    criteria_hash=key,
                    criteria_json='{"role": "Android"}',
                    result_json='{"items": [{"id": 1}]}',
                    total=1,
                    run_count=3,
                )
            )
        session.commit()
    # Back to the schema before P4: no name or pinned column, migration 50 not applied.
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE discovery_search DROP COLUMN name")
        conn.execute("ALTER TABLE discovery_search DROP COLUMN pinned")
        conn.execute("DELETE FROM schema_migrations WHERE version = 50")

    assert migrations.migrate(engine) == [50]

    with Session(engine) as session:
        rows = session.exec(select(SearchRecord).order_by(SearchRecord.user_id)).all()
    assert [
        (r.user_id, r.criteria_json, r.result_json, r.total, r.run_count, r.name, r.pinned)
        for r in rows
    ] == [
        (2, '{"role": "Android"}', '{"items": [{"id": 1}]}', 1, 3, None, False),
        (3, '{"role": "Android"}', '{"items": [{"id": 1}]}', 1, 3, None, False),
    ]
    assert migrations.migrate(engine) == []


def test_inbox_upgrade_keeps_alert_imports_and_mail_evidence(tmp_path) -> None:
    """A populated database from before P5 gets `listing_ids_json` on alert imports (empty:
    the old imports did not keep their listings) and the interview-proposal columns on Gmail
    evidence (no proposal: nothing is re-read from mail). Every row stays as it was."""
    from datetime import UTC, datetime

    from app.discovery.models import AlertImport
    from app.gmail.models import GmailAccount, GmailEvidence

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    when = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    with Session(engine) as session:
        session.add(User(id=2, email="u2@example.com", namespace="u2"))
        session.add(GmailAccount(id=1, user_id=2, email="u2@example.com", window_after=when.date()))
        session.add(
            AlertImport(
                user_id=2, portal="linkedin", message_id="a1", data_origin="live", created=3
            )
        )
        session.add(
            GmailEvidence(
                user_id=2,
                account_id=1,
                message_id="m1",
                thread_id="t1",
                internal_date=when,
                direction="received",
                sender_domain="acme.example",
                subject="Interview invitation",
                kind="interview_invitation",
                confidence=0.9,
                outcome="moved",
            )
        )
        session.commit()
    # Back to the schema before P5: migrations 51 and 60 not applied.
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE discovery_alert_import DROP COLUMN listing_ids_json")
        for column in ("interview_at", "interview_tz", "interview_state"):
            conn.execute(f"ALTER TABLE gmail_evidence DROP COLUMN {column}")
        conn.execute("DELETE FROM schema_migrations WHERE version IN (51, 60)")

    assert migrations.migrate(engine) == [51, 60]

    with Session(engine) as session:
        alert = session.exec(select(AlertImport)).one()
        row = session.exec(select(GmailEvidence)).one()
    assert (alert.portal, alert.created, alert.listing_ids_json) == ("linkedin", 3, "[]")
    assert (row.message_id, row.subject, row.outcome) == ("m1", "Interview invitation", "moved")
    assert (row.interview_at, row.interview_tz, row.interview_state) == (None, None, None)
    assert migrations.migrate(engine) == []


def test_chat_feedback_table_is_added_to_an_existing_database(tmp_path) -> None:
    """A database from before P5b has no `chat_feedback` table. It is a new table, so no
    numbered migration: `migrate` creates it and keeps the chats as they were."""
    from app.db.models import ChatFeedback, ChatThread

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    with Session(engine) as session:
        session.add(User(id=2, email="u2@example.com", namespace="u2"))
        session.add(ChatThread(id="chat-0123456789ab", user_id=2, title="Salary"))
        session.commit()
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TABLE chat_feedback")

    assert migrations.migrate(engine) == []

    with Session(engine) as session:
        assert session.exec(select(ChatThread)).one().title == "Salary"
        session.add(
            ChatFeedback(user_id=2, thread_id="chat-0123456789ab", message_id="m1", rating="up")
        )
        session.commit()
        assert session.exec(select(ChatFeedback)).one().rating == "up"


def test_notifications_marker_is_added_to_existing_accounts(tmp_path) -> None:
    """A populated database from before P7 (no `notifications_seen_at` on accounts) gets the
    column; every account keeps its email, namespace and password, with no marker (never
    opened the bell)."""
    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    with Session(engine) as session:
        for user in (2, 3):
            session.add(
                User(
                    id=user,
                    email=f"u{user}@example.com",
                    namespace=f"u{user}",
                    password_hash=f"hash-{user}",
                )
            )
        session.commit()
    # Back to the schema before P7.
    with sqlite3.connect(db) as conn:
        conn.execute('ALTER TABLE "user" DROP COLUMN notifications_seen_at')
        conn.execute("DELETE FROM schema_migrations WHERE version = 70")

    assert migrations.migrate(engine) == [70]

    with Session(engine) as session:
        rows = session.exec(select(User).where(User.id.in_([2, 3])).order_by(User.id)).all()
    assert [
        (u.id, u.email, u.namespace, u.password_hash, u.notifications_seen_at) for u in rows
    ] == [
        (2, "u2@example.com", "u2", "hash-2", None),
        (3, "u3@example.com", "u3", "hash-3", None),
    ]
    assert migrations.migrate(engine) == []


def test_daily_search_upgrade_keeps_searches_sources_listings_and_accounts(tmp_path) -> None:
    """A populated database from before P9 gets the daily-run columns on searches, the call
    counter on sources, stated salary on listings and a timezone on accounts. Nothing runs
    daily, nothing has a salary, no account has a timezone, and every row keeps its data."""
    from datetime import UTC, datetime

    from app.discovery.models import JobListing, SearchRecord, SourceState

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    when = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    with Session(engine) as session:
        session.add(User(id=2, email="u2@example.com", namespace="u2", display_name="Uli"))
        session.add(
            SearchRecord(
                user_id=2,
                criteria_hash="a",
                criteria_json='{"role": "Android"}',
                result_json='{"items": [{"id": 1}]}',
                total=1,
                run_count=4,
                name="Android",
                pinned=True,
                last_run_at=when,
            )
        )
        session.add(SourceState(user_id=2, source="arbeitnow", enabled=False, last_count=7))
        session.add(
            JobListing(
                user_id=2,
                provider="arbeitnow",
                provider_job_id="j1",
                source_kind="live_search",
                title="Android Engineer",
                description="Kotlin.",
                first_seen_at=when,
            )
        )
        session.commit()
    added = {
        "discovery_search": (
            "daily_enabled", "daily_time", "next_run_at", "last_scheduled_on", "last_new_count",
            "run_log_json", "last_viewed_at", "lease_owner", "lease_until",
        ),
        "discovery_source": ("calls_month", "calls_used"),
        "discovery_listing": (
            "salary_min", "salary_max", "salary_currency", "salary_period", "detail_fetched_at",
        ),
        "user": ("timezone",),
    }  # fmt: skip
    # Back to the schema before P9: none of these columns, migrations 52 and 71 not applied.
    with sqlite3.connect(db) as conn:
        for table, columns in added.items():
            for column in columns:
                conn.execute(f'ALTER TABLE "{table}" DROP COLUMN {column}')
        conn.execute("DELETE FROM schema_migrations WHERE version IN (52, 71)")

    assert migrations.migrate(engine) == [52, 71]

    with Session(engine) as session:
        search = session.exec(select(SearchRecord)).one()
        source = session.exec(select(SourceState)).one()
        listing = session.exec(select(JobListing)).one()
        user = session.get(User, 2)
    assert (search.criteria_json, search.total, search.run_count, search.name, search.pinned) == (
        '{"role": "Android"}',
        1,
        4,
        "Android",
        True,
    )
    assert (search.daily_enabled, search.daily_time, search.next_run_at) == (False, "07:00", None)
    assert (search.last_new_count, search.run_log_json, search.lease_owner) == (0, "[]", None)
    assert (source.enabled, source.last_count, source.calls_used, source.calls_month) == (
        False,
        7,
        0,
        None,
    )
    assert (listing.title, listing.description, listing.salary_min, listing.salary_max) == (
        "Android Engineer",
        "Kotlin.",
        None,
        None,
    )
    # No longer a model field since the Jobsuche source was removed (migration 53); the column
    # migration 52 adds is still there and empty.
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT detail_fetched_at FROM discovery_listing").fetchall() == [
            (None,)
        ]
    assert (user.email, user.display_name, user.timezone) == ("u2@example.com", "Uli", None)
    assert migrations.migrate(engine) == []


def test_jobsuche_removal_drops_only_its_switch(tmp_path) -> None:
    """Migration 53: every user's Bundesagentur (Jobsuche) switch and last result go. Other
    sources' settings, and listings found through the Jobsuche before (one on the board), stay
    as they were."""
    from datetime import UTC, datetime

    from app.discovery.models import JobListing, SourceState

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    when = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    with Session(engine) as session:
        for user_id in (2, 3):
            session.add(User(id=user_id, email=f"u{user_id}@example.com", namespace=f"u{user_id}"))
            session.add(
                SourceState(user_id=user_id, source="arbeitsagentur", enabled=True, last_count=12)
            )
        session.add(SourceState(user_id=2, source="arbeitnow", enabled=False, last_count=7))
        session.add(SourceState(user_id=2, source="greenhouse", scope="nordlicht", label="N"))
        session.add(SourceState(user_id=3, source="adzuna", enabled=False))
        session.add(
            JobListing(
                user_id=2,
                provider="arbeitsagentur",
                provider_job_id="10001-1002716922-S",
                source_kind="live_search",
                title="Android-Entwickler",
                description="Kotlin.",
                first_seen_at=when,
                saved_job_id=41,
            )
        )
        session.commit()
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version = 53")

    assert migrations.migrate(engine) == [53]

    with Session(engine) as session:
        sources = session.exec(select(SourceState).order_by(SourceState.id)).all()
        listing = session.exec(select(JobListing)).one()
    assert [(s.user_id, s.source, s.scope, s.enabled, s.last_count) for s in sources] == [
        (2, "arbeitnow", "", False, 7),
        (2, "greenhouse", "nordlicht", True, None),
        (3, "adzuna", "", False, None),
    ]
    assert (listing.provider, listing.title, listing.description, listing.saved_job_id) == (
        "arbeitsagentur",
        "Android-Entwickler",
        "Kotlin.",
        41,
    )
    assert migrations.migrate(engine) == []


def test_alert_backfill_marks_alert_jobs_older_than_the_mailbox_import(tmp_path) -> None:
    """Migration 54: a listing from a job-alert email that arrived before the user started the
    mailbox import is backlog (never "New"); a later alert's listing, a live result, and a
    user without a mailbox import are not marked. Every row keeps its data."""
    from datetime import UTC, date, datetime

    from app.discovery.models import JobListing
    from app.gmail.models import GmailAccount

    db = tmp_path / "app.db"
    engine = create_engine(f"sqlite:///{db}")
    migrations.migrate(engine)
    imported = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
    window = date(2026, 9, 1)
    before, after = (
        datetime(2026, 11, 20, 7, 0, tzinfo=UTC),
        datetime(2026, 12, 12, 7, 0, tzinfo=UTC),
    )
    with Session(engine) as session:
        for user_id in (2, 3):
            session.add(User(id=user_id, email=f"u{user_id}@example.com", namespace=f"u{user_id}"))
        session.add(
            GmailAccount(
                user_id=2, email="u2@example.com", window_after=window, imported_at=imported
            )
        )
        session.add(
            GmailAccount(user_id=3, email="u3@example.com", window_after=window)
        )  # connected, never imported
        for user_id, provider, kind, seen in (
            (2, "linkedin", "imported_alert", before),  # backlog
            (2, "stepstone", "imported_alert", after),  # a later alert
            (2, "arbeitnow", "live_search", before),  # not an alert
            (3, "linkedin", "imported_alert", before),  # no import started
        ):
            session.add(
                JobListing(
                    user_id=user_id,
                    provider=provider,
                    provider_job_id=f"{provider}-{user_id}",
                    source_kind=kind,
                    title="Data Engineer",
                    first_seen_at=seen,
                )
            )
        session.commit()
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE discovery_listing DROP COLUMN alert_backfill")
        conn.execute("DELETE FROM schema_migrations WHERE version = 54")

    assert migrations.migrate(engine) == [54]

    with Session(engine) as session:
        rows = session.exec(select(JobListing).order_by(JobListing.id)).all()
    assert [(r.user_id, r.provider, r.title, r.alert_backfill) for r in rows] == [
        (2, "linkedin", "Data Engineer", True),
        (2, "stepstone", "Data Engineer", False),
        (2, "arbeitnow", "Data Engineer", False),
        (3, "linkedin", "Data Engineer", False),
    ]
    assert migrations.migrate(engine) == []
