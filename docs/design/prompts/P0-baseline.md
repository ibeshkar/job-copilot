# P0 · Baseline and safety net

Read `docs/design/prompts/RULES.md` and `docs/design/REDESIGN_PLAN.md` first. You are doing
**Phase P0 only**. Don't change any product code, styles or behaviour in this phase.

## Goal

Record exactly how the app looks and behaves today, and add the fixture data that later phases
use for visual comparison, so every later change can be measured against it.

## Tasks

1. Check the working tree. The only expected uncommitted files are under `docs/design/` (this
   plan, the prompts and the six reference images). Create the branch `redesign/ui` from
   `main` and commit those first as `docs(design): redesign plan, prompts and reference images`.
   Anything else uncommitted: stop and ask me.
2. Run every check listed in RULES.md and record the results (test counts, durations, failures
   that already exist) in a new `docs/design/PROGRESS.md`. Use this structure:
   `## Status` (current phase, next step), `## Baseline checks`, `## Phase log` (one entry per
   phase: date, summary, checks, screenshots, open issues), `## Known differences from the
   mockups`.
3. Start the offline stack (README §3) with a fresh data directory and the demo persona.
   Capture screenshots of **every route** (`web/src/app/**/page.tsx`, including login, register,
   welcome, job details, interview, `/jobs/sources`, `/cv/[documentId]`, `/dev/components`) at
   1585 × 992, 1280 × 800 and 390 × 844, in light and dark. Save them under
   `docs/design/baseline/`. Use a Playwright script in `web/e2e/` (for example
   `design-baseline.spec.ts`, tagged so it doesn't run in the normal `npm run e2e`), so later
   phases can rerun it.
4. Add a **mockup fixture**: synthetic data that mirrors the *structure* of the six reference
   images, using **made-up companies** in the style of the existing offline fixtures (no real
   brands):
   - Board: 2 Saved, 3 Applied, 2 Interview (one with a `next_action_date`), 1 Offer and
     1 Rejected, with locations and work modes, so every card variant in the mockup appears.
   - Find jobs: about 24 listings for the reference search "Senior Android Engineer, Berlin
     or remote in Germany, Kotlin or Jetpack Compose", from Arbeitnow fixture pages and
     imported alert fixtures for LinkedIn, Stepstone and XING.
   - CV Studio: a two-page synthetic PDF CV whose contact details sit in the page header
     (so the "Contact details in header" finding appears) and with an inconsistent date format.
   - Inbox: fixture mailbox events that produce one auto-applied interview move, two review items
     and one job alert.
   - Chat: three or four saved threads, including one with a salary estimate and one with
     company research (offline web fixtures).
   Load it with one command (for example `uv run python -m app.offline.seed_mockup --user <email>`
   or an offline-only API endpoint). Document it in `docs/OFFLINE.md`. Add a test that the seed
   runs twice without creating duplicates.
5. Write a short "baseline notes" section in `PROGRESS.md`: anything that looks broken or
   inconsistent today (so it isn't blamed on the redesign later).

## Done when

- [ ] All existing checks pass, and the numbers are in `PROGRESS.md`
- [ ] Baseline screenshots exist for every route in 3 sizes × 2 themes
- [ ] The mockup fixture loads with one documented command, offline, idempotently
- [ ] No product code or styles changed (`git diff main --stat` shows only fixtures, scripts,
      tests and docs)

Commit as `redesign(p0): baseline screenshots, checks and mockup fixture`, then stop and send
the phase report described in RULES.md.
