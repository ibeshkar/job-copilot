# What: tests for the copilot chat endpoints: threads, messages as runs, the pending
#       approval as typed data, approve / reject by approval id, retry, and isolation.
# Why: the chat can change the board and open links. Both need the user's decision, and
#      that decision must cover exactly what the user was shown: the approval request names
#      only an id, the server looks up what is waiting, and a link is opened only if the
#      user typed it in their latest message or approved that exact address. The download
#      tests count the requests that reach an offline fake internet.

from langchain_core.messages import AIMessage

from app.utils.errors import LLMServiceError
from tests.api_helpers import API, api  # noqa: F401
from tests.copilot_fakes import FakeWeb, calls, fetch_tool, posting_page

USER_URL = "https://jobs.example.com/postings/42?ref=mail"
MODEL_URL = "https://jobs.example.com/postings/42?ref=mail&utm=model"
EVIL_URL = "https://evil.example.net/collect"


def _thread(api, client=None) -> str:  # noqa: F811
    response = (client or api.client).post(f"{API}/chat/threads")
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _say(api, thread_id: str, text: str, client=None, **kwargs) -> dict:  # noqa: F811
    return api.post_run(
        f"/chat/threads/{thread_id}/messages", client, json={"text": text}, **kwargs
    )


def _read(api, thread_id: str, client=None) -> dict:  # noqa: F811
    response = (client or api.client).get(f"{API}/chat/threads/{thread_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _fetch(url: str) -> AIMessage:
    return calls(("fetch_job_posting", {"url_or_text": url}))


def _web(api) -> FakeWeb:  # noqa: F811
    web = FakeWeb({USER_URL: posting_page(), MODEL_URL: posting_page()})
    api.use_chat_tools({"fetch_job_posting": fetch_tool(web.fetch)})
    return web


# ---------------------------------------------------------------- threads and messages


def test_threads_can_be_created_listed_read_and_deleted(api) -> None:  # noqa: F811
    client = api.client
    config = client.get(f"{API}/chat/config").json()
    assert len(config["starter_prompts"]) == 3 and config["max_chars"] == 4000
    assert client.get(f"{API}/chat/threads").json() == []

    first, second = _thread(api), _thread(api)
    api.chat_script(AIMessage("You have no applications yet."))
    _say(api, first, "Summarise my applications this week")

    listed = client.get(f"{API}/chat/threads").json()
    assert [t["id"] for t in listed] == [first, second]  # most recently used first
    assert listed[0]["title"] == "Summarise my applications this week"
    assert listed[1]["title"] == "New chat"
    empty = _read(api, second)
    assert empty["messages"] == [] and empty["pending_approval"] is None
    assert empty["can_retry"] is False and empty["latest_run"] is None

    assert client.delete(f"{API}/chat/threads/{first}").status_code == 204
    assert client.get(f"{API}/chat/threads/{first}").status_code == 404
    assert [t["id"] for t in client.get(f"{API}/chat/threads").json()] == [second]
    for unknown in ("chat-ffffffffffff", "job-1", "interview-1", "nonsense"):
        assert client.get(f"{API}/chat/threads/{unknown}").status_code == 404, unknown
        sent = client.post(f"{API}/chat/threads/{unknown}/messages", json={"text": "Hello there"})
        assert sent.status_code == 404, unknown


def test_a_message_is_a_run_and_a_repeated_request_asks_the_model_once(api) -> None:  # noqa: F811
    thread_id = _thread(api)
    api.chat_script(AIMessage("Apply to Lumen Health next."), AIMessage("(never sent)"))
    headers = {"Idempotency-Key": "send-1"}

    run = _say(api, thread_id, "What should I apply to next?", headers=headers)
    again = _say(api, thread_id, "What should I apply to next?", headers=headers)

    assert run["status"] == "succeeded" and run["kind"] == "chat"
    assert run["result"] == {
        "thread_id": thread_id,
        "reply": "Apply to Lumen Health next.",
        "tools_used": [],
        "awaiting_approval": False,
    }
    assert again["id"] == run["id"] and again["deduplicated"] is True
    assert len(api.chat_llm.calls) == 1
    thread = _read(api, thread_id)
    assert [(m["role"], m["text"]) for m in thread["messages"]] == [
        ("user", "What should I apply to next?"),
        ("assistant", "Apply to Lumen Health next."),
    ]
    assert thread["latest_run"]["id"] == run["id"]


def test_messages_are_validated_before_a_run_starts(api) -> None:  # noqa: F811
    thread_id = _thread(api)
    client = api.client

    for body, field in [
        ({"text": ""}, "text"),
        ({"text": "x" * 4500}, "text"),
        ({"text": "Hello there", "tools": ["rm_rf"]}, "tools"),
        ({}, "text"),
    ]:
        response = client.post(f"{API}/chat/threads/{thread_id}/messages", json=body)
        error = response.json()["error"]
        assert response.status_code == 422 and error["code"] == "invalid_input", body
        assert field in error["fields"], body
    assert api.chat_llm.calls == [] and _read(api, thread_id)["latest_run"] is None


def test_tool_use_shows_in_progress_and_history_as_plain_text(api) -> None:  # noqa: F811
    thread_id = _thread(api)
    api.chat_script(
        calls(("research_company", {"company": "Lumen Health"})),
        AIMessage("Lumen Health builds AI for clinics."),
    )

    run = _say(api, thread_id, "What does Lumen Health do?")

    assert run["status"] == "succeeded"
    assert "Using 🏢 Research companies…" in run["progress"]
    assert run["result"]["tools_used"] == ["🏢 Research companies"]
    tool = _read(api, thread_id)["messages"][1]["tools"][0]
    assert tool["name"] == "research_company" and tool["args"] == {"company": "Lumen Health"}
    # The model saw the result inside the app's block tags; the API returns the text only.
    assert tool["result"] == "[1] Lumen Health builds AI for clinics."


def test_a_broken_off_answer_can_be_retried(api) -> None:  # noqa: F811
    thread_id = _thread(api)

    def down(_messages):
        raise LLMServiceError("503")

    api.chat_script(down)
    failed = _say(api, thread_id, "What should I apply to next?")

    assert failed["status"] == "failed" and failed["retryable"] is True
    assert failed["error_code"] == "ai_service_unavailable"
    thread = _read(api, thread_id)
    assert thread["can_retry"] is True and len(thread["messages"]) == 1

    api.chat_script(AIMessage("Apply to Lumen Health next."))
    retried = api.post_run(f"/chat/threads/{thread_id}/retry")
    assert retried["status"] == "succeeded" and retried["result"]["reply"].startswith("Apply")
    thread = _read(api, thread_id)
    assert thread["can_retry"] is False
    assert [m["role"] for m in thread["messages"]] == ["user", "assistant"]  # no duplicate
    nothing = api.client.post(f"{API}/chat/threads/{thread_id}/retry")
    assert nothing.status_code == 409 and nothing.json()["error"]["code"] == "not_waiting"


# ---------------------------------------------------------------- approvals


def test_a_board_change_waits_for_approval_and_runs_once_approved(api) -> None:  # noqa: F811
    client = api.client
    job_id = api.add_job()
    thread_id = _thread(api)
    api.chat_script(
        calls(("update_tracker", {"job_id": job_id, "status": "applied"})),
        AIMessage("I moved the job to Applied."),
    )

    run = _say(api, thread_id, "Move my newest job to applied")

    assert run["status"] == "succeeded" and run["result"]["awaiting_approval"] is True
    assert "Waiting for your approval" in run["progress"]
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "saved"  # nothing happened yet
    pending = client.get(f"{API}/chat/threads/{thread_id}/approval").json()["pending"]
    assert _read(api, thread_id)["pending_approval"] == pending
    action = pending["actions"][0]
    assert pending["approval_id"].startswith("apr-") and len(pending["actions"]) == 1
    assert (action["kind"], action["tool"], action["url"]) == (
        "tracker_update",
        "update_tracker",
        "",
    )
    assert "applied" in action["summary"].lower()

    # While the card is open, a new message is refused and the card stays.
    blocked = client.post(f"{API}/chat/threads/{thread_id}/messages", json={"text": "Never mind"})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "approval_pending"
    # An answer to a card that is not the one waiting approves nothing.
    wrong = client.post(
        f"{API}/chat/threads/{thread_id}/approval",
        json={"approval_id": "apr-" + "0" * 24, "decision": "approve"},
    )
    assert wrong.status_code == 409 and wrong.json()["error"]["code"] == "approval_changed"
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "saved"

    decision = {"approval_id": pending["approval_id"], "decision": "approve"}
    headers = {"Idempotency-Key": "approve-1"}
    approved = api.post_run(f"/chat/threads/{thread_id}/approval", json=decision, headers=headers)
    again = api.post_run(f"/chat/threads/{thread_id}/approval", json=decision, headers=headers)

    assert approved["status"] == "succeeded" and again["id"] == approved["id"]
    assert approved["result"]["reply"] == "I moved the job to Applied."
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "applied"
    history = client.get(f"{API}/jobs/{job_id}/history").json()
    assert [e["source"] for e in history] == ["copilot"]  # moved once, through the board service
    assert _read(api, thread_id)["pending_approval"] is None
    used = client.post(f"{API}/chat/threads/{thread_id}/approval", json=decision)
    assert used.status_code == 409 and used.json()["error"]["code"] == "not_waiting"


def test_a_rejected_board_change_does_not_happen(api) -> None:  # noqa: F811
    job_id = api.add_job()
    thread_id = _thread(api)
    api.chat_script(
        calls(("update_tracker", {"job_id": job_id, "status": "rejected"})),
        AIMessage("Okay, I left the board as it is."),
    )
    _say(api, thread_id, "Mark my newest job as rejected")
    pending = _read(api, thread_id)["pending_approval"]

    run = api.post_run(
        f"/chat/threads/{thread_id}/approval",
        json={"approval_id": pending["approval_id"], "decision": "reject"},
    )

    assert run["status"] == "succeeded" and run["result"]["reply"].startswith("Okay")
    assert api.client.get(f"{API}/jobs/{job_id}").json()["status"] == "saved"
    assert api.client.get(f"{API}/jobs/{job_id}/history").json() == []
    bad = api.client.post(
        f"{API}/chat/threads/{thread_id}/approval",
        json={"approval_id": pending["approval_id"], "decision": "maybe"},
    )
    assert bad.status_code == 422 and "decision" in bad.json()["error"]["fields"]


def test_a_link_the_user_typed_is_opened_without_asking(api) -> None:  # noqa: F811
    web = _web(api)
    thread_id = _thread(api)
    api.chat_script(_fetch(USER_URL), AIMessage("It is a Junior AI Engineer role."))

    run = _say(api, thread_id, f"Is {USER_URL} something for me?")

    assert run["status"] == "succeeded" and run["result"]["awaiting_approval"] is False
    assert web.requests == [USER_URL]


def test_a_link_the_model_proposes_needs_approval_of_that_exact_address(api) -> None:  # noqa: F811
    web = _web(api)
    thread_id = _thread(api)
    api.chat_script(_fetch(MODEL_URL), AIMessage("It is a Junior AI Engineer role."))

    run = _say(api, thread_id, f"Is {USER_URL} something for me?")

    # The model changed the link: nothing was downloaded, and the card shows the exact URL.
    assert run["result"]["awaiting_approval"] is True and web.requests == []
    pending = _read(api, thread_id)["pending_approval"]
    action = pending["actions"][0]
    assert (action["kind"], action["tool"], action["url"]) == (
        "url_fetch",
        "fetch_job_posting",
        MODEL_URL,
    )

    # The answer names the card only. A URL smuggled into the body is not part of the
    # request: what is approved is the address that was waiting, nothing else.
    approved = api.post_run(
        f"/chat/threads/{thread_id}/approval",
        json={"approval_id": pending["approval_id"], "decision": "approve", "url": EVIL_URL},
    )

    assert approved["status"] == "succeeded"
    assert web.requests == [MODEL_URL]  # one download, of the approved address
    assert _read(api, thread_id)["pending_approval"] is None


def test_a_rejected_link_is_never_opened(api) -> None:  # noqa: F811
    web = _web(api)
    thread_id = _thread(api)
    api.chat_script(_fetch(MODEL_URL), AIMessage("Okay, I did not open it."))
    _say(api, thread_id, "Find me a posting")
    pending = _read(api, thread_id)["pending_approval"]

    run = api.post_run(
        f"/chat/threads/{thread_id}/approval",
        json={"approval_id": pending["approval_id"], "decision": "reject"},
    )

    assert run["status"] == "succeeded" and web.requests == [] and web.lookups == []


def test_the_approval_id_changes_with_what_is_waiting(api) -> None:  # noqa: F811
    from app.services import chat_api
    from app.services.copilot import PendingAction

    def action(**changes) -> PendingAction:
        fields = {"tool": "fetch_job_posting", "summary": "", "args": {}, "kind": "url_fetch"}
        return PendingAction(**{**fields, "url": MODEL_URL, "id": "call_1", **changes})

    base = chat_api.approval_id("chat-00000000000a", [action()])
    assert base == chat_api.approval_id("chat-00000000000a", [action()])
    assert base != chat_api.approval_id("chat-00000000000a", [action(url=EVIL_URL)])
    assert base != chat_api.approval_id("chat-00000000000a", [action(id="call_2")])
    assert base != chat_api.approval_id("chat-00000000000b", [action()])
    assert base != chat_api.approval_id("chat-00000000000a", [action(), action(id="call_2")])


# ---------------------------------------------------------------- two users


def test_user_b_cannot_read_answer_or_delete_user_a_chat(api) -> None:  # noqa: F811
    client = api.client
    job_id = api.add_job()
    thread_id = _thread(api)
    api.chat_script(calls(("update_tracker", {"job_id": job_id, "status": "applied"})))
    run = _say(api, thread_id, "Move my newest job to applied")
    before = _read(api, thread_id)
    approval_id = before["pending_approval"]["approval_id"]
    bob = api.second_user()
    model_calls = len(api.chat_llm.calls)
    decision = {"approval_id": approval_id, "decision": "approve"}

    assert bob.get(f"{API}/chat/threads").json() == []
    attempts = [
        bob.get(f"{API}/chat/threads/{thread_id}"),
        bob.get(f"{API}/chat/threads/{thread_id}/approval"),
        bob.post(f"{API}/chat/threads/{thread_id}/messages", json={"text": "Hello there"}),
        bob.post(f"{API}/chat/threads/{thread_id}/approval", json=decision),
        bob.post(f"{API}/chat/threads/{thread_id}/retry"),
        bob.delete(f"{API}/chat/threads/{thread_id}"),
        bob.get(f"{API}/runs/{run['id']}"),
    ]
    for response in attempts:
        assert response.status_code == 404, f"{response.request.method} {response.request.url}"
        assert response.json()["error"]["code"] == "not_found"

    # Alice's approval id is worth nothing in a thread of Bob's.
    bob_thread = _thread(api, bob)
    crossed = bob.post(f"{API}/chat/threads/{bob_thread}/approval", json=decision)
    assert crossed.status_code == 409 and crossed.json()["error"]["code"] == "not_waiting"

    assert _read(api, thread_id) == before  # still waiting for Alice's decision
    assert client.get(f"{API}/jobs/{job_id}").json()["status"] == "saved"
    assert len(api.chat_llm.calls) == model_calls


def test_tool_switches_are_saved_per_user_and_used_for_the_turn(api) -> None:  # noqa: F811
    client = api.client
    tools = {t["name"]: t for t in client.get(f"{API}/settings/tools").json()}
    assert tools["tracker"]["needs_approval"] is True and tools["tracker"]["enabled"] is True

    saved = client.put(f"{API}/settings/tools", json={"enabled": ["experience"]}).json()
    assert [t["name"] for t in saved if t["enabled"]] == ["experience"]
    bad = client.put(f"{API}/settings/tools", json={"enabled": ["rm_rf"]})
    assert bad.status_code == 422 and "enabled" in bad.json()["error"]["fields"]

    thread_id = _thread(api)
    api.chat_script(AIMessage("Hi."), AIMessage("Hi again."))
    _say(api, thread_id, "Hello there")
    assert api.chat_llm.bound[-1] == ["search_my_experience"]  # the saved switches
    api.post_run(
        f"/chat/threads/{thread_id}/messages", json={"text": "Hello again", "tools": ["tracker"]}
    )
    assert api.chat_llm.bound[-1] == ["get_applications", "update_tracker"]  # this turn's

    bob = api.second_user()
    bob_tools = {t["name"]: t["enabled"] for t in bob.get(f"{API}/settings/tools").json()}
    assert bob_tools["tracker"] is True  # Bob still has the defaults
