# What: admin commands for a self-hosted install.
# Run: uv run python -m app.cli create-user EMAIL   (asks for the password)
#      uv run python -m app.cli set-password EMAIL
#      uv run python -m app.cli migrate
# Why: registration is closed after the first account unless ALLOW_REGISTRATION=true, so the
#      administrator needs a way to add accounts and reset passwords from the server.

import argparse
import getpass
import sys

from app.api import security
from app.db import repo
from app.db.migrations import schema_version
from app.utils.errors import AppError


def _password() -> str:
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("The passwords don't match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("create-user", "set-password"):
        sub = commands.add_parser(name)
        sub.add_argument("email")
        sub.add_argument(
            "--password-stdin", action="store_true", help="read the password from stdin"
        )
    commands.add_parser("migrate")
    args = parser.parse_args(argv)

    repo.init_db()
    if args.command == "migrate":
        print(f"Database is at schema version {schema_version(repo.get_engine())}.")
        return 0
    password = sys.stdin.readline().rstrip("\n") if args.password_stdin else _password()
    try:
        if args.command == "create-user":
            user = security.create_user(args.email, password, force=True)
            print(f"Created account {user.email} (id {user.id}).")
        else:
            security.set_password(args.email, password)
            print("Password changed; the account was signed out everywhere.")
    except AppError as exc:
        print(exc.user_message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
