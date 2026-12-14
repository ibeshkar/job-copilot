# What: the typed shapes the Gmail endpoints return (and the web client is generated from).
# Why: one place says what leaves the server about a mailbox: masked address, dates, sender
#      domains, subjects and the matched words. Tokens, bodies and attachments have no field
#      here, so they cannot leak through a response by accident. Every shape that carries
#      mailbox content says where it came from (`data_origin`: "live" or "fixture").
# Used by: app/gmail/service.py, app/gmail/review.py, app/api/routers/gmail.py, tests.

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

DataOrigin = Literal["live", "fixture"]
ConnectionState = Literal["not_connected", "connected", "reconnect_needed", "disconnected"]
MessageKind = Literal[
    "application_sent",
    "application_received",
    "interview_invitation",
    "offer",
    "rejection",
    "recruiter_outreach",
    "job_alert",
    "other",
]
ProposedAction = Literal["create_card", "move_card", "review", "discovery", "ignore"]
EvidenceOutcome = Literal["pending", "moved", "linked", "review", "dismissed"]
ReviewStatus = Literal["open", "confirmed", "dismissed"]


# ---------------------------------------------------------------- connection


class GmailSyncErrorOut(BaseModel):
    """The last sync problem, in words that are safe to show."""

    code: str
    message: str
    at: datetime | None = None


class GmailFixtureStateOut(BaseModel):
    """Offline demo only: how much of the synthetic mailbox has "arrived"."""

    data_origin: DataOrigin = "fixture"
    step: int
    max_step: int
    more_mail: bool  # "Simulate new mail" can deliver another batch


class GmailStatusOut(BaseModel):
    """Everything the Gmail page shows about the connection."""

    state: ConnectionState
    connected: bool
    reconnect_needed: bool
    # Can the live Google sign-in run on this server (client id, secret, redirect URI, key)?
    configured: bool
    missing_settings: list[str] = Field(default_factory=list)
    offline_mode: bool
    fixture_available: bool  # the synthetic demo mailbox can be connected (offline mode)
    data_origin: DataOrigin | None = None
    email_masked: str | None = None
    scope: str | None = None
    window_after: date | None = None
    window_before: date | None = None
    label_id: str | None = None
    label_name: str | None = None
    create_cards: bool = True
    imported: bool = False  # the user confirmed the import; background sync is on
    imported_at: datetime | None = None
    syncing: bool = False
    active_run_id: str | None = None  # poll GET /runs/{id}
    sync_interval_minutes: int
    last_sync_at: datetime | None = None
    last_success_at: datetime | None = None
    next_sync_at: datetime | None = None  # None: no background sync is scheduled
    last_error: GmailSyncErrorOut | None = None
    evidence_count: int = 0
    review_open: int = 0
    has_imported_data: bool = False
    fixture: GmailFixtureStateOut | None = None


class GmailConsentInfoOut(BaseModel):
    """What the user must be shown before connecting."""

    data_origin: DataOrigin  # what "Connect" connects on this server right now
    scope: str
    scope_title: str
    summary: str
    what_is_read: list[str]
    what_is_stored: list[str]
    what_never_happens: list[str]
    processing: str
    window_after: date
    window_before: date | None = None
    window_text: str
    how_to_disconnect: str


class GmailOAuthStartOut(BaseModel):
    authorization_url: str  # open in the same tab; Google redirects back to the callback
    expires_at: datetime


class GmailLabelOut(BaseModel):
    id: str
    name: str
    type: str  # "system" | "user"
    data_origin: DataOrigin


# ---------------------------------------------------------------- preview and sync


class GmailPreviewRowOut(BaseModel):
    message_id: str
    date: datetime
    direction: Literal["sent", "received"]
    sender_domain: str
    subject: str  # plain text from an email: render as text
    kind: MessageKind
    kind_label: str
    confidence: float
    proposed_action: ProposedAction
    proposed_status: str | None = None
    job_id: int | None = None  # an existing card the message would be linked to
    card_label: str = ""
    reason: str = ""


class GmailPreviewOut(BaseModel):
    """What an import would do. Nothing was written to produce it."""

    data_origin: DataOrigin
    window_after: date
    window_before: date | None = None
    label_name: str | None = None
    scanned: int
    already_imported: int
    complete: bool  # False: the preview stopped at its message limit
    counts_by_kind: dict[str, int]
    counts_by_action: dict[str, int]
    rows: list[GmailPreviewRowOut]


class GmailSyncResultOut(BaseModel):
    """What an import or a sync did (the `result` of its run)."""

    ok: bool = True
    mode: Literal["full", "incremental", "fallback_full", "busy", ""] = ""
    data_origin: DataOrigin
    scanned: int = 0
    bodies_read: int = 0
    stored: int = 0
    duplicates: int = 0
    cards_created: int = 0
    cards_moved: int = 0
    linked: int = 0
    review_added: int = 0
    alerts_imported: int = 0
    complete: bool = True
    message: str = ""


# ---------------------------------------------------------------- evidence and review


class GmailMoveOut(BaseModel):
    """The board move a message caused: the answer to "why did this card move?"."""

    event_id: int
    from_status: str  # the previous stage
    to_status: str
    evidence_at: datetime | None = None  # the email's date
    source_ref: str | None = None  # "gmail:<message id>"
    reason: str
    moved_at: datetime | None = None
    undone: bool = False
    can_undo: bool = False


class GmailInterviewOut(BaseModel):
    """The interview start local rules found in an invitation: a proposal the user confirms
    (it then becomes the card's next action) or dismisses. Never the text it came from."""

    at: datetime  # UTC
    timezone: str  # the IANA zone it was stated in, e.g. "Europe/Berlin"
    state: Literal["proposed", "confirmed", "dismissed"]


class GmailEvidenceOut(BaseModel):
    """What is kept about one job-related message."""

    id: int
    data_origin: DataOrigin
    message_id: str
    thread_id: str
    date: datetime
    direction: Literal["sent", "received"]
    sender_domain: str
    sender_name: str = ""
    subject: str  # plain text from an email: render as text
    kind: MessageKind
    kind_label: str
    confidence: float
    # The rule phrases that matched, e.g. "subject: einladung zum vorstellungsgespräch" or
    # "body: invite you to a … interview": the rule's own words, free words cut to "…".
    signals: list[str]
    req_id: str | None = None
    employer: str | None = None
    # The employer's web domain for its logo: the linked card's, else the sender's when it is
    # not a job platform or mail service (app/companies/domain.py). None: initials.
    company_domain: str | None = None
    role: str | None = None
    job_id: int | None = None
    outcome: EvidenceOutcome
    outcome_reason: str = ""
    created_card: bool = False
    move: GmailMoveOut | None = None
    interview: GmailInterviewOut | None = None


class GmailEvidenceListOut(BaseModel):
    items: list[GmailEvidenceOut]
    total: int


class GmailJobEvidenceOut(BaseModel):
    """The messages linked to one card, newest first."""

    job_id: int
    title: str
    company: str
    company_domain: str | None = None
    status: str
    status_source: str
    items: list[GmailEvidenceOut]


class GmailCandidateOut(BaseModel):
    """A card an uncertain message may belong to."""

    job_id: int
    title: str
    company: str
    company_domain: str | None = None
    status: str
    score: int
    reasons: list[str]


class GmailReviewItemOut(BaseModel):
    id: int
    status: ReviewStatus
    reason: str  # why this was not applied automatically
    proposed_status: str | None = None  # the stage the message would confirm
    can_create_card: bool = False
    candidates: list[GmailCandidateOut]
    message: GmailEvidenceOut
    resolved_job_id: int | None = None
    resolved_at: datetime | None = None
    created_at: datetime


class GmailReviewListOut(BaseModel):
    items: list[GmailReviewItemOut]
    open_count: int


class GmailReviewResolutionOut(BaseModel):
    """What accepting a review item did."""

    item: GmailReviewItemOut
    job_id: int
    card_created: bool
    moved: bool
    from_status: str | None = None
    to_status: str | None = None
    event_id: int | None = None
    message: str  # e.g. why the card stayed where it was


class GmailUndoOut(BaseModel):
    job_id: int
    event_id: int
    from_status: str  # where the card was
    to_status: str  # where it is again
    message: str


# ---------------------------------------------------------------- the Inbox's updates list

UpdateTab = Literal["all", "review", "alerts"]
# What the row's status chip says: the board was changed; the user must decide; a job-alert
# email's listings went to Find jobs; linked to a card that stayed where it was; dismissed in
# the review queue; the move was undone.
UpdateState = Literal["board_updated", "needs_review", "job_alert", "linked", "dismissed", "undone"]


class GmailUpdateJobOut(BaseModel):
    """The card a message is about, as it is now."""

    id: int
    title: str
    company: str
    company_domain: str | None = None
    status: str
    next_action: str | None = None
    next_action_date: datetime | None = None


class GmailAlertUpdateOut(BaseModel):
    """One imported job-alert email: its listings went to Find jobs, never to the board."""

    import_id: int
    portal: str  # linkedin | stepstone | xing
    portal_label: str  # "LinkedIn"
    portal_domain: str | None = None  # for its logo, e.g. "linkedin.com"
    created: int
    updated: int
    skipped: int
    listing_count: int  # created + updated
    # True: the import kept which listings it made, so Find jobs can show exactly them.
    has_listing_ids: bool


class GmailUpdateOut(BaseModel):
    """One row of the Inbox: a kept message (with its review item, if any) or an imported
    job-alert email. Structured data only: no body, snippet or excerpt exists to return."""

    id: str  # "message-<evidence id>" | "alert-<import id>"
    kind: Literal["message", "alert"]
    state: UpdateState
    date: datetime
    data_origin: DataOrigin
    detected_type: str  # "Interview invitation", "Application received", "Job alert", …
    message: GmailEvidenceOut | None = None
    job: GmailUpdateJobOut | None = None
    review: GmailReviewItemOut | None = None
    alert: GmailAlertUpdateOut | None = None


class GmailUpdateCountsOut(BaseModel):
    all: int
    review: int  # open review items
    alerts: int


class GmailUpdatesOut(BaseModel):
    """A page of the Inbox, newest first. `next_cursor` asks for the next page."""

    items: list[GmailUpdateOut]
    next_cursor: str | None = None
    counts: GmailUpdateCountsOut
    # The connected mailbox's address, for "Open in Gmail" (`authuser`); None for the demo
    # mailbox, whose messages do not exist in Gmail.
    gmail_account: str | None = None


class GmailInterviewDecisionOut(BaseModel):
    """What confirming or dismissing an interview-time proposal did."""

    update: GmailUpdateOut
    message: str


# ---------------------------------------------------------------- disconnect and delete


class GmailDeleteDataOut(BaseModel):
    evidence_deleted: int
    review_items_deleted: int
    cards_deleted: int
    status: GmailStatusOut


class GmailDisconnectOut(BaseModel):
    # True: Google confirmed the revocation. False: Google could not be reached (the tokens
    # are deleted here anyway). None: there was nothing to revoke (demo mailbox, no tokens).
    revoked: bool | None = None
    tokens_deleted: bool
    data_deleted: GmailDeleteDataOut | None = None
    message: str
    status: GmailStatusOut
