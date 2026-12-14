# Job-Copilot redesign: rules for every Claude Code session

Read this file and `docs/design/REDESIGN_PLAN.md` at the start of every phase. The plan is the
source of truth: the gap analysis, the deviations from the mockups, the technical decisions and
the acceptance criteria per phase. All 11 decisions in its last section are accepted.

## Inputs

- Plan: `docs/design/REDESIGN_PLAN.md`
- Visual references, in `docs/design/reference/`: `01-applications-board.png`,
  `02-find-jobs.png`, `03-cv-studio.png`, `04-inbox.png`, `05-chat.png`, `06-help.png`.
- Progress log: `docs/design/PROGRESS.md` (created in P0; read it first, update it last).
- Current design rules: `web/DESIGN.md` (replaced in P8), theme in `web/src/theme/`.

## Fixed technical choices

- Keep Next.js, React, TypeScript, **Mantine 9, Tabler icons, CSS Modules and dark mode**.
  No Tailwind, shadcn/ui, Lucide or other UI kits.
- Colour values live **only** in `web/src/theme/tokens.ts`. Components use the generated
  `--jc-*` variables or the Mantine theme. Every new text/background pair is added to
  `tokens.test.ts` (WCAG AA in light and dark).
- Styling order: tokens → `theme.components` defaults / Styles API → shared components in
  `src/components/` → page CSS modules. No `!important`, no inline colour styles.
- Icons: Tabler outline, stroke 1.8, through one shared icon helper.
- Fonts are self-hosted with `next/font/local` (no font CDN). The app must run without internet.
- Keep every URL (`/board`, `/jobs`, `/cv`, `/gmail`, `/chat`, `/memory`, `/help`, …). Change
  labels, not routes.
- Allowed new dependencies: Inter font files (OFL), `pdfjs-dist` (CV Studio only, worker bundled
  locally), `@mantine/spotlight` (same version as the other Mantine packages). Ask before
  adding anything else.

## Product and privacy rules (never break these)

- Preserve every existing feature, API behaviour, approval step, undo, stored data and test.
  Copilot Chat, Memory ("What I know about you") and Help stay reachable from the sidebar.
- Gmail: never store, log, trace, embed or send to a model any email body, excerpt, raw payload
  or attachment. The Inbox shows structured event data only (see plan, deviation 1).
- Opening an apply link never marks a job Applied. Only the user's confirmation or matching
  email evidence does.
- No redesign feature may add a model call. Follow-ups are templates; the skills check is
  lexical; notifications are derived.
- Every factual claim shown to the user (skills check, salary, company facts) shows its source.
- Mockup text, names, salaries and emails are illustrations. Never hard-code them. Use real API
  data, and for demos the synthetic offline fixtures with made-up companies.
- Company logos: follow the logos section of the plan exactly (browser hotlink, `fallback=404`,
  initials, Settings switch, no proxy, nothing in offline mode).

## Backend changes

Only the additions listed in the plan's "Backend additions" table, in the phase named there.
For each one:

1. Add a migration in `app/db/migrations.py` (`_mNN_name`, idempotent, appended, never edit a
   shipped one) and a test in `tests/test_migrations.py` that upgrades a populated database.
2. Add API tests in `tests/` (hermetic, offline, per-user isolation where data is user-owned).
3. Regenerate the client: `uv run python -m app.api.dump_openapi web/openapi.json`, then in
   `web/`: `npm run gen:api && npm run typecheck`.
4. Document it in the matching file in `docs/` (DISCOVERY, GMAIL, ATS, ARCHITECTURE, SECURITY…).

## Tests

- Never delete or weaken an assertion to make a test pass. If behaviour changes on purpose,
  update the test and say why in the phase report.
- When a visible label or heading changes, update the role-name selectors in `web/e2e/` and the
  unit tests **in the same commit**.
- Prefer role and label selectors in new tests; avoid Mantine class names.
- **Never make paid calls without asking me first.** Run pytest only with the project's own
  options: no `-o addopts=…`, no `-m live`, no `-p` overrides that bring back deselected tests.
  The `live` tests use the real API key in `.env` and cost money. If a check seems to need a live
  call, stop and ask. (In P3, one run with `-o addopts=""` made real model calls.)
- Declare every package the code imports directly in `pyproject.toml` (and `package.json`),
  even when it's already installed as a dependency of something else.

## Checks at the end of every phase

Run all of these and record the numbers in `PROGRESS.md`:

```bash
# backend (repo root)
uv run ruff format --check . && uv run ruff check . && uv run pytest
JOBCOPILOT_OFFLINE=true uv run python -m evals.offline.run
# web
cd web && npm run lint && npm run typecheck && npm test && npm run build && npm run e2e
```

## Visual review

- Use the offline stack with the mockup fixture from P0.
- Capture screenshots with Playwright at 1585 × 992 (the mockup size), plus 1280, 768 and
  390 px wide, in light and dark, with `sh scripts/design_baseline.sh` (made in P0) or the same
  spec. Save them under `docs/design/screenshots/<phase>/`. Screenshot folders are
  **gitignored**: don't commit them. Only P8 commits a small final comparison set.
- **Workspace pages fill the window, not more.** Board, two-pane and split views (Applications,
  Find jobs, CV Studio, Inbox, Copilot Chat) take exactly the height left under the header
  and page title. Reading pages (Overview, Help, Memory, Settings, job details, Interview prep)
  may scroll normally. Their panes scroll on their own, and the page itself doesn't scroll at
  1585 × 992 or 1280 × 800. Check `document.documentElement.scrollHeight <= innerHeight` in e2e
  for these routes. (The board in P2 and Find jobs and CV Studio in P4 broke this.)
- Compare each redesigned page side by side with its reference image. List every visible
  difference (layout, spacing, type, colour, icon, component). Fix it or explain why it stays
  (for example, a deliberate deviation in the plan).

## Working style

- One phase per session. Don't start the next phase.
- Make routine engineering and design decisions yourself. Stop and ask only before: deleting
  user data, a dependency that isn't listed above, anything that costs money (live model or
  provider calls), pushing, or merging.
- Work on the branch `redesign/ui` (P0 creates it). Commit at the end of the phase as
  `redesign(pN): <summary>`. Don't push or merge without approval.
- Keep `docs/design/PROGRESS.md` current: done, checks and numbers, screenshot paths, open
  issues, next step. Another session must be able to resume from it.

## Phase report (your final message)

1. What changed for the user, in a few lines.
2. Acceptance criteria of this phase from the plan: each one met / not met, with evidence.
3. Commands run and results (test counts, build status).
4. Screenshot paths and the list of remaining differences from the reference images.
5. Backend changes with their migration and tests.
6. Open issues, risks, and anything you need from me.
