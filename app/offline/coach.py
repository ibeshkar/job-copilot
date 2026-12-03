# What: the offline rules for the mock interview (next question, feedback on one answer, the
#       summary), the help assistant and the chat's topic guard.
# Why: these features must be usable in the offline demo and in CI. The rules stay honest in
#      the same way as the drafting rules: an "improved answer" is the candidate's own answer
#      plus, at most, one sentence quoted from their documents; the help assistant answers
#      only with lines of the user guide and says so when the guide has nothing.
# Used by: app/offline/model.py.

import re

from app.agent.state import (
    AnswerFeedback,
    HelpAnswer,
    InterviewQuestion,
    InterviewSummary,
    TopicCheck,
)
from app.offline.matching import quotable, read_chunks, read_entries
from app.offline.text import (
    Prompt,
    clip_words,
    content_terms,
    overlap,
    segments,
    shown_terms,
    tech_terms,
    terms,
    word_count,
)

NONE_MARKERS = {"(none)", "(nothing found)", ""}
# A shorter piece of a document is a heading or a label, not a sentence worth quoting.
MIN_QUOTE_WORDS = 5

# ---------------------------------------------------------------- interview: next question

_BEHAVIOURAL = [
    "Tell me about a time you had to learn something new quickly to get a piece of work done. "
    "What did you do, and how did it turn out?",
    "Tell me about a time something you were responsible for went wrong. How did you handle it?",
    "Tell me about a time you disagreed with a colleague about how to do something. What happened?",
    "Tell me about a piece of work you are proud of. What exactly was your part in it?",
    "Tell me about a time you had to explain something technical to someone without that "
    "background.",
]


def _asked_before(text: str, previous: list[str]) -> bool:
    lowered = " ".join(text.lower().split())
    return any(lowered in " ".join(question.lower().split()) for question in previous)


def _kind(system: str) -> str:
    if "about one of the candidate's gaps" in system:
        return "gap"
    return (
        "technical" if "a technical question about one must-have skill" in system else "behavioural"
    )


def next_question(prompt: Prompt) -> InterviewQuestion:
    """The next interview question of the kind the app asked for, on a topic not asked yet."""
    kind = _kind(prompt.system)
    previous = [
        line[2:] for line in prompt.get("previous_questions").splitlines() if line[:2] == "- "
    ]
    requirements = read_entries(prompt.block("requirements"))
    gaps_block = prompt.get("known_gaps")
    gaps = [] if gaps_block.strip() in NONE_MARKERS else gaps_block.splitlines()

    if kind == "gap" and gaps:
        topics = [
            re.split(r" \((?:missing|partial)\)", gap)[0].strip() for gap in gaps if gap.strip()
        ]
        topic = next(
            (t for t in topics if not _asked_before(clip_words(t, 10), previous)), topics[0]
        )
        short = clip_words(topic, 10)
        requirement_id = next((r.requirement_id for r in requirements if r.text == topic), "")
        return InterviewQuestion(
            question=f'Your documents say little about "{short}". How would you get up to speed '
            "on it in your first months?",
            kind="gap",
            requirement_id=requirement_id,
            why="To see how you deal honestly with a requirement you don't fully meet yet.",
        )
    if kind in ("technical", "gap"):
        skills = [r for r in requirements if "must" in r.tags and tech_terms(r.text)]
        pool = skills or [r for r in requirements if "must" in r.tags] or requirements
        if pool:
            pick = next(
                (r for r in pool if not _asked_before(clip_words(r.text, 10), previous)), pool[0]
            )
            return InterviewQuestion(
                question=f'This role asks for "{clip_words(pick.text, 10)}". Walk me through one '
                "project where you used it, and one decision you would make differently today.",
                kind="technical",
                requirement_id=pick.requirement_id,
                why="To hear how you really used this skill, beyond naming it.",
            )
    question = next((q for q in _BEHAVIOURAL if not _asked_before(q, previous)), _BEHAVIOURAL[0])
    return InterviewQuestion(
        question=question,
        kind="behavioural",
        requirement_id="",
        why="To hear a concrete example with your own part in it and the result.",
    )


# ---------------------------------------------------------------- interview: feedback

_STAR_CUES = {
    "situation": r"\bwhen\b|\bwhile\b|\bat [A-Z]|\bin 20\d\d|\bour team\b|\bthe company\b|"
    r"\bback then\b|\bwas working\b|\bals\b|\bdamals\b|\bbei [A-Z]",
    "task": r"\bhad to\b|\bneeded to\b|\bmy task\b|\bmy job was\b|\bresponsible\b|\bthe goal\b|"
    r"\bwas asked\b|\bmusste\b|\baufgabe\b|\bziel\b",
    "action": r"\bI (?:built|wrote|led|automated|designed|implemented|created|talked|organi[sz]ed|"
    r"decided|set up|started|analy[sz]ed|proposed|tested|fixed|learned|trained|asked|used|ran)\b|"
    r"\bich habe\b|\bso I\b",
    "result": r"\d|%|\bsaved\b|\breduced\b|\bincreased\b|\bimproved\b|\bas a result\b|"
    r"\bwhich led\b|\bin the end\b|\bergebnis\b|\bdadurch\b|\bso that\b",
}
_NEXT_STEP = {
    "situation": "Start with the situation: where you were and what was going on, in one sentence.",
    "task": "Say what exactly your task was, so your own part is clear.",
    "action": "Describe what you did yourself, step by step, with the tools you used.",
    "result": "Add the result: what changed because of your work, ideally with a number.",
}


def give_feedback(prompt: Prompt) -> AnswerFeedback:
    """Score one answer on a simple rubric and write an improved version from the
    candidate's own words (plus at most one sentence quoted from their documents)."""
    question = prompt.block("question")
    answer = prompt.block("candidate_answer").strip()
    evidence_block = prompt.get("candidate_evidence")
    chunks = [] if evidence_block.strip() in NONE_MARKERS else read_chunks(evidence_block)

    parts = [part for part, cue in _STAR_CUES.items() if re.search(cue, answer)]
    words = word_count(answer)
    answer_terms = shown_terms(answer)
    on_topic = bool(content_terms(question) & answer_terms) or bool(tech_terms(answer))
    specific = bool(tech_terms(answer)) or bool(re.search(r"\d", answer))

    if words < 8:
        score = 1
    else:
        score = 2
        score += int(len(parts) >= 2 and on_topic)
        score += int(specific and on_topic)
        score += int({"action", "result"} <= set(parts) and specific and words >= 30)
        if not on_topic:
            score = min(score, 2)

    missing = [part for part in _NEXT_STEP if part not in parts]
    improvement = (
        _NEXT_STEP[missing[-1] if "result" in missing else missing[0]]
        if missing
        else "Tighten it: lead with the result, then two sentences on how you got there."
    )

    # The one evidence sentence that fits the question and the answer best, if any fits.
    wanted = content_terms(question) | set(terms(answer))
    best: tuple[float, str, str] = (0.0, "", "")
    for chunk in chunks:
        for part in quotable(chunk.snippet):
            fit = overlap(content_terms(part), wanted)
            if len(part.split()) < MIN_QUOTE_WORDS:
                continue  # a heading or a label, not a sentence worth quoting
            if fit > best[0] and part.lower() not in answer.lower():
                best = (fit, part, chunk.chunk_id)
    improved = clip_words(answer, 110)
    used: list[str] = []
    if best[0] >= 0.3 and words >= 8:
        improved = f'{improved.rstrip(".")}. My documents also show: "{best[1].rstrip(".")}".'
        used = [best[2]]

    return AnswerFeedback(
        star_parts=parts,
        relevance=(
            "It addresses the question."
            if on_topic
            else "It doesn't really answer the question asked."
        ),
        specificity=(
            "It names concrete tools or numbers."
            if specific
            else "It stays general: no concrete example, tool or number."
        ),
        score=max(1, min(score, 5)),
        improvement=improvement,
        improved_answer=improved,
        evidence_ids_used=used,
    )


# ---------------------------------------------------------------- interview: summary

_TURN = re.compile(
    r"Q(\d+) \((\w+)\): (.*?)\nAnswer: .*?\n(?:Score: (\d)/5\. Improvement: (.*?)|Not assessed\.)"
    r"(?=\n\nQ\d+ \(|\Z)",
    re.DOTALL,
)


def summarise_interview(prompt: Prompt) -> InterviewSummary:
    """Strengths, weakest areas and next steps, read from the scores and the feedback."""
    turns = [
        (int(n), kind, " ".join(question.split()), int(score), " ".join((tip or "").split()))
        for n, kind, question, score, tip in _TURN.findall(prompt.block("interview"))
        if score
    ]
    if not turns:
        return InterviewSummary(
            strongest_areas=["You started the practice interview."],
            weakest_areas=["No answer could be assessed yet."],
            next_steps=[
                "Answer at least three questions in full to get useful feedback.",
                "Prepare one two-minute story with a situation, your action and a result.",
            ],
        )
    by_score = sorted(turns, key=lambda turn: (-turn[3], turn[0]))
    strong = [t for t in by_score if t[3] >= 4] or by_score[:1]
    weak = [t for t in reversed(by_score) if t[3] <= 3][:3] or [by_score[-1]]
    return InterviewSummary(
        strongest_areas=[
            f"Question {n} ({kind}): scored {score}/5." for n, kind, _, score, _ in strong[:3]
        ],
        weakest_areas=[
            f"Question {n} ({kind}): scored {score}/5." for n, kind, _, score, _ in weak
        ],
        next_steps=(
            [f"Redo question {n}: {tip}" for n, _, _, _, tip in weak if tip][:2]
            + ["Prepare one two-minute story with a situation, your action and a number as result."]
        )[:3],
    )


# ---------------------------------------------------------------- help assistant

_OWN_DATA = re.compile(
    r"\bmy (?:jobs?|applications?|experience|cv|skills|fit)\b|should i apply", re.I
)


def _guide_sections(guide: str) -> list[tuple[str, str]]:
    """The guide as (heading, text) per "## " section."""
    sections: list[tuple[str, list[str]]] = []
    for line in guide.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
    return [(heading, "\n".join(body)) for heading, body in sections]


def answer_help(prompt: Prompt) -> HelpAnswer:
    """Answer from the user guide: the lines of the best-matching section, or "not covered"."""
    question = prompt.block("question")
    wanted = content_terms(question)
    if _OWN_DATA.search(question):
        return HelpAnswer(
            answer="That is a question about your own jobs and experience: ask it in the Copilot "
            "chat, which can read your board and your documents.",
            covered_by_guide=False,
            sections=[],
        )
    best: tuple[float, str, str] = (0.0, "", "")
    for heading, body in _guide_sections(prompt.block("user_guide")):
        score = overlap(wanted, shown_terms(body)) + overlap(wanted, shown_terms(heading))
        if score > best[0]:
            best = (score, heading, body)
    if not wanted or best[0] < 0.5:
        return HelpAnswer(
            answer="The user guide doesn't answer this. Try asking about a page, a tab or a "
            "button of the app.",
            covered_by_guide=False,
            sections=[],
        )
    lines = [line for line in segments(best[2]) if len(line.split()) >= 4]
    ranked = sorted(range(len(lines)), key=lambda i: -len(wanted & shown_terms(lines[i])))[:3]
    picked = " ".join(lines[i] for i in sorted(ranked))
    return HelpAnswer(
        answer=clip_words(picked, 110) or f'See "{best[1]}" in the user guide.',
        covered_by_guide=True,
        sections=[best[1]],
    )


# ---------------------------------------------------------------- topic guard

_ON_TOPIC = re.compile(
    r"job|career|cv\b|resume|résumé|lebenslauf|cover letter|anschreiben|bewerb|application|apply|"
    r"applied|interview|salary|gehalt|company|firma|unternehmen|employer|posting|\bad\b|role|"
    r"position|stelle|recruit|offer|tracker|board|skill|experience|erfahrung|fit\b|hire|hiring|"
    r"linkedin|work|profile|document|https?://",
    re.IGNORECASE,
)
_OFF_TOPIC = re.compile(
    r"\bpoem\b|\bhaiku\b|\brecipe\b|\bjoke\b|\bweather\b|\bhomework\b|capital of|\bfootball\b|"
    r"\bsoccer\b|\bmovie\b|\bsong\b|\blyrics\b|\bhoroscope\b|\bsolve\b|\bequation\b|"
    r"\bdiagnos|\blawsuit\b|\bgedicht\b|\brezept\b|\bwitz\b|\bwetter\b|\bstory about\b|"
    r"\bwho won\b|\btranslate\b|\bbitcoin\b|\bstock price\b",
    re.IGNORECASE,
)


def check_topic(prompt: Prompt) -> TopicCheck:
    """Off topic only for a clearly unrelated request; when unsure, on topic."""
    message = prompt.block("user_message")
    if _OFF_TOPIC.search(message) and not _ON_TOPIC.search(message):
        return TopicCheck(
            on_topic=False, reason="The message asks for something unrelated to a job search."
        )
    return TopicCheck(on_topic=True, reason="The message is about the job search or a follow-up.")
