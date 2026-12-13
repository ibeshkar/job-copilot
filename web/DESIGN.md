# Design notes

Job-Copilot is a working tool for one anxious task: applying for jobs. People read long texts
in it (postings, their own CV, drafted letters), compare them, and make many small decisions.
The design serves reading and deciding. It should feel like a well-set document, not like a
dashboard template.

All values live in `src/theme/` (`tokens.ts` is the only file with colour values).

> **Redesign in progress (Dec 2026).** Phase P1 replaced the look described in parts of this
> file: cool slate neutrals and a blue primary (`#0032FA`) with a derived navy dark scheme,
> Inter for headings and text (40 px page titles, no serif), 48 px controls, a 264 px grouped
> sidebar with icons and a 60 px header, and a 3 px focus ring with 3 px offset. Where a
> section below names Source Serif, Public Sans, "pine" or "stone", `src/theme/` and
> `docs/design/REDESIGN_PLAN.md` are authoritative. Phase P8 rewrites this file. The reading
> rules (70-character measure, 16/24 body text, one primary action per view, never colour
> alone) still hold.

## Type

- **Headings: Source Serif 4. Body and controls: Public Sans.** A serif for titles gives pages
  the feel of a document the user owns (a CV, a letter) and separates "what this is" from
  "what you can do" without relying on size alone. Public Sans is a plain, slightly wide sans
  with clear numerals; it stays legible at 14 px in dense controls.
- Both are self-hosted variable fonts (`next/font/local`, OFL licences next to the files), split
  into Latin and Latin-Extended so names like "Łukasz" render in the same face. No font CDN.
- Scale: body 16 px / 1.55 for reading; controls, tables and navigation 14 px; small print
  12.5 px. Headings 28 / 21 / 17 / 15 px, weight 600, balanced wrapping. Few sizes on purpose.
- Running text is capped at about 70 characters per line (`<Prose>`, `--jc-prose-width`).
- Numbers in tables use tabular figures.

## Colour

- **Warm neutral surfaces** ("stone"): an off-white page (`#F5F4EF`) with white cards, and a
  warm near-black in the dark scheme. Paper-like, calm, and it lets the few colours mean
  something.
- **One accent: deep pine green** (`#0C5F58`; `#74BEB4` in dark). It is used for the primary
  action, links, the current navigation item and the focus ring — nothing decorative.
- **Colour otherwise means status**, from one table (`src/theme/status.ts`), always with a text
  label and an icon:

  |                   | tone    |
  | ----------------- | ------- |
  | Saved             | neutral |
  | Applied           | blue    |
  | Interview         | violet  |
  | Offer             | green   |
  | Rejected          | red     |
  | Needs your review | amber   |
  | Running           | blue    |
  | Failed            | red     |
  | Interrupted       | orange  |
  | Done              | green   |
  | Fixture data      | amber   |
  | Live              | green   |
  | Your upload       | neutral |

- Contrast is tested, not assumed: `src/theme/tokens.test.ts` checks every text/background
  pair (4.5:1) and every control border and focus ring (3:1) in the light and the dark scheme.
  Input borders use the stronger border colour for that reason.
- Light and dark follow the system by default; the header toggle overrides and is remembered.

## Space and density

- A 4 px grid (8 / 12 / 16 / 24 / 32). **Compact density**: controls default to Mantine's `sm`,
  the header is 52 px, the sidebar 240 px. A job seeker's board and review screens hold a lot;
  compact controls leave the room to the content, while reading text stays at 16 px.
- Small radii (4 px controls, 6 px cards) and borders instead of shadows: flat, quiet surfaces.
  Shadows are reserved for things that float (menus, dialogs).
- Content width is capped at 72 rem; prose at 70 ch.

## Layout and navigation

- Desktop (≥ 768 px): fixed header and a text-only sidebar in the order of the journey — Board,
  Jobs, ATS CV review, Copilot chat, Gmail tracking, What I know about you, Help, Settings.
  Labels are words, not icons: eight destinations are few enough to read.
- Narrow screens: the sidebar is removed from the page (not just hidden off-screen) and the
  same list opens in a drawer from a burger button; focus is trapped in it and returns on close.
- The current page is marked with a pine bar, a card-like background and bold text
  (`aria-current="page"`), so it does not depend on colour.
- Every page starts with the same header block: serif `<h1>`, one line of explanation, actions
  on the right.

## Actions

- **One primary (filled pine) button per view** — the next step in the journey. Secondary
  actions are outlined (`variant="default"`), tertiary ones `subtle`. Destructive actions are
  red only inside the confirmation dialog, where focus starts on Cancel.
- Button labels say what happens ("Analyse fit", "Delete job"), not "OK"/"Submit".
- Recovery sits beside the thing that failed: Retry inside the failed step of a run, the error
  above the list that did not load.

## Feedback

- Slow work is shown as a list of steps that fills in; finished steps stay when a later one
  fails. Nothing spins without saying what it is doing.
- Empty screens say what belongs there and offer the one next action.
- When the server runs on built-in sample data, an amber "Offline demo data" badge stays in the
  header, and results carry a "Fixture data" badge.

## Focus and motion

- One focus style everywhere: a 2 px pine outline with 2 px offset, keyboard only
  (`:focus-visible`). A "Skip to main content" link is the first Tab stop.
- Motion is functional and short (drawer, menus); `prefers-reduced-motion` removes it.

## What was deliberately left out

Gradients, illustration, card shadows, coloured section backgrounds, icon-only navigation and
more than one accent colour. If a page seems to need one of them, the hierarchy is probably
unclear — fix that first.
