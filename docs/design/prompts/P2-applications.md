# P2 · Applications (first visual milestone and approval gate)

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (gap analysis →
Applications, deviation 4, phase P2) and `docs/design/PROGRESS.md` first. You are doing
**Phase P2 only**. The target is `docs/design/reference/01-applications-board.png`.

## Goal

Make `/board` match the Applications mockup as closely as possible with real data. This page
is the reference I approve before the design spreads to other pages, so take the extra time to
get details right.

## Backend (small)

1. Board response (`GET /jobs/board`): add per card `location`, `work_mode`
   (`onsite | hybrid | remote | unknown`), `company_domain` (null until P3) and the date fields
   the card shows. Read `location` and `remote_policy` from `posting_json`, or from the linked
   discovery listing when the job came from Find jobs. No new columns unless needed. If you
   add one, add a migration.
2. `POST /jobs` accepts an optional starting stage (`saved` default; `applied` allowed only with
   an `applied_at` date the user typed). Tests for both.
3. Regenerate the OpenAPI client.

## Frontend

1. **Header**: title "Applications"; on the right the Gmail sync status chip ("Synced 2 min
   ago" from the real Gmail status; hidden when Gmail isn't connected) and the primary
   **Add application** button.
2. **Tabs**: Board | List, with Filter and Sort menus aligned right (`FilterMenu` component:
   outlined chip that opens a Menu). Keep the existing filters; add Sort (stage date, company,
   date added).
3. **Columns**: Saved, Applied, Interview, Offer: equal width, 272 px minimum, 16 px gaps,
   lane background, 14 px stage dot, bold heading, count pill. A fifth **Closed** column
   (Rejected) is collapsed to a narrow strip by default, with its count; expanding it is
   remembered per user (browser storage, wrapped in try/catch). Only the board scrolls
   horizontally.
4. **Card**: company logo slot (initials until P3) + company name + "…" menu; role title
   (wraps); location · work mode with a pin icon (hidden when unknown); a divider and then the
   date line ("Saved Dec 12", "Applied Dec 9") with a calendar icon. Interview stage with a
   `next_action_date`: a tinted info row with date and time instead of the date line, plus a
   small Gmail mark when the move came from Gmail. Offer: "Offer received" green chip. Card
   16 px padding, 10 px corners, 1 px border, quiet shadow; selected and hover states.
   P0 note: board cards don't show the time of a next action. Show date **and** time when
   `next_action_date` has a time part (24-hour format, the user's timezone).
5. **"+ Add"** at the bottom of each column opens Add application with that stage preselected.
6. **Moving cards**: keep native drag, the "Move to…" menu (keyboard and touch), history and undo
   with the same behaviour; restyle the drop target and the undo toast.
7. **List view**: a real `Table` with sortable column headers (Company, Role, Stage, Location,
   Last change, Next action), stage chips, row click to the job details, keyboard accessible.
   The selected tab (Board or List) is kept in the URL (`?view=list`).
8. **Job details drawer/page** (`/board/[jobId]`): apply the new header, StageChip and card
   styles so it doesn't look out of place. Full redesign of the job workspace comes in P6.
9. Empty states: a new user sees one clear first action ("Add your first job" plus "Find jobs").

## Visual review

Load the mockup fixture. Screenshot `/board` at 1585 × 992 next to the reference and list every
difference. Iterate until only data differences and deliberate deviations (Closed column, no
"Workspace /" breadcrumb) remain. Also capture 1280, 768, 390 px and dark mode, Board and List.

## Done when

- [ ] Side-by-side review at 1585 × 992 done; remaining differences listed in PROGRESS.md
- [ ] Move by drag, by menu and by keyboard; undo works; state survives a refresh
- [ ] List view is a sortable, accessible table; the view choice survives a refresh
- [ ] Per-column Add creates the job in that stage; Applied needs a date
- [ ] All checks in RULES.md are green

Commit as `redesign(p2): Applications board, list view and card anatomy`, then stop. In the
report, ask me to approve the look. **This is the gate: don't start P3–P6 until I approve.**
