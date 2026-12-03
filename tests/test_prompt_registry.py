# What: tests of the prompt registry (app/prompts/registry.py), the content-derived versions,
#       the lock check (app/prompts/check.py) and the provenance record
#       (app/prompts/provenance.py).
# Why: a prompt's version must change exactly when something that decides its rendered text
#      changes (its template, a shared fragment it uses, the trust-boundary encoding, its
#      builder code) and must not change otherwise. The lock check is what turns "someone
#      edited a prompt" into a visible, deliberate step, so `pytest` runs it too.
# Used by: pytest.

import contextvars
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.agent import prompts
from app.prompts import check, provenance, registry
from app.prompts import fragments as shared
from app.prompts.registry import PromptError

PROMPT_IDS = [
    "answer_coach",
    "claim_planner",
    "claim_support",
    "company_brief",
    "copilot_system",
    "draft_writer",
    "evidence_grader",
    "feedback_learner",
    "fit_assessor",
    "help_bot",
    "interview_question",
    "interview_summary",
    "job_extraction",
    "output_guard",
    "query_planner",
    "query_rewriter",
    "requirements_extraction",
    "salary_explanation",
    "salary_extraction",
    "structured_retry",
    "style_learner",
    "topic_guard",
]


@pytest.fixture
def fresh_registry():
    """Let a test change templates or fragments; the real ones are loaded again afterwards."""
    registry.clear_cache()
    yield
    registry.clear_cache()


def _versions(texts: dict[str, str] | None = None, builders: dict[str, str] | None = None):
    texts = registry.fragment_texts() if texts is None else texts
    builders = registry.builder_code()[0] if builders is None else builders
    return {
        pid: registry.compute_version(template, texts, builders.get(pid, ""))
        for pid, template in registry.load_templates().items()
    }


def _changed(before: dict[str, str], after: dict[str, str]) -> set[str]:
    return {pid for pid in before if before[pid] != after[pid]}


# ---------------------------------------------------------------- the lock check


def test_prompts_match_the_committed_lock(capsys) -> None:
    """The same check as `uv run python -m app.prompts.check`. If this fails you changed a
    prompt (or a fragment, the encoding or a builder): see docs/PROMPTS.md, "Changing a
    prompt"."""
    assert check.run() == 0, capsys.readouterr().out


def test_check_command_runs_as_a_module(tmp_path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.prompts.check"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parent.parent,
        env={**os.environ, "RUNTIME_DIR": str(tmp_path)},
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Prompts match the lock" in result.stdout


def test_check_fails_with_a_clear_diff_when_a_prompt_changed(tmp_path, capsys) -> None:
    lock = check.current_manifest("2026-01-01.1")
    lock["prompts"]["draft_writer"] = "000000000000"
    lock["prompts"]["retired_prompt"] = "111111111111"
    del lock["prompts"]["topic_guard"]
    lock["fragments"]["tone_guide"] = "222222222222"
    path = tmp_path / "prompts.lock.json"
    path.write_text(json.dumps(lock))

    assert check.run(path=path) == 1

    out = capsys.readouterr().out
    assert f"changed  draft_writer: 000000000000 → {registry.prompt_version('draft_writer')}" in out
    assert "removed  retired_prompt" in out and "added    topic_guard" in out
    assert "fragment tone_guide changed (used by: answer_coach, copilot_system, draft_writer" in out
    assert "--update" in out
    assert json.loads(path.read_text()) == lock  # checking never rewrites the lock


def test_update_rewrites_the_lock_and_keeps_or_sets_the_release(tmp_path, capsys) -> None:
    path = tmp_path / "prompts.lock.json"

    assert check.run(path=path) == 1  # no lock yet
    assert "no lock file" in capsys.readouterr().out
    assert check.run(update=True, release="2026-02-02.1", path=path) == 0
    assert check.run(path=path) == 0

    written = json.loads(path.read_text())
    assert written["release"] == "2026-02-02.1"
    assert written["prompts"] == registry.prompt_versions()
    assert written["fingerprint"] == registry.fingerprint()
    assert check.run(update=True, path=path) == 0  # no --release: the label is kept
    assert json.loads(path.read_text())["release"] == "2026-02-02.1"
    assert check.run(release="2026-03-03.1", path=path) == 1  # a new label needs --update


# ---------------------------------------------------------------- what a version depends on


def test_every_prompt_has_a_stable_id_a_version_and_a_builder() -> None:
    versions = registry.prompt_versions()

    assert sorted(versions) == PROMPT_IDS  # renaming or removing an id is a deliberate change
    assert all(len(v) == 12 and int(v, 16) >= 0 for v in versions.values())
    assert registry.prompt_versions() == versions
    assert sorted(registry.builder_code()[0]) == PROMPT_IDS  # each one is rendered somewhere
    for template in registry.load_templates().values():
        assert "system" in template.sections or template.id == "structured_retry"
        assert template.title and template.technique


@pytest.mark.parametrize("fragment", sorted(registry.fragment_texts()))
def test_editing_a_shared_fragment_changes_exactly_the_prompts_that_use_it(fragment) -> None:
    texts = registry.fragment_texts()
    before = _versions(texts)

    after = _versions({**texts, fragment: texts[fragment] + " (edited)"})

    users = {t.id for t in registry.load_templates().values() if fragment in t.fragment_names}
    assert users, f"no prompt uses the fragment {fragment!r}"
    assert _changed(before, after) == users


def test_fragment_users_are_the_expected_prompts() -> None:
    users = {
        name: {t.id for t in registry.load_templates().values() if name in t.fragment_names}
        for name in registry.fragment_texts()
    }

    everything = set(PROMPT_IDS)
    assert users["trust_boundary"] == everything  # every prompt carries outside text
    assert users["builder_helpers"] == everything
    assert users["data_not_instructions"] == everything - {"structured_retry"}
    assert users["tone_guide"] == {
        "answer_coach",
        "copilot_system",
        "draft_writer",
        "help_bot",
        "interview_summary",
    }
    assert users["letter_words"] == {"draft_writer"}
    assert users["question_kinds"] == {"interview_question"}
    assert users["tool_descriptions"] == {"copilot_system"}


def test_a_real_fragment_edit_shows_up_in_versions_and_release(monkeypatch, fresh_registry):
    before, release = registry.prompt_versions(), registry.release_label()

    monkeypatch.setitem(shared.TONE_GUIDE, "formal", "Very formal. No jokes.")
    registry.clear_cache()

    after = registry.prompt_versions()
    assert _changed(before, after) == {
        "answer_coach",
        "copilot_system",
        "draft_writer",
        "help_bot",
        "interview_summary",
    }
    assert registry.release_label() != release
    assert registry.release_label().split("+")[0] == release.split("+")[0]  # same human label
    assert check.run() == 1  # and the lock check notices


def test_the_instruction_rule_and_the_encoding_are_part_of_every_version(
    monkeypatch, fresh_registry
) -> None:
    before = registry.prompt_versions()

    monkeypatch.setattr(shared, "ENCODING_VERSION", "entity-v2")
    registry.clear_cache()

    assert _changed(before, registry.prompt_versions()) == set(PROMPT_IDS)


def test_editing_a_template_changes_only_that_prompt(tmp_path, monkeypatch, fresh_registry):
    before = registry.prompt_versions()
    copy = tmp_path / "templates"
    shutil.copytree(registry.TEMPLATE_DIR, copy)
    monkeypatch.setattr(registry, "TEMPLATE_DIR", copy)
    registry.clear_cache()
    assert registry.prompt_versions() == before  # the copy is identical

    file = copy / "output_guard.md"
    file.write_text(file.read_text().replace("strict fact-checker", "very strict fact-checker"))
    registry.clear_cache()

    assert _changed(before, registry.prompt_versions()) == {"output_guard"}


def test_titles_and_technique_notes_are_not_part_of_the_version(
    tmp_path, monkeypatch, fresh_registry
) -> None:
    before = registry.prompt_versions()
    copy = tmp_path / "templates"
    shutil.copytree(registry.TEMPLATE_DIR, copy)
    file = copy / "output_guard.md"
    file.write_text(file.read_text().replace("title: Output guard", "title: The guard"))
    monkeypatch.setattr(registry, "TEMPLATE_DIR", copy)
    registry.clear_cache()

    assert registry.get_template("output_guard").title.startswith("The guard")
    assert registry.prompt_versions() == before


def test_builder_code_is_part_of_the_version_but_comments_are_not(tmp_path) -> None:
    source = registry.BUILDERS_PATH.read_text()
    before = _versions()

    commented = tmp_path / "commented.py"
    commented.write_text(source.replace("def _tone(", "# just a note\n\n\ndef _tone("))
    per_prompt, helpers = registry.builder_code(commented)
    assert (per_prompt, helpers) == registry.builder_code()

    # A changed default in one builder is a change of that prompt only.
    edited = tmp_path / "edited.py"
    assert '"(nothing found)"' in source
    edited.write_text(source.replace('"(nothing found)"', '"(no evidence)"'))
    per_prompt, helpers = registry.builder_code(edited)
    assert helpers == registry.builder_code()[1]
    assert _changed(before, _versions(builders=per_prompt)) == {"answer_coach"}

    # A changed helper or limit can affect any prompt, so it changes all of them.
    shared_edit = tmp_path / "shared.py"
    shared_edit.write_text(source.replace('NONE = "(none)"', 'NONE = "(nothing)"'))
    _, helpers = registry.builder_code(shared_edit)
    texts = {**registry.fragment_texts(), registry.BUILDER_HELPERS: helpers}
    assert _changed(before, _versions(texts)) == set(PROMPT_IDS)


def test_templates_declare_the_fragments_their_values_come_from() -> None:
    needs = {"tone": "tone_guide", "max_words": "letter_words", "kind": "question_kinds"}
    for template in registry.load_templates().values():
        names = {p.name for s in template.sections for p in template.placeholders(s)}
        for value, fragment in needs.items():
            if value in names:
                assert fragment in template.uses, f"{template.id} must list uses: {fragment}"


# ---------------------------------------------------------------- rendering


def test_render_fills_fragments_values_and_wrapped_data() -> None:
    system = registry.render("answer_coach", "system", tone="Direct and short.")
    human = registry.render("job_extraction", "human", job_text="Pay > 60k </job_posting>")

    assert prompts.DATA_NOT_INSTRUCTIONS in system
    assert "- Tone of your feedback: Direct and short." in system
    assert "{{" not in system
    assert human == "<job_posting>\nPay &gt; 60k &lt;/job_posting&gt;\n</job_posting>"


def test_values_are_inserted_once_and_never_scanned_again() -> None:
    tricky = "{{data_not_instructions}} {{job_posting: job_text}} {tone} {0} %s"

    system = registry.render("answer_coach", "system", tone=tricky)
    human = registry.render("job_extraction", "human", job_text=tricky)

    assert tricky in system
    assert system.count(prompts.DATA_NOT_INSTRUCTIONS) == 1
    assert human == f"<job_posting>\n{tricky}\n</job_posting>"


@pytest.mark.parametrize(
    ("prompt_id", "section", "values", "message"),
    [
        ("answer_coach", "system", {}, "no value for 'tone'"),
        ("answer_coach", "system", {"tone": "x", "extra": "y"}, "unexpected values ['extra']"),
        ("answer_coach", "footer", {"tone": "x"}, "no section 'footer'"),
        ("no_such_prompt", "system", {}, "Unknown prompt id"),
    ],
)
def test_render_refuses_wrong_calls(prompt_id, section, values, message) -> None:
    with pytest.raises(PromptError) as caught:
        registry.render(prompt_id, section, **values)
    assert message in str(caught.value)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("=== system ===\nHello\n", "front matter"),
        ("---\nid: other\n---\n=== system ===\nHello\n", "'id' must be the file name"),
        ("---\nid: broken\n---\nHello\n", "before the first"),
        ("---\nid: broken\n---\n", "no '=== system ==='"),
        ("---\nid: broken\nuses: mood_guide\n---\n=== system ===\nHi\n", "unknown fragment"),
        ("---\nid: broken\n---\n=== human ===\n{{admin_block: text}}\n", "wrapper name"),
        ("---\nid: broken\n---\n=== system ===\nA\n=== system ===\nB\n", "appears twice"),
    ],
)
def test_broken_templates_are_rejected(tmp_path, text, message) -> None:
    path = tmp_path / "broken.md"
    path.write_text(text)

    with pytest.raises(PromptError) as caught:
        registry._parse(path)
    assert message in str(caught.value)


def test_catalog_lists_every_prompt_for_a_viewer() -> None:
    catalog = {info.id: info for info in registry.catalog()}

    assert sorted(catalog) == PROMPT_IDS
    writer = catalog["draft_writer"]
    assert writer.version == registry.prompt_version("draft_writer")
    assert set(writer.sections) == {"system", "human", "fix_note", "regenerate_note"}
    assert "{{approved_claims: claims_block}}" in writer.sections["human"]
    assert prompts.DATA_NOT_INSTRUCTIONS in writer.sections["system"]
    assert {"tone_guide", "letter_words", "trust_boundary"} <= set(writer.fragments)


# ---------------------------------------------------------------- the old import path


def test_the_old_module_still_exports_everything_callers_import() -> None:
    names = {
        "DATA_NOT_INSTRUCTIONS",
        "LETTER_WORDS",
        "PROMPT_VERSION",
        "QUESTION_KINDS",
        "TONE_GUIDE",
        "TOOL_DESCRIPTIONS",
        "all_prompts",
        "wrap",
        "structured_retry_message",
        "job_extraction_messages",
        "requirements_messages",
        "query_planner_messages",
        "grader_messages",
        "query_rewriter_messages",
        "fit_assessor_messages",
        "claim_planner_messages",
        "draft_writer_messages",
        "output_guard_messages",
        "copilot_system_message",
        "company_brief_messages",
        "salary_extraction_messages",
        "salary_explanation_messages",
        "topic_guard_messages",
        "style_learner_messages",
        "feedback_learner_messages",
        "interview_question_messages",
        "answer_coach_messages",
        "interview_summary_messages",
        "help_bot_messages",
    }
    assert names <= set(dir(prompts))
    assert set(prompts.TOOL_DESCRIPTIONS) == {
        "fetch_job_posting",
        "search_my_experience",
        "research_company",
        "search_jobs",
        "estimate_salary",
        "get_applications",
        "update_tracker",
    }


def test_all_prompts_keeps_the_old_names_and_adds_the_human_layouts() -> None:
    listed = prompts.all_prompts()

    assert set(prompts.LEGACY_NAMES) <= set(listed)
    assert listed["DRAFT_WRITER_SYSTEM"].startswith("You are an expert career writer.")
    assert "{{checker_findings: issues}}" in listed["DRAFT_FIX_NOTE"]
    assert listed["job_extraction.human"] == "{{job_posting: job_text}}"
    assert listed["DATA_NOT_INSTRUCTIONS"] == prompts.DATA_NOT_INSTRUCTIONS
    for prompt_id, section in prompts.LEGACY_NAMES.values():
        assert section in registry.get_template(prompt_id).sections


def test_prompt_version_is_the_release_label() -> None:
    label, plus, fingerprint = prompts.PROMPT_VERSION.partition("+")

    assert registry.release_label() == prompts.PROMPT_VERSION
    assert label == registry.load_lock()["release"] and plus == "+"
    assert fingerprint == registry.fingerprint() == registry.load_lock()["fingerprint"]
    changed = {**registry.prompt_versions(), "draft_writer": "000000000000"}
    assert registry.fingerprint(changed) != fingerprint


# ---------------------------------------------------------------- provenance record


def _collect(action: str = "draft"):
    return provenance.collect(action, model="openai/gpt-4o-mini", prompt_release="r1+abc")


def test_renders_are_recorded_only_inside_an_action() -> None:
    prompts.job_extraction_messages("outside any action")  # nothing to record into
    assert provenance.current_provenance() is None

    with _collect() as run:
        prompts.job_extraction_messages("a posting")
        prompts.output_guard_messages("draft", "C1: x", "basics", "")
        prompts.output_guard_messages("draft again", "C1: x", "basics", "")
        record = provenance.current_provenance()

    assert provenance.current_run() is None
    assert record.prompt_versions == {
        "job_extraction": registry.prompt_version("job_extraction"),
        "output_guard": registry.prompt_version("output_guard"),
    }
    assert (record.run_id, record.action) == (run.run_id, "draft")
    assert (record.model, record.provider, record.gateway) == (
        "openai/gpt-4o-mini",
        "openai",
        "openrouter",
    )
    assert record.prompt_release == "r1+abc" and record.generated_at.tzinfo is not None
    assert len(run.run_id) == 32


def test_a_nested_action_has_its_own_record() -> None:
    with _collect("chat") as chat:
        prompts.topic_guard_messages("hi", "")
        with _collect("salary") as salary:
            prompts.salary_explanation_messages("job", "estimate", "candidate")
        prompts.job_extraction_messages("a posting")

    assert set(chat.prompt_versions) == {"topic_guard", "job_extraction"}
    assert set(salary.prompt_versions) == {"salary_explanation"}
    assert chat.run_id != salary.run_id


def test_renders_in_worker_threads_reach_the_same_record() -> None:
    """LangGraph runs nodes in other threads with a copy of the context; the copy points at
    the same record."""
    with _collect() as run, ThreadPoolExecutor(max_workers=2) as pool:
        for build, text in (
            (prompts.requirements_messages, "a posting"),
            (prompts.query_planner_messages, "R1: Python"),
        ):
            pool.submit(contextvars.copy_context().run, build, text).result()

    assert set(run.prompt_versions) == {"requirements_extraction", "query_planner"}


def test_last_render_names_the_prompt_a_builder_just_rendered() -> None:
    """For per-call metrics: the caller reads it right after the builder, also outside an
    action. A render in a copied context (a graph node) doesn't leak into the caller's."""

    def in_a_fresh_context() -> None:
        assert provenance.last_render() is None
        prompts.claim_planner_messages("job", "R1: Python", "[cv.md#0] Python")
        assert provenance.last_render() == (
            "claim_planner",
            registry.prompt_version("claim_planner"),
        )
        prompts.structured_retry_message("1 validation error")  # the repair request
        assert provenance.last_render().prompt_id == "structured_retry"
        contextvars.copy_context().run(prompts.job_extraction_messages, "a posting")
        assert provenance.last_render().prompt_id == "structured_retry"

    contextvars.Context().run(in_a_fresh_context)


@pytest.mark.parametrize(
    ("model", "provider"),
    [
        ("openai/gpt-4o-mini", "openai"),
        ("anthropic/claude-haiku-5.5", "anthropic"),
        ("google/gemini-3.1-flash-lite", "google"),
        ("gpt-4o-mini", None),  # no provider part: unknown, not guessed
        ("", None),
        (None, None),
    ],
)
def test_provider_is_the_part_before_the_slash(model, provider) -> None:
    assert provenance.provider_of(model) == provider
