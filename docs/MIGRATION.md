# Migration: Streamlit → Next.js + FastAPI

The Streamlit app (`app/main.py`, `app/ui/`) was the behavioural reference for the web app.
This page maps each Streamlit workflow to its web page, its API operations and the test that
verifies it.

**The Streamlit app was removed on 2026-12-03** (the code is in git history before that
date). Before removing it, every Streamlit page was checked control by control against the
web app. That check found five gaps that mattered; they were built into the web app first
(section 4). The smaller differences that remain are listed in section 3.

Paths below are relative to `/api/v1` for the API and to the web origin for pages.
The redesign of December 2026 renamed pages but kept every URL: Board → **Applications**
(`/board`), Jobs → **Find jobs** (`/jobs`), ATS CV review → **CV Studio** (`/cv`), Gmail
tracking → **Inbox** (`/gmail`), Copilot chat → **Copilot Chat** (`/chat`), What I know about
you → **Memory** (`/memory`).
"API test" means a pytest in `tests/` driving the real FastAPI app with scripted models;
"browser" means a Playwright journey in `web/e2e/` against the real API in offline mode.

## 1. Workflow map

| Streamlit workflow | Web page | API operations | Verified by |
|---|---|---|---|
| Startup routing (no profile → onboarding) | `/` → `/overview` (or `/login`); while setup is incomplete the Overview shows "Get started in three steps" and the board the setup checklist that links to `/welcome` | `GET /profile/onboarding`, `GET /settings/status` | API: `test_api_profile::test_onboarding_status_follows_what_is_saved`; browser: `core.spec.ts` |
| API-key banner | banner above every app page while the key is missing or rejected (never in offline mode); details on **Settings** | `GET /settings/ai-key` | API: `test_api_settings::test_the_ai_key_check_is_cached`; web: `AiKeyBanner.test.tsx`; browser: `core.spec.ts` (no banner offline) |
| Tone selector (sidebar) | **Memory → Preferences** (and the preferences step of `/welcome`) | `PUT /profile/preferences` | API: `test_api_profile::test_preferences_save_tone_and_reset` |
| Usage badge | **Memory → Usage** | `GET /insights/usage` | API: `test_api_insights::test_usage_summary_counts_only_the_users_own_actions` |
| Copilot tool toggles (sidebar) | **Settings**, **Chat** | `GET/PUT /settings/tools` | API: `test_api_chat::test_tool_switches_are_saved_per_user_and_used_for_the_turn` |
| Onboarding: profile, demo persona, preferences | `/welcome` | `GET/PUT /profile`, `PUT /profile/preferences`, `GET/POST /profile/demo` | API: `test_api_profile`; browser: `core.spec.ts` |
| Onboarding: upload, demo documents, knowledge-base summary | `/welcome`, **Memory** | `POST /documents` (multipart, a run), `POST /documents/demo`, `GET /documents`, `GET /documents/index` | API: `test_api_documents` (12) |
| Board setup gate | `/board` | `GET /profile/onboarding`; `POST /jobs/{id}/workflow/start` answers 409 `setup_incomplete` | API: `test_api_workflow` |
| Add job (text, link, sample) | `/board` → Add application | `POST /jobs` (optional starting `stage`; Applied, Interview, Offer need `applied_at`), `GET /jobs/samples`, `POST /jobs/{id}/workflow/start` | API: `test_api_jobs::test_create_*`, `test_api_workflow::test_a_typed_link_is_downloaded_once…`; browser: `core.spec.ts`, `workspace.spec.ts` |
| Board, move card | `/board` | `GET /jobs/board`, `POST /jobs/{id}/move`, `GET /jobs/{id}/history`, `POST /jobs/{id}/history/{event}/undo` | API: `test_api_jobs::test_move_history_and_undo`, `test_cards_move_only_through_the_board_service`; browser: `core.spec.ts` |
| Rename, notes, next action, delete | `/board` → job details | `PATCH/DELETE /jobs/{id}` | API: `test_api_jobs::test_edit_names_notes_and_next_action`, `test_delete_removes_the_job` |
| Fit analysis, failure, retry | `/board/[jobId]` | `GET /jobs/{id}/workflow`, `POST …/workflow/retry`, `GET /runs/{id}` | API: `test_api_workflow::test_an_outage_names_the_failed_step…`, `test_a_run_cut_off_by_a_restart…`; browser: `workspace.spec.ts` |
| Fit review (continue, add context, stop) | `/board/[jobId]` | `POST …/workflow/fit-review` | API: `test_api_workflow::test_fit_review_stop_and_add_context`; browser: `workspace.spec.ts` |
| Claim check | `/board/[jobId]` | `POST …/workflow/claim-review` | API: `test_api_journey`, `test_api_workflow::test_decisions_are_validated_before_any_run_starts`; browser: `workspace.spec.ts` |
| Draft review: accept, edit, regenerate a section | `/board/[jobId]` | `POST …/workflow/draft-review`, `POST /jobs/{id}/drafts` | API: `test_api_workflow::test_accepting_with_edits…`, `test_regenerating_a_section…`; browser: `workspace.spec.ts` |
| Save changes → learned style rule, undo | `/board/[jobId]`, **Memory** | `POST /jobs/{id}/drafts`, `POST /insights/style-rules/{key}/undo` | API: `test_api_workflow::test_an_edit_teaches_a_style_rule_that_can_be_undone` |
| Preview, export PDF/Word, copy | `/board/[jobId]` | `POST /jobs/{id}/drafts/preview`, `GET …/drafts/{rev}/export?format=pdf\|docx&final=`, `GET …/drafts/{rev}/text`, `POST …/drafts/{rev}/approve` | API: `test_api_workflow::test_revisions_are_immutable_and_readable`, `test_editing_after_approval…` |
| Ratings 👍/👎 | `/board/[jobId]` | `POST …/drafts/{rev}/ratings` | API: `test_api_workflow::test_ratings_are_bound_to_the_revision…` |
| Company research | `/board/[jobId]` | `POST …/company/research` (a run) | API: `test_api_workflow::test_company_research_*` |
| Salary estimate | `/board/[jobId]` | `POST …/salary/estimate` (a run) | API: `test_api_workflow::test_salary_estimate_is_a_run…` |
| Mock interview | `/board/[jobId]/interview` | `/jobs/{id}/interview` (+ `start`, `answer`, `end`, `retry`, `rating`, `sessions`) | API: `test_api_interview` (5); browser: `interview.spec.ts` |
| Copilot chat: threads, send, approval, retry, "I don't know your profile yet" notice; salary and company cards, follow-ups, copy and 👍/👎 per answer | `/chat?thread=<id>` | `/chat/threads`, `/chat/threads/{id}/messages`, `…/approval`, `…/retry`, `…/messages/{message_id}/feedback` (POST, DELETE), `GET /chat/config`, `GET /profile/onboarding` | API: `test_api_chat` (13), `test_api_chat_feedback`; web: `ChatView.test.tsx`, `answers.test.tsx`, `SafeMarkdown.test.tsx`; browser: `chat.spec.ts`, `core.spec.ts` |
| Memory: profile, preferences, facts, style rules, documents | `/memory` | `GET /insights/memory`, `/profile`, `PATCH/DELETE /insights/facts/{key}`, `/insights/style-rules`, `DELETE /documents/{id}` | API: `test_api_insights` (6), `test_api_documents`; browser: `core.spec.ts` |
| Delete all my data | `/memory` | `POST /insights/delete-all` (requires a typed confirmation, checked on the server) | API: `test_api_insights::test_delete_all_needs_the_confirmation_word_and_spares_other_users` |
| Help bot | `/help` | `GET /help`, `POST /help/ask` (a run) | API: `test_api_settings::test_help_bot_answers_from_the_guide_as_a_run` |
| Overview: stage counts, interviews in the next 7 days, open Gmail reviews, next actions due, saved-search new results, recent changes with Undo | `/overview` | `GET /insights/overview`, `GET /insights/activity?limit=`, `POST /jobs/{id}/history/{event}/undo` | API: `test_api_overview` (6: numbers match `GET /jobs/board`, two users); web: `OverviewView.test.tsx`, `model.test.ts`; browser: `auth.spec.ts`, `core.spec.ts` |
| Interview prep list | `/interview` | `GET /jobs/board`, `GET /interview/sessions` | web: `InterviewPrepView.test.tsx` |
| Help tutorials (practice mode, no writes) | `/help` | none (in-memory data; progress in `localStorage`) | web: `HelpView.test.tsx`, `tutorials.test.ts`; browser: `help.spec.ts` (zero non-GET requests) |
| Developer settings | removed (section 3) | `GET /settings/model` (read only) | `test_api_settings::test_an_old_developer_override_file_is_ignored_and_reported` |

New in the web app (no Streamlit equivalent): **Find jobs** (`/jobs`, `/jobs/sources`;
`discovery.spec.ts`), **CV Studio** (`/cv`, `/cv/[documentId]`; `ats.spec.ts`), **Inbox**
(`/gmail`; `gmail.spec.ts`), **Overview** (`/overview`; `OverviewView.test.tsx`, `test_api_overview`), accounts (`auth.spec.ts`), and in the header of every page (P7)
**global search** (⌘K / Ctrl+K; `GET /search`) and the **notification bell**
(`GET /notifications`, `POST /notifications/seen`; API: `test_api_search` (7),
`test_api_notifications` (5); browser: `search-notifications.spec.ts`).

Cross-cutting checks: `test_api_security` (every endpoint needs a session, every change needs
the CSRF header, typed responses), a two-user test in every router test file (another user's
ids answer 404), `test_api_workflow::test_a_discovered_listing_link_is_never_downloaded`, and
`shell.spec.ts` (CSP nonce, security headers, no backend address in the browser bundle,
keyboard navigation, narrow screens).

## 2. Session state that moved to the server

Streamlit kept a lot in `st.session_state`, which a refresh lost. In the web app:

| Was in session state | Now |
|---|---|
| `?job`, `?chat` | in the URL (`/board/[jobId]`, `/chat?thread=`); chat threads are listed by the server |
| Onboarding step | derived from what the server has saved |
| Claim ticks and edited wording | sent with the claim decision; the server keeps the decision |
| Unsaved draft edits | autosaved in the browser per revision, saved as a new immutable revision on "Save" |
| Ratings | stored per revision and read back |
| Learned rules for the undo box | in the workflow snapshot (`learned_rules`) |
| Tool toggles | per user on the server |
| Developer unlock | not needed: there is no developer page |

## 3. Deliberately not migrated, and small differences

- **Developer settings** (model, temperature and max-token overrides, prompt viewer, raw
  graph state). They changed process-wide settings for every user, which is wrong for a
  multi-user server. The model is set in `.env`; prompts are in `app/prompts/templates/`;
  `GET /settings/model` shows the configuration read-only. The overrides file the page wrote
  (`dev_settings.json` in the data folder) is ignored; the API logs a warning at startup
  while it exists.
- **Token streaming in the chat.** A chat turn is a run with progress; the answer appears when
  the turn is finished.
- **Editing the posting text after adding a job.**
- **Small differences found in the removal check** (cosmetic, or one more click; not built):
  - Fit review: no "must-have only" filter (All / Gaps only) and no "Must-have met X / Y"
    line; the review says how many must-haves are not fully met.
  - Claim check: no "N claims · X backed" summary line, and unconfirmed claims are not grouped
    first; each claim carries its own "No evidence found" badge.
  - Board cards: one "Needs your review" badge instead of the stage (fit / claims / drafts),
    no "not a fit" badge, and the salary shows the typical figure, not the range.
  - Letter editor: no note that the sender's name and contact block come from the profile.
  - No job switcher on the job page (back to the board instead), no one-time "Setup
    complete!" message, and the demo persona is offered on `/welcome`, not on the board.
  - Tone has no quick switch outside Memory → Preferences; `PUT /profile/preferences/tone`
    exists but the web app doesn't call it.
  - Usage and cost: on Memory → Usage only (not on every page), by period rather than per
    browser session; the budget warning shows for a chosen period, not the all-time view.
  - Settings shows whether tracing is on, not the LangSmith project name.

## 4. Gaps closed before the removal

| Streamlit behaviour | Web app now | Verified by |
|---|---|---|
| Salary "not enough data": how many usable figures, whether the posting's salary was missing or unreadable, the Entgeltatlas link, ask the recruiter, sources, date and disclaimer | the same in the job's Salary panel; the full estimate also shows the data-point count, role and place per source, a "Same role and place" mark, the search queries and the method | web: `SalaryPanel.test.tsx` |
| Key missing or rejected → a banner on every page | `AiKeyBanner` above every app page, linking to Settings; never in offline mode | web: `AiKeyBanner.test.tsx`; browser: `core.spec.ts` |
| Chat before setup → "I don't know your profile yet" with Get started | a setup notice in the chat linking to the next `/welcome` step; the chat stays usable | web: `ChatView.test.tsx`; browser: `core.spec.ts`, `chat.spec.ts` |
| A newly learned style rule → a notice and **Undo** next to the draft | each learned rule in the draft panel has Undo (also on Memory); a notification when a new rule is learned | web: `DraftPanel.test.tsx` |
| Letter preview beside the editor, updating while typing | live preview (updates 700 ms after typing stops, stale answers dropped), beside the editor on wide screens, stacked on narrow ones; manual refresh kept | web: `DraftPanel.test.tsx`; browser: `workspace.spec.ts` |
