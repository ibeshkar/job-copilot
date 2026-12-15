# Redesign progress

Read this first in every redesign session, together with `prompts/RULES.md` and
`REDESIGN_PLAN.md`. Update it last.

## Status

- **The redesign is complete** (14 Dec 2026): P0 to P8 are done on `redesign/ui`. P0 to P7 were
  accepted and merged into `main` by the owner, phase by phase. P8 (verification, visual
  baselines and docs) is committed on `redesign/ui` and **waiting for review**; the owner
  merges it. P8 was accepted on 14 Dec 2026.
- **P9 (daily new jobs)** was accepted on 15 Dec 2026. The **P9 follow-up** (four commits: the
  stale live test, the Bundesagentur removed, the alert backlog never New, visual baselines)
  is committed on `redesign/ui` and **waiting for review**.
- **Fixes before v1.0.0** (15 Dec 2026): the mockup fixture on a frozen clock (visual runs no
  longer depend on the hour) and a live test that only the LLM judge can pass. Two commits on
  `redesign/ui`, **waiting for review**.
- What still needs the owner: see "Needs the owner" at the end of the P8 entry.

| Phase | What it delivered | Commit(s) | Status |
| --- | --- | --- | --- |
| P0 | Baseline checks and screenshots, the mockup fixture, this file | `redesign(p0): baseline screenshots, checks and mockup fixture` | accepted |
| P1 | Tokens, Inter, theme defaults, `<Icon>`, the new shell (grouped sidebar, header, drawer), `PageHeader` v2, status components, new nav labels | `redesign(p1): tokens, Inter, theme defaults and new app shell` | accepted |
| P2 | Applications: card anatomy, stage columns, collapsible Closed, Board / List, sort, per-column Add (look approved at the gate) | `redesign(p2): Applications board, list view and card anatomy`, `redesign(p2): board height and scroll hint` | accepted |
| P3 | Company logos: domain resolver and backfill (migration 3), `CompanyLogo`, Settings switch, CSP, initials fallback | `redesign(p3): company logos with domain resolver and initials fallback` | accepted |
| P4 | Find jobs (search bar, filters, saved searches with migration 50, split view, Quick skills check) and CV Studio (tabs, PDF preview with issue regions, readability panel) | `redesign(p4a): …`, `redesign(p4b): …`, `redesign(p4): fill window, description text, fix wording` | accepted |
| P5 | Inbox (updates list, event card, interview time proposal, migrations 51 and 60) and Copilot Chat (recent chats, salary and company cards, ratings, follow-ups) | `redesign(p5a): …`, `redesign(p5b): …`, `redesign(p5): inbox and chat polish` | accepted |
| P6 | Overview, Interview prep, Help tutorials, Memory, Settings, sign-in pages | `redesign(p6): Overview, Interview prep, Help tutorials and remaining pages`, `redesign(p6): wording fixes` | accepted |
| P7 | Global search (⌘K / Ctrl+K) and the notification bell (migration 70) | `redesign(p7): global search and notifications` | accepted |
| P8 | Full checks, Docker and restart, P0 data migration, visual baselines in Docker, final review, accessibility and robustness specs, docs; the four extra items | `redesign(p8): verification, visual baselines and docs` | accepted |
| P8 follow-up | One opener for the memory store; axe on every main route, light and dark | `fix(memory): open each store file once`, `test(a11y): axe checks on main routes` | waiting for review |
| P9 | Saved searches checked daily at a local time (scheduler, lease, migrations 52 and 71), "New" since last look, Adzuna and Bundesagentur sources, Indeed alert emails, Overview tile, sixth tutorial | `feat(p9): daily new jobs from saved searches, Adzuna, Bundesagentur and Indeed alerts` | accepted |
| P9 follow-up | Live guard test fixed; Bundesagentur Jobsuche removed (migration 53); alert backlog of the first mailbox import never New (migration 54); visual baselines updated, two new screens | `test(live): …`, `fix(discovery): remove the Bundesagentur Jobsuche source`, `fix(discovery): alert emails from the first mailbox import are never New`, `test(visual): …` | waiting for review |
| Fixes before v1.0.0 | Mockup seed on a frozen clock (`--now`, page clock pinned), seeded daily run counts as today's; live test for a fake claim only the LLM judge can catch | `test(visual): seed the mockup fixture on a frozen clock`, `test(live): the LLM judge must catch a fake claim with no numbers or names` | waiting for review |

### Left as it is after P8

- **Icons:** the shell, the shared components and every redesigned page use the `<Icon>`
  helper. Some older parts of the job workspace (`web/src/features/workspace/`, chat approval
  cards, onboarding notes, `RunProgress`, `ErrorAlert`) still draw Tabler icons directly; all of
  them are hidden from screen readers, and `svg.tabler-icon { stroke-width: 1.8 }` keeps their
  stroke the same. Moving them is cosmetic and was not part of any phase.
- `web/DESIGN.md` was rewritten in P8 and describes the system as built.

## Checks

Run on 13 Dec 2026 on `main` at `f95abfd` (before any redesign change), macOS, Python 3.14.2,
Node 24.22.3, Next.js 16.4.6. All green. "Final" is the same suite on the P0 commit (new
fixture test included).

| Check | Baseline (main) | Final (P0) | P1 | P2 | P3 | P4a | P4b | P5a | P5b | P6 | P7 | P8 | P9 | P9 follow-up | v1.0 fixes | Duration (P4b) |
|---|---|---|---|---|---|---|---|---|---|---|---|---| --- | --- | --- |---|
| `uv run ruff format --check .` | 342 files formatted | 344 files formatted | 344 files formatted | 344 files formatted | 348 files formatted | 350 files formatted | 352 files formatted | 358 files formatted | 361 files formatted | 363 files formatted | 369 files formatted | 370 files formatted | 376 files formatted | 375 files formatted | 375 files formatted | < 1 s |
| `uv run ruff check .` | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | all passed | < 1 s |
| `uv run pytest` | 2,180 passed, 14 `live` deselected, 0 failed | 2,187 passed (+7 new), 14 `live` deselected, 0 failed | 2,187 passed, 14 deselected, 0 failed | 2,194 passed (+7: card fields, starting stage), 14 deselected, 0 failed | 2,258 passed (+64: domain resolver, platforms, Greenhouse, Gmail senders, user override, backfill migration, PATCH and display API, two-user isolation), 14 deselected, 0 failed | 2,270 passed (+12: saved searches save/rename/unpin/delete, restore, pinned first and never pruned, limits, two-user isolation; skills check found/not found/no documents/other user's documents/cache/zero model calls; job-type tags; migration 50 upgrade), 14 deselected, 0 failed | 2,283 passed (+13: boxes on the page for header/footer, two-column reading order, every box on its page, no match → no box, cut excerpt, repeated line once, clean samples; API: Word file has none, review stores them, original PDF inline to its owner only, Word file 404, hostile file name), 14 deselected, 0 failed in 2 of 3 runs; 1 run had 1 failure in `test_checkpointing.py` thread race (see P4b open issues) | 2,327 passed (+30: interview time EN/DE/ambiguous 22, Inbox API 7, migration 51/60 upgrade 1), 14 deselected, 0 failed | 2,336 passed (+9: chat feedback API 8 — stable ids, provenance, replace, 404s, delete, validation, two-user isolation and thread delete, salary and company cards; `chat_feedback` table on an old database 1), 14 deselected, 0 failed | 2,354 passed (+6 over the P5 follow-up: Overview numbers match the board, interviews and due actions, Undo only on the latest move, open reviews and failed runs, two-user isolation, bad limits), 14 deselected, 0 failed | 2,367 passed (+13: search 7 — every type grouped with its link, case and accents, ranking, no posting or note text, query length and limit, two users; notifications 5 — one move is one notification after two more syncs, unread follows the seen marker and it never moves back, interviews within 48 h and saved-search news, two users, bad limits; migration 70 on a populated database 1), 14 deselected, 0 failed | 2,367 passed, 14 deselected, 0 failed (the thread-race test now also counts the files opened: it failed about 1 in 20 runs before the fix in `app/agent/checkpoint.py`; a 300-run stress loop: 17 failures before, 0 after); also clean after `uv sync --locked` | 2,422 passed (+55 over P8, follow-up included: `test_discovery_daily.py` 15 — schedule, two workers, restart, missed runs, timezone, jitter, limit, one group across three sources, notifications, criteria-only requests, no model calls; `test_discovery_new_sources.py` 20 — Adzuna and Jobsuche adapters, budget, back-off, details, Bundesagentur off by default; the rest: Indeed links, senders and parser, migrations 52 and 71, the seeded daily search, the memory-store stress test, API and service additions), 14 deselected, 0 failed | 2,419 passed (−3 net over P9: 6 Bundesagentur adapter and detail tests removed with the source; the off-by-default test replaced by "the Jobsuche is never asked and old listings keep their credit"; +1 migration 53, +1 migration 54, +1 the first import's alerts are never New), 14 deselected, 0 failed | 2,420 passed (+1: the seed's frozen clock — Inbox order and times, service stamps, next daily run at any hour, real clock back), 15 deselected (+1 `live`: the judge-only fake claim), 0 failed | 65 s |
| `JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run` | 19 / 19 cases; claim precision 1.0, recall 1.0; schema-valid 163 / 169, invalid accepted 0; approvals 12 / 12; cost $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0. Retrieval eval (`--embeddings offline`, hybrid): exact_token 1.00 / 1.00, paraphrase 0.44 / 0.32, keyword_bag 0.55 / 0.78, cross_language 0.15 / 0.04, distractor 0.89 / 0.84 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | 3 s |
| `npm run lint` | passed (0 warnings) | passed (0 warnings) | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean (`src/proxy.test.ts` re-wrapped: P6 left one line too long) | passed (0 warnings); Prettier clean (after `npm ci`) | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | 6 s |
| `npm run typecheck` | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | 2 s |
| `npm test` (Vitest) | 71 files, 889 passed | 71 files, 889 passed | 73 files, 1,011 passed (+122: tokens, theme defaults, initials, nav, board stage filter) | 73 files, 1,045 passed (+34: card anatomy, sorting, list view, Closed column, per-column Add, Gmail chip, CompanyLogo, FilterMenu, SortMenu, 3 contrast pairs) | 77 files, 1,086 passed (+36: logo address and rules, CompanyLogo image/404/alt/sizes, Settings switch, domain editor, logo tile contrast, CSP) | 78 files, 1,105 passed (+19 net: search bar menus and re-search on close, all pages read, sort and source filter, URL selection and Back, filter problems, detail pane chips/full text, Apply → "Did you apply?", Tailor and fit analysis, skills panel, result card, saved searches menu, labels, SplitView, 2 contrast pairs; old SearchForm/pagination/"Review my CV" cases replaced) | 79 files, 1,134 passed (+29 net: readability panel, issue card actions and outcomes, page preview toolbar/highlights/no-box note/fallbacks, header Export CV and Upload CV, three tabs and legacy addresses, `tab=tailor` from Find jobs, indicator and page-mark contrast pairs) | 81 files, 1,162 passed (+28: Inbox helpers 11, Inbox list and update 11, Gmail page tabs and settings, `?alert=` filter, 2 contrast pairs) | 83 files, 1,177 passed (+15: safe Markdown 6, salary and company cards, follow-up templates, Copy and 👍/👎 9) | 91 files, 1,219 passed (+29: Overview model and page 11, Interview prep 4, tutorials 5, Help page 6, Memory 2, stage timeline 1; Settings sections replace the old links test) | 95 files, 1,242 passed (+21 over the P6 follow-up: search model 5, palette 5, notifications model and bell 7, board `?q=` / `?add=1` 2, Inbox `?sync=1` 2) | 97 files, 1,251 passed (+9 over P7: platform shortcut 3, media query 2, Overview order 2, tool switches that didn't load 1, bell list that arrives after opening 1) | 98 files, 1,269 passed (+18 net over P8: daily controls, limit, New chip/badges/banner, Adzuna and Bundesagentur cards, portal guides with Indeed, timezone setting, Overview tile 4, sixth tutorial, `sameCriteria`; the rate-limit test now pins its clock) | 98 files, 1,269 passed (the Bundesagentur card test replaced by one that checks the live sources have no such card) | 98 files, 1,269 passed | 14 s |
| `npm run build` | passed (17 static pages generated) | passed (17 static pages) | passed | passed | passed | passed | passed; pdf.js only in the `/cv/[documentId]` chunks, worker served from `_next/static/media` | passed | passed | passed | passed (19 static pages) | passed | passed (19 static pages) | passed (19 static pages) | passed (19 static pages) | 30 s |
| `npm run e2e` (Playwright) | 38 passed, 1 skipped | 38 passed, 1 skipped (same test); 39 tests listed, the `@design-baseline` spec excluded | 38 passed, 1 skipped (same test) | 38 passed, 1 skipped (same test) | 45 passed (+7: `logos.spec.ts` 6, `shell.spec.ts` CSP images 1), 1 skipped (same test) | 45 passed, 1 skipped (same test); `discovery.spec.ts` rewritten for the new page (4 tests) | 46 passed (+1: Word file in CV Studio from `tab=tailor`), 1 skipped (same test); `ats.spec.ts` rewritten for CV Studio | 47 passed, 1 skipped (same test); `gmail.spec.ts` rewritten for the Inbox (4 tests) | 47 passed, 1 skipped (same test); `chat.spec.ts` gains rating, follow-up and fill-window steps | 48 passed (+1: `help.spec.ts`, every tutorial, zero non-GET requests), 1 skipped (same test); sign-in now lands on `/overview` | 51 passed (+3: `search-notifications.spec.ts`), 1 skipped (same test); `shell.spec.ts` Tab order now includes search and the bell | 59 passed (+8: `accessibility.spec.ts` 4, `robustness.spec.ts` 4), 1 skipped (same test), 4.0 min; `shell.spec.ts` also checks that header controls don't overlap at 390 px. Against Docker (offline stack, HTTPS): 55 passed, 5 skipped (the same test and the 4 logo tests that need a key) | 64 passed (+5 over P8: `daily-searches.spec.ts` 1, axe 4 in the follow-up), 1 skipped (same test); `help.spec.ts` covers six tutorials; 4.9 min | 64 passed, 1 skipped (same test), 5.0 min; `daily-searches.spec.ts` checks that there is no Bundesagentur card | 64 passed, 1 skipped (same test), 4.9 min. Visual (Docker): 120 passed at a faked 07:00 and 23:30 and on the real clock | 89 s |

Failures that already exist: none. The one skipped e2e test is skipped by design
(`chat.spec.ts` "an answer stopped by the chat budget…" needs the API started with
`WORKFLOW_BUDGETS='{"chat":{"max_model_calls":4}}'` and `E2E_CHAT_BUDGET_CALLS=4`).

The plan quotes 2,186 backend tests; the collector finds 2,194 with the `live` ones, 2,180
without them.

## Phase log

### P0 · Baseline and safety net (13 Dec 2026)

**Summary.** No product code, style or behaviour changed. Added:

- `docs/design/` committed first (`docs(design): redesign plan, prompts and reference images`).
- **Mockup fixture**: `app/offline/seed_mockup.py` plus `data/fixtures/mockup/` (board cards,
  a mockup mailbox, Stepstone and XING alert emails, an Arbeitnow-shaped feed page, a two-page
  CV PDF and its builder, chat scripts). One command, offline only, idempotent:
  `uv run python -m app.offline.seed_mockup --email mockup@example.com --password-stdin`.
  Documented in `docs/OFFLINE.md` ("Mockup fixture") and `data/fixtures/mockup/README.md`.
  It loads, through the app's own services:
  - Board: 2 Saved, 3 Applied, 2 Interview (one with next action date and time), 1 Offer,
    1 Rejected, each with location and work mode.
  - Gmail: one interview invitation that moves Nordlicht Mobility Applied → Interview, two
    messages in the review queue, one LinkedIn job alert.
  - Jobs: the reference search returns 24 results from Arbeitnow, LinkedIn, Stepstone and XING.
  - CV: `Android_Engineer_CV.pdf`, 2 pages, finding "Contact details are only in the page
    header or footer"; mixed date formats.
  - Chat: 4 saved chats (salary estimate with its basis, company research with sources, board,
    a CV question).
- `tests/test_offline_seed_mockup.py` (7 tests): structure of each part, a second run creates
  no rows in any of 13 tables, refusal outside offline mode.
- **Screenshots**: `web/e2e/design-baseline.spec.ts` (tagged `@design-baseline`, excluded from
  `npm run e2e` by `grepInvert` in `playwright.config.ts`) and `scripts/design_baseline.sh`,
  which starts a fresh offline stack, loads the mockup fixture and runs the spec.

**Checks.** See the table above (Final column).

**Screenshots.** `docs/design/baseline/<route>--<width>x<height>--<light|dark>.png`: 17 routes
(login, register, root, welcome, board, board-job, board-job-interview, jobs, jobs-sources, cv,
cv-document, gmail, chat, chat-thread, memory, help, settings) plus `dev-components` (from a
`next dev` server, because the production build answers 404 there), at 1585 × 992, 1280 × 800
and 390 × 844, light and dark: 108 files. Full-page captures. Console errors and 5xx responses
seen during the run: `docs/design/baseline/_problems.txt`.

To take them again (later phases):

```sh
sh scripts/design_baseline.sh                                    # → docs/design/baseline/
DESIGN_SHOTS_DIR=../docs/design/screenshots/p1 \
DESIGN_SIZES=1585x992,1280x800,768x1024,390x844 sh scripts/design_baseline.sh
DESIGN_ROUTES=board,board-job DESIGN_SKIP_BUILD=1 sh scripts/design_baseline.sh  # a few pages
```

The baseline uses the mockup fixture, not the plain demo persona (`app.offline.seed`), because
every later phase compares against the mockup data; the two seeds would mix board counts.

**Open issues.** See "Baseline notes" and "Known differences from the mockups".

### P1 · Foundation and app shell (13 Dec 2026)

**Housekeeping first** (separate commits): screenshots out of git (`docs/design/baseline/`,
`docs/design/screenshots/` ignored, files kept on disk); prompt updates committed; e2e
screenshots now go to `web/test-results/screenshots/` (baseline note 10 fixed); avatar initials
use letters only, Unicode-aware (baseline note 1 fixed: "Alex Novak (demo)" → "AN").

**Summary.**

- **Tokens** (`web/src/theme/tokens.ts`, still the only file with colour values): the mockup
  palette for light; a derived navy/slate dark scheme; stage tokens (Saved, Applied, Interview,
  Offer, Closed: dot, chip background, chip text); Mantine tuples `brand` (was `pine`), `slate`
  (was `stone`), `navy`; shadows and overlay colour per scheme. `tokens.test.ts` checks every
  text/background pair and the 3:1 UI pairs in both schemes (155 tests).
- **Control borders:** the mockup's `#CBD5E1` is 1.5:1 on white, below the 3:1 rule for
  controls. It is used for outlined buttons and chips (their text identifies them); text inputs,
  selects and checkboxes use `borderStrong` `#768498` (3.8:1). Deliberate deviation from the
  mockup.
- **Inter** variable font, self-hosted (Latin + Latin-Ext woff2 and the OFL licence in
  `web/src/theme/fonts/`); Public Sans and Source Serif removed. Type scale: page title 40/48
  w750 −0.035 em (32/40 below 960 px), detail 30/38, panel 22/30, card 18/24, body 16/24,
  metadata 14/20, buttons and tabs 16 w600; tabular numbers in tables, times and `data-numeric`.
- **Theme defaults** (`theme.ts`, `components.module.css`): radius 10 (cards, controls) and
  14 (panels, dialogs); controls 48 px, compact 40 px; tabs with a 4 px primary underline;
  Badge as a status chip; primary filled, secondary outlined on white; one focus ring (3 px,
  offset 3 px); 150 ms ease-out, 0 ms with reduced motion. Restyled Card, Paper, Menu, Popover,
  Modal, Drawer, Table, inputs, Select, Tooltip, Notification, Alert. Mantine `md` breakpoint
  is now 60em (960 px), the sidebar/drawer switch.
- **Shared components:** `<Icon>` (stroke 1.8; 16/20/22), `StageDot`, `StageChip`
  (`StatusBadge kind="stage"` uses it), `PageHeader` v2 (title, description, primary and
  secondary actions, meta, tabs row, breadcrumbs).
- **App shell:** 264 px sidebar (220 px under 1200 px) with logo; groups Overview, Find jobs,
  Applications, CV Studio, Interview prep │ Inbox (open review count from the existing
  `GET /api/v1/gmail/review?status=open`) and Copilot Chat │ Memory; Help, Settings and the
  account row at the bottom. Active item: blue fill and `aria-current="page"`. 60 px header
  with breadcrumb on nested pages only (job workspace, interview, CV document, Job sources),
  offline badge, colour-scheme switch, avatar menu. Below 960 px the sidebar is hidden and a
  drawer (focus trap, returns focus) replaces it; logo mark only below 576 px.
- **Labels** (URLs unchanged): Board → Applications, Jobs → Find jobs, ATS CV review →
  CV Studio, Gmail tracking → Inbox, Copilot chat → Copilot Chat, What I know about you →
  Memory (the phrase starts the Memory subtitle). Unit tests and e2e selectors updated in the
  same commit.
- **`/dev/components`:** a Foundation section with the light/dark palette (swatches, hex,
  contrast ratios), stage and tone pairs in both schemes, type scale, icon sizes, stage
  components, PageHeader v2, buttons, inputs, overlays, notification, table.

**Screenshots.** `docs/design/screenshots/p1/` (not in git): 18 routes at 1585 × 992,
1280 × 800, 768 × 1024 and 390 × 844, light and dark (144 files). `_problems.txt`: none.

**Remaining differences from the references** (page anatomy is later phases): board cards,
columns, filters, table view and Closed column (P2); company logos (P3); Find jobs cards and
CV Studio (P4); Inbox and Chat layouts (P5); Overview, Interview prep, the job workspace, Help,
Memory and Settings (P6); header search and bell (P7). The shell, palette, type and controls
match the references.

**Open issues.**

- Feature pages still contain their own Tabler imports (see "Temporary"), and some page CSS
  modules still use sizes from the old scale; each page phase cleans its own.
- `globals.css` keeps the pre-existing `!important` reduced-motion reset (the one allowed
  exception, unchanged from before P1).
- `/dev/components` swatches use inline `style` with values from `tokens.ts` (documented in
  `Foundation.tsx`): the swatch is the data being shown.

### P2 · Applications: board, list view and card anatomy (13 Dec 2026)

**Backend** (no new column, so no migration):

- `GET /jobs/board` cards (and `GET /jobs/{id}`) add `location`, `work_mode`
  (`onsite | hybrid | remote | unknown`), `company_domain` (always `null` until P3) and
  `next_action_at` (the stored date and time, only when a time other than midnight was set).
  Location and remote policy come from the stored posting; the linked discovery listing fills
  what the posting leaves out, and only the current user's listing is ever read
  (`app/services/workspace_views.py`).
- `POST /jobs` takes an optional `stage` (default `saved`) and `applied_at` (a date). Applied,
  Interview and Offer require a typed `applied_at`, no later than tomorrow; Rejected takes one
  optionally; Saved refuses one. The move goes through `board.transition` (source `manual`,
  "Added in this stage by you."), so it is in the history and can be undone
  (`app/services/workspace.py`, `app/api/routers/jobs.py`).
- Fixed on the way (baseline note 2): saving a card's notes kept the date but dropped the time
  of its next action; `save_notes` now keeps the stored time when the day is unchanged.
- Tests (`tests/test_api_jobs.py`, +7): location/work mode from posting and listing, another
  user's listing never shown, time shown only when set, default Saved, Applied with the typed
  date recorded and undoable, Interview/Offer/Rejected, the date rules. OpenAPI and
  `web/src/lib/api/schema.d.ts` regenerated. Documented in `docs/MIGRATION.md` and the board
  section of `docs/USER_GUIDE.md`.

**Web.**

- **Header:** "Applications", the Gmail sync chip ("Synced N min ago", links to Inbox; hidden
  when Gmail is not connected; `GmailSyncChip.tsx`) and the primary "Add application".
- **Tabs Board | List** with Filter and Sort right-aligned. The view is in the URL
  (`?view=list`, `router.replace`, survives a refresh). **Filter** (`FilterMenu`, a shared
  component): "Search applications" (title, company, location, notes, next step) and "Only jobs
  waiting for my review"; the button shows how many filters are on. **Sort** (`SortMenu`, radio
  group): stage date (newest first, default), company (A to Z), date added (newest first).
- **Columns:** Saved, Applied, Interview, Offer: flex row, 272 px minimum, 16 px gaps, lane
  background, 14 px stage dot, bold heading, count pill; **Closed** (Rejected) is a narrow
  vertical strip until opened; open/closed is remembered per user in `localStorage`
  (`jc:board:u<id>:closed-open`, read and written inside try/catch). Only the row of columns
  scrolls sideways. "+ Add" at the foot of each column opens Add application with that stage
  chosen. Below 768 px the existing one-stage picker stays (now with its own Add).
- **Card anatomy** (`JobCardItem.tsx`): company mark (initials, `CompanyLogo`), company name
  (wraps, never cut), "…" menu (Move to…, Details and history, Open job page), role title,
  pin + "Berlin · Hybrid" (hidden when unknown), fit/review badges, the next step ("Next: …",
  with its due date when set), divider and footer: "Saved Dec 12" / "Applied Dec 9" /
  "Since Dec 13" (Interview) with a calendar icon; Interview with a planned date: tinted info
  row with date **and** time (24 h, the user's time zone); Gmail mark when Gmail tracking made
  the last move; Offer: "Offer received" green chip. 16 px padding, 10 px corners, 1 px border,
  quiet shadow, hover and selected states. Click on the card body opens the drawer.
- **Moves:** native drag (restyled drop target), the "…" menu (keyboard and touch), history and
  undo unchanged; the undo notice is a toast at the bottom of the window.
- **List view** (`BoardTable.tsx`): a real table (caption, `aria-sort`, sortable header
  buttons) with Company, Role, Stage (StageChip + Gmail mark), Location, Last change, Next
  action and the same "…" menu; a row click opens `/board/[jobId]`; the role is a link for the
  keyboard. Scrolls inside its own box on narrow screens.
- **Add application** (`AddJobForm`, `add-job.ts`): when opened from a column, "Stage" and
  "Date you applied" (required for Applied, Interview and Offer; max today). Opening a job link
  never marks Applied.
- **Empty state:** "No applications yet" with "Add your first job" and "Find jobs".
- **Job details** `/board/[jobId]`: company mark, company, pin + place in the header; StageChip
  as before. The drawer has the same head and now holds the salary estimate and the origin hints
  that left the card.
- **Tokens:** `gmailMark` (light `#C5221F`, dark `#F28B82`); stage dot 14 px. New 3:1 pairs in
  `tokens.test.ts`: Gmail mark on surface and on the info tint, accent border on surface,
  accent outline on lane.
- `/dev/components` shows CompanyLogo, FilterMenu and SortMenu.
- **Selectors changed** (unit and e2e updated in the same change): "Move X to another stage" →
  "Move or open X"; "Details for X" → card click or "Details and history" in the "…" menu;
  "Add job" (page action) → "Add application"; "Search jobs" → "Search applications" inside
  Filter; empty state "No jobs on your board yet" → "No applications yet". New e2e check: the
  List view on a phone keeps the view after a reload and does not widen the page.

**Visual review.** `docs/design/screenshots/p2/` (not in git): `board`, `board-list`,
`board-job` at 1585 × 992, 1280 × 800, 768 × 1024 and 390 × 844, light and dark (24 files);
`_problems.txt`: none. Compared `board--1585x992--light.png` with
`reference/01-applications-board.png` and iterated. Fixed during review: company names were cut
("Wellenreiter Mo…") → wrap; "+ Add" was link blue → secondary grey; "Interviewing since
Dec 13" wrapped beside the Gmail mark → "Since Dec 13"; the hyphen in "On-site" was widened by
tabular figures in the table; the page itself scrolled sideways at 768 px and the List at
390 px (visually hidden text escaped the scroll box) → contained; the List's Role column broke
one word per line on a phone; tabs got the mockup's wider underline.

**Remaining differences from the reference** (all expected):

- Logos are initials, not brand marks (P3); company names are the fixture's, longer than the
  mockup's, so some wrap onto two lines.
- The mockup's Gmail-moved interview shows "Dec 16 · 10:00" with the Gmail mark in the tinted
  row. Here the Gmail-moved card (Nordlicht) has no interview time (times are not read from
  email, see "Known differences"), so it shows "Since Dec 13" + Gmail mark; the manually planned
  Tidewater interview shows the tinted "Dec 18 · 14:30" row. The mockup draws that second one as
  a plain date line; we tint every planned interview.
- The fifth (Closed) strip takes ~56 px on the right, so the four columns are a little
  narrower than in the mockup (deviation 4).
- The header has no "Workspace / Applications" breadcrumb, search or bell (P1 decision;
  P7 adds search and bell).
- The Gmail chip uses the Tabler Gmail outline icon in the Gmail mark colour, not the
  multicolour Gmail logo (no brand assets before P3).

**Open issues.**

- The drawer's history list and a few drawer controls still import Tabler icons directly.
- The board's text when Gmail's last sync failed is still "Synced N min ago" (the chip shows
  the last successful sync); an error state belongs to the Inbox (P5).
- The List view's "Next action" sorts by due date; actions without a date sort last.

**P2 follow-up after approval (13 Dec 2026)**, commit `redesign(p2): board height and scroll
hint`:

- **Columns fill the window.** The shell's content area is now at least the window height under
  the header; a page whose root has `data-fill-viewport` (only the board) becomes a flex column,
  and the board's root, tabs and Board panel pass the remaining height down to the row of
  columns. The columns end 40 px above the window's bottom edge (32 px page padding + 8 px under
  the row) and grow only with their cards; the old `min-height: calc(100dvh - 21rem)` guess is
  gone (a 16 rem floor stays for very short windows). To fit the mockup fixture at 1585 × 992,
  the card's vertical padding now follows the mockup's measurements: 14/12 px instead of
  16/16 px, 10 px above the footer line instead of 12 px, and "+ Add" 8 px below the cards
  instead of 12 px. Measured: 1585 × 992 page height 992 = window (no vertical scroll), light
  and dark. At 1280 × 800 the fixture's Applied column needs 705 px and 513 px are left, so
  that page scrolls because of the cards. With one card (e2e) it does not scroll.
- **Sideways scroll hint.** When the row hides columns (for example at 1280 px and 768 px), a
  72 px fade in the page colour covers that edge and a round "Scroll columns right" / "Scroll
  columns left" button (`aria-controls="board-columns"`, before the row in the tab order) sits
  in it, level with the column headings. One press scrolls the visible width less one column
  (at least 288 px); smooth only without `prefers-reduced-motion`, and the fade's transition uses
  `--jc-duration` (0 ms with reduced motion). When a button disappears at its end of the row
  and had the focus, the other button gets it. Measured with `ResizeObserver` and scroll events
  (`scrollEdges`, `scrollStep` in `BoardColumns.tsx`, unit-tested in `BoardColumns.test.ts`,
  +5 tests).
- **e2e:** `core.spec.ts` (1280 × 800) now checks that the page does not scroll with one card,
  that every column ends 40 px above the window edge, and the scroll buttons by keyboard
  (right → end of row, focus moves to left → back to the start). `core.spec.ts`: 3 passed.
  Web unit tests: 74 files, 1,050 passed. Lint and typecheck clean, build passed.
- **Screenshots** retaken: `docs/design/screenshots/p2/` (`board`, `board-list`, `board-job`,
  four sizes, light and dark). `_problems.txt`: none.

### P3 · Company logos (13 Dec 2026)

**Summary.** Every place that names an employer shows its logo from Logo.dev when allowed, and
initials otherwise. The server decides which web domain belongs to a card or listing (pure
resolver, no network, never from the name); the browser loads the picture.

**Backend.**

- `app/companies/domain.py` (pure) and `service.py`: order user → posting/apply link (unless a
  job platform or ATS) → Greenhouse `absolute_url` on the company's own site → Gmail sender
  domain (not ATS, platform or mail service) → empty. Registrable domain from the public-suffix
  snapshot bundled in `tld` 0.13.2, already in `uv.lock` (through trafilatura/courlan); no new
  dependency, its online update is never called. Documented in `docs/ARCHITECTURE.md`,
  "Company domains".
- `job` and `discovery_listing` get `company_domain` and `company_domain_source`. Migration
  `_m03_company_domain` (number 3, appended after 20; the runner applies pending ones in version
  order) adds the columns and fills in existing rows: listings from their links, cards from
  their link, their own user's listing and their own user's Gmail senders. Upgrade test:
  `test_company_domain_upgrade_fills_in_old_jobs_and_listings`.
- Runs on card create/update (link, listing), listing store/refresh, and when Gmail links a
  message. A user's domain (also an empty one = "no logo") is never replaced.
- `PATCH /jobs/{id}` takes `company_domain` (bare registrable domain; `""` none; `null` back to
  automatic; anything else 422 on the field). `company_domain` is returned on board cards, the
  job (with its source), listings, search results, Gmail evidence, review candidates and
  interview sessions.
- `GET`/`PUT /settings/display` `{company_logos: bool | null}`: the Settings switch, saved in the
  per-user UI settings in the LangGraph store (JSON, like the tool switches; no SQL migration
  needed, old settings load with `null` = default). Saving tools keeps it and vice versa.
- Tests: `tests/test_company_domain.py` (new), `test_api_jobs.py`, `test_api_settings.py`,
  `test_api_interview.py`, `test_migrations.py`; known employer URL, Greenhouse-hosted (never
  greenhouse.io), Workday/ATS links and senders (empty), user override kept, two users isolated,
  no socket opened.

**Frontend.**

- `CompanyLogo` (`domain`, sizes 24/32/40/48, `inline`): a plain `<img src="https://img.logo.dev/
  {domain}?token=…&size=…&retina=true&format=webp&fallback=404" referrerpolicy="origin"
  loading="lazy" decoding="async">` in the 8 px square, `object-fit: contain`, over the initials
  until it has loaded; on an error the initials stay and that address is never asked again.
  `alt=""` when the name is next to it, otherwise "{company} logo". A light tile behind the
  picture (`logoTile` token: white in light, `#F5F7FC` in dark, contrast tested).
  The initials are now drawn from a `data-initials` attribute by CSS, so a line such as "at ▣
  Lumen Health" reads and copies without "LH" (three unit tests that compared text expected it).
- Logos only when all hold: the web server has `NEXT_PUBLIC_LOGO_DEV_KEY` (read per request in
  the root layout, like `API_ORIGIN`, and handed down by `LogoKeyProvider`), `offline_mode` is
  false, and the user's switch is not off; while either answer is loading, nothing is asked.
- Used on: board cards (32), list rows (24), drawer (40), job details header (48, with "Logo
  domain: … , from the posting link" and **Edit**: a domain, empty for initials, or "Find it
  automatically"), Find jobs results (40), Inbox review items and timeline (32), interview
  page and other sessions (24 inline), chat approval card (24 inline).
- Settings → Appearance: "Show company logos (loaded from Logo.dev)" with what is sent; disabled
  with the reason in offline mode or without a key.
- CSP `img-src 'self' data: blob: https://img.logo.dev` (only there). `csp.test.ts`'s "names no
  other origin" became "names no other origin but Logo.dev, for images only", and
  `shell.spec.ts` checks the directive list the same way: changed on purpose, still asserting
  that no other directive names an origin.
- Config: `.env.example`, `web/.env.example`, `web/Dockerfile` (build arg → env), `compose.yaml`
  (build arg and runtime env), README "Company logos" (publishable key, restrict it to the
  domain, attribution), `docs/SECURITY.md` §2 and the Help page's "Your data".
- e2e `logos.spec.ts` (Logo.dev answered by the test, nothing leaves the machine): domain from
  the link and shown in the job details; offline → initials, zero requests; online → address
  with key/size/retina/webp/fallback=404 and referrer = origin only, 48 px in the details;
  404 → initials, asked once; switch off (saved via Settings) → zero requests; no key → zero
  requests. `shell.spec.ts`: a picture from another origin is blocked by the CSP before any
  request. `playwright.config.ts` gives the web server a placeholder key (`E2E_LOGO_KEY`).

**Screenshots.** `docs/design/screenshots/p3/` (offline, initials: board, board-list,
board-job, board-job-interview, jobs, gmail, chat-thread, settings, help; four sizes; light and
dark) and `docs/design/screenshots/p3/logos/` (`DESIGN_LOGOS=1`: the same pages but help, with
local stand-in pictures, since the fixture's employers are invented and nothing may reach
Logo.dev; the cards get stand-in domains by PATCH in the throwaway data folder, Find jobs'
listings in the answer). `_problems.txt`: none in both.

**Open issues.**

- Arbeitnow listings have no employer domain (their links are arbeitnow.com), so most Find jobs
  results show initials; only Greenhouse boards on a company site and employer links get logos.
- Review-queue messages show the employer's sender domain; ATS senders (and the fixture's
  `.example` addresses) give initials.
- (Resolved before P4: `tld` is now declared in `pyproject.toml`.) `tld` was used directly but only declared transitively; adding it to `pyproject.toml` would
  pin it on purpose (no version change). Not done: RULES asks before dependency changes.
- **Incident (disclosed):** while checking the backend in this phase, one pytest run was
  started with `-o addopts=""`, which dropped `-m 'not live'`: the 14 `live` tests ran with
  the OpenRouter key in `.env` and made real, paid model calls (a few cents; one live test
  failed: `test_live_drafting.py::test_real_output_guard_flags_an_injected_fake_claim`). Every
  later run used the configured options. Not related to logos (no logo code calls a model).
- With a real key, logos were not seen in this phase (no live calls); the address format
  follows Logo.dev's documentation and is checked in unit and e2e tests.

### P4a · Find jobs (14 Dec 2026)

**Summary.** Find jobs is one search bar with filter menus, the results list beside the open
role (SplitView), saved searches, and a quick skills check that cites the user's documents.
No model call anywhere in it.

**Backend.**

- Saved searches: `discovery_search.name` (nullable) and `pinned` (bool), migration
  `_m50_saved_search_name_pin` (number 50, discovery block; idempotent; upgrade test keeps every
  old search unnamed and unpinned). `PATCH /discovery/searches/{id}` saves, renames, unsaves
  (`name` ≤ 80 characters, at most 20 saved, 422 on the field otherwise); `GET /searches` lists
  saved ones first; saved ones are never pruned with the oldest 50. Another user's search: 404.
- `GET /discovery/listings/{id}/skills-check` (`app/discovery/skills.py`): the listing's tags
  (minus job-type words) and a fixed vocabulary found in its title and text, looked up word for
  word in the user's own chunks with the BM25 index of `app/rag/lexical.py`; found → chunk id,
  document name and id, the line; else `not_found`. Cached per user, listing and documents
  fingerprint. A test asserts zero chat and embedding builder calls.
- Tests: `tests/test_discovery_saved_searches.py` (new, 11), `test_migrations.py` (+1).
  `test_discovery_api.py`'s OpenAPI operation count went from 23 to 25 on purpose (the two new
  endpoints).
- Docs: `docs/DISCOVERY.md` (§9 data, §11 API, saved searches, quick skills check),
  `docs/USER_GUIDE.md` "Finding jobs".

**Frontend.**

- Header: "Find jobs", **Saved searches** (Popover: save the search on screen under a name;
  open, rename, unsave, delete saved ones; five recent searches), **Job sources** link. The tabs
  Search | Saved and imported stay (deliberate: the reference has no second view; stored
  listings need one).
- Search bar: role or keywords (search icon) and location (pin icon) in one field group,
  primary **Search**. Menus: Remote & hybrid (work modes, "or remote within"), Experience,
  Date posted, All sources (count per source; narrows the results on screen, no new search),
  More filters (keywords any/all, language, include unknown, include imported/manual listings,
  the example, clear). A criteria menu that changed searches again when it closes (once, not
  per tick); a change made during a search runs after it. Problems inside closed menus are
  named under the bar.
- The web app reads every stored page of a search (50 per page, at most 200 results) and sorts
  (Best match = server order, Newest = posting date else first seen) and filters by source in
  the browser: no backend change for sort/source.
- Address: `?search=ID` (search on screen; a new search replaces it, a reload keeps it) and
  `?listing=ID` (open role; Back/forward and shared links work).
- `SplitView` (shared, `web/src/components/`): list ≈39 % / detail ≈61 %, both panes fit the
  window and scroll on their own; under 960 px one pane at a time, scroll position and focus
  restored on Back. In the gallery.
- Result card: logo 40, role, company, place · mode, source label ("LinkedIn alert",
  "Stepstone alert", "Arbeitnow", "Greenhouse", "Manual") · age, "…" menu (open posting, hide
  with confirmation, ungroup when grouped). Selected: blue outline and selected fill.
- Role (detail pane, `ListingCard`): logo 48, title 30/38, company · place, chips only for
  stated facts (work mode, language, posted date; no employment type), **Apply on company site**
  (records the click, never marks applied) → non-blocking **Did you apply?** (**Yes, I applied**
  calls confirm-applied; **Not yet**), **Save** / **Saved** (links to the board card), quick
  skills check, **About the role** (full text, untrusted, ~70ch), "Where this listing comes
  from" (origin labels, facts with "Not provided", tags, match, other sources, board status,
  link problems, open original posting, "I submitted my application", remove).
- Quick skills check: info panel, ✓ skill — found in <document> (links to
  `/memory#document-ID`, the document is highlighted there) with the quoted line, ⚠ "not
  found in your documents"; **Run full fit analysis** saves the role if needed, starts the
  existing workflow and opens its board card; **Tailor my CV** → `/cv?tab=tailor&listing=…&job=…`
  (CV Studio's tab comes in P4b). Note under the panel as specified.
- `/jobs/sources`: same panels and chips; icons through `<Icon>`; "Back to Find jobs".
- Removed: `SearchForm.tsx` (replaced by `SearchBar.tsx`), the "Search shown" select and the
  result pagination of the search view, "Show full description", "Review my CV against it".
- Tests: `SearchView.test.tsx` and `ListingCard.test.tsx` rewritten, `findJobs.test.tsx` new,
  SplitView in `components.test.tsx`, `tokens.test.ts` (+2 pairs: green and amber tone text on
  info), `web/src/test/navigation.ts` (fake router whose `replace` updates search params).
  e2e `discovery.spec.ts` rewritten: example → search → URL, sort, source menu, rejected link,
  save a search, sources/import, grouped role, skills check without documents, save → Saved,
  Apply opens a tab and does not mark applied, "Did you apply?", dialog "Not yet", "Yes, I
  applied" marks applied (board API checked at each step), reload keeps search and role, saved
  search restores typed-over criteria; refresh during a search; keyboard only (menus, Search,
  open role, actions); 390 px list/detail/Back with scroll and focus.

**Screenshots.** `docs/design/screenshots/p4/` (`DESIGN_LOGOS=1`, mockup fixture): `jobs` and
`jobs-sources` at 1585×992, 1280×800, 768×1024, 390×844, light and dark. `_problems.txt`: none.

**Differences from `reference/02-find-jobs.png`.**

- Fixed during review: list made the page 4,000 px tall (panes now scroll on their own); title
  wrapped beside the chips (header now wraps chips under the title only when needed); the bar
  was taller than the Search button (hidden labels took space); "Full Time" tag listed as a
  skill; quoted lines kept "•".
- Remain, data: invented companies and stand-in logos; "Berlin" instead of "Berlin, Germany"
  (the example search); the first result is an Arbeitnow role, not a LinkedIn alert; the
  fixture description has no "What you'll do" list.
- Remain, deliberate: tabs Search | Saved and imported, and the "Job sources" link; the
  "Fixture data" status line with "Search details" (sources and their state must stay
  reachable); "More filters" menu (every criterion kept); the panel is titled "Quick skills
  check" with document links and quoted lines, not "How your CV matches" ("listed in your CV"
  would claim more than a word match); **Run full fit analysis** in the panel; **Save** instead
  of "Saved" until saved; no "Full-time" chip (the sources do not state employment type); the
  header has no breadcrumb, search or bell (P7).

**Open issues.**

- `docs/assets/jobs-search.png` in the user guide shows the old page (P8 refreshes assets).
- ~~CV Studio does not read `tab=tailor` yet~~: done in P4b.
- A search keeps at most 200 results (unchanged); "N jobs" counts the stored ones.
- ~~`TailoringPanel` still says "Back to Jobs"~~: "Back to Find jobs" since P4b.

### P4b · CV Studio (14 Dec 2026)

**Summary.** The ATS review is now CV Studio: header actions, three tabs kept in the address,
the uploaded PDF drawn with pdf.js beside an "ATS readability" panel, issues marked on the page
only where their exact text was found. No model call anywhere in it.

**Backend.**

- Findings of a PDF carry `page` and `boxes` (`[x0, y0, x1, y1]` in PDF points, top-left
  origin, one per matched line) from pdfplumber's character positions (`app/ats/boxes.py`).
  Computed when the review runs and stored with the finding in `ats_document.review_json`;
  new fields with defaults, so no migration (older reviews have no boxes). Only exact
  whole-word matches of every " / " part on one page; otherwise no box. Word files: none.
- `GET /ats/documents/{id}/file` (`get_cv_original_pdf`): the uploaded PDF to its owner only
  (other user 404, signed out 401, Word file 404), `Content-Disposition: inline` with an
  ASCII-only name, `nosniff`, `private, no-store`, checksum compared with the upload's.
- Date formats: **not added** (deliberate). Checked on 14 Dec 2026: Greenhouse, Recruitee,
  Workday and the Textkernel column article say nothing about dates; SmartRecruiters' glossary
  only notes that writers put the month or the day first; Textkernel's developer pages list
  missing job dates and vertical date ranges as resume-quality notes and say those are not
  parser failures; Affinda only says dates are extracted. None states mixed formats as a
  parsing problem.
- Tests: `tests/test_ats_boxes.py` (new, 8), `tests/test_ats_api.py` (+5).
  `test_ats_api.py`'s OpenAPI operation count went from 22 to 23 on purpose (the new endpoint).
- Docs: `docs/ATS.md` §4 (place on the page; why no date check), §7 (endpoint, headers, pdf.js),
  `docs/USER_GUIDE.md` "ATS CV review".

**Frontend.**

- Dependency: `pdfjs-dist` 6.5.438 (exact), allowed for CV Studio only. Loaded by dynamic
  import in `features/ats/pdf.ts`; the worker is bundled from the package
  (`new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url)`), never a CDN. Build
  check: the 460 KB library chunk is reached only from a loader referenced by
  `cv/[documentId]`'s client manifest.
- Header: breadcrumb CV Studio / file name, "CV Studio" (Fixture badge for samples), **…**
  (All reviews, Delete this review), **Upload CV** (secondary), **Export CV** (primary menu:
  PDF or Word of the approved revision, exported on demand; without approval it says so and
  offers "Open Versions to approve").
- Tabs `?tab=` ATS review (default, not written) | Tailor to job | Versions (count badge of
  undecided edits). Old addresses map: `findings`/`text` → ATS review (text opens the extracted
  text drawer), `edits`/`export` → Versions, `tailoring` → Tailor. `?issue=` keeps the open
  issue (`none` = all closed), `?extracted=1` the drawer. `/cv?listing&job` from Find jobs →
  `tab=tailor` with the job chosen.
- ATS review: page preview ≈56 % / review ≈44 %, both fit the window and scroll on their own
  (≥1024 px), stacked below. Toolbar: file name (cut with "…"), zoom − % + (50–200 %), page
  ‹ n / m ›. Highlights from `boxes` (page-mark fill and outline, comment marker), the issue's
  page is turned to; a note says when an issue is not marked ("no single exact place in the
  file"). Word files and PDFs that fail to draw show the reading-order text as a page, the
  issue's lines highlighted.
- Review panel: "ATS readability", "N checks passed | M issues", IssueCards (severity dot,
  title, first sentence of the impact, **Extracted** amber box, **Suggested fix** green box,
  **Apply fix** / **Dismiss** for a single pending edit with the outcome "Fix applied:
  revision N was made. Your original file is kept." / "Dismissed…", "Details and sources" with
  location, numbers, certainty and vendor pages), passed checks with ✓, **View extracted text
  ↗** (drawer), the disclaimer, all measurements, vendor pages, file facts. The scanned notice
  stays.
- Tailor and Versions: existing panels restyled in the tab body; Versions = status line, edits
  (3fr) beside Approve and Export (2fr). Labels: "Back to Find jobs", "Open Tailor to job".
- Tokens: `indicators` (red, amber, green, neutral dots; light and dark), `pageMark` and
  `pageMarkStroke`; contrast tests for all of them. Every icon in `features/ats` goes through
  `<Icon>`.
- Tests: `ReadabilityPanel.test.tsx` (renamed from FindingsPanel, rewritten),
  `DocumentPreview.test.tsx` (new), `ReviewView.test.tsx` (rewritten), `StartView.test.tsx`,
  `TailoringPanel.test.tsx`, `tokens.test.ts`. e2e `ats.spec.ts` rewritten: two-column sample →
  6 issues, pdf.js canvas, contact issue → 2 highlights, columns issue → no box and the note,
  zoom, drawer, Apply fix ×3 and Dismiss (each a new revision, original kept), Export CV before
  and after approval (header Word download equals the report's file), reload on `tab=versions`;
  clean sample; Word sample from `tab=tailor` → reading-order page, `/file` 404; scanned; own
  wording; keyboard only (zoom, Apply fix); 390 px with dark mode. Design baseline routes
  `cv-tailor` and `cv-versions` added.

**Screenshots.** `docs/design/screenshots/p4/` (mockup fixture): `cv` and `cv-document` at
1585×992, 1280×800, 768×1024, 390×844, light and dark; `cv-tailor` and `cv-versions` at
1585×992 and 390×844. `_problems.txt`: none.

**Differences from `reference/03-cv-studio.png`.**

- Fixed during review: preview toolbar wrapped at 1280 px (now one line; the file name is cut
  with "…"); the review column made the page taller than the window (it now scrolls on its
  own like the preview); "Versions (1 to decide)" wrapped the tabs at 390 px (now a count
  badge, the full words stay its accessible name).
- Remain, data: one issue, not two (no date check, above); the extracted excerpt is long (the
  sample repeats its header line on page 2); the issue text is the rubric's, not the mockup's.
- Remain, deliberate: all 10 passed checks are listed, not 3 (each is a measured result);
  **…** menu in the header (All reviews, Delete) and a Fixture badge; the page fits the pane
  width at 100 %, so its text is smaller than in the mockup (zoom is there); "Details and
  sources", the disclaimer, measurements and file facts below the issues (every claim shows
  its source); the Apply-fix hint under the buttons.

**Open issues.**

- `tests/test_checkpointing.py::test_get_checkpointer_is_one_object_per_file_even_when_threads_race`
  failed once in three full runs (8 threads racing to open one file); it passed 5 of 5 alone and
  in the next two full runs. Untouched by P4; looks like a timing-dependent test.
- `docs/assets/cv-review-edit.png` in the user guide shows the old page (P8 refreshes assets).
- PDF boxes exist only for reviews made after this phase; reopening an older review shows the
  page with the note instead of a highlight.
- Highlights are rectangles per line; an excerpt cut with "…" marks only the found prefix.

### P4 follow-up after acceptance (14 Dec 2026)

Commit `redesign(p4): fill window, description text, fix wording`.

- **Workspace pages fill the window** (new rule in RULES.md). The shell's content area is
  exactly the window's height under the header from 960 px when the page root has
  `data-fill-viewport`; every wrapper between the root and its scrolling panes has `data-fill`
  and becomes a flex column that takes the height left (`shell.module.css`). Below 960 px pages
  flow and scroll as before.
  - `SplitView`: no more sticky panes with a `100dvh` guess; the grid takes the height left
    (one row `minmax(0, 1fr)`), list and detail scroll on their own (`position: relative`
    keeps visually hidden texts inside them, else they lengthened the page by ~800 px).
    Minimum 12 rem, so a very short window scrolls the page instead of squashing the panes.
  - Find jobs: tabs root, the open tab panel, the Search view and the Saved view are the chain.
    Open "Search details" scroll in a box of at most 30 % of the window that gives way first.
    The search bar's own bottom margin went (the stack's gap was doubled). Saved and imported:
    the five filters fit one row from about 1000 px ("Board: Any" instead of "On the board or
    not").
  - CV Studio: tabs root and the open tab's panel; the preview and the review take the height
    left; Versions' edits and Approve/Export scroll side by side (stacked and scrolling together
    below 1200 px); Tailor scrolls inside its panel. 960–1023 px: the stacked studio scrolls
    inside the space left.
  - Board: columns no longer grow the page: each column's cards scroll inside it (heading and
    "+ Add" stay in view; a 4/6 px inset keeps focus rings inside), the List scrolls inside its
    frame under a sticky header row. The row of columns keeps at least one column's height
    (16 rem + 8 px), so a new user's setup notice makes the page scroll instead of cutting the
    columns. Measured with the mockup fixture: board, list, Find jobs (both views), CV Studio
    (three tabs) are exactly the window's height at 1585 × 992, 1280 × 800 and 768 × 1024
    (board) / 1024 × 768 (CV Studio).
  - e2e: `expectFillsWindow` in `e2e/helpers.ts` checks
    `scrollHeight - innerHeight <= 0` at 1585 × 992 and 1280 × 800. Used in `discovery.spec.ts`
    (results; saved and imported), `ats.spec.ts` (ATS review, Versions, Tailor to job) and
    `core.spec.ts` (board), plus a new core test: eight saved roles in one column at 1280 × 800
    → the column's cards scroll, "+ Add" and the window stay put, the last card scrolls into
    view inside the column, the List with nine rows fits too.
- **Job description text** (`app/discovery/derive.py`): inline tags (`b`, `strong`, `a`,
  `span`, …) are removed without a space, so "<strong>Kotlin</strong>, Java" is "Kotlin, Java";
  spaces left before closing punctuation (and after an opening bracket) are removed when the
  mark ends a word (".NET" keeps its dot). New `description_text` (used by the Arbeitnow and
  Greenhouse adapters) drops a posting's opening "About the role" heading (also "About this
  job", "Über die Rolle", …, alone on the first line). Tests: `tests/test_discovery_derive.py`
  (new, 14). Changed on purpose: `test_discovery_adapters.py` expected "Kotlin ." (the bug)
  twice, `test_discovery_service.py` expected the excerpt and the board card's text to start
  with "About the role". Stored listings keep their old text until their source delivers them
  again (the upsert rewrites the description). Docs: `docs/DISCOVERY.md` §6.
- **CV Studio issue card wording.** Suggested fix is one sentence that says the change
  ("Move the contact details into the body, under your name."); the old "Accept '…'.
  (Fixed by accepting an edit.)" pair is gone. The `fix` texts of the seven edit-backed checks
  in `app/ats/checks.py` were rewritten that way (`test_ats_api.py` checked the old prefix; now
  the new one). Other fix kinds name who fixes it in the label ("Suggested fix · Fixed by the
  single-column export"). Under the buttons: "Apply fix saves the change as a new revision and
  keeps your original file." Reviews stored before this keep their old fix text.
- **Phones: Find jobs' filter chips** are one row that scrolls sideways (`role="group"`
  "Search filters"; the row runs into the page padding so a cut-off chip shows there is more;
  no scroll bar). Measured at 390 px: row 390 px wide, 1,019 px of chips, page not wider.
- **Checks** (14 Dec 2026): `ruff format --check` 354 files formatted; `ruff check` all
  passed; `pytest` 2,297 passed (+14), 14 deselected, 0 failed (65 s); offline evals identical
  (19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0); `npm run lint` 0 warnings,
  Prettier clean; `typecheck` passed; Vitest 79 files, 1,134 passed; build passed; e2e
  `core`, `discovery`, `ats`: 15 passed (the full e2e suite runs at the end of P5).
- **Screenshots** retaken in `docs/design/screenshots/p4/` (`DESIGN_LOGOS=1`): `board`,
  `board-list`, `jobs`, `cv-document`, `cv-tailor`, `cv-versions` at 1585×992, 1280×800,
  768×1024, 390×844, light and dark. `_problems.txt`: none.

### P5a · Inbox (14 Dec 2026)

Commit `redesign(p5a): Inbox with updates list, event card and interview time`. URL stays
`/gmail` (`?tab=review|alerts`, `?update=message-N|alert-N`, `?view=settings`).

**Backend.**
- `GET /gmail/updates?tab=all|review|alerts&cursor=&limit=` (`app/gmail/updates.py`): one
  per-user list of the kept messages and the imported job-alert emails, newest first, with an
  opaque cursor (pages of up to 100), counts per tab and each row's state (`board_updated`,
  `needs_review`, `job_alert`, `linked`, `dismissed`, `undone`). Nothing in it comes from a
  body: subject, sender domain/name, matched words, extracted employer/role, the card and its
  move.
- **Interview time** (`app/gmail/interview_time.py`, fixed rules, no model): one date with a
  time next to it in an interview invitation (EN and DE: "December 16 at 10:00 CET",
  "am 16.12. um 10 Uhr", "at 10:00 CET on Tuesday, December 16"). No zone → Europe/Berlin.
  Nothing is proposed when it is unclear (two times, a relative day, no time, past, > 1 year).
  Kept: the moment, its zone and the proposal's state; never the text.
  `POST /gmail/evidence/{id}/interview/confirm` sets the card's next action "Interview" with
  that date and time (same path as the board's edit); `…/dismiss` changes nothing else.
- Job-alert imports keep their listing ids (`listing_ids_json`), so "Show them in Find jobs"
  opens exactly those (`GET /discovery/listings?alert_import=<id>`, `/jobs?view=saved&alert=`).
- Migrations 51 (`alert_import_listings`) and 60 (`gmail_interview_proposal`), test
  `test_inbox_upgrade_keeps_alert_imports_and_mail_evidence`. The mockup mailbox's invitation
  names a time (`[[date+2]] at 10:00 CET`, rendered by the fixture client).
- Tests: `tests/test_gmail_interview_time.py` (22: English, German, ambiguous, past, year
  rollover), `tests/test_gmail_updates.py` (7: list and pages, no body sentence in any Inbox,
  evidence or review response, no body-like column in any Gmail table, undo, a second sync
  changes nothing, confirm sets `next_action_date`, dismiss, two-user isolation, bad tab or
  cursor → 422). Docs: `docs/GMAIL.md` §1, §6a, §8, §11; `docs/DISCOVERY.md` §9.

**Frontend** (`web/src/features/gmail/`: `InboxView`, `UpdateRow`, `EventCard`, `inbox.ts`,
`inbox.module.css`).
- Header: "Inbox", the fixture badge, the Gmail chip ("Synced 2 min ago", not a link here),
  **Settings** and **Sync now**. Tabs All updates / Needs review (count) / Job alerts.
- Split view (37 % list): search ("Search messages", filters the loaded rows, no request), rows
  with logo, name, type, time and a status chip; the open row has a blue leading edge on the
  selected fill. "Show older updates" loads the next page. Fills the window (measured and in
  e2e at 1585 × 992 and 1280 × 800); phones show the list, then the update with "Back to the
  Inbox".
- Update: sender domain, date, "Open in Gmail" (live account; the demo says "Sample message,
  not in Gmail"), subject, **What we detected** (state, kind, the matched words with where they
  were found, one line that the email itself is not kept), then **Application updated**: role,
  company, stage change, the interview time with Confirm time / Dismiss, View application and
  Undo change (asks first). Review items show their candidates and decision in the same card;
  job alerts say how many listings came and link to them.
- Settings (`?view=settings`, breadcrumbs Inbox / Settings): the connection facts, the window,
  the demo mailbox, the full change timeline and the data controls that used to fill the page.
- The Gmail feature uses `<Icon>` everywhere now (Notice and StageChange moved).
- Tests: `inbox.test.ts` (11), `InboxView.test.tsx` (11: rows, client search, older pages,
  empty review tab, detail without body text, Open in Gmail link, subject markup as text,
  confirm time, undo dialog, embedded review, alert link), `GmailView.test.tsx` updated,
  2 contrast pairs (accent edge on selected and on lane), `?alert=` parsing.
- Changed on purpose (no assertion weakened): the header's "1 to review" link became the tab's
  count; the review queue and the timeline moved from the page into the Inbox (review) and
  Settings (timeline); `GmailView.test.tsx` and `gmail.spec.ts` follow them there. The e2e
  journey now also checks the Inbox row, the update's evidence, that no body sentence is on
  the page, undo from the Inbox, the review tab emptying, and the fill-window check.

**Differences from `reference/04-inbox.png`.**
- No email body (privacy rule): "What we detected" stands where the mockup shows the email.
- The mockup's "Open in Gmail" shows for a live account only; the demo mailbox says so instead.
  **Not verified** against a real Gmail account (no account in this environment): the link is
  `https://mail.google.com/mail/?authuser=<address>#all/<thread id>` (docs/GMAIL.md §11).
- A Settings link in the header (the timeline and data controls need a home).
- The interview time line says "Interview time in the email:" and has Confirm/Dismiss; the
  mockup shows the time alone (it is not on the card until the user confirms).
- No breadcrumb on the top-level page (as every top-level page since P1); header search and
  bell are P7.
- Mockup data: the fixture's names and logos, not the mockup's.

**Screenshots** in `docs/design/screenshots/p5/` (`DESIGN_LOGOS=1`): `gmail`, `gmail-update`,
`gmail-review`, `gmail-alerts`, `gmail-settings`, `board` at 1585×992, 1280×800, 768×1024,
390×844, light and dark. `_problems.txt`: none.

### P5b · Copilot Chat (14 Dec 2026)

Commit `redesign(p5b): Copilot Chat with answer cards, ratings and follow-ups`. URL stays
`/chat?thread=<id>`.

**Backend.**
- **Stable message ids.** `GET /chat/threads/{id}` returns each turn's `id`: the id LangGraph's
  `add_messages` gave the checkpointed message (the question's, or the first answer message of
  the turn), never a list index.
- **Answer ratings.** `POST /chat/threads/{id}/messages/{message_id}/feedback` (`rating`
  up/down, `note` ≤ 500) and `DELETE …/feedback`. Table `chat_feedback` (one row per user,
  thread and answer; a new rating replaces the old one) with the answer's model, provider,
  gateway, prompt release, prompt versions and run id. The graph stamps these on every answer it
  writes (`copilot_graph.stamp_provenance`), so a late rating still names the run that wrote it.
  Ratings come back with the thread (`messages[].feedback`), and are deleted with the chat and by
  "Delete all my data". New table → created on start (test on an old database).
- **Answer cards.** `estimate_salary` and `research_company` return their structured result
  as the tool message's artifact (`content_and_artifact`: the model still sees only the text;
  nothing they compute changed). `tools[].card` in the thread: the salary card (role, company,
  location, seniority, enough-data flag, low/typical/high, currency, period, gross, pay basis,
  figures, source count, the posting's own salary, sources with title, URL and date) and the
  company card (name, the domain and city of that company's card on the user's board, facts
  with source links). Only `http(s)` source URLs become links. `app/tools/cards.py`.
- Docs: `docs/PROMPTS.md` §5 (`ChatFeedback`), `docs/SECURITY.md` (Markdown row),
  `docs/MIGRATION.md`.

**Frontend** (`web/src/features/chat/`: `ChatView`, `Conversation`, `MessageList`,
`ToolCards`, `AnswerActions`, `SafeMarkdown`, `followUps.ts`, `Composer`).
- Layout: conversation about 70 %, **Recent chats** about 30 % on the right, **New chat** the
  header's primary action. Fills the window at 1585 × 992 and 1280 × 800 (measured and in e2e):
  the conversation and the list scroll on their own, the composer stays at the bottom. Below
  960 px the page flows and Recent chats is a drawer ("Recent chats" button).
- Messages: the user's on the right in a selected-fill bubble with their initials; the
  copilot's on the left under the logo mark and "Copilot", about 70 characters wide. On phones
  the answer uses the full width under the mark.
- **Safe Markdown** for answers (in-house, no new dependency: no Markdown renderer was in
  `package.json`). Paragraphs, headings, lists, bold, italic, inline code and `[text](https://…)`
  links (new tab, `rel="noopener noreferrer"`). It builds React elements, so `<script>`,
  `<img onerror>` and `javascript:` links stay text; images never render; bare URLs stay text.
  User messages and tool results stay plain untrusted text.
- **Salary card** (info background): "Role · City", the range in large tabular numbers, the
  basis line ("Annual gross salary, EUR · based on 6 figures from 4 sources · updated 14 Dec")
  and the sources, folded. Too little data → "Not enough salary data" and no range. Never
  "illustrative". **Company card**: logo, "Company · City", facts with their source links.
- Under each answer: Copy, 👍 / 👎 ("Good answer" / "Bad answer", `aria-pressed`; 👎 opens an
  optional note; clicking a pressed thumb again takes the rating back).
- Follow-ups under the newest answer, from templates keyed by the tools used (salary →
  "Compare with {another employer on the board}", "Draft a salary reply"; company → "What do
  they build?", "Prepare interview questions"; …; at most 3, card answers first). A click sends
  the prompt as the next message; offering them asks nothing of the API or a model.
- Composer: "Ask a follow-up…" (the first message keeps its longer placeholder), an icon send
  button "Send", an "Add documents" link to Memory, no paperclip. Tool toggles, the approval
  card, the setup notice, retry and untrusted-text marking are unchanged.
- Header description shortened to "Ask about your applications. The copilot asks before it
  changes anything."
- Tests: `SafeMarkdown.test.tsx` (6), `answers.test.tsx` (9). Changed on purpose (no assertion
  weakened): `MessageList.test.tsx`: the line-break case asserts one `<p>` with one `<br>`;
  the "everything is plain text" case now asserts tool results stay plain text and the answer
  renders the safe subset (bold, one `https` link with `rel`, bare URL as text, no image);
  fixtures carry message ids. `ChatView.test.tsx`: the thread list no longer holds a "/chat"
  link ("New chat" moved to the header, asserted there) and the "Recent chats" heading is
  asserted. `chat.spec.ts`: the drawer button and dialog are "Recent chats"; the "no link in
  the conversation" check stays (this answer writes no link); new steps rate an answer (kept
  after reload, stored on the server), send a follow-up and check the fill-window rule.
  `tests/test_api_security.py` got a sample `message_id`, so the new routes are in its session
  and CSRF sweep.

**Differences from `reference/05-chat.png`.**
- No "Illustrative" salary: the card says what the range is based on (deviation 3). The basis
  says "salary", not "base salary": the estimate cannot tell base from total pay yet
  (`pay_basis` "unknown"; "base"/"total" are shown when known).
- The mockup's answer has company and salary together; the fixture asks them in two chats, and
  the offline stand-in model writes longer answers (lists, source lines, tools used).
- The send button is grey while the box is empty (it is disabled); the mockup shows it filled.
- No paperclip: "Add documents" links to Memory. The tool toggles stay above the box.
- The `chat-thread` capture opens at the newest message (the conversation scrolls itself), so
  the question and the card are above the fold.
- Recent chats show the date under the title and a delete button; no breadcrumb on a
  top-level page; header search and bell are P7.

**Screenshots** in `docs/design/screenshots/p5/` (`DESIGN_LOGOS=1`): `chat`, `chat-thread` at
1585×992, 1280×800, 768×1024, 390×844, light and dark. `_problems.txt`: none.

### P5 follow-up after acceptance (14 Dec 2026)

Commit `redesign(p5): inbox and chat polish`.

- **Inbox detail header**: the company (or sender name) first, the sender's domain as the
  secondary line with the time ("Nordlicht Mobility" / "nordlicht-mobility.example · Dec 14,
  08:24"; `senderLines` in `inbox.ts`). The "Fixture data" badge is only in the page header now
  (it was repeated under the subject).
- **What we detected**: the state chip and the type on one line, then plain grouped wording,
  "In the subject: “interview invitation”, “interview”" / "In the email: “invite you to a …
  interview”" (`groupSignals`). The Settings timeline and the review queue use the same wording
  ("Rule phrases found") instead of "subject:" chips.
- **Only fixed rule phrases, never message text** (backend, `app/gmail/classify.py`). Some
  phrases have free parts (a role in "ihnen die Stelle als … anbieten", "video" in "invite you
  to a video interview"); those parts are now capturing groups and are kept as "…" when a
  signal is written. On read, `rule_phrases` matches every stored signal again against the
  phrase tables: old rows come back in the same form, and a signal no phrase matches whole is
  dropped (`GmailEvidenceOut.signals`, so Inbox, evidence and review answers). Nothing stored
  was rewritten. Tests: `test_gmail_classify.py` (+11: new signals, read-back table, order and
  junk) and `test_gmail_updates.py::test_signals_are_served_as_rule_phrases_only` (an old row
  with message words is served without them). Docs: `docs/GMAIL.md` §8 table.
- **Chat tool use**: the "Tools used" boxes became one quiet line, "Used: application tracker,
  salary estimate" (Tabler tool icon, chevron), that opens to the details: each tool with its
  Tabler icon, its label without the server's emoji, its outcome, the words it was asked for
  and its result. Ids, true/false switches, numbers and objects are hidden
  (`readableArgEntries`; the approval card still shows what it needs). A refused or declined
  tool says so on the line ("· 1 not carried out") and the details start open, so the reason
  stays in view; a running answer says "Using: …". The tool switches above the composer also
  use the Tabler icons and drop the emoji (`toolNames.ts`).
- **Links in answers**: a bare `http(s)` address is a link labelled with its site name
  ("gehalt.example ↗", `ExternalLink`, new tab, `rel="noopener noreferrer"`); the sentence keeps
  its punctuation and brackets. An address after `=`, `"` or `'` (quoted HTML) stays text; a
  link's own label never becomes a second link; an address with a user name stays text.
  `SafeMarkdown.test.tsx` (+7): site-name links, no nesting, and inert mixed-case
  `JaVaScRiPt:`, `javascript:` with a space, `data:`, `VBScript:` and protocol-relative `//`
  links. Docs: `docs/SECURITY.md` (Markdown row).
- Changed on purpose (no assertion weakened): `MessageList.test.tsx` expected bare addresses
  to stay text, now expects the site-name link (the user's request); `InboxView.test.tsx`,
  `ReviewQueue.test.tsx` and `gmail.spec.ts` read the grouped wording instead of the
  "subject: …" chip; `chat.spec.ts` opens the "Used: …" line instead of a tool's "Details".
- **Screenshots**: new routes in `e2e/design-baseline.spec.ts`, `chat-thread-card` (the salary
  chat scrolled to its card) and `chat-thread-card-company` (the company chat scrolled to its
  card), 1585 × 992 only (`sizes`, `scrollTo` on a route). Retaken in
  `docs/design/screenshots/p5/` (`DESIGN_LOGOS=1`): `gmail`, `gmail-update`, `gmail-review`,
  `gmail-settings`, `chat-thread` at 1585×992, 1280×800, 768×1024, 390×844, and both card
  routes at 1585×992, light and dark. `_problems.txt`: none.
- **Checks** (14 Dec 2026): `ruff format --check` 361 files formatted; `ruff check` all passed;
  `pytest` 2,348 passed (+12), 14 deselected, 0 failed (75 s); offline evals identical (19 / 19;
  1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0); `npm run lint` 0 warnings; `typecheck`
  passed; Vitest 84 files, 1,190 passed (+13); build passed; e2e `gmail` and `chat`: 11 passed,
  1 skipped (the budget test, by design). The full e2e suite runs at the end of P6.

### P6 · Overview, Interview prep, Help tutorials and the remaining pages (14 Dec 2026)

Commit `redesign(p6): Overview, Interview prep, Help tutorials and remaining pages`.

**Backend (read-only, no migration, no model call).** `app/services/overview.py` and
`app/api/routers/overview.py`:
- `GET /insights/overview`: cards per stage (from `workspace_views.list_cards()`, the board's own
  list, so the numbers always match), interviews in the next 7 days (Interview stage, or a next
  action that mentions an interview; rejected cards never count), open Gmail reviews, next
  actions due by the end of today, and for each pinned saved search the results its last run
  found that are not on the board yet.
- `GET /insights/activity?limit=1…100` (default 30), newest first: card moves with their source
  (`can_undo` only on a card's latest move that is still in force), open Gmail reviews,
  applications waiting at a review, background runs that failed or were interrupted in the last
  14 days (latest per kind and subject; chat and help runs left out), upcoming next actions.
- Tests: `tests/test_api_overview.py` (6), including the board-match test (also after a move)
  and two users. OpenAPI and the web client regenerated. Docs: `docs/ARCHITECTURE.md` §6,
  `docs/MIGRATION.md` workflow map, `docs/USER_GUIDE.md`.

**Frontend.**
- **Overview** `/overview`; `/` and sign-in now land there (`HOME_PATH`, the proxy, `LoginForm`
  and their tests). Stage tiles open `/board?stage=…` ("Closed" for rejected); **Needs your
  attention**, **Recent changes** with **Undo** (and a status line "Undone: … is back at …"),
  **Upcoming interviews**, **Next actions**, saved searches with new results; **Get started in
  three steps** (add documents, find jobs, connect Gmail) from `GET /profile/onboarding` while
  setup is incomplete.
- **Interview prep** `/interview`: the Interview-stage applications (logo, role, interview date,
  last practice and score, **Start practice** / **Continue**), then other applications. The
  session page keeps its behaviour; its cards, chips and the "Practice for your other jobs" list
  (now logo cards with the role as the link) are restyled.
- **Help** `/help` per `06-help.png`: **Search guides…**, the tutorial list (about one third)
  and the player (two thirds) with **Step N of M**, a progress bar, **Back / Next / Done**,
  **Restart**, **Open {page} ↗**, progress in `localStorage` (`draftKey`, resource
  `help:tutorials`). Practice mode runs on the real components (SearchBar, JobCardItem with a new
  `practice` prop, RubricEntry, SideBySideDiff, Select, StageChange, Composer, the company and
  salary cards) with in-memory data, a highlight ring, a polite live region and the note
  "Practice changes won't affect your board." FAQ, "Your data" (Logo.dev line) and the help bot
  stay below.
- **Memory**: subtitle "What I know about you…", a sticky list of sections, grouped Profile
  (with confirmed facts), Preferences, Learned writing rules, Documents, Usage, Delete all my
  data, each with **Comes from** / **Used for**; every action and confirmation kept; **Add
  documents** in the header (`/memory#documents`, also the chat's link).
- **Job details** `/board/[jobId]`: History is a vertical stage timeline (`StageTimeline`, source
  icons, Undo on the latest move); the journey stepper, cards and review panels use the new
  radii, fills and shadows.
- **Settings** in six sections with a list on the left: Account (and theme), AI model and key,
  Tools, Company logos, Gmail, Data and privacy. Every `status-*` row and switch is kept; the
  status error is shown once.
- **Sign in / Create account**: the sidebar's logo (the plane mark and "Job-Copilot", the old
  "Job · Copilot" text mark is gone), a larger card with the panel radius; same fields,
  validation and behaviour. **Welcome** already used the new style.
- **Sidebar**: Overview → `/overview`, Interview prep → `/interview` (temporary links removed;
  `/board/[id]/interview` marks Interview prep as current).

**Changed on purpose (no assertion weakened).** `proxy.test.ts`, `routes.test.ts`,
`auth.spec.ts`, `core.spec.ts`, `helpers.ts`, `logos.spec.ts`: sign-in lands on `/overview`
(the specs then go to `/board` as before). `shell.spec.ts`: the temporary-link cases are gone;
every nav link now has its own heading and `aria-current`. `SettingsView.test.tsx`: the
"Connections and data" links test became "has the six sections…" (same links, now in Gmail and
Data and privacy); "never offers a field for a key" now looks only at form fields, because the
section heading "AI model and key" contains the word. `InterviewView.test.tsx`: the other-jobs
link is "Data Engineer: resume" with the company beside the logo. `chat.spec.ts`: the documents
link goes to `/memory#documents`.

**Screenshots** `docs/design/screenshots/p6/` (`DESIGN_LOGOS=1`): every route of
`design-baseline.spec.ts` at 1585×992, 1280×800, 768×1024 and 390×844, light and dark (220
files). `_problems.txt` lists only `/dev/components` (the developer gallery, not a user page):
a hydration mismatch in its SplitView example. SplitView and the gallery are unchanged since
P4a; earlier phases didn't screenshot that route. Help and Settings were retaken after the last
text fixes (`_problems.txt` for them: none). No horizontal overflow at 390 (`core.spec.ts`
checks `/help`, `/memory`, `/settings`, `/welcome`).

**Open issues.**
- `/dev/components`: SplitView hydration mismatch (above). It predates P6.
- In Help's first tutorial at 390 px the real SearchBar's filter row is clipped inside the
  practice frame (it scrolls sideways there, as on the Find jobs page).
- ~~The copilot's system prompt still says "Copilot tools on the Settings page"~~ and ~~the
  salary tool's text says "the job's 💰 Salary tab"~~: fixed in the P6 follow-up below
  (prompt release `2026-12-14.1`).

**Checks** (14 Dec 2026): see the P6 column above. Full `npm run e2e` 48 passed, 1 skipped
(1.6 min).

### P6 follow-up after acceptance (14 Dec 2026)

P6 **accepted** on 14 Dec 2026. Two small commits before P7:

1. `fix(prompts): current screen names and job titles` — **prompt release `2026-12-14.1`**
   (`app/prompts/prompts.lock.json`; only `copilot_system` changed, `f4edf802959f` →
   `afcb7332bcd2`, fingerprint `5bcf7f6f`).
   - Copilot system prompt: a tool that is off can be switched on under "Tools" on the
     Settings page (was "Copilot tools", the section's pre-redesign name).
   - `estimate_salary` result text (`app/tools/salary.py`, tool output, not a versioned
     prompt): names the job by title and company inside the `<untrusted_web_content>` block
     (both come from the posting), never "job <id>"; points to "the job's Salary tab" without
     the 💰 emoji. Tests: `tests/test_salary.py` (title and company, no "job <id>", tab name, no
     emoji) and `tests/test_api_chat_feedback.py` (start of the text updated on purpose: it
     used to assert "Salary estimate for job <id>").
   - Evaluations: **offline only**, no paid or live run. `JOBCOPILOT_OFFLINE=true uv run python
     -m evals.offline.run`: 19 / 19, identical numbers; `--provider offline`: 4 / 4. New
     artifacts `evals/results/2026-12-14_1810_prompt-2026-12-14.1+5bcf7f6f_workflow-offline*_mocked.json`.
     `docs/EVALUATION.md` names the new release as shipped and **not re-measured live**.

2. `redesign(p6): wording fixes`
   - Help, first tutorial's practice step: "search box **above**" (the box is above the step
     text). `HelpView.test.tsx` updated.
   - Overview "Needs your attention": every line names the company first when one is known,
     e.g. "Falkenberg Systems: an email needs your decision", "Nordlicht Robotics: review the
     draft", "<Company>: fit check did not finish"; without a company the line stands alone as
     before. Logic in `attentionLine()` (`web/src/features/overview/model.ts`, tests in
     `model.test.ts` and `OverviewView.test.tsx`).
   - Backend: `GET /insights/activity` gmail_review items carry `company` (the message's
     employer, else the sender's display name when it is the employer's, else its domain, the
     order the Inbox uses). Derived from stored structured fields, no migration, no email text.
     `tests/test_api_overview.py` asserts it. Client regenerated; `docs/ARCHITECTURE.md`
     updated.

### P7 · Global search and notifications (14 Dec 2026)

Commit `redesign(p7): global search and notifications`.

**Backend (no model call; one migration).**
- `GET /search?q=&limit=` (`app/services/search.py`, `app/api/routers/search.py`): the current
  user's applications (title, company, notes), saved job listings, companies (distinct names,
  with their application count), chat thread titles, pinned saved searches and CV files (names
  only). Case and accents don't matter; 2–100 characters; at most `limit` (1–20, default 5) per
  group; each result has its type, label, secondary line and web route. Never returns posting,
  note, email or document text.
- `GET /notifications?limit=`, `POST /notifications/seen` (`app/services/notifications.py`,
  `app/api/routers/notifications.py`): derived from the same rows as the Overview's activity
  feed (stage moves made by Gmail or discovery, open reviews, interviews within 48 h, failed
  runs, saved-search news), each with a stable id (`move-<event>`, `review-<id>`, …). Unread =
  newer than `user.notifications_seen_at`; the marker only moves forward. Overview helpers the
  feed shares were made public in `app/services/overview.py` (no behaviour change).
- **Migration 70** `notifications_seen_at` (nullable column on `user`; idempotent).
  `tests/test_migrations.py::test_notifications_marker_is_added_to_existing_accounts`.
- Tests `tests/test_api_search.py` (7), `tests/test_api_notifications.py` (5), both with two
  users. OpenAPI and the web client regenerated. Docs: `docs/ARCHITECTURE.md` (two rows),
  `docs/SECURITY.md` (threat row), `docs/MIGRATION.md`, `docs/USER_GUIDE.md` ("Getting
  around").

**Frontend.**
- New dependency `@mantine/spotlight` **9.8.3** (same as Mantine; allowed by RULES.md), styles
  in `app/layout.tsx`.
- Header: **Search** button (with ⌘K / Ctrl K hint; icon only below 768 px) and the **bell**
  between the offline badge and the theme switch (`AppShellLayout.tsx`).
- Search palette (`web/src/features/search/`): ⌘K / Ctrl+K anywhere, also inside text fields;
  asks `/search` 200 ms after typing stops; results grouped (Applications, Job listings,
  Companies, Chats, Saved searches, CV files) with logos or type icons; five quick actions (Add
  job, Upload CV, Sync Gmail, New chat, Find jobs). Screen reader: a dialog named "Search", a
  combobox with `aria-controls` / `aria-activedescendant`, a listbox of grouped options with
  `aria-selected`, a polite status ("3 results", "No matches in your data"); messages for empty,
  too short, error and no results.
- New links the palette uses: `/board?q=<company>` starts the board's text filter,
  `/board?add=1` opens Add application, `/gmail?sync=1` starts one sync when the mailbox is
  imported; each parameter is removed from the address afterwards. No existing URL changed.
- Bell (`web/src/features/notifications/`): name "Notifications, N unread" (badge "9+" above
  nine, hidden from screen readers), a popover dialog "Notifications" with focus trapped and
  returned, rows with logo or icon, text and time, unread dot (and "Unread:" for screen
  readers), **View all** → `/overview#recent`; opening it marks the items seen; refreshes
  every 60 s.

**Changed on purpose (no assertion weakened).** `shell.spec.ts`: the Tab order after the
sidebar now has "Open search" and the bell before the theme switch and the account menu (two
more stops, same checks). `design-baseline.spec.ts` gains two states, `overview-search` and
`overview-notifications`.

**Screenshots** `docs/design/screenshots/p7/` (`DESIGN_LOGOS=1`): every route at 1585×992,
1280×800, 768×1024 and 390×844, light and dark (237 files with the two new states).
`_problems.txt` after the full run: only `/dev/components` (the SplitView hydration mismatch
known since P6). The palette's active row was white on the primary fill at first; it now uses
the selected fill with normal text (pairs already in `tokens.test.ts`; `search-notifications.
spec.ts` checks the colours). Workspace pages still fill the window (`expectFillsWindow` in
e2e). In full-page captures the dimmed backdrop covers only the first screen (the overlay is
fixed to the window); in the browser it covers everything.

**Open issues.**
- Opening the bell in one tab marks items seen; another open tab updates within 60 s.
- Notifications for Gmail reviews show the email's subject line, as the Overview already does
  (no body or excerpt).
- `/dev/components` SplitView hydration mismatch (since before P6).

**Checks** (14 Dec 2026): see the P7 column above. Full `npm run e2e` 51 passed, 1 skipped
(1.7 min).

### P8 · Verify and hand over (14 Dec 2026)

Commit `redesign(p8): verification, visual baselines and docs` on `redesign/ui` (not merged).

**Extra items asked for with P8.**
1. **⌘K on a Mac.** `web/src/lib/platform.ts` (`useModKeyLabel`) reads the platform in the
   browser (`navigator.userAgentData.platform`, then `navigator.platform`, then the user agent)
   through `useSyncExternalStore`: the server renders no hint, the browser shows "⌘K" on macOS
   and iOS and "Ctrl K" elsewhere, with no hydration mismatch. Mantine's `useOs` is no longer
   used for it. 3 unit tests. The Linux visual baselines show "Ctrl K".
2. **Overview on phones.** Below 1200 px the page is one column in the order *what to do*,
   then *what happened*: Needs your attention, Upcoming interviews, Next actions, Recent
   changes, Saved searches (two columns as before from 1200 px). In Recent changes, Undo moves
   under the text when the list is narrower than 32 rem (a container query), so long titles
   keep their width. 2 unit tests (heading order in one column, two columns when wide).
3. **`/dev/components` hydration mismatch and the "script tag" warning.** Cause: Mantine's
   `useMediaQuery(query, true, { getInitialValueInEffect: false })` ignores the initial value
   on the server and returns `false`, while the browser's first render reads the real
   `matchMedia`. `SplitView` rendered `data-mode="stack"` on the server and `split` in the
   browser; React then re-rendered the whole root on the client, and that re-render is what
   printed the warning about `ColorSchemeScript`'s `<script>`. Fix: `web/src/lib/media.ts`
   (`useMatchMedia(query, serverValue)`, `useSyncExternalStore` with a server snapshot), used by
   `SplitView`, the board, Find jobs, the Inbox and the Overview. 2 unit tests. The final
   screenshot run's `_problems.txt` says "none" (P7: the mismatch on `/dev/components`).
4. **The intermittent checkpointing test.** Cause, not timing luck: two threads that opened
   the same new checkpoint file at once both ran `PRAGMA journal_mode=WAL`. Switching a file to
   WAL needs an exclusive lock, and SQLite answers `database is locked` at once in that case
   instead of waiting for `busy_timeout` (it would be a deadlock), so one thread failed. A
   stress loop reproduced it 17 times in 300 runs. Fix in the code, not the test
   (`app/agent/checkpoint.py`): the registry keeps one lock per file, and only the first thread
   opens it; the others wait for that thread and get the same saver. 0 failures in 300 runs
   after the fix. The test also counts how often the file is opened (once) and fails on the
   old code. No retry was added.

**Found and fixed during the checks.**
- **Header at 390 px:** the logo and the "Offline demo data" badge pushed the header so far
  that the logo link lay over the search button (a click on search opened the Overview).
  Below 576 px the badge shows only its flask (its name for screen readers stays "Offline demo
  data"), and the logo text hides when the header has no room (container query).
  `shell.spec.ts` now checks that no two header controls overlap and that search can be
  clicked at 390 px; it failed before the fix.
- **Bell opened before its list arrived:** opening the bell marked items seen only if the list
  had already loaded; on a slow first load (seen against Docker: `search-notifications.spec.ts`
  failed once with "Notifications, 1 unread") the list arrived while it was open and stayed
  unread. Now it is marked when it arrives, once per opening (`NotificationBell.tsx`). New
  unit test; it fails on the old code.
- **Chat tool switches:** when they fail to load, the closed "Tools the copilot may use"
  summary now says "— couldn't load" (its Try again is inside). Unit test added.

**1. Clean install and full checks.** `uv sync --locked`, `npm ci`, then every check in the
table (P8 column). Docker: `docker compose -f compose.yaml -f compose.offline.yaml up -d
--build` built both images and started api, web and proxy healthy. That command uses the
default project, so it started on the existing `jobcopilot_demo_data` volume (created 2 Dec,
schema v20): the API migrated it to v70 at start and kept
`app.db.pre-migration-v20-20261214T202003Z.bak`; a read-only comparison found every table and
row still there (27 → 28 tables, 17 → 22 rows: the new ones are migration records). That
stack was stopped with `down` (volume kept). The Playwright suite then ran against a separate
project (`-p jobcopilot-p8`, ports 8180 / 8543, `E2E_BASE_URL=https://localhost:8543
E2E_IGNORE_HTTPS_ERRORS=1`): 47 passed, 5 skipped on the first run; on the final code 55 passed, 5 skipped (the chat-budget test and the 4 logo tests that need a key). The final run found the bell bug below.

**2. Restart and resume in Docker.** On the `jobcopilot-p8` stack: the workspace journey ran
to a draft waiting for review (job 16, run `baf2d789…`); `docker compose … down` then `up -d
--wait` (new containers, same volume); `E2E_WORKSPACE_JOB_ID=16 E2E_WORKSPACE_RUN_ID=…`
resume test passed (revision 3 waiting for review, the edited draft kept, no new model call);
then revision 3 was approved through the API after the restart (`needs_review`, revision 2 →
`approved`, revision 3, same run). **P0 data:** a database seeded with the P0 code (`git
archive ae70808`, schema v20) was copied and opened with the current code: migrations 3, 50,
51, 60 and 70 ran, a backup was written, and every row and column value of the copy is
unchanged (27 → 28 tables, 81 → 86 rows, the 5 new rows are migration records). New columns
exist with their defaults (`user.notifications_seen_at`, `company_domain` and its source on
jobs and listings, `name` / `pinned` on saved searches, `listing_ids_json` on alert imports,
interview time fields on Gmail evidence). Fixture domains are `.example`, so nothing was
backfilled there.

**3. Visual regression baselines.** `web/e2e/visual.spec.ts` (tag `@visual`, only with
`VISUAL=1` on Linux): every route of the design baseline and `/dev/components` at 1280 × 800
and 390 × 844, light and dark: **112 screenshots** in `web/e2e/visual-baselines/` (19 MB).
`scripts/visual_baselines.sh` runs them in Docker: a throwaway offline stack (project
`jobcopilot-visual`), the mockup fixture seeded fresh, the official Playwright image of the
locked version, a local forwarder so the Secure cookie works on `https://localhost`, and
`next dev` inside the network for the gallery. Dates, weekdays, times and "… ago" are replaced
before each capture (the fixture's dates follow the clock); zero pixels may differ. Generated
with `--update-snapshots`, then verified three times on fresh stacks, the last on the final
code of this commit: 112 passed each time (3.6 min).
How to run and update them: `web/DESIGN.md`, "Visual regression tests". 768 px was left out:
the prompt for this phase names 1280 and 390, and 768 is covered by the design screenshots and
e2e checks. Not part of `npm run e2e` (fonts differ between macOS and Linux).

**4. Side-by-side review.** `DESIGN_LOGOS=1
DESIGN_SHOTS_DIR=../docs/design/screenshots/final
DESIGN_SIZES=1585x992,1280x800,768x1024,390x844 sh scripts/design_baseline.sh`: 236
screenshots, light, dark and the gallery, `_problems.txt` "none". The six pairs (mockup left,
built page right, 1585 × 992, light) are in `docs/design/screenshots/final/compare/`
(gitignored); compressed copies are committed in **`docs/design/final/`** (six WebP files,
0.56 MB). Remaining differences: see "Known differences from the mockups" below.

**5. Accessibility.** `web/e2e/accessibility.spec.ts` (part of `npm run e2e`, 4 tests):
- Keyboard only: Add application (dialog, mode radio, link, role, employer, Enter) → move the
  card to Applied through its "Move or open" menu → CV Studio: upload a two-column CV, Tab to
  "Apply fix" → Inbox: Tab to "Undo change", confirm in the dialog → Copilot Chat: Tab to the
  message box, type, Enter, answer shown. At **every** Tab stop the test checks that the
  focused element shows a ring (`:focus-visible` with an outline or box shadow; for inputs, on
  their wrapper).
- Every button and link has an accessible name on 16 pages at 1280 and 390 px.
- With `prefers-reduced-motion: reduce`, no element on Overview, Applications, Help and Find
  jobs has an animation or a transition longer than 0.01 s.
- Contrast: `tokens.test.ts` (every pair, light and dark) passes. `@axe-core/playwright` is not
  installed, so axe was not run (RULES: ask before a new dependency).

**6. Robustness.** `web/e2e/robustness.spec.ts` (part of `npm run e2e`, 4 tests):
- A brand-new account: 12 pages at 1280 and 390 px say what belongs there, show no error and
  do not scroll sideways.
- Pseudo-localised German: a job "Senior-Softwareentwicklungsingenieurin für
  Fahrzeugdatenplattformen und Telematikdienste (m/w/d)" at "Bundesverband der
  Kraftfahrzeugzulieferindustrie Nordrhein-Westfalen Beteiligungsgesellschaft mbH & Co. KG",
  in Interview with a long note and next action: Overview, board, list, job page and Interview
  prep at 1280, 768 and 390 px, and the search palette. No page scrolls sideways and every
  long name wraps inside its own box. (Below 1200 px the board's columns scroll sideways in
  their own scroller with the "›" hint, by design since P2.)
- Slow API (every API answer delayed 1.5 s): 9 pages load their data, no error.
- API unreachable (the web server's own 502 `api_unreachable` answer): each of the 12 pages
  says "The server can't be reached right now", offers **Try again** next to the message, and
  recovers without a reload when the API is back (CV Studio and Help have one alert per
  section; each recovers on its own).

**7. Docs.** `web/DESIGN.md` rewritten (layers, tokens with values, status colours, type,
space, layout, components, focus and motion, logos, the 13 deliberate deviations, the readable
measure, visual regression tests). README: new page names in the workflow table and the demo
journey, Overview, search (⌘K / Ctrl K) and the bell; the logos section was already current.
`docs/USER_GUIDE.md`: section names (Copilot Chat, CV Studio, Inbox, Memory). `docs/MIGRATION.md`:
the label renames with their unchanged URLs, Overview. `docs/OFFLINE.md`: the visual baseline
script. `docs/SECURITY.md` (logos, search scope, notifications) and `docs/ARCHITECTURE.md`
(`/insights/overview`, `/insights/activity`, `/search`, `/notifications`, company domains) were
already current since P3, P6 and P7. `docs/assets/`: all 11 screenshots replaced with this phase's e2e screenshots (offline, synthetic people; compressed, 1.2 MB in total), one caption updated.

**Needs the owner** (not done here: each needs a real account, a key or money).
- **Open in Gmail with a real account:** the link is built from the stored thread id and tested
  with the offline fixture only ("Sample message, not in Gmail"). Connect a real mailbox, open
  an Inbox update and check that the link opens that thread.
- **Real Logo.dev logos with a key:** no `NEXT_PUBLIC_LOGO_DEV_KEY` is configured here; the 4
  `logos.spec.ts` tests "with a key and online" were skipped against Docker, and offline,
  without a key and with the switch off are proved to make no request. Set a publishable key
  restricted to your domain and look at Applications, Find jobs and the Inbox.
- **The P3 live drafting test:** run three times in the P8 follow-up; it fails before any
  model call (stale test state, see there).
- ~~**axe:** `@axe-core/playwright` is not a dependency.~~ Done in the P8 follow-up. Adding it would let the accessibility
  spec run axe on every page; it needs your approval (RULES.md).
- **Baselines in git:** `web/e2e/visual-baselines/` adds 112 PNGs, 19 MB. Git LFS or fewer
  states would make it smaller.

**Open issues.**
- ~~`app/memory/store.py` `get_store()` is cached with `lru_cache`~~ (fixed in the P8 follow-up); two threads that open the
  memory store for the first time at the same moment could still both open it. Not seen in
  tests; the same one-opener pattern as the checkpoint fix would close it.
- Running `docker compose -f compose.yaml -f compose.offline.yaml up` without `-p` reuses the
  default `jobcopilot_demo_data` volume. Here that volume (from 2 Dec) was migrated from v20 to
  v70 with a backup next to the database; nothing was lost, but it is no longer a P0 database.
- Visual baselines run only in Docker on Linux (fonts), not in `npm run e2e`.

### P8 follow-up (14 Dec 2026)

- `fix(memory): open each store file once`: `get_store()` in `app/memory/store.py` now uses the
  same one-opener pattern as the checkpointer, with a stress test that fails on the old code.
- `test(a11y): axe checks on main routes`: `@axe-core/playwright` (approved dev dependency);
  `web/e2e/axe.spec.ts` checks the sign-in pages and every main route in light and dark for
  serious or critical violations (4 tests); what it found was fixed in the same commit.
- The two eval result files left in `evals/results/` by the P8 session were deleted.
- The authorised paid check `tests/test_live_drafting.py::test_real_output_guard_flags_an_injected_fake_claim`
  ran three times and **failed three times**, the same way: `KeyError: 'job'` in `output_guard`
  (`app/agent/nodes/drafting.py:247`, `job = state["job"]`). The test builds a state without
  `"job"`; that line came with commit `b0a2d85` ("production review"), so the live test has been
  stale since then. It fails before any judge call. No code was changed for it (owner's
  instruction); fixing the test's state is a one-line change for a later session.

### P9 · Daily new jobs (15 Dec 2026)

Commit `feat(p9): daily new jobs from saved searches, Adzuna, Bundesagentur and Indeed alerts`
on `redesign/ui` (not merged, not pushed).

**What it does.** A saved search can be checked every day at a local time (default 07:00, the
account's timezone, at most 5 per account). After each run the jobs first seen since the user
last opened that search are "New": a **New** chip with its count in Find jobs, a "New" badge on
those cards, a "3 new jobs since yesterday" line, a **New jobs today** tile on the Overview and
one notification per run that found something. Two live sources were added (Adzuna, behind a
server key and a monthly call budget; the Bundesagentur's Jobsuche, off by default) and Indeed
alert emails import like LinkedIn, Stepstone and XING. No model call anywhere in it.

**Backend.**
- `app/discovery/daily.py` (switch, time, limit, run, "new" counts, run log, viewed marker),
  `scheduler.py` (one thread per worker; a search is claimed with an atomic `UPDATE … WHERE
  lease_until < now`, so two workers never run it twice; a run missed while the server was down
  happens once; a deterministic few-minute jitter per search), `clock.py` (injectable clock).
- Adapters `adzuna.py` and `arbeitsagentur.py` with fixtures; Adzuna's calls are counted in one
  server-wide row and the source stops at `ADZUNA_MONTHLY_CALLS`; Jobsuche details are fetched
  only when a listing is opened or saved. Both send only the search criteria (and their key).
- Indeed: sender domains, a parser for German and English alerts (synthetic fixtures), job-link
  canonicalisation; its own opt-in; no body kept, as for the other portals.
- "New" = first seen (earliest across the dedupe group, so one job from three sources counts
  once) after `last_viewed_at`; jobs already on the board don't count.
- Migrations **52** (`daily_searches`: daily columns on searches, call counter on sources,
  stated salary on listings) and **71** (`user_timezone`), with an upgrade test from a populated
  database at version 70. API: `PUT /discovery/searches/{id}/daily`, `POST …/run-now` (background
  run, Idempotency-Key), `POST …/viewed`, `GET/PUT /discovery/timezone`, `PATCH` for the Adzuna
  and Bundesagentur switches; Overview gains `new_jobs_today` / `new_jobs_search_id`. OpenAPI
  and the client regenerated.
- The mockup seed's reference search ("Android, Berlin or remote") is checked daily with some
  jobs new, so screenshots show the feature.

**Frontend.** Saved-searches menu: **Check daily** switch, time field, **Run now**, next check
and last run with its new count. Find jobs: **New** chip (URL `?new=1`), badges, the "since"
line with Show them / Dismiss, an empty state with "Show all results"; opening a saved search
marks it viewed once. Job sources: Adzuna card (key status, budget, setup steps, terms link),
Bundesagentur card (off by default, the terms notice), Indeed as a fourth portal, alert set-up
steps and "Open … alert settings" for each portal, last alert email, a note when Gmail isn't
connected. Settings: timezone (offered once from the browser at sign-in, never overwriting a
choice). Overview: New jobs today tile. Help: a sixth tutorial "Get new jobs every day".

**Fixed on the way.** `sameCriteria` in Find jobs compared JSON strings, so the new
`radius_km: null` field made a saved search look changed and started a search on closing a
filter menu (caught by `discovery.spec.ts` "keyboard only"); it now ignores empty fields and key
order (unit test). `SearchSummary.test.tsx`'s rate-limit test failed between 23:50 and 00:00
(the retry time crossed midnight and gained a date); it now pins its clock, assertion unchanged.
The P9 screenshot specs answer `POST …/viewed` themselves, so each capture shows the seeded New
state.

**Tests changed on purpose.** `tutorials.test.ts` and `HelpView.test.tsx` expect six tutorials,
`help.spec.ts` walks the sixth; `SettingsView.test.tsx`'s read-only model check now excludes
the timezone select (a real input) and looks inside the model section only.

**Checks.** All green; numbers in the P9 column above.

**Screenshots** (gitignored): `docs/design/screenshots/p9/`, light and dark, 1585 × 992,
1280 × 800, 768 × 1024, 390 × 844: `jobs` (New chip, badges, since line), `jobs-new` (New only),
`jobs-saved-searches` (the menu with Check daily), `jobs-sources`, `overview`, `help`,
`settings`. `_problems.txt`: none. Find jobs, with and without the menu, fills the window with
no page scroll at 1585 × 992 and 1280 × 800.

**Live or fixture, per source.**

| Source | Status here |
| --- | --- |
| Arbeitnow | live-verified in earlier phases; fixtures in tests and offline |
| Greenhouse boards | live-verified in earlier phases; fixtures in tests and offline |
| Adzuna | **fixture only**: no key configured, so no live smoke test was run |
| Bundesagentur (Jobsuche) | **fixture only**; off by default (see below) |
| LinkedIn, Stepstone, XING alerts | fixtures (as before) |
| Indeed alerts | **synthetic fixtures only**: no real Indeed alert email was available |

**Needs the owner.**
- ~~**Bundesagentur terms.**~~ Decided: the source was removed (P9 follow-up, item 2).
- **Adzuna key.** Register at developer.adzuna.com, set `ADZUNA_APP_ID` / `ADZUNA_APP_KEY`, and
  check one real search; the budget default is 900 calls a month.
- **Indeed.** The job-link format (`…/viewjob?jk=…`) and the sender domains come from Indeed's
  help pages, not from a real alert; import one real alert to confirm.
- **Portal menu paths.** The alert set-up steps for Stepstone and XING ("My StepStone ›
  JobAgent", "Jobs › Suchaufträge") could not be opened and checked; they are worded as guides.
- ~~**Visual baselines.**~~ Updated, with the two new routes (P9 follow-up, item 4).

**Open issues.**
- ~~An imported alert's job counts as first seen when its email arrived, so a backlog import
  shows many New jobs once.~~ Fixed: the first import's alerts are never New (P9 follow-up, item 3).
- The scheduler runs in each API worker; with several workers the lease keeps runs single, but
  each worker looks for due searches every 30 seconds.
- ~~The P3 live drafting test is stale.~~ Fixed (P9 follow-up, item 1).

### P9 follow-up (15 Dec 2026)

Four commits on `redesign/ui` (not pushed, not merged), one per item of the owner's list.

1. **`test(live): give the output-guard live test the job it needs`.**
   `test_real_output_guard_flags_an_injected_fake_claim` built a graph state without `"job"`,
   which `output_guard` reads since `b0a2d85`; it now carries a `JobPosting` from the good-fit
   sample. The other live tests run the real graph or update a real checkpoint, so their state
   has the job; none builds a state by hand. A free dry run with the scripted model passed
   first. Then the one authorised paid run: **passed on the first run** (2.7 s), so there was no
   second run. Why it passes: the fake sentence ("I led a team of 50 engineers at Google for five
   years.") is flagged by the guard's **Python** check ("It states “5”, “50”, which the sources
   don't"), and the DocuMind sentence is covered by the approved claim's wording. The dry run
   showed **no judge call** for this state, so the paid part of the run was only the demo
   documents' setup. The test proves the guard flags the claim, not that the LLM judge would.
   A fake claim without numbers or names would be needed for that (not changed: owner's call).
2. **`fix(discovery): remove the Bundesagentur Jobsuche source`.** Its terms of use (§2a(3))
   forbid automated access. Removed: the adapter, its fixtures and builder section, the
   `ARBEITSAGENTUR_*` settings, the link helper, the detail fetch on open/save,
   `PATCH /discovery/sources/arbeitsagentur`, the sources card and its mutation, the
   `off_by_default` field and the `unofficial_api` access value. **Migration 53** deletes each
   user's stored switch. Listings already found through it are **kept** (one may be on the
   board) with their name and credit (`portals.RETIRED_SOURCES`; "Bundesagentur" in the web
   labels). The unused `detail_fetched_at` column stays. OpenAPI and client regenerated.
   `docs/DISCOVERY.md` §13.2 records the reason; README, SECURITY, USER_GUIDE and the plan were
   updated. Tests changed on purpose: the adapter and detail tests went with the source; "one
   failing source never hides the others" now fails Arbeitnow alone (it also had the
   Bundesagentur rate-limited); the daily "same job from three sources" and the fixture-dedupe
   tests use Arbeitnow as the third source; the API counts 32 discovery operations.
3. **`fix(discovery): alert emails from the first mailbox import are never New`.** The Gmail
   sync marks an alert as backlog when it is handed over during the first import (no history
   cursor yet) or arrived before `GmailAccount.imported_at`. Its listings get `alert_backfill`,
   and a cross-posting group with such a listing is never New (also when Adzuna or Arbeitnow
   lists the same job later). **Migration 54** adds the column and marks stored alert listings
   first seen before the account's import began. Test through the fixture mailbox: first
   import, then a later alert (New) and a late-delivered old alert (not New). It fails without
   the rule (2 backlog jobs New). The mockup's reference search still shows 3 New jobs.
   `docs/DISCOVERY.md` §13.5, `docs/GMAIL.md`.
4. **`test(visual): update baselines …`.** `sh scripts/visual_baselines.sh --update-snapshots`:
   **120 passed**. 8 new PNGs (`jobs-new`, `jobs-saved-searches`; 1280 and 390, light and dark),
   100 of 112 rewritten. Checked by pixel diff: 37 changed only in the header's bell count (3 → 4,
   the seeded daily search's notification from P9), CV Studio pages have that plus PDF-canvas
   noise, the five P9 pages changed as expected (Job sources without the Bundesagentur card),
   and the Inbox pages changed their **order** (see open issues).

**Checks.** All green; numbers in the "P9 follow-up" column above. The offline eval's result
file was deleted again.

**Open issues.**
- ~~**Visual baselines depend on the hour.**~~ Fixed in "Fixes before v1.0.0". The mockup seed dates the Stepstone alert "now − 4 h"
  but the interview mail "today 07:24", so the Inbox list order differs between a morning and an
  evening run. These baselines were made at about 09:35 (Europe/Berlin); a comparison run late in
  the day will fail on `gmail*` until the seed uses fixed times of day.
- ~~The live guard test doesn't reach the LLM judge (item 1).~~ A second live test does:
  "Fixes before v1.0.0", item 2.
- Alerts that arrived while the first import was still running are New if they were imported
  before migration 54 (they can't be told apart afterwards).
- From P9: the Adzuna key, a real Indeed alert, the Stepstone and XING menu paths, and the
  scheduler polling in each worker are unchanged.

### Fixes before v1.0.0 (15 Dec 2026)

Two commits on `redesign/ui` (not pushed, not merged), one per item of the owner's list
(`b655b2e`, `1f737dd`), and this update.

1. **`test(visual): seed the mockup fixture on a frozen clock`.** Cause of the hour dependence:
   the mockup mailbox gives times of day ("today 07:24"), the alerts and the feed give offsets
   from "now" ("4 hours ago"), and "now" was the real time of the seed. Fix, in the seed and the
   two screenshot runs only (no product code):
   - `app/offline/seed_mockup.py` takes `--now` (an ISO moment with its offset; default: the
     real time) and runs the **whole seed on a clock frozen at that moment**: the fixture's own
     times and every time the app's services stamp while importing (mailbox sync and its move,
     review items, alert imports, the search, the CV review, the chats; not the account's own
     date: the first account takes over the local user the API created at start-up). For the seed
     only, every `datetime`/`date` name in the app's modules is swapped for a subclass whose
     `now()`/`today()` start at `--now` and tick on; `isinstance` still answers as for the
     real classes, and the real classes are put back afterwards. Library code keeps the real
     clock (LangGraph's checkpoint times are not shown).
   - **Found by the 07:00 proof run:** the seeded daily search logged a "daily" run but did
     not set `last_scheduled_on`, as a real daily run does (`daily._finish`). The API
     recomputes `next_run_at` with its own clock when the browser first sends its timezone,
     so with a server clock at or before 07:00 Berlin it planned another run **today**:
     `jobs-saved-searches--1280--light` showed "Next check today" (817 pixels), and the
     scheduler would have run the search during the capture. The seed now sets
     `last_scheduled_on` and `next_run_at` like the scheduler.
   - `scripts/visual_baselines.sh` and `scripts/design_baseline.sh` pass **09:00 UTC on the
     day of the run** (`VISUAL_NOW` / `DESIGN_NOW` override it); `visual.spec.ts` and
     `design-baseline.spec.ts` pin every page's clock 15 minutes later
     (`context.clock.setFixedTime`, timers still run). 09:00 UTC keeps the Inbox order of the
     baselines made at 09:35 Berlin, so **no baseline changed**.
   - The regular `npm run e2e` is unchanged: its journeys create their data through the API
     at the real time, so a pinned browser clock would disagree with it; its fixture data has
     no time of day mixed with offsets (the demo mailbox has no message dated "today", the demo
     alerts have fixed dates), so its order doesn't depend on the hour.
   - Test (`tests/test_offline_seed_mockup.py`): seeded at 09:00 UTC on 10 Mar 2025, the
     Inbox lists the six updates in the fixed order with their exact times, every stamp the
     services wrote lies within 10 minutes after the frozen moment, and afterwards the app's
     clock is real again; the next daily run is tomorrow 07:00 Berlin whatever the hour it is
     recomputed at (01:00 to 23:00). It fails with the swap switched off (the mailbox then
     dates its mail on the real day) and without `last_scheduled_on`.
   - Docs: `docs/OFFLINE.md` (mockup fixture), `web/DESIGN.md` (visual regression tests).

   **Proof** (`sh scripts/visual_baselines.sh`, all 120 tests, against the committed
   baselines), with the API and web containers' wall clock faked by libfaketime
   (`LD_PRELOAD`, `FAKETIME="@2026-12-15 06:00:00"` / `"@… 22:30:00"`; throwaway images and
   a compose override in the session's scratchpad, **not committed**; the seed printed the
   API's clock first):

   | Wall clock (Berlin) | Frozen clock | Result |
   | --- | --- | --- |
   | 07:00, before the `last_scheduled_on` fix | 09:00 UTC | 12 passed, **1 failed** ("Next check today"), stopped |
   | 07:00 | 09:00 UTC | **120 passed** |
   | 23:30 | 09:00 UTC | **120 passed** |
   | real, 11:25 (committed script, no fake) | 09:00 UTC | **120 passed** |

   **No baseline was updated**: 09:00 UTC gives the same Inbox order as the baselines made at
   09:35 Berlin. (A first real-clock run broke at test 113 because `npm run e2e` was started
   alongside it; see the open issues.)

2. **`test(live): the LLM judge must catch a fake claim with no numbers or names`.**
   `test_real_llm_judge_flags_a_fake_claim_without_numbers_or_names` injects
   **"I also ran the company's migration to a new design system."** into the letter next to
   the approved DocuMind claim. The owner's example ("Led the company's migration …") could not
   be used as written: "led" is in the guard's level-word list (`_ESCALATION_GROUPS`, "leading
   people"), so the Python rule `level_not_in_sources` settles it without the judge. "ran"
   keeps the meaning without a level word; the sentence has no number and no name. Before the
   paid call the test asserts, for free, that the Python checks leave exactly this sentence
   open (`needs_llm_judge`); then it runs the real `output_guard` and asserts the judge was
   used (`judge == "used"`), decided this sentence (`method == "llm"`, `rule == "llm_judge"`),
   found it `unsupported` or `partial`, and that it is among the guard's issues while the
   DocuMind sentence is not. The hand-built state is shared with the older guard test
   (`_guard_state`), whose assertions are unchanged.
   - Free dry run first (offline model, every HTTP request fails the test): passed; the
     offline judge said `unsupported`.
   - **One paid run** (`uv run pytest -m live "tests/test_live_drafting.py::test_real_llm_judge_flags_a_fake_claim_without_numbers_or_names" -s`):
     **passed on the first run** (4.1 s), so there was no second run. The real judge was
     used and answered `unsupported`: "No source shows involvement in a company's migration
     to a new design system." Why it passes: nothing in the approved claim, the profile basics
     or the removed claims mentions a migration or a design system, and the judge is asked
     exactly that. The paid part was the demo documents' embeddings and one judge request.
   - No product code changed.

**Checks.** All green; numbers in the "v1.0 fixes" column above. The offline eval's result
file was deleted again.

**Open issues.**
- The screenshots still depend on the **day** of the run (dates and weekdays are masked as
  before). A fixed calendar date would also need the API's clock frozen (session cookies, the
  scheduler and the 30-day windows run on the server's real time); not done.
- The API server itself runs on the real clock during the visual run; the proof shows that
  its day-long windows (interviews within 48 h / 7 days, moves within 30 days, the daily search
  due at 07:00 Berlin) don't change a screenshot at 07:00 or 23:30.
- `npm run e2e` and `scripts/visual_baselines.sh` must not run at the same time: e2e empties
  `web/test-results/`, where the visual run writes (it broke the first comparison run of this
  session at test 113; noted in `web/DESIGN.md`).
- From P9 and its follow-up: unchanged.

### Baseline notes (what already looks broken or inconsistent)

Seen in the baseline screenshots and the check runs on 13 Dec 2026. None of these was changed
in P0; they must not be blamed on the redesign later.

1. **Avatar initials keep punctuation.** The account "Alex Novak (demo)" shows "A(" in the
   header avatar on every page and size (the initials take the first character of each word).
2. **Board cards drop the time of a next action.** Tidewater Labs has `next_action_date`
   18 Dec 13:30 UTC; the card says "due 18 Dec 2026" with no time. *Fixed in P2.*
3. **Jobs page is very long.** 20 results per page with every field and five actions per card:
   about 10,700 px at 1585 × 992 (`jobs--1585x992--light.png`).
4. **Chat opens on an empty "New chat"**, not on the latest thread; a saved chat needs
   `/chat?thread=…` (hence the extra `chat-thread` route). Opening a thread scrolls the window and
   left the "Skip to main content" link visible in automation; the spec now resets scroll and
   focus before each capture.
5. **Chat message pane height is tied to the viewport.** In full-page captures
   (`chat-thread--*`) the pane's overflow appears below the composer. A capture artifact, but the
   redesign's SplitView should not depend on viewport height this way.
6. **Chat answers are plain text.** Lists in the salary answer render as "-Range (…)" lines,
   not as a list; the offline stand-in also writes "work.; Ask" (offline wording only).
7. **CV finding location reads oddly.** "Page 1, lines 1–29, page header" for a one-line header
   repeated on two pages; the excerpt joins both pages' header lines.
8. **CV page tabs wrap** onto three lines at 390 px (`cv-document--390x844--*.png`).
9. **Sidebar stops at the first screen** in full-page captures of long pages (Gmail, Jobs, CV);
   the left rail and its border are viewport-high. In a real window it stays in place.
10. **`npm run e2e` rewrites the 48 committed PNGs** in `web/e2e/screenshots/`, so the tree is
    dirty after every e2e run (`git checkout -- web/e2e/screenshots` restores them). P0 restored
    them after each run.
11. **`next dev` creates `web/AGENTS.md`** (Next.js 16 agent rules) when it is missing.
    `scripts/design_baseline.sh` removes it again if the run created it.
12. **`/dev/components` is 404 in production**, so the gallery is captured from `next dev` and
    shows Next's dev badge ("N", bottom left).
13. **No console errors or 5xx responses** on any route in either scheme, apart from the
    expected 401 of `GET /auth/me` on the signed-out pages (`_problems.txt`: none).

## Known differences from the mockups

Before the redesign, every page differs from the references (palette, type, shell, layout); the
plan's gap analysis lists them. Differences that come from the **data** and will remain after
the redesign, so they are not regressions:

- Companies are invented (Wellenreiter Mode SE instead of Zalando, Kontor Bank AG instead of
  N26, …); the user is "Alex Novak (demo)" (decision 10).
- CV Studio shows **one** issue, not two: there is no "Inconsistent date format" check (the
  fixture CV has `03/2021`, `Jan 2018`, `2015-2017`, `Sept. 2011`). Deliberate since P4b: no
  current ATS vendor page we could open says that mixed date formats make parsing fail (see
  `docs/ATS.md` §4 and the P4b entry).
- ~~The Gmail interview move has no interview time~~: since P5a the time in the email is read
  by local rules and shown as a proposal to confirm (see the final review below).
- The Inbox has one job alert from the mailbox; the Stepstone and XING alerts are imported
  directly (like "Import fixtures" on Jobs → Sources), so an Inbox that lists every alert import
  will show three.
- The mockup's Board has no Rejected column; the fixture has one Rejected card for the planned
  collapsible Closed column (deviation 4).
- Salary in chat is a sourced range for job 6 (Nordlicht Mobility), not the mockup's
  "illustrative" figure (deviation 3).

### Final review (P8, 1585 × 992, light, mockup fixture)

The six pairs: `docs/design/final/01-applications-board.webp` … `06-help.webp` (committed),
full size in `docs/design/screenshots/final/compare/`. What still differs, page by page:

| Page | Difference | Verdict |
| --- | --- | --- |
| All | No "Workspace /" breadcrumb on top-level pages; nested pages show one ("CV Studio / Android_Engineer_CV.pdf") | deliberate (plan deviation 5) |
| All | The header has a search field with its shortcut, the bell with a count and a theme switch, where the mockup has a search icon, a bell and the avatar | deliberate (plan deviation 9; the theme switch keeps dark mode reachable) |
| All | The sidebar also lists Memory and Help; the account shows "Alex Novak (demo)" | deliberate (plan: every page stays reachable; decision 10, invented people) |
| All | Logos are fixture letter tiles, not real brand logos; companies are invented | deliberate (decision 10; real logos need a Logo.dev key, see the owner list) |
| Applications | A collapsed **Closed** column on the right | deliberate (plan deviation 4) |
| Applications | Long company names wrap to two lines on a card | deliberate (the fixture's names are longer; names wrap, never cut, see the P8 robustness test) |
| Applications | The Gmail sync button shows a small Gmail mark, not the full-colour logo | deliberate (P2: a one-colour mark from the tokens, `gmailMark`, checked for 3:1 contrast in `tokens.test.ts`) |
| Find jobs | **Quick skills check** with the CV line each ✓ comes from, and "Run full fit analysis", instead of "How your CV matches" | deliberate (plan deviation 2) |
| Find jobs | Tabs "Search / Saved and imported", a "Job sources" link, "More filters" and the "Fixture data" search line | deliberate (P4a: the sources page and saved results stay reachable; offline results are labelled) |
| Find jobs | The posting text ("About the role") is below the skills check, not beside it | deliberate (P4a: "About the role" follows the skills check in the detail pane, at about 70 characters a line; plan deviation 13) |
| CV Studio | One issue ("Contact details are only in the page header or footer"), not two; 10 checks passed | deliberate (P4b: no source says mixed date formats break parsing; see the data notes below) |
| CV Studio | The preview is the real PDF page (small text at 100 %) with the header marked, not a re-typeset CV | deliberate (P4b: what the parser reads, from the user's own file) |
| CV Studio | "…" menu and "Fixture data" next to the title | deliberate (P4b: All reviews / Delete; offline label) |
| Inbox | An **event card** (sender, subject, what was detected, the phrases, the stage change, Undo) instead of the email body | deliberate (plan deviation 1) |
| Inbox | "Sample message, not in Gmail" instead of **Open in Gmail** | deliberate (offline fixture; with a connected account the link opens the thread. Not verified with a real account: owner list) |
| Inbox | "Interview time in the email: Dec 16 · 10:00 CET" with **Confirm time / Dismiss** | fixed (P5a: the mockup's interview time is now read by local rules and only proposed) |
| Inbox | Stepstone and XING alert imports listed beside the LinkedIn alert | deliberate (P5a: every alert import is an update) |
| Copilot Chat | The salary answer shows its sources and basis; the capture is scrolled to the answer's end | deliberate (plan deviation 3) |
| Copilot Chat | No paperclip; "Add documents" link under the composer; "Tools the copilot may use" above it | deliberate (plan deviation 6; tool switches existed before the redesign) |
| Copilot Chat | Recent chats list with dates and a delete icon per chat | deliberate (P5b: delete existed before; dates tell threads apart) |
| Help | Step 1 of 3 with a highlight ring on the real search form, no drawn cursor | deliberate (plan deviation 7) |
| Help | "Common questions" and "Ask the help bot" below the tutorials | deliberate (P6: the FAQ and the help bot existed before the redesign) |

Pixel comparison is against our own baselines (`web/e2e/visual-baselines/`), not against the
mockups (plan deviation 11).
