# Architecture

How the app is built, in diagrams. Each diagram has 10 boxes or fewer. For the "why" behind
each choice, see [`DECISIONS.md`](DECISIONS.md).

---

## 1. The layers

**One sentence:** the code is split into layers, and each layer only calls the layers below it.

**Analogy:** a restaurant. The web pages are the waiters (they talk to the guest), the API is
the pass where orders are taken and checked, the services are the head chef (they decide what
happens), the graphs and tools are the cooks, and the database, Chroma and the Store are the
pantry. A waiter never walks into the pantry.

```mermaid
flowchart TD
    WEB["web/ (Next.js)<br/>pages, features, generated API client"]
    API["app/api/ (FastAPI)<br/>routers, sessions, CSRF, runs"]
    SVC["app/services/<br/>applications, copilot, interview, onboarding, my_data, usage, …"]
    AG["app/agent/<br/>3 graphs, nodes, prompts, llm factory"]
    TL["app/tools/<br/>5 copilot tools + registry"]
    GD["app/guards/<br/>input, URL (SSRF), output"]
    RAG["app/rag/<br/>ingest + retriever → Chroma"]
    MEM["app/memory/store.py<br/>long-term memory (SqliteStore)"]
    DB["app/db/<br/>SQLModel tables + repo"]
    WEB --> API --> SVC --> AG
    AG --> TL
    AG --> GD
    AG --> RAG
    AG --> MEM
    SVC --> DB
```

| Layer | Folder | Rule |
|---|---|---|
| Web | `web/` | Next.js pages. Calls only the API, through the client generated from its OpenAPI schema; the browser never sees the API's address or any key. |
| API | `app/api/` | FastAPI routers under `/api/v1`: checks the session, CSRF header and input, then calls services. Long actions start a background run (202 + run id) that the browser polls. Never calls the LLM or the database directly. |
| Services | `app/services/` | One function per user action (`add_job`, `submit_fit_review`, `send_message`). Wraps runs in cost tracking and turns errors into friendly messages. |
| Agent | `app/agent/` | The three LangGraph graphs and their nodes. All prompts in `prompts.py`; every LLM call through `llm.py`. |
| Tools | `app/tools/` | The copilot's tools. `registry.py` lists them for the tool switches. |
| Guards | `app/guards/` | Input checks, URL checks, unsupported-claim checks. |
| Data | `app/rag/`, `app/memory/`, `app/db/` | Chroma (documents), the Store (facts about the user), SQLite (jobs, drafts, usage). |

Nodes get their services (LLM, retriever, Store, database) through `GraphDeps`
(`app/agent/deps.py`), so tests can swap in fakes without a network (D14).

---

## 2. Where data lives

Everything is on the user's computer, in `data/runtime/` (gitignored).

```mermaid
flowchart LR
    APP[The app]
    A[("app.db<br/>Job, Draft, Document,<br/>UsageLog, Feedback, InterviewSession")]
    C[("checkpoints.db<br/>graph state per thread_id<br/>(short-term memory)")]
    M[("memory.db<br/>profile, preferences, facts,<br/>style rules (long-term memory)")]
    V[("chroma/<br/>document chunks + embeddings")]
    O[OpenRouter / Tavily / Arbeitnow<br/>only while an AI step runs]
    APP --> A
    APP --> C
    APP --> M
    APP --> V
    APP -.text sent.-> O
```

| Store | File | Example content |
|---|---|---|
| App database | `app.db` | Job #3 "Junior AI Engineer", status `applied`, fit 88 |
| Checkpointer | `checkpoints.db` | thread `job-3` is paused at `claim_check` with 8 claims |
| Long-term memory | `memory.db` | `("local", "style_rules")` → "Avoid the word 'passionate'" |
| Vector store | `chroma/` | chunk `alex_novak_cv.md#3`: "Built DocuMind, a RAG chatbot…" |
| Log | `app.log` | errors with the job or thread id, never shown to the user |

---

## 3. The three graphs

The app uses three different agent shapes on purpose. Each fits its job.

| | Application workflow | Copilot chat | Mock interview |
|---|---|---|---|
| File | `app/agent/application_graph.py` | `app/agent/copilot_graph.py` | `app/agent/interview_graph.py` |
| Shape | Workflow (fixed order) | ReAct agent (LLM picks tools) | Loop (5 rounds) |
| Who picks the next step | Our edges | The LLM's tool calls | Our edges + a counter |
| Pauses (`interrupt()`) | fit_review, claim_check, draft_review | tool_approval | one per question |
| Thread id | `job-<id>` | `chat-<uuid>` | `interview-<job id>` |
| Why this shape | High stakes; must be auditable; nothing may skip the claim check | Open questions; any mix of tools | The same round repeats |

All three are compiled with the same SQLite checkpointer, so every pause survives a browser
refresh and an app restart.

### 3.1 Application workflow graph (the core)

15 nodes in the code. To keep the diagram readable, the analysis half and the writing half are
drawn separately.

**Analysis half** (from "Add job" to the fit card):

```mermaid
flowchart TD
    S[START] --> G[input_guard<br/>length, injection flag, empty KB]
    G -->|error| X[END with message]
    G --> I[ingest_job<br/>URL or text → JobPosting]
    I --> R[extract_requirements<br/>few-shot]
    R --> E[retrieve_evidence<br/>search + grade]
    E -->|nothing relevant,<br/>max 2 times| W[rewrite_queries]
    W --> E
    E --> F[assess_fit<br/>LLM classifies, Python scores]
    F --> H1{{fit_review<br/>pause}}
```

`ingest_job` and `extract_requirements` also stop at END with a friendly message if something is
wrong (unreadable link, not a job posting). That is the `_stop_on_errors` edge rule.

**Writing half** (from the user's "Continue" to the saved application):

```mermaid
flowchart TD
    H1{{fit_review}} -->|add context| E[retrieve_evidence]
    H1 -->|stop| S[save_to_tracker]
    H1 -->|continue| C[plan_claims]
    C --> H2{{claim_check<br/>pause}}
    H2 --> M[remember_confirmed_facts]
    M --> D[draft_materials<br/>approved claims only]
    D --> OG[output_guard<br/>LLM judge + Python checks]
    OG -->|issues, 1 rewrite| D
    OG --> H3{{draft_review<br/>pause}}
    H3 -->|regenerate a section| D
    H3 -->|accept| L[learn_from_edits] --> S --> Z[END]
```

The routing functions are small and named after the decision: `_after_retrieval`,
`_after_fit_review`, `_after_guard`, `_after_draft_review` in `application_graph.py`.

**Grounding, the runtime judge and approval** (what keeps the writing half honest):

| Step | Python decides | The model decides | Stored for the review screen |
|---|---|---|---|
| `assess_fit` | Drops cited ids that were not retrieved for that requirement; lowers a status the evidence can't carry (`ground_status`: `no_valid_evidence`, `profile_does_not_show_it`, `fewer_years_than_asked`, `evidence_shares_no_words`); computes the score; one gap question per must-have that is not met | met / partial / missing per requirement | `RequirementMatch.grounding_rule`, `claimed_status`; `FitReport.gap_questions` |
| `plan_claims` | Keeps only real evidence ids; `judge.judge_claims`: numbers, names, level words, shared wording against the cited evidence; a claim for a missing requirement is never supported | the claims; the LLM judge only for claims the Python checks can't settle (one request, `purpose="judge"`) | `Claim.support` (`ClaimSupport`: verdict, method, evidence ids, rule, reason) |
| `output_guard` | `judge.check_draft`: every sentence against the approved claims (removed claims, numbers, names, banned words); one rewrite if something is flagged, within `allow_regeneration()` | the LLM judge only for sentences the Python checks can't settle, within `judge_available()` | `fact_check` (`FactCheckReport`: status passed / issues / needs_review, judge not_needed / used / unavailable / capped, one `StatementCheck` per sentence with claim and evidence ids) |
| accept, edit, approve | `draft_approval`: an approval names one immutable revision; an edit makes a new revision and the job "needs review"; export as final and "applied" call `require_approved` | nothing | `DraftApproval` row |

The workflow snapshot of the web API carries the fact check per statement
(`WorkflowSnapshot.fact_check.statements`, `judge`, `judge_reason`, `checked_section`, status
`needs_review`). `evals/offline/` runs this whole path with a scripted model as a labelled
evaluation (docs/EVALUATION.md §11).

### 3.2 Copilot chat agent (ReAct)

```mermaid
flowchart LR
    S[START] --> G[input_guard<br/>rules + topic classifier]
    G -->|refused| E[END]
    G --> A[agent<br/>LLM + enabled tools]
    A -->|read tools| T[tools<br/>ToolNode]
    T --> A
    A -->|write tool| H{{approve<br/>pause}}
    H -->|yes| T
    H -->|no: 'declined'| A
    A -->|no tool calls| E
```

- Tools are bound on every call from the user's tool switches (`llm.bind_tools(enabled)`).
- `recursion_limit = 12` steps per message (`chat_config()`).
- The system prompt carries today's date, the tone, the enabled tool names and the user profile.

### 3.3 Mock interview loop

```mermaid
flowchart LR
    S[START] --> Q[generate_question<br/>kind from KIND_PLAN]
    Q --> K{{ask<br/>pause for answer}}
    K -->|answer| V[evaluate_answer<br/>STAR, score 1–5, better answer]
    K -->|stop| Y[summarise]
    V -->|fewer than 5| Q
    V -->|5 done| Y --> E[END]
```

---

## 4. The web request + `interrupt()` pattern

A browser request must answer quickly, and a reload or a server restart must not lose the
workflow. So nothing lives in the page or in the API process: the checkpointer holds the
workflow, and long steps run in the background as a **run** (`app/services/runs.py`) that the
browser polls.

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web page (/board/3)
    participant A as API (routers/workflow.py)
    participant S as Service (workspace.py, applications.py)
    participant G as Graph + checkpointer
    U->>W: opens the job (or reloads)
    W->>A: GET /jobs/3/workflow
    A->>S: workflow snapshot
    S->>G: get_state(thread "job-3")
    G-->>S: paused at fit_review, payload = fit card
    S-->>W: stage "fit_review", fit card
    U->>W: clicks Continue
    W->>A: POST /jobs/3/workflow/fit-review
    A-->>W: 202, run id
    A->>S: (background run) resume
    S->>G: Command(resume={"action": "continue"})
    G-->>S: runs plan_claims, pauses at claim_check
    W->>A: GET /runs/{id} until it has finished
    W->>A: GET /jobs/3/workflow → draws the claim check
```

A run that a restart cut off is marked interrupted at startup (`mark_orphans`); **Retry**
continues from the last saved step, because the checkpoint is still there.

---

## 5. The tools

| # | Tool (LLM name) | Type | Needs | File |
|---|---|---|---|---|
| 1 | `fetch_job_posting` | read | — | `app/tools/job_posting.py` |
| 2 | `search_my_experience` | read | — | `app/tools/experience.py` |
| 3 | `research_company` | read, external | `TAVILY_API_KEY` | `app/tools/company.py` |
| 4 | `search_jobs` | read, external | — (Arbeitnow, free) | `app/tools/job_search.py` |
| 5 | `estimate_salary` | read, external | `TAVILY_API_KEY` | `app/tools/salary.py` |
| 6 | `get_applications` / `update_tracker` | read / **write** (approval) | — | `app/tools/tracker.py` |

`app/tools/registry.py` → `TOOL_REGISTRY` holds a label, a default, the required keys and the
calls that need approval for each tool. A tool with missing keys is shown off and disabled.

---

## 6. Cross-cutting pieces

| Concern | Where | How |
|---|---|---|
| LLM access | `app/agent/llm.py` | `get_llm()` builds a `ChatOpenAI` pointed at OpenRouter; `invoke_structured()` adds retries and one schema retry |
| Prompts | `app/agent/prompts.py` | All prompts and tool descriptions, `PROMPT_VERSION`, `wrap()` for delimiters |
| Cost | `app/services/usage.py` | `track_usage(action)` counts tokens of every LLM call inside it → `UsageLog` |
| Tracing | `app/services/observability.py` | `track_run(action)` = cost tracking + LangSmith tags and metadata |
| Errors | `app/utils/errors.py` | `AppError` subclasses with a `user_message`; `friendly_message()` for unknown errors |
| Logging | `app/utils/logging.py` | `data/runtime/app.log`, with job and thread ids |
| Settings | `app/config.py` | `Settings` (pydantic-settings) + developer overrides + `MODEL_PRICING` |
| Company domains | `app/companies/` | Which web domain a card's logo uses, below |
| Overview | `app/services/overview.py`, `GET /insights/overview`, `GET /insights/activity` | Read-only, per user, no new table and no model call. Stage counts come from `workspace_views.list_cards()` (the board's own list, so they always match). Interviews: cards in Interview, or whose next action mentions an interview, due from today to 7 days ahead (rejected cards never count). Next actions due: due by the end of today. Activity, newest first: card moves (`ApplicationEvent`; `can_undo` only on a card's latest move that is still in force), open Gmail reviews (with `company`: the message's employer, else the sender's display name when it is the employer's, else its domain, so the line reads "<Company>: an email needs your decision"), applications waiting at a review, background runs that failed or were interrupted in the last 14 days (latest run per kind and subject; chat and help runs excluded), upcoming next actions. Saved searches: for each pinned search, the results first seen in its last run (from 10 minutes before it) that are not on the board yet |
| Global search | `app/services/search.py`, `GET /search?q=&limit=` | Read-only, per user, no new table and no model call. Looks through the current user's applications (title, then company, then notes), saved job listings (title, company), companies (distinct names from both, with the number of applications), chat thread titles, pinned saved searches (name or role) and CV files (file names only). Case and accents don't matter (NFKD + casefold, compared in Python, not with SQL `LIKE`); 2 to 100 characters. Ranking within a group: exact match, then starts with, then a word starts with, then anywhere; a match in a secondary field ranks after any title match. Results come grouped (Applications, Job listings, Companies, Chats, Saved searches, CV files) with a label, a secondary line and the web route to open; at most `limit` (1–20, default 5) per group. Never returns posting text, note text, email text or document contents: only the names listed above. The web app's ⌘K / Ctrl+K palette (`web/src/features/search`, Mantine Spotlight) asks it 200 ms after typing stops and adds five quick actions (Add job → `/board?add=1`, Upload CV → `/cv`, Sync Gmail → `/gmail?sync=1`, New chat → `/chat`, Find jobs → `/jobs`); `/board?q=` starts the board's text filter |
| Notifications | `app/services/notifications.py`, `GET /notifications?limit=`, `POST /notifications/seen` | Derived, per user, no model call; nothing is stored but one time stamp, `user.notifications_seen_at` (migration 70). Items, newest first, each with an id that stays the same for the same event: stage moves made by Gmail or job discovery in the last 30 days and not undone (`move-<event id>`: one move is one notification however often the mailbox is synced), open Gmail reviews (`review-<id>`), interviews from now to 48 hours ahead (a card in Interview, or whose next action mentions an interview; `interview-<card>-<due>`), background runs that failed or were interrupted in the last 14 days (`run-<id>`), pinned saved searches whose last run found new results (`search-<id>-<run time>`). An item is unread when it is newer than the marker; `unread_count` counts over all items, not only the page. `POST /notifications/seen` (optional `until`, capped at now) moves the marker forward and never back. Text sent is the job's title and company, the stage names, the move's source, the run's kind and its user-facing error message, and for a review the same as the Overview already shows (the email's subject line and the company from `review_company`): never an email body, excerpt or sender address. The header bell (`web/src/features/notifications`) polls every 60 s, names the count ("Notifications, 3 unread"), and marks the items seen when it is opened |

### Company domains (for logos)

`Job` and `JobListing` carry `company_domain` (a bare registrable domain such as
`wellenreiter.de`, or empty) and `company_domain_source` (`user`, `posting`, `greenhouse`,
`gmail`; `name-lookup` is reserved and never written by the server). The resolver in
`app/companies/domain.py` is pure (no network, no database) and takes the first answer in
this order:

1. **user**: the domain the user entered in the job details ("Edit"). It always wins and the
   app never replaces it; an empty value means "no logo" and is kept too.
2. **posting**: the host of the posting or apply link, reduced to its registrable domain with
   the public-suffix list bundled in `tld` (already in `uv.lock` through trafilatura; its
   online update is never called) — unless the host is a job platform or ATS (Greenhouse,
   Lever, Workday, Personio, SmartRecruiters, Arbeitnow, LinkedIn, StepStone, …).
3. **greenhouse**: a Greenhouse job's `absolute_url` when it points at the company's own site
   (`careers.acme.com/...?gh_jid=`), never `greenhouse.io`.
4. **gmail**: the domain of the emails linked to the card, unless it is an ATS, a job
   platform or a mail service (gmail.com, outlook.com, sendgrid.net, calendly.com, …).
5. Otherwise empty: the page shows initials. Nothing is guessed from the company name.

Two different answers at one step (two senders) count as no answer there. It runs when a card
is created, when its link or listing changes, when a Gmail message is linked to it, and when
a listing is stored or refreshed (`app/companies/service.py`); migration 3 filled in the rows
that existed before. Cards look only at their own owner's listing and emails.
`PATCH /api/v1/jobs/{id}` takes `company_domain` (`""` none, `null` back to automatic).
The domain is returned on board cards, the job, listings, Gmail evidence and interview
sessions. The browser builds the Logo.dev address (`web/src/lib/logos.ts`); the server never
fetches a logo. Privacy: [`SECURITY.md`](SECURITY.md) §2.

---

## 7. Feedback loop: from a rating to a regression case

A thumbs-down or a corrected draft is the best test case the app can get, and it is made of
one person's CV and letter. Two rules follow, and the code enforces both:

1. **What the app learns from a user stays with that user.** Learned style rules and
   confirmed facts live in the memory store under the owner's namespace; ratings carry the
   owner's id. The draft writer, the output guard and the learning services read the current
   user's entries only (`tests/test_feedback_scoping.py` acts as two users).
2. **Nothing derived from feedback enters shared prompts, shared rules or the shared
   evaluation data without an operator's review.** The only way into the shared evaluation
   data is `promote`, which a person runs from the command line. No service, graph node or
   API route calls it (a test checks the imports), and there is no path at all from feedback
   into the prompt templates.

### The flow

```mermaid
flowchart LR
    R["Rating (Feedback row)<br/>linked to a draft revision"] -->|"operator: candidate --feedback-id N --user EMAIL"| C
    C["create_candidate()<br/>scrub + identifier check"] --> P["Pending candidate<br/>RUNTIME_DIR/regression_candidates/&lt;namespace&gt;/reg-….json<br/>(runtime data, gitignored)"]
    P -->|"operator reads it: show ID"| D{Review}
    D -->|"promote ID --reviewer NAME --flag …<br/>(identifier check again)"| S["Shared evaluation data<br/>data/fixtures/evals/regression/reg-….json"]
    D -->|"reject ID --reviewer NAME"| X["Texts emptied, decision kept"]
    S --> E["Offline evaluation replays the case"]
```

| Step | Code | What happens |
|---|---|---|
| Rate | `applications.rate_drafts` | Saves the rating with the exact draft revision (`Feedback.draft_id`). Creates no candidate. |
| Make a candidate | `regression_cases.create_candidate(feedback_id)` | Runs as the rating's owner (another user's rating answers "not found"). Only a failure qualifies: a thumbs-down, or a draft the user corrected afterwards. Reads the rated revision, the correction if there is one, the claims with the user's decisions and the draft's provenance; scrubs every text; refuses to write if an identifier is still found. Repeating it returns the same candidate. |
| Review | `python -m evals.regression list / show ID` | The operator reads the scrubbed case. |
| Promote | `regression_cases.promote(id, reviewer=…, flagged_sentences=…)` | Requires a reviewer. Checks every text field again (shapes, plus salted hashes of what was scrubbed, so a name that comes back in a note is caught). Labels (`flagged_sentences`) must be sentences of the scrubbed draft. Writes the case, never over an existing file, and only the case: no source key, no hashes. |
| Reject | `regression_cases.reject(id, reviewer)` | Empties the candidate's texts and keeps the decision, so the same rating is not offered again. |
| Delete all my data | `my_data.DELETE_HOOKS` | Removes the user's candidates from the runtime folder. A promoted case stays: it is anonymised and no longer linked to anyone. |

### What is removed and what is kept

| Removed (replaced by a placeholder) | How it is found |
|---|---|
| E-mail addresses → `<EMAIL>` | Shape |
| Phone numbers → `<PHONE>` | Shape: international (`+49 …`, `0049 …`), German national (`030 1234567`, `0151/12345678`, `(030) 123 45 67`), North American; the profile's own number in any spelling |
| Links, bare domains, social handles → `<URL>` | Shape (`https://…`, `www.…`, `linkedin.com/in/…`, `name.de`, `@handle`) |
| People → `<PERSON_n>` | Known names only: the profile name, the letter's sender and recipient. The whole name, and each part of it as a whole word ("Novak", not "Novakova") |
| Employers → `<EMPLOYER_n>` | Known names (the job's company, the letter's recipient company), and any name with a legal form (GmbH, AG, SE, Inc, Ltd, LLC, Corp, B.V. …) found in the draft, the claims, their evidence or the posting; such a name is then also removed where it appears without the form |
| Places → `<PLACE_n>` | Known only: the profile's city and locations, the job's location |

The same entity gets the same placeholder in every field of a case. **Kept**, because a
failure depends on them: numbers, years, ranges and amounts ("400 classmates", "2019-2023"),
tools and skills ("LangChain", "Node.js"), sentence boundaries, the claim ids with the
user's decisions, the model and prompt versions that wrote the draft. **Never in a case
file**: user id, job id, draft or revision id, thread id, the letter's header fields, and any
date finer than the month.

### Limits

- Scrubbing is pattern- and list-based. It is a filter, not a guarantee, which is why a person
  reads every case before promoting it.
- The scrubber never guesses that a capitalised word is a name (that would remove "Python"
  and "LangChain"). An employer that nobody listed and that is written without a legal form
  stays in the text; so does a person the profile and the letter headers don't name, and an
  e-mail address written out in words.
- It errs towards removing too much: a tool that is named like a domain ("socket.io"), a
  capitalised verb in front of a company name at the start of a sentence, or a number written
  like a phone number is replaced as well.
- The promoted case keeps the reviewer's name (`review.reviewer`) on purpose.
