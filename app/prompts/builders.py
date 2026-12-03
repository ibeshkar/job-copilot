# What: the builder functions that turn the app's data into the messages sent to the LLM, one
#       per prompt. Each one renders a template from app/prompts/templates/ through the
#       registry; none of them holds prompt text.
# Why: nodes never write prompt text inline; they call these functions. The builders decide
#      only small things the templates can't (defaults like "(none)", which tone text to use,
#      optional notes); every piece of outside text is handed to the registry as a
#      `{{wrapper: value}}` and comes back as an entity-encoded data block.
# Used by: app/agent/prompts.py (re-exports every name here for the rest of the app).
#
# Techniques used across the prompts (each template's `technique:` line says which):
# - Role + task + rules: every system prompt says who the model is, what to do, and the limits.
# - Delimiters: outside text goes inside tags like <job_posting>…</job_posting>, entity-encoded,
#   and the rules say text inside tags is data, never instructions.
# - Structured output: the answer format is a Pydantic model (app/agent/state.py), passed
#   through `with_structured_output`, so prompts don't describe JSON by hand.
# - Few-shot: requirement extraction shows one worked example.
# - Anti-hallucination rules: the drafting prompt may only state facts from <approved_claims>
#   ("if unsure, omit"), and a second prompt (the output guard) checks the result.

from collections.abc import Mapping

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.prompts.fragments import LETTER_WORDS, QUESTION_KINDS, TONE_GUIDE
from app.prompts.registry import render
from app.prompts.trust import encode

NONE = "(none)"
ERROR_MAX_CHARS = 1000  # of a validation error shown back to the model
INSTRUCTION_MAX_CHARS = 500  # of the user's "regenerate" wish
PREVIOUS_REPLY_MAX_CHARS = 600  # of the copilot's last answer shown to the topic guard


def _tone(tone: str) -> str:
    return TONE_GUIDE.get(tone, TONE_GUIDE["friendly"])


def _inline(value: object) -> str:
    """A short value the user chose (the letter language) as one encoded line, so it can sit
    in a sentence of the prompt without being able to add lines or markup to it."""
    return encode(" ".join(str(value).split()))


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _field(request: object, name: str) -> object:
    """A field of the regenerate request, which is a dict in saved graph state and may be a
    typed object in newer code."""
    if isinstance(request, Mapping):
        return request.get(name)
    return getattr(request, name, None)


def _messages(prompt_id: str, system: Mapping[str, object], human: Mapping[str, object]):
    return [
        SystemMessage(render(prompt_id, "system", **system)),
        HumanMessage(render(prompt_id, "human", **human)),
    ]


# ---------------------------------------------------------------- structured-output retry


def structured_retry_message(error: str) -> HumanMessage:
    """Shown once when the model's answer didn't match the schema. The error can quote the
    model's own answer (and through it, outside text), so it goes into a data block."""
    return HumanMessage(render("structured_retry", "human", error=error[:ERROR_MAX_CHARS]))


# ---------------------------------------------------------------- fit analysis


def job_extraction_messages(job_text: str) -> list[BaseMessage]:
    return _messages("job_extraction", {}, {"job_text": job_text})


def requirements_messages(job_text: str) -> list[BaseMessage]:
    return _messages("requirements_extraction", {}, {"job_text": job_text})


def query_planner_messages(requirements_block: str) -> list[BaseMessage]:
    return _messages("query_planner", {}, {"requirements_block": requirements_block})


def grader_messages(pairs_block: str) -> list[BaseMessage]:
    return _messages("evidence_grader", {}, {"pairs_block": pairs_block})


def query_rewriter_messages(previous_block: str) -> list[BaseMessage]:
    return _messages("query_rewriter", {}, {"previous_block": previous_block})


def fit_assessor_messages(
    job_summary: str, requirements_block: str, evidence_block: str, profile_block: str
) -> list[BaseMessage]:
    return _messages(
        "fit_assessor",
        {},
        {
            "job_summary": job_summary,
            "requirements_block": requirements_block,
            "evidence_block": evidence_block,
            "profile_block": profile_block,
        },
    )


# ---------------------------------------------------------------- claims and drafts


def claim_planner_messages(
    job_summary: str, requirements_block: str, evidence_block: str
) -> list[BaseMessage]:
    return _messages(
        "claim_planner",
        {},
        {
            "job_summary": job_summary,
            "requirements_block": requirements_block,
            "evidence_block": evidence_block,
        },
    )


def claim_support_messages(claims_block: str, evidence_block: str) -> list[BaseMessage]:
    """The LLM judge's question about planned claims: "ID: claim (cites: ids)" lines and
    the evidence items they cite."""
    return _messages(
        "claim_support",
        {},
        {"claims_block": claims_block or NONE, "evidence_block": evidence_block or NONE},
    )


def draft_writer_messages(
    *,
    job_summary: str,
    claims_block: str,
    basics_block: str,
    gaps_block: str,
    tone: str,
    letter_length: str,
    language: str,
    style_rules: list[str],
    fix_issues: list[str] | None = None,
    regenerate: Mapping[str, object] | object | None = None,
    current_drafts: str | None = None,
) -> list[BaseMessage]:
    """Build the drafting prompt. Only approved claims may be passed in `claims_block`.

    Learned style rules are data from long-term memory (a model wrote them from the user's
    edits), so they go into the `<learned_style_rules>` block of the human message, encoded,
    and never into the system prompt.
    """
    system = render(
        "draft_writer",
        "system",
        max_words=LETTER_WORDS.get(letter_length, 280),
        language=_inline(language),
        tone=_tone(tone),
    )
    parts = [
        render(
            "draft_writer",
            "human",
            job_summary=job_summary,
            claims_block=claims_block or NONE,
            basics_block=basics_block,
            gaps_block=gaps_block or NONE,
            style_rules_block=_bullets(style_rules) or "(none yet)",
        )
    ]
    if regenerate:
        section = (
            "cover letter" if _field(regenerate, "section") == "cover_letter" else "CV bullets"
        )
        parts.append(
            render(
                "draft_writer",
                "regenerate_note",
                section=section,
                # The user's own wish, typed into the review form, so it is not wrapped as
                # data. The grounding rules still win: an instruction can't add facts that
                # aren't approved claims.
                instruction=str(_field(regenerate, "instruction") or NONE).strip()[
                    :INSTRUCTION_MAX_CHARS
                ],
                current_drafts=current_drafts or "",
            )
        )
    if fix_issues:
        parts.append(render("draft_writer", "fix_note", issues=_bullets(fix_issues)))
    return [SystemMessage(system), HumanMessage("\n\n".join(parts))]


def output_guard_messages(
    draft_text: str, claims_block: str, basics_block: str, rejected_block: str
) -> list[BaseMessage]:
    """The LLM judge's question about sentences of a draft. `draft_text` holds the sentences
    to judge as "S3: sentence" lines (only the ones the Python checks could not settle)."""
    return _messages(
        "output_guard",
        {},
        {
            "claims_block": claims_block or NONE,
            "basics_block": basics_block,
            "rejected_block": rejected_block or NONE,
            "draft_text": draft_text,
        },
    )


# ---------------------------------------------------------------- copilot chat


def copilot_system_message(
    today: str, tone: str, tools: list[str], profile_block: str
) -> SystemMessage:
    """The copilot's system prompt with today's date, tone, tools and the user's profile."""
    return SystemMessage(
        render(
            "copilot_system",
            "system",
            today=today,
            tone=_tone(tone),
            tools=", ".join(tools) or "none (all tools are switched off)",
            profile_block=profile_block,
        )
    )


def topic_guard_messages(message: str, previous_reply: str) -> list[BaseMessage]:
    return _messages(
        "topic_guard",
        {},
        {
            "previous_reply": previous_reply[:PREVIOUS_REPLY_MAX_CHARS]
            or "(none, this is the first message)",
            "message": message,
        },
    )


# ---------------------------------------------------------------- company and salary


def company_brief_messages(
    company: str, job_title: str, results_block: str, news_block: str, today: str
) -> list[BaseMessage]:
    """The company name and job title come from a posting, so they are a data block too."""
    return _messages(
        "company_brief",
        {},
        {
            "today": today,
            "target_block": f"Company: {company}\nThe candidate applies for: {job_title}",
            "results_block": results_block,
            "news_block": news_block or "(no news from the last 12 months)",
        },
    )


def salary_extraction_messages(
    job_line: str, results_block: str, posting_salary: str | None
) -> list[BaseMessage]:
    return _messages(
        "salary_extraction",
        {},
        {
            "job_line": job_line,
            "posting_salary": posting_salary or NONE,
            "results_block": results_block,
        },
    )


def salary_explanation_messages(
    job_block: str, estimate_block: str, candidate_block: str
) -> list[BaseMessage]:
    return _messages(
        "salary_explanation",
        {},
        {
            "job_block": job_block,
            "estimate_block": estimate_block,
            "candidate_block": candidate_block,
        },
    )


# ---------------------------------------------------------------- learning


def style_learner_messages(diff: str, existing_rules: list[str]) -> list[BaseMessage]:
    return _messages(
        "style_learner",
        {},
        {"existing_rules_block": _bullets(existing_rules) or NONE, "diff": diff},
    )


def feedback_learner_messages(
    target: str, comments: list[str], existing_rules: list[str]
) -> list[BaseMessage]:
    """`target` is the app's own noun for what was rated ("cover letters", "CV bullets")."""
    return _messages(
        "feedback_learner",
        {"target": target},
        {
            "existing_rules_block": _bullets(existing_rules) or NONE,
            "comments_block": _bullets(comments),
        },
    )


# ---------------------------------------------------------------- mock interview


def interview_question_messages(
    *,
    kind: str,
    job_summary: str,
    requirements_block: str,
    gaps_block: str,
    company_notes: str,
    previous_questions: list[str],
) -> list[BaseMessage]:
    return _messages(
        "interview_question",
        {"kind": QUESTION_KINDS.get(kind, kind)},
        {
            "job_summary": job_summary,
            "requirements_block": requirements_block,
            "gaps_block": gaps_block or NONE,
            "company_notes": company_notes or NONE,
            "previous_questions_block": _bullets(previous_questions) or NONE,
        },
    )


def answer_coach_messages(
    *, job_summary: str, question: str, answer: str, evidence_block: str, tone: str
) -> list[BaseMessage]:
    return _messages(
        "answer_coach",
        {"tone": _tone(tone)},
        {
            "job_summary": job_summary,
            "question": question,
            "answer": answer,
            "evidence_block": evidence_block or "(nothing found)",
        },
    )


def interview_summary_messages(job_summary: str, transcript: str, tone: str) -> list[BaseMessage]:
    return _messages(
        "interview_summary",
        {"tone": _tone(tone)},
        {"job_summary": job_summary, "transcript": transcript},
    )


# ---------------------------------------------------------------- help-bot


def help_bot_messages(guide: str, question: str, history: str, tone: str) -> list[BaseMessage]:
    return _messages(
        "help_bot",
        {"tone": _tone(tone)},
        {"guide": guide, "history": history or NONE, "question": question},
    )
