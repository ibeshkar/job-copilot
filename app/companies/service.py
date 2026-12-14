# What: keeps `company_domain` and `company_domain_source` of cards (`Job`) and job-search
#       listings (`JobListing`) up to date, inside the caller's database session.
# Why: the domain is found once, when a card or listing is created or its links change, and
#      stored, so pages only read it. A domain the user entered (source "user") is never
#      replaced. The rules themselves are in app/companies/domain.py.
# Used by: app/db/repo.py (create and update a card), app/discovery/service.py (store a
#          listing), app/gmail/sync.py (a message linked to a card), app/gmail/review.py.

from collections.abc import Iterable

from sqlmodel import Session, col, select

from app.companies import domain as D
from app.db.models import Job


def _listing(session: Session, job: Job):
    """The job-search listing the card was saved from (the same user's only)."""
    if job.listing_id is None:
        return None
    try:
        from app.discovery.models import JobListing
    except ImportError:  # discovery is not installed in this checkout
        return None
    listing = session.get(JobListing, job.listing_id)
    return listing if listing is not None and listing.user_id == job.user_id else None


def _sender_domains(session: Session, job: Job) -> list[str]:
    """The other party's domain of every Gmail message linked to the card (same user)."""
    if job.id is None:
        return []
    try:
        from app.gmail.models import GmailEvidence
    except ImportError:
        return []
    rows = session.exec(
        select(GmailEvidence.sender_domain).where(
            GmailEvidence.user_id == job.user_id, col(GmailEvidence.job_id) == job.id
        )
    ).all()
    return [row for row in rows if row]


def resolve_job(
    job: Job,
    *,
    listing_provider: str | None = None,
    listing_canonical_url: str | None = None,
    listing_apply_url: str | None = None,
    sender_domains: Iterable[str] = (),
) -> D.DomainChoice:
    """The domain of a card from its link, its listing's links and its Gmail messages."""
    posting: list[str | None] = [job.url]
    greenhouse: str | None = None
    if listing_provider is not None:
        listing_posting, greenhouse = D.listing_sources(
            listing_provider, listing_canonical_url, listing_apply_url
        )
        # A card saved from a Greenhouse listing carries the listing's link as its own.
        posting = [url for url in posting if url != greenhouse] + listing_posting
    return D.resolve(
        posting_urls=posting, greenhouse_url=greenhouse, sender_domains=list(sender_domains)
    )


def refresh_job_domain(session: Session, job: Job, *, sender_domains: Iterable[str] = ()) -> None:
    """Find the card's domain again (the caller commits). Keeps a domain the user entered.

    Args:
        sender_domains: domains of messages being linked in this transaction, not yet
            flushed (the ones already stored are read here).
    """
    if job.company_domain_source == "user":
        return
    listing = _listing(session, job)
    choice = resolve_job(
        job,
        listing_provider=listing.provider if listing else None,
        listing_canonical_url=listing.canonical_url if listing else None,
        listing_apply_url=listing.apply_url if listing else None,
        sender_domains=[*_sender_domains(session, job), *sender_domains],
    )
    job.company_domain, job.company_domain_source = choice.domain, choice.source
    session.add(job)


def set_user_domain(session: Session, job: Job, value: str | None) -> None:
    """The user's own choice: a domain, "" for no logo (both kept for good), or None to go
    back to the domain found automatically. The caller commits.

    Raises:
        ValueError: `value` is not a bare registrable domain.
    """
    if value is None:
        job.company_domain_source = None
        refresh_job_domain(session, job)
        return
    job.company_domain = D.clean_user_domain(value) or None
    job.company_domain_source = "user"
    session.add(job)


def refresh_listing_domain(listing) -> None:
    """Find a job-search listing's domain from its links (the caller adds and commits)."""
    posting, greenhouse = D.listing_sources(
        listing.provider, listing.canonical_url, listing.apply_url
    )
    choice = D.resolve(posting_urls=posting, greenhouse_url=greenhouse)
    listing.company_domain, listing.company_domain_source = choice.domain, choice.source
