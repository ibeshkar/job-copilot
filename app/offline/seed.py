# What: loads the synthetic demo data for one account in offline mode: the demo profile and
#       documents (the persona in data/samples/persona/) and three saved job cards made
#       from the synthetic postings in data/fixtures/offline/postings/.
# Run: RUNTIME_DIR=<folder> JOBCOPILOT_OFFLINE=true \
#        uv run python -m app.offline.seed --email demo@example.com --password-stdin
# Why: the offline demo and the browser acceptance test need a signed-in user with a CV and
#      something to analyse, without typing it in. It refuses to run outside offline mode,
#      so demo data can never be mixed into an installation that talks to real providers,
#      and it only writes where the app itself writes: under the configured RUNTIME_DIR.
#      Running it again changes nothing that is already there.
# Used by: docs/OFFLINE.md, tests/test_offline_web.py.

import argparse
import getpass
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlmodel import select

from app.config import Settings, get_settings
from app.db import repo
from app.db.models import User
from app.identity import UserContext, use_user
from app.offline import web
from app.offline.embeddings import DIMENSIONS
from app.offline.errors import OfflineSeedRefusedError
from app.utils.errors import AppError

OTHER_INDEX_MESSAGE = (
    "This data folder has documents that were indexed with another embedding model. "
    "Use a fresh RUNTIME_DIR for offline mode."
)
OUTSIDE_RUNTIME_MESSAGE = "A storage path is configured outside RUNTIME_DIR; nothing was written."


@dataclass
class SeedReport:
    """What one seeding run did."""

    email: str
    user_created: bool
    documents: dict[str, int] = field(default_factory=dict)  # file name → chunks added
    jobs_created: list[int] = field(default_factory=list)  # ids of the new cards
    jobs_existing: int = 0  # demo cards that were already there


def check_allowed(settings: Settings) -> None:
    """Refuse unless offline mode is on and every storage path lies under RUNTIME_DIR.

    Raises:
        OfflineSeedRefusedError: not offline, or a path points outside the runtime folder.
    """
    if not settings.offline_mode:
        raise OfflineSeedRefusedError("demo seeding needs offline mode")
    root = settings.runtime_dir.resolve()
    for path in (settings.app_db_path, settings.chroma_dir):
        if not Path(path).resolve().is_relative_to(root):
            raise OfflineSeedRefusedError(
                "a storage path is outside RUNTIME_DIR", user_message=OUTSIDE_RUNTIME_MESSAGE
            )


def _account(email: str, password: str | None) -> tuple[User, bool]:
    """The account with this email, created if it doesn't exist yet → (user, created)."""
    from app.api import security  # imported here: the API package is not needed to import us

    clean = email.strip().lower()
    with repo.session_scope() as session:
        user = session.exec(select(User).where(User.email == clean)).first()
    if user is not None:
        return user, False
    if password is None:
        raise OfflineSeedRefusedError(
            "no password for the new account",
            user_message="This account doesn't exist yet: give a password to create it.",
        )
    return security.create_user(email, password, "Alex Novak (demo)", force=True), True


def _check_index() -> None:
    """Refuse a knowledge base that another embedding model filled: its vectors have a
    different length, so a search with the offline embeddings could only fail."""
    from app.rag.ingest import get_vectorstore

    stored = get_vectorstore()._collection.peek(limit=1).get("embeddings")
    if stored is not None and len(stored) and len(stored[0]) != DIMENSIONS:
        raise OfflineSeedRefusedError(
            "knowledge base has another dimension", user_message=OTHER_INDEX_MESSAGE
        )


def _save_demo_jobs(report: SeedReport) -> None:
    """One saved card per demo posting, with its text, so the analysis needs no download."""
    with repo.session_scope() as session:
        known = {job.url for job in repo.list_jobs(session)}
        for posting in web.demo_postings():
            if posting["url"] in known:
                report.jobs_existing += 1
                continue
            job = repo.create_job(
                session,
                title=posting["title"],
                company=posting["company"],
                url=posting["url"],
                raw_text=web.posting_text(posting),
            )
            report.jobs_created.append(job.id)


def seed(email: str, password: str | None = None, *, with_jobs: bool = True) -> SeedReport:
    """Load the demo data for the account `email` (created with `password` if missing).

    Raises:
        OfflineSeedRefusedError: offline mode is off, a storage path lies outside
            RUNTIME_DIR, the account is missing and no password was given, or the user's
            knowledge base was indexed with another embedding model.
        InvalidInputError: the email or the password of a new account is not acceptable.
    """
    from app.services import onboarding

    check_allowed(get_settings())
    repo.init_db()
    user, created = _account(email, password)
    report = SeedReport(email=user.email, user_created=created)
    with use_user(UserContext(id=user.id, namespace=user.namespace)):
        _check_index()
        ingest = onboarding.use_demo_persona()
        report.documents = dict(ingest.added)
        if with_jobs:
            _save_demo_jobs(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.offline.seed")
    parser.add_argument("--email", required=True, help="the account to fill (created if missing)")
    parser.add_argument(
        "--password-stdin", action="store_true", help="read a new account's password from stdin"
    )
    parser.add_argument("--no-jobs", action="store_true", help="don't add the demo job cards")
    args = parser.parse_args(argv)
    try:
        check_allowed(get_settings())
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
        report = seed(args.email, password, with_jobs=not args.no_jobs)
    except AppError as exc:
        print(exc.user_message, file=sys.stderr)
        return 1
    account = "created" if report.user_created else "already existed"
    print(f"Account {report.email}: {account}.")
    print(f"Documents added: {len(report.documents)} ({sum(report.documents.values())} chunks).")
    print(f"Job cards added: {len(report.jobs_created)} (already there: {report.jobs_existing}).")
    print("All of this is synthetic demo data (offline mode).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
