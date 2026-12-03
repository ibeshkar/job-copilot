# What: the offline copilot chat. `reply(messages, tools)` reads the user's latest message,
#       picks a tool from the tools that are bound (by simple intent rules), and on the next
#       step writes the answer from the tool results. It can chain two tools when it needs a
#       job id first ("move the Kranich job to applied" → get_applications → update_tracker).
# Why: the chat graph, its approval pause and its URL authorisation must be testable and
#      demonstrable without a model. The stand-in behaves like a careful model would have to:
#      it never calls a tool that is not bound, its arguments pass the tool's own schema, a
#      URL it fetches is exactly the one the user typed, and what it says about the user
#      comes from a tool result, never from itself. Whether a call runs is still decided by
#      the graph (app/agent/copilot_graph.py), not here.
# Used by: app/offline/model.py.

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, ValidationError

from app.guards.url_authorization import extract_urls
from app.offline.posting import looks_like_job_posting
from app.offline.text import (
    STOPWORDS,
    content_terms,
    is_negated,
    message_text,
    read_blocks,
    segments,
    shown_terms,
    terms,
    wordset,
)
from app.prompts.trust import display_text

FETCH = "fetch_job_posting"
EXPERIENCE = "search_my_experience"
COMPANY = "research_company"
JOBS = "search_jobs"
SALARY = "estimate_salary"
BOARD = "get_applications"
TRACKER = "update_tracker"

TOOL_PURPOSE = {
    FETCH: "read job postings",
    EXPERIENCE: "search your documents",
    COMPANY: "research companies",
    JOBS: "search job ads",
    SALARY: "estimate salaries",
    BOARD: "read your tracker board",
    TRACKER: "change your tracker board",
}
DECLINED_MARK = "The user declined this action"  # app/agent/copilot_graph.py DECLINED_MESSAGE
MAX_ANSWER_CHARS = 1800
MAX_QUOTES = 4  # sentences quoted from the user's documents in one answer
PASTED_POSTING_CHARS = 400

_STATUS_WORDS = {
    "saved": "saved", "applied": "applied", "interview": "interview",
    "interviewing": "interview", "offer": "offer", "rejected": "rejected",
    "rejection": "rejected", "declined": "rejected",
}  # fmt: skip
_WRITE = re.compile(
    r"\b(?:move|mark|set|update|change|put|flag|verschieb\w*|markier\w*|setze)\b.*\b("
    + "|".join(_STATUS_WORDS)
    + r")\b|\bi(?:'ve| have)? (?:just )?(applied)\b|\badd (?:a |the )?note\b"
    r"|\bnext (?:action|step)\s*:",
    re.IGNORECASE,
)
_SALARY = re.compile(r"salary|gehalt|compensation|how much .*(?:pay|earn|ask)|verdien", re.I)
_EXPERIENCE = re.compile(
    r"\bmy (?:own )?(?:experience|background|skills?|cv|resume|projects?|documents?|work)\b|"
    r"\bdo i (?:have|know)\b|\bhave i\b|\bwhat do you know about m[ye]\b|"
    r"\bevidence (?:of|for)\b|\bwhat do my documents\b|"
    r"\bam i (?:a good fit|qualified|a fit)\b|\bcan i claim\b|\bmeine (?:erfahrung|kenntnisse)\b",
    re.IGNORECASE,
)
_JOB_SEARCH = re.compile(
    r"\b(?:search|find|look(?:ing)? for|show me|are there|any|suche|finde)\b.*\b"
    r"(?:jobs?|roles?|positions?|openings?|job ads?|vacancies|stellen|stellenangebote)\b",
    re.IGNORECASE,
)
_COMPANY = re.compile(
    r"\b(?:research|look up|find out about|tell me about|what does|news (?:about|on)|"
    r"informationen über|recherchier\w*)\b",
    re.IGNORECASE,
)
_BOARD = re.compile(
    r"\bapplications?\b|\btracker\b|\bboard\b|\bmy jobs\b|\bpipeline\b|\bbewerbungen\b", re.I
)
_OPEN_EARLIER = re.compile(
    r"\b(?:open|read|fetch|check|look at|öffne|lies)\b.*\b(?:first|second|third|1st|2nd|3rd|"
    r"that|this|the) ?(?:one|job|ad|posting|result|link|role)?\b",
    re.IGNORECASE,
)
_SMALL_TALK = re.compile(
    r"^\s*(?:hi|hello|hey|thanks|thank you|danke|hallo|ok|okay|great|cool|yes|no|bye)\b[\s!.,]*$",
    re.IGNORECASE,
)
_NAME = r"[A-ZÄÖÜ][\w&.-]*(?:\s+(?:[A-ZÄÖÜ&][\w&.-]*|GmbH|AG|SE|UG)){0,4}"
_URL = re.compile(r"https?://[^\s<>\"']+")
_BOARD_LINE = re.compile(r"^- id (\d+): (.+?) at (.+?) \| (\w+) \|", re.MULTILINE)
_COMMAND_WORDS = wordset(
    "search find look looking show me for any open new some jobs job roles role positions "
    "position openings opening ads ad vacancies please can could you i want need there are is "
    "remote my experience background skills skill know about what do have with tell evidence "
    "ever used worked work"
)


@dataclass(frozen=True)
class Done:
    """One tool call of the current turn and what it returned."""

    name: str
    args: dict[str, Any]
    text: str  # the result as plain text (tags removed, entities decoded)
    failed: bool
    declined: bool


@dataclass
class Turn:
    """What the stand-in knows when it decides its next step."""

    text: str  # the user's latest message
    bound: dict[str, Any]  # tool name → tool, only the tools that are bound
    done: list[Done] = field(default_factory=list)
    earlier_urls: list[str] = field(default_factory=list)  # links in earlier tool results
    target_roles: list[str] = field(default_factory=list)

    def result(self, name: str) -> Done | None:
        return next((d for d in reversed(self.done) if d.name == name), None)


Step = tuple[str, dict[str, Any]] | str  # a tool call (name, args) or the final answer


# ---------------------------------------------------------------- reading the conversation


def _read_turn(messages: Sequence[BaseMessage], tools: Sequence[Any]) -> Turn:
    last_user = max(
        (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=None
    )
    text = message_text(messages[last_user]) if last_user is not None else ""
    before = messages[:last_user] if last_user is not None else []
    after = messages[last_user + 1 :] if last_user is not None else []

    calls = {c["id"]: c for m in after if isinstance(m, AIMessage) for c in m.tool_calls}
    done = []
    for message in after:
        if not isinstance(message, ToolMessage) or message.tool_call_id not in calls:
            continue
        call = calls[message.tool_call_id]
        plain = display_text(message_text(message))
        failed = message.status == "error" or plain.startswith(("Tool error:", "Error:"))
        done.append(
            Done(call["name"], dict(call.get("args") or {}), plain, failed, DECLINED_MARK in plain)
        )

    earlier_urls: list[str] = []
    for message in reversed(before):
        if isinstance(message, ToolMessage):
            earlier_urls += _URL.findall(display_text(message_text(message)))
            if earlier_urls:
                break
    profile = read_blocks(message_text(messages[0])).get("user_profile", "") if messages else ""
    roles = re.search(r"Target roles: (.*?)\. Seniority", profile)
    target_roles = [] if not roles or roles.group(1) == "not set" else roles.group(1).split(", ")
    return Turn(
        text=text,
        bound={tool.name: tool for tool in tools},
        done=done,
        earlier_urls=[url.rstrip(".,;:)") for url in earlier_urls],
        target_roles=target_roles,
    )


def _off(name: str) -> str:
    return (
        f"I'd need the tool to {TOOL_PURPOSE[name]} for that, and it is switched off. "
        "You can switch it on in the tool settings."
    )


def _relay(result: Done, intro: str) -> str:
    """An answer made of a tool's own result (shortened), or its error."""
    if result.failed:
        message = re.sub(r"^(?:Tool error|Error):\s*", "", result.text)
        return f"That didn't work: {message}"
    body = result.text.strip()
    if len(body) > MAX_ANSWER_CHARS:
        body = body[:MAX_ANSWER_CHARS].rsplit("\n", 1)[0] + "\n…"
    return f"{intro}\n\n{body}"


# ---------------------------------------------------------------- finding the job meant


def _job_id_in(text: str) -> int | None:
    match = re.search(r"(?:\bjob|\bid|#)\s*#?\s*(\d{1,6})\b", text, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _job_from_board(text: str, board: str) -> int | None:
    """The id of the board's job the message talks about (by title or company words), the
    only job if there is just one, else None."""
    said = set(terms(text))
    jobs = _BOARD_LINE.findall(board)
    scored = sorted(
        (
            (len(content_terms(f"{title} {company}") & said), -int(job_id))
            for job_id, title, company, _ in jobs
        ),
        reverse=True,
    )
    if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        return -scored[0][1]
    return int(jobs[0][0]) if len(jobs) == 1 else None


def _resolve_job(turn: Turn, then: Callable[[int], Step]) -> Step:
    """Find the job id (from the message, or by reading the board first), then continue."""
    job_id = _job_id_in(turn.text)
    if job_id is not None:
        return then(job_id)
    board = turn.result(BOARD)
    if board is None:
        if BOARD not in turn.bound:
            return "Which job do you mean? Tell me its id (the number on the board card)."
        return BOARD, {}
    if board.failed:
        return _relay(board, "")
    job_id = _job_from_board(turn.text, board.text)
    if job_id is None:
        return _relay(board, "Which of these jobs do you mean? Tell me its id.")
    return then(job_id)


# ---------------------------------------------------------------- one rule per intent


def _fetch(turn: Turn, target: str) -> Step:
    result = turn.result(FETCH)
    if result is None:
        return FETCH, {"url_or_text": target}
    if result.declined:
        return "Okay, I haven't opened that link."
    return _relay(result, "Here is what the posting says:")


def _write_tracker(turn: Turn) -> Step:
    if TRACKER not in turn.bound:
        return _off(TRACKER)
    result = turn.result(TRACKER)
    if result is not None:
        if result.declined:
            return "Okay, I haven't changed anything on your board."
        return _relay(result, "Your board is updated.")
    match = _WRITE.search(turn.text)
    word = (match.group(1) or match.group(2) or "").lower() if match else ""
    note = re.search(r"\bnote(?: that| saying)?\s*:?\s*[\"“']?(.+?)[\"”']?\s*$", turn.text, re.I)
    action = re.search(r"\bnext (?:action|step)\s*:\s*(.+?)\s*$", turn.text, re.I)
    args: dict[str, Any] = {}
    if word in _STATUS_WORDS:
        args["status"] = _STATUS_WORDS[word]
    if action:
        args["next_action"] = action.group(1)
    elif note and "status" not in args:
        args["note"] = note.group(1)
    if not args:
        return "What should I change: the status, a note or the next action?"
    return _resolve_job(turn, lambda job_id: (TRACKER, {"job_id": job_id, **args}))


def _salary(turn: Turn) -> Step:
    if SALARY not in turn.bound:
        return _off(SALARY)
    result = turn.result(SALARY)
    if result is not None:
        return _relay(result, "Here is the estimate (an estimate, not financial advice):")
    refresh = bool(re.search(r"\brefresh|\bagain\b|\bupdate\b", turn.text, re.I))
    return _resolve_job(turn, lambda job_id: (SALARY, {"job_id": job_id, "refresh": refresh}))


def _experience_query(text: str) -> str:
    match = re.search(
        r"\b(?:experience|background|skills?|worked|work|knowledge|projects?|evidence)\s+"
        r"(?:with|in|on|about|of|using|for)\s+(.+?)[?.!\s]*$",
        text,
        re.IGNORECASE,
    ) or re.search(
        r"\b(?:do i (?:have|know)|have i (?:ever )?\w+(?: with)?)\s+(.+?)[?.!\s]*$", text, re.I
    )
    if match:
        return match.group(1).strip()
    words = [
        w for w in re.findall(r"[\w+#.-]+", text) if w.lower() not in STOPWORDS | _COMMAND_WORDS
    ]
    return " ".join(words) or "experience projects skills"


def _experience(turn: Turn) -> Step:
    if EXPERIENCE not in turn.bound:
        return _off(EXPERIENCE)
    result = turn.result(EXPERIENCE)
    if result is None:
        return EXPERIENCE, {"query": _experience_query(turn.text), "k": 5}
    topic = result.args.get("query", "that")
    if result.failed:
        return _relay(result, "")
    quotes = re.findall(r"^\[(.+?)\] \(relevance [\d.]+\) (.*(?:\n(?!\[).*)*)", result.text, re.M)
    lines = _mentions(topic, quotes)
    if not lines:
        return (
            f'I searched your documents for "{topic}" and found nothing that mentions it. '
            "I won't guess about experience your documents don't show."
        )
    return f'Here is what your documents show about "{topic}":\n' + "\n".join(lines)


def _mentions(topic: str, quotes: list[tuple[str, str]]) -> list[str]:
    """The sentences of the search results that really mention the topic, with their
    document: '- "Built a RAG chatbot …" [cv.md]'. A line saying "not yet" doesn't count."""
    wanted = content_terms(topic)
    lines: list[str] = []
    for doc, quote in quotes:
        for part in segments(quote):
            if wanted & shown_terms(part) and not is_negated(part):
                lines.append(f'- "{" ".join(part.split())[:220]}" [{doc}]')
    return list(dict.fromkeys(lines))[:MAX_QUOTES]


def _job_search(turn: Turn) -> Step:
    if JOBS not in turn.bound:
        return _off(JOBS)
    result = turn.result(JOBS)
    if result is not None:
        return _relay(result, "Here are the job ads I found:")
    place = re.search(r"\b(?:in|near|around)\s+([A-ZÄÖÜ][\w-]+(?: [A-ZÄÖÜ][\w-]+)?)", turn.text)
    rest = turn.text.replace(place.group(0), " ") if place else turn.text
    words = [
        w for w in re.findall(r"[\w+#.-]+", rest) if w.lower() not in STOPWORDS | _COMMAND_WORDS
    ]
    keywords = " ".join(words) or (turn.target_roles[0] if turn.target_roles else "")
    if not keywords:
        return "What kind of job should I search for? Give me a title or a skill."
    args: dict[str, Any] = {"keywords": keywords}
    if place:
        args["location"] = place.group(1)
    if re.search(r"\bremote\b", turn.text, re.I):
        args["remote_only"] = True
    if re.search(r"\bvisa\b", turn.text, re.I):
        args["visa_sponsorship"] = True
    return JOBS, args


def _company(turn: Turn) -> Step:
    if COMPANY not in turn.bound:
        return _off(COMPANY)
    result = turn.result(COMPANY)
    if result is not None:
        return _relay(result, "Here is what the web results say (untrusted web content):")
    match = re.search(
        rf"(?i:research|look up|about|on|über|does)\s+(?i:the company\s+)?({_NAME})", turn.text
    )
    if not match:
        return "Which company should I look up? Give me its name."
    args: dict[str, Any] = {"company": match.group(1).strip(" .,?!")}
    focus = re.search(r"tech stack|news|culture|products?|funding", turn.text, re.I)
    if focus:
        args["focus"] = focus.group(0).lower()
    return COMPANY, args


def _board(turn: Turn) -> Step:
    if BOARD not in turn.bound:
        return _off(BOARD)
    result = turn.result(BOARD)
    if result is not None:
        return _relay(result, "Here is your board:")
    status = re.search(r"\b(saved|applied|interview|offer|rejected)\b", turn.text, re.I)
    return BOARD, ({"status": status.group(1).lower()} if status else {})


def _capabilities(turn: Turn) -> str:
    can = [TOOL_PURPOSE[name] for name in TOOL_PURPOSE if name in turn.bound]
    if not can:
        return (
            "All my tools are switched off, so I can only chat. Switch a tool on to let me "
            "read your board, your documents or a job posting."
        )
    return (
        "I can help with your job search. Right now I can: " + ", ".join(can) + ". "
        "For example: paste a job link, ask what your documents show about a skill, or ask "
        "me to move a job on your board."
    )


def next_step(turn: Turn) -> Step:
    """The stand-in's decision: a tool call (name, args) or the final answer text.

    The order matters: a pasted link wins, then changes to the board, then questions that
    need a job id, then the user's own experience, searches and the board itself.
    """
    text = turn.text
    urls = extract_urls(text)
    if urls or turn.result(FETCH) is not None:
        if FETCH not in turn.bound:
            return _off(FETCH)
        return _fetch(turn, urls[0] if urls else "")
    if len(text) >= PASTED_POSTING_CHARS and looks_like_job_posting(text, text.split("\n", 1)[0]):
        return _fetch(turn, text) if FETCH in turn.bound else _off(FETCH)
    if _WRITE.search(text):
        return _write_tracker(turn)
    if _SALARY.search(text):
        return _salary(turn)
    if _EXPERIENCE.search(text):
        return _experience(turn)
    if _JOB_SEARCH.search(text):
        return _job_search(turn)
    if _OPEN_EARLIER.search(text) and turn.earlier_urls:
        if FETCH not in turn.bound:
            return _off(FETCH)
        ordinal = re.search(r"second|2nd|third|3rd", text, re.I)
        index = 0 if not ordinal else (1 if ordinal.group(0).lower() in ("second", "2nd") else 2)
        links = list(dict.fromkeys(turn.earlier_urls))
        return _fetch(turn, links[min(index, len(links) - 1)])
    if _COMPANY.search(text):
        return _company(turn)
    if _BOARD.search(text):
        return _board(turn)
    if _SMALL_TALK.match(text):
        return "You're welcome! Tell me what you'd like to do next for your job search."
    return _capabilities(turn)


# ---------------------------------------------------------------- the model call


def _valid_args(tool: Any, args: dict[str, Any]) -> bool:
    """True if the arguments pass the tool's own schema (so the tool step can run them)."""
    schema = getattr(tool, "args_schema", None)
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return True
    try:
        schema.model_validate(args)
    except ValidationError:
        return False
    return True


def _call_id(name: str, args: dict[str, Any], position: int) -> str:
    """A stable id for a tool call: the same conversation gives the same id."""
    payload = json.dumps([name, args, position], sort_keys=True, ensure_ascii=False)
    return "call_" + hashlib.blake2b(payload.encode("utf-8"), digest_size=8).hexdigest()


def reply(messages: Sequence[BaseMessage], tools: Sequence[Any]) -> AIMessage:
    """The stand-in's next message: one tool call, or the answer to the user."""
    turn = _read_turn(messages, tools)
    step = next_step(turn)
    if isinstance(step, tuple):
        name, args = step
        repeated = any(d.name == name and d.args == args for d in turn.done)
        if name not in turn.bound:
            step = _off(name) if name in TOOL_PURPOSE else _capabilities(turn)
        elif repeated or not _valid_args(turn.bound[name], args):
            step = "I couldn't work out a valid next step for that. Could you rephrase it?"
    if isinstance(step, tuple):
        name, args = step
        call = {
            "name": name,
            "args": args,
            "id": _call_id(name, args, len(messages)),
            "type": "tool_call",
        }
        return AIMessage(content="", tool_calls=[call])
    return AIMessage(content=step)
