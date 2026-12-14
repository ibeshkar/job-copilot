# What: the structured side of two copilot tools, for the chat page's cards. `estimate_salary`
#       and `research_company` return their text for the model as before, plus one of these
#       as the tool message's artifact (LangChain "content_and_artifact"): the salary range
#       with its basis and sources, or the company's facts with their links.
# Why: the page should show the numbers and sources the tool computed, not parse the model's
#      prose. The artifact is saved with the tool message in the checkpointer and is never
#      sent to the model, so the model sees exactly what it saw before. Text from the web
#      (source titles, snippets) stays untrusted: the page renders it as plain text, and only
#      http(s) links are kept.
# Used by: app/tools/salary.py, app/tools/company.py, app/services/copilot.py (history),
#          app/api/routers/chat.py (response models).

import json
import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from app.agent.state import JobPosting, SalaryEstimate
from app.db import repo
from app.utils.logging import get_logger, log_exception
from app.validation.validators import clean_line

logger = get_logger(__name__)

FACT_CHARS = 220
MAX_SOURCES = 8
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


class CardSource(BaseModel):
    """A web page a salary figure came from."""

    title: str
    url: str
    retrieved: date  # when the estimate read it (search results carry no date of their own)


class SalaryCard(BaseModel):
    """What `estimate_salary` computed for one job. With `enough_data` false there is no
    range: too few usable figures, and the tool does not guess."""

    kind: Literal["salary"] = "salary"
    job_id: int
    role: str
    company: str
    location: str = ""
    seniority: str | None = None  # from the posting; None when it says nothing
    enough_data: bool
    low: int | None = None  # 25th percentile
    typical: int | None = None  # median
    high: int | None = None  # 75th percentile
    currency: str = "EUR"
    period: Literal["yearly"] = "yearly"
    gross: bool = True  # every figure is converted to gross
    # The pipeline does not tell base salary from total pay apart; sources mostly state base.
    pay_basis: Literal["base", "total", "unknown"] = "unknown"
    figures: int  # usable figures after the checks
    source_count: int  # distinct web pages among them
    from_posting: bool = False  # the posting's own salary is one of the figures
    posting_salary: str | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    updated_at: datetime
    sources: list[CardSource] = Field(default_factory=list)


class CompanyFact(BaseModel):
    """One search result about the company: its first sentence and where it is from."""

    text: str
    title: str
    url: str
    published: date | None = None


class CompanyCard(BaseModel):
    """What `research_company` found. `domain` and `location` come from the user's board (a
    card for this employer), never from the web results, so the logo is never a guess."""

    kind: Literal["company"] = "company"
    name: str
    domain: str | None = None
    location: str = ""
    job_id: int | None = None
    facts: list[CompanyFact] = Field(default_factory=list)


ToolCard = Annotated[SalaryCard | CompanyCard, Field(discriminator="kind")]


def _web_url(value: str | None) -> str | None:
    """`value` if it is an http(s) address, else None (no javascript:, data:, …)."""
    if not value:
        return None
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return value.strip()


def _posting(job_id: int) -> tuple[str, str, JobPosting | None, str | None]:
    """Title, company, structured posting (or None) and logo domain of one of the user's jobs."""
    with repo.session_scope() as session:
        job = repo.get_job(session, job_id)
        title, company, domain, raw = job.title, job.company, job.company_domain, job.posting_json
    posting = None
    if raw:
        try:
            posting = JobPosting.model_validate_json(raw)
        except ValueError:
            posting = None
    return title, company, posting, domain


def salary_card(job_id: int, estimate: SalaryEstimate) -> dict:
    """The salary card of an estimate, as a JSON-ready dict (the tool's artifact)."""
    title, company, posting, _domain = _posting(job_id)
    usable = estimate.usable
    retrieved = estimate.estimated_at.date()
    pages: dict[str, CardSource] = {}
    for point in usable:
        url = _web_url(point.point.source_url)
        if point.from_posting or url is None or url in pages:
            continue
        pages[url] = CardSource(
            title=clean_line(point.source_title or "")[:200] or urlsplit(url).netloc,
            url=url,
            retrieved=retrieved,
        )
    ok = estimate.status == "ok" and estimate.low is not None and estimate.high is not None
    seniority = posting.seniority if posting and posting.seniority != "unknown" else None
    card = SalaryCard(
        job_id=job_id,
        role=(posting.title if posting else "") or title,
        company=company,
        location=(posting.location if posting else None) or "",
        seniority=seniority,
        enough_data=ok,
        low=estimate.low if ok else None,
        typical=estimate.typical if ok else None,
        high=estimate.high if ok else None,
        currency=estimate.currency,
        figures=len(usable),
        source_count=len(pages),
        from_posting=any(p.from_posting for p in usable),
        posting_salary=estimate.posting_salary,
        confidence=estimate.confidence if ok else None,
        updated_at=estimate.estimated_at,
        sources=list(pages.values())[:MAX_SOURCES],
    )
    return json.loads(card.model_dump_json())


def _first_sentence(text: str) -> str:
    text = clean_line(text)
    sentence = _SENTENCE_END.split(text, maxsplit=1)[0]
    if len(sentence) <= FACT_CHARS:
        return sentence
    return sentence[: FACT_CHARS - 1].rsplit(" ", 1)[0] + "…"


def company_card(company: str, results: list) -> dict:
    """The company card of a search (`results` are WebResults), as a JSON-ready dict."""
    name = clean_line(company)[:120]
    domain, location, job_id = None, "", None
    with repo.session_scope() as session:
        for job in repo.list_jobs(session):
            if job.company.strip().casefold() == name.casefold():
                job_id, domain = job.id, job.company_domain
                break
    if job_id is not None:
        _title, _company, posting, _domain = _posting(job_id)
        location = (posting.location if posting else None) or ""
    facts = []
    for result in results:
        url = _web_url(result.url)
        text = _first_sentence(result.content or "")
        if url is None or not text:
            continue
        try:
            published = date.fromisoformat(result.published) if result.published else None
        except ValueError:
            published = None
        facts.append(
            CompanyFact(
                text=text,
                title=clean_line(result.title or "")[:200] or urlsplit(url).netloc,
                url=url,
                published=published,
            )
        )
    card = CompanyCard(name=name, domain=domain, location=location, job_id=job_id, facts=facts)
    return json.loads(card.model_dump_json())


def card_or_none(build: Callable[..., dict], *args: object) -> dict | None:
    """`build(*args)`, or None if it fails. A card is an extra for the page: whatever goes
    wrong building it, the tool's answer to the model stays exactly as it was."""
    try:
        return build(*args)
    except Exception:  # noqa: BLE001 — the card is optional; the reason goes to the log
        log_exception(logger, "Chat card not built", builder=build.__name__)
        return None


def parse_card(tool: str, artifact: object) -> SalaryCard | CompanyCard | None:
    """The card saved with a tool message, or None (another tool, an older message, or an
    artifact that no longer fits the model)."""
    if not isinstance(artifact, dict):
        return None
    model = {"estimate_salary": SalaryCard, "research_company": CompanyCard}.get(tool)
    if model is None:
        return None
    try:
        return model.model_validate(artifact)
    except ValidationError:
        return None
