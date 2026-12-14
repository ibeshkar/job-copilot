# What: the tables of the Gmail application tracking: the connected mailbox (with its encrypted
#       tokens and sync cursor), pending OAuth sign-ins, the evidence kept per relevant message,
#       and the review queue for uncertain matches.
# Why: the sync must survive restarts (a persisted cursor), explain every card move (evidence)
#      and keep as little of the mailbox as possible: no bodies, no attachments, and no row at
#      all for unrelated mail (docs/GMAIL.md, "What is stored").
# Used by: app/gmail/* (all reads and writes), app/db/migrations.py (`MODEL_MODULES` creates
#          the tables).

from datetime import UTC, date, datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.db.models import utc_now

# Account states.
CONNECTED = "connected"
RECONNECT_NEEDED = "reconnect_needed"  # Google rejected the refresh token (invalid_grant)
DISCONNECTED = "disconnected"  # the user disconnected; imported data may still exist

# Where the mailbox content comes from. Shown in every API response.
ORIGIN_LIVE = "live"
ORIGIN_FIXTURE = "fixture"

# Phases of a full sync (the cursor of a sync that is not finished yet).
PHASE_IDLE = "idle"
PHASE_LISTING = "listing"  # paging through messages.list, storing pending evidence
PHASE_APPLYING = "applying"  # matching pending evidence to cards, oldest message first

# What happened with a piece of evidence.
OUTCOME_PENDING = "pending"  # stored, not matched yet
OUTCOME_MOVED = "moved"  # it moved a card (see `event_id`)
OUTCOME_LINKED = "linked"  # linked to a card, which stayed where it was (`outcome_reason`)
OUTCOME_REVIEW = "review"  # waiting in the review queue
OUTCOME_DISMISSED = "dismissed"  # the user dismissed it in the review queue

SUBJECT_MAX_CHARS = 200

# The state of an interview-time proposal on an evidence row.
INTERVIEW_PROPOSED = "proposed"
INTERVIEW_CONFIRMED = "confirmed"
INTERVIEW_DISMISSED = "dismissed"


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as the UTC they were stored as."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class GmailAccount(SQLModel, table=True):
    """The one mailbox a user connected, its encrypted tokens and its sync cursor."""

    __tablename__ = "gmail_account"
    __table_args__ = (UniqueConstraint("user_id", name="uq_gmail_account_user"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    email: str  # the mailbox address (shown masked)
    data_origin: str = ORIGIN_LIVE
    status: str = Field(default=CONNECTED, index=True)
    scope: str = ""  # the scope Google granted (always exactly gmail.readonly)
    # Fernet-encrypted JSON {access_token, refresh_token, expires_at}. Never returned or logged.
    token_ciphertext: str | None = None

    # What the user allowed the sync to look at.
    window_after: date
    window_before: date | None = None
    label_id: str | None = None
    label_name: str | None = None
    create_cards: bool = True  # may the import create cards for past applications it finds
    imported_at: datetime | None = None  # the user confirmed the import (enables background sync)

    # The cursor. `history_id` is where the next incremental sync starts. A full sync that is
    # in progress keeps its place in the listing_* fields and the mailbox position it started
    # from in `pending_history_id`.
    history_id: str | None = None
    history_page_token: str | None = None
    sync_phase: str = PHASE_IDLE
    sync_mode: str = ""  # "full" | "fallback" while a full sync runs
    listing_query_index: int = 0
    listing_page_token: str | None = None
    listing_after: date | None = None  # lower date bound of the running full sync
    pending_history_id: str | None = None

    # Schedule and health.
    next_sync_at: datetime | None = Field(default=None, index=True)
    last_sync_at: datetime | None = None
    last_success_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None  # safe to show
    last_error_at: datetime | None = None
    # A short lease so the scheduler and "Sync now" never sync the same mailbox at once.
    lease_owner: str | None = None
    lease_until: datetime | None = None

    # Offline demo only: which part of the synthetic mailbox has "arrived", and the day its
    # relative dates are counted from.
    fixture_step: int = 0
    fixture_anchor: datetime | None = None

    connected_at: datetime = Field(default_factory=utc_now)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class GmailOAuthState(SQLModel, table=True):
    """A started Google sign-in: the `state` value (hashed), bound to the user's session."""

    __tablename__ = "gmail_oauth_state"

    state_hash: str = Field(primary_key=True)
    user_id: int = Field(index=True)
    session_hash: str  # SHA-256 of the session cookie that started the sign-in
    verifier_ciphertext: str  # the PKCE code verifier, Fernet-encrypted
    window_after: date
    window_before: date | None = None
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime


class GmailEvidence(SQLModel, table=True):
    """What is kept about one job-related message. No body, no attachment, no address."""

    __tablename__ = "gmail_evidence"
    __table_args__ = (UniqueConstraint("account_id", "message_id", name="uq_gmail_evidence_msg"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    account_id: int = Field(index=True)
    message_id: str = Field(index=True)
    thread_id: str = Field(index=True)
    internal_date: datetime
    direction: str  # "sent" (the user wrote it) | "received"
    # The other party's domain: the sender's for received mail, the recipient's for sent mail.
    sender_domain: str = ""
    sender_name: str = ""  # only filled when the display name is the employer's name
    subject: str = ""  # at most SUBJECT_MAX_CHARS characters
    kind: str = Field(index=True)
    confidence: float = 0.0
    signals_json: str = "[]"  # the phrases that led to `kind`
    req_id: str | None = None
    employer: str | None = None
    role: str | None = None
    job_id: int | None = Field(default=None, index=True)
    outcome: str = Field(default=OUTCOME_PENDING, index=True)
    outcome_reason: str = ""
    event_id: int | None = None  # the ApplicationEvent this message caused
    created_card: bool = False  # the import created the card for this message
    # Interview invitations only: the start time local rules found in the message
    # (app/gmail/interview_time.py), as a proposal the user confirms or dismisses in the Inbox.
    # Only the moment and its zone are kept, never the text it was read from.
    interview_at: datetime | None = None  # UTC
    interview_tz: str | None = None  # IANA zone the time was stated in, e.g. "Europe/Berlin"
    interview_state: str | None = None  # proposed | confirmed | dismissed
    processed_at: datetime = Field(default_factory=utc_now)


class GmailReviewItem(SQLModel, table=True):
    """An uncertain match the user decides: link it to a card, create a card, or dismiss."""

    __tablename__ = "gmail_review_item"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(index=True)
    account_id: int = Field(index=True)
    evidence_id: int = Field(index=True)
    proposed_status: str | None = None  # the stage the message confirms, if any
    can_create_card: bool = False
    candidates_json: str = "[]"  # [{job_id, score, reasons}]
    reason: str = ""  # why this was not applied automatically
    status: str = Field(default="open", index=True)  # open | confirmed | dismissed
    resolved_job_id: int | None = None
    resolved_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
