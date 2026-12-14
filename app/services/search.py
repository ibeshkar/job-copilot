# What: the header's global search for the signed-in user: their applications (title,
#       company, notes), stored job listings, companies, chat titles, saved searches and CV
#       Studio files (names only), grouped by type, each with the web page that opens it.
# Why: one box finds anything the user has stored without opening each page. Matching is
#      case- and accent-insensitive ("Koln" finds "Köln", "MULLER" finds "Müller"): rows are
#      read with their few short columns and compared in Python after folding, which SQLite's
#      LIKE can't do for non-ASCII letters. At one person's scale (hundreds to a few thousand
#      rows) that is fast enough; FTS5 only if a measurement says otherwise.
#      Nothing from a posting's text, a listing's description, a chat message or an email is
#      searched or returned: labels and secondary lines are titles, names and stages only.
#      Notes are searched (the user wrote them) but never returned.
# Used by: app/api/routers/search.py (GET /search).

import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from sqlmodel import col, select

from app.ats.models import CvDocument
from app.db import repo
from app.db.models import ChatThread, Job
from app.discovery.models import JobListing, SearchRecord
from app.identity import current_user_id
from app.services.workspace_views import STATUS_LABELS

MIN_QUERY = 2
MAX_QUERY = 100

ResultType = Literal["job", "listing", "company", "chat", "saved_search", "cv_document"]

GROUP_LABELS: dict[ResultType, str] = {
    "job": "Applications",
    "listing": "Job listings",
    "company": "Companies",
    "chat": "Chats",
    "saved_search": "Saved searches",
    "cv_document": "CV files",
}
_STAGE_NAMES = {**STATUS_LABELS, "rejected": "Closed"}  # the web app's name for the column


@dataclass
class SearchResult:
    type: ResultType
    id: str  # unique within its type: "12", "chat-ab12…", a company's folded name
    label: str  # plain text (a title or name): render as text
    secondary: str  # plain text: company, stage, source, date
    href: str  # the web page that opens it
    company: str | None = None  # for the logo
    company_domain: str | None = None
    rank: int = 0  # lower is better
    at: datetime | None = None  # newer first among equal ranks


@dataclass
class SearchGroup:
    type: ResultType
    label: str
    results: list[SearchResult] = field(default_factory=list)


def fold(text: str | None) -> str:
    """Lower case without accents, for matching: "Müller Straße" → "muller strasse"."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(plain.casefold().split())


def match_rank(query: str, text: str | None) -> int | None:
    """How well a folded query matches a text: 0 the whole text, 1 its start, 2 the start of
    a word, 3 anywhere; None no match. Example: match_rank("data", "Big Data Engineer") == 2."""
    value = fold(text)
    if not value or query not in value:
        return None
    if value == query:
        return 0
    if value.startswith(query):
        return 1
    if re.search(r"(?:^|[^0-9a-z])" + re.escape(query), value):
        return 2
    return 3


def _best(*ranks: int | None) -> int | None:
    found = [rank for rank in ranks if rank is not None]
    return min(found) if found else None


def _plus(rank: int | None, offset: int) -> int | None:
    """A match in a secondary field ranks below every match in the label."""
    return None if rank is None else rank + offset


def _jobs(query: str) -> Iterable[SearchResult]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(
                Job.id,
                Job.title,
                Job.company,
                Job.company_domain,
                Job.status,
                Job.notes,
                Job.updated_at,
            ).where(Job.user_id == current_user_id())
        ).all()
    for job_id, title, company, domain, status, notes, updated in rows:
        rank = _best(
            match_rank(query, title),
            _plus(match_rank(query, company), 4),
            _plus(match_rank(query, notes), 8),
        )
        if rank is None:
            continue
        yield SearchResult(
            type="job",
            id=str(job_id),
            label=title,
            secondary=f"{company} · {_STAGE_NAMES.get(status, status)}",
            href=f"/board/{job_id}",
            company=company,
            company_domain=domain,
            rank=rank,
            at=updated,
        )


def _listings(query: str) -> Iterable[SearchResult]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(
                JobListing.id,
                JobListing.title,
                JobListing.company,
                JobListing.company_domain,
                JobListing.location,
                JobListing.last_seen_at,
            ).where(JobListing.user_id == current_user_id())
        ).all()
    for listing_id, title, company, domain, location, seen in rows:
        rank = _best(match_rank(query, title), _plus(match_rank(query, company), 4))
        if rank is None:
            continue
        yield SearchResult(
            type="listing",
            id=str(listing_id),
            label=title,
            secondary=" · ".join(part for part in (company, location) if part),
            href=f"/jobs?view=saved&listing={listing_id}",
            company=company,
            company_domain=domain,
            rank=rank,
            at=seen,
        )


def _companies(query: str) -> Iterable[SearchResult]:
    """Distinct company names on the board and in stored listings; the board's spelling and
    domain win. Opens the board filtered to that name."""
    with repo.session_scope() as session:
        uid = current_user_id()
        jobs = session.exec(
            select(Job.company, Job.company_domain, Job.updated_at).where(Job.user_id == uid)
        ).all()
        listings = session.exec(
            select(JobListing.company, JobListing.company_domain, JobListing.last_seen_at).where(
                JobListing.user_id == uid, col(JobListing.company).is_not(None)
            )
        ).all()
    found: dict[str, SearchResult] = {}
    counts: dict[str, int] = {}
    for on_board, rows in ((True, jobs), (False, listings)):
        for name, domain, at in rows:
            key = fold(name)
            rank = match_rank(query, name)
            if not key or rank is None:
                continue
            if on_board:
                counts[key] = counts.get(key, 0) + 1
            current = found.get(key)
            if current is None:
                found[key] = SearchResult(
                    type="company",
                    id=key,
                    label=name,
                    secondary="",
                    href=f"/board?q={quote(name)}",
                    company=name,
                    company_domain=domain,
                    rank=rank,
                    at=at,
                )
            else:
                current.company_domain = current.company_domain or domain
                if at and (current.at is None or at > current.at):
                    current.at = at
    for key, result in found.items():
        cards = counts.get(key, 0)
        result.secondary = (
            f"{cards} application{'s' if cards != 1 else ''}" if cards else "In job listings only"
        )
        yield result


def _chats(query: str) -> Iterable[SearchResult]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(ChatThread.id, ChatThread.title, ChatThread.updated_at).where(
                ChatThread.user_id == current_user_id()
            )
        ).all()
    for thread_id, title, updated in rows:
        rank = match_rank(query, title)
        if rank is None:
            continue
        yield SearchResult(
            type="chat",
            id=thread_id,
            label=title,
            secondary=f"Chat · {updated.day} {updated:%b %Y}",
            href=f"/chat?thread={quote(thread_id)}",
            rank=rank,
            at=updated,
        )


def _criteria(raw: str) -> dict:
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _saved_searches(query: str) -> Iterable[SearchResult]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(
                SearchRecord.id,
                SearchRecord.name,
                SearchRecord.criteria_json,
                SearchRecord.total,
                SearchRecord.last_run_at,
            ).where(SearchRecord.user_id == current_user_id(), col(SearchRecord.pinned).is_(True))
        ).all()
    for search_id, name, raw, total, last_run in rows:
        criteria = _criteria(raw)
        role = str(criteria.get("role") or "")
        places = criteria.get("locations") or []
        location = ", ".join(str(place) for place in places) if isinstance(places, list) else ""
        label = name or role or "Saved search"
        rank = _best(match_rank(query, label), _plus(match_rank(query, role), 4))
        if rank is None:
            continue
        yield SearchResult(
            type="saved_search",
            id=str(search_id),
            label=label,
            secondary=" · ".join(
                part for part in (location, f"{total} result{'s' if total != 1 else ''}") if part
            ),
            href=f"/jobs?search={search_id}",
            rank=rank,
            at=last_run,
        )


def _cv_documents(query: str) -> Iterable[SearchResult]:
    with repo.session_scope() as session:
        rows = session.exec(
            select(CvDocument.id, CvDocument.filename, CvDocument.created_at).where(
                CvDocument.user_id == current_user_id()
            )
        ).all()
    for document_id, filename, created in rows:
        rank = match_rank(query, filename)
        if rank is None:
            continue
        yield SearchResult(
            type="cv_document",
            id=str(document_id),
            label=filename,
            secondary=f"CV Studio · {created.day} {created:%b %Y}",
            href=f"/cv/{document_id}",
            rank=rank,
            at=created,
        )


_SOURCES = (
    ("job", _jobs),
    ("listing", _listings),
    ("company", _companies),
    ("chat", _chats),
    ("saved_search", _saved_searches),
    ("cv_document", _cv_documents),
)


def search(text: str, limit: int = 5) -> list[SearchGroup]:
    """The user's matches for `text`, grouped by type in a fixed order, at most `limit` per
    group, best match first (then newest). Fewer than 2 characters: no groups."""
    query = fold(text)[:MAX_QUERY]
    if len(query) < MIN_QUERY:
        return []
    groups = []
    for kind, source in _SOURCES:
        results = sorted(
            source(query),
            key=lambda r: (r.rank, -(r.at.timestamp() if r.at else 0), fold(r.label)),
        )[:limit]
        if results:
            groups.append(SearchGroup(type=kind, label=GROUP_LABELS[kind], results=results))
    return groups
