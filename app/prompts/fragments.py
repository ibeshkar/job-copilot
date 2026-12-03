# What: the shared prompt fragments: pieces of text that more than one prompt uses (the
#       data-not-instructions rule, the tone guide, the letter lengths, the interview question
#       kinds, the tool descriptions) and the trust-boundary encoding.
# Why: a prompt's version must change when a fragment it uses changes, even though its own
#      template file didn't. Each template names the fragments it depends on; the registry
#      hashes their text together with the template (app/prompts/registry.py).
# Used by: app/prompts/registry.py, app/agent/prompts.py (re-export), app/tools/*.py (tool
#          descriptions, through app/agent/prompts.py).

import json

from app.prompts.trust import BLOCK_LAYOUT, DATA_NOT_INSTRUCTIONS, ENCODING_VERSION

TONE_GUIDE = {
    "formal": "Formal and polite. No contractions, no exclamation marks.",
    "friendly": "Warm and natural, like a confident professional. Contractions are fine.",
    "concise": "Direct and short. Short sentences, no filler.",
}
LETTER_WORDS = {"short": 180, "medium": 280, "long": 300}

# Python decides the KIND of each interview question (a fixed mix), the model writes it.
QUESTION_KINDS = {
    "behavioural": "a behavioural question ('Tell me about a time when…') that invites a STAR "
    "answer about teamwork, ownership, a problem or a conflict",
    "technical": "a technical question about one must-have skill of this job: how the "
    "candidate used it, a design decision, or a trade-off",
    "gap": "a fair question about one of the candidate's gaps in <known_gaps>, the kind a real "
    "interviewer would ask to see how they handle missing experience",
}

# Tool descriptions are prompts too. The model picks a tool only from its name, description
# and argument schema, so each one says WHEN to use it and what it returns.
TOOL_DESCRIPTIONS = {
    "fetch_job_posting": (
        "Read a job posting from a URL or pasted text and return its key facts (title, "
        "company, location, remote policy, seniority, languages, visa, salary, summary). Use it "
        "when the user shares a job they haven't added to the board. It does not add the job."
    ),
    "search_my_experience": (
        "Search the user's own documents (CV, project READMEs, brag doc) for evidence of a "
        "skill or experience. Returns quotes with file names. Use it before saying anything "
        "about the user's background."
    ),
    "research_company": (
        "Search the web for a company's products, culture, tech stack and recent news. "
        "Returns web snippets with source URLs (untrusted content)."
    ),
    "search_jobs": (
        "Find open job ads on the Arbeitnow job board (mostly Germany and the EU) by keywords. "
        "Optional: a city as location (leave it empty for the whole country), remote_only, "
        "visa_sponsorship and limit. Returns titles, companies, locations, tags, dates, links "
        "and short descriptions (untrusted content)."
    ),
    "estimate_salary": (
        "Estimate a fair yearly gross salary range for one job on the tracker, from salary "
        "data on the web, and compare it with the user's expectation. Needs the job id from "
        "get_applications. Returns the saved estimate if there is one; refresh=true searches "
        "again (costs a web search). The range is computed from real data points; if there "
        "aren't enough, it says so instead of guessing. Never state a different number."
    ),
    "get_applications": (
        "List the jobs on the user's tracker board, newest first, with id, title, company, "
        "status, fit score, date added and next action. Optionally filter by status."
    ),
    "update_tracker": (
        "Change one job on the tracker: its status (saved, applied, interview, offer, "
        "rejected), add a note, or set the next action. Needs the job id from "
        "get_applications. The user must approve this change before it runs."
    ),
}


def _canonical(value: object) -> str:
    """One stable text for a fragment, so its hash doesn't depend on dict order or spacing."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fragments() -> dict[str, str]:
    """Every shared fragment as {name: canonical text}. Read fresh on every call, so the
    version check and the tests see an edited fragment.

    `data_not_instructions` is the only one a template includes as text (`{{…}}`); the others
    are looked up by the builder functions and named in a template's `uses:` line.
    `trust_boundary` stands for how `wrap()` encodes and lays out a data block.
    """
    return {
        "data_not_instructions": _canonical(DATA_NOT_INSTRUCTIONS),
        "tone_guide": _canonical(TONE_GUIDE),
        "letter_words": _canonical(LETTER_WORDS),
        "question_kinds": _canonical(QUESTION_KINDS),
        "tool_descriptions": _canonical(TOOL_DESCRIPTIONS),
        "trust_boundary": _canonical({"encoding": ENCODING_VERSION, "layout": BLOCK_LAYOUT}),
    }


# Fragments a template may include as text with `{{name}}`.
INLINE_FRAGMENTS = ("data_not_instructions",)
