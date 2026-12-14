# What: the typed shapes job discovery returns (and the API sends unchanged to the web app).
# Why: one definition for the service, the router and the generated web client. Fields the
#      source did not provide are `null` and listed by name in `not_provided`, so the page can
#      print "not provided" instead of leaving a gap or inventing a value. All text fields are
#      plain text from untrusted sources: the client renders them as text, never as HTML.
# Used by: app/discovery/service.py, app/api/routers/discovery.py.

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.discovery.matching import SearchCriteria

SourceKindName = Literal["live_search", "imported_alert", "manual_entry"]
DataOriginName = Literal["live", "fixture"]
PortalName = Literal["linkedin", "stepstone", "xing", "indeed"]
# ok: a verified https link is stored. missing: the source gave none. rejected: not https or
# not on the portal's own domain. unresolved: a tracking link that only a request could resolve.
LinkStatusName = Literal["ok", "missing", "rejected", "unresolved"]
# ok | partial (some pages) | rate_limited (cached data, if any) | stale (cached data after a
# failure) | failed (nothing) | skipped (the search ran out of time before this source)
SourceStatusName = Literal["ok", "partial", "rate_limited", "stale", "failed", "skipped"]
# The origin of a whole result set: mixed = live and fixture rows; none = no data at all.
ResultOriginName = Literal["live", "fixture", "mixed", "none"]


class AttributionOut(BaseModel):
    """How to credit a source wherever its listings are shown."""

    name: str
    url: str
    text: str


class SourceOut(BaseModel):
    """One source in the source setup screen."""

    id: str  # "arbeitnow", "greenhouse:<board>", "linkedin", "stepstone", "xing"
    source: str
    name: str
    # live_search: an adapter fetches listings. alert_import: the user's alert emails only.
    integration: Literal["live_search", "alert_import"]
    access: Literal[
        "open_api",
        "free_key_api",
        "unofficial_api",
        "public_company_feed",
        "partner_credentials_required",
        "no_public_api",
    ]
    coverage: str
    attribution: AttributionOut
    permitted_use: str
    docs_url: str
    verified_on: str  # date the provider's access was checked (docs/DISCOVERY.md)
    # False: the provider's own pages could not be opened on that date; `access` and
    # `permitted_use` are then a cautious assumption, not a verified fact.
    access_verified: bool = True
    missing_credentials: str | None = None
    data_origin: DataOriginName
    # Live sources.
    enabled: bool | None = None
    board_token: str | None = None
    company: str | None = None
    last_success_at: datetime | None = None
    last_result_count: int | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    backoff_until: datetime | None = None
    # Portals: the independent opt-in to import that portal's job-alert emails.
    alerts_opt_in: bool | None = None
    alerts_opt_in_at: datetime | None = None
    alert_listing_count: int | None = None
    alert_help_url: str | None = None
    alert_settings_url: str | None = None
    alert_settings_path: str | None = None
    alert_senders: list[str] = Field(default_factory=list)
    last_alert_at: datetime | None = None  # when the newest imported alert email arrived
    terms_url: str | None = None
    # Sources with a server key and a monthly budget (Adzuna).
    configured: bool | None = None
    calls_used: int | None = None
    calls_budget: int | None = None
    budget_resets_on: str | None = None  # "2027-01-01"
    # Off by default until the user switches it on (Bundesagentur).
    off_by_default: bool = False


class GreenhouseSetupOut(BaseModel):
    """What the "add a company board" form needs."""

    docs_url: str
    coverage: str
    token_pattern: str
    token_hint: str
    fixture_boards: list[str]  # the boards that exist in offline mode


class SourcesOut(BaseModel):
    offline_mode: bool
    data_origin: DataOriginName
    sources: list[SourceOut]
    greenhouse: GreenhouseSetupOut


class ListingActionsOut(BaseModel):
    """What the user did with a listing. None of these alone means "applied"."""

    opened_at: datetime | None = None
    apply_link_opened_at: datetime | None = None
    saved_job_id: int | None = None
    saved_at: datetime | None = None
    applied_confirmed_at: datetime | None = None
    board_status: str | None = None  # the card's current column, if it is on the board


class GroupMemberOut(BaseModel):
    """Another source's listing of the same role (a cross-posting)."""

    listing_id: int
    provider: str
    provider_name: str
    source_kind: SourceKindName
    data_origin: DataOriginName
    original_url: str | None
    posted_at: datetime | None
    last_seen_at: datetime


class SalaryOut(BaseModel):
    """A salary the source stated in the listing."""

    min: float | None
    max: float | None
    currency: str | None
    period: str | None  # "year"
    source: str  # "Adzuna": who stated it


class ListingOut(BaseModel):
    """One role from one source, as a card."""

    id: int
    provider: str
    provider_name: str
    source_kind: SourceKindName
    data_origin: DataOriginName
    coverage_note: str | None = None  # Greenhouse: "Only jobs of <company> …"
    attribution: AttributionOut
    title: str
    company: str | None
    # The employer's web domain from the listing's links, for its logo; None: initials.
    company_domain: str | None = None
    location: str | None
    remote: Literal["remote", "hybrid", "onsite", "unknown"]
    seniority: str | None
    language: str | None
    language_source: Literal["provider", "detected"] | None
    posted_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    fetched_at: datetime | None
    description_excerpt: str
    has_description: bool
    tags: list[str]
    original_url: str | None
    original_host: str | None
    apply_url: str | None
    link_status: LinkStatusName  # see docs/DISCOVERY.md "Links"
    # Names of fields the source did not provide ("company", "posted_at", …).
    not_provided: list[str]
    group_id: int
    group_size: int
    other_sources: list[GroupMemberOut]
    actions: ListingActionsOut
    # Only when the source states it (never a prediction); `salary.source` names that source.
    salary: SalaryOut | None = None


class ListingDetailOut(ListingOut):
    description: str


class ListingPageOut(BaseModel):
    items: list[ListingOut]
    total: int
    page: int
    page_size: int
    pages: int


class SourceErrorOut(BaseModel):
    """Why a source did not deliver fresh, complete data (same codes as the API's errors)."""

    # provider_rate_limited | provider_unavailable | provider_bad_response |
    # deadline_exceeded | board_not_found
    code: str
    message: str  # safe to show
    retryable: bool
    retry_at: datetime | None = None  # rate limited: no request before this time


class SourceStatusOut(BaseModel):
    """What one source contributed to a search, including a partial failure."""

    source_id: str
    source: str
    name: str
    status: SourceStatusName
    message: str = ""
    error: SourceErrorOut | None = None  # set whenever status is not "ok"
    fetched_at: datetime | None = None  # age of the data used
    last_success_at: datetime | None = None
    from_cache: bool = False
    backoff_until: datetime | None = None
    fetched_count: int = 0
    matched_count: int = 0
    data_origin: DataOriginName | None = None
    coverage: str
    attribution: AttributionOut | None = None
    filter_gaps: list[str] = Field(default_factory=list)  # filters it could not fully apply


class InterpretedOut(BaseModel):
    role_terms: list[str]
    seniority: str | None


class PortalLinkOut(BaseModel):
    """A search on a portal for the user to open. Navigation only, never a result."""

    portal: PortalName
    name: str
    url: str
    note: str


class SearchResultOut(BaseModel):
    listing: ListingOut
    score: int
    matched: list[str]
    unknown: list[str]  # filtered fields this listing does not state
    # A job the user hadn't seen before and hasn't opened this saved search since (the "New"
    # badge). Counted per cross-posting group.
    is_new: bool = False


class SearchPageOut(BaseModel):
    """One page of a search's results, with the query and every source's status."""

    search_id: int
    criteria: SearchCriteria
    query: str
    interpreted: InterpretedOut
    ran_at: datetime
    data_origin: ResultOriginName
    partial: bool  # at least one enabled source did not deliver fresh, complete data
    enabled_sources: list[str]
    sources: list[SourceStatusOut]
    results: list[SearchResultOut]
    total: int
    page: int
    page_size: int
    pages: int
    portal_links: list[PortalLinkOut]
    notes: list[str]
    new_count: int = 0  # results with `is_new`, across all pages
    new_only: bool = False  # this page lists only the new results
    last_viewed_at: datetime | None = None


class SearchRunOut(BaseModel):
    """One run of a saved search (scheduled or "Run now")."""

    at: datetime
    trigger: Literal["daily", "run_now"]
    new: int  # jobs the user hadn't seen before this run, one per cross-posting group
    total: int
    status: Literal["ok", "partial", "failed"]


class RunSourceOut(BaseModel):
    """How one source did in the latest run."""

    source_id: str
    name: str
    status: str
    message: str = ""


class DailyRequest(BaseModel):
    """Switch "Check daily" on or off, and optionally the local time of day."""

    enabled: bool
    daily_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class TimezoneRequest(BaseModel):
    timezone: str = Field(min_length=1, max_length=64)
    # Sent by the browser at sign-in: only stored when the user has no timezone yet.
    only_if_unset: bool = False


class TimezoneOut(BaseModel):
    timezone: str
    default: str


class RunNowOut(BaseModel):
    """What a "Run now" did."""

    search_id: int
    ran: bool  # False: the search was already running (in another worker)
    new_count: int = 0
    total: int = 0
    status: Literal["ok", "partial", "failed", "busy"] = "ok"


class ViewedOut(BaseModel):
    search_id: int
    viewed_at: datetime


class SearchSummaryOut(BaseModel):
    id: int
    criteria: SearchCriteria
    query: str
    # The user's name for a saved search; None: show `query`.
    name: str | None = None
    # A saved search: listed first, never pruned with the oldest searches.
    pinned: bool = False
    total: int
    data_origin: ResultOriginName
    run_count: int
    created_at: datetime
    last_run_at: datetime
    # Daily runs (saved searches only).
    daily_enabled: bool = False
    daily_time: str = "07:00"  # local time of day in `timezone`
    timezone: str = "Europe/Berlin"
    next_run_at: datetime | None = None
    last_new_count: int = 0  # new jobs in the latest run
    unseen_count: int = 0  # "New" badges: new since the user last opened this search
    last_viewed_at: datetime | None = None
    runs: list[SearchRunOut] = Field(default_factory=list)  # newest first
    run_sources: list[RunSourceOut] = Field(default_factory=list)  # the latest run, per source
    daily_limit: int = 5


class SkillEvidenceOut(BaseModel):
    """Where a skill was found: one chunk of the user's own indexed documents."""

    chunk_id: str  # "<document name>#<chunk number>", as fit analyses cite it
    doc_name: str
    document_id: int | None  # the document in Memory → Documents; None if it was removed
    snippet: str  # the line of the chunk that has the skill's words (plain text)


class SkillCheckItemOut(BaseModel):
    skill: str
    # Where the listing names it: one of its tags, or a known skill in its title or text.
    source: Literal["tag", "title", "description"]
    status: Literal["found", "not_found"]
    evidence: SkillEvidenceOut | None = None  # set exactly when status is "found"


class SkillsCheckOut(BaseModel):
    """A word match of a listing's skills against the user's documents. No model call."""

    listing_id: int
    method: Literal["lexical"] = "lexical"
    has_documents: bool  # False: nothing is indexed, so every skill is "not_found"
    chunks_indexed: int
    skills: list[SkillCheckItemOut]
    note: str


class LinkOut(BaseModel):
    """A validated link for the browser to open. The server did not and will not fetch it."""

    url: str
    host: str | None
    kind: Literal["original", "apply"]
    # True when the source has no separate application link and this is the posting page.
    is_posting_page: bool
    note: str
    listing: ListingOut


class SaveOut(BaseModel):
    """The board card of a listing. `job_id` starts the fit workflow (CV review)."""

    job_id: int
    created: bool  # False: it was saved before; this is the same card
    board_status: str
    has_posting_text: bool  # False: paste the job text in the workflow before the analysis
    posting_text_chars: int
    listing: ListingOut


class AppliedOut(BaseModel):
    job_id: int
    moved: bool
    from_status: str
    to_status: str
    reason: str
    event_id: int | None
    listing: ListingOut


class ManualEntryOut(BaseModel):
    listing: ListingOut
    created: bool  # False: the link matched an existing listing, which was updated


class AlertFixtureResultOut(BaseModel):
    portal: PortalName
    message_id: str
    subject: str
    language: str
    status: Literal["imported", "already_imported", "opt_in_required", "not_an_alert"]
    created: int = 0
    updated: int = 0
    skipped: int = 0
    flagged: int = 0  # cards kept without a usable link


class AlertFixtureImportOut(BaseModel):
    data_origin: Literal["fixture"] = "fixture"
    results: list[AlertFixtureResultOut]
    created: int
    updated: int
