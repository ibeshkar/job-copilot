# Redesign prompts for Claude Code

The redesign is split into nine phases (P0 to P8), followed by P9, which adds daily new jobs
(see `../REDESIGN_PLAN.md`). Run **one phase per Claude
Code session**, in order, and review each phase report before starting the next.

| Order | File | What it does | Before starting |
| --- | --- | --- | --- |
| 1 | `P0-baseline.md` | Baseline checks, screenshots, mockup fixture | — |
| 2 | `P1-foundation.md` | Tokens, Inter, theme, icons, new shell, renamed labels | P0 report reviewed |
| 3 | `P2-applications.md` | Applications board and list | P1 report reviewed, dark palette OK |
| 4 | `P3-logos.md` | Company logos (Logo.dev + initials) | **You approved the P2 look** |
| 5 | `P4-find-jobs-cv-studio.md` | Find jobs and CV Studio | P2 approved |
| 6 | `P5-inbox-chat.md` | Inbox and Copilot Chat | P2 approved |
| 7 | `P6-overview-help-other-pages.md` | Overview, Interview prep, Help, Memory, Settings, the rest | P2 approved |
| 8 | `P7-search-notifications.md` | Global search and notifications | P6 done |
| 9 | `P8-verify-handover.md` | Full verification, visual baselines, docs | P0 to P7 done |
| 10 | `P9-daily-new-jobs.md` | Daily saved-search runs, Adzuna and Bundesagentur adapters, Indeed alerts, "New" jobs | P8 done (needs P4 and P7) |

P3 to P6 can run in any order after the P2 approval.

## How to start a phase

1. Open the `job-copilot` folder in VS Code and start a **new** Claude Code session (a fresh
   context works better than one long session).
2. Paste one line, for example:

   ```text
   Read docs/design/prompts/P0-baseline.md and carry out that phase. Follow docs/design/prompts/RULES.md.
   ```

3. When it finishes, read its phase report and `docs/design/PROGRESS.md`, look at the
   screenshots it lists, and either start the next phase or ask for fixes in the same session.

## Before P3

Get a free publishable key at logo.dev (Dashboard → API keys), restrict it to the domains where
you run the app, and put it in `.env` as `NEXT_PUBLIC_LOGO_DEV_KEY`. Without a key, logos show
initials, so P3 still works.

## Before P9

- Optional: register for a free Adzuna API key at developer.adzuna.com and put `ADZUNA_APP_ID`
  and `ADZUNA_APP_KEY` in `.env` (server only). Without them, P9 still works with the other
  sources.
- On LinkedIn, StepStone, XING and Indeed, create job alerts set to **daily** and sent to the
  Gmail address you connect in the Inbox. The app imports them automatically.

## If a session stops halfway

Start a new session with:

```text
Read docs/design/prompts/RULES.md and docs/design/PROGRESS.md, check the working tree, and continue the phase that is in progress.
```
