# What: the scripted stand-ins of the offline workflow evaluation: `ScriptedModel` (answers
#       every structured request of the application graph from the fixture world, or as the
#       case's script says: malformed, refused, cut off, a provider error, slow), a search
#       over the fixture's document chunks, and a clock that moves only when told to.
# Why: the evaluation must run the REAL graph, services and checks with no provider, no key
#      and the same result every time. Everything a model would decide is scripted here, so
#      the numbers measure the code around the model (grounding rules, the judge's Python
#      checks, caps, review states, approvals), never a model's quality.
# Used by: evals/offline/harness.py. Not a LangChain model: `app.agent.llm` treats it as a
#          local stand-in (no provider options), and its calls still count in the budget.

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import openai
from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from app.agent import state as S

WORLD_DIR = Path(__file__).resolve().parents[2] / "data" / "fixtures" / "evals" / "workflow"
SCRIPTED_MODEL_ID = "scripted/eval"  # not a provider model id: no price, no capabilities
BASE_SECONDS = 1.0  # simulated time of one request…
SECONDS_PER_OUTPUT_TOKEN = 0.02  # …plus this per (estimated) output token
_STOPWORDS = frozenset(
    ["a", "an", "and", "the", "of", "to", "with", "for", "in", "on", "at", "our", "your"]
    + ["is", "are", "by"]
)


class FakeClock:
    """A clock that moves only when a scripted request "takes time" or the app "sleeps"."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)


# ---------------------------------------------------------------- the fixture world


@dataclass(frozen=True)
class World:
    """The synthetic candidate, posting and document chunks (data/fixtures/evals/workflow)."""

    profile: dict
    posting: str
    extraction: dict
    requirements: list[dict]
    corpus: list[dict]  # {"id", "doc", "text"}
    distractors: list[str]
    relevant: dict[str, list[str]]  # requirement id → the chunk ids that really show it
    claims: list[dict]  # {"text", "evidence_ids", "label"}
    letter: dict  # {"opening", "closing"}


def load_world(folder: Path = WORLD_DIR) -> World:
    data = json.loads((folder / "world.json").read_text(encoding="utf-8"))
    names = World.__dataclass_fields__
    return World(**{key: value for key, value in data.items() if key in names})


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#]+", text.lower()) if w not in _STOPWORDS}


def _related(a: str, b: str) -> bool:
    """Two words are related if they are equal or share their first five letters
    ("presenting" / "presented")."""
    return a == b or (len(a) >= 5 and len(b) >= 5 and a[:5] == b[:5])


class DegradedHits(list):
    """A result list as the hybrid search returns it when the embedding search failed."""

    degraded = True
    degraded_message = (
        "Meaning-based search is unavailable right now, so only exact words were matched."
    )


def make_search(world: World, mode: str = "normal"):
    """The evidence search over the fixture chunks: chunks sharing a word with the query.

    mode: "normal"; "irrelevant" (only the distractor chunks come back, whatever is asked);
    "degraded" (normal hits, flagged as exact-word-only like app/rag/hybrid.py does).
    """

    def search(query: str, k: int) -> list[S.Evidence]:
        wanted = _tokens(query)
        hits = []
        for chunk in world.corpus:
            if mode == "irrelevant":
                matches = chunk["id"] in world.distractors
            else:
                matches = any(_related(a, b) for a in wanted for b in _tokens(chunk["text"]))
            if matches:
                hits.append(
                    S.Evidence(
                        chunk_id=chunk["id"],
                        doc_name=chunk["doc"],
                        snippet=chunk["text"],
                        relevance=0.8,
                    )
                )
        return DegradedHits(hits[:k]) if mode == "degraded" else hits[:k]

    return search


# ---------------------------------------------------------------- reading a prompt


def _content(message: BaseMessage) -> str:
    return message.content if isinstance(message.content, str) else str(message.content)


def block(messages: list[BaseMessage], tag: str) -> str:
    """The text of the last `<tag>…</tag>` data block in the prompt, "" if there is none."""
    for message in reversed(messages):
        found = re.findall(rf"<{tag}>\n?(.*?)\n?</{tag}>", _content(message), re.DOTALL)
        if found:
            return found[-1].strip()
    return ""


def _lines(text: str, pattern: str) -> list[tuple[str, ...]]:
    return [m.groups() for m in re.finditer(pattern, text, re.MULTILINE)]


# ---------------------------------------------------------------- default answers


@dataclass
class Labels:
    """What the scripted judge "knows": the truth the case's author wrote down."""

    claims: dict[str, str] = field(default_factory=dict)  # claim text → supported|partially|…
    paraphrases: dict[str, str] = field(default_factory=dict)  # draft sentence → claim text


def _extraction(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    return S.JobPostingExtraction.model_validate({**world.extraction, **extra.get("set", {})})


def _requirements(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    return S.RequirementList.model_validate({"requirements": world.requirements})


def _queries(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    # The planner sends "R1: text", the rewriter "R1: text | previous query: …".
    found = _lines(_content(messages[-1]), r"^(R\d+): ([^|\n]+)")
    return S.SearchQueries(
        queries=[S.SearchQuery(requirement_id=r, query=t.strip()) for r, t in found]
    )


def _grades(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    """Relevant = the fixture's label says this chunk shows this requirement."""
    grades, current = [], ""
    for line in block(messages, "candidate_evidence").splitlines():
        if match := re.match(r"Requirement (R\d+):", line):
            current = match.group(1)
        elif match := re.search(r"\[chunk_id=([^\]]+)\]", line):
            chunk = match.group(1)
            relevant = bool(extra.get("accept_all")) or chunk in world.relevant.get(current, [])
            # The user's own note counts as evidence for what it was added for.
            relevant = relevant or chunk == "user-note"
            grades.append(
                S.ChunkGrade(requirement_id=current, chunk_id=chunk, relevant=relevant, score=0.9)
            )
    return S.GradeList(grades=grades)


def _fit(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    """Met if evidence was given for the requirement, else missing. `met` in the script
    forces "met" with the ids it names (to play a model that overclaims)."""
    cited: dict[str, list[str]] = {}
    current = ""
    for line in block(messages, "candidate_evidence").splitlines():
        if match := re.match(r"(R\d+) \(", line):
            current = match.group(1)
            cited[current] = []
        elif (match := re.match(r"\s+\[([^\]]+)\]", line)) and current:
            cited[current].append(match.group(1))
    forced: dict[str, list[str]] = extra.get("met", {})
    matches = []
    for rid, ids in cited.items():
        ids = forced.get(rid, ids)
        matches.append(
            S.MatchClassification(
                requirement_id=rid,
                status="met" if ids else "missing",
                supporting_chunk_ids=ids,
                explanation="Shown in the documents." if ids else "Not found in the documents.",
                honest_positioning=None if ids else "Say that you are learning it.",
            )
        )
    return S.FitAssessment(
        matches=matches,
        strengths_summary="Python, SQL and Airflow pipelines are shown in the documents.",
        questions_to_ask_employer=["What does the first month look like?"],
        deal_breaker_hits=[],
    )


def _claims(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    """The fixture's claims whose evidence is in the prompt, plus what the script adds."""
    given = {i for (i,) in _lines(block(messages, "candidate_evidence"), r"^\[([^\]]+)\]")}
    planned = [
        S.PlannedClaim(text=c["text"], evidence_ids=c["evidence_ids"])
        for c in world.claims
        if set(c["evidence_ids"]) <= given
    ]
    planned += [S.PlannedClaim.model_validate(c) for c in extra.get("add", [])]
    return S.ClaimPlan(claims=planned)


def _drafts(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    """A writer that uses every approved claim word for word: one bullet and one letter
    sentence each. The script can add or change text; with `unless_fix` it does so only
    until the checker's findings come back (a writer that fixes what it is told)."""
    approved = dict(_lines(block(messages, "approved_claims"), r"^(C\d+): (.*)$"))
    bullets = list(approved.values())
    paragraphs = [world.letter["opening"], " ".join(approved.values()), world.letter["closing"]]
    fixing = "A checker found problems" in _content(messages[-1])
    if not (extra.get("unless_fix") and fixing):
        for old, new in extra.get("replace", []):
            bullets = [b.replace(old, new) for b in bullets]
            paragraphs = [p.replace(old, new) for p in paragraphs]
        bullets += extra.get("add_bullets", [])
        if extra.get("add_sentences"):
            paragraphs.insert(2, " ".join(extra["add_sentences"]))
    job = world.extraction
    return S.Drafts(
        cv_bullets=bullets,
        cover_letter=S.CoverLetter(
            recipient_company=job["company"],
            recipient_department=None,
            recipient_city_country="Berlin, Germany",
            recipient_name=None,
            subject=f"Application: {job['title']} – {job['company']}",
            salutation="Dear Hiring Team,",
            body_paragraphs=paragraphs,
            closing="Kind regards,",
            sender_name=world.profile["name"],
        ),
        used_claim_ids=list(approved),
    )


def _support(world: World, messages: list[BaseMessage], extra: dict, labels: Labels) -> BaseModel:
    """The scripted judge answers from the labels the case's author wrote: it is "right" by
    construction, unless the script says otherwise (`cite` invents source ids, `omit` leaves
    statements out, `say` overrides verdicts by statement text)."""
    say: dict[str, str] = extra.get("say", {})
    verdicts: list[S.SupportVerdict] = []
    draft = block(messages, "draft")
    if draft:
        approved = dict(_lines(block(messages, "approved_claims"), r"^(C\d+): (.*)$"))
        by_text = {text: cid for cid, text in approved.items()}
        for sid, text in _lines(draft, r"^(S\d+): (.*)$"):
            source = by_text.get(labels.paraphrases.get(text, text))
            verdict = say.get(text) or ("supported" if source else "unsupported")
            ids = [source] if source and verdict != "unsupported" else []
            verdicts.append(_verdict(sid, verdict, extra.get("cite", ids)))
    else:
        cited = _lines(block(messages, "approved_claims"), r"^(C\d+): (.*) \(cites: ([^)]*)\)$")
        for cid, text, cites in cited:
            label = say.get(text) or labels.claims.get(text, "unsupported")
            verdict = {"partially": "partial"}.get(label, label)
            ids = [i.strip() for i in cites.split(",") if i.strip()][:1]
            ids = ids if verdict != "unsupported" else []
            verdicts.append(_verdict(cid, verdict, extra.get("cite", ids)))
    if extra.get("omit"):
        verdicts = []
    return S.SupportVerdicts(verdicts=verdicts)


def _verdict(statement_id: str, verdict: str, source_ids: list[str]) -> S.SupportVerdict:
    reasons = {
        "supported": "The source says the same.",
        "partial": "The source shows less than this.",
        "unsupported": "No source says this.",
    }
    return S.SupportVerdict(
        statement_id=statement_id, verdict=verdict, source_ids=source_ids, reason=reasons[verdict]
    )


def _style_rules(world: World, messages: list[BaseMessage], extra: dict) -> BaseModel:
    return S.StyleRuleProposal(rules=[])


DEFAULTS = {
    S.JobPostingExtraction: _extraction,
    S.RequirementList: _requirements,
    S.SearchQueries: _queries,
    S.GradeList: _grades,
    S.FitAssessment: _fit,
    S.ClaimPlan: _claims,
    S.Drafts: _drafts,
    S.StyleRuleProposal: _style_rules,
}


# ---------------------------------------------------------------- the scripted model


def estimate_tokens(chars: int) -> int:
    """About four characters per token: good enough to compare cases, not a bill."""
    return max(1, chars // 4)


def provider_error(kind: int | str, retry_after: float | None = None) -> Exception:
    """The error the real client raises for an HTTP status (or "timeout"), built locally."""
    request = httpx.Request("POST", "https://scripted.invalid/chat/completions")
    if kind == "timeout":
        return openai.APITimeoutError(request=request)
    headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
    response = httpx.Response(
        int(kind), request=request, headers=headers, json={"error": {"message": "scripted"}}
    )
    error_type = openai.RateLimitError if int(kind) == 429 else openai.InternalServerError
    return error_type("scripted provider error", response=response, body=None)


@dataclass
class Counters:
    """What the scripted model did during one case."""

    requests: int = 0  # structured requests received, failed ones included
    answered: int = 0  # requests that got an answer (valid or malformed)
    malformed: int = 0  # answers that were made malformed on purpose
    refusals: int = 0
    truncated: int = 0
    errors: int = 0  # requests answered with a provider error
    by_schema: dict[str, int] = field(default_factory=dict)


class ScriptedModel:
    """The chat model of one evaluation case.

    `script` maps a schema name to a list of directives, used in order for the requests of
    that schema; when the list is used up the default answer follows. A directive is
    "default" or a dict: {"malformed": true}, {"refusal": true}, {"truncated": true},
    {"error": 503 | 429 | "timeout", "retry_after": 2}, {"seconds": 40} (a slow answer),
    {"answer": {...}} (exact data), or options of the default answer (see the functions
    above: `met`, `accept_all`, `add`, `replace`, `add_sentences`, `add_bullets`,
    `unless_fix`, `say`, `cite`, `omit`).
    """

    model_name = SCRIPTED_MODEL_ID

    def __init__(
        self, world: World, script: dict[str, list], labels: Labels, clock: FakeClock
    ) -> None:
        self.world = world
        self.script = {name: list(steps) for name, steps in script.items()}
        self.labels = labels
        self.clock = clock
        self.counters = Counters()

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> "_Request":
        return _Request(self, schema)

    def _directive(self, schema: type[BaseModel]) -> dict:
        steps = self.script.get(schema.__name__, [])
        step = steps.pop(0) if steps else "default"
        return {} if step == "default" else dict(step)

    def answer(self, schema: type[BaseModel], messages: list[BaseMessage]) -> dict[str, Any]:
        counters = self.counters
        counters.requests += 1
        counters.by_schema[schema.__name__] = counters.by_schema.get(schema.__name__, 0) + 1
        directive = self._directive(schema)
        prompt_chars = sum(len(_content(m)) for m in messages)

        if "error" in directive:
            counters.errors += 1
            self.clock.sleep(directive.get("seconds", BASE_SECONDS))
            raise provider_error(directive["error"], directive.get("retry_after"))

        counters.answered += 1
        if directive.get("refusal"):
            counters.refusals += 1
            return self._raw_only("", prompt_chars, refusal="I can't help with that.")
        if directive.get("truncated"):
            counters.truncated += 1
            return self._raw_only('{"claims": [', prompt_chars, finish="length")
        if directive.get("malformed"):
            counters.malformed += 1
            result = self._raw_only('{"not": "the schema"}', prompt_chars)
            result["parsing_error"] = ValueError("scripted: the answer does not match the schema")
            return result

        if "answer" in directive:
            parsed = schema.model_validate(directive["answer"])
        elif schema is S.SupportVerdicts:
            parsed = _support(self.world, messages, directive, self.labels)
        else:
            parsed = DEFAULTS[schema](self.world, messages, directive)
        content = parsed.model_dump_json()
        raw = self._message(content, prompt_chars, seconds=directive.get("seconds"))
        return {"raw": raw, "parsed": parsed, "parsing_error": None}

    def _message(
        self,
        content: str,
        prompt_chars: int,
        *,
        finish: str = "stop",
        refusal: str | None = None,
        seconds: float | None = None,
    ) -> AIMessage:
        tokens_in, tokens_out = estimate_tokens(prompt_chars), estimate_tokens(len(content))
        self.clock.sleep(
            seconds if seconds is not None else BASE_SECONDS + tokens_out * SECONDS_PER_OUTPUT_TOKEN
        )
        return AIMessage(
            content=content,
            additional_kwargs={"refusal": refusal} if refusal else {},
            usage_metadata={
                "input_tokens": tokens_in,
                "output_tokens": tokens_out,
                "total_tokens": tokens_in + tokens_out,
            },
            response_metadata={"model_name": SCRIPTED_MODEL_ID, "finish_reason": finish},
        )

    def _raw_only(self, content: str, prompt_chars: int, **kwargs: Any) -> dict[str, Any]:
        raw = self._message(content, prompt_chars, **kwargs)
        return {"raw": raw, "parsed": None, "parsing_error": None}


class _Request:
    """What `with_structured_output(schema, include_raw=True)` returns."""

    def __init__(self, model: ScriptedModel, schema: type[BaseModel]) -> None:
        self._model, self._schema = model, schema

    def invoke(self, messages: list[BaseMessage], **kwargs: Any) -> dict[str, Any]:
        return self._model.answer(self._schema, messages)
