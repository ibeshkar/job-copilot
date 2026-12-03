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
