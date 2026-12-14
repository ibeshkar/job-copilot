# What: tests for the shared SQLite checkpointer (app/agent/checkpoint.py), the memory store's
#       connection, and who may open which saved thread.
# Why: the application workflow, the chat and the mock interview save their state in one
#      SQLite file. These tests pin down, on a real file in a temp folder, that concurrent
#      writes from threads and from a second process all arrive, that a run which broke off
#      or was paused continues after a restart, that the serializer only rebuilds our own
#      types, and that a user (or a graph thread) never sees another one's state.
# Used by: pytest. docs/PERSISTENCE.md describes the deployment scope these tests cover.

import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agent import checkpoint
from app.agent.application_graph import build_application_graph, thread_config
from app.agent.checkpoint import (
    BUSY_TIMEOUT_MS,
    GuardedSqliteSaver,
    close_checkpointers,
    connect_sqlite,
    deny_foreign_threads,
    get_checkpointer,
    journal_mode,
    make_checkpointer,
)
from app.agent.copilot_graph import build_copilot_graph, chat_config, user_message_input
from app.agent.interview_graph import (
    build_interview_graph,
    default_interview_deps,
    interview_thread_id,
)
from app.agent.state import CHECKPOINT_TYPES, JobPosting, Requirement, TopicCheck
from app.db import repo
from app.db.models import ChatThread
from app.identity import LOCAL_USER, UserContext, set_strict_identity, use_user
from app.memory import store
from app.memory.store import Profile
from app.services import applications, copilot, interview, workspace_views
from app.utils.errors import NotFoundError
from tests.checkpoint_writer import STEPS, Count, counter_graph, thread, write_runs
from tests.conftest import clear_app_caches
from tests.copilot_fakes import ALL_ON, FakeWeb, calls, fetch_tool, make_copilot_deps, posting_page
from tests.fakes import FakeToolLLM
from tests.graph_fakes import POSTING, Saved, fake_search, make_deps, run

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKPOINTS_PER_RUN = STEPS + 2  # the input, the start of the loop, one per step
ALICE = UserContext(id=11, namespace="ualice")
BOB = UserContext(id=12, namespace="ubob")
CHAT = "chat-00000000000a"


def _checkpoint_count(saver: SqliteSaver, thread_id: str | None = None) -> int:
    where, args = ("WHERE thread_id = ?", (thread_id,)) if thread_id else ("", ())
    with saver.cursor(transaction=False) as cur:
        return cur.execute(f"SELECT COUNT(*) FROM checkpoints {where}", args).fetchone()[0]


# ---------------------------------------------------------------- how the connection is opened


def test_the_connection_runs_in_wal_with_a_bounded_busy_timeout(tmp_path) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    conn = saver.conn

    assert journal_mode(conn) == "wal"  # asked from SQLite, not assumed
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS == 5_000
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    # WAL is a property of the file: any other connection finds it switched on.
    other = sqlite3.connect(tmp_path / "checkpoints.db")
    try:
        assert other.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        other.close()


def test_a_file_that_cannot_use_wal_is_reported_not_hidden(caplog) -> None:
    """An in-memory database has no write-ahead log. The code must notice what SQLite
    answered (here "memory") instead of assuming its request was granted."""
    with caplog.at_level("WARNING"):
        conn = connect_sqlite(":memory:")

    assert journal_mode(conn) == "memory"
    assert "not WAL" in caplog.text
    conn.close()


def test_the_connection_is_usable_from_other_threads(tmp_path) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    graph = counter_graph(saver)

    with ThreadPoolExecutor(max_workers=1) as pool:  # not the thread that opened the file
        pool.submit(graph.invoke, {"n": 0}, thread("t-1")).result()

    assert graph.get_state(thread("t-1")).values["n"] == STEPS


def test_the_serializer_allowlist_is_exactly_our_state_types(tmp_path) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")

    assert isinstance(saver.serde, JsonPlusSerializer)
    allowed = saver.serde._allowed_msgpack_modules
    assert allowed == {(t.__module__, t.__name__) for t in CHECKPOINT_TYPES}


def test_a_type_outside_the_allowlist_is_not_rebuilt_from_a_checkpoint(tmp_path) -> None:
    """Someone with write access to the file stores an object of a class we never save. A
    permissive serializer would rebuild it (run its constructor); ours hands back plain
    data. Our own state types still come back as objects."""
    db = tmp_path / "checkpoints.db"
    ours = Requirement(id="R1", text="Python", category="skill", importance="must")
    values = {
        "ours": ours,
        "smuggled": Profile(name="Mallory"),
        "also": TopicCheck(on_topic=True, reason="r"),
    }
    conn = sqlite3.connect(db, check_same_thread=False)
    permissive = SqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=True))
    graph = StateGraph(dict)
    graph.add_node("save", lambda state: values)
    graph.add_edge(START, "save")
    graph.add_edge("save", END)
    graph.compile(checkpointer=permissive).invoke({}, thread("t-1"))
    assert isinstance(
        permissive.get_tuple(thread("t-1")).checkpoint["channel_values"]["__root__"]["smuggled"],
        Profile,
    )
    conn.close()

    loaded = make_checkpointer(db).get_tuple(thread("t-1")).checkpoint["channel_values"]["__root__"]

    assert loaded["ours"] == ours and isinstance(loaded["ours"], Requirement)  # allowlisted
    assert not isinstance(loaded["smuggled"], Profile)
    assert not isinstance(loaded["also"], TopicCheck)
    assert loaded["smuggled"]["name"] == "Mallory"  # plain data, nothing was constructed


def test_a_copy_made_for_a_wider_allowlist_shares_the_connection_and_the_lock(tmp_path) -> None:
    """With LANGGRAPH_STRICT_MSGPACK on, LangGraph gives each graph a shallow copy of the
    checkpointer. The copy must still be the same connection behind the same lock."""
    saver = make_checkpointer(tmp_path / "checkpoints.db", thread_guard=lambda thread_id: None)

    clone = saver.with_allowlist([("tests.checkpoint_writer", "Count")])

    assert clone is not saver and isinstance(clone, GuardedSqliteSaver)
    assert clone.conn is saver.conn and clone.lock is saver.lock
    assert clone.thread_guard is saver.thread_guard


# ---------------------------------------------------------------- one checkpointer per process


def test_all_three_graphs_share_one_checkpointer(app_db, monkeypatch) -> None:
    from app.agent.application_graph import get_application_graph
    from app.agent.copilot_graph import get_copilot_graph
    from app.agent.interview_graph import get_interview_graph

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")  # clients are built, never called
    clear_app_caches()

    shared = get_checkpointer()

    assert get_application_graph().checkpointer is shared
    assert get_copilot_graph().checkpointer is shared
    assert get_interview_graph().checkpointer is shared
    assert shared.thread_guard is deny_foreign_threads
    assert len(checkpoint._open) == 1  # one connection to checkpoints.db in this process
    assert (app_db / "checkpoints.db").exists()


def test_get_checkpointer_is_one_object_per_file_even_when_threads_race(
    tmp_path, monkeypatch
) -> None:
    # Eight threads ask for the checkpointer of a new file at the same moment. Only one may
    # open it: when several connections switch a new file to WAL together, SQLite answers one
    # of them "database is locked" at once (it skips busy_timeout to avoid a deadlock). This
    # test failed about once in twenty runs while every thread opened its own connection.
    start = threading.Barrier(8)
    already_open = len(checkpoint._open)  # an earlier test may have left one open
    opened: list[Path] = []

    def counting_make_checkpointer(path, **kwargs) -> GuardedSqliteSaver:
        opened.append(Path(path))
        return make_checkpointer(path, **kwargs)

    monkeypatch.setattr(checkpoint, "make_checkpointer", counting_make_checkpointer)

    def get(_index: int) -> GuardedSqliteSaver:
        start.wait()
        return get_checkpointer(tmp_path / "checkpoints.db")

    with ThreadPoolExecutor(max_workers=8) as pool:
        savers = list(pool.map(get, range(8)))

    assert all(saver is savers[0] for saver in savers)
    assert opened == [(tmp_path / "checkpoints.db").resolve()]  # opened once, by one thread
    assert len(checkpoint._open) == already_open + 1  # one new connection stays open
    assert get_checkpointer(tmp_path / "other.db") is not savers[0]
    # The same file through another spelling of its path is still the same checkpointer.
    assert get_checkpointer(tmp_path / "sub" / ".." / "checkpoints.db") is savers[0]


def test_close_checkpointers_closes_every_connection_and_forgets_the_graphs(app_db) -> None:
    shared = get_checkpointer()
    private = make_checkpointer(app_db / "private.db")
    counter_graph(shared).invoke({"n": 0}, thread("t-1"))

    close_checkpointers()
    close_checkpointers()  # closing twice is harmless

    for saver in (shared, private):
        with pytest.raises(sqlite3.ProgrammingError):  # "Cannot operate on a closed database"
            saver.conn.execute("SELECT 1")
    assert checkpoint._open == [] and checkpoint._shared == {}
    assert not (app_db / "checkpoints.db-wal").exists()  # the log was folded into the file
    # The next request simply opens a new connection and finds the saved state.
    reopened = get_checkpointer()
    assert reopened is not shared
    assert counter_graph(reopened).get_state(thread("t-1")).values["n"] == STEPS


def test_the_api_closes_the_connections_on_shutdown() -> None:
    from app.api import main

    assert main._close_graph_storage in main.SHUTDOWN_HOOKS


# ---------------------------------------------------------------- concurrent writes


def test_many_threads_write_to_different_graph_threads_without_losing_a_checkpoint(
    tmp_path,
) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    graph = counter_graph(saver)
    workers, runs = 8, 12
    start = threading.Barrier(workers)

    def work(index: int) -> None:
        start.wait()
        write_runs(graph, f"w{index}", runs)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(work, i) for i in range(workers)]:
            future.result()  # raises here if a write failed ("database is locked", …)

    ids = saver.thread_ids("w")
    assert len(ids) == workers * runs
    assert _checkpoint_count(saver) == workers * runs * CHECKPOINTS_PER_RUN
    for thread_id in ids:
        values = graph.get_state(thread(thread_id)).values
        assert values == {"n": STEPS, "trail": ["s1", "s2", "s3"]}  # nothing mixed between threads


def test_two_graphs_with_different_state_share_the_checkpointer_concurrently(tmp_path) -> None:
    """The chat graph and a counter graph write through the same connection at the same
    time, as the app's graphs do."""
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    counters = counter_graph(saver)
    llm = FakeToolLLM([AIMessage(f"answer {i}") for i in range(10)])
    chats = build_copilot_graph(make_copilot_deps(llm), saver)
    start = threading.Barrier(2)

    def count() -> None:
        start.wait()
        write_runs(counters, "job", 10)

    def chat() -> None:
        start.wait()
        for index in range(10):
            config = chat_config(f"chat-{index:012x}")
            chats.invoke(user_message_input("What next?", ALL_ON), config)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(count), pool.submit(chat)]:
            future.result()

    assert len(saver.thread_ids("job-")) == 10 and len(saver.thread_ids("chat-")) == 10
    for index in range(10):
        assert counters.get_state(thread(f"job-{index}")).values["n"] == STEPS
        messages = chats.get_state(chat_config(f"chat-{index:012x}")).values["messages"]
        assert [type(m) for m in messages] == [HumanMessage, AIMessage]


def test_two_connections_in_one_process_also_work(tmp_path) -> None:
    """Not how the app runs (it shares one connection), but tests and scripts may open the
    same file twice. WAL and the busy timeout make that safe too."""
    db = tmp_path / "checkpoints.db"
    first, second = counter_graph(make_checkpointer(db)), counter_graph(make_checkpointer(db))
    start = threading.Barrier(2)

    def work(graph, prefix: str) -> None:
        start.wait()
        write_runs(graph, prefix, 20)

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(work, first, "a"), pool.submit(work, second, "b")]:
            future.result()

    assert _checkpoint_count(first.checkpointer) == 40 * CHECKPOINTS_PER_RUN
    assert second.get_state(thread("a-19")).values["n"] == STEPS  # each sees the other's writes


def test_a_second_process_can_write_to_the_same_file_at_the_same_time(tmp_path) -> None:
    """What happens with two processes: both write through their own connection, SQLite
    lets one writer in at a time, the other waits (busy timeout) and then writes. Nothing
    is lost and nobody sees "database is locked"."""
    db = tmp_path / "checkpoints.db"
    saver = make_checkpointer(db)
    graph = counter_graph(saver)
    runs, workers = 40, 4
    child = subprocess.Popen(
        [sys.executable, "-m", "tests.checkpoint_writer", str(db), "child", str(runs)],
        cwd=REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"  # the child has the file open
        start = threading.Barrier(workers)

        def work(index: int) -> None:
            start.wait()
            write_runs(graph, f"parent{index}", runs // workers)

        child.stdin.write("go\n")
        child.stdin.flush()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in [pool.submit(work, i) for i in range(workers)]:
                future.result()
        out, err = child.communicate(timeout=120)
    finally:
        child.kill()

    assert (child.returncode, out.strip()) == (0, "done"), err[-2000:]
    assert "locked" not in err
    assert len(saver.thread_ids("child-")) == runs and len(saver.thread_ids("parent")) == runs
    assert _checkpoint_count(saver) == 2 * runs * CHECKPOINTS_PER_RUN
    for thread_id in (*saver.thread_ids("child-"), *saver.thread_ids("parent")):
        assert graph.get_state(thread(thread_id)).values["n"] == STEPS


def test_a_writer_blocked_longer_than_the_busy_timeout_fails_and_can_be_retried(
    tmp_path, monkeypatch
) -> None:
    """Another connection holds the write lock for too long (a stuck process, a backup
    tool). The step does not hang: it fails with "database is locked" after the busy
    timeout, the run keeps its last saved step, and it continues once the lock is gone."""
    monkeypatch.setattr(checkpoint, "BUSY_TIMEOUT_MS", 50)  # the test must not wait 5 s
    db = tmp_path / "checkpoints.db"
    saver = make_checkpointer(db)
    graph = counter_graph(saver)
    graph.invoke({"n": 0}, thread("t-0"))  # a finished run from before the trouble
    blocker = sqlite3.connect(db, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")  # takes the write lock and keeps it

    try:
        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            graph.invoke({"n": 0}, thread("t-1"))
        # Reading is not blocked by a writer in WAL mode.
        assert graph.get_state(thread("t-0")).values["n"] == STEPS
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    graph.invoke({"n": 0}, thread("t-1"))
    assert graph.get_state(thread("t-1")).values == {"n": STEPS, "trail": ["s1", "s2", "s3"]}


# ---------------------------------------------------------------- interrupted and resumed runs


def _flaky_graph(saver, calls_seen: list[str], fail: list[bool]):
    """prepare → risky → finish; `risky` raises while `fail[0]` is true."""

    def prepare(state: Count) -> dict:
        calls_seen.append("prepare")
        return {"n": 1, "trail": ["prepare"]}

    def risky(state: Count) -> dict:
        calls_seen.append("risky")
        if fail[0]:
            raise ConnectionError("the AI service is unreachable")
        return {"n": state["n"] + 1, "trail": ["risky"]}

    graph = StateGraph(Count)
    graph.add_node("prepare", prepare)
    graph.add_node("risky", risky)
    graph.add_node("finish", lambda state: {"trail": ["finish"]})
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "risky")
    graph.add_edge("risky", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=saver)


def test_a_run_that_broke_off_continues_from_its_last_saved_step(tmp_path) -> None:
    calls_seen: list[str] = []
    fail = [True]
    graph = _flaky_graph(make_checkpointer(tmp_path / "checkpoints.db"), calls_seen, fail)

    with pytest.raises(ConnectionError):
        graph.invoke({"n": 0}, thread("t-1"))

    state = graph.get_state(thread("t-1"))
    assert state.next == ("risky",) and state.values["trail"] == ["prepare"]

    fail[0] = False
    graph.invoke(None, thread("t-1"))  # "retry": continue what is pending

    assert graph.get_state(thread("t-1")).values == {
        "n": 2,
        "trail": ["prepare", "risky", "finish"],
    }
    assert calls_seen == ["prepare", "risky", "risky"]  # the finished step did not run again


def test_a_run_that_broke_off_continues_after_a_restart(tmp_path) -> None:
    db = tmp_path / "checkpoints.db"
    calls_seen: list[str] = []
    with pytest.raises(ConnectionError):
        _flaky_graph(make_checkpointer(db), calls_seen, [True]).invoke({"n": 0}, thread("t-1"))

    close_checkpointers()  # the process ends ...
    graph = _flaky_graph(make_checkpointer(db), calls_seen, [False])  # ... and a new one starts

    assert graph.get_state(thread("t-1")).next == ("risky",)
    graph.invoke(None, thread("t-1"))
    assert graph.get_state(thread("t-1")).values["trail"] == ["prepare", "risky", "finish"]
    assert calls_seen == ["prepare", "risky", "risky"]


def test_a_paused_run_is_still_waiting_after_a_restart_and_can_be_resumed(tmp_path) -> None:
    db = tmp_path / "checkpoints.db"

    def build(saver):
        def ask(state: Count) -> dict:
            answer = interrupt({"question": "Continue?"})
            return {"trail": [f"answered {answer}"]}

        graph = StateGraph(Count)
        graph.add_node("ask", ask)
        graph.add_edge(START, "ask")
        graph.add_edge("ask", END)
        return graph.compile(checkpointer=saver)

    build(make_checkpointer(db)).invoke({"n": 0}, thread("t-1"))
    close_checkpointers()

    graph = build(make_checkpointer(db))
    state = graph.get_state(thread("t-1"))
    assert [i.value for task in state.tasks for i in task.interrupts] == [{"question": "Continue?"}]

    graph.invoke(Command(resume="yes"), thread("t-1"))

    assert graph.get_state(thread("t-1")).values["trail"] == ["answered yes"]
    assert graph.get_state(thread("t-1")).next == ()


def test_the_application_workflow_resumes_after_a_restart_with_its_typed_state(tmp_path) -> None:
    db = tmp_path / "checkpoints.db"
    saved = Saved()
    run(make_deps(saved=saved), checkpointer=make_checkpointer(db))
    close_checkpointers()

    graph = build_application_graph(make_deps(saved=saved), make_checkpointer(db))
    config = thread_config("job-7")
    state = graph.get_state(config)

    assert state.next == ("fit_review",)
    assert isinstance(state.values["job"], JobPosting)  # rebuilt through the allowlist
    graph.invoke(Command(resume={"action": "continue"}), config)
    assert graph.get_state(config).next == ("claim_check",)


def test_a_waiting_link_approval_survives_a_restart_and_still_binds_the_exact_url(
    tmp_path,
) -> None:
    """The approval request and the turn's authorisation state live in the checkpoint. After
    a restart the card is still there, the link is fetched only after the user's yes, once."""
    db = tmp_path / "checkpoints.db"
    url = "https://jobs.example.com/postings/43"
    web = FakeWeb({url: posting_page()})

    def build(script: list):
        tools = {"fetch_job_posting": fetch_tool(web.fetch)}
        deps = make_copilot_deps(FakeToolLLM(script), tools)
        return build_copilot_graph(deps, make_checkpointer(db))

    ask = calls(("fetch_job_posting", {"url_or_text": url}))
    build([ask]).invoke(user_message_input("Find me something", ALL_ON), chat_config(CHAT))
    close_checkpointers()

    graph = build([AIMessage("Read it.")])
    state = graph.get_state(chat_config(CHAT))
    (action,) = [a for task in state.tasks for i in task.interrupts for a in i.value["actions"]]
    assert (action["kind"], action["url"]) == ("url_fetch", url)
    assert web.requests == []

    graph.invoke(
        Command(resume={"approved": True, "action_ids": [action["id"]]}), chat_config(CHAT)
    )

    assert web.requests == [url]
    assert graph.get_state(chat_config(CHAT)).values["approvals"] == []


def test_a_checkpoint_file_written_by_the_previous_version_still_loads(tmp_path) -> None:
    """Before this change each graph opened the file itself with default settings. A file
    written that way must open with the shared checkpointer, typed state included."""
    db = tmp_path / "checkpoints.db"
    conn = sqlite3.connect(db, check_same_thread=False)  # exactly the old make_checkpointer
    old = SqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES))
    run(make_deps(), checkpointer=old)
    chats = build_copilot_graph(make_copilot_deps(FakeToolLLM([AIMessage("Hello!")])), old)
    # A chat saved before the authorisation keys existed: only messages and enabled tools.
    chats.invoke({"messages": [HumanMessage("Hi")], "enabled_tools": ALL_ON}, chat_config(CHAT))
    conn.close()

    saver = make_checkpointer(db)
    job_state = build_application_graph(make_deps(), saver).get_state(thread_config("job-7"))
    chat_state = build_copilot_graph(make_copilot_deps(FakeToolLLM([])), saver).get_state(
        chat_config(CHAT)
    )

    assert job_state.next == ("fit_review",) and job_state.values["fit"].score == 86
    assert [m.content for m in chat_state.values["messages"]] == ["Hi", "Hello!"]
    assert "approvals" not in chat_state.values  # reads as "nothing is authorised"
    assert journal_mode(saver.conn) == "wal"


# ---------------------------------------------------------------- isolation between graph threads


def test_graph_threads_do_not_see_each_others_state(tmp_path) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    graph = counter_graph(saver)
    graph.invoke({"n": 0}, thread("job-1"))
    graph.invoke({"n": 10}, thread("job-2"))
    graph.invoke({"n": 100}, thread("job-10"))  # shares a prefix with job-1

    assert graph.get_state(thread("job-1")).values["n"] == STEPS
    assert graph.get_state(thread("job-2")).values["n"] == 10 + STEPS
    assert [len(list(saver.list(thread(t)))) for t in ("job-1", "job-2", "job-10")] == [
        CHECKPOINTS_PER_RUN
    ] * 3

    saver.delete_thread("job-1")

    assert graph.get_state(thread("job-1")).values == {}
    assert graph.get_state(thread("job-10")).values["n"] == 100 + STEPS  # not swept along
    assert sorted(saver.thread_ids("job-")) == ["job-10", "job-2"]


def test_thread_ids_lists_by_literal_prefix(tmp_path) -> None:
    saver = make_checkpointer(tmp_path / "checkpoints.db")
    graph = counter_graph(saver)
    for thread_id in ("chat-0000000000aa", "chatty", "chat_x", "job-1"):
        graph.invoke({"n": 0}, thread(thread_id))

    assert sorted(saver.thread_ids("chat-")) == ["chat-0000000000aa"]
    assert sorted(saver.thread_ids("chat_")) == ["chat_x"]  # "_" is not a wildcard here
    assert len(saver.thread_ids()) == 4


# ---------------------------------------------------------------- isolation between users


def _owned_threads() -> SimpleNamespace:
    """Alice owns a chat, a job (with its workflow thread) and that job's interview thread."""
    with use_user(ALICE), repo.session_scope() as session:
        job = repo.create_job(session, title="AI Engineer", company="Acme")
        session.add(ChatThread(id=CHAT, user_id=ALICE.id, title="Hi"))
        return SimpleNamespace(
            chat=CHAT, job=job.thread_id, interview=interview_thread_id(job.id), job_id=job.id
        )


@pytest.mark.parametrize("kind", ["chat", "job", "interview"])
def test_the_shared_checkpointer_refuses_a_thread_of_another_user(app_db, kind: str) -> None:
    owned = _owned_threads()
    thread_id = getattr(owned, kind)
    saver = get_checkpointer()
    graph = counter_graph(saver)
    with use_user(ALICE):
        graph.invoke({"n": 0}, thread(thread_id))
        saved = _checkpoint_count(saver, thread_id)

    with use_user(BOB):
        with pytest.raises(NotFoundError):
            graph.get_state(thread(thread_id))  # read
        with pytest.raises(NotFoundError):
            list(graph.get_state_history(thread(thread_id)))  # list
        with pytest.raises(NotFoundError):
            graph.invoke({"n": 50}, thread(thread_id))  # write
        with pytest.raises(NotFoundError):
            graph.update_state(thread(thread_id), {"n": 50})
        with pytest.raises(NotFoundError):
            saver.delete_thread(thread_id)  # delete

    with use_user(ALICE):
        assert graph.get_state(thread(thread_id)).values["n"] == STEPS  # untouched
        assert _checkpoint_count(saver, thread_id) == saved


def test_the_local_user_cannot_open_a_registered_users_threads_either(app_db) -> None:
    owned = _owned_threads()
    graph = counter_graph(get_checkpointer())
    with use_user(ALICE):
        graph.invoke({"n": 0}, thread(owned.chat))

    with pytest.raises(NotFoundError):  # no user set: the legacy local user
        graph.get_state(thread(owned.chat))


def test_a_thread_nobody_is_recorded_for_passes_the_guard(app_db) -> None:
    """A chat before its first message, or a script's own thread. The services decide
    about those (see the chat tests below); the guard only knows recorded owners."""
    graph = counter_graph(get_checkpointer())

    with use_user(BOB):
        graph.invoke({"n": 0}, thread("scratch-1"))

    assert graph.get_state(thread("scratch-1")).values["n"] == STEPS


@pytest.fixture
def guarded_app(app_db, monkeypatch):
    """The three services on offline fake graphs that all use the app's one shared, guarded
    checkpointer (as in production). `chat(script)` installs a scripted chat model."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    clear_app_caches()
    saver = get_checkpointer()
    deps = make_deps()
    deps.save_job = applications.save_analysis_to_job
    deps.save_draft = applications.save_draft_version
    workflow = build_application_graph(deps, saver)
    monkeypatch.setattr(applications, "get_graph", lambda: workflow)
    interview_deps = default_interview_deps()
    interview_deps.llm = deps.llm
    interview_deps.search = fake_search
    interviews = build_interview_graph(interview_deps, saver)
    monkeypatch.setattr(interview, "get_graph", lambda: interviews)

    def chat(script: list) -> None:
        graph = build_copilot_graph(make_copilot_deps(FakeToolLLM(script)), saver)
        monkeypatch.setattr(copilot, "get_graph", lambda: graph)

    return SimpleNamespace(saver=saver, chat=chat)


def test_a_second_user_cannot_read_or_resume_another_users_job_workflow(guarded_app) -> None:
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id
        assert applications.get_workflow_view(job_id).stage == "fit_review"

    with use_user(BOB):
        with pytest.raises(NotFoundError):
            applications.get_workflow_view(job_id)
        resumed = applications.submit_fit_review(job_id, "continue")
        retried = applications.retry_analysis(job_id)
        assert applications.get_job_summary(job_id) is None
        assert workspace_views.list_cards("saved") == []
    assert not resumed.ok and not retried.ok

    with use_user(ALICE):
        view = applications.get_workflow_view(job_id)
        assert view.stage == "fit_review" and view.fit.score == 86  # nothing moved


def test_a_second_user_cannot_read_or_answer_another_users_interview(guarded_app) -> None:
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id
        assert interview.start(job_id).ok
        question = interview.get_view(job_id).current

    with use_user(BOB):
        with pytest.raises(NotFoundError):
            interview.get_view(job_id)
        with pytest.raises(NotFoundError):
            interview.answer(job_id, "I would simply read Alice's questions.")
        with pytest.raises(NotFoundError):
            interview.end_early(job_id)
        with pytest.raises(NotFoundError):
            interview.start(job_id)
        with pytest.raises(NotFoundError):
            interview.forget(job_id)
        assert not interview.retry(job_id).ok
        assert interview.past_interviews(job_id) == []

    with use_user(ALICE):
        view = interview.get_view(job_id)
        assert (view.stage, view.number, view.current) == ("question", 1, question)
        assert view.turns == []


def test_a_second_user_cannot_read_or_continue_another_users_chat(guarded_app) -> None:
    job_ids: list[int] = []

    def move_job(_messages) -> AIMessage:
        return calls(("update_tracker", {"job_id": job_ids[0], "status": "applied"}))

    guarded_app.chat([move_job, AIMessage("should never be said")])
    with use_user(ALICE):
        with repo.session_scope() as session:
            job_ids.append(repo.create_job(session, title="AI Engineer", company="Acme").id)
        events = list(copilot.send_message(CHAT, "Move my job to applied", ["tracker"]))
        assert events[-1].kind == "approval"
        assert [t.id for t in copilot.list_threads()] == [CHAT]

    with use_user(BOB):
        for attempt in (
            lambda: copilot.get_history(CHAT),
            lambda: copilot.pending_approval(CHAT),
            lambda: copilot.answer_approval(CHAT, True),
            lambda: copilot.can_retry(CHAT),
            lambda: copilot.retry(CHAT),
            lambda: copilot.send_message(CHAT, "What did Alice ask?", ["tracker"]),
            lambda: copilot.delete_thread(CHAT),
        ):
            with pytest.raises(NotFoundError):
                attempt()
        assert copilot.list_threads() == []

    with use_user(ALICE):
        assert [t.text for t in copilot.get_history(CHAT) if t.role == "user"] == [
            "Move my job to applied"
        ]
        assert len(copilot.pending_approval(CHAT)) == 1  # Bob's "yes" approved nothing
        with repo.session_scope() as session:
            assert repo.get_job(session, job_ids[0]).status == "saved"


def test_thread_ids_of_jobs_and_interviews_are_not_chat_threads(guarded_app) -> None:
    """The chat service takes its thread id from the client. It must not be a way into the
    job and interview threads that live in the same file."""
    with use_user(ALICE):
        job_id = applications.add_job(POSTING).job_id

    for thread_id in (
        f"job-{job_id}",
        interview_thread_id(job_id),
        "",
        "chat-XYZ",
        "chat-" + "a" * 13,
    ):
        for user in (ALICE, BOB):
            with use_user(user), pytest.raises(NotFoundError):
                copilot.get_history(thread_id)


def test_a_chat_belongs_to_the_user_who_sent_its_first_message(guarded_app) -> None:
    guarded_app.chat([AIMessage("Hello Alice."), AIMessage("Hello again.")])
    thread_id = copilot.new_thread_id()

    with use_user(BOB):
        assert copilot.get_history(thread_id) == []  # an unused id: nothing to see, no claim
        assert copilot.list_threads() == []
    with use_user(ALICE):
        events = list(
            copilot.send_message(thread_id, "  Which of my skills\ncome up most?  ", ["tracker"])
        )
        (info,) = copilot.list_threads()
        assert [e.kind for e in events] == ["token"]
    with use_user(BOB), pytest.raises(NotFoundError):
        copilot.get_history(thread_id)

    assert (info.id, info.title) == (thread_id, "Which of my skills come up most?")
    with use_user(ALICE):
        list(copilot.send_message(thread_id, "And now?", ["tracker"]))
        (later,) = copilot.list_threads()
    assert later.title == info.title and later.updated_at >= info.updated_at


def test_list_threads_is_newest_first_with_short_titles_and_delete_removes_one(
    guarded_app,
) -> None:
    guarded_app.chat([AIMessage("a"), AIMessage("b")])
    first, second = "chat-0000000000a1", "chat-0000000000a2"
    with use_user(ALICE):
        list(copilot.send_message(first, "First question " + "x" * 200, ["tracker"]))
        list(copilot.send_message(second, "Second question", ["tracker"]))

        threads = copilot.list_threads()
        assert [t.id for t in threads] == [second, first]
        assert len(threads[1].title) == copilot.TITLE_MAX_CHARS and threads[1].title.endswith("…")

        copilot.delete_thread(first)

        assert [t.id for t in copilot.list_threads()] == [second]
        assert copilot.get_history(first) == []
        assert guarded_app.saver.thread_ids("chat-") == [second]


def test_chats_from_before_accounts_belong_to_the_local_user_only(guarded_app) -> None:
    """A chat in the checkpoint file without an owner row was saved before accounts existed.
    The local user adopts it on first use; nobody else can open it."""
    legacy = "chat-0000000000ff"
    llm = FakeToolLLM([AIMessage("You have 2 jobs.")])
    graph = build_copilot_graph(make_copilot_deps(llm), guarded_app.saver)
    graph.invoke(
        {"messages": [HumanMessage("How many jobs do I have?")], "enabled_tools": ALL_ON},
        chat_config(legacy),
    )
    guarded_app.chat([])

    with use_user(BOB):
        with pytest.raises(NotFoundError):
            copilot.get_history(legacy)
        assert copilot.list_threads() == []
    with repo.session_scope() as session:
        assert session.get(ChatThread, legacy) is None  # Bob's attempt claimed nothing

    (info,) = copilot.list_threads()  # no user set: the local user
    assert (info.id, info.title) == (legacy, "How many jobs do I have?")
    assert [t.text for t in copilot.get_history(legacy)] == [
        "How many jobs do I have?",
        "You have 2 jobs.",
    ]
    with repo.session_scope() as session:
        assert session.get(ChatThread, legacy).user_id == LOCAL_USER.id
    with use_user(BOB), pytest.raises(NotFoundError):
        copilot.get_history(legacy)


def test_a_signed_in_user_can_run_a_whole_turn_when_no_fallback_user_exists(guarded_app) -> None:
    """The API runs "strict": code without a user fails instead of acting as the local user.
    The checkpointer's ownership check runs in LangGraph's worker threads, so the user must
    reach them; otherwise every save of a signed-in user's chat would be refused."""
    guarded_app.chat([calls(("get_applications", {})), AIMessage("You have no jobs yet.")])
    set_strict_identity(True)
    try:
        with use_user(ALICE):
            events = list(copilot.send_message(CHAT, "How many jobs?", ["tracker"]))
            history = copilot.get_history(CHAT)
    finally:
        set_strict_identity(False)

    assert [e.kind for e in events] == ["tool_call", "tool_result", "token"]
    assert history[-1].text == "You have no jobs yet."


def test_workflow_interview_and_approval_run_for_a_signed_in_user_in_strict_mode(
    guarded_app,
) -> None:
    """The same for the other two graphs and for a resumed approval: every step of a signed-in
    user's own runs passes the guard, although no fallback user exists."""
    job_ids: list[int] = []
    guarded_app.chat(
        [
            lambda _m: calls(("update_tracker", {"job_id": job_ids[0], "status": "applied"})),
            AIMessage("Moved."),
        ]
    )
    set_strict_identity(True)
    try:
        with use_user(ALICE):
            added = applications.add_job(POSTING)
            job_ids.append(added.job_id)
            reviewed = applications.submit_fit_review(added.job_id, "continue")
            stage = applications.get_workflow_view(added.job_id).stage
            started = interview.start(added.job_id)
            answered = interview.answer(added.job_id, "I built a RAG chatbot in Python.")
            number = interview.get_view(added.job_id).number
            asked = list(copilot.send_message(CHAT, "Move it to applied", ["tracker"]))
            done = list(copilot.answer_approval(CHAT, True))
            with repo.session_scope() as session:
                status = repo.get_job(session, added.job_id).status
    finally:
        set_strict_identity(False)

    assert added.ok and reviewed.ok and stage == "claim_check"
    assert started.ok and answered.ok and number == 2
    assert asked[-1].kind == "approval" and "error" not in [e.kind for e in asked + done]
    assert status == "applied"


def test_every_way_into_a_thread_asks_the_guard_first_in_the_callers_own_thread(tmp_path) -> None:
    """Saves are not re-checked (LangGraph issues some from threads without the caller's
    context), so this is the property the guard relies on: running, reading, updating and
    listing a thread each begin with a guarded load, made by the calling thread itself."""
    asked: list[str] = []
    saver = make_checkpointer(
        tmp_path / "checkpoints.db",
        thread_guard=lambda thread_id: asked.append(threading.current_thread().name),
    )
    graph = counter_graph(saver)
    me = threading.current_thread().name
    entries = {
        "invoke": lambda: graph.invoke({"n": 0}, thread("t-1")),
        "stream": lambda: list(graph.stream({"n": 0}, thread("t-1"))),
        "get_state": lambda: graph.get_state(thread("t-1")),
        "update_state": lambda: graph.update_state(thread("t-1"), {"n": 9}),
        "get_state_history": lambda: list(graph.get_state_history(thread("t-1"))),
        "delete_thread": lambda: saver.delete_thread("t-1"),
    }

    for name, enter in entries.items():
        asked.clear()
        enter()
        assert asked and asked[0] == me, name


def test_a_refused_run_saves_nothing(app_db) -> None:
    owned = _owned_threads()
    saver = get_checkpointer()
    graph = counter_graph(saver)

    with use_user(BOB):
        for enter in (
            lambda: graph.invoke({"n": 0}, thread(owned.job)),
            lambda: list(graph.stream({"n": 0}, thread(owned.job))),
            lambda: graph.update_state(thread(owned.job), {"n": 9}),
        ):
            with pytest.raises(NotFoundError):
                enter()

    assert _checkpoint_count(saver, owned.job) == 0
    with saver.cursor(transaction=False) as cur:
        assert cur.execute("SELECT COUNT(*) FROM writes").fetchone()[0] == 0


def test_delete_all_my_data_removes_only_the_users_own_threads(guarded_app) -> None:
    from app.services import my_data

    guarded_app.chat([AIMessage("Hello Alice."), AIMessage("Hello Bob.")])
    bobs_chat = "chat-0000000000b0"
    with use_user(ALICE):
        alice_job = applications.add_job(POSTING).job_id
        list(copilot.send_message(CHAT, "Hi", ["tracker"]))
    with use_user(BOB):
        bob_job = applications.add_job(POSTING).job_id
        list(copilot.send_message(bobs_chat, "Hi", ["tracker"]))

    with use_user(ALICE):
        my_data.delete_all_data()

    assert sorted(guarded_app.saver.thread_ids()) == sorted([bobs_chat, f"job-{bob_job}"])
    assert alice_job != bob_job
    with use_user(BOB):
        assert applications.get_workflow_view(bob_job).stage == "fit_review"
        assert [t.id for t in copilot.list_threads()] == [bobs_chat]


# ---------------------------------------------------------------- the memory store's connection


def test_the_memory_store_connection_is_opened_like_the_checkpointers(app_db) -> None:
    conn = store.get_store().conn

    assert journal_mode(conn) == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == BUSY_TIMEOUT_MS
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1
    assert conn.isolation_level is None  # autocommit, as SqliteStore expects
    assert store.get_store() is store.get_store()  # one per process


def test_get_store_opens_the_file_once_even_when_threads_race(app_db, monkeypatch) -> None:
    # The same race as `get_checkpointer`'s: eight threads ask for the memory store of a new
    # file at the same moment. `functools.lru_cache` does not stop two threads from running
    # the function at once, so each of them opened its own connection (all but one leaked)
    # and the WAL switches could collide ("database is locked"). The slow open below widens
    # the window, so the old code fails every time instead of now and then.
    from app.agent import checkpoint as checkpoint_module

    store.close_store()
    start = threading.Barrier(8)
    opened: list[str] = []
    real_connect = checkpoint_module.connect_sqlite

    def slow_counting_connect(path, **kwargs) -> sqlite3.Connection:
        opened.append(str(path))
        threading.Event().wait(0.05)  # stay inside the open long enough for the others
        return real_connect(path, **kwargs)

    monkeypatch.setattr(checkpoint_module, "connect_sqlite", slow_counting_connect)

    def get(_index: int):
        start.wait()
        return store.get_store()

    with ThreadPoolExecutor(max_workers=8) as pool:
        stores = list(pool.map(get, range(8)))

    assert all(s is stores[0] for s in stores)
    assert len(opened) == 1  # opened once, by one thread; nothing leaked
    stores[0].put(("local", "probe"), "k", {"ok": True})  # and the one we kept works
    assert stores[0].get(("local", "probe"), "k").value == {"ok": True}


def test_close_store_closes_the_connection_and_the_next_call_reopens_it(app_db) -> None:
    first = store.get_store()
    store.save_company_research(7, {"summary": "Lumen Health builds AI for clinics."})

    store.close_store()
    store.close_store()  # closing twice is harmless

    with pytest.raises(sqlite3.ProgrammingError):
        first.conn.execute("SELECT 1")
    assert store.get_store() is not first
    assert store.get_company_research(7) == {"summary": "Lumen Health builds AI for clinics."}


def test_threads_can_write_memories_at_the_same_time(app_db) -> None:
    store.get_store()  # opened by this thread, used by the others
    workers, each = 8, 10
    start = threading.Barrier(workers)

    def work(index: int) -> None:
        start.wait()
        for item in range(each):
            store.save_company_research(index * 1000 + item, {"summary": f"{index}-{item}"})

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(work, i) for i in range(workers)]:
            future.result()

    for index in range(workers):
        for item in range(each):
            saved = store.get_company_research(index * 1000 + item)
            assert saved == {"summary": f"{index}-{item}"}
