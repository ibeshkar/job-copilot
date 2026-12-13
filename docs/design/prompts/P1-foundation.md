# P1 · Design foundation and app shell

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (sections "Technical
decisions" and "Phased plan → P1") and `docs/design/PROGRESS.md` first. You are doing
**Phase P1 only**. Study all six images in `docs/design/reference/` before you start.

## Goal

Make the whole app use the new design language through tokens, theme defaults and a new shell,
so every page already looks close to the mockups before any page-specific work.

## Step 0 · Housekeeping from the P0 report (do this first)

1. **Screenshots out of git.** P0 committed 108 PNGs (about 32 MB) under `docs/design/baseline/`,
   and every later phase would add as much again. Check that `HEAD` is the P0 commit
   (`redesign(p0): …`) and that `redesign/ui` has never been pushed (`git branch -vv` shows no
   upstream). If both are true:
   - add `docs/design/baseline/` and `docs/design/screenshots/` to `.gitignore` (the files stay
     on disk and keep working for comparisons);
   - `git rm -r --cached docs/design/baseline`;
   - `git commit --amend --no-edit` with **only** those two changes staged.
   If HEAD isn't the P0 commit or the branch was pushed, don't rewrite history: make a normal
   commit that removes them from tracking, and tell me.
2. Then commit the updated prompt files under `docs/design/prompts/` (they were changed after
   P0) as `docs(design): prompt updates after P0`.
3. **`npm run e2e` leaves the tree dirty.** `web/e2e/shell.spec.ts` rewrites the 48 committed
   PNGs in `web/e2e/screenshots/` on every run. Write them to a gitignored folder
   (`web/test-results/screenshots/` or similar) and stop tracking the old ones (the user guide
   uses `docs/assets/`, not these; check nothing else references them first).
4. **Avatar initials bug:** `initials()` in `src/components/shell/UserMenu.tsx` turns
   "Alex Novak (demo)" into "A(". Use only letters from the name's words (Unicode-aware, so
   "Łukasz Öz" gives "ŁÖ"), with a unit test. Do this as part of the new shell below.

## Tasks

1. **Tokens** (`web/src/theme/tokens.ts`): replace the palette with the values from the Final
   prompt's appendix and the plan (canvas `#F3F6FA`, surface `#FFFFFF`, lane `#F6F8FB`,
   border `#DCE3EE`, divider `#E8EDF4`, control border `#CBD5E1`, heading `#050713`, body
   `#181A23`, secondary `#475569`, muted `#596579`, primary `#0032FA` / hover `#002BD8` /
   pressed `#0022AB`, link `#0030DD`, active `#DDE9FD`, selected `#ECF2FE`, info `#E9F0FD` /
   `#B9CEFF`, focus `#2456ED`, extracted `#FEF5E4`, suggestion `#EAFDEC`, highlight `#FEF1D4`,
   error `#FEE2E2` / `#991B1B`). Add semantic tokens for stage dot and chip colours: Saved,
   Applied, Interview, Offer from the appendix, plus a neutral **Closed** (Rejected).
   Replace `pine` with a 10-shade `brand` tuple around `#0032FA` and `stone` with a cool
   `slate` tuple.
2. **Dark mode**: derive a navy/slate dark palette for every token (same names). Mockups are
   light only, so put a light/dark swatch page in `/dev/components` for my review. All pairs
   pass `tokens.test.ts` in both themes.
3. **Type**: self-host Inter variable (Latin + Latin-Extended split like today's fonts, OFL
   licence file included). Remove the serif heading font. Set the type scale from the appendix
   (page title 40/48 weight 750 tracking −0.035em, detail title 30/38, panel title 22/30, card
   title 18/24 weight 650, body 16/24, metadata 14/20, buttons and tabs 16/22 weight 600).
   Tabular numbers for dates and counts.
4. **Theme defaults** (`theme.ts`, `theme.components`): radius 10 for cards and controls, 14 for
   panels; controls 48 px (compact 40 px); Tabs with a 4 px primary underline; Badge as status
   chip; Button primary solid and secondary outlined white; focus ring 3 px with 3 px offset;
   150 ms ease-out transitions that respect reduced motion. Restyle Card, Paper, Menu, Modal,
   Drawer, Table, TextInput, Select, Tooltip and Notification the same way.
5. **Icon helper**: one `<Icon>` wrapper around Tabler outline icons (stroke 1.8; sizes 16, 20,
   22).
6. **App shell** (`src/components/shell/`): Mantine AppShell with a 264 px sidebar and 60 px
   header.
   - Sidebar: logo (white paper-plane in a 40 px blue rounded square plus the "Job-Copilot"
     wordmark), then the groups **Overview, Find jobs, Applications, CV Studio, Interview prep**
     │ **Inbox** (with the open Gmail review count), **Copilot Chat** │ **Memory**; at the bottom
     **Help**, **Settings**, then the account row (initials avatar + name). Overview and
     Interview prep don't exist yet: until P6, Overview links to `/board` and Interview prep to
     the board filtered to the Interview stage. Both are marked in PROGRESS.md as temporary.
   - Active item: blue-tinted fill, blue icon and text, `aria-current="page"`.
   - Under 960 px the sidebar is a drawer (focus trapped, returns on close); 220 px wide under
     1200 px.
   - Header: breadcrumb **only on nested pages** (plan, deviation 5), then on the right a search
     button and a bell (both hidden until P7 lands; no dead controls) and the avatar menu.
     Keep the offline badge, the AI-key banner and the colour-scheme switch.
7. **PageHeader v2**: 40 px title, one action area on the right, optional tabs row underneath.
   Apply it on every page.
8. **StageDot / StageChip** components using the new stage tokens, always with a text label.
9. Rename the visible labels: Board → **Applications**, Jobs → **Find jobs**, ATS CV review →
   **CV Studio**, Gmail tracking → **Inbox**, Copilot chat → **Copilot Chat**, "What I know about
   you" → **Memory** (keep that longer phrase as the Memory page's subtitle). URLs don't change.
   Update unit and e2e selectors in the same commit.
10. Update `/dev/components` so it shows every shared component in light and dark.
11. Rerun the baseline screenshot script into `docs/design/screenshots/p1/`.

## Done when

- [ ] No colour value outside `tokens.ts`; contrast tests pass for every pair in light and dark
- [ ] Every page renders inside the new shell and uses PageHeader v2
- [ ] Keyboard navigation, visible focus and the mobile drawer work at 390 px
- [ ] `/dev/components` shows every shared component and the dark palette swatches
- [ ] All checks in RULES.md are green

Commit as `redesign(p1): tokens, Inter, theme defaults and new app shell`, then stop and send
the phase report. Include 3 or 4 screenshots in light and dark so I can review the dark palette.
