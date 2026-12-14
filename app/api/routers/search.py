# What: GET /search, the header's global search (the command palette in the web app).
# Why: one endpoint finds the signed-in user's applications, job listings, companies, chats,
#      saved searches and CV files by title or name, case- and accent-insensitive
#      (app/services/search.py). Only the user's own rows; no posting, message or email text.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's Spotlight search.

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import CurrentUser
from app.services import search

router = APIRouter(tags=["search"])


class GlobalSearchResultOut(BaseModel):
    type: search.ResultType
    id: str
    label: str  # plain text from the user's data or a posting: render as text
    secondary: str  # plain text
    href: str  # the web page that opens it, a path on this site
    company: str | None = None
    company_domain: str | None = None


class GlobalSearchGroupOut(BaseModel):
    type: search.ResultType
    label: str
    results: list[GlobalSearchResultOut]


class GlobalSearchOut(BaseModel):
    query: str
    groups: list[GlobalSearchGroupOut]  # fixed order; a type without matches is left out


@router.get("/search")
def get_search(
    _user: CurrentUser,
    q: Annotated[str, Query(min_length=search.MIN_QUERY, max_length=search.MAX_QUERY)],
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> GlobalSearchOut:
    """The user's matches for `q` (at least 2 characters), at most `limit` per type, best
    match first: the whole name, then its start, then the start of a word, then anywhere."""
    return GlobalSearchOut(
        query=q,
        groups=[
            GlobalSearchGroupOut.model_validate(group, from_attributes=True)
            for group in search.search(q, limit)
        ],
    )
