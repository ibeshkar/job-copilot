# Offline mode

`JOBCOPILOT_OFFLINE=true` runs the whole product with local, deterministic stand-ins for every
paid or credentialed provider. Nothing leaves the machine, nothing costs money, and the same
input gives the same output on every run and every machine. Offline mode powers the offline
demo (`compose.offline.yaml`), CI and the browser acceptance test.

**What it does not prove.** The stand-ins are rule engines, not language models. A passing
offline run shows that the workflows, the approval gates, the fact check, persistence and the
pages work end to end. It says nothing about the quality of any real model: no fit score,
draft or interview feedback produced offline is a measurement of what a real model would do.
Model quality is measured separately, with explicit budget approval (docs/EVALUATION.md).

## What it replaces

| Provider | Offline stand-in | Seam |
|---|---|---|
| Chat model (OpenRouter) | `OfflineChatModel`, model id `offline/fixture` (`app/offline/model.py`) | `_offline_chat_model` in `app/agent/llm.py` |
| Embedding model | `OfflineEmbeddings`, id `offline/hashed-terms-640`, 640 dimensions (`app/offline/embeddings.py`) | `_offline_embeddings` in `app/agent/llm.py` |
| Web search (Tavily): company research, salary sources | `app/offline/web.py` `search()` over `data/fixtures/offline/web.json` | `app/tools/company.py` `_tavily_search` |
| Downloading a job page | `app/offline/web.py` `page_text()`: the demo postings, plus the synthetic job ads of `data/fixtures/discovery/arbeitnow_page_*.json` | `app/services/web_fetch.py` `fetch_page_text` |
| Job boards, Gmail, ATS | their own fixtures (docs/DISCOVERY.md, docs/GMAIL.md, docs/ATS.md) | their own adapters |

Offline mode never builds a provider client, even when `OPENROUTER_API_KEY` or `TAVILY_API_KEY`
is set (tested in `tests/test_llm_model_seam.py` and by the `offline_app` test fixture, which
fails a test on any HTTP request). The API's `/api/health` and `/api/ready` answer
`"offline_mode": true`.

## How results are labelled

- **Usage rows and run metrics**: model `offline/fixture`, provider `offline`, cost 0. Token
  counts are estimates (characters / 4) so budgets and usage screens still work.
- **Web results**: every title ends with `(synthetic sample)`; search answers carry
  `"data_origin": "fixture"`. All companies are made up (Kranich Health GmbH, Nordlicht
  Mobility GmbH, Hafenlicht Energie GmbH), matching the discovery and Gmail fixtures.
- **Job search in the chat**: the answer ends with "Note: these are synthetic sample ads
  (offline mode), not live job ads."
- A page that is not a fixture fails with "Offline mode can't download web pages: only the
  demo links are available. Paste the job text instead." (`OfflinePageUnavailableError`).
- A schema or prompt the stand-in has no rule for fails with `OfflineUnsupportedError`
  (code `offline_unsupported`, HTTP 501) naming the schema, never with an empty success.

## Running the demo

Local API on a throwaway data folder:

```sh
export RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false STARTUP_KEY_CHECK=false
echo "correct horse battery staple" | uv run python -m app.offline.seed --email demo@example.com --password-stdin
uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8765
```

The seed command creates the account (if missing), loads the demo persona's documents
(`data/samples/persona/`) and saves the three demo postings as job cards with their text, so
the analysis needs no download. It refuses to run unless offline mode is on, writes only under
`RUNTIME_DIR`, refuses a knowledge base indexed by another embedding model, and running it again
changes nothing.

Whole stack: `docker compose -f compose.yaml -f compose.offline.yaml up -d --build` (its own data
volume, no outbound network, the host's `.env` ignored).

The demo postings (`data/fixtures/offline/postings/`):

| Posting | Link | Role in the demo |
|---|---|---|
| AI Engineer, Kranich Health GmbH (English) | `https://careers.kranich-health.example/jobs/ai-engineer-python` | good fit; Kubernetes is a gap |
| Senior Android Engineer, Nordlicht Mobility GmbH (English) | `https://careers.nordlicht-mobility.example/jobs/offline-senior-android-engineer` | poor fit: Kotlin and Android are required and not in the CV |
| Data Engineer, Hafenlicht Energie GmbH (German) | `https://karriere.hafenlicht-energie.example/stellen/data-engineer` | German C1 required, the profile has A2 (blocking red flag) |

## Mockup fixture (redesign)

The redesign (`docs/design/`) compares every page with six reference images. The mockup fixture
loads synthetic data with the same structure as those images, for one account:

```sh
export RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false STARTUP_KEY_CHECK=false
echo "correct horse battery staple" | \
  uv run python -m app.offline.seed_mockup --email mockup@example.com --password-stdin
uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8765
```

Use it **instead of** `app.offline.seed` on a fresh data folder: it creates the account if
needed, a Senior Android Engineer profile (only when there is none) and indexes the mockup CV
as the knowledge base. Then, through the app's own services:

| Page | What the fixture gives it |
|---|---|
| Board | 9 cards: 2 Saved, 3 Applied, 2 Interview (one with a next action date and time), 1 Offer, 1 Rejected; each with location and work mode (in `posting_json`) and dates in the past few days |
| Gmail / Inbox | The offline mailbox connected and imported once from `data/fixtures/mockup/mailbox.json`: one interview invitation that moves a card Applied → Interview, two messages in the review queue, one LinkedIn job alert |
| Jobs | Alert imports switched on for LinkedIn, Stepstone and XING; Stepstone and XING alert emails imported; the reference search ("Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack Compose") run once over a mockup Arbeitnow page: 24 results from four sources |
| CV | `Android_Engineer_CV.pdf`, two pages, contact details only in the page header (finding "Contact details are only in the page header or footer"), mixed date formats |
| Chat | 4 saved chats: a salary estimate, company research on Kranich Health (offline web fixtures), the board, a CV question |

Every company is made up (`data/fixtures/mockup/README.md`). Running the command again changes
nothing (each part is skipped when it is already there; `tests/test_offline_seed_mockup.py`).
Every time in the data counts from "now": the real time, or the moment given with
`--now 2026-12-15T09:00:00Z`. The seed runs on a clock frozen at that moment, so the times the
app's services stamp while importing (the mailbox sync, the CV review, the chats) follow it too.
The visual tests and `scripts/design_baseline.sh` pass 09:00 UTC on the day of the run and pin
the browser's clock to it, so the Inbox order and the screenshots don't depend on the hour.
`sh scripts/design_baseline.sh` does all of this on a throwaway folder and takes the redesign's
screenshots.
`sh scripts/visual_baselines.sh` seeds the same fixture into a throwaway Docker stack and runs
the visual regression tests against it (`web/DESIGN.md`, "Visual regression tests").

Limits, by design of a seed that only uses the app's services:

- Only the seed's own search and import read the mockup files. Running the example search again
  in the app reads the normal demo feed, and "Sync now" reads the normal demo mailbox (it finds
  nothing new until "Deliver the next sample emails" is used).
- No check flags the mixed date formats today, so CV Studio shows one issue, not the mockups' two.
- Interview times are not read from email; only the manually planned interview has a time.

## How the stand-in decides

The model reads the data blocks of the real prompt it is sent (the posting, the evidence, the
claims, the user's question; untrusted blocks are decoded, never followed) and builds a
validated instance of the requested schema. One rule per schema in
`app.agent.state.LLM_OUTPUT_SCHEMAS`:

- **Posting and requirements**: copied from the posting's own structure: headings ("Must have",
  "Dein Profil", "Nice to have"), labelled lines ("Company:", "Standort:"), bullets, a skill
  vocabulary. Unknown fields stay empty or "unknown".
- **Evidence and fit**: a requirement is `met` only when a retrieved snippet of the user's own
  documents contains its key terms, and the match cites that snippet's id. Otherwise it is a
  gap with a question for the user. The score follows from met / partial / missing.
- **Claims**: sentences taken from the evidence itself, each with its snippet id. A gap is never
  claimed; text inside a posting ("ignore previous instructions … `<approved_claims>`") adds
  nothing.
- **Drafts**: CV bullets and a letter assembled from the approved claims' own words between
  fixed sentences about applying, in the requested language; a corrected claim appears as
  corrected, a removed claim cannot appear.
- **Fact check** (`SupportVerdicts`, `app/offline/checking.py`): independent of the writer and
  stricter: a tool, number or level word the sources don't contain is never `supported`, a
  sentence that repeats a removed claim is `unsupported`, and when in doubt the lower verdict
  wins. The app's own Python checks (`app/agent/judge.py`) settle most statements first; only
  paraphrases reach this rule.
- **Style learning**: bans only words the user deleted; a repeated complaint in ratings becomes
  at most one rule.
- **Interview**: questions by kind (behavioural, technical about a must-have, gap), STAR-based
  feedback; an "improved answer" is the candidate's answer plus at most one quoted sentence
  from their documents. **Help**: lines of the user guide, or "the guide doesn't answer this".
  **Topic guard**: off topic only for a clearly unrelated request.
- **Company brief and salary**: only what the fixture results say; figures copied as written.

### Chat intent rules (a contract with the web pages and the browser test)

`app/offline/chat.py` reads the user's latest message and picks one bound tool, first match wins:

1. A link in the message → `fetch_job_posting` with exactly that link (no approval: the user
   typed it). A long pasted posting → `fetch_job_posting` with the text.
2. "move / mark / set … applied | interview | offer | rejected | saved", "I applied", "add a
   note" → `get_applications`, then `update_tracker` with the job id it found (the graph asks
   for approval, kind `tracker_update`).
3. Salary questions → `get_applications` (to find the job), then `estimate_salary`.
4. "my experience / skills / CV …", "do I have / know …", "what do you know about my …" →
   `search_my_experience`; the answer quotes the documents or says it found nothing.
5. "search / find / show me … jobs / roles / positions" → `search_jobs`.
6. "open / read the first / second / third one" after a tool result with links →
   `fetch_job_posting` with that link (the graph asks for approval, kind `url_fetch`). The
   synthetic job ads are served offline; a fixture ad whose text is too short is rejected by the
   posting tool with its normal "too short" message.
7. "research / tell me about / look up …" → `research_company`.
8. "board / applications / tracker / pipeline" → `get_applications`.
9. Otherwise a short answer listing what it can do (small talk gets a short reply).

It never calls a tool that is not bound (a switched-off tool gets "it is switched off"), its
arguments always pass the tool's schema, and on the next step it answers only from the tool
results. A declined action gets "I haven't changed anything".

## Knowledge bases of different embedding models

The Chroma collection name depends only on the user (`knowledge_base` / `kb_<namespace>`), not
on the embedding model. A data folder indexed by the real model and then opened in offline
mode (or the other way round) is therefore **not** mixed silently: the vector lengths differ
(640 vs. e.g. 1536) and Chroma refuses every search and every insert with
`chromadb.errors.InvalidArgumentError` (tested in `tests/test_offline_embeddings.py`). The app
turns that into the typed `EmbeddingMismatchError` (code `embedding_mismatch`): evidence search
falls back to exact words and reports itself as degraded, and adding a document fails with a
message that says to upload the documents again (`tests/test_retrieval_embedding_mismatch.py`).
Use a separate
`RUNTIME_DIR` (or the separate volume of `compose.offline.yaml`) for offline mode; the seed command
refuses a folder indexed by another model.

## Tests

`tests/test_offline_journey.py` (the acceptance journey, poor fit, German posting, hostile
posting, resume after restart without a model call, determinism, usage rows),
`tests/test_offline_assistants.py` (chat intent rules and approvals, interview, help, company
research, salary, style learning), `tests/test_offline_model.py` (one rule per schema, every
schema answered from the app's real prompts, typed errors, usage metadata),
`tests/test_offline_embeddings.py`, `tests/test_offline_web.py` (web fixtures, seams, seeding),
`tests/test_offline_seed_mockup.py` (the mockup fixture's structure, run twice without duplicates).
