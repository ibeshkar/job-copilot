# Persistence of workflow state

How the app saves the state of its three LangGraph workflows (application workflow, copilot
chat, mock interview) and its long-term memory, which deployment that was tested for, and what
is not supported.

**One sentence:** each process opens `checkpoints.db` once, all graphs share that connection
behind one lock, SQLite runs in WAL mode with a 5-second busy timeout, and a saved thread can
only be opened by its owner.

**Analogy:** one notebook on one desk. Everybody in the office (the threads of the process)
writes through the same clerk (the lock), one entry at a time. A second office (another
process) can use the notebook too, but has to wait at the door for a moment while the first
one writes.

---

## 1. What is stored where

| File (in `RUNTIME_DIR`, default `data/runtime/`) | Content | Opened by |
|---|---|---|
| `checkpoints.db` | The state of every graph thread: `job-<id>` (application workflow), `chat-<12 hex>` (copilot chat), `interview-<job id>` (mock interview) | `app/agent/checkpoint.py` → `get_checkpointer()` |
| `memory.db` | Long-term memory (profile, preferences, facts, style rules, company research), namespaced per user | `app/memory/store.py` → `get_store()` |
| `app.db` | Jobs, drafts, chat owners (`ChatThread`), users, … | `app/db/repo.py` (its own engine, also WAL + 5 s busy timeout) |

## 2. Connection lifecycle

**Before:** `make_checkpointer()` ran once per graph, so a process held three connections to
the same file, opened with default settings (no busy timeout set by the app, never closed).
`get_store()` did the same for `memory.db`.

**Now:**

- `get_checkpointer()` returns **one checkpointer per process and database file** (cached by
  the resolved path). `get_application_graph()`, `get_copilot_graph()` and
  `get_interview_graph()` all receive this object.
- `make_checkpointer(db_path)` is the public constructor behind it. Tests and scripts use it
  to open a file of their own.
- `close_checkpointers()` closes every connection the process opened and forgets the cached
  graphs. It runs when the API shuts down (`app/api/main.py` → `SHUTDOWN_HOOKS`), at
  interpreter exit (`atexit`) and between tests (`tests/conftest.py` → `clear_app_caches`).
  The next call to `get_checkpointer()` opens a new connection.
- `get_store()` / `close_store()` follow the same pattern for `memory.db`.
- **First open:** when several threads ask for a file that isn't open yet, one thread opens it
  and the others wait for it (a lock per file), for both `get_checkpointer()` and
  `get_store()`. Opening a new file from several connections at once makes their WAL switches
  collide ("database is locked", without waiting for the busy timeout), and a
  `functools.lru_cache` doesn't prevent it: it lets several threads run the function at once.
  `tests/test_checkpointing.py` races eight threads on a new file for each.

**Why one shared connection:** SQLite allows one writer at a time for the whole file. Several
connections inside one process cannot write in parallel; they only add lock hand-overs between
threads of the same program. One connection with one lock is the simplest lifecycle that fits,
and there is exactly one handle to close.

**Why sharing it between threads is safe** (read in the source of
langgraph-checkpoint-sqlite 3.1.2, `SqliteSaver.cursor`): every method of the saver runs
inside `with self.lock:` (a `threading.Lock`), which covers taking the cursor, the statements
and the commit. Two threads therefore never interleave statements of one transaction. That is
what makes `check_same_thread=False` acceptable. `SqliteStore` has the same kind of lock. One
consequence: `saver.list(...)` holds the lock until its iterator is used up, so read it into a
list before calling the saver again from the same thread.

## 3. Settings of each connection

Set in `app/agent/checkpoint.py` → `connect_sqlite()`:

| Setting | Value | Why |
|---|---|---|
| `journal_mode` | `WAL` | Readers do not block the writer and the writer does not block readers. The code reads SQLite's answer to the pragma; if the file cannot use WAL (read-only, some network file systems) it logs a warning instead of assuming |
| `busy_timeout` | 5000 ms | A writer waits up to 5 s for a lock held by another connection or process, then fails with "database is locked". Bounded: it never hangs |
| `synchronous` | `NORMAL` | With WAL, a crash of the process loses nothing. A power cut can lose the last transactions but does not corrupt the file |
| `check_same_thread` | `False` | The connection is used from several threads, serialised by the lock described above |
| transactions | deferred for the checkpointer, autocommit for the store | What `SqliteSaver` and `SqliteStore` expect. Every write transaction of the saver starts with a write statement, so it takes the write lock at once and the busy timeout applies |

The serializer is unchanged: `JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)`.
Only the app's own state types are rebuilt from a checkpoint; anything else is returned as
plain data.

## 4. Who may open a thread

- A chat thread belongs to the user who sent its first message (`ChatThread` table). Every
  public function of `app/services/copilot.py` checks this first and raises `NotFoundError`
  for another user's thread, for ids of job or interview threads, and for malformed ids.
- A workflow run is reached through `repo.get_job`, which only finds the user's own jobs.
- Second line, inside the checkpointer: `GuardedSqliteSaver` calls `deny_foreign_threads`
  before it **loads, lists or deletes** a thread, and refuses one that is recorded as another
  user's. LangGraph loads a thread's checkpoint in the caller's thread at the start of every
  run, `get_state` and `update_state`, so a refused caller gets nothing and saves nothing.
  The mock-interview service has no ownership check of its own for reads and relies on this.
- Individual saves (`put`, `put_writes`) are **not** checked again. LangGraph issues some of
  them from worker threads that do not carry the caller's context, so "who is asking" has no
  reliable answer there. A save can only follow a checked load.
- Chats saved before accounts existed have no owner row. They belong to the local user
  (`LOCAL_USER`), who adopts them on first use; nobody else can open them.
- The chat service returns lazy event streams. Each step of a stream runs in a copy of the
  caller's context taken when the function was called, so a web server may read the stream
  from any worker thread and it still acts as the user who asked.

## 5. Deployment scope that was tested

All of this is in `tests/test_checkpointing.py`, on temporary on-disk databases (macOS, local
disk, Python 3.14, SQLite as shipped with Python).

| Situation | Result |
|---|---|
| One process, 8 threads writing 96 runs to different graph threads through the shared checkpointer | All 480 checkpoints present, no state mixed between threads, no lock error |
| Two different graphs (chat and a counter) writing through the shared checkpointer at the same time | All state present |
| Two connections to the same file inside one process | Works (not how the app runs) |
| **A second process** writing to the same file at the same time (parent with 4 threads, child with its own connection) | Both finish, every checkpoint present, no "database is locked" |
| Another connection holds the write lock longer than the busy timeout | The step fails with `sqlite3.OperationalError: database is locked` after the timeout (no hang); reads still work; the run can be started again afterwards |
| A step raises in the middle of a run | The run stays at that step; continuing runs only the unfinished steps |
| Restart (every connection closed, new checkpointer and graph on the same file) | A broken-off run continues; a pause waiting for the user is still there and resumes, including a waiting link approval of the chat |
| A checkpoint file written by the previous version (three connections, default settings) | Loads, typed state included |
| A second user tries to read, continue or delete another user's chat, workflow run or interview | Refused (`NotFoundError`), nothing saved |

A larger manual run of the same kind (one process with 8 threads plus two more processes,
700 runs, 3,500 checkpoints) finished in about one second without an error. A copy of the
real pre-existing `checkpoints.db` (21 threads) was opened with the new checkpointer in a temp
folder: all threads loaded with their typed state. Neither is part of the test suite.

**Supported:** one API process (FastAPI with its thread pool and background runs) on a local
disk. A second process on the same data folder at the same time (a script or the CLI next to
the API, a short overlap during a restart) is safe for the stored data.

## 6. Not supported, or not tested

- **Several API worker processes as a way to scale.** The data stays intact (see above), but
  "one run per chat thread at a time" (`services/copilot.py` → `_busy`) is kept per process,
  and the API treats unfinished background runs as abandoned when it starts
  (`services/runs.py` → `mark_orphans`), which assumes it is the only API process. Two
  processes could run the same chat thread at once and interleave its conversation. Run one
  API process.
- **Network file systems** (NFS, SMB, some container volumes). WAL needs shared memory on the
  same machine. The code logs a warning if SQLite does not grant WAL; behaviour there is not
  tested.
- **Several machines, or high write volume.** SQLite has one writer for the whole file. If the
  app ever needs that, replace the checkpointer with a server database (LangGraph ships a
  Postgres saver with the same interface); `get_checkpointer()` is the single place to change.
- **Async graphs.** `SqliteSaver` is synchronous, and so are the app's graphs.
- **A writer blocked for more than 5 seconds** is an error for the step that was saving, not
  a wait. The user sees a friendly failure and can retry from the last saved step.
- **Power loss** can lose the most recent transactions (`synchronous=NORMAL`). The file stays
  consistent.
- **Deleted data stays in the file's free pages** until `VACUUM` (listed in
  `docs/SECURITY.md`, known gaps).
