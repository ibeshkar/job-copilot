# P6 · Overview, Interview prep, Help, Memory, Settings and the remaining pages

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (gap analysis → Help and
"Shell and pages without a mockup", deviation 7, phase P6) and `docs/design/PROGRESS.md` first.
You are doing **Phase P6 only**. P2 must be approved. Target for Help:
`docs/design/reference/06-help.png`. The other pages have no
mockup: apply the same language as the approved pages.

## Backend

1. `GET /insights/activity?limit=…`: the user's recent stage events (manual, Gmail, discovery,
   workflow), open review items, failed or waiting runs, and upcoming `next_action_date`s,
   newest first, per user. Tests with two users.
2. `GET /insights/overview`: counts per stage, interviews in the next 7 days, open Gmail reviews,
   jobs with a next action due, and saved-search new-result counts. Numbers must match the board
   (test).

## Frontend

1. **Overview** (new page at `/overview`; after login, `/` redirects here instead of `/board`.
   Update the auth redirect and its tests). Stage count tiles that link to the board filtered to
   that stage; "Upcoming interviews"; "Needs your attention" (reviews, approvals, failed runs);
   "Recent changes" from the activity feed with Undo where it's allowed; "Next actions". First-use
   state: three steps (add your CV, find or add a job, connect Gmail) linking to the real pages,
   with progress from `GET /profile/onboarding`.
2. **Interview prep** (`/interview`, new list page): jobs in the Interview stage with logo,
   role, interview date, last practice session and score, and **Start practice** / **Continue**
   to the existing `/board/[jobId]/interview`. Restyle the interview session page (question
   flow, answer box, feedback, history) without changing its behaviour.
3. **Help** (`/help`):
   - Header with "Search guides…" (filters the tutorials and FAQ titles on the client).
   - Left about 33%: "Guided tutorials": Save your first job (2 min), Review your CV (3 min),
     Track an application (2 min), Connect Gmail (3 min), Research a company (2 min), with icons
     and the selected state.
   - Right about 67%: tutorial title, "Step N of M", progress bar, step heading and text, a
     **Practice mode** card that renders the real component (for example a job card with its Save
     button) with **in-memory sample data only**, a highlight ring and an `aria-live` instruction
     (no drawn cursor), the note "Practice changes won't affect your board", **Back**, **Next**,
     then on the last step **Done** and "Open {real page} ↗". Progress per tutorial is remembered
     in browser storage (try/catch); "Restart" available.
   - Below or in a tab: the existing **Ask the help bot**, FAQ and privacy note (with the
     Logo.dev line from P3).
   - e2e test: completing every tutorial makes **zero** non-GET API requests (request
     interception).
4. **Memory** (`/memory`, subtitle "What I know about you"): keep exactly what is stored and
   how it's used. Group it as Profile, Preferences, Learned writing rules, Documents (knowledge
   base) and Usage, each saying where the data came from and how it affects answers. Keep edit,
   delete, undo and "delete all" with their confirmations. Add an "Add documents" entry point
   (Copilot Chat links here).
5. **Job details** (`/board/[jobId]`): the full workspace (fit review with evidence, claims,
   drafts, approval, ratings, company, salary, history) in the new style. History becomes a
   vertical stage timeline with source icons and Undo on the latest move.
6. **Settings, login, register, welcome**: new style, same validation and behaviour. Settings
   gets sections (Account, AI model and key, Tools, Company logos, Gmail, Data and privacy).
7. Update the sidebar: Overview → `/overview`, Interview prep → `/interview` (remove the
   temporary links from P1).

## Done when

- [ ] Overview numbers match the board for the same user (test); counts link to the right
      filtered views
- [ ] Practice mode makes zero write requests (e2e)
- [ ] Memory keeps every existing action and its confirmation; nothing about what is stored
      changes
- [ ] Every page has been screenshotted in light and dark at 1280 and 390 px, with no page
      left in the old style (check against the P0 baseline list of routes)
- [ ] All checks in RULES.md are green

Commit as `redesign(p6): Overview, Interview prep, Help tutorials and remaining pages`, then
stop and send the phase report.
