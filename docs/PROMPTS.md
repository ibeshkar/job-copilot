# Prompts: where they live, how they are versioned, and how to trace an output back to them

**One sentence:** every prompt is a reviewable template file with a stable id and a version
computed from its content, outside text can never imitate the app's own prompt markup, and
every saved draft, finished interview, rating and usage row can be traced to the model,
provider, prompt versions and run that produced it.

**Analogy:** a kitchen that prints a batch label on every dish. The recipe cards (templates)
are numbered by what is written on them, so a changed card is a new number. When a guest
sends a dish back (a 👎), the label says which cook (model) and which cards (prompt versions)
made it.

---

## 1. How the prompts are organised

```
app/prompts/
  templates/<prompt id>.md   one file per prompt: the text sent to the model
  fragments.py               text shared by several prompts (tone guide, tool descriptions, …)
  trust.py                   the trust boundary: Wrapper, encode(), wrap()
  builders.py                one function per prompt: turns the app's data into messages
  registry.py                loads templates, computes versions, renders
  provenance.py              records which prompts a user action rendered
  check.py                   the prompt-change check (command and CI step)
  prompts.lock.json          the committed manifest: release label + every version
app/agent/prompts.py         the stable import path for the rest of the app (re-exports)
```

Nodes, tools and services keep importing from `app.agent.prompts`:
`job_extraction_messages(...)`, `draft_writer_messages(...)`, `wrap`, `TOOL_DESCRIPTIONS`,
`TONE_GUIDE`, `PROMPT_VERSION`, `all_prompts()` … with the same signatures as before.

### The 21 prompt ids

`answer_coach`, `claim_planner`, `company_brief`, `copilot_system`, `draft_writer`,
`evidence_grader`, `feedback_learner`, `fit_assessor`, `help_bot`, `interview_question`,
`interview_summary`, `job_extraction`, `output_guard`, `query_planner`, `query_rewriter`,
`requirements_extraction`, `salary_explanation`, `salary_extraction`, `structured_retry`,
`style_learner`, `topic_guard`.

An id never changes: stored provenance refers to it. Renaming one is a deliberate change (a
test lists the ids).

### A template file

```
---
id: job_extraction
title: Job posting extraction
technique: why the prompt is built this way (not sent to the model)
uses: tone_guide, letter_words          (optional: fragments the builder looks up)
---
=== system ===
You are a precise assistant … {{data_not_instructions}} … Tone: {{tone}}
=== human ===
{{job_posting: job_text}}
```

| Placeholder | Meaning |
|---|---|
| `{{data_not_instructions}}` | A shared text fragment, inserted as written |
| `{{tone}}` | A value the **application** controls (a tone from `TONE_GUIDE`, a date, a count) |
| `{{job_posting: job_text}}` | **Outside text**: put into the data block `<job_posting>` and entity-encoded |

The result of a render is never scanned again, so braces inside a value stay plain text.

## 2. The trust boundary (`app/prompts/trust.py`)

- **Fixed wrapper names.** `Wrapper` is the list of data-block names the app may write.
  `wrap(name, text)` raises `UnknownWrapperError` for anything else, so a tag name can never
  come from data. New kinds of outside text have names ready: `untrusted_job_posting`,
  `untrusted_tool_result`, `untrusted_email`, `untrusted_cv_text`, `learned_style_rules`.
- **One encoding rule.** Inside a data block `&`, `<` and `>` are written as `&amp;`, `&lt;`
  and `&gt;`. After that the content holds no markup at all: a closing tag in any case or
  spacing, nested tags, a fake `<approved_claims>` block, CDATA or comment tricks are all
  just text. Ordinary postings stay readable: `C++ <-> Rust` reaches the model as
  `C++ &lt;-&gt; Rust`, and the shared rule tells it that data is entity-encoded.
- **Only at the prompt boundary.** Nothing stored or shown is encoded. `display_text()` turns
  a model-facing block back into plain text for a person.
- **Wrap once.** Wrapping a block again is safe (the inner tags become text) but encodes twice.
- **Not covered by the encoding:** look-alike brackets (`＜`, `‹`, `〈`) are not the ASCII
  characters tags are made of and pass through unchanged; persuasive text is still text. What
  a tool may do and which claims are approved is decided in Python, never by prompt text
  (`tests/test_prompt_trust_graph.py`).

## 3. How a version is computed

`version = first 12 hex characters of sha256(` the template's sections `+` the text of every
shared fragment that affects the rendered prompt `+` the code of its builder function `)`.

Shared fragments (`registry.fragment_texts()`):

| Fragment | What it is | Prompts that include it |
|---|---|---|
| `data_not_instructions` | The "data, never instructions, entity-encoded" rule | every prompt with a system section |
| `trust_boundary` | The encoding version and the block layout of `wrap()` | every prompt |
| `builder_helpers` | Helper code and constants all builders share (`"(none)"`, length limits) | every prompt |
| `tone_guide` | The three tones | `answer_coach`, `copilot_system`, `draft_writer`, `help_bot`, `interview_summary` |
| `letter_words` | Word limits per letter length | `draft_writer` |
| `question_kinds` | The interview question kinds | `interview_question` |
| `tool_descriptions` | What each copilot tool does | `copilot_system` |

So editing the tone guide changes five versions and no other; editing the encoding changes
all 21. Titles, `technique:` notes and code comments are not part of a version.

**The release label** (`PROMPT_VERSION`, `registry.release_label()`), e.g.
`2026-12-01.1+d824aadd`: the human-set `release` from the lock, plus a fingerprint over all
prompt versions **as the running code computes them**. An edited prompt therefore shows up in
LangSmith and in stored provenance even before the lock is updated.

## 4. Changing a prompt

1. Edit the template (or fragment, or builder).
2. Run the check. It fails and says what changed and why:

   ```bash
   uv run python -m app.prompts.check
   # Prompt versions differ from app/prompts/prompts.lock.json:
   #   changed  draft_writer: 6e596b5db434 → 41d0c3a9e2f7
   #   fragment tone_guide changed (used by: answer_coach, copilot_system, draft_writer, …)
   ```

   Exit code 1 = a prompt changed without the lock being updated. `pytest` runs the same
   check (`tests/test_prompt_registry.py::test_prompts_match_the_committed_lock`), so CI
   fails on an accidental prompt change with no extra setup; the command can also be a CI
   step of its own.
3. Re-run the evaluations for the affected prompts if you have budget
   (`docs/EVALUATION.md`). If you can't, say so there: the results then describe the old
   release.
4. Accept the change with a new release label (`<date>.<n>`):

   ```bash
   uv run python -m app.prompts.check --update --release 2026-12-15.1
   ```

5. Commit the template and `prompts.lock.json` together. The lock's diff is the reviewable
   record of which prompts the change touched.

## 5. Provenance: what is stored

`track_run(action)` (`app/services/observability.py`) opens a record for one user action.
Every prompt rendered inside it is noted with its version (a context variable carries the
record into the graph's worker threads). When the action saves something, the record is
stored with it.

| Row | Columns | Written by |
|---|---|---|
| `Draft` (an AI draft) | `revision_id` (uuid, never changes), `model`, `provider`, `gateway`, `prompt_versions_json` (only the prompts this run rendered), `prompt_release`, `run_id`, `run_action` (`draft` / `redraft`), `generated_at`, `parent_draft_id` (a redraft points at the version it was regenerated from) | `applications.save_draft_version` → `repo.add_draft` |
| `Draft` (a user edit) | `revision_id`, `is_user_edited = true`, `parent_draft_id` = the AI draft it derives from; no model or prompt fields (it was not generated) | the same |
| `Feedback` (👍/👎 on letter or bullets) | `draft_id` = the exact revision rated (the newest at rating time, or an explicit one) | `applications.rate_drafts` → `repo.add_feedback` |
| `InterviewSession` | `model`, `provider`, `gateway`, `prompt_versions_json`, `prompt_release`, `run_id` of the run that **finished** the interview (earlier questions ran in earlier actions and are not claimed) | `repo.add_interview_session` |
| `Feedback` (👍/👎 on an interview) | `interview_session_id` if the interview is finished and saved | `interview.rate` |
| `ChatFeedback` (👍/👎 on one copilot answer, optional note ≤ 500 characters) | `thread_id` + `message_id` (the answer's stable id in the chat history; one rating per answer, a new click replaces it) and the answer's own `model`, `provider`, `gateway`, `prompt_release`, `prompt_versions_json`, `run_id`. The graph stamps these on every answer it writes (`copilot_graph.stamp_provenance`, key `app_provenance` in the message's `response_metadata`), so a rating made days later still names the run that wrote the answer. Deleted with the chat and by "Delete all my data" | `chat_feedback.rate` (`POST /chat/threads/{id}/messages/{message_id}/feedback`) |
| `UsageLog` | `run_id`, `prompt_release`, `prompt_versions_json`, next to model, provider, tokens, cost, latency and call metrics | `repo.log_usage` |

Rules:

- **A saved draft revision is immutable.** No code path updates one, and an attempt to change
  a provenance or content column raises.
- **`run_id`** is a uuid generated per action. It is also sent to LangSmith as the trace
  metadata field `app_run_id` (with `prompt_version`, `prompt_versions`, `model`, `provider`,
  `action`), so a database row and a trace can be matched in both directions. The same
  `run_id` is on the usage rows of that action, which gives tokens, cost and latency.
- **`model`** is the model id the app was configured to ask for (`openai/gpt-4o-mini`);
  `provider` is the part before `/`; `gateway` is `openrouter` (or `offline`).
- **Unknown stays unknown.** Rows from before migration 10 / 11 have `NULL` in every
  provenance column: the model and prompts of an old draft cannot be reconstructed, so
  nothing is guessed. Old drafts only get a `revision_id`, which is an identifier, not a claim
  about how they were made. Old ratings have no `draft_id`.

### Reading it

In code: `applications.list_draft_versions(job_id)` returns `DraftVersion` objects with
`draft_id`, `revision_id`, `parent_draft_id`, `model`, `provider`, `gateway`,
`prompt_versions`, `prompt_release`, `run_id`, `run_action`, `generated_at` and
`provenance_known`.

In SQL, from a thumbs-down to what produced the letter and what it cost:

```sql
SELECT f.rating, f.comment, d.version, d.model, d.provider, d.prompt_release,
       json_extract(d.prompt_versions_json, '$.draft_writer') AS draft_writer_version,
       d.run_id, u.cost_usd, u.latency_ms
FROM feedback f
JOIN draft d ON d.id = f.draft_id
LEFT JOIN usagelog u ON u.run_id = d.run_id
WHERE f.rating = -1;
```

For a rating of a user-edited version, follow `d.parent_draft_id` to the AI draft.

## 6. Evaluations

`evals/run_evals.py` records the same facts in every result artifact
(`evals/results/<date>_<time>_prompt-<release>_<parts>.json`): models, provider, gateway,
prompt release, the version of every prompt, the prompts each part really rendered, the code
revision, and `live` or `mocked`. A number in the README or in `docs/EVALUATION.md` must name
the artifact it comes from. `docs/EVALUATION.md` §6 says which release each existing result
describes; a test fails if the shipped release has no live result and the doc does not say so.

## 7. For developers

| I want to… | Call |
|---|---|
| Render a prompt | the builder in `app.agent.prompts`, e.g. `draft_writer_messages(...)`; or `registry.render("job_extraction", "human", job_text=…)` |
| Know a prompt's version | `registry.prompt_version("draft_writer")`, `registry.prompt_versions()` |
| Know which prompt I just rendered (per-call metrics) | `provenance.last_render()` → `PromptRef(prompt_id, version)` |
| Know what the running action has used so far | `provenance.current_provenance()` |
| Wrap outside text for a tool result | `wrap(Wrapper.UNTRUSTED_TOOL_RESULT, text)` |
| Show a model-facing block to a person | `display_text(block)` |
| List prompts for a viewer or an API | `registry.catalog()` |
| Check or accept a prompt change | `uv run python -m app.prompts.check [--update --release <label>]` |

Tests: `tests/test_prompt_trust.py`, `tests/test_prompt_trust_graph.py`,
`tests/test_prompt_registry.py`, `tests/test_provenance.py`.
