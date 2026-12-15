# What: the Jobs page endpoints: source setup, search, stored listings, manual entry, fixture
#       alert import, and the user's actions on a listing.
# Why: the web app talks to job discovery only through these typed endpoints. Identity comes
#      from the session (`CurrentUser`); a listing or search of another user answers 404.
#      Text in the responses (titles, companies, descriptions) comes from job providers and
#      emails: it is plain text for the client to render as text. Links are validated here
#      and opened by the browser; no endpoint makes the server fetch a posting.
# Used by: app/api/main.py (`ROUTER_MODULES`), the web app's Jobs page and source setup.
#
# Search is a background run (it can wait on a provider for seconds): POST /searches answers
# 202 with a `RunOut`; when its status is "succeeded", `result` is a `SearchPageOut` (first
# page) and further pages come from GET /searches/{search_id}.

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser
from app.api.routers.runs import RunOut
from app.discovery import daily, service
from app.discovery.matching import EXAMPLE_CRITERIA, SearchCriteria, describe
from app.discovery.schemas import (
    AlertFixtureImportOut,
    AppliedOut,
    DailyRequest,
    LinkOut,
    ListingDetailOut,
    ListingOut,
    ListingPageOut,
    ManualEntryOut,
    PortalLinkOut,
    PortalName,
    RunNowOut,
    SaveOut,
    SearchPageOut,
    SearchSummaryOut,
    SkillsCheckOut,
    SourceOut,
    SourcesOut,
    TimezoneOut,
    TimezoneRequest,
    ViewedOut,
)
from app.services import runs

router = APIRouter(prefix="/discovery", tags=["discovery"])

PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=service.MAX_PAGE_SIZE)]


class EnabledRequest(BaseModel):
    enabled: bool


class BoardRequest(BaseModel):
    board_token: str = Field(min_length=1, max_length=64)


class SearchRequest(BaseModel):
    criteria: SearchCriteria
    page_size: int = Field(default=20, ge=1, le=service.MAX_PAGE_SIZE)


class ExampleSearchOut(BaseModel):
    """The reproducible example search, to pre-fill the form."""

    criteria: SearchCriteria
    query: str


class PortalLinksRequest(BaseModel):
    criteria: SearchCriteria


class ManualEntryRequest(BaseModel):
    title: str = Field(max_length=300)
    company: str = Field(max_length=300)
    url: str | None = Field(default=None, max_length=2_000)
    apply_url: str | None = Field(default=None, max_length=2_000)
    location: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=60_000)


class FixtureImportRequest(BaseModel):
    portals: list[PortalName] | None = None  # default: every portal


class GroupRequest(BaseModel):
    with_listing_id: int


class SearchUpdateRequest(BaseModel):
    """Save (pin), rename or unpin a search. Only the fields sent change."""

    name: str | None = Field(default=None, max_length=200)
    pinned: bool | None = None


# ---------------------------------------------------------------- sources


@router.get("/sources")
def list_sources(_user: CurrentUser) -> SourcesOut:
    """Every source: access status, coverage, attribution, last fetch, alert opt-ins."""
    return service.list_sources()


@router.patch("/sources/arbeitnow")
def set_arbeitnow_enabled(body: EnabledRequest, _user: CurrentUser) -> SourceOut:
    return service.set_source_enabled("arbeitnow", body.enabled)


@router.patch("/sources/adzuna")
def set_adzuna_enabled(body: EnabledRequest, _user: CurrentUser) -> SourceOut:
    """Use Adzuna in your searches (when the server has a key). On by default."""
    return service.set_source_enabled("adzuna", body.enabled)


@router.patch("/sources/arbeitsagentur")
def set_arbeitsagentur_enabled(body: EnabledRequest, _user: CurrentUser) -> SourceOut:
    """Use the Bundesagentur's Jobsuche in your searches. Off until you switch it on; read its
    status on the sources page first (no official API)."""
    return service.set_source_enabled("arbeitsagentur", body.enabled)


@router.post("/sources/greenhouse/boards", status_code=status.HTTP_201_CREATED)
def add_greenhouse_board(body: BoardRequest, _user: CurrentUser) -> SourceOut:
    """Add a company's Greenhouse board (checked against Greenhouse's fixed endpoint)."""
    return service.add_greenhouse_board(body.board_token)


@router.patch("/sources/greenhouse/boards/{board_token}")
def set_greenhouse_board_enabled(
    board_token: str, body: EnabledRequest, _user: CurrentUser
) -> SourceOut:
    return service.set_board_enabled(board_token, body.enabled)


@router.delete("/sources/greenhouse/boards/{board_token}", status_code=status.HTTP_204_NO_CONTENT)
def remove_greenhouse_board(board_token: str, _user: CurrentUser) -> Response:
    service.remove_greenhouse_board(board_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/sources/{portal}/alerts")
def set_alert_opt_in(portal: PortalName, body: EnabledRequest, _user: CurrentUser) -> SourceOut:
    """Switch the import of one portal's job-alert emails on or off (independent opt-in)."""
    return service.set_alert_opt_in(portal, body.enabled)


# ---------------------------------------------------------------- search


@router.get("/example-search")
def example_search(_user: CurrentUser) -> ExampleSearchOut:
    return ExampleSearchOut(criteria=EXAMPLE_CRITERIA, query=describe(EXAMPLE_CRITERIA))


@router.post("/portal-links")
def portal_links(body: PortalLinksRequest, _user: CurrentUser) -> list[PortalLinkOut]:
    """Links to continue the search on LinkedIn, Stepstone and XING. For the user to open;
    they are not search results and the server never requests them."""
    return service.portal_links(body.criteria)


@router.post("/searches", status_code=status.HTTP_202_ACCEPTED)
def start_search(
    body: SearchRequest,
    _user: CurrentUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RunOut:
    """Start a search as a background run. Poll GET /runs/{id}; on success its `result` is a
    `SearchPageOut` (first page). The same criteria never run twice at the same time."""
    criteria, page_size = body.criteria, body.page_size
    run = runs.start(
        "job_search",
        service.search_subject(criteria),
        lambda progress: service.run_search(criteria, progress, page_size=page_size),
        idempotency_key=idempotency_key,
    )
    return RunOut.of(run)


@router.get("/searches")
def list_searches(_user: CurrentUser) -> list[SearchSummaryOut]:
    """The user's searches: saved (pinned) ones first, then the others, each group most
    recently run first; with the criteria, name and when each last ran."""
    return service.list_searches()


@router.patch("/searches/{search_id}")
def update_search(
    search_id: int, body: SearchUpdateRequest, _user: CurrentUser
) -> SearchSummaryOut:
    """Save a search (`pinned: true`, optionally with a `name`), rename it, or unpin it.
    `name: ""` or `null` removes the name. Fields left out are not changed."""
    sent = body.model_dump(exclude_unset=True)
    changes = {}
    if "name" in sent:
        changes["name"] = sent["name"]
    if "pinned" in sent and sent["pinned"] is not None:
        changes["pinned"] = sent["pinned"]
    return service.update_search(search_id, **changes)


@router.get("/searches/{search_id}")
def get_search_page(
    search_id: int,
    _user: CurrentUser,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    new: bool = False,
) -> SearchPageOut:
    """A page of a finished search: results, query, per-source status, data origin.
    `new=true`: only the results marked "New" (a saved search's jobs you haven't seen)."""
    return service.search_page(search_id, page, page_size, new_only=new)


@router.get("/searches/{search_id}/summary")
def get_search_summary(search_id: int, _user: CurrentUser) -> SearchSummaryOut:
    """One search with its daily-run status (next run, recent runs, new count)."""
    return service.search_summary(search_id)


@router.put("/searches/{search_id}/daily")
def set_daily(search_id: int, body: DailyRequest, _user: CurrentUser) -> SearchSummaryOut:
    """Switch "Check daily" on or off for a saved search, or change its local time of day.
    At most `daily_limit` searches per user run daily."""
    daily.set_daily(search_id, enabled=body.enabled, daily_time=body.daily_time)
    return service.search_summary(search_id)


@router.post("/searches/{search_id}/run-now", status_code=status.HTTP_202_ACCEPTED)
def run_now(
    search_id: int,
    _user: CurrentUser,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> RunOut:
    """Run a saved search now with its stored criteria, as a background run (result:
    `RunNowOut`). It doesn't move the daily schedule."""
    service.search_summary(search_id)  # 404 before a run is started

    def work(progress) -> RunNowOut:
        outcome = daily.run_saved_search(search_id, trigger="run_now", on_progress=progress)
        if outcome is None:
            return RunNowOut(search_id=search_id, ran=False, status="busy")
        return RunNowOut(
            search_id=search_id,
            ran=True,
            new_count=outcome.new_count,
            total=outcome.total,
            status=outcome.status,
        )

    run = runs.start(
        "job_search", f"saved-search:{search_id}", work, idempotency_key=idempotency_key
    )
    return RunOut.of(run)


@router.post("/searches/{search_id}/viewed")
def mark_viewed(search_id: int, _user: CurrentUser) -> ViewedOut:
    """The user opened the saved search: its results are no longer "New"."""
    return ViewedOut(search_id=search_id, viewed_at=daily.mark_viewed(search_id))


@router.get("/timezone")
def get_timezone(_user: CurrentUser) -> TimezoneOut:
    """The timezone daily searches run in (Europe/Berlin until one is set)."""
    return TimezoneOut(timezone=daily.get_timezone(), default=daily.DEFAULT_TIMEZONE)


@router.put("/timezone")
def set_timezone(body: TimezoneRequest, _user: CurrentUser) -> TimezoneOut:
    """Set the timezone for daily searches (an IANA name such as Europe/Berlin). The browser
    sends its own with `only_if_unset` after sign-in; a zone the user chose is kept."""
    zone = daily.set_timezone(body.timezone, only_if_unset=body.only_if_unset)
    return TimezoneOut(timezone=zone, default=daily.DEFAULT_TIMEZONE)


@router.delete("/searches/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_search(search_id: int, _user: CurrentUser) -> Response:
    service.delete_search(search_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- listings


@router.get("/listings")
def list_listings(
    _user: CurrentUser,
    source_kind: Literal["live_search", "imported_alert", "manual_entry"] | None = None,
    provider: Annotated[str | None, Query(max_length=30)] = None,
    data_origin: Literal["live", "fixture"] | None = None,
    saved: bool | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    alert_import: Annotated[int | None, Query(ge=1)] = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> ListingPageOut:
    """Stored listings (search matches, imported alerts, manual entries) with label filters.
    `alert_import`: only the listings one imported job-alert email created or updated (the
    Inbox's "Imported N listings")."""
    return service.list_listings(
        source_kind=source_kind,
        provider=provider,
        data_origin=data_origin,
        saved=saved,
        q=q,
        alert_import=alert_import,
        page=page,
        page_size=page_size,
    )


@router.post("/listings/manual", status_code=status.HTTP_201_CREATED)
def add_manual_listing(body: ManualEntryRequest, _user: CurrentUser) -> ManualEntryOut:
    """Add a role by hand (labelled manual_entry). The link is validated, never fetched."""
    return service.add_manual(**body.model_dump())


@router.post("/alerts/import-fixtures")
def import_alert_fixtures(body: FixtureImportRequest, _user: CurrentUser) -> AlertFixtureImportOut:
    """Offline mode only: import the synthetic sample alert emails (labelled fixture) for the
    portals whose alert import is switched on."""
    return service.import_alert_fixtures(body.portals)


@router.get("/listings/{listing_id}")
def get_listing(listing_id: int, _user: CurrentUser) -> ListingDetailOut:
    """One listing with its full description and the other sources of the same role."""
    return service.get_listing(listing_id)


@router.get("/listings/{listing_id}/skills-check")
def skills_check(listing_id: int, _user: CurrentUser) -> SkillsCheckOut:
    """Quick skills check: which of the listing's skills (its tags, and known skills in its
    title and text) appear word for word in your own indexed documents, each with the chunk
    it was found in. A word match, not a fit analysis; no model is called."""
    return service.skills_check(listing_id)


@router.delete("/listings/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_listing(listing_id: int, _user: CurrentUser) -> Response:
    service.delete_listing(listing_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/listings/{listing_id}/open")
def open_listing(listing_id: int, _user: CurrentUser) -> LinkOut:
    """The original posting's validated link for the browser to open (records the click)."""
    return service.open_original(listing_id)


@router.post("/listings/{listing_id}/apply-link")
def open_apply_link(listing_id: int, _user: CurrentUser) -> LinkOut:
    """The application link for the browser to open. Does NOT mark the card Applied."""
    return service.open_apply_link(listing_id)


@router.post("/listings/{listing_id}/save")
def save_listing(listing_id: int, _user: CurrentUser) -> SaveOut:
    """Save to the board (idempotent). `job_id` also starts "review a CV against it"."""
    return service.save_to_board(listing_id)


@router.post("/listings/{listing_id}/confirm-applied")
def confirm_applied(listing_id: int, _user: CurrentUser) -> AppliedOut:
    """The user confirms the application was submitted: the card moves to Applied."""
    return service.confirm_applied(listing_id)


@router.post("/listings/{listing_id}/ungroup")
def ungroup_listing(listing_id: int, _user: CurrentUser) -> ListingOut:
    """Split a listing off its cross-posting group."""
    return service.ungroup(listing_id)


@router.post("/listings/{listing_id}/group")
def group_listing(listing_id: int, body: GroupRequest, _user: CurrentUser) -> ListingOut:
    """Merge a listing into another listing's group (the user says it is the same role)."""
    return service.group_with(listing_id, body.with_listing_id)
