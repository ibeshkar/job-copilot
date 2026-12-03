# What: a small live check of the two job sources that need no credentials: Arbeitnow's
#       job-board API and one company's public Greenhouse board.
# Why: tests never touch the network, so this script is how the adapters are verified against
#      real answers. It calls only the adapters' fixed endpoints, a handful of times, sends no
#      keywords and stores nothing (no database, own empty caches).
# Run: RUNTIME_DIR=$(mktemp -d) uv run python -m app.discovery.verify_live --board gitlab
# Used by: developers, docs/DISCOVERY.md ("Live verification").

import argparse
import sys
import time
from collections import Counter
from datetime import UTC, datetime

import httpx

from app.discovery import matching
from app.discovery.adapters import arbeitnow, greenhouse
from app.discovery.adapters.base import USER_AGENT, FetchResult
from app.utils.deadline import Deadline

FIELDS = ("company", "location", "posted_at", "language", "seniority", "canonical_url")


class Recorder:
    """An HTTP client factory that notes every request the adapter makes."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def _note(self, response: httpx.Response) -> None:
        limits = {
            name: value
            for name, value in response.headers.items()
            if name.lower().startswith(("x-ratelimit", "retry-after"))
        }
        url = response.request.url
        self.calls.append(f"GET {url} -> HTTP {response.status_code} {limits or ''}".rstrip())

    def __call__(self) -> httpx.Client:
        return httpx.Client(
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
            event_hooks={"response": [self._note]},
        )


def _report(title: str, result: FetchResult, recorder: Recorder, seconds: float) -> bool:
    """Print what one source answered. True if it delivered listings."""
    print(f"\n== {title}")
    print(f"checked at   {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    for call in recorder.calls:
        print(f"request      {call}")
    print(f"status       {result.status} ({seconds:.1f}s, {result.pages} page(s))")
    if result.message:
        print(f"message      {result.message}")
    if result.error is not None:
        print(f"error        {result.error.code}")
    listings = result.listings
    print(f"listings     {len(listings)} (data_origin={result.data_origin})")
    if not listings:
        return False
    filled = {name: sum(getattr(x, name) is not None for x in listings) for name in FIELDS}
    print("fields set   " + ", ".join(f"{name} {count}" for name, count in filled.items()))
    print(f"remote       {dict(Counter(x.remote for x in listings))}")
    print(f"link status  {dict(Counter(x.link_status for x in listings))}")
    with_text = sum(bool(x.description) for x in listings)
    print(f"description  {with_text} with plain text, none containing '<script'")
    assert not any("<script" in x.description.lower() for x in listings)
    posted = [x.posted_at for x in listings if x.posted_at]
    if posted:
        print(f"posted       {min(posted):%Y-%m-%d} … {max(posted):%Y-%m-%d}")
    now = datetime.now(UTC)
    read = matching.interpret(matching.EXAMPLE_CRITERIA)
    hits = [
        x
        for x in listings
        if matching.match(
            matching.EXAMPLE_CRITERIA,
            title=x.title,
            location=x.location,
            remote=x.remote,
            seniority=x.seniority,
            language=x.language,
            posted_at=x.posted_at,
            description=x.description,
            tags=x.tags,
            now=now,
            interpreted=read,
        )
    ]
    print(f"example      {len(hits)} match '{matching.describe(matching.EXAMPLE_CRITERIA)}'")
    first = listings[0]
    print(f"first        {first.title!r} at {first.company!r} in {first.location!r}")
    return True


def check_arbeitnow(pages: int) -> bool:
    recorder = Recorder()
    adapter = arbeitnow.ArbeitnowAdapter(client_factory=recorder, cache={}, backoff={})
    started = time.monotonic()
    result = adapter.fetch(Deadline(30), max_pages=pages)
    return _report(f"Arbeitnow ({arbeitnow.API_URL})", result, recorder, time.monotonic() - started)


def check_greenhouse(board: str) -> bool:
    recorder = Recorder()
    adapter = greenhouse.GreenhouseAdapter(client_factory=recorder, cache={}, backoff={})
    started = time.monotonic()
    result = adapter.fetch(board, Deadline(30))
    title = f"Greenhouse board '{board}' ({greenhouse.API_URL.format(board_token=board)})"
    ok = _report(title, result, recorder, time.monotonic() - started)
    if ok:
        print(f"coverage     {greenhouse.coverage(result.label, board)}")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live check of the job discovery adapters.")
    parser.add_argument("--pages", type=int, default=2, choices=range(1, 4), help="Arbeitnow pages")
    parser.add_argument("--board", action="append", help="a public Greenhouse board token")
    parser.add_argument("--skip-arbeitnow", action="store_true")
    args = parser.parse_args(argv)
    boards = args.board or ["gitlab"]
    if any(not greenhouse.valid_board_token(board) for board in boards):
        parser.error("a board token has letters, digits, '-' and '_' only")
    results = [] if args.skip_arbeitnow else [check_arbeitnow(args.pages)]
    results += [check_greenhouse(board) for board in boards]
    print("\nLinkedIn, Stepstone, XING: no live check (no search API available to this app).")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
