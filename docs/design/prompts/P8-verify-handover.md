# P8 · Verify and hand over

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (phase P8 and "Risks") and
`docs/design/PROGRESS.md` first. You are doing **Phase P8 only**: verification, fixes and
documentation. No new features.

## Tasks

1. **Clean install and full checks**: `uv sync --locked`, `npm ci`, then every check in
   RULES.md, plus the offline retrieval eval
   (`uv run python -m evals.retrieval.run --embeddings offline`) and the Docker stack
   (`docker compose -f compose.yaml -f compose.offline.yaml up -d --build`). Run the Playwright
   suite against the Docker stack.
2. **Restart and resume**: in the Docker stack, start a job workflow, edit a draft, restart the
   containers, and confirm the draft and the workflow resume. Migrate a database copied from
   the P0 baseline and confirm all data is still there.
3. **Visual regression baselines**: add Playwright `toHaveScreenshot` tests for every route and
   `/dev/components`, at 1280 and 390 px, light and dark, run inside the Docker image so fonts
   are identical. Mask times ("2 min ago") and other volatile text. Commit the baselines and
   document how to update them.
4. **Final side-by-side review** of the six mockup pages at 1585 × 992 with the mockup fixture.
   Put each pair under `docs/design/screenshots/final/` and list the remaining differences in
   PROGRESS.md, each marked "deliberate (plan deviation N)" or "fixed". Commit **only** these
   six comparison images, converted to WebP or compressed PNG (aim for under 5 MB in total),
   in a tracked folder such as `docs/design/final/`. The screenshot folders stay gitignored.
5. **Accessibility pass**: keyboard-only journey (add job → move card → review CV fix → Inbox
   undo → chat), visible focus everywhere, contrast (tokens test plus an axe check in e2e if
   `@axe-core/playwright` is already available; ask before adding it), reduced motion, screen
   reader names for every icon-only control.
6. **Robustness**: long German labels and company names (pseudo-localised strings), empty states
   on every page, slow requests (throttled network), provider errors (offline API stopped) and
   the recovery actions next to them.
7. **Docs**: rewrite `web/DESIGN.md` for the new system (tokens, type, spacing, components,
   status colours, deliberate deviations from the mockups, the readable measure rule). Refresh
   the screenshots in `docs/assets/` and `docs/USER_GUIDE.md`, update README (new page names,
   logos setup, Overview, search, notifications), `docs/SECURITY.md` (logos, notifications,
   search scope), `docs/ARCHITECTURE.md` (new endpoints) and `docs/MIGRATION.md` if routes or
   labels are mentioned.
8. Update PROGRESS.md to "complete" with a summary table of all phases.

## Final report (instead of the normal phase report)

1. What changed for the user, page by page.
2. A checklist of every phase's acceptance criteria: met / not met, with evidence.
3. Commands run, test counts before (P0) and after, build and Docker status.
4. Paths to the six side-by-side comparisons and the remaining differences.
5. Every backend addition with its migration and tests.
6. Provider status: Logo.dev (key configured? live checked?), Gmail Open-in-Gmail link
   (verified?), live job sources: live or fixture only.
7. Open issues and anything that still needs a decision from me.

Commit as `redesign(p8): verification, visual baselines and docs`. Don't merge `redesign/ui`
into `main`; ask me.
