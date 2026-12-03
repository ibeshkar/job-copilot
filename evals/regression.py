# What: the operator's command line for regression cases made from user feedback: list the
#       candidates waiting for review, show one, make a candidate from a rating, and promote
#       or reject it.
# Run: uv run python -m evals.regression list [--all]
#      uv run python -m evals.regression show ID
#      uv run python -m evals.regression candidate --feedback-id N --user EMAIL
#      uv run python -m evals.regression promote ID --reviewer NAME [--flag "sentence"]… [--note …]
#      uv run python -m evals.regression reject ID --reviewer NAME [--note …]
# Why: nothing derived from a user's feedback enters the shared evaluation data without a
#      person reading it first. `promote` is that step, and this command is the only caller
#      (app/services/regression_cases.py). Candidates live in the runtime folder
#      (`RUNTIME_DIR`, gitignored); a promoted case goes to data/fixtures/evals/regression/.
# Used by: operators on the server; tests/test_regression_cases.py.

import argparse
import json
import sys

from sqlmodel import select

from app.db import repo
from app.db.models import User
from app.identity import UserContext, use_user
from app.services import regression_cases as cases
from app.utils.errors import AppError, ReviewRequiredError


def _user(email: str) -> UserContext | None:
    """The account with this e-mail address, or None."""
    with repo.session_scope() as session:
        row = session.exec(select(User).where(User.email == email.strip().lower())).first()
        return UserContext(id=row.id, namespace=row.namespace) if row else None


def _line(candidate: cases.Candidate) -> str:
    replaced = ", ".join(f"{k.lower()} {v}" for k, v in candidate.placeholders.items() if v)
    return (
        f"{candidate.id}  {candidate.review.status:<8}  {candidate.target:<7}  "
        f"{candidate.source.month}  claims {len(candidate.claims)}  "
        f"replaced: {replaced or 'nothing'}"
    )


def _show(candidate: cases.Candidate) -> str:
    """The case as it would be shared (no source key, no hashes)."""
    return json.dumps(candidate.as_case().as_json(), indent=2, ensure_ascii=False)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.regression",
        description="Review anonymised regression cases made from user feedback.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="candidates waiting for review")
    listing.add_argument("--all", action="store_true", help="also promoted and rejected ones")
    commands.add_parser("show", help="print one candidate").add_argument("id")
    candidate = commands.add_parser("candidate", help="make a candidate from one rating")
    candidate.add_argument("--feedback-id", type=int, required=True)
    candidate.add_argument("--user", required=True, help="the e-mail address of the account")
    promote = commands.add_parser("promote", help="share a reviewed case as evaluation data")
    promote.add_argument("id")
    promote.add_argument("--reviewer", required=True, help="who read the case")
    promote.add_argument(
        "--flag",
        action="append",
        default=[],
        help="a draft sentence a check must flag, copied from `show` (repeatable)",
    )
    promote.add_argument("--note", default="")
    reject = commands.add_parser("reject", help="close a candidate without sharing it")
    reject.add_argument("id")
    reject.add_argument("--reviewer", required=True)
    reject.add_argument("--note", default="")
    return parser


def _run(args: argparse.Namespace) -> int:
    if args.command == "list":
        found = cases.list_candidates(None if args.all else "pending")
        for candidate in found:
            print(_line(candidate))
        if not found:
            print("No candidates." if args.all else "No candidates waiting for review.")
        return 0
    if args.command == "show":
        print(_show(cases.get_candidate(args.id)))
        return 0
    if args.command == "candidate":
        user = _user(args.user)
        if user is None:
            print("No account with this e-mail address.", file=sys.stderr)
            return 1
        with use_user(user):
            candidate = cases.create_candidate(args.feedback_id)
        print(_line(candidate))
        print(f"Read it with: python -m evals.regression show {candidate.id}")
        return 0
    if args.command == "promote":
        path = cases.promote(
            args.id, reviewer=args.reviewer, flagged_sentences=args.flag, note=args.note
        )
        print(f"Promoted to {path}")
        return 0
    cases.reject(args.id, args.reviewer, args.note)
    print(f"Rejected {args.id}; nothing was shared.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    repo.init_db()
    try:
        return _run(args)
    except ReviewRequiredError as exc:
        print(exc.user_message, file=sys.stderr)
        for field, kinds in sorted(exc.problems.items()):
            print(f"  {field}: {', '.join(kinds)}", file=sys.stderr)
        return 1
    except AppError as exc:
        print(exc.user_message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
