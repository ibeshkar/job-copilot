# P7 · Global search and notifications

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (deviations 8 and 9,
phase P7) and `docs/design/PROGRESS.md` first. You are doing **Phase P7 only**. P6's activity
feed must exist.

## Backend

1. `GET /search?q=…&limit=…`: the current user's jobs (title, company, notes), saved listings,
   companies (distinct names with domain), chat thread titles, saved searches and CV documents
   (names only). Grouped results, each with a type, label, secondary text and the web route to
   open. Case- and accent-insensitive; SQLite `LIKE` is enough at this scale (FTS5 only if
   measured to be needed). Minimum query length 2. Tests: ranking basics, accents, two users never
   see each other's results, no posting or email text returned.
2. Notifications, **derived** (no event table): `GET /notifications` builds items from the
   activity feed (stage moves by Gmail or discovery, new review items, interviews within 48 h,
   failed runs, saved-search new results) with a stable id per item. Add
   `notifications_seen_at` per user (migration) and `POST /notifications/seen`. Unread = newer
   than `seen_at`. Tests: unread count, marking seen, no duplicates for one event, isolation.

## Frontend

1. Add `@mantine/spotlight` (same version as the other Mantine packages). The header's search
   button and ⌘K / Ctrl+K open it. Results come from `/search` (debounced), grouped by type with
   icons and logos; plus actions: Add job, Upload CV, Sync Gmail, New chat, Find jobs. Fully
   keyboard operable; empty and no-results states.
2. Header bell with the unread count badge (accessible name "Notifications, N unread"). A popover
   lists items (icon, text, time, link). Opening it marks them seen. "View all" goes to Overview
   → Recent changes.
3. Show the search button and bell that P1 hid.

## Done when

- [ ] Two-user test: neither search nor notifications ever show another user's data
- [ ] Spotlight and the bell are fully usable with the keyboard and a screen reader
      (roles and labels checked in e2e)
- [ ] One stage move produces one notification, even after two syncs
- [ ] All checks in RULES.md are green

Commit as `redesign(p7): global search and notifications`, then stop and send the phase
report.
