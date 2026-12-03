# What: the stable import path for everything prompt-related the rest of the app uses: the
#       message builders (`job_extraction_messages(...)` …), `wrap`, the tool descriptions,
#       the tone guide and the prompt release label.
# Why: the prompt text itself now lives in reviewable template files with ids and
#      content-derived versions (app/prompts/, docs/PROMPTS.md). Nodes, tools and services
#      keep importing from here, so moving the text changed no caller.
# Used by: app/agent/llm.py (structured-output retry), app/agent/nodes/*.py, app/tools/*.py,
#          app/services/*.py, tests.

from app.prompts import registry
from app.prompts.builders import (
    answer_coach_messages,
    claim_planner_messages,
    claim_support_messages,
    company_brief_messages,
    copilot_system_message,
    draft_writer_messages,
    feedback_learner_messages,
    fit_assessor_messages,
    grader_messages,
    help_bot_messages,
    interview_question_messages,
    interview_summary_messages,
    job_extraction_messages,
    output_guard_messages,
    query_planner_messages,
    query_rewriter_messages,
    requirements_messages,
    salary_explanation_messages,
    salary_extraction_messages,
    structured_retry_message,
    style_learner_messages,
    topic_guard_messages,
)
from app.prompts.fragments import LETTER_WORDS, QUESTION_KINDS, TONE_GUIDE, TOOL_DESCRIPTIONS
from app.prompts.trust import DATA_NOT_INSTRUCTIONS, Wrapper, wrap

# The prompt release label, e.g. "2026-12-01.1+3fa9c2d1": the human-set label from
# app/prompts/prompts.lock.json plus a fingerprint of every prompt version in this code.
PROMPT_VERSION = registry.release_label()

# The names the prompt texts had as constants in this module, mapped to (prompt id, section).
# The developer settings page lists prompts under these names.
LEGACY_NAMES: dict[str, tuple[str, str]] = {
    "STRUCTURED_RETRY": ("structured_retry", "human"),
    "JOB_EXTRACTION_SYSTEM": ("job_extraction", "system"),
    "REQUIREMENTS_SYSTEM": ("requirements_extraction", "system"),
    "QUERY_PLANNER_SYSTEM": ("query_planner", "system"),
    "GRADER_SYSTEM": ("evidence_grader", "system"),
    "QUERY_REWRITER_SYSTEM": ("query_rewriter", "system"),
    "FIT_ASSESSOR_SYSTEM": ("fit_assessor", "system"),
    "CLAIM_PLANNER_SYSTEM": ("claim_planner", "system"),
    "DRAFT_WRITER_SYSTEM": ("draft_writer", "system"),
    "DRAFT_FIX_NOTE": ("draft_writer", "fix_note"),
    "REGENERATE_NOTE": ("draft_writer", "regenerate_note"),
    "OUTPUT_GUARD_SYSTEM": ("output_guard", "system"),
    "COPILOT_SYSTEM": ("copilot_system", "system"),
    "COMPANY_BRIEF_SYSTEM": ("company_brief", "system"),
    "SALARY_EXTRACTION_SYSTEM": ("salary_extraction", "system"),
    "SALARY_EXPLANATION_SYSTEM": ("salary_explanation", "system"),
    "TOPIC_GUARD_SYSTEM": ("topic_guard", "system"),
    "STYLE_LEARNER_SYSTEM": ("style_learner", "system"),
    "FEEDBACK_LEARNER_SYSTEM": ("feedback_learner", "system"),
    "INTERVIEW_QUESTION_SYSTEM": ("interview_question", "system"),
    "ANSWER_COACH_SYSTEM": ("answer_coach", "system"),
    "INTERVIEW_SUMMARY_SYSTEM": ("interview_summary", "system"),
    "HELP_BOT_SYSTEM": ("help_bot", "system"),
}


def all_prompts() -> dict[str, str]:
    """Every prompt text by name, for the read-only viewer on the developer settings page.

    System prompts and notes keep their old constant names; the layout of each human message
    is listed as "<prompt id>.human". Placeholders show as `{{tone}}` (a value the app fills
    in) or `{{job_posting: job_text}}` (outside text, wrapped and encoded).
    """
    prompts = {"DATA_NOT_INSTRUCTIONS": DATA_NOT_INSTRUCTIONS}
    listed = set()
    for name, (prompt_id, section) in LEGACY_NAMES.items():
        prompts[name] = registry.source(prompt_id, section)
        listed.add((prompt_id, section))
    for info in registry.catalog():
        for section, text in info.sections.items():
            if (info.id, section) not in listed:
                prompts[f"{info.id}.{section}"] = text
    return prompts | {f"TOOL_DESCRIPTIONS[{k}]": v for k, v in TOOL_DESCRIPTIONS.items()}


__all__ = [
    "DATA_NOT_INSTRUCTIONS",
    "LEGACY_NAMES",
    "LETTER_WORDS",
    "PROMPT_VERSION",
    "QUESTION_KINDS",
    "TONE_GUIDE",
    "TOOL_DESCRIPTIONS",
    "Wrapper",
    "all_prompts",
    "answer_coach_messages",
    "claim_planner_messages",
    "claim_support_messages",
    "company_brief_messages",
    "copilot_system_message",
    "draft_writer_messages",
    "feedback_learner_messages",
    "fit_assessor_messages",
    "grader_messages",
    "help_bot_messages",
    "interview_question_messages",
    "interview_summary_messages",
    "job_extraction_messages",
    "output_guard_messages",
    "query_planner_messages",
    "query_rewriter_messages",
    "requirements_messages",
    "salary_explanation_messages",
    "salary_extraction_messages",
    "structured_retry_message",
    "style_learner_messages",
    "topic_guard_messages",
    "wrap",
]
