# Design system

Job-Copilot is a working tool for one anxious task: applying for jobs. People read long texts
in it (postings, their own CV, drafted letters), compare them, and make many small decisions.
The design serves reading and deciding: a calm, cool workspace with one blue accent, where
colour means status and every status also has a word.

This file describes the system as built in the redesign of December 2026
(`docs/design/REDESIGN_PLAN.md`, phases P0 to P8). The code is the source of truth:
`src/theme/` for tokens and component defaults, `src/components/` for shared components, and
`/dev/components` (development server only) as the living style guide with every component in
both colour schemes.

## Layers

Change the look in this order, and stop at the first layer that can express the change:

1. **Tokens** (`src/theme/tokens.ts`): the only file with colour values.
2. **Theme defaults** (`src/theme/theme.ts`, `theme.components` and the Styles API): sizes,
   radii, variants of Mantine components.
3. **Shared components** (`src/components/`): `PageHeader`, `StageChip`, `SplitView`, …
4. **Page CSS modules** (`src/features/*/…module.css`): layout of one page.

No `!important`, no inline colour styles, no colour values outside `tokens.ts`. No other UI
kit (no Tailwind, shadcn/ui or Lucide): Mantine 9, Tabler icons, CSS Modules.

## Tokens

`tokens.ts` defines each colour once per scheme, by meaning. `theme.ts` turns them into CSS
variables (`--jc-color-*`, `--jc-tone-*`, `--jc-stage-*`, `--jc-indicator-*`) and Mantine
colour tuples (`brand` around `#0032FA`, `slate`, `navy`, `red`). Components use the
variables or the Mantine theme, never a hex value.

| Token (`--jc-color-…`)          | Light                 | Dark                  | Used for                                       |
| ------------------------------- | --------------------- | --------------------- | ---------------------------------------------- |
| `page`                          | `#F3F6FA`             | `#0B1120`             | the canvas behind cards and panels             |
| `surface`                       | `#FFFFFF`             | `#111A2E`             | cards, panels, inputs, sidebar, header         |
| `lane`                          | `#F6F8FB`             | `#0E1628`             | board columns and grouped areas                |
| `heading` / `text`              | `#050713` / `#181A23` | `#F5F7FC` / `#E2E8F2` | titles / body                                  |
| `text-secondary` / `text-muted` | `#475569` / `#596579` | `#BAC5D6` / `#9DAAC0` | labels / metadata                              |
| `primary`                       | `#0032FA`             | `#3D5CFF`             | the one primary action per view                |
| `accent` / `link`               | `#0032FA` / `#0030DD` | `#8DA6FF` / `#9BB1FF` | active nav item, links                         |
| `active` / `selected`           | `#DDE9FD` / `#ECF2FE` | `#1C2B57` / `#16223F` | current nav item / selected row                |
| `info` + `info-border`          | `#E9F0FD` + `#B9CEFF` | `#142144` + `#2E4A8F` | "Application updated" callouts                 |
| `extracted` / `suggestion`      | `#FEF5E4` / `#EAFDEC` | `#33270F` / `#11301E` | CV Studio: what the parser read / the fix      |
| `border-strong`                 | `#768498`             | `#6F7E9A`             | input outlines (3:1)                           |
| `focus`                         | `#2456ED`             | `#7B97FF`             | the keyboard focus ring (3:1 on every surface) |
| `danger`                        | `#991B1B`             | `#FCA5A5`             | errors and destructive confirmations           |

The values above are copied here for reading (December 2026); if they ever differ, `tokens.ts`
wins.

Badge tones (`--jc-tone-<name>-bg/-fg`: neutral, blue, violet, green, red, amber, orange) and
the stage colours below are pairs whose text meets 4.5:1 on their background.

**Contrast is tested, not assumed.** `src/theme/tokens.test.ts` checks every text/background
pair against WCAG AA (4.5:1) and every control outline and the focus ring against 3:1, in light
and dark. Add every new pair there in the same change.

**Dark mode** has no mockup: it is a navy/slate palette derived with the same token names and
checked by the same test. It follows the system setting; the header's sun/moon button
overrides it and is remembered.

## Status colours

Colour is never the only signal: every status has its word, and most an icon.

| Board stage       | Dot / chip   | Where                                                                                                  |
| ----------------- | ------------ | ------------------------------------------------------------------------------------------------------ |
| Saved             | slate        | `StageDot` in column titles and lists, `StageChip` on cards, Inbox events, job details, chat approvals |
| Applied           | blue         |                                                                                                        |
| Interview         | amber        |                                                                                                        |
| Offer             | green        |                                                                                                        |
| Closed (Rejected) | neutral grey | collapsible Closed column (deviation 4)                                                                |

Other statuses (`src/theme/status.ts`, drawn by `<StatusBadge>`): Needs your review (amber, eye
icon), Running (blue), Failed (red), Interrupted (orange), Done (green); data origin Fixture data
(amber with a **dashed** border, flask icon), Live (green), Your upload (neutral). CV Studio
issue severity uses the small `--jc-indicator-*` dots next to a text label.

## Type

- **Inter** (variable, OFL), self-hosted with `next/font/local`; no font CDN, the app works
  offline. Monospace for code and extracted text only.
- Scale (`theme.ts`): page title 40/48 weight 750; h2 30/38; h3 22/30; card title 18/24
  weight 650; body 16/24; metadata 14/20; small print 12/16. Headings wrap balanced.
- Dates, counts and money use tabular figures (`data-numeric`).
- **Readable measure (deviation 13):** running text (postings, CVs, letters, chat answers,
  help articles) is capped at about 70 characters per line (`<Prose>`, `--jc-prose-width:
70ch`) at 16/24, however wide the window. The dashboard density stops where reading starts.

## Space, shape and size

- A 4 px grid: spacing `xs 8 · sm 12 · md 16 · lg 24 · xl 32`.
- Radii: 10 px on cards and controls (`--jc-radius-card`), 14 px on panels
  (`--jc-radius-panel`), 6 px on chips.
- Controls: 48 px by default, 40 px compact (`size="sm"`); icon buttons 40 px.
- Shadows only for things that float (menus, popovers, dialogs) and a faint one on cards.
- Shell: sidebar 264 px (220 px below 1200 px), header 60 px, page padding 32 px (20 px below
  1200 px, 16 px below 960 px). Breakpoints: `xs 576 · sm 768 · md 960 (drawer) · lg 1200`.

## Layout

- **Shell** (`src/components/shell/`): a grouped sidebar with icons and counts (Overview, Find
  jobs, Applications, CV Studio, Interview prep · Inbox, Copilot Chat · Memory · Help,
  Settings), the account at the bottom. Below 960 px it is removed from the page and opens as
  a drawer from the burger (focus trapped and returned). The header holds the breadcrumb (on
  nested pages only, deviation 5), search (⌘K / Ctrl K, shown per platform), the offline badge
  (the flask alone on phones), the notification bell, the theme switch and the avatar.
- **Workspace pages fill the window, not more.** Applications, Find jobs, CV Studio, Inbox and
  Copilot Chat take exactly the height under the header from 960 px up; their panes scroll on
  their own (`data-fill-viewport`, `data-fill`). Reading pages (Overview, Help, Memory,
  Settings, job details, Interview prep) scroll normally. e2e checks
  `scrollHeight <= innerHeight` at 1585 × 992 and 1280 × 800.
- **SplitView** (Find jobs, Inbox, Chat, Help): list and detail side by side; on narrow
  screens one at a time, keeping the selection and the list's scroll position.
- Every page starts with `PageHeader`: the h1, one line of explanation, one primary action on
  the right, secondary actions beside it, an optional tabs row (4 px underline).

## Components

| Component                                                  | What it is for                                                           |
| ---------------------------------------------------------- | ------------------------------------------------------------------------ |
| `PageHeader`                                               | title, description, actions, tabs                                        |
| `StageDot`, `StageChip`, `StatusBadge`                     | stages and statuses, always with a word                                  |
| `CompanyLogo`                                              | Logo.dev picture or initials on a white tile (below)                     |
| `SplitView`                                                | list + detail, one pane at a time on phones                              |
| `FilterMenu`, sort menus                                   | outlined chip that opens a menu of checkboxes                            |
| `IssueCard` (CV Studio)                                    | extracted text (amber), suggested fix (green), Apply fix / Dismiss       |
| `EventCard` (Inbox)                                        | what an email changed: stage move, phrases that matched, Undo            |
| `StageTimeline`                                            | a job's moves with their source, Undo on the latest                      |
| `RunProgress`                                              | slow work as a list of steps; finished steps stay when a later one fails |
| `ErrorAlert`                                               | the server's message and **Try again** when retrying can help            |
| `EmptyState`                                               | what belongs here and the one next action                                |
| `UntrustedText`, `Prose`, `EvidenceList`, `SideBySideDiff` | text from outside, shown as text, never HTML                             |
| `ConfirmDialog`                                            | destructive or irreversible steps; focus starts on Cancel                |
| `Icon`                                                     | every Tabler icon: outline, stroke 1.8, size 14 / 16 / 20 / 22           |

Icons are decorative (hidden from screen readers) unless they are the only content of a
control, which then has its own `aria-label`. Some older parts of the job workspace still
draw Tabler icons directly (all hidden from screen readers); a global rule gives them the same
1.8 stroke.

## Actions and feedback

- **One primary (filled) button per view**, the next step. Secondary actions are outlined
  (`variant="default"`), tertiary ones `subtle`. Destructive actions turn red only inside their
  confirmation.
- Labels say what happens ("Apply fix", "Undo change", "Add application"), never OK/Submit.
- Every reversible action shows the same notice with **Undo** (board moves, Inbox changes,
  Overview's latest move).
- Recovery sits next to the failure: Retry inside a failed run step, **Try again** in the alert
  above the list that did not load. Loading states have the layout's shape; empty states say
  what belongs there.
- With the offline stack every result carries a "Fixture data" badge and the header keeps the
  "Offline demo data" flask.

## Focus, keyboard and motion

- One focus style: a 3 px `--jc-color-focus` outline with 3 px offset on `:focus-visible`
  (inputs: the same ring). "Skip to main content" is the first Tab stop.
- Everything works with the keyboard: board moves through each card's **Move or open** menu,
  the search palette (⌘K / Ctrl+K) is a combobox with a listbox, the bell is a dialog that
  traps and returns focus.
- Motion is short (150 ms, `--jc-duration`) and functional; `prefers-reduced-motion: reduce`
  removes animations and transitions (`respectReducedMotion` and `globals.css`).
- `e2e/accessibility.spec.ts` checks a keyboard-only journey with a visible ring at every stop,
  that every button and link on every page has a name (1280 and 390 px), and that nothing
  moves with reduced motion.

## Company logos

Logos come from Logo.dev, loaded by the browser (hotlinked with `fallback=404`, an origin-only
referrer, no proxy). No key, the Settings switch off, offline mode or a 404 all mean
**initials** on the same tile. The domain comes from strict rules (job boards and ATS hosts are
never used as the employer's domain) and the user can correct it on the job page. See the
README ("Company logos") and `docs/SECURITY.md`.

## Deliberate deviations from the mockups

The mockups in `docs/design/reference/` were the visual target; these differences are on
purpose (`REDESIGN_PLAN.md`, "Where the plan departs from the mockups"):

1. The Inbox shows **event cards** (sender, subject, what was detected, the matched job and its
   stage change, Undo, Open in Gmail), never an email body.
2. Find jobs' skills panel is a **Quick skills check**: each ✓ links to the CV line it came
   from, ⚠ says "not found in your documents", and a button runs the full fit analysis.
3. The chat's salary card shows its **basis** (figures, sources with dates, base vs total) and a
   "not enough data" state, not an "illustrative" figure.
4. A collapsible **Closed** column keeps rejected applications next to the mockup's four.
5. **Breadcrumbs only on nested pages**, no "Workspace /" prefix.
6. **No paperclip** in the chat composer; documents are added in Memory.
7. Help's practice mode uses a highlight ring and step text, not a drawn cursor, and makes no
   API call.
8. Notifications are **derived** from stored events, with one "seen" marker per user.
9. Search is a **command palette** (⌘K / Ctrl+K) with quick actions.
10. Gmail, ATS and discovery behaviour from the original prompt are "don't regress" checks.
11. Pixel comparison happens against our own baselines, not the mockups (below).
12. **URLs did not change** (`/board`, `/jobs`, `/cv`, `/gmail`, …); only labels did.
13. The **70-character measure** for reading text (Type, above).

Data differs too: companies and people are made up (decision 10), and CV Studio lists one
issue, not two (no current ATS source says mixed date formats break parsing). The list of
remaining visual differences per page is in `docs/design/PROGRESS.md` (P8).

## Visual regression tests

`e2e/visual.spec.ts` compares every route and `/dev/components` at 1280 × 800 and 390 × 844, in
light and dark (112 screenshots), with the baselines in `e2e/visual-baselines/`. They run only
in Docker, so fonts and their rendering are identical on every machine: the offline Compose
stack with a freshly seeded mockup fixture, and the official Playwright image of the version
in `package-lock.json`.

```sh
sh scripts/visual_baselines.sh                       # compare (from the repository root)
sh scripts/visual_baselines.sh --update-snapshots    # accept a deliberate change
VISUAL_ROUTES=board,overview sh scripts/visual_baselines.sh   # only some pages
```

A failed run leaves expected, actual and diff images in `web/test-results/visual/`. The
fixture is seeded on a frozen clock, 09:00 UTC on the day of the run (`VISUAL_NOW` changes it),
and every page's clock is pinned 15 minutes later, so the data's order and every "today" or
"3 hours ago" are the same whatever the hour of the run. Dates, weekdays, clock times and
"… ago" are still replaced by `[date]`, `[day]`, `[time]` and `[ago]` before each capture,
because the day of the run changes them. Don't run `npm run e2e` at the same time: it empties
`web/test-results/`, where this run writes its files. The tolerance is zero differing pixels. After `--update-snapshots`, look at every changed PNG
before committing it: a baseline is a decision about how the page should look.

## What was deliberately left out

Gradients, illustrations, coloured section backgrounds, more than one accent colour, icon-only
navigation and a pixel match with the mockups' sample data. If a page seems to need one of
them, the hierarchy is probably unclear; fix that first.
