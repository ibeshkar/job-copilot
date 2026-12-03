# What: reusable Streamlit widgets: the bottom-aligned "input + button" row, the progress box
#       for every long-running action (`progress_status`), status/fit/salary
#       badges, the fit card with its requirements summary, filter and compact requirement
#       rows, the claim check list (group headers, compact claim rows, evidence popovers, edit
#       on demand), the reviewed-claims list, the fact-check warning, the company news line,
#       the "Let's get you set up" checklist card, the profile and preferences forms, and the
#       Board's look (status colours, lanes, cards: the one scoped stylesheet `board_css`).
# Why: the board and the workspace show the same badges, and onboarding and the Memory page
#      share the forms. These functions only draw; they never call the LLM or the graph.
# Used by: the pages in app/ui/pages/.

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import TYPE_CHECKING, NamedTuple

import streamlit as st

from app import config as C
from app.agent.state import (
    Claim,
    Evidence,
    FitReport,
    JobPosting,
    Requirement,
    RequirementMatch,
    SalaryEstimate,
    UnsupportedStatement,
)
from app.memory.store import Preferences, Profile
from app.services.readiness import SetupStatus
from app.tools.company import WebResult
from app.utils.errors import friendly_message
from app.validation.models import (
    ClaimEdit,
    InputModel,
    PreferencesInput,
    ProfileInput,
    check_input,
    summary,
)
from app.validation.sanitize import md
from app.validation.validators import format_phone

if TYPE_CHECKING:
    from app.services.applications import RunResult

STATUS_LABELS = {
    "saved": "🔖 Saved",
    "applied": "📨 Applied",
    "interview": "🎤 Interview",
    "offer": "🎉 Offer",
    "rejected": "✖️ Rejected",
}
# One accent colour per status, used by the board's lanes, column headers and card strips.
STATUS_COLORS = {
    "saved": "#64748b",  # slate
    "applied": "#3b82f6",  # blue
    "interview": "#8b5cf6",  # purple
    "offer": "#22c55e",  # green
    "rejected": "#ef4444",  # red
}
EMPTY_LANE_HINTS = {
    "saved": "Nothing saved yet",
    "applied": "No applications sent yet",
    "interview": "Interviews will show up here",
    "offer": "Fingers crossed 🤞",
    "rejected": "Nothing here, and that's fine",
}
MATCH_ICONS = {"met": "✅", "partial": "⚠️", "missing": "❌"}
MATCH_NAMES = {"met": "Met", "partial": "Partial", "missing": "Missing"}
MATCH_COLORS = {"met": "green", "partial": "orange", "missing": "red"}
# Gaps first and open, met last and closed: the user's attention goes where the work is.
STATUS_GROUPS = [("missing", True), ("partial", True), ("met", False)]  # (status, expanded)
REQUIREMENT_FILTERS = {"all": "All", "gaps": "Gaps only", "must": "Must-have only"}
DECISION_ICONS = {"approved": "✅", "edited": "✏️", "removed": "🗑️", "pending": "⏳"}
SENIORITIES = ["intern", "junior", "mid", "senior", "lead"]
TONES = ["formal", "friendly", "concise"]
TONE_LABELS = {"formal": "🎩 Formal", "friendly": "😊 Friendly", "concise": "✂️ Concise"}
LENGTHS = ["short", "medium", "long"]


# One fit-score scale for the whole app (board cards and the fit card):
# (lowest score in the band, Streamlit badge colour, label), checked from the top down.
FIT_SCORE_BANDS = [
    (80, "green", "strong fit"),
    (60, "orange", "partial fit"),
    (0, "red", "weak fit"),
]


def fit_band(score: int) -> tuple[str, str]:
    """The (colour, label) of a fit score on the shared scale: ≥80 green, 60–79 amber, <60 red."""
    return next((colour, label) for low, colour, label in FIT_SCORE_BANDS if score >= low)


def fit_badge(score: int | None) -> str:
    """A coloured score label in Streamlit markdown, e.g. ':green-badge[84 · strong fit]'."""
    if score is None:
        return ":gray-badge[no score yet]"
    colour, label = fit_band(score)
    return f":{colour}-badge[{score} · {label}]"


CONFIDENCE_BADGES = {
    "high": ":green-badge[high confidence]",
    "medium": ":orange-badge[medium confidence]",
    "low": ":red-badge[low confidence]",
}


def action_row(*widths: float) -> list:
    """Columns for an "input + button(s)" row, all bottom-aligned.

    Use this for every row where a labelled input sits next to a button or popover. Bottom
    alignment puts the button level with the input box, not with the label above it, so the row
    needs no spacer (an empty `st.write`, a non-breaking space, a line break or margin CSS);
    spacers break on another font size or theme. Put captions under the row, not inside a
    column, or the column grows and the button moves down with it. Buttons and inputs are both
    2.5rem high in Streamlit, so a `use_container_width` button matches the input without CSS.
    """
    return st.columns(list(widths), vertical_alignment="bottom")


def input_with_action(
    label: str,
    button_label: str,
    *,
    key: str,
    placeholder: str | None = None,
    max_chars: int | None = None,
    disabled: bool = False,
    widths: tuple[float, float] = (3, 1),
) -> tuple[str, bool]:
    """A labelled text input with a button on the same line; returns (text, clicked).

    Enter in the input only commits the text (a normal rerun); the action runs when the button
    is clicked, like a plain `st.text_input` + `st.button`.
    """
    input_col, button_col = action_row(*widths)
    text = input_col.text_input(label, key=key, placeholder=placeholder, max_chars=max_chars)
    with button_col:
        clicked = busy_button(
            button_label, key=f"{key}_action", disabled=disabled, use_container_width=True
        )
    return text, clicked


# ---------------------------------------------------------------- validation errors, busy buttons
# Every form validates on submit with a model from app/validation/models.py. The errors are kept
# in session_state and the page reruns, so each message is drawn right under its field while
# the widgets keep what the user typed (their identity doesn't change, so Streamlit keeps it).


def _errors_key(scope: str) -> str:
    return f"_errors_{scope}"


def form_errors(scope: str) -> dict[str, str]:
    """The errors from the last submit of form `scope` ({} if none)."""
    return st.session_state.get(_errors_key(scope), {})


def fail_form(scope: str, errors: dict[str, str]) -> None:
    """Remember the errors and rerun, so they show under the fields (input is kept)."""
    st.session_state[_errors_key(scope)] = errors
    st.rerun()


def clear_form_errors(scope: str) -> None:
    st.session_state.pop(_errors_key(scope), None)


def field_error(errors: dict[str, str], field: str) -> None:
    """The message for one field, in red, right under it (nothing if the field is fine)."""
    if message := errors.get(field):
        st.markdown(f":red[⚠️ {md(message)}]")


def error_summary(errors: dict[str, str], model: type[InputModel]) -> None:
    """One short line at the top of a form when several fields are wrong."""
    if len(errors) > 1:
        st.error(summary(errors, model), icon="✋")
    elif "__all__" in errors:
        st.error(errors["__all__"], icon="✋")


def _busy_key(key: str) -> str:
    return f"_busy_{key}"


def _mark_busy(key: str) -> None:
    st.session_state[_busy_key(key)] = True


def busy_button(label: str, *, key: str, disabled: bool = False, form: bool = False, **kwargs):
    """A submit button that is disabled while its action runs (no double submits).

    The click is recorded by a callback, which runs before the page does. This run then draws
    the button disabled and returns True, so the caller does the work while it can't be
    clicked again. The next run draws it enabled again. Works for forms too (`form=True`).
    """
    running = bool(st.session_state.pop(_busy_key(key), False))
    button = st.form_submit_button if form else st.button
    button(
        label,
        key=key,
        disabled=disabled or running,
        on_click=_mark_busy,
        args=(key,),
        **kwargs,
    )
    return running


# ---------------------------------------------------------------- setup checklist
# Shown on the Board until the user has a profile and documents. One card instead of separate
# warnings, and only the next step to do gets a (primary) button, so there is one clear CTA.

SetupStepState = str  # "done" | "next" | "todo" | "locked"
SETUP_ICONS = {"done": "✅", "next": "👉", "todo": "⬜", "locked": "🔒"}


class SetupStep(NamedTuple):
    """One line of the setup checklist."""

    key: str  # "profile" | "documents" | "job": what the step's button returns
    title: str
    state: SetupStepState
    detail: str
    button: str = ""  # label of the step's button ("" = no button)


def setup_steps(status: SetupStatus) -> list[SetupStep]:
    """The three setup steps and their state: ① profile → ② documents → ③ first job.

    Exactly one step is "next" while setup is incomplete; ③ stays locked until ① and ② are done.
    """
    profile_state = "done" if status.has_profile else "next"
    docs_state = "done" if status.has_documents else "next" if status.has_profile else "todo"
    docs_detail = (
        f"{status.chunk_count} chunks in your knowledge base"
        if status.has_documents
        else "Your CV, project READMEs or a brag doc: the evidence I compare jobs with."
    )
    return [
        SetupStep(
            "profile",
            "① Create your profile",
            profile_state,
            "Saved" if status.has_profile else "Target roles, languages, location, salary.",
            "Get started →" if profile_state == "next" else "",
        ),
        SetupStep(
            "documents",
            "② Add your CV / documents",
            docs_state,
            docs_detail,
            "Upload documents →" if docs_state == "next" else "",
        ),
        SetupStep(
            "job",
            "③ Add your first job",
            "next" if status.is_ready else "locked",
            "Paste a job posting and I'll check your fit."
            if status.is_ready
            else "Unlocks after steps ① and ②.",
        ),
    ]


def setup_checklist(status: SetupStatus) -> str | None:
    """Draw the "Let's get you set up" card.

    Returns:
        "profile" or "documents" when that step's button was clicked, "demo" for "Use demo
        persona", otherwise None. The page decides where to go.
    """
    clicked = None
    with st.container(border=True):
        st.markdown("#### 👋 Let's get you set up")
        st.caption("Two quick steps before I can compare jobs with your experience.")
        for step in setup_steps(status):
            text_col, button_col = st.columns([4, 1.4], vertical_alignment="center")
            title = f"**{step.title}**" if step.state != "locked" else f":gray[{step.title}]"
            detail = step.detail if step.state != "locked" else f":gray[{step.detail}]"
            text_col.markdown(f"{SETUP_ICONS[step.state]} {title}  \n{detail}")
            if step.button and button_col.button(
                step.button, key=f"setup_{step.key}", type="primary", use_container_width=True
            ):
                clicked = step.key
        st.divider()
        if st.button("🧪 Use demo persona", key="setup_demo"):
            clicked = "demo"
        st.caption(
            "Quick start: fills in what's missing with Alex Novak's profile and CV. "
            "Anything you've already saved is kept."
        )
    return clicked


# ---------------------------------------------------------------- progress box
# Streamlit's st.status spinner is a small, thin ring, and on hover Streamlit swaps it for the
# expand arrow. So the progress must never depend on it: the header label says what runs now
# and how far it is ("⏳ Analysing fit… (3/5) Searching your documents…").


def step_topic(message: str) -> str:
    """What a progress message is about: the text before ": " (or the whole message).

    A newer message with the same topic updates that line instead of adding one, e.g.
    "Searched your documents: evidence for 9 requirements" after a retry replaces the
    earlier "Searched your documents: evidence for 7 requirements".
    """
    return message.split(": ", 1)[0].removesuffix("…").strip()


def progress_label(title: str, now: str, position: int, total: int | None) -> str:
    """The status header while work runs, e.g. "⏳ Analysing fit… (3/5) Searching your documents…".

    `now` is the step that runs (ends with "…") or, between steps, the last finished one;
    `position` is that step's number.
    """
    counter = f"({min(max(position, 1), total)}/{total}) " if total else ""
    return f"⏳ {title}… {counter}{now}".rstrip()


class ProgressBox:
    """The open `st.status` box of `progress_status`. Pass it as a service's `on_progress`.

    A message ending in "…" says what runs now (it only changes the header). Any other message
    reports a finished step: it adds a ✅ line, or updates the line with the same topic. A
    running message with the topic of a finished line is a retry of that step, so the step
    counter doesn't move.
    """

    def __init__(self, status, title: str, steps: int | None) -> None:
        self._status = status
        self._title = title
        self._steps = steps
        self._bar = status.progress(0.0) if steps else None
        self._lines: dict[str, object] = {}  # topic → its st.empty() line
        self.failed = False

    def __call__(self, message: str) -> None:
        topic = step_topic(message)
        running = message.endswith("…")
        if not running:
            if topic not in self._lines:
                self._lines[topic] = self._status.empty()
            self._lines[topic].markdown(f"✅ {message}")
        finished = len(self._lines)
        if self._bar is not None:
            self._bar.progress(min(finished / self._steps, 1.0))
        position = finished + (1 if running and topic not in self._lines else 0)
        # `expanded` must be repeated: Streamlit collapses the box whenever its label changes.
        label = progress_label(self._title, message, position, self._steps)
        self._status.update(label=label, expanded=True)

    def complete(self, label: str) -> None:
        if self._bar is not None:
            self._bar.progress(1.0)
        self._status.update(label=f"✅ {label}", state="complete", expanded=False)

    def fail(self, message: str) -> None:
        """Show a friendly error in the box (no stack trace) and keep it open."""
        self.failed = True
        self._status.error(message, icon="😕")
        self._status.update(label=f"❌ {self._title}: didn't finish", state="error", expanded=True)


@contextmanager
def progress_status(
    title: str, *, steps: int | None = None, done: str | None = None
) -> Iterator[ProgressBox]:
    """A status box for one long-running action. Use it for every AI or indexing step.

    While it runs, the header shows the current step (and "(3/5)" if `steps` is given, with a
    progress bar inside). On success it collapses to "✅ <done>"; after `box.fail(message)` or
    an exception it turns red with a friendly message. Exceptions are re-raised.

    Example:
        with progress_status("Analysing fit", steps=5, done="Fit analysis done") as box:
            result = applications.add_job(text, on_progress=box)
            if not result.ok:
                box.fail(result.message)
    """
    with st.status(f"⏳ {title}…", expanded=True, state="running") as status:
        box = ProgressBox(status, title, steps)
        try:
            yield box
        except Exception as exc:
            box.fail(friendly_message(exc))
            raise
        if not box.failed:
            box.complete(done or f"{title}: done")


def run_with_progress(
    title: str,
    action: Callable[[ProgressBox], "RunResult"],
    *,
    steps: int | None = None,
    done: str | None = None,
) -> "RunResult":
    """Run a service call that takes `on_progress` and returns a RunResult, in a progress box."""
    with progress_status(title, steps=steps, done=done) as box:
        result = action(box)
        if not result.ok:
            # The message plus which step stopped, what is saved and how to continue.
            box.fail(getattr(result, "explanation", "") or result.message)
    return result


def thousands(amount: int) -> str:
    """Short money amount, e.g. 52500 → "52.5k", 61000 → "61k"."""
    return f"{amount / 1000:.1f}".removesuffix(".0") + "k"


def news_line(item: WebResult) -> str:
    """One news item, e.g. "[Lumen raises Series B](https://…) · May 2026" or "… · date unknown"."""
    when = date.fromisoformat(item.published).strftime("%b %Y") if item.published else None
    return f"[{md(item.title or item.url)}]({item.url}) · {when or ':gray[date unknown]'}"


def salary_badge(estimate: SalaryEstimate | None) -> str:
    """A board badge like ':violet-badge[💰 €52k–61k]', or "" if there is no estimate."""
    if estimate is None:
        return ""
    if estimate.status != "ok":
        return ":gray-badge[💰 no salary data]"
    return f":violet-badge[💰 €{thousands(estimate.low)}–{thousands(estimate.high)}]"


def stage_badge(stage: str, review_action: str | None) -> str:
    """A badge for where the job's workflow stands (empty string if nothing to say)."""
    if stage == "fit_review":
        return ":blue-badge[👀 review the fit]"
    if stage in ("interrupted", "not_started"):
        return ":orange-badge[⏳ analysis not finished]"
    if stage == "claim_check":
        return ":blue-badge[✅ check the claims]"
    if stage == "draft_review":
        return ":blue-badge[📝 review the drafts]"
    if stage == "failed":
        return ":red-badge[analysis failed]"
    if review_action == "stop":
        return ":gray-badge[🚫 not a fit]"
    return ""


# ---- Board look: lanes, column headers and job cards ---------------------------------------
# All board CSS lives here and is scoped to the keys below (Streamlit adds a "st-key-<key>"
# class to a keyed container), so no other widget in the app changes.
LANE_KEY_PREFIX = "jc_lane_"
CARD_KEY_PREFIX = "jc_card_"
ADD_JOB_BUTTON_KEY = "jc_add_job"

# Surface, text and shadow colours as CSS light-dark() pairs: Streamlit sets `color-scheme` on
# the app, so the browser picks the right one for the active theme (no Python detection, which
# is unreliable on first load). Status accents work on both.
_CARD_BG = "light-dark(#ffffff, #1c1f2a)"
_TEXT = "light-dark(#0f172a, #f1f5f9)"
_MUTED = "light-dark(#64748b, #94a3b8)"
_BORDER = "light-dark(rgba(15, 23, 42, 0.10), rgba(255, 255, 255, 0.09))"
_SHADOW = (
    "0 1px 2px light-dark(rgba(15, 23, 42, 0.06), rgba(0, 0, 0, 0.35)), "
    "0 2px 8px light-dark(rgba(15, 23, 42, 0.06), rgba(0, 0, 0, 0.30))"
)
_SHADOW_HOVER = (
    "0 4px 10px light-dark(rgba(15, 23, 42, 0.10), rgba(0, 0, 0, 0.45)), "
    "0 10px 24px light-dark(rgba(15, 23, 42, 0.10), rgba(0, 0, 0, 0.40))"
)
# Accent as text: the status colour itself in light mode, a lighter tint of it in dark mode.
_ACCENT_TEXT = "light-dark(var(--jc-accent), color-mix(in srgb, var(--jc-accent) 60%, white))"


def lane_key(status: str) -> str:
    return f"{LANE_KEY_PREFIX}{status}"


def card_key(job_id: int) -> str:
    return f"{CARD_KEY_PREFIX}{job_id}"


def board_css() -> str:
    """The Board's stylesheet: lanes, lane headers, empty placeholders, cards, Add job button."""
    lane = f'[class*="st-key-{LANE_KEY_PREFIX}"]'
    card = f'[class*="st-key-{CARD_KEY_PREFIX}"]'
    accents = "\n".join(
        f".st-key-{lane_key(status)} {{ --jc-accent: {colour}; }}"
        for status, colour in STATUS_COLORS.items()
    )
    return f"""
{accents}
{lane} {{
  background: color-mix(in srgb, var(--jc-accent) 8%, transparent);
  border-radius: 12px; padding: 10px; gap: 10px; min-height: 240px;
}}
.jc-lane-head {{
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  background: var(--jc-accent); color: #fff; border-radius: 999px;
  padding: 5px 6px 5px 12px; margin-bottom: 6px; font-weight: 600; font-size: 0.9rem;
  box-shadow: 0 1px 3px color-mix(in srgb, var(--jc-accent) 40%, transparent);
}}
.jc-lane-name {{ min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.jc-lane-count {{
  flex: none; min-width: 1.7em; padding: 0 7px; border-radius: 999px; text-align: center;
  background: rgba(255, 255, 255, 0.25); font-size: 0.8rem; line-height: 1.5;
}}
.jc-lane-empty {{
  border: 1.5px dashed color-mix(in srgb, var(--jc-accent) 40%, transparent);
  border-radius: 10px; padding: 22px 10px; text-align: center;
  color: {_MUTED}; font-size: 0.85rem;
}}
{card} {{
  background: {_CARD_BG} !important;
  border: 1px solid {_BORDER} !important;
  border-radius: 12px !important;
  box-shadow: inset 0 5px 0 var(--jc-accent), {_SHADOW};
  transition: box-shadow 0.15s ease, transform 0.15s ease;
}}
{card}:hover {{
  box-shadow: inset 0 5px 0 var(--jc-accent), {_SHADOW_HOVER};
  transform: translateY(-2px);
}}
{card} > [data-testid="stElementContainer"]:first-child p {{
  color: {_MUTED}; font-size: 0.875rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}}
{card} > [data-testid="stElementContainer"]:first-child p strong {{
  color: {_TEXT}; font-size: 1.05rem; font-weight: 700;
}}
{card} span.stMarkdownBadge {{ border-radius: 999px; padding: 1px 9px; font-weight: 600; }}
{card} [data-baseweb="select"] > div {{ border-radius: 10px !important; }}
{card} .stButton button {{
  border-radius: 10px; border: 1px solid {_BORDER}; background: transparent;
  font-weight: 500; transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}}
{card} .stButton button:hover {{
  background: color-mix(in srgb, var(--jc-accent) 12%, transparent);
  border-color: color-mix(in srgb, var(--jc-accent) 55%, transparent);
  color: {_ACCENT_TEXT};
}}
.st-key-{ADD_JOB_BUTTON_KEY} button {{
  border-radius: 10px; font-weight: 600; padding-left: 1.1rem; padding-right: 1.1rem;
  transition: box-shadow 0.15s ease, transform 0.15s ease;
}}
.st-key-{ADD_JOB_BUTTON_KEY} button:not(:disabled) {{ box-shadow: 0 2px 6px rgba(0, 0, 0, 0.15); }}
.st-key-{ADD_JOB_BUTTON_KEY} button:not(:disabled):hover {{
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.20); transform: translateY(-1px);
}}
"""


def board_styles() -> None:
    """Inject the Board stylesheet once per run (an st.html with only <style> takes no space)."""
    st.html(f"<style>{board_css()}</style>")


def lane_header(status: str, count: int) -> None:
    """The coloured pill at the top of a lane, e.g. '🔖 Saved  [5]'."""
    st.markdown(
        f'<div class="jc-lane-head"><span class="jc-lane-name">{STATUS_LABELS[status]}</span>'
        f'<span class="jc-lane-count">{count}</span></div>',
        unsafe_allow_html=True,  # fixed labels and a number only, no user text
    )


def empty_lane(status: str) -> None:
    """The dashed placeholder inside a lane with no jobs."""
    st.markdown(
        f'<div class="jc-lane-empty">{EMPTY_LANE_HINTS[status]}</div>', unsafe_allow_html=True
    )


def _job_facts(job: JobPosting) -> str:
    facts = [
        job.location or "location not stated",
        job.remote_policy if job.remote_policy != "unknown" else None,
        f"{job.seniority} level" if job.seniority != "unknown" else None,
        job.salary_range,
        {"yes": "visa sponsorship offered", "no": "no visa sponsorship"}.get(job.visa_sponsorship),
    ]
    return " · ".join(f for f in facts if f)


def fit_card(
    job: JobPosting,
    requirements: list[Requirement],
    fit: FitReport,
    warnings: list[str],
    extra_context: str | None = None,
    key: str = "fit",
) -> None:
    """Draw the fit card: score, red flags, and the requirements (summary, filter, groups).

    `key` makes the widget keys unique per job, e.g. "fit_3".
    """
    left, right = st.columns([1, 3])
    with left:
        st.metric("Fit score", f"{fit.score}/100")
        st.progress(fit.score / 100)
        st.markdown(fit_badge(fit.score))
    with right:
        st.markdown(f"#### {md(job.title)} · {md(job.company)}")
        st.caption(md(_job_facts(job)))
        st.write(fit.strengths_summary)

    for flag in fit.red_flags:
        if flag.blocking:
            st.error(f"**Blocking:** {flag.message}", icon="⛔")
        else:
            st.warning(flag.message, icon="⚠️")
    for warning in warnings:
        st.info(warning, icon="🛡️")

    if fit.matches and all(m.status == "missing" for m in fit.matches):
        st.warning(
            "I found no evidence for any requirement in your documents. If you do have this "
            "experience, use **Add context** below or upload more documents.",
            icon="🔎",
        )

    requirements_section(requirements, fit, key=key)

    if extra_context:
        with st.expander("📝 Context you added"):
            st.markdown(md(extra_context))
    if fit.questions_to_ask_employer:
        with st.expander("❓ Questions to ask the employer"):
            for question in fit.questions_to_ask_employer:
                st.write(f"- {question}")
    with st.expander("🧮 How is the score calculated?"):
        st.markdown(
            "Each requirement is weighted: **must-have = 3**, **nice-to-have = 1**. "
            "It earns **met = 1**, **partial = 0.5**, **missing = 0** of its weight.  \n"
            "Score = 100 × earned ÷ total weight, rounded. A **blocking** red flag (like a "
            "required language you don't speak well enough) caps the score at **40**.  \n"
            "The AI only decides met / partial / missing; the arithmetic is plain Python, so "
            "the same assessment always gives the same score."
        )


# ---------------------------------------------------------------- requirements

Row = tuple[Requirement, RequirementMatch]


def match_rows(requirements: list[Requirement], fit: FitReport) -> list[Row]:
    """Each requirement with its match, in the posting's order; unmatched ones are skipped."""
    by_id = {m.requirement_id: m for m in fit.matches}
    return [(r, by_id[r.id]) for r in requirements if r.id in by_id]


def group_requirements(rows: list[Row], view: str = "all") -> dict[str, list[Row]]:
    """Filter the rows and group them by status: missing → partial → met.

    view: "all", "gaps" (missing + partial) or "must" (must-haves only). Inside a group
    must-haves come first, otherwise the posting's order is kept. Empty groups are left out.
    """
    if view == "gaps":
        rows = [(r, m) for r, m in rows if m.status != "met"]
    elif view == "must":
        rows = [(r, m) for r, m in rows if r.importance == "must"]
    groups = {}
    for status, _ in STATUS_GROUPS:
        members = [(r, m) for r, m in rows if m.status == status]
        if members:
            groups[status] = sorted(members, key=lambda row: row[0].importance != "must")
    return groups


def status_badge(status: str, count: int | None = None) -> str:
    """A coloured status badge, e.g. ':red-badge[❌ 2 missing]' or ':green-badge[✅ Met]'."""
    text = f"{count} {MATCH_NAMES[status].lower()}" if count is not None else MATCH_NAMES[status]
    return f":{MATCH_COLORS[status]}-badge[{MATCH_ICONS[status]} {text}]"


def importance_badge(importance: str) -> str:
    return ":violet-badge[MUST]" if importance == "must" else ":gray-badge[nice]"


def requirements_summary(rows: list[Row]) -> None:
    """ "Must-have met: X / Y" with a progress bar, and the met / partial / missing counts."""
    musts = [m for r, m in rows if r.importance == "must"]
    met = sum(m.status == "met" for m in musts)
    partial = sum(m.status == "partial" for m in musts)
    if musts:
        extra = f" (+{partial} partial)" if partial else ""
        st.markdown(f"**Must-have met: {met} / {len(musts)}**{extra}")
        st.progress(met / len(musts))
    else:
        st.caption("The posting lists no must-have requirements.")
    counts = {status: sum(m.status == status for _, m in rows) for status in MATCH_ICONS}
    st.markdown(" ".join(status_badge(s, counts[s]) for s in ("met", "partial", "missing")))


def evidence_quotes(evidence: list[Evidence], empty: str) -> None:
    """Evidence quotes with document names; one look for requirement and claim popovers."""
    for ev in evidence:
        st.markdown(f"**📄 {md(ev.doc_name)}** · relevance {ev.relevance:.0%}")
        st.markdown(f"> {md(ev.snippet)}")
    if not evidence:
        st.caption(empty)


def _details(req: Requirement, match: RequirementMatch, key: str) -> None:
    """The row's details button: evidence (met / partial) and the honest tip (missing / partial)."""
    show_evidence = match.status in ("met", "partial")
    show_tip = match.status in ("missing", "partial")
    label = {"met": "📄 Evidence", "missing": "💡 Tip", "partial": "📄 Details"}[match.status]
    has_content = (show_evidence and match.evidence) or (show_tip and match.honest_positioning)
    with st.popover(label, key=key, disabled=not has_content, width="stretch"):
        st.markdown(f"**{md(req.text)}**")
        if show_evidence:
            evidence_quotes(match.evidence, "No evidence found in your documents.")
        if show_tip and match.honest_positioning:
            st.info(match.honest_positioning, icon="💡")


def requirement_row(req: Requirement, match: RequirementMatch, key: str) -> None:
    """One compact row: "icon requirement MUST/nice" with the explanation below, and a details
    button on the right.

    Two columns that don't wrap (`wrap=False`), so on a phone the button stays next to the
    text instead of the row breaking into four stacked blocks.
    """
    text, details = st.columns([5, 1.6], vertical_alignment="center", wrap=False)
    with text:
        st.markdown(
            f"{MATCH_ICONS[match.status]} {md(req.text)} {importance_badge(req.importance)}"
        )
        st.caption(md(match.explanation))
    with details:
        _details(req, match, key)


def requirements_section(requirements: list[Requirement], fit: FitReport, key: str) -> None:
    """Summary, a filter, then one expander per status group with compact rows (no nesting)."""
    st.markdown("##### Requirements")
    rows = match_rows(requirements, fit)
    if not rows:
        st.caption("No requirements found in the posting.")
        return
    requirements_summary(rows)
    view = st.segmented_control(
        "Show",
        list(REQUIREMENT_FILTERS),
        default="all",
        required=True,
        format_func=REQUIREMENT_FILTERS.get,
        key=f"{key}_req_filter",
        label_visibility="collapsed",
    )
    groups = group_requirements(rows, view or "all")
    if not groups:
        st.caption("Nothing to show with this filter.")
    for status, expanded in STATUS_GROUPS:
        if status not in groups:
            continue
        label = f"{MATCH_ICONS[status]} {MATCH_NAMES[status]} ({len(groups[status])})"
        with st.expander(label, expanded=expanded, key=f"{key}_req_group_{status}"):
            for req, match in groups[status]:
                requirement_row(req, match, key=f"{key}_req_{req.id}")


# ---------------------------------------------------------------- claims and drafts


def claim_badge(claim: Claim) -> str:
    """Green if documents back the claim, orange if only the user can vouch for it."""
    if claim.supported:
        return ":green-badge[backed by your documents]"
    return ":orange-badge[no evidence in your documents]"


# Unconfirmed claims first: they are the ones that need a decision.
CLAIM_GROUPS = [(False, "⚠️ Needs your confirmation"), (True, "✅ Backed by your documents")]
# A thin line between rows; translucent grey reads well in the light and the dark theme.
THIN_DIVIDER = "<hr style='margin:0;border:none;border-top:1px solid rgba(128,128,128,0.25)'>"
NOT_FOUND_HINT = (
    "No document mentions this. Keep it only if it's true; I'll remember it as a fact you "
    "confirmed."
)


class ClaimKeys(NamedTuple):
    """Session-state keys for one claim at the claim check."""

    keep: str  # the checkbox
    text: str  # the saved wording; survives closing the editor
    editing: str  # True while the editor is open
    draft: str  # the text area while editing


def claim_keys(scope: str, claim_id: str) -> ClaimKeys:
    return ClaimKeys(
        keep=f"keep_{scope}_{claim_id}",
        text=f"claim_text_{scope}_{claim_id}",
        editing=f"claim_editing_{scope}_{claim_id}",
        draft=f"claim_draft_{scope}_{claim_id}",
    )


def init_claim_state(claims: list[Claim], scope: str) -> None:
    """Set each claim's defaults once: backed claims ticked, suggested wording, editor closed.

    A browser refresh starts a new session, so the defaults come again from the claims the
    graph saved at the interrupt.
    """
    for claim in claims:
        keys = claim_keys(scope, claim.id)
        st.session_state.setdefault(keys.keep, claim.supported)
        st.session_state.setdefault(keys.text, claim.text)
        st.session_state.setdefault(keys.editing, False)


def clear_claim_state(claims: list[Claim], scope: str) -> None:
    for claim in claims:
        for key in claim_keys(scope, claim.id):
            st.session_state.pop(key, None)


def kept_claim_text(claim: Claim, scope: str) -> str | None:
    """The saved wording of a ticked claim, or None if the user unticked it."""
    keys = claim_keys(scope, claim.id)
    return st.session_state[keys.text] if st.session_state[keys.keep] else None


def set_claims_kept(claims: list[Claim], scope: str, kept: bool) -> None:
    """Tick or untick several claims at once (a button callback)."""
    for claim in claims:
        st.session_state[claim_keys(scope, claim.id).keep] = kept


def group_claims(claims: list[Claim]) -> list[tuple[bool, list[Claim]]]:
    """(supported, claims) groups: unconfirmed first, then backed; empty groups left out."""
    groups = [
        (supported, [c for c in claims if c.supported == supported])
        for supported, _ in CLAIM_GROUPS
    ]
    return [(supported, members) for supported, members in groups if members]


def claims_summary(claims: list[Claim]) -> str:
    """E.g. "5 claims · ✅ 3 backed by documents · ⚠️ 2 need your confirmation"."""
    backed = sum(c.supported for c in claims)
    unconfirmed = len(claims) - backed
    noun = "claim" if len(claims) == 1 else "claims"
    verb = "needs" if unconfirmed == 1 else "need"
    return (
        f"**{len(claims)} {noun}** · ✅ {backed} backed by documents · "
        f"⚠️ {unconfirmed} {verb} your confirmation"
    )


def claim_markdown(text: str, kept: bool, edited: bool) -> str:
    """The claim as plain markdown: struck through and grey if unticked, tagged if edited."""
    tag = " :blue-badge[edited]" if edited else ""
    return f"{md(text)}{tag}" if kept else f":gray[~~{md(text)}~~]{tag}"


def claim_group_header(supported: bool, count: int) -> None:
    label = dict(CLAIM_GROUPS)[supported]
    if supported:
        st.markdown(f"**{label}** · {count}")
        return
    st.markdown(f":orange[**{label}**] · {count}")
    st.caption(
        "No document mentions these, so they start unticked. Tick one only if it's true; "
        "I'll remember it as a fact you confirmed."
    )


def claim_evidence_popover(claim: Claim, key: str) -> None:
    """ "📄 N sources" opening the quotes (same look as the requirements), or "⚠️ not found"."""
    count = len(claim.evidence)
    if count:
        label = f"📄 {count} source{'s' if count > 1 else ''}"
    else:
        label = "📄 sources" if claim.supported else "⚠️ not found"
    with st.popover(label, key=key, width="stretch"):
        st.markdown(f"**{md(claim.text)}**")
        evidence_quotes(
            claim.evidence,
            "The quotes aren't available any more." if claim.supported else NOT_FOUND_HINT,
        )


def _open_editor(keys: ClaimKeys) -> None:
    st.session_state[keys.draft] = st.session_state[keys.text]
    st.session_state[keys.editing] = True


def _save_edit(keys: ClaimKeys) -> None:
    clean, errors = check_input(ClaimEdit, {"text": st.session_state[keys.draft]})
    if clean is None:
        # The editor stays open with the user's wording; the message shows under it.
        message = errors["text"]
        if message.startswith("Please enter"):
            message = "A claim can't be empty. Untick it if you don't want to say it."
        st.session_state[f"{keys.draft}_error"] = message
        return
    st.session_state.pop(f"{keys.draft}_error", None)
    st.session_state[keys.text] = clean.text
    st.session_state[keys.editing] = False


def _close_editor(keys: ClaimKeys) -> None:
    st.session_state.pop(f"{keys.draft}_error", None)
    st.session_state[keys.editing] = False


def claim_row(claim: Claim, scope: str) -> None:
    """One compact row: checkbox | claim text (or the editor) | evidence popover | ✏️.

    Columns that don't wrap (`wrap=False`), so on a phone the controls stay on the claim's line.
    """
    keys = claim_keys(scope, claim.id)
    text = st.session_state[keys.text]
    tick, body, sources, edit = st.columns(
        [0.45, 6, 1.9, 0.65], vertical_alignment="center", wrap=False
    )
    tick.checkbox(f"Keep claim: {text}", key=keys.keep, label_visibility="collapsed")
    with body:
        if st.session_state[keys.editing]:
            st.text_area(
                f"Wording of claim {claim.id}",
                key=keys.draft,
                height=68,
                max_chars=C.CLAIM_MAX_CHARS,
                label_visibility="collapsed",
            )
            field_error({"text": st.session_state.get(f"{keys.draft}_error", "")}, "text")
            with st.container(horizontal=True, gap="small"):
                st.button("Save", key=f"{keys.draft}_save", on_click=_save_edit, args=(keys,))
                st.button(
                    "Cancel",
                    key=f"{keys.draft}_cancel",
                    type="tertiary",
                    on_click=_close_editor,
                    args=(keys,),
                )
        else:
            st.markdown(claim_markdown(text, st.session_state[keys.keep], text != claim.text))
    with sources:
        claim_evidence_popover(claim, key=f"{keys.keep}_evidence")
    edit.button(
        "✏️",
        key=f"{keys.editing}_open",
        help="Edit the wording",
        disabled=st.session_state[keys.editing],
        on_click=_open_editor,
        args=(keys,),
    )


def claim_list(claims: list[Claim], scope: str) -> None:
    """The claims in one flat list: a header per group and thin dividers between rows."""
    for supported, members in group_claims(claims):
        claim_group_header(supported, len(members))
        for claim in members:
            st.html(THIN_DIVIDER)
            claim_row(claim, scope)


def reviewed_claims(claims: list[Claim], new_facts: list[str]) -> None:
    """Read-only list of the claims after the claim check, with the user's decisions."""
    for claim in claims:
        text = f"~~{md(claim.text)}~~" if claim.user_decision == "removed" else md(claim.text)
        st.markdown(f"{DECISION_ICONS[claim.user_decision]} {text} {claim_badge(claim)}")
    if new_facts:
        st.info(
            "I remembered these as facts you confirmed (see them on the Memory page):\n"
            + "\n".join(f"- {md(fact)}" for fact in new_facts),
            icon="🧠",
        )


def guard_issues_box(issues: list[UnsupportedStatement]) -> None:
    """Highlight statements the fact-checker couldn't match to an approved claim."""
    if not issues:
        st.success(
            "Fact check passed: every statement about you is backed by a claim you approved.",
            icon="🔎",
        )
        return
    lines = "\n".join(f'- "{md(i.quote)}": {md(i.reason)}' for i in issues)
    st.warning(
        "**Please check these.** The fact-checker couldn't match them to a claim you approved, "
        f"or your style rules ban them. Edit or delete them unless they're fine.\n\n{lines}",
        icon="🔎",
    )


# ---------------------------------------------------------------- profile and preferences


def split_list(text: str) -> list[str]:
    """Turn "Berlin, Remote" into ["Berlin", "Remote"]."""
    return [part.strip() for part in text.split(",") if part.strip()]


def profile_form(
    profile: Profile, key: str, submit_label: str, problems: dict[str, str] | None = None
) -> Profile | None:
    """The profile form. Returns the clean, validated Profile when submitted, else None.

    Invalid input reruns the page with a message under each wrong field and the typed values
    kept. `problems` are the errors of an already saved profile (old data), shown until the
    user submits the form.
    """
    errors = form_errors(key) or problems or {}
    with st.form(key):
        st.caption("Fields marked * are required.")
        error_summary(errors, ProfileInput)
        name = st.text_input(
            "Your name *",
            value=profile.name,
            max_chars=C.NAME_MAX_CHARS,
            placeholder="e.g. Zoë O'Brien-Müller",
        )
        field_error(errors, "name")
        email = st.text_input("Email *", value=profile.email, placeholder="name@example.com")
        field_error(errors, "email")
        roles = st.text_input(
            "Target roles * (comma-separated)",
            value=", ".join(profile.target_roles),
            placeholder="Junior AI Engineer, Data Analyst",
            help=f"1–{C.LIST_MAX_ITEMS} roles, each {C.LIST_ITEM_MIN_CHARS}–"
            f"{C.LIST_ITEM_MAX_CHARS} characters.",
        )
        field_error(errors, "target_roles")
        seniority = st.selectbox(
            "Seniority", SENIORITIES, index=SENIORITIES.index(profile.seniority)
        )
        locations = st.text_input(
            "Locations (comma-separated)",
            value=", ".join(profile.locations),
            placeholder="Berlin, Remote (EU)",
        )
        field_error(errors, "locations")
        work_auth = st.text_input(
            "Work authorisation",
            value=profile.work_authorisation,
            placeholder="EU citizen / Blue Card / needs visa sponsorship",
            max_chars=C.SHORT_TEXT_MAX_CHARS,
        )
        field_error(errors, "work_authorisation")
        languages = st.text_input(
            "Languages with level (comma-separated)",
            value=", ".join(profile.languages),
            placeholder="English C1, German A2",
        )
        field_error(errors, "languages")
        salary = st.text_input(
            "Expected salary (yearly gross)",
            value=profile.salary_expectations or "",
            placeholder="e.g. 55,000 EUR or 50–60k €",
            help=f"Between {C.SALARY_MIN_YEARLY:,} and {C.SALARY_MAX_YEARLY:,} a year. "
            f"Currencies: {', '.join(C.SALARY_CURRENCIES)}. Monthly? Add 'per month'.",
        )
        field_error(errors, "salary_expectations")
        st.caption("Contact details for the top of your cover letters")
        phone_col, linkedin_col = st.columns(2)
        with phone_col:
            phone = st.text_input(
                "Phone",
                value=format_phone(profile.phone),
                placeholder="+49 151 12345678",
                help="German numbers can start with 0 (0151 …); others need +country code.",
            )
            field_error(errors, "phone")
        with linkedin_col:
            linkedin = st.text_input(
                "LinkedIn", value=profile.linkedin, placeholder="linkedin.com/in/your-name"
            )
            field_error(errors, "linkedin")
        city = st.text_input(
            "City",
            value=profile.city,
            placeholder="Berlin, Germany",
            max_chars=C.PLACE_MAX_CHARS,
        )
        field_error(errors, "city")
        submitted = busy_button(submit_label, key=f"{key}_submit", form=True, type="primary")

    if not submitted:
        return None
    clean, new_errors = check_input(
        ProfileInput,
        {
            "name": name,
            "email": email,
            "target_roles": roles,
            "seniority": seniority,
            "locations": locations,
            "work_authorisation": work_auth,
            "languages": languages,
            "salary_expectations": salary,
            "phone": phone,
            "linkedin": linkedin,
            "city": city,
        },
    )
    if clean is None:
        fail_form(key, new_errors)
    clear_form_errors(key)
    return Profile.model_validate(clean.model_dump())


def preferences_form(prefs: Preferences, key: str, submit_label: str) -> Preferences | None:
    """The writing-preferences form. Returns the validated Preferences when submitted."""
    errors = form_errors(key)
    with st.form(key):
        error_summary(errors, PreferencesInput)
        tone = st.radio("Tone", TONES, index=TONES.index(prefs.tone), horizontal=True)
        length = st.radio(
            "Cover letter length",
            LENGTHS,
            index=LENGTHS.index(prefs.letter_length),
            horizontal=True,
        )
        language = st.text_input(
            "Language of letters",
            value=prefs.letter_language,
            max_chars=C.LETTER_LANGUAGE_MAX_CHARS,
            placeholder="e.g. English, Deutsch, or Same as the job posting",
        )
        field_error(errors, "letter_language")
        deal_breakers = st.text_input(
            "Deal-breakers (comma-separated)",
            value=", ".join(prefs.deal_breakers),
            placeholder="No relocation, no unpaid overtime",
        )
        field_error(errors, "deal_breakers")
        submitted = busy_button(submit_label, key=f"{key}_submit", form=True, type="primary")

    if not submitted:
        return None
    clean, new_errors = check_input(
        PreferencesInput,
        {
            "tone": tone,
            "letter_length": length,
            "letter_language": language,
            "deal_breakers": deal_breakers,
        },
    )
    if clean is None:
        fail_form(key, new_errors)
    clear_form_errors(key)
    return Preferences.model_validate(clean.model_dump())
