# What: the offline rules for company research (the brief written from web results) and for
#       the salary estimate (reading salary figures out of web results, and the explanation
#       around the range Python computed).
# Why: both features read web text, which in offline mode comes from the labelled fixtures of
#      app/offline/web.py. The rules use only what the results say: a company the results
#      don't mention gets empty lists, a figure is copied exactly as its source wrote it, and
#      the explanation never states a number of its own.
# Used by: app/offline/model.py.

import re
from dataclasses import dataclass
from datetime import date

from app.agent.state import CompanyBrief, SalaryDataPoint, SalaryExplanation, SalaryExtraction
from app.offline.matching import surface_forms
from app.offline.money import basis_of, find_amounts, period_of
from app.offline.text import LANGUAGE_NAMES, SKILLS, Prompt, clip_words, split_sentences, terms

NONE_MARKERS = {"(none)", ""}
MAX_ITEMS = 4

# ---------------------------------------------------------------- web results in a prompt

_RESULT = re.compile(r"^\[(\d+)\] (.*) \((\S+?)(?:, published (\d{4}-\d{2}-\d{2}))?\)$")


@dataclass(frozen=True)
class WebItem:
    title: str
    url: str
    content: str
    published: str | None


def read_results(block: str) -> list[WebItem]:
    """Read results formatted by `app.tools.company.format_results`:
    "[1] Title (https://…, published 2026-05-02)" followed by the snippet."""
    items: list[WebItem] = []
    for line in block.splitlines():
        if match := _RESULT.match(line):
            items.append(WebItem(match.group(2), match.group(3), "", match.group(4)))
        elif items and line.strip():
            last = items[-1]
            content = f"{last.content} {line.strip()}".strip()
            items[-1] = WebItem(last.title, last.url, content, last.published)
    return items


# ---------------------------------------------------------------- company brief

_LEGAL = re.compile(r"\b(?:gmbh|ag|se|ug|kg|ltd|inc|llc|co|s\.r\.o)\b\.?", re.I)
_PRODUCT = re.compile(
    r"product|platform|\bapp\b|service|software|builds?\b|offers?\b|develops?\b|sells?\b", re.I
)
_CULTURE = re.compile(
    r"culture|values|team\b|remote|hybrid|mentor|divers|work-life|feedback|learning budget|"
    r"flat hierarch|kultur|werte",
    re.I,
)


def _about(company: str, item: WebItem) -> bool:
    """True if a result is about this company (its distinctive name words all appear)."""
    name = [word for word in terms(_LEGAL.sub(" ", company)) if len(word) > 2]
    return bool(name) and set(name) <= set(terms(f"{item.title} {item.content}"))


def _sentences(items: list[WebItem], cue: re.Pattern[str]) -> list[str]:
    found = [
        clip_words(sentence, 24).rstrip(".") + "."
        for item in items
        for sentence in split_sentences(item.content)
        if cue.search(sentence)
    ]
    return list(dict.fromkeys(found))[:MAX_ITEMS]


def write_company_brief(prompt: Prompt) -> CompanyBrief:
    """A brief made of the results' own sentences; empty lists where they say nothing."""
    job = prompt.block("job")
    company = (re.search(r"^Company: (.*)$", job, re.M) or [None, ""])[1].strip()
    title = (re.search(r"^The candidate applies for: (.*)$", job, re.M) or [None, ""])[1].strip()
    results = [r for r in read_results(prompt.get("untrusted_web_content")) if _about(company, r)]
    news = [n for n in read_results(prompt.get("untrusted_recent_news")) if _about(company, n)]

    lead = [split_sentences(r.content)[0] for r in results if r.content][:3]
    summary = " ".join(lead) or f"The web results say nothing specific about {company}."
    stack_text = " ".join(f"{r.title} {r.content}" for r in results)
    forms = surface_forms(stack_text)
    stack = [
        forms[term]
        for term in dict.fromkeys(terms(stack_text))
        if term in SKILLS and term not in LANGUAGE_NAMES and term in forms
    ][:8]
    products = _sentences(results, _PRODUCT)
    culture = _sentences(results, _CULTURE)

    points = []
    if products:
        points.append(f"Connect the {title} role to what they build: {products[0]}")
    if stack:
        points.append(
            f"They work with {', '.join(stack[:4])}: mention only the parts you have really used."
        )
    if culture:
        points.append(f"Pick up how they work: {culture[0]}")
    for item in news[:1]:
        if item.published:
            month = date.fromisoformat(item.published).strftime("%B %Y")
            points.append(f"Mention their news from {month}: {item.title}.")
    if len(points) < 2:
        points.append(f"Ask what the {title} role focuses on in its first months.")
    return CompanyBrief(
        summary=summary,
        products=products,
        tech_stack=stack,
        culture=culture,
        talking_points=points[:4],
    )


# ---------------------------------------------------------------- salary extraction

_NOT_PAY = re.compile(r"revenue|funding|raised|budget|bonus|price|tax\b|umsatz|steuer|invest", re.I)
_ROLE_END = re.compile(
    r"\s*(?:[-–—|:(]|\bsalar(?:y|ies)\b|\bgehalt\b|\bgehälter\b|\bpay\b|\bverdienst\b|\bin\b)", re.I
)
_PLACES = (
    "Berlin", "Munich", "München", "Hamburg", "Frankfurt", "Cologne", "Köln", "Stuttgart",
    "Düsseldorf", "Leipzig", "Dresden", "Hannover", "Nuremberg", "Nürnberg", "Bonn", "Bremen",
    "Vienna", "Wien", "Zurich", "Zürich", "Amsterdam", "Prague", "Paris", "London", "Dublin",
    "Madrid", "Barcelona", "Warsaw", "Germany", "Deutschland", "Austria", "Österreich",
    "Switzerland", "Schweiz", "Netherlands", "France", "Spain", "Poland", "Europe", "Remote",
)  # fmt: skip


def _role_of(title: str) -> str:
    """What a result's title says its figures are for: the words before "salary", "Gehalt"…"""
    cleaned = re.sub(
        r"^(?:average|median|durchschnitt(?:liches)?|entgeltatlas:?)\s+", "", title, flags=re.I
    )
    role = _ROLE_END.split(cleaned, maxsplit=1)[0].strip()
    return role or cleaned.strip()


def _place_of(text: str) -> str:
    for place in _PLACES:
        if re.search(rf"\b{place}\b", text):
            return place
    return ""


def _context(text: str, start: int, end: int) -> str:
    """The sentence an amount stands in."""
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start)) + 1
    right = text.find(". ", end)
    return text[left : right if right != -1 else len(text)]


def extract_salaries(prompt: Prompt) -> SalaryExtraction:
    """Every pay figure in the results and in the posting's own salary line, as written."""
    points: list[SalaryDataPoint] = []
    for item in read_results(prompt.get("untrusted_web_content")):
        text = f"{item.title}. {item.content}"
        for amount in find_amounts(text):
            context = _context(text, amount.start, amount.end)
            if _NOT_PAY.search(context):
                continue
            points.append(
                SalaryDataPoint(
                    amount=amount.value,
                    currency=amount.currency,
                    period=period_of(context),
                    basis=basis_of(context),
                    role=_role_of(item.title),
                    location=_place_of(item.title) or _place_of(item.content),
                    source_url=item.url,
                )
            )
    posting = prompt.get("job_posting_salary").strip()
    if posting not in NONE_MARKERS:
        job_line = prompt.get("job")
        for amount in find_amounts(posting):
            points.append(
                SalaryDataPoint(
                    amount=amount.value,
                    currency=amount.currency,
                    period=period_of(posting),
                    basis=basis_of(posting),
                    role=job_line.split(" at ", 1)[0].strip(),
                    location=job_line.rsplit(", ", 1)[-1].strip() if ", " in job_line else "",
                    source_url="job posting",
                )
            )
    return SalaryExtraction(data_points=points)


# ---------------------------------------------------------------- salary explanation

_HIGH_PAY_CITIES = re.compile(
    r"munich|münchen|frankfurt|zurich|zürich|london|hamburg|stuttgart", re.I
)
_IN_DEMAND = ("ai", "ml", "llm", "kubernetes", "cloud", "aws", "deeplearning", "pytorch", "rag")
_COMPARISON = {
    "below": "Your expectation is below the range, so there is room to ask for more: aim near "
    "the typical value.",
    "within": "Your expectation is within the range, which makes it easy to justify.",
    "above": "Your expectation is above the range: be ready to back it with specific results, "
    "or move towards the high end of the range.",
    "unknown": "You haven't saved a salary expectation; aiming near the typical value of the "
    "range is a reasonable start.",
}


def _field(block: str, label: str) -> str:
    match = re.search(rf"^{label}: (.*)$", block, re.M)
    return match.group(1).strip() if match else ""


def explain_salary(prompt: Prompt) -> SalaryExplanation:
    """Factors, the comparison with the expectation and tips: words only, never a number."""
    job = prompt.block("job")
    estimate = prompt.block("salary_estimate")
    candidate = prompt.get("candidate")
    seniority = _field(job, "Seniority").lower()
    location = _field(job, "Location")
    languages = _field(job, "Languages")
    in_demand = [
        form
        for term, form in surface_forms(_field(job, "Skills") + " " + _field(job, "Title")).items()
        if term in _IN_DEMAND
    ]

    up, down = [], []
    if seniority in ("senior", "lead"):
        up.append("The role is senior-level, which sits in the upper part of the range.")
    if seniority in ("junior", "intern"):
        down.append(
            "It is an entry-level role, which usually starts in the lower part of the range."
        )
    if _HIGH_PAY_CITIES.search(location):
        up.append(f"The location ({location.split(' (')[0]}) is one of the better-paying markets.")
    if in_demand:
        up.append(f"The posting asks for skills in demand: {', '.join(dict.fromkeys(in_demand))}.")
    if languages and languages != "none stated" and not re.fullmatch(r"English \w+", languages):
        up.append("The language requirements narrow the pool of candidates.")
    if "(remote)" in location:
        down.append("Fully remote roles are often paid against a wider, cheaper market.")
    if "Confidence: low" in estimate:
        down.append("Few figures match this exact role and place, so the range is uncertain.")
    if not up:
        up.append("Specific, proven results in the skills the posting names move you up the range.")
    if not down:
        down.append("Smaller employers and missing must-have skills pull towards the low end.")

    position = (re.search(r"compared with the range: (\w+)", candidate) or [None, "unknown"])[1]
    return SalaryExplanation(
        factors_up=up[:4],
        factors_down=down[:4],
        expectation_comparison=_COMPARISON.get(position, _COMPARISON["unknown"]),
        negotiation_tips=[
            "Name a figure from the range and tie it to one concrete result from your own work.",
            "Ask for the salary band of the role before you give a final number.",
            "If the base pay is fixed, ask about the learning budget, remote days or a review "
            "after the probation period.",
        ],
    )
