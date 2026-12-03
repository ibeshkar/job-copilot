# Reliability: outbound calls, budgets, structured output, graph state

How the app calls models and web services, what it does when they fail, and how much one user
action may cost. Covers review findings C (bounded retries, latency and cost) and E (explicit
structured output and typed graph state).

Three kinds of evidence are kept apart in this document:

| Kind | Status |
|---|---|
| Offline tests (fake clock, mocked providers, no network) | run; see "Tests" |
| Live smoke test per provider | **not run** (no budget authorised); command in "Live checks" |
| Measured quality evaluation per provider | **not run**; command in "Live checks" |

## 1. One retry owner, one deadline

**Before** (measured on the old `app/agent/llm.py` with a mocked transport): the SDK retried
once (`max_retries=1`), tenacity made 3 attempts around that, and the schema loop ran twice
around both. One logical call could send **12 HTTP requests of up to 60 s each**; a `429` with
`Retry-After: 120` made the SDK sleep 120 s three times; nothing interrupted a request in
flight; the schema repair got a whole new retry allowance.

**Now** every operation has exactly one owner for retries, `call_with_retries`
(`app/utils/deadline.py`), and one `Deadline` that covers attempts, waits between attempts and
the time inside each request.

| Operation | Owner | Attempts | Deadline | Per-request timeout |
|---|---|---|---|---|
| Model call (`invoke_structured`, `invoke_chat`) | `app/agent/llm.py` `_send` | 3 (`LLM_MAX_ATTEMPTS`) + 1 repair (`LLM_MAX_REPAIRS`) | 120 s (`LLM_CALL_DEADLINE_SECONDS`), never more than what is left of the workflow's time budget | what is left of the deadline, at most 60 s (`LLM_ATTEMPT_TIMEOUT_SECONDS`) |
| Web search (Tavily) | `app/tools/company.py` `_tavily_search` | 2 (`SEARCH_MAX_ATTEMPTS`) | 20 s (`SEARCH_DEADLINE_SECONDS`), same rule | at most 10 s (`SEARCH_ATTEMPT_TIMEOUT_SECONDS`) |
| Job feeds (Arbeitnow, Greenhouse) | `app/discovery/adapters/base.py` `get_json` (the discovery workstream's code; it uses the same `call_with_retries` and `Deadline`) | bounded there | one per search | from the deadline |
| Embeddings | the OpenAI SDK (LangChain's vector store calls it, not our wrapper) | 3 | none end-to-end | 30 s (`EMBEDDING_TIMEOUT_SECONDS`) |

Details that matter:

- The provider SDK's own retries are off for chat models (`max_retries=0` in
  `build_chat_model`). The worst case for one logical model call is **4 requests** (3 attempts
  + 1 repair), not 12: a repair uses what is left of the same attempt allowance and the same
  deadline.
- The timeout is passed **per request** and reaches httpx: `llm.with_structured_output(schema,
  timeout=…)` binds it to the model call; `runnable.invoke(messages, timeout=…)` for chat.
  (Keyword arguments to `.invoke()` of a structured runnable are dropped by LangChain's
  `RunnableParallel`, which is why it is bound instead.) Tests read the value from the httpx
  request and check that it shrinks as the budget is used.
- An HTTP timeout applies per read, so a provider that trickles bytes could hold a request
  open. `_guarded` runs each request on a helper thread and stops waiting after the timeout
  plus `HARD_TIMEOUT_GRACE_SECONDS` (2 s). The abandoned thread ends with its own read timeout.
- A `429` waits as long as `Retry-After` says, if that fits the remaining budget. If it does
  not, the call fails at once with `RateLimitedError` (carrying the hint) instead of sleeping.
- Tavily was called through `langchain-tavily`, which sends `requests.post` **with no timeout**
  and never retries. It is now called with httpx directly, with the same request fields.

## 2. Typed errors

Each failure becomes one error class from `app/utils/errors.py`. Every class has
`user_message`, `code`, `http_status` and `retryable`; `friendly_message()` works for all.

| Failure | Class | `code` | Retried by us | `retryable` |
|---|---|---|---|---|
| Request rejected (400/413/422, context too long) | `LLMInvalidRequestError` | `ai_request_rejected` | no | no |
| Key rejected (401), no permission (403), no credit (402) | `LLMAuthError` (a `ConfigError`) | `ai_auth_failed` | no | no |
| Unknown model, unsupported capability (404, capability 400, not in the table) | `ModelConfigError` (a `ConfigError`) | `model_configuration_error` | no | no |
| Refusal / content filter | `LLMRefusalError` | `ai_refused` | no, and not repaired | no |
| Answer cut off at the token limit | `OutputTruncatedError` (a `StructuredOutputError`) | `ai_output_truncated` | no | no |
| Answer does not match the schema after the repair | `StructuredOutputError` | `ai_output_invalid` | one repair | yes |
| Rate limited beyond the budget | `RateLimitedError` (an `LLMServiceError`) | `ai_rate_limited` | within budget | yes |
| Timeouts, no connection, 5xx | `LLMServiceError` | `ai_service_unavailable` | within budget | yes |
| Deadline used up | `DeadlineExceededError` | `deadline_exceeded` | – | yes |
| Workflow budget used up | `BudgetExceededError` (`.limit`, `.preserved`) | `budget_exceeded` | – | yes (a new action has a new budget) |
| Search: key rejected | `SearchAuthError` (a `ConfigError`) | `search_auth_failed` | no | no |
| Search: query rejected | `SearchRequestError` | `search_request_rejected` | no | no |
| Search: rate limit or plan used up (432/433) | `SearchRateLimitedError` | `search_rate_limited` | 429 within budget | yes |
| Search: timeout, no connection, 5xx, unreadable answer | `ExternalServiceError` | `external_service_unavailable` | within budget | yes |

"Nothing found" is not an error: `_tavily_search` returns `{"results": []}` only when Tavily
answered with no results. Every failure is raised.

## 3. Workflow budgets

A deadline bounds one call. `app/agent/budget.py` bounds one **user action**:

```python
with track_run("draft", job_id=3), workflow_budget("draft") as running:
    graph.stream(...)
running.summary()   # calls, tokens, estimated cost, latency, retries, …
```

Limits (defaults in `WORKFLOW_BUDGET_DEFAULTS`, `app/config.py`; override with the env var
`WORKFLOW_BUDGETS`, JSON of the same shape, e.g. `{"*": {"max_cost_usd": 0.2}}`):

| Limit | Default (`*`) | Counts |
|---|---|---|
| `max_model_calls` | 20 (fit analysis 40, draft 12, chat 16, interview 8, help 4, learning 4) | HTTP requests to the model, retries and repairs included |
| `max_total_tokens` | 120 000 | input + output, also of answers that failed validation |
| `max_cost_usd` | 0.50 | estimated from `MODEL_PRICING` (a model without a price counts as $0) |
| `max_seconds` | 240 | wall-clock time of the whole action |
| `max_repairs` | 3 | "your answer did not match the schema" requests |
| `max_judge_calls` | 4 | LLM fact-check requests (`purpose="judge"`) |
| `max_regenerations` | 1 | automatic rewrites after the fact check complained |

The budget is checked **before** every request, so an action stops before spending more, at a
step boundary. `BudgetExceededError.user_message` names the limit and lists what is saved.
An unknown limit name or a negative value in `WORKFLOW_BUDGETS` is a `ConfigError`.

Where budgets are opened: `applications._stream` (every workflow run, by its action name),
`interview._run`, `company.run_research`, `salary.run_estimate` and the `estimate_salary`
tool, `help.ask`, `learning.learn_from_edit` / `learn_from_ratings`, and the chat
(`copilot._safely`: `with track_run("chat", thread_id=…), workflow_budget("chat"):` around
every graph run; default limit 16 calls and 300 s). A budget opened inside another joins the
outer one (a salary estimate started by the chat counts against the chat). When the chat's
budget runs out, the stream ends with one "error" event carrying
`BudgetExceededError.user_message`; the last checkpoint is after a finished step (every tool
call answered), so Retry and a new message both work (`tests/test_copilot_budget.py`).

## 4. Metrics by model

Every request reports to a per-model `Meter`: calls, input/output tokens, latency, retries,
validation failures, repair attempts, fact-check requests, refusals, estimated cost.
`track_usage` saves them with the tokens, one `UsageLog` row per action and model (columns
added by migration 20: `calls`, `retries`, `validation_failures`, `repair_attempts`,
`judge_calls`, `refusals`, `latency_ms`, `provider`, `workflow`). Rows from before keep
`0` / `""`, which reads as "not recorded".

- `usage.metrics_by_model(since=None) -> list[ModelMetrics]`
- `usage.metrics_by_workflow(since=None) -> list[ModelMetrics]`
- `ModelMetrics.average_latency_ms`, `.validation_failure_rate` (None without recorded calls)

Both are scoped to the current user. `usage_since`, `last_action`, `usage_report` and
`budget_warning` behave as before.

## 5. What the user sees when a run stops

`RunResult` (`app/services/applications.py`) keeps `ok, job_id, message` and adds:

| Field | Meaning | Example |
|---|---|---|
| `code` | the error's stable code | `ai_rate_limited` |
| `retryable` | the same action can succeed unchanged | `True` |
| `failed_step` | the step that was running | `Writing the drafts` |
| `preserved` | finished work in the checkpoint (labels and counts only) | `["Posting read", "12 requirements extracted"]` |
| `retry_action` | what continues without repeating anything | `retry_analysis`, `resubmit_review`, `retry_interview` |
| `explanation` | all of the above as one text for the UI | |

`retry_action` is read from the saved state after the failure, not guessed.

Continuing never repeats a side effect:

| Step | Write | Why a repeat is safe |
|---|---|---|
| `remember_confirmed_facts` | facts to long-term memory | facts already in memory are skipped |
| `output_guard` | AI draft version | skipped if exactly this draft is the newest saved version (`deps.draft_already_saved`) |
| `save_to_tracker` | board card; user-edited draft version | the card is overwritten with the same values; the edited version is skipped if already newest |

Open: `summarise` in the interview graph saves the finished session after its model call. If
the process dies between that database commit and the checkpoint write, a retry saves the
session a second time. A model failure cannot cause this (it happens before the save).

## 6. Structured output per model

`app/agent/model_capabilities.py` holds one entry per id in `config.CHAT_MODELS`: the method
(`json_schema` strict / `function_calling` / `json_mode`), whether tools are supported, when
and where it was verified.

Verified on **2026-12-01** against `GET https://openrouter.ai/api/v1/models` →
`data[].supported_parameters` (public; no key and no app name are sent):

| Model | `structured_outputs` | `response_format` | `tools` + `tool_choice` | Method |
|---|---|---|---|---|
| `openai/gpt-4o-mini` | yes | yes | yes | `json_schema`, strict |
| `openai/gpt-4.1-mini` | yes | yes | yes | `json_schema`, strict |
| `openai/gpt-4.1-nano` | yes | yes | yes | `json_schema`, strict |
| `openai/gpt-4o` | yes | yes | yes | `json_schema`, strict |
| `anthropic/claude-haiku-5.5` | yes | yes | yes | `json_schema`, strict |
| `google/gemini-3.1-flash-lite` | yes | yes | yes | `json_schema`, strict |

What this does and does not show: the listing says each model **accepts** these parameters
through OpenRouter. That a provider really enforces a strict schema was not exercised live for
any of them. Every answer is therefore still validated by Pydantic in our code.

Re-verify: `uv run python -m app.agent.model_capabilities` (exit 0 = table matches, 1 =
differences listed, 2 = listing unreachable; the table is never changed automatically).

Rules:

- An unknown model, or a method the model's entry does not support, raises `ModelConfigError`
  before any request. There is no silent fallback to another method.
- A model that could not be verified gets `unverified(model)`: tool calling without strict
  mode, marked `verified=False`.
- Strict mode needs a schema with no defaults, every field required and no free-form objects.
  `assert_strict_compatible` checks this before the first request; a test checks every schema
  in `state.LLM_OUTPUT_SCHEMAS` on the JSON that goes over the wire, and that every
  `invoke_structured` call site uses a listed schema.
- A refusal (`refusal` field, `finish_reason` `content_filter`) is `LLMRefusalError`: not
  retried, not repaired. A cut-off answer is `OutputTruncatedError`.
- A malformed answer is never returned. It gets one repair request, then `StructuredOutputError`.
- The log line for an invalid answer holds schema, model, prompt id@version, method, error
  type and field names, answer length and finish reason. Never the answer or the prompt.

### Paths that no longer hide a failed AI step

| Path | Before | Now |
|---|---|---|
| Output guard (`nodes/drafting.py`) | a failed fact check failed the run; no cap on judge calls | no verdict (malformed, refused, cap reached) → `guard_status = "unavailable"`, the progress line and the Documents tab say the draft is **not fact-checked**; the Python checks still run. Outages, rate limits and auth errors stop the run, resumable at this step |
| Learning at acceptance (`nodes/learning.py`) | failure logged, nothing shown | `learning_status = "skipped"` and a progress line; the drafts are saved |
| Evidence grading, fit, claims, requirements | no fallback | unchanged: a failure stops the run with a typed error |
| Chat topic guard (`copilot_graph.input_guard`) | fails **open** on `StructuredOutputError` | fails **closed**: a malformed, refused or cut-off verdict answers `GUARD_UNAVAILABLE_MESSAGE` ("I couldn't check this message just now… send it again") and the agent is not called; the Python rules still run first. Outage, rate limit, deadline, budget and key errors raise as before, so the chat shows their message and Retry (docs/SECURITY.md, `tests/test_copilot_graph.py`) |
| `services/learning.py` (edits after acceptance, ratings) | failure logged, returns `[]` | unchanged: nothing is claimed as learned, but the user is not told the attempt failed |

## 7. Typed graph state

| Field | Before | Now | Tolerant reader |
|---|---|---|---|
| `regenerate` | `dict \| None` | `RegenerateRequest(section, instruction) \| None` | `as_regenerate` |
| `learned_rules` | `list[dict]` | `list[LearnedRuleRef(key, rule)]` | `as_learned_rules` |
| `review_action` | `str \| None` | `Literal["continue", "stop", "add_context"] \| None` | `as_review_action` |

Both models are in `CHECKPOINT_TYPES`, so the checkpointer revives them.

**Previously saved state.** Checkpoints written before hold plain dicts and strings. Every
reader (nodes, routing, `get_workflow_view`, `learning.still_saved`) goes through an `as_*`
function that accepts both shapes. `tests/test_state_compat.py` writes old-shape state to a
SQLite checkpoint file, closes the connection, and reads and resumes it on a new one: a
pending regenerate request is carried out, an old fit decision routes the run, and a finished
run still shows its learned rules with Undo. Not tested: a real `checkpoints.db` produced by
the previous release (the old shapes are written through the current serializer).

## 8. Model construction and offline mode

Model objects are created in two functions of `app/agent/llm.py` and nowhere else:
`build_chat_model(settings, *, model, temperature, max_tokens, max_retries=0)` and
`build_embeddings(settings)`. `get_llm()` and `get_embeddings()` call them.

With `JOBCOPILOT_OFFLINE=true` they call `_offline_chat_model(settings, *, model, temperature,
max_tokens)` and `_offline_embeddings(settings)` instead of building the OpenRouter client,
also when a key is configured. **No offline provider is installed yet**: today these return
stand-ins that can be created and passed around (graphs build, saved work can be read) and
raise `ConfigError` on every call. Offline mode never falls back to the paid provider.

## 9. Tests

All offline. The LLM tests run the real client stack (LangChain → openai SDK → httpx) against
`httpx.MockTransport` with a fake clock (`tests/fakes.py`: `FakeClock`, `FakeProvider`).

| File | Covers |
|---|---|
| `tests/test_llm_deadline.py` | retry bound, shrinking per-request timeouts, deadline, `Retry-After`, non-retried errors, refusals, repair in the same deadline and budget, log content |
| `tests/test_llm_structured_capabilities.py` | capability table, strict schemas, unknown/unsupported models, the same cases for each of the 6 model ids, all three methods |
| `tests/test_budget.py` | each limit, nesting, per-model counters, saved rows, reports, migration 20 on an old database |
| `tests/test_run_failure_info.py` | failed step / preserved / retry action, budget exhaustion mid-run, retry without duplicate facts or drafts, fact check and learning never silently "passed" |
| `tests/test_state_compat.py` | typed fields, old-shape checkpoints load and resume |
| `tests/test_search_deadline.py` | Tavily: timeouts, retries, typed errors, key never logged |
| `tests/test_log_hygiene.py` | redaction of keys and quoted values, `safe_error_summary` |
| `tests/test_llm_model_seam.py` | one construction point, offline mode fails closed, plug-in point |

## 10. Live checks (not run)

These call paid providers. They need `OPENROUTER_API_KEY` and an authorised budget. **None of
them was run for this change.**

Live smoke test, once per provider (the three sample jobs through the real graph):

```bash
for model in openai/gpt-4o-mini anthropic/claude-haiku-5.5 google/gemini-3.1-flash-lite; do
  DEFAULT_MODEL=$model RUNTIME_DIR=$(mktemp -d) uv run pytest -m live tests/test_live_fit.py \
    tests/test_live_drafting.py
done
```

Then read the per-model numbers the runs recorded (validation failures, repairs, latency,
cost) with `usage.metrics_by_model()` on that runtime directory.

Measured quality evaluation, same cases per provider (see docs/EVALUATION.md):

```bash
for model in openai/gpt-4o-mini anthropic/claude-haiku-5.5 google/gemini-3.1-flash-lite; do
  DEFAULT_MODEL=$model RUNTIME_DIR=$(mktemp -d) uv run python evals/run_evals.py
done
```
