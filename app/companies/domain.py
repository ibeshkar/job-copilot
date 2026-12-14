# What: finds an employer's web domain (for its logo) from what the app already stores: the
#       domain the user typed, the posting or apply link, a Greenhouse job link on the
#       employer's own site, or the sender domain of the Gmail messages linked to the card.
# Why: a logo is only as right as its domain. A job platform's host (greenhouse.io,
#      linkedin.com, …) or a mail service's (gmail.com, sendgrid.net, …) is never the
#      employer's, so those are skipped, and when the sources disagree or say nothing the
#      domain stays empty and the app shows initials. Nothing is guessed from the company
#      name. Pure functions: no database, no network (the public-suffix list is the snapshot
#      bundled with the `tld` package; it is never updated from the internet here).
# Used by: app/companies/service.py (cards and listings), app/db/migrations.py (backfill),
#          app/gmail/review.py (a message without a card), tests/test_company_domain.py.

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from tld import get_fld

DomainSource = Literal["user", "posting", "greenhouse", "gmail", "name-lookup"]
DOMAIN_SOURCES: tuple[str, ...] = ("user", "posting", "greenhouse", "gmail", "name-lookup")

DOMAIN_MAX_CHARS = 253

# Registrable domains of job boards, applicant tracking systems and their mail senders. A
# link or a message from one of these says where the job is listed, not who the employer is.
JOB_PLATFORMS: frozenset[str] = frozenset(
    {
        "adzuna.com",
        "adzuna.de",
        "applytojob.com",
        "arbeitnow.com",
        "arbeitsagentur.de",
        "ashbyhq.com",
        "bamboohr.com",
        "breezy.hr",
        "careerbuilder.com",
        "comeet.co",
        "comeet.com",
        "dvinci-hr.com",
        "factorialhr.com",
        "glassdoor.com",
        "glassdoor.de",
        "greenhouse-mail.io",
        "greenhouse.io",
        "heyrecruit.de",
        "homerun.co",
        "icims.com",
        "indeed.com",
        "indeed.de",
        "indeedemail.com",
        "jazzhr.com",
        "jobs.ch",
        "jobteaser.com",
        "jobvite.com",
        "join.com",
        "kununu.com",
        "lever.co",
        "linkedin.com",
        "monster.com",
        "monster.de",
        "myworkday.com",
        "myworkdayjobs.com",
        "onlyfy.jobs",
        "oraclecloud.com",
        "otta.com",
        "personio.com",
        "personio.de",
        "pinpointhq.com",
        "prescreen.io",
        "recruitee.com",
        "recruiterbox.com",
        "reed.co.uk",
        "rexx-systems.com",
        "rippling.com",
        "simplyhired.com",
        "smartrecruiters.com",
        "smartrecruitersmail.com",
        "softgarden.de",
        "softgarden.io",
        "stepstone.com",
        "stepstone.de",
        "successfactors.com",
        "successfactors.eu",
        "taleo.net",
        "teamtailor-mail.com",
        "teamtailor.com",
        "totaljobs.com",
        "welcometothejungle.com",
        "wellfound.com",
        "workable.com",
        "workablemail.com",
        "workday.com",
        "xing.com",
        "ziprecruiter.com",
    }
)

# Mailbox providers, bulk mail senders and scheduling tools: a message from one of these
# says nothing about the employer.
MAIL_SERVICES: frozenset[str] = frozenset(
    {
        "amazonses.com",
        "aol.com",
        "brevo.com",
        "calendly.com",
        "exacttarget.com",
        "fastmail.com",
        "freenet.de",
        "gmail.com",
        "gmx.com",
        "gmx.de",
        "gmx.net",
        "google.com",
        "googlemail.com",
        "hey.com",
        "hotmail.com",
        "icloud.com",
        "live.com",
        "mac.com",
        "mail.ru",
        "mailbox.org",
        "mailchimp.com",
        "mailgun.net",
        "mailgun.org",
        "mailjet.com",
        "mandrillapp.com",
        "mcsv.net",
        "me.com",
        "msn.com",
        "mtasv.net",
        "outlook.com",
        "pm.me",
        "postmarkapp.com",
        "posteo.de",
        "proton.me",
        "protonmail.com",
        "rsgsv.net",
        "sendgrid.com",
        "sendgrid.net",
        "sendinblue.com",
        "sparkpostmail.com",
        "t-online.de",
        "web.de",
        "yahoo.com",
        "yahoo.de",
        "yandex.com",
        "zoho.com",
        "zohomail.com",
    }
)


@dataclass(frozen=True)
class DomainChoice:
    """The domain a logo uses and where it came from (both None: no domain, initials)."""

    domain: str | None = None
    source: str | None = None


NO_DOMAIN = DomainChoice()


def registrable_domain(value: str | None) -> str | None:
    """The registrable domain of a link or host, lower case: "https://jobs.acme.co.uk/1" →
    "acme.co.uk". None for an empty value, an IP address, "localhost" or anything without a
    public suffix."""
    text = (value or "").strip()
    if not text:
        return None
    host = (urlsplit(text if "//" in text else f"//{text}").hostname or "").rstrip(".")
    if not host or "." not in host or host.replace(".", "").isdigit() or ":" in host:
        return None
    try:
        host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None
    found = get_fld(host, fix_protocol=True, fail_silently=True)
    return found.lower() if isinstance(found, str) else None


def is_job_platform(domain: str) -> bool:
    return domain in JOB_PLATFORMS


def is_mail_service(domain: str) -> bool:
    return domain in MAIL_SERVICES


def employer_domain_from_url(url: str | None) -> str | None:
    """The employer's domain from a posting or apply link; None for a job platform's link."""
    domain = registrable_domain(url)
    return None if domain is None or is_job_platform(domain) else domain


def employer_domain_from_sender(sender_domain: str | None) -> str | None:
    """The employer's domain from a message's sender (or recipient) domain; None for a job
    platform, an applicant tracking system or a mail service."""
    domain = registrable_domain(sender_domain)
    if domain is None or is_job_platform(domain) or is_mail_service(domain):
        return None
    return domain


def _one(domains: Iterable[str | None]) -> str | None:
    """The domain when every source that names one names the same; None otherwise."""
    found = {domain for domain in domains if domain}
    return found.pop() if len(found) == 1 else None


def resolve(
    *,
    user_domain: str | None = None,
    user_set: bool = False,
    posting_urls: Sequence[str | None] = (),
    greenhouse_url: str | None = None,
    sender_domains: Sequence[str | None] = (),
) -> DomainChoice:
    """Pick the employer's domain, in this order:

    1. the domain the user entered (`user_set`; an empty one means "no logo", and it stays);
    2. the posting or apply links, unless they are on a job platform;
    3. a Greenhouse job link (`absolute_url`) on the employer's own site;
    4. the Gmail messages' sender domains, without platforms and mail services.

    A step whose sources disagree (two different domains) gives nothing, and the next step is
    tried. No step guesses from the company name.
    """
    if user_set:
        return DomainChoice(user_domain or None, "user")
    posting = _one(employer_domain_from_url(url) for url in posting_urls)
    if posting:
        return DomainChoice(posting, "posting")
    greenhouse = employer_domain_from_url(greenhouse_url)
    if greenhouse:
        return DomainChoice(greenhouse, "greenhouse")
    sender = _one(employer_domain_from_sender(domain) for domain in sender_domains)
    if sender:
        return DomainChoice(sender, "gmail")
    return NO_DOMAIN


def listing_sources(
    provider: str, canonical_url: str | None, apply_url: str | None
) -> tuple[list[str | None], str | None]:
    """(posting links, Greenhouse link) of a job-search listing. A Greenhouse listing's own
    link is its board's `absolute_url`, which counts as the Greenhouse source."""
    if provider == "greenhouse":
        return [apply_url], canonical_url
    return [canonical_url, apply_url], None


def clean_user_domain(value: str | None) -> str:
    """A domain the user typed, checked: "Acme.com " → "acme.com"; "" clears it.

    Raises:
        ValueError: it is not a bare registrable domain (a link, a sub-domain, a path, an IP
            address).
    """
    text = (value or "").strip().rstrip(".").lower()
    if not text:
        return ""
    message = "Enter the employer's own web domain, like acme.com (no https:// or path)."
    if len(text) > DOMAIN_MAX_CHARS or any(ch in text for ch in "/:@?# \t"):
        raise ValueError(message)
    domain = registrable_domain(text)
    try:
        ascii_text = text.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError(message) from None
    if domain is None or domain != ascii_text:
        raise ValueError(message)
    # A platform's domain is allowed here: the user may apply to LinkedIn or Workday itself.
    return domain
