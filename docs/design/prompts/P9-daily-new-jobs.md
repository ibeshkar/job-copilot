# P9 · Daily new jobs

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (phase P9),
`docs/DISCOVERY.md`, `docs/GMAIL.md` and `docs/design/PROGRESS.md` first. You are doing
**Phase P9 only**. It needs P4 (saved searches) and P7 (notifications) to be done. Check
PROGRESS.md and stop if they aren't.

## Goal

Every morning, new jobs that match the user's saved searches appear in Find jobs, marked
**New**, with a notification. The user does nothing after the one-time setup. Sources:

| Source | How | Status today |
| --- | --- | --- |
| Arbeitnow, Greenhouse boards | Existing API adapters | Search runs only on demand |
| Adzuna | **New** official API adapter (free key) | Missing |
| Bundesagentur für Arbeit (Jobsuche) | **New** adapter, **opt-in and off by default** | Missing |
| LinkedIn, StepStone, XING | Job-alert emails via the Gmail sync | Already imported automatically |
| Indeed | Job-alert emails via the Gmail sync | Recognised, **not imported** |

**Not allowed:** scraping LinkedIn, StepStone, XING or Indeed pages, third-party "scraper APIs",
or any endpoint that isn't documented or publicly used by the provider's own site. Don't invent
endpoints. The Indeed MCP connector only works inside Claude, so it isn't a source for this app.

## Backend

1. **Daily saved-search runs** (`app/discovery/scheduler.py`, modelled on
   `app/gmail/scheduler.py` and registered through `STARTUP_HOOKS` in `app/api/main.py`):
   - New fields on `SearchRecord` (migration + upgrade test): `daily_enabled`,
     `daily_time` (local `HH:MM`, default `07:00`), `next_run_at` (UTC), `last_run_at`,
     `last_new_count`, `last_viewed_at`, `lease_owner`, `lease_until`.
   - Use the user's timezone preference. If none is stored, add one to the preferences
     (default: the browser's timezone, sent on the first login, or `Europe/Berlin`).
   - The schedule lives in the database, so a restart keeps it. A lease (same pattern as the
     Gmail account lease) makes sure two API workers never run the same search twice.
   - A run reuses the existing search service with the stored criteria and the user's
     enabled sources, as that user (`use_user`). It honours every source's `SourceState`
     backoff and rate limits. One failing source never blocks the others.
   - **New** = a listing the user hasn't seen before (`first_seen_at` per user listing; add it
     if `created_at` doesn't already mean that), deduplicated against every source. Store the
     count in `last_new_count`.
   - Limits: at most 5 daily searches per user (configurable), at most one run per search per
     day, and jitter of a few minutes so all users don't hit providers at 07:00 sharp.
   - Endpoints: enable or disable daily runs, set the time, `POST /searches/{id}/run-now`,
     `POST /searches/{id}/viewed`. The run status in `GET /searches` includes last run, next run,
     new count and per-source status.
2. **Adzuna adapter** (`app/discovery/adapters/adzuna.py`):
   - Read Adzuna's current API docs and terms before writing code. Implement what they
     require (for example attribution, caching limits, allowed use) and note the date you
     checked.
   - Use the fixed endpoint `https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`, with
     country from config (default `de`). `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` live **only on the
     server** (`.env.example`, README, Docker env). With no key, the source shows "Not configured".
   - Go through `get_json` (one retry owner, deadline, `Retry-After`). Map the fields to
     `RawListing` (title, company, location, created date, description excerpt,
     `redirect_url` as the link, salary only if Adzuna marks it as stated rather than predicted).
   - **Monthly call budget** (default 900, configurable): count calls per month in
     `SourceState`, stop when it's reached, and show "Monthly limit reached" on the sources page.
   - Fixtures in `data/fixtures/discovery/`, offline-mode replacement, and tests for mapping,
     pagination, missing key, 429, budget exhausted and a failed source mixed with working ones.
3. **Bundesagentur für Arbeit adapter** (`app/discovery/adapters/arbeitsagentur.py`):
   - Its maintainers describe it as having no official API. The search service at
     `rest.arbeitsagentur.de/jobboerse/jobsuche-service` takes the public key that the agency's
     own site uses. Check the current endpoint version and parameters at implementation time,
     and document the status honestly on the sources page.
   - **Off by default.** The sources page explains the status, and the user has to switch it on.
   - Search with keywords, location, radius and "published in the last N days". Fetch details
     only for listings the user opens or saves, not for every result. Use fixtures, offline
     mode and the same tests as Adzuna. Respect a conservative request rate.
4. **Indeed alert emails**: add `indeed` to `PORTALS` in `app/discovery/alerts.py`, with a
   parser in `alert_parsers.py` for English and German Indeed job-alert emails. Use synthetic
   fixtures only, keep only title, company, location and a verified indeed.com job link
   (`links.py` allowlist), and add a separate opt-in switch like the other portals. No body is
   stored. Tests mirror the existing LinkedIn, StepStone and XING tests.
5. **Deduplication**: new sources feed the existing dedupe and grouping. Add tests for the same
   job from Adzuna, Bundesagentur and a LinkedIn alert merging into one group, while staying
   conservative (different locations stay separate).
6. **Notifications** (the P7 derived feed): one item per daily run with new results ("12 new jobs
   for Senior Android Engineer, Berlin"), linking to Find jobs filtered to that saved search and
   "new". One item per run, never one per listing, and no duplicates after a restart.
7. **Privacy rule**: provider queries contain **only** the saved search criteria, never CV text,
   profile data or the user's email. Add a test that inspects the outgoing request parameters.
8. **No model calls** anywhere in this phase (test).

## Frontend

1. **Saved searches menu** (Find jobs): per search, a "Check daily" switch with a time picker, the
   last run time, the new count and a "Run now" button. At most 5 daily searches, explained
   when the limit is reached.
2. **Find jobs**: a **New** filter chip and a "New" badge on result cards (new since the user
   last viewed that saved search). A dismissible banner: "12 new jobs since yesterday · Show
   them". Opening the search marks it viewed.
3. **Sources page** (`/jobs/sources`):
   - Adzuna: status (configured or not, calls used this month out of the budget) and setup
     steps.
   - Bundesagentur: off by default, with an honest status explanation and the switch.
   - A "Daily alerts from job portals" card for LinkedIn, StepStone, XING and Indeed: per portal,
     the import switch, a short "how to set up a daily alert" guide (create the alert on the
     portal, choose daily, use the Gmail address connected here), a link to the portal's alert
     settings, and the date of the last imported alert.
   - When Gmail isn't connected, the card explains that alerts need it and links to Inbox setup.
4. **Overview**: a "New jobs today" tile linking to Find jobs → New.
5. **Help**: a sixth guided tutorial, "Get new jobs every day" (2 min), with a practice step in
   the client-only sandbox.

## Done when

- [ ] A daily search runs at its local time after a restart, exactly once with two API workers
      (test with a fake clock and two schedulers)
- [ ] New results are counted once across all sources; the same job from three sources is one
      group
- [ ] Adzuna works with a key (live smoke test only if a key is configured; say which you ran),
      shows "Not configured" without one, and stops at the monthly budget
- [ ] The Bundesagentur source is off by default and works on fixtures when switched on
- [ ] Indeed alert emails import like the other three portals; no body is stored
- [ ] Outgoing provider requests contain only search criteria (test); no model calls (test)
- [ ] One notification per run; none after a run with zero new jobs
- [ ] Docs updated: DISCOVERY.md (sources, schedule, limits, terms checked and when), README
      (keys, setup), SECURITY.md (what is sent to Adzuna and Bundesagentur), USER_GUIDE.md
- [ ] All checks in RULES.md are green; screenshots of Find jobs with New, the saved-search menu
      and the sources page in light and dark

Commit as `feat(p9): daily new jobs from saved searches, Adzuna, Bundesagentur and Indeed
alerts`, then stop and send the phase report. Include the live-versus-fixture status of each
source.
