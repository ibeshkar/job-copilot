# Job Application Copilot

A web app that helps a job seeker find roles, judge honestly whether they fit, prove it with
evidence from their own documents, tailor a CV and an application without inventing
experience, and see what happened after applying.

*Turing College · AI Engineering project. Next.js web app + FastAPI + LangGraph. It replaced
an earlier Streamlit app, which has been removed (section 11).*

![The fit card: a score from 0 to 100 and every requirement with the evidence from your own documents](docs/assets/fit-review.png)

---

## 1. What it is for

Tailoring one application takes 30–60 minutes, so people send generic ones. They can't easily
judge whether they fit a role, they're tempted to overstate their experience, and they lose
track of where they applied. Generic AI writers make it worse: they **invent experience**.

This app follows one journey: **discover → check fit → tailor → apply → track**. Every
statement it writes about you must point to your own documents or to a fact you approved, and
it stops for your review at each step that matters.

**For:** bootcamp graduates and career changers, junior and mid-level tech professionals, and
international applicants in the EU (visa, language and location requirements are checked).

## 2. Workflows

| Workflow | Where in the web app | What happens |
|---|---|---|
| First run | **Welcome** | Profile, work authorisation, languages, preferences; upload a CV (PDF, DOCX, TXT, MD) or use the synthetic demo persona |
| Overview | **Overview** (the start page) | What needs your attention (reviews, sync problems, Inbox changes to check), upcoming interviews, next actions, recent changes with Undo, saved searches |
| Add a job | **Applications → Add application** | Paste the posting text, or a link (downloaded only when you start the analysis, through the URL guard) |
| Fit review | **Applications → job** | Each requirement with its status (met / partial / missing), the quoted evidence from your documents, gaps and red flags (language, visa, seniority, location, deal-breakers). The score is computed in Python. Add context or stop |
| Claim check | job workspace | Every claim about you with its evidence; unsupported claims start unticked; you keep, edit or drop each one |
| Drafts | job workspace | Tailored CV bullets and cover letter from approved claims only. A fact check marks each sentence supported or not; edits are saved as new revisions; approval is bound to the revision you reviewed. Export PDF or Word |
| Applications | **Applications** (board or list) | Saved → Applied → Interview → Offer, with a collapsible Closed column for rejections; move cards by drag or the keyboard menu, history and undo of the last move |
| Job discovery | **Find jobs** | Search Arbeitnow (live) and public Greenhouse boards (company-scoped); filters for role, location, remote/hybrid, seniority, language, date; duplicates merged; save to the board. Adzuna with the server's free key, and the Bundesagentur's Jobsuche if you switch it on. LinkedIn, Stepstone, XING and Indeed via their job-alert emails (**Find jobs → Job sources**). Saved searches can be checked daily and mark new jobs. The selected listing shows a quick skills check against your CV, with a button for the full fit analysis |
| ATS CV review | **CV Studio** | Text in reading order, detected sections, concrete problems with the excerpt and a fix, side-by-side edits grounded in your facts, export a single-column DOCX and text-based PDF that are re-extracted and checked |
| Gmail tracking | **Inbox** | Read-only Google sign-in; preview historical matches before importing; incremental sync; each change is an event card (sender, subject, what was detected, the stage change) with Undo and Open in Gmail, never the email's text; a review queue for uncertain matches |
| Copilot chat | **Copilot Chat** | Questions about your applications and experience; tools for postings, your documents, company research, job search, salary and the tracker. Changes to the tracker and downloads of links ask first |
| Interview practice | **Interview prep**, or job → **Interview** | Five questions (behavioural, technical, one about a gap), STAR feedback and a better example answer from your own evidence |
| Memory and data | **Memory**, **Settings** | Your facts, learned style rules (undo), usage and cost, tool switches; delete all your data |
| Search and notifications | header: **search** (⌘K on a Mac, Ctrl K elsewhere) and the **bell** | Search your applications, companies, saved searches and help, or jump to a page or quick action; the bell lists what changed since you last looked (Inbox changes, finished runs, interviews coming up) |

## 3. Try it offline (no keys, nothing leaves the machine)

The offline mode replaces the model, embeddings, web search, job boards and mailbox with
deterministic local stand-ins and synthetic data. Results are labelled as fixture data in the
app. Use it for the demo, the tests and CI. Details: [`docs/OFFLINE.md`](docs/OFFLINE.md).

**With Docker** (the reference deployment, section 9):

```bash
docker compose -f compose.yaml -f compose.offline.yaml up -d --build
# ports 80/443 taken? HTTP_PORT=8080 HTTPS_PORT=8443 docker compose -f compose.yaml -f compose.offline.yaml up -d --build
```

Open `https://localhost` (or `https://localhost:8443`), accept the local certificate once,
register. Remove the demo and its data: `docker compose -f compose.yaml -f compose.offline.yaml down -v`.

**Without Docker** (two terminals, Python ≥ 3.11 with [uv](https://docs.astral.sh/uv/), Node 24):

```bash
# terminal 1: the API, offline, with a throwaway data directory
uv sync --locked
RUNTIME_DIR="$(mktemp -d)" JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false COOKIE_SECURE=false \
  ALLOW_REGISTRATION=true uv run uvicorn app.api.main:app --port 8010

# terminal 2: the web app
cd web && npm ci && npm run build
API_ORIGIN=http://127.0.0.1:8010 npm run start      # http://localhost:3000
```

**A demo journey** (all synthetic):

1. Register, then on **Welcome** choose the demo persona.
2. **Applications → Add application → sample job**, start the analysis, read the fit review, continue.
3. **Claim check**: untick a claim, edit another, continue. Edit a draft sentence, reload the
   page (the edit is still there), approve, export.
4. **Find jobs**: run the example search ("Senior Android Engineer, Berlin or remote in Germany,
   Kotlin or Jetpack Compose"), save a role to the board.
5. **CV Studio**: upload a CV, read the findings, apply a fix, export and see the re-check.
6. **Inbox**: the offline mailbox shows the preview, import, an interview invitation that
   moves a card, and an ambiguous reply in the review queue.
7. **Overview**: the Inbox change and the moved card are there, with Undo; the bell counts
   what is new. Press ⌘K (Ctrl K) and type a company name.

## 4. Real setup

```bash
cp .env.example .env && chmod 600 .env     # then set OPENROUTER_API_KEY at least
```

| Setting | Needed for | Default |
|---|---|---|
| `OPENROUTER_API_KEY` | every AI feature (models and embeddings go through OpenRouter) | – the app starts and shows what is missing |
| `DEFAULT_MODEL` | the model the app uses | `openai/gpt-4o-mini` |
| `TAVILY_API_KEY` | company research, salary estimates | optional |
| `TOKEN_ENCRYPTION_KEY`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Gmail tracking ([`docs/GMAIL_SETUP.md`](docs/GMAIL_SETUP.md)) | off |
| `WORKFLOW_BUDGETS`, `LLM_CALL_DEADLINE_SECONDS`, `SESSION_TOKEN_BUDGET` | cost and time limits per workflow | in `app/config.py` |
| `ALLOW_REGISTRATION` | open sign-up after the first account | `false` |
| `COOKIE_SECURE` | session cookie over HTTPS only | `true` |
| `LANGSMITH_*` | tracing (sends prompts with CV data; read [`docs/SECURITY.md`](docs/SECURITY.md) §2) | off |
| `NEXT_PUBLIC_LOGO_DEV_KEY` | company logos (below) | off: initials |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Adzuna as a job source (below) | off: "Not configured" |
| `ADZUNA_MONTHLY_CALLS`, `ADZUNA_COUNTRY` | Adzuna's monthly call budget for the whole server, and its country | `900`, `de` |
| `DISCOVERY_SCHEDULER_ENABLED`, `DISCOVERY_MAX_DAILY_SEARCHES` | daily saved searches | `true`, `5` per user |

Every setting is explained in [`.env.example`](.env.example). Secrets are read by the API
only; the browser never sees them.

### Adzuna (optional)

Adzuna searches many job boards at once. Its API needs a free key, which the person running
the server registers; users never enter it.

1. Register at [developer.adzuna.com](https://developer.adzuna.com/) and open the dashboard's
   API access details.
2. Set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in `.env` and restart the API. **Find jobs → Job
   sources** then shows "Key configured" and the calls used this month.
3. The free plan is meant for evaluation and has a monthly limit: keep
   `ADZUNA_MONTHLY_CALLS` (default 900) at or below what your Adzuna account shows. Every page
   of results is one call, for all users together; at the limit Adzuna is skipped until the
   1st of next month.

What is sent to Adzuna: the search's role, keywords and place, and the key. Details and the
Bundesagentur's status (off by default; its terms of use are quoted on the sources page) are
in [`docs/DISCOVERY.md`](docs/DISCOVERY.md) §13.

### Company logos (optional)

Cards, job details, Find jobs, the Inbox and interview practice show the employer's logo,
loaded by the **browser** straight from Logo.dev; without a key they show initials.

1. Sign up at [logo.dev](https://www.logo.dev) and copy the **publishable** key (`pk_…`) from
   the dashboard. Never use the secret key (`sk_…`): the publishable key is visible in every
   logo address, which is how it is meant to be used.
2. In the Logo.dev dashboard, restrict the key to your site's domain (and `localhost` for
   development), so nobody can use it from another site.
3. Set `NEXT_PUBLIC_LOGO_DEV_KEY=pk_…` in `.env` (Docker Compose passes it to the web app) or
   in `web/.env.local` for `npm run dev`. The web server reads it per request; restart it.
4. Attribution: none is needed for a personal or class project. A commercial deployment on
   Logo.dev's free plan must show a visible "Logos provided by Logo.dev" link.

The browser sends Logo.dev your IP address and the employer's domain (nothing else: the
referrer is cut to the site's origin). Logos are never loaded in offline mode, and every user
can switch them off under **Settings → Appearance**. Which domain a card uses is shown in the
job details, with **Edit** to correct it ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
"Company domains").

Run it the same way as the offline mode without `JOBCOPILOT_OFFLINE=true` (and with your own
`RUNTIME_DIR`, default `data/runtime/`). For a server, use Docker Compose (section 9).
Accounts: the first registration claims the installation; then
`uv run python -m app.cli create-user EMAIL`.

## 5. Development: tests and evaluations

Nothing below needs a key or costs money.

```bash
uv sync --locked                                   # exactly what uv.lock says
uv run ruff format --check . && uv run ruff check .
uv run python -m app.prompts.check                 # prompts match app/prompts/prompts.lock.json
uv run pytest                                      # backend tests, scripted models, no network
uv run python -m evals.retrieval.run --embeddings offline        # retrieval: hybrid vs baseline
JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run       # workflow eval set, offline
uv run python -m evals.judge_calibration                         # judge vs human labels

cd web
npm ci
npm run format:check && npm run lint && npm run typecheck
npm run test                                       # unit and component tests (Vitest)
npm run build && npx playwright install chromium && npm run e2e   # browser journeys, offline API
```

`npm run e2e` starts its own offline API on port 8010 and the web app on 3010 with a fresh
data directory; `web/README.md` lists the options, including a run against the Docker demo.

`uv run pytest` never reads your `.env`: it runs the same with or without real keys, as in CI.
Only `uv run pytest -m live` uses it.

**Paid, opt-in only:** `uv run pytest -m live` and `uv run python evals/run_evals.py` call the
real model (a few cents). In GitHub Actions the same evaluation is the manual workflow
"Live evaluations (paid, manual)", which asks you to type "I accept the cost".

CI (`.github/workflows/ci.yml`) runs on every push and pull request: format, lint, prompt
lock, tests, both offline evaluations, the web gates, the API-schema check (the committed
`web/openapi.json` must equal what the API serves), the browser journeys against the offline
stack, and both container builds.

## 6. Architecture

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| P[Caddy]
    P --> W[Next.js<br/>pages + /api proxy]
    W -->|same origin /api/v1| A[FastAPI]
    A --> S[Services]
    S --> G1[Application workflow<br/>LangGraph, 3 reviews]
    S --> G2[Copilot chat<br/>ReAct + tools]
    S --> G3[Mock interview]
    S --> D[Discovery · ATS · Gmail]
    G1 & G2 & G3 --> CP[(Checkpointer<br/>SQLite)]
    S --> DB[(app.db)]
    S --> KB[(Chroma + BM25<br/>your documents)]
    S --> M[(Store: profile,<br/>facts, style)]
```

- **Web** (`web/`): Next.js 16, React 19, TypeScript, Mantine. A typed client generated from
  the API's OpenAPI schema. The browser only talks to the web origin; the web server forwards
  `/api/*` to the API.
- **API** (`app/api/`): FastAPI under `/api/v1`. Session cookie (HttpOnly), CSRF header on
  changes, one error shape `{"error": {code, message, fields?, retryable}}`. Long or paid
  steps are **runs**: `202` + a run id, progress via `GET /runs/{id}`, an `Idempotency-Key`
  makes a retry return the same run instead of paying twice.
- **Identity**: every row belongs to a user; ids from other users answer 404.
- **Workflows** (`app/agent/`): the application workflow is a fixed LangGraph graph that
  pauses at fit review, claim check and draft review (`interrupt()`); its state is checkpointed
  after every step, so a reload or an API restart continues from the last saved step.
- **Retrieval** (`app/rag/`): hybrid search, BM25 for exact skills, certificates and titles
  plus embeddings for equivalent wording, fused by reciprocal rank; every hit keeps its source
  id ([`docs/RETRIEVAL.md`](docs/RETRIEVAL.md)).
- **Runtime judge** (`app/agent/judge.py`): deterministic checks first (numbers, dates, names,
  seniority against approved claims); a schema-validated model judge only for sentences those
  checks cannot settle, capped per workflow. No verdict → the draft is marked "needs review".
- **Prompts** (`app/prompts/`): templates with content-derived versions and a lock file;
  outside text is wrapped and entity-encoded ([`docs/PROMPTS.md`](docs/PROMPTS.md)).
- **Budgets** (`app/agent/budget.py`): model calls, tokens, judge calls and estimated cost per
  workflow, with a clear stopping point when a limit is reached.

More: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/PERSISTENCE.md`](docs/PERSISTENCE.md),
[`docs/RELIABILITY.md`](docs/RELIABILITY.md), [`docs/DECISIONS.md`](docs/DECISIONS.md).

## 7. Security and privacy

- **Outside text is data.** Postings, web results, emails and tool output are wrapped in fixed
  tags and entity-encoded; the score is Python; write actions need your approval, bound to the
  exact call.
- **URLs.** The server downloads only a link you typed into the job form or approved in the
  chat; links inside postings, emails or search results are never fetched. Public addresses
  only, redirects re-checked, timeout and size cap.
- **Gmail.** Read-only scope; tokens encrypted at rest; only matched application emails are
  read, attachments never; email content is parsed locally and never sent to a model;
  disconnect revokes the token, and imported data can be deleted.
- **Accounts.** Per-user data, HttpOnly session cookie, CSRF header, rate-limited sign-in.
- **Logs and traces.** No CV text, prompts with candidate data, email bodies or tokens in logs.
  Tracing is off by default.
- **Where data goes.** Text needed for an AI step goes to OpenRouter (and the model provider);
  company names to Tavily if configured; nothing else leaves the server. With a Logo.dev key,
  your browser asks Logo.dev for employer logos (your IP address and the employer's domain;
  off in offline mode and switchable in Settings). **Delete all my data** removes everything
  of your account.

Details and known gaps: [`docs/SECURITY.md`](docs/SECURITY.md).

## 8. Evaluation results

Every number names the configuration and the file that produced it
([`docs/EVALUATION.md`](docs/EVALUATION.md)).

**Offline, current code** (deterministic, free, run in CI; they test the app's logic and
guards, not model quality):

| Evaluation | Dataset | Result | Artifact |
|---|---|---|---|
| Retrieval, hybrid vs semantic-only baseline (hashed-word stand-in embeddings) | 81 queries, 36 chunks, 8 synthetic documents | recall@5 0.62 vs 0.61, MRR 0.59 vs 0.58; exact skill names 1.00 / 1.00 vs 1.00 / 0.94 | `evals/results/2026-12-02_1345_…_retrieval-offline_mocked.json` |
| Workflow eval set: the real graph, services, judge and approval checks with a scripted model | 19 labelled cases: success, unsupported claims, missing evidence, irrelevant retrieval, invalid output, judge unavailable, budget and judge caps, interrupted approval, provider outage / rate limit / deadline, degraded search | 19 / 19 pass; claim support precision and recall 1.0 (44 claims); 1 / 1 unsupported sentence flagged, 0 false alarms; 0 invalid answers accepted (6 invalid scripted on purpose); approval enforced 12 / 12; 178 model calls, $0 | `evals/results/2026-12-03_1054_…_workflow-offline_mocked.json` |
| Runtime judge, rule-based part vs the engineer's own labels | 66 labelled statements (52 dev, 14 held out) | settles 47, agrees on 39 (0.83, κ 0.73); held out 9 / 10 (0.90, κ 0.83); never calls an unbacked statement supported; 19 left to the model judge, which is **not calibrated** | `evals/results/2026-12-02_1404_…_judge-calibration_deterministic.json` |

The workflow set ran on prompt release `2026-12-03.1`. The retrieval and judge-calibration
artifacts are from release `2026-12-01.2`; `2026-12-03.1` changed only the copilot's system
prompt (where to switch a tool on), which neither of them uses.

One finding from the workflow set changed the product: when the relevance grader wrongly
accepted unrelated chunks, a fit scored 100. Now a "met" requirement whose evidence shares no
word with it counts as "partial" (`app/agent/nodes/fit.py`); that case scores 50
([`docs/EVALUATION.md`](docs/EVALUATION.md) §11).

**Live, older prompts** (2026-10-29, prompt release `2026-10-29.9`, app `openai/gpt-4o-mini`,
judge `openai/gpt-4.1-mini`, via OpenRouter):

| Metric | Result | Target |
|---|---|---|
| Requirements extraction precision / recall (10 labelled postings) | 1.00 / 1.00 | ≥ 0.8 each |
| Cover-letter faithfulness (DeepEval, 5 cases) | mean 0.89; 3 of 5 ≥ 0.9 | ≥ 0.9 per letter |
| Tailoring, no generic filler (G-Eval) | 0.84 | ≥ 0.6 |
| Removed claims that leaked into a letter | 0 / 5 | 0 |
| Chat answer relevancy (5 questions) | 0.86 | ≥ 0.7 |
| Fit-score standard deviation over 3 runs | ≤ 6.5 points | ≤ 5 |

The extraction row comes from `evals/results/2026-10-29_1238_prompt-2026-10-29.9_extraction.json`
(raw output kept). The other rows were transcribed from that day's report; their raw output
was not kept (`…_1218_…_transcribed.json`). **The prompts shipped now (release
`2026-12-03.1`) have not been measured against a real model**: run
`uv run python evals/run_evals.py` (about 6 cents) to do so.

## 9. Deployment

The reference deployment is **Docker Compose on one Linux host**: Caddy (HTTPS, automatic
certificates) → Next.js → FastAPI, with all data in one volume. Startup, migrations (automatic,
with a backup first), accounts, backup and restore scripts, upgrade and rollback:
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

Assumptions: one host, **one API process** (background runs, the checkpointer and the mailbox
scheduler live in it), SQLite on a local disk, a handful of users. Publishing to a public host
is the owner's decision and was not done.

## 10. Known limitations

- **Not measured live:** the shipped prompts, the runtime judge's model part and hybrid search
  with real embeddings (the offline numbers use a hashed-word stand-in).
- **Not verified live:** Google sign-in and a real mailbox (tested with a synthetic mailbox
  and mocked Google endpoints); real applicant-tracking systems for the ATS review (the rubric
  is built from vendor documentation and checked by re-extracting our own exports).
- **LinkedIn, Stepstone, XING** offer no search API this project may use, so they work through
  imported job-alert emails plus a link to continue on the portal.
- **Retrieval** returns weak hits when nothing relevant exists (no relevance floor is shipped,
  because one would cost paraphrase recall); "no evidence" is decided by the grounding checks
  in fit and claims, not by retrieval.
- **Scale:** one API process and SQLite; not for many users.
- Many job sites block downloads, so pasting the posting text is the reliable path.

## 11. The earlier Streamlit app

The first version of this project was a single-user Streamlit app. It served as the
behavioural reference for the migration and was removed on 2026-12-03, after a screen-by-screen
check that the web app covers it. How each Streamlit screen maps to a web page, an API
operation and a test, and the few details deliberately not carried over:
[`docs/MIGRATION.md`](docs/MIGRATION.md).

Data created with it stays usable: the first web account takes over the local data. Its
developer settings page wrote `data/runtime/dev_settings.json`, which overrode the model in
`.env`; that file is now ignored and the API logs a warning at startup until you delete it.

## 12. Cost per application

From the usage log of a demo run with `openai/gpt-4o-mini` (before the runtime-judge and
hybrid-search changes):

| Step | Tokens | Cost |
|---|---|---|
| Fit analysis | ~18,000 | ~$0.004 |
| Claim planning | ~1,400 | ~$0.0003 |
| Drafts + fact check | ~5,600 | ~$0.0013 |
| **One full application** | **~25,000** | **~$0.006** |

The app records model calls, tokens, latency, retries, judge calls and estimated cost per
workflow (**Memory → Usage**). Prices: `MODEL_PRICING` in `app/config.py`.
