# Redesign progress

Read this first in every redesign session, together with `prompts/RULES.md` and
`REDESIGN_PLAN.md`. Update it last.

## Status

- **Current phase:** P1 (foundation and app shell) is done, on branch `redesign/ui`. P1 is not
  pushed (P0's commit `51a77d3` was already on `origin`).
- **Next step:** review the P1 report and the screenshots in `docs/design/screenshots/p1/`
  (especially the dark palette), then start a new session with `prompts/P2-applications.md`.

### Temporary until a later phase

- **Overview** (sidebar) opens `/board`; it is never marked as the current page. P6 builds the
  Overview page.
- **Interview prep** (sidebar) opens `/board?stage=interview`: the board with only the Interview
  column and a "Show all stages" link. P6 builds the Interview prep page.
- Header **search** and **notification bell** are not rendered (P7).
- **Icons:** the shell and shared components use the `<Icon>` helper (`web/src/components/
  Icon.tsx`). Feature pages still import Tabler icons directly; a global rule
  (`svg.tabler-icon { stroke-width: 1.8 }`) gives them the same stroke. Each page moves to
  `<Icon>` when its phase restyles it (P2, P4, P5, P6).
- `web/DESIGN.md` still describes the old look under a note that names what changed; P8
  rewrites it.

## Checks

Run on 13 Dec 2026 on `main` at `f95abfd` (before any redesign change), macOS, Python 3.14.2,
Node 24.22.3, Next.js 16.4.6. All green. "Final" is the same suite on the P0 commit (new
fixture test included).

| Check | Baseline (main) | Final (P0) | P1 | Duration (P1) |
|---|---|---|---|---|
| `uv run ruff format --check .` | 342 files formatted | 344 files formatted | 344 files formatted | < 1 s |
| `uv run ruff check .` | all passed | all passed | all passed | < 1 s |
| `uv run pytest` | 2,180 passed, 14 `live` deselected, 0 failed | 2,187 passed (+7 new), 14 `live` deselected, 0 failed | 2,187 passed, 14 deselected, 0 failed | 63 s |
| `JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run` | 19 / 19 cases; claim precision 1.0, recall 1.0; schema-valid 163 / 169, invalid accepted 0; approvals 12 / 12; cost $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | identical: 19 / 19; 1.0 / 1.0; 163 / 169, 0 accepted; 12 / 12; $0 | 3 s |
| `npm run lint` | passed (0 warnings) | passed (0 warnings) | passed (0 warnings); Prettier clean | 6 s |
| `npm run typecheck` | passed | passed | passed | 2 s |
| `npm test` (Vitest) | 71 files, 889 passed | 71 files, 889 passed | 73 files, 1,011 passed (+122: tokens, theme defaults, initials, nav, board stage filter) | 10 s |
| `npm run build` | passed (17 static pages generated) | passed (17 static pages) | passed | 30 s |
| `npm run e2e` (Playwright) | 38 passed, 1 skipped | 38 passed, 1 skipped (same test); 39 tests listed, the `@design-baseline` spec excluded | 38 passed, 1 skipped (same test) | 72 s |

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

### Baseline notes (what already looks broken or inconsistent)

Seen in the baseline screenshots and the check runs on 13 Dec 2026. None of these was changed
in P0; they must not be blamed on the redesign later.

1. **Avatar initials keep punctuation.** The account "Alex Novak (demo)" shows "A(" in the
   header avatar on every page and size (the initials take the first character of each word).
2. **Board cards drop the time of a next action.** Tidewater Labs has `next_action_date`
   18 Dec 13:30 UTC; the card says "due 18 Dec 2026" with no time.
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
