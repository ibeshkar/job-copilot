# What: two-user tests of everything the app learns from feedback: style rules, confirmed
#       facts and ratings. Each test acts as Alice, then as Bob, on one database and one
#       memory store.
# Why: a preference one person taught the app must never shape another person's letters.
#      Learned rules live in the memory store under the owner's namespace and ratings carry
#      the owner's id; these tests prove that every reader the writer and the fact-checker
#      use (the store, `default_deps()`, the learning services, the workflow's prompts) sees
#      the current user's rules only. All offline, with the scripted LLM from graph_fakes.
# Used by: pytest.

from app.agent.deps import default_deps
from app.agent.nodes.drafting import find_avoided_phrases
from app.agent.state import (
    Drafts,
    ProposedStyleRule,
    StyleRule,
    StyleRuleProposal,
)
from app.db import repo
from app.identity import LOCAL_USER, UserContext, use_user
from app.memory import store
from app.memory.store import Fact
from app.services import applications, learning, my_data
from tests.graph_fakes import PASSIONATE, POSTING, make_llm, passionate_writer

ALICE = UserContext(id=11, namespace="ualice")
BOB = UserContext(id=12, namespace="ubob")
KEEP_TWO = [
    {"id": "C1", "action": "approve"},
    {"id": "C2", "action": "approve"},
    {"id": "C3", "action": "remove"},
]
ALICE_RULE = StyleRule(
    rule="Avoid the word 'passionate'", source="edit_diff", avoid_phrases=["passionate"]
)


def _drafts(letter: str) -> Drafts:
    return Drafts(cv_bullets=["Built a RAG chatbot."], cover_letter=letter, used_claim_ids=[])


def _prompts(llm, schema: str) -> list[str]:
    """Every prompt (system + human text) the scripted model got for one output schema."""
    return [
        "\n".join(str(message.content) for message in messages)
        for name, messages in llm.calls
        if name == schema
    ]


# ---------------------------------------------------------------- the memory store


def test_style_rules_and_facts_are_invisible_to_other_users(app_db) -> None:
    with use_user(ALICE):
        rule_key = store.add_style_rule(ALICE_RULE)
        fact_key = store.add_fact(Fact(text="Led a team of three volunteers", job_id=1))

    with use_user(BOB):
        assert store.list_style_rules() == {}
        assert store.list_facts() == {}
        # Bob can't change or remove Alice's entries either, even with their keys.
        store.delete_style_rule(rule_key)
        store.delete_fact(fact_key)
        store.add_style_rule(StyleRule(rule="Keep sentences short", source="explicit"))
    assert store.list_style_rules() == {}  # the pre-accounts local user has none either
    assert LOCAL_USER.namespace not in (ALICE.namespace, BOB.namespace)

    with use_user(ALICE):
        assert [r.rule for r in store.list_style_rules().values()] == [ALICE_RULE.rule]
        assert [f.text for f in store.list_facts().values()] == ["Led a team of three volunteers"]
    with use_user(BOB):
        assert [r.rule for r in store.list_style_rules().values()] == ["Keep sentences short"]


def test_the_writer_and_the_fact_checker_read_only_the_current_users_rules(app_db) -> None:
    with use_user(ALICE):
        store.add_style_rule(ALICE_RULE)
        store.add_fact(Fact(text="Led a team of three volunteers"))
    deps = default_deps()  # what the real graph nodes use
    letter = f"Dear team. {PASSIONATE}"

    with use_user(ALICE):
        assert [r.rule for r in deps.list_style_rules()] == [ALICE_RULE.rule]
        assert deps.list_facts() == ["Led a team of three volunteers"]
        # The output guard's banned-word check, with the rules it would read.
        assert [i.quote for i in find_avoided_phrases(letter, deps.list_style_rules())] == [
            "passionate"
        ]
    with use_user(BOB):
        assert deps.list_style_rules() == []
        assert deps.list_facts() == []
        assert find_avoided_phrases(letter, deps.list_style_rules()) == []
        assert my_data.load().style_rules == {}  # the Memory page


# ---------------------------------------------------------------- learning from feedback


def test_learning_from_ratings_reads_and_writes_only_the_current_user(app_db) -> None:
    proposal = StyleRuleProposal(
        rules=[ProposedStyleRule(rule="Keep the letter under 200 words", avoid_phrases=[])]
    )
    with use_user(ALICE), repo.session_scope() as session:
        repo.add_feedback(session, "letter", -1, "alice: far too long")
        repo.add_feedback(session, "letter", -1, "alice: too long again")

    # Bob has one complaint of his own. Alice's two must not make it "a pattern".
    bob_llm = make_llm({StyleRuleProposal: proposal})
    with use_user(BOB):
        with repo.session_scope() as session:
            repo.add_feedback(session, "letter", -1, "bob: too stiff")
            assert [f.comment for f in repo.list_feedback(session)] == ["bob: too stiff"]
        assert learning.learn_from_ratings("letter", llm=bob_llm) == []
        assert bob_llm.calls == []
        with repo.session_scope() as session:
            repo.add_feedback(session, "letter", -1, "bob: still too stiff")
        [learned] = learning.learn_from_ratings("letter", llm=bob_llm)
        assert learned.key in store.list_style_rules()

    [prompt] = _prompts(bob_llm, "StyleRuleProposal")
    assert "bob: too stiff" in prompt and "bob: still too stiff" in prompt
    assert "alice" not in prompt
    with use_user(ALICE):
        assert store.list_style_rules() == {}  # Bob's lesson is Bob's
        alice_llm = make_llm({StyleRuleProposal: proposal})
        [own] = learning.learn_from_ratings("letter", llm=alice_llm)
        assert "bob" not in _prompts(alice_llm, "StyleRuleProposal")[0]
        assert list(store.list_style_rules()) == [own.key]


def test_learning_from_an_edit_never_shows_another_users_rules_to_the_model(app_db) -> None:
    with use_user(ALICE):
        store.add_style_rule(StyleRule(rule="Never mention my hobby, sailing", source="explicit"))
    llm = make_llm()
    before, after = _drafts(f"Hi. {PASSIONATE}"), _drafts("Hi. I enjoy building AI products.")

    with use_user(BOB):
        learned = learning.learn_from_edit(1, before, after, llm=llm)

        assert [r.rule for r in learned] == ["Avoid the word 'passionate'"]
        assert [r.rule for r in store.list_style_rules().values()] == [learned[0].rule]
    [prompt] = _prompts(llm, "StyleRuleProposal")
    assert "sailing" not in prompt  # the "rules you already know" block is Bob's alone
    with use_user(ALICE):
        assert [r.rule for r in store.list_style_rules().values()] == [
            "Never mention my hobby, sailing"
        ]
        assert learning.still_saved([{"key": learned[0].key, "rule": learned[0].rule}]) == []


# ---------------------------------------------------------------- the whole workflow


def _rules_blocks(llm) -> list[str]:
    """The <learned_style_rules> block of every drafting prompt the scripted model got."""
    return [
        str(messages[-1].content)
        .split("<learned_style_rules>")[1]
        .split("</learned_style_rules>")[0]
        for name, messages in llm.calls
        if name == "Drafts"
    ]


def test_a_rule_alice_taught_never_reaches_bobs_drafts(fake_app) -> None:
    """Alice bans "passionate". Her writer gets the rule and her letter follows it; Bob's
    writer never sees it, his draft is not checked against it, and his memory stays empty."""
    fake_app.llm = make_llm({Drafts: passionate_writer})
    with use_user(ALICE):
        store.add_style_rule(ALICE_RULE)

    def draft_as(user: UserContext) -> tuple[int, applications.WorkflowView]:
        with use_user(user):
            job_id = applications.add_job(POSTING).job_id
            assert applications.submit_fit_review(job_id, "continue").ok
            assert applications.submit_claim_review(job_id, KEEP_TWO).ok
            return job_id, applications.get_workflow_view(job_id)

    bob_job, bob_view = draft_as(BOB)
    bob_blocks = _rules_blocks(fake_app.llm)
    alice_job, alice_view = draft_as(ALICE)
    alice_blocks = _rules_blocks(fake_app.llm)[len(bob_blocks) :]

    # Bob: no drafting prompt carried Alice's rule, and nothing in his fact check is a
    # broken style rule (the Python check for banned words read his empty list).
    assert bob_blocks and all(ALICE_RULE.rule not in block for block in bob_blocks)
    assert not [i for i in bob_view.guard_issues if "style rule" in i.reason.lower()]
    # Alice: her rule reached her writer, which followed it.
    assert alice_blocks and all(ALICE_RULE.rule in block for block in alice_blocks)
    assert "passionate" not in alice_view.drafts.cover_letter.text

    with use_user(BOB):
        assert store.list_style_rules() == {}
        assert applications.get_workflow_view(bob_job).learned_rules == []
    with use_user(ALICE):
        assert len(store.list_style_rules()) == 1
        assert applications.get_workflow_view(alice_job).stage == "draft_review"
