# What: tests for the typed graph-state fields of review finding E (`regenerate`,
#       `learned_rules`, `review_action`) and, above all, for compatibility with graph state
#       saved BEFORE they were typed: plain dicts and strings in a checkpoint file.
# Why: a user may have a job paused at a review, or a finished run with learned rules, saved
#      by the previous version. After the upgrade that state must load, show and resume.
# How the old state is built: the checkpoint is written to a real SQLite file with the old
#      shapes (a dict for `regenerate`, dicts in `learned_rules`, a bare string for
#      `review_action`), the connection is closed, and a NEW graph on a NEW connection reads
#      and continues it, which is what happens across an upgrade and restart.
# Used by: pytest.

import pytest
from langgraph.types import Command

from app.agent.application_graph import (
    _after_draft_review,
    _after_fit_review,
    build_application_graph,
    thread_config,
)
from app.agent.checkpoint import close_checkpointers, make_checkpointer
from app.agent.state import (
    CHECKPOINT_TYPES,
    DraftReviewDecision,
    Drafts,
    FitReviewDecision,
    LearnedRuleRef,
    RegenerateRequest,
    StyleRule,
    as_learned_rule,
    as_learned_rules,
    as_regenerate,
    as_review_action,
)
from app.memory import store
from app.services import applications, learning
from tests.graph_fakes import POSTING, FakeMemory, make_deps, make_llm

OLD_REGENERATE = {"section": "cv_bullets", "instruction": "shorter, please"}
APPROVE_TWO = {
    "decisions": [
        {"id": "C1", "action": "approve"},
        {"id": "C2", "action": "approve"},
        {"id": "C3", "action": "remove"},
    ]
}
CONFIG = thread_config("job-7")


def open_graph(path, deps):
    """A graph on a fresh connection to the checkpoint file (as after a restart)."""
    return build_application_graph(deps, make_checkpointer(path))


def run_to_draft_review(path, deps):
    graph = open_graph(path, deps)
    graph.invoke({"raw_input": POSTING, "job_id": 7}, CONFIG)
    graph.invoke(Command(resume={"action": "continue"}), CONFIG)
    graph.invoke(Command(resume=APPROVE_TWO), CONFIG)
    assert graph.get_state(CONFIG).next == ("draft_review",)
    return graph


# ---------------------------------------------------------------- the tolerant readers


def test_regenerate_reader_accepts_the_model_the_old_dict_and_nothing() -> None:
    typed = RegenerateRequest(section="cv_bullets", instruction="shorter")

    assert as_regenerate(typed) is typed
    assert as_regenerate({"section": "cv_bullets", "instruction": "shorter"}) == typed
    assert as_regenerate(None) is None
    assert as_regenerate({}) is None  # the old code tested the dict for truth
    assert as_regenerate("cv_bullets") is None  # not a shape any version wrote
    # The old code regenerated the letter for anything that wasn't "cv_bullets".
    assert as_regenerate({"section": "summary"}).section == "cover_letter"
    assert as_regenerate({"section": "cover_letter", "instruction": None}).instruction == ""


def test_learned_rule_reader_accepts_models_and_old_dicts_mixed() -> None:
    typed = LearnedRuleRef(key="k1", rule="Avoid 'synergy'")

    assert as_learned_rule(typed) is typed
    assert as_learned_rule({"key": "k1", "rule": "Avoid 'synergy'"}) == typed
    assert as_learned_rule({"rule": "no key: nothing could undo it"}) is None
    assert as_learned_rules([typed, {"key": "k2", "rule": "Shorter"}, {"rule": "x"}, 7]) == [
        typed,
        LearnedRuleRef(key="k2", rule="Shorter"),
    ]
    assert as_learned_rules(None) == [] and as_learned_rules("oops") == []


def test_review_action_reader_knows_exactly_the_three_actions() -> None:
    assert [as_review_action(a) for a in ("continue", "stop", "add_context")] == [
        "continue",
        "stop",
        "add_context",
    ]
    assert as_review_action(None) is None
    assert as_review_action("maybe") is None and as_review_action({"action": "stop"}) is None


def test_the_types_match_their_producers_and_consumers() -> None:
    """What the review nodes produce is what the state field holds."""
    decision = DraftReviewDecision(action="regenerate", section="cv_bullets", instruction="x")
    request = RegenerateRequest(section=decision.section, instruction=decision.instruction)
    assert request.section == "cv_bullets"
    with pytest.raises(ValueError):
        RegenerateRequest(section="summary")
    assert FitReviewDecision(action="stop").action == as_review_action("stop")
    with pytest.raises(ValueError):
        FitReviewDecision(action="maybe")


def test_routing_reads_old_and_new_shapes_the_same_way() -> None:
    for regenerate in (OLD_REGENERATE, RegenerateRequest(section="cv_bullets")):
        assert _after_draft_review({"regenerate": regenerate}) == "draft_materials"
    for nothing in (None, {}):
        assert _after_draft_review({"regenerate": nothing}) == "learn_from_edits"
    assert _after_draft_review({}) == "learn_from_edits"

    assert _after_fit_review({"review_action": "add_context"}) == "retrieve_evidence"
    assert _after_fit_review({"review_action": "stop"}) == "save_to_tracker"
    assert _after_fit_review({"review_action": "continue"}) == "plan_claims"
    assert _after_fit_review({"review_action": "something-old"}) == "plan_claims"


# ---------------------------------------------------------------- the serializer allowlist


def test_the_new_types_are_on_the_checkpoint_allowlist(tmp_path) -> None:
    assert RegenerateRequest in CHECKPOINT_TYPES and LearnedRuleRef in CHECKPOINT_TYPES
    serde = make_checkpointer(tmp_path / "c.db").serde

    for value in (
        RegenerateRequest(section="cv_bullets", instruction="shorter"),
        [LearnedRuleRef(key="k1", rule="Avoid 'synergy'")],
    ):
        revived = serde.loads_typed(serde.dumps_typed(value))
        assert revived == value and type(revived) is type(value)


def test_state_written_by_the_new_code_comes_back_typed(tmp_path) -> None:
    path = tmp_path / "checkpoints.db"
    llm = make_llm()
    graph = run_to_draft_review(path, make_deps(llm))
    graph.update_state(
        CONFIG,
        {"regenerate": RegenerateRequest(section="cv_bullets", instruction="shorter")},
        as_node="draft_review",
    )
    close_checkpointers()

    values = open_graph(path, make_deps(llm)).get_state(CONFIG).values

    assert values["regenerate"] == RegenerateRequest(section="cv_bullets", instruction="shorter")
    assert isinstance(values["regenerate"], RegenerateRequest)


# ---------------------------------------------------------------- old checkpoints resume


def test_a_regenerate_request_saved_by_the_old_version_is_carried_out(tmp_path) -> None:
    """The run was stopped right after the user asked to regenerate the CV bullets: the
    checkpoint holds the old dict and `draft_materials` is next."""
    path = tmp_path / "checkpoints.db"
    graph = run_to_draft_review(path, make_deps())
    letter_before = graph.get_state(CONFIG).values["drafts"].cover_letter
    graph.update_state(
        CONFIG,
        {"regenerate": dict(OLD_REGENERATE), "draft_attempts": 0, "guard_issues": []},
        as_node="draft_review",  # what the old draft_review node wrote
    )
    close_checkpointers()  # "the app was upgraded and restarted"

    llm, memory = make_llm(), FakeMemory()
    graph = open_graph(path, make_deps(llm, memory=memory))
    saved = graph.get_state(CONFIG)
    assert saved.values["regenerate"] == OLD_REGENERATE  # really the old shape on disk
    assert type(saved.values["regenerate"]) is dict
    assert saved.next == ("draft_materials",)

    graph.invoke(None, CONFIG)  # continue from the checkpoint

    state = graph.get_state(CONFIG)
    assert state.next == ("draft_review",)
    # The new bullets are approved claims word for word: the Python checks settle them, so
    # the LLM judge isn't asked.
    assert llm.schemas_called() == ["Drafts"]
    assert state.values["fact_check"].judge == "not_needed"
    prompt = llm.calls[0][1][-1].content
    assert "shorter, please" in prompt and "CV bullets" in prompt
    # Only the bullets were regenerated: the letter is exactly the one from before.
    assert state.values["drafts"].cover_letter == letter_before
    assert [(job, edited) for job, _, edited in memory.drafts] == [(7, False)]

    graph.invoke(Command(resume={"action": "accept"}), CONFIG)  # and the run can finish
    finished = graph.get_state(CONFIG)
    assert finished.next == () and finished.values["regenerate"] is None


def test_a_new_regenerate_request_after_the_upgrade_is_stored_typed(tmp_path) -> None:
    path = tmp_path / "checkpoints.db"
    graph = run_to_draft_review(path, make_deps())
    graph.update_state(CONFIG, {"regenerate": dict(OLD_REGENERATE)}, as_node="draft_review")
    graph.invoke(None, CONFIG)

    graph.invoke(
        Command(resume={"action": "regenerate", "section": "cover_letter", "instruction": "x"}),
        CONFIG,
    )

    assert graph.get_state(CONFIG).values["regenerate"] == RegenerateRequest(
        section="cover_letter", instruction="x"
    )


def test_an_old_fit_review_answer_routes_the_resumed_run(tmp_path) -> None:
    path = tmp_path / "checkpoints.db"
    graph = open_graph(path, make_deps())
    graph.invoke({"raw_input": POSTING, "job_id": 7}, CONFIG)
    graph.update_state(CONFIG, {"review_action": "stop"}, as_node="fit_review")  # a bare str
    close_checkpointers()

    graph = open_graph(path, make_deps())
    assert graph.get_state(CONFIG).next == ("save_to_tracker",)
    graph.invoke(None, CONFIG)

    state = graph.get_state(CONFIG)
    assert state.next == () and state.values["review_action"] == "stop"


def test_a_finished_run_saved_by_the_old_version_still_shows_and_undoes(
    fake_app, app_db, monkeypatch
) -> None:
    """The service and the Streamlit page read `learned_rules` and `review_action` of a run
    that finished before the upgrade."""
    job_id = applications.add_job(POSTING).job_id
    assert applications.submit_fit_review(job_id, "continue").ok
    assert applications.submit_claim_review(job_id, APPROVE_TWO["decisions"]).ok
    assert applications.submit_draft_review(job_id, "accept").ok
    key = store.add_style_rule(StyleRule(rule="Avoid the word 'synergy'", source="edit_diff"))
    old_rules = [{"key": key, "rule": "Avoid the word 'synergy'"}, {"key": "gone", "rule": "x"}]
    config = applications.job_config(job_id)
    applications.get_graph().update_state(
        config, {"learned_rules": old_rules, "review_action": "continue"}
    )
    close_checkpointers()

    graph = open_graph(app_db / "checkpoints.db", fake_app)  # a new connection reads it
    raw = graph.get_state(config).values
    assert raw["learned_rules"] == old_rules and type(raw["learned_rules"][0]) is dict
    monkeypatch.setattr(applications, "get_graph", lambda: graph)

    view = applications.get_workflow_view(job_id)

    assert (view.stage, view.review_action) == ("finished", "continue")
    assert view.learned_rules == [
        LearnedRuleRef(key=key, rule="Avoid the word 'synergy'"),
        LearnedRuleRef(key="gone", rule="x"),
    ]
    # What the Documents tab does: the run's rules plus the page's own session list (dicts).
    session_list = [{"key": key, "rule": "Avoid the word 'synergy'"}]
    shown = learning.still_saved(view.learned_rules + session_list)
    assert [(rule.key, rule.rule) for rule in shown][0] == (key, "Avoid the word 'synergy'")
    assert all(rule.key != "gone" for rule in shown)  # undone rules are not offered again
    learning.undo(key)
    assert learning.still_saved(view.learned_rules) == []


def test_old_and_new_drafts_load_side_by_side(tmp_path) -> None:
    """Types that were on the allowlist before (Drafts, …) still load next to the new ones."""
    path = tmp_path / "checkpoints.db"
    run_to_draft_review(path, make_deps())
    close_checkpointers()

    values = open_graph(path, make_deps()).get_state(CONFIG).values

    assert isinstance(values["drafts"], Drafts) and values["guard_status"] == "checked"
    assert values.get("regenerate") is None and values.get("learned_rules", []) == []
