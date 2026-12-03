# What: tests for "What I know about you": remembered facts and style rules (view, edit,
#       delete), the usage summary, and "Delete all my data".
# Why: users control what is remembered. Every item belongs to one user, a key of another
#      user does not exist for you, and deleting everything removes one user's data only.

from app.db import repo
from app.identity import LOCAL_USER, use_user
from tests.api_helpers import API, api  # noqa: F401
from tests.graph_fakes import UNSUPPORTED_CLAIM


def _memory(client) -> dict:
    return client.get(f"{API}/insights/memory").json()


def _job_with_a_confirmed_fact(api) -> int:  # noqa: F811
    """A job taken through the claim check with one claim the user vouched for."""
    job_id = api.to_claim_check()
    claims = api.snapshot(job_id)["claims"]
    api.post_run(
        f"/jobs/{job_id}/workflow/claim-review",
        json={"decisions": [{"id": c["id"], "action": "approve"} for c in claims]},
    )
    return job_id


def test_memory_shows_what_is_remembered_and_starts_empty(api) -> None:  # noqa: F811
    empty = _memory(api.client)
    assert empty["is_empty"] is True and empty["profile"] is None
    assert (empty["facts"], empty["style_rules"], empty["documents"]) == ([], [], [])
    assert empty["preferences"]["tone"] == "friendly"

    api.set_up()
    job_id = _job_with_a_confirmed_fact(api)

    memory = _memory(api.client)
    assert memory["is_empty"] is False and memory["profile"]["name"] == "Alex Novak"
    assert [d["filename"] for d in memory["documents"]] == [
        "documind_project.md",
        "synthetic_cv.md",
    ]
    assert [(f["text"], f["job_id"]) for f in memory["facts"]] == [(UNSUPPORTED_CLAIM, job_id)]


def test_facts_can_be_reworded_and_deleted(api) -> None:  # noqa: F811
    api.set_up()
    _job_with_a_confirmed_fact(api)
    client = api.client
    key = _memory(client)["facts"][0]["key"]

    reworded = client.patch(f"{API}/insights/facts/{key}", json={"text": "Led a team of three."})
    assert reworded.status_code == 200 and reworded.json()["text"] == "Led a team of three."
    too_short = client.patch(f"{API}/insights/facts/{key}", json={"text": "No"})
    assert too_short.status_code == 422 and "text" in too_short.json()["error"]["fields"]
    assert _memory(client)["facts"][0]["text"] == "Led a team of three."

    assert client.delete(f"{API}/insights/facts/{key}").status_code == 204
    assert _memory(client)["facts"] == []
    assert client.delete(f"{API}/insights/facts/{key}").status_code == 404
    assert (
        client.patch(f"{API}/insights/facts/{key}", json={"text": "Hello there"}).status_code == 404
    )


def test_style_rules_can_be_added_reworded_and_deleted(api) -> None:  # noqa: F811
    client = api.client

    added = client.post(f"{API}/insights/style-rules", json={"text": "Never use 'synergy'"})
    rule = added.json()
    assert added.status_code == 201 and rule["source"] == "explicit"
    bad = client.post(f"{API}/insights/style-rules", json={"text": "No"})
    assert bad.status_code == 422 and "rule" in bad.json()["error"]["fields"]

    changed = client.patch(
        f"{API}/insights/style-rules/{rule['key']}", json={"text": "Keep sentences short"}
    )
    assert changed.json()["rule"] == "Keep sentences short"
    assert [r["rule"] for r in _memory(client)["style_rules"]] == ["Keep sentences short"]

    assert client.delete(f"{API}/insights/style-rules/{rule['key']}").status_code == 204
    assert _memory(client)["style_rules"] == []
    assert client.post(f"{API}/insights/style-rules/{rule['key']}/undo").status_code == 404


def test_memory_items_are_private_to_their_user(api) -> None:  # noqa: F811
    api.set_up()
    _job_with_a_confirmed_fact(api)
    client = api.client
    rule_key = client.post(f"{API}/insights/style-rules", json={"text": "Avoid buzzwords"}).json()[
        "key"
    ]
    before = _memory(client)
    fact_key = before["facts"][0]["key"]
    bob = api.second_user()

    assert _memory(bob)["is_empty"] is True
    attempts = [
        bob.patch(f"{API}/insights/facts/{fact_key}", json={"text": "Bob was here."}),
        bob.delete(f"{API}/insights/facts/{fact_key}"),
        bob.patch(f"{API}/insights/style-rules/{rule_key}", json={"text": "Bob was here."}),
        bob.delete(f"{API}/insights/style-rules/{rule_key}"),
        bob.post(f"{API}/insights/style-rules/{rule_key}/undo"),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert _memory(client) == before


def test_usage_summary_counts_only_the_users_own_actions(api) -> None:  # noqa: F811
    with use_user(LOCAL_USER), repo.session_scope() as session:
        repo.log_usage(session, "analyse_fit", "openai/gpt-4o-mini", 9000, 1000, 0.0021, calls=4)
        repo.log_usage(session, "draft", "openai/gpt-4o-mini", 2000, 500, 0.0006, calls=2)

    summary = api.client.get(f"{API}/insights/usage").json()

    assert summary["all_time"]["total_tokens"] == 12500
    assert summary["all_time"]["label"] == "12.5k tokens · $0.0027"
    assert summary["period"] == summary["all_time"] and summary["budget_warning"] is None
    assert [(a["action"], a["runs"]) for a in summary["by_action"]] == [
        ("analyse_fit", 1),
        ("draft", 1),
    ]
    assert summary["by_model"][0]["name"] == "openai/gpt-4o-mini"
    assert summary["by_model"][0]["calls"] == 6 and summary["last_action"]["action"] == "draft"

    recent = api.client.get(f"{API}/insights/usage", params={"since": "2099-01-01T00:00:00Z"})
    assert recent.json()["period"]["total_tokens"] == 0
    bad = api.client.get(f"{API}/insights/usage", params={"since": "yesterday"})
    assert bad.status_code == 422 and "since" in bad.json()["error"]["fields"]

    bob = api.second_user()
    assert bob.get(f"{API}/insights/usage").json()["all_time"]["total_tokens"] == 0


def test_delete_all_needs_the_confirmation_word_and_spares_other_users(api) -> None:  # noqa: F811
    api.set_up()
    job_id = api.to_finished()
    thread_id = api.client.post(f"{API}/chat/threads").json()["id"]
    bob = api.second_user()
    api.set_up(bob)
    bob_job = api.to_fit_review(bob)
    bob_before = api.snapshot(bob_job, bob)

    for confirm in ("", "delete", "yes"):
        refused = api.client.post(f"{API}/insights/delete-all", json={"confirm": confirm})
        assert refused.status_code == 422
        assert refused.json()["error"]["code"] == "confirmation_required"
    assert api.client.get(f"{API}/jobs/{job_id}").status_code == 200  # nothing was deleted
    crossed = bob.post(f"{API}/insights/delete-all", json={})
    assert crossed.status_code == 422

    done = api.client.post(f"{API}/insights/delete-all", json={"confirm": "DELETE"})

    assert done.status_code == 200 and done.json()["deleted"] is True
    client = api.client
    assert _memory(client)["is_empty"] is True
    assert client.get(f"{API}/jobs").json() == []
    assert client.get(f"{API}/jobs/{job_id}/workflow").status_code == 404
    assert client.get(f"{API}/chat/threads").json() == []
    assert client.get(f"{API}/chat/threads/{thread_id}").status_code == 404
    assert client.get(f"{API}/documents/index").json()["indexed_chunks"] == 0
    assert client.get(f"{API}/insights/usage").json()["all_time"]["total_tokens"] == 0
    assert client.get(f"{API}/auth/me").status_code == 200  # the account and session stay
    assert client.get(f"{API}/profile/onboarding").json()["next_step"] == "profile"

    # Bob's data is untouched.
    assert api.snapshot(bob_job, bob) == bob_before
    assert len(bob.get(f"{API}/documents").json()["documents"]) == 2
    assert _memory(bob)["profile"]["name"] == "Alex Novak"
