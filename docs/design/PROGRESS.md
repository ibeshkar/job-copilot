# Redesign progress

Read this first in every redesign session, together with `prompts/RULES.md` and
`REDESIGN_PLAN.md`. Update it last.

## Status

- **Current phase:** P3 (company logos) done, on branch `redesign/ui`, not pushed; waiting
  for the P3 gate. Next: P4.
- **P2 gate: approved** by the user on 13 Dec 2026, with two small fixes (board height and the
  sideways scroll hint, see "P2 follow-up" below). P3–P6 may now run.

### Temporary until a later phase

- **Overview** (sidebar) opens `/board`; it is never marked as the current page. P6 builds the
  Overview page.
- **Interview prep** (sidebar) opens `/board?stage=interview`: the board with only the Interview
  column and a "Show all stages" link. P6 builds the Interview prep page.
- Header **search** and **notification bell** are not rendered (P7).
- **Icons:** the shell and shared components use the `<Icon>` helper (`web/src/components/
  Icon.tsx`). Feature pages still import Tabler icons directly; a global rule
  (`svg.tabler-icon { stroke-width: 1.8 }`) gives them the same stroke. Each page moves to
  `<Icon>` when its phase restyles it (P4, P5, P6). The board's new parts (cards, columns,
  list, menus, toast, Gmail chip) use `<Icon>`; the drawer's history list does not yet.
- `web/DESIGN.md` still describes the old look under a note that names what changed; P8
  rewrites it.

## Checks

Run on 13 Dec 2026 on `main` at `f95abfd` (before any redesign change), macOS, Python 3.14.2,
Node 24.22.3, Next.js 16.4.6. All green. "Final" is the same suite on the P0 commit (new
fixture test included).

| Check | Baseline (main) | Final (P0) | P1 | P2 | P3 | Duration (P3) |
|---|---|---|---|---|---|---|
| `uv run ruff format --check .` | 342 files formatted | 344 files formatted | 344 files formatted | 344 files formatted | 348 files formatted | < 1 s |
| `uv run ruff check .` | all passed | all passed | all passed | all passed | all passed | < 1 s |
| `uv run pytest` | 2,180 passed, 14 `live` deselected, 0 failed | 2,187 passed (+7 new), 14 `live` deselected, 0 failed | 2,187 passed, 14 deselected, 0 failed | 2,194 passed (+7: card fields, starting stage), 14 deselected, 0 failed | 2,258 passed (+64: domain resolver, platforms, Greenhouse, Gmail senders, user override, backfill migration, PATCH and display API, two-user isolation), 14 deselected, 0 failed | 62 s |
| `JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run` | 19 / 19 cases; claim precision 1.0, recall 1.0; schema-valid 163 / 169, invalid accepted 0; approvals 12 / 12; cost $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | 3 s |
| `npm run lint` | passed (0 warnings) | passed (0 warnings) | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | passed (0 warnings); Prettier clean | 6 s |
| `npm run typecheck` | passed | passed | passed | passed | passed | 2 s |
| `npm test` (Vitest) | 71 files, 889 passed | 71 files, 889 passed | 73 files, 1,011 passed (+122: tokens, theme defaults, initials, nav, board stage filter) | 73 files, 1,045 passed (+34: card anatomy, sorting, list view, Closed column, per-column Add, Gmail chip, CompanyLogo, FilterMenu, SortMenu, 3 contrast pairs) | 77 files, 1,086 passed (+36: logo address and rules, CompanyLogo image/404/alt/sizes, Settings switch, domain editor, logo tile contrast, CSP) | 12 s |
| `npm run build` | passed (17 static pages generated) | passed (17 static pages) | passed | passed | passed | 30 s |
| `npm run e2e` (Playwright) | 38 passed, 1 skipped | 38 passed, 1 skipped (same test); 39 tests listed, the `@design-baseline` spec excluded | 38 passed, 1 skipped (same test) | 38 passed, 1 skipped (same test) | 45 passed (+7: `logos.spec.ts` 6, `shell.spec.ts` CSP images 1), 1 skipped (same test) | 78 s |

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
- `tld` is used directly but only declared transitively; adding it to `pyproject.toml` would
  pin it on purpose (no version change). Not done: RULES asks before dependency changes.
- **Incident (disclosed):** while checking the backend in this phase, one pytest run was
  started with `-o addopts=""`, which dropped `-m 'not live'`: the 14 `live` tests ran with
  the OpenRouter key in `.env` and made real, paid model calls (a few cents; one live test
  failed: `test_live_drafting.py::test_real_output_guard_flags_an_injected_fake_claim`). Every
  later run used the configured options. Not related to logos (no logo code calls a model).
- With a real key, logos were not seen in this phase (no live calls); the address format
  follows Logo.dev's documentation and is checked in unit and e2e tests.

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
- CV Studio will show **one** issue, not two: no check flags inconsistent date formats today
  (the fixture CV has them: `03/2021`, `Jan 2018`, `2015-2017`, `Sept. 2011`). Adding such a
  check is not in the plan's backend table.
- The Gmail interview move has no interview time: times are not read from email (optional
  backend item in P5). Only the manually planned Tidewater Labs interview has a date and time.
- The Inbox has one job alert from the mailbox; the Stepstone and XING alerts are imported
  directly (like "Import fixtures" on Jobs → Sources), so an Inbox that lists every alert import
  will show three.
- The mockup's Board has no Rejected column; the fixture has one Rejected card for the planned
  collapsible Closed column (deviation 4).
- Salary in chat is a sourced range for job 6 (Nordlicht Mobility), not the mockup's
  "illustrative" figure (deviation 3).
