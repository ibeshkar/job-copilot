# Job-Copilot redesign: analysis and implementation plan

13 Dec 2026 · Source: the Claude doc "Job-Copilot redesign: analysis and implementation plan". All 11 decisions accepted; P9 added the same day.

## Summary

Restyle the app on the Mantine setup it already has, in nine phases, then add a tenth phase (P9) that brings in new matching jobs every day. Applications is the first visual milestone, and it needs your approval before the other pages follow. The new look itself is cheap. Every colour in the 28 CSS modules already comes from one token file, so swapping the palette and fonts changes the whole app at once. The real cost is about ten features the mockups assume but the app doesn't have yet, such as an Overview page, notifications, global search, saved searches, a CV page preview, guided tutorials and chat feedback.

- **Already working, needs a new look:** the board with undo, job search with sources and apply rules, ATS review with accept/reject and export, Gmail review and undo, chat threads, salary and company research, interview sessions, memory.
- **Shown in the mockups but missing:** see the gap analysis. Most of these are small backend additions. Three are medium: the CV page preview, the inbox updates list, and notifications.
- **Where I'd differ from the mockups:** no email bodies in Inbox, an honest label on "How your CV matches", sources on the salary card, and no "Workspace /" breadcrumb (details in its own section).
- **About the Final prompt:** sections 4 to 8 ask Claude Code to build things that already exist and passed on 13 Dec 2026 (2,186 backend tests, 889 web tests, offline evals). Turn those sections into "don't break this" checks. Otherwise the redesign time goes into re-auditing finished work.

## Baseline

The web app has a clean design-token setup, so a full restyle is safe as long as values change in `src/theme/` and not page by page. This was read from the repository on 13 Dec 2026, read-only.

| Area | Today | What it means for the redesign |
| --- | --- | --- |
| Stack | Next.js 16.4, React 19.3, Mantine 9.8, Tabler icons 3.55, TanStack Query, generated OpenAPI client | Keep all of it. No new UI framework needed. |
| Styling | 28 CSS modules (5,071 lines) with zero hard-coded colours; every colour is a `--jc-*` variable built from `tokens.ts` | Changing token values restyles every page at once. |
| Contrast checks | `tokens.test.ts` checks every text/background pair for WCAG AA in light and dark | The new palette is checked automatically. Add the new pairs to it. |
| Type | Self-hosted Public Sans plus serif headings, h1 is 28 px serif, no font CDN | Switch to self-hosted Inter, bold sans headings, 40 px page titles. |
| Palette | Warm stone neutrals, pine-teal accent `#0C5F58` | Replace with cool greys and blue `#0032FA`. White text on it is about 7.4:1. |
| Navigation | Text-only sidebar, 8 items: Board, Jobs, ATS CV review, Copilot chat, Gmail tracking, What I know about you, Help, Settings | Add icons, groups and counts. Rename the labels but keep the URLs. |
| Pages | 17 routes, 11 feature folders, about 30,000 lines of feature TSX | Large surface: restyle through shared components first. |
| Board | 5 stages (Saved, Applied, Interview, Offer, Rejected), filters, native drag, "Move to…" menu for keyboard and touch, history with undo | Card anatomy and a List view are new. Moving cards already works. |
| Tests | Web: 71 files, 889 unit tests. Browser: 9 Playwright specs that mostly select by role (887) and test id (486), plus 27 Mantine class or attribute references | Restyling is low-risk for tests. Renamed labels and headings break role-name selectors, so update those in the same commit. |
| API | About 130 routes: chat threads, discovery searches/listings/apply-link/confirm-applied, ATS documents/suggestions/revisions/exports/tailoring, Gmail evidence/review/undo/sync, memory, interview sessions, salary estimate, company research | Most mockup content already has an endpoint. Gaps are listed next. |
| Data limits | `Job` has no company domain, location or work mode columns (location and remote policy live in `posting_json`). `GmailEvidence` keeps subject (truncated), sender name/domain, kind, matched phrases, employer, role and thread id, and **never the body**. | Logos need a domain field. Inbox can't show message text. |

## Gap analysis by screen

About half of what the mockups show exists and only needs restyling. About a third is partly there. The rest is new. **Exists** = an endpoint and UI are in place. **Partial** = the data exists but the UI or a field is missing. **Missing** = new backend and UI work.

### Applications

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| 4 stage columns with dot and count | Exists | 5 columns including Rejected | Restyle; decide where Rejected goes |
| Company logo on card | Missing | Company name only | `CompanyLogo` + domain field |
| "Berlin · Hybrid" | Partial | In `posting_json` or the saved listing | Add `location` and `work_mode` to the board response |
| "Saved Dec 12", "Applied Dec 9" | Partial | `status_changed_at`, `applied_at` stored | Format on the card |
| Interview time row with Gmail mark | Partial | `next_action_date` exists; Gmail doesn't extract times | Show `next_action_date`; extracting times from email is optional |
| "Offer received" chip | Exists | Offer stage | Restyle |
| Board / List tabs | Missing | Board only | Accessible, sortable table view |
| Filter / Sort | Partial | Filters exist, no sort | Add sort (date, company, stage age) |
| Add application, "+ Add" per column | Partial | Add job modal | `POST /jobs` needs an optional starting stage |
| "Synced 2 min ago" | Exists | Gmail `last_success_at` | Restyle |

### Find jobs

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| Search, location, filter chips | Exists | `SearchForm` | Re-layout as one bar plus filter menus |
| Saved searches | Partial | Search history per criteria (`SearchRecord`) | Add name and pinned flag, rename, delete |
| List + detail split, selected outline | Partial | Card list; `GET /listings/{id}` | Two-pane layout that keeps the selection |
| "LinkedIn alert · 2h ago" | Exists | Source labels and age | Restyle |
| Best match sort, "24 jobs" | Exists | Criteria score | Restyle |
| How your CV matches (✓ / ⚠) | Missing | "Matched" shows search criteria, not the CV | Skills check against the user's indexed CV, citing the CV line |
| Apply on company site, Save | Exists | apply-link, save, confirm-applied | Restyle; keep "opening a link is not applying" |
| Tailor my CV | Partial | ATS revision-to-job link exists | Open CV Studio → Tailor with the job preselected |
| Hybrid / Full-time chips | Partial | Work mode stored, employment type not | Show only facts that are known |

### CV Studio

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| Tabs: ATS review, Tailor to job, Versions | Partial | All three exist as panels | Turn them into tabs |
| Page preview with zoom and page nav | Missing | Extracted text view | PDF rendering in the browser |
| Highlighted region on the page | Missing | Findings carry an excerpt | Text positions from `pdfplumber` (PDF only) |
| Extracted / Suggested fix / Apply fix / Dismiss | Exists | Findings and edits accept/reject | Restyle as one issue card |
| "4 checks passed · 2 issues" | Partial | Findings and rubric | Count summary; still no overall ATS score |
| Upload, Export PDF/DOCX, extracted text | Exists | — | Restyle |

### Inbox

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| Two-pane list + detail | Partial | Review queue and move timeline are separate | One updates list endpoint (evidence + alert imports) |
| Tabs: All / Needs review / Job alerts | Partial | Data exists in three places | Filters on that list |
| Email body | Not allowed | Bodies are never stored, by design | Structured event card instead |
| Sender, subject, time | Exists | Subject (truncated), sender name/domain, date | Restyle |
| Applied → Interview with Undo | Exists | Event + undo endpoint | Restyle |
| Interview date and time | Missing | Not extracted | Optional local extraction the user confirms |
| Open in Gmail | Missing | `thread_id` stored | Link built from thread id; check the format works |
| Search messages | Missing | — | Filter on the client over the loaded list |

### Copilot Chat

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| Recent chats, New chat, composer | Exists | `ThreadList`, threads API | Move the list to the right; restyle |
| Company card with logo | Partial | `research_company` returns text | Structured card from tool output |
| Salary range card | Partial | `estimate_salary` returns a sourced range | Card with basis and sources |
| Copy, thumbs up/down | Missing | Ratings exist for drafts only | Copy on the client; message feedback endpoint |
| Suggested follow-ups | Missing | — | Templates per tool used (no extra model call) |
| Paperclip attachment | Missing | Chat takes no files | Leave out (see deviations) |

### Help

| Mockup element | Status | Today | Needed |
| --- | --- | --- | --- |
| Guided tutorials with steps, progress, practice | Missing | 4-step overview, help bot, FAQ, privacy note | Tutorial content + a client-only practice sandbox |
| Search guides | Missing | — | Filter over tutorial and FAQ titles |
| Help bot | Exists | Not in the mockup | Keep as a tab |

### Shell and pages without a mockup

| Element | Status | Today | Needed |
| --- | --- | --- | --- |
| Sidebar with icons, groups, counts | Partial | Text-only | Icons, Inbox review count, active style |
| Overview | Missing | `/` redirects to `/board` | Activity endpoint + dashboard |
| Interview prep (top level) | Partial | Per job; `GET /interview/sessions` lists all | List page of jobs in Interview plus recent sessions |
| Global search | Missing | — | Search endpoint scoped to the user |
| Notifications | Missing | — | Derived feed + last-seen marker |
| Memory ("What I know about you") | Exists | Not in any mockup | Restyle, keep its meaning |
| Settings, login, register, welcome | Exists | — | Restyle |

## Company logos

Use Logo.dev behind a small provider adapter, loaded by the browser, with deterministic initials whenever the domain is uncertain or the image fails. The hard part isn't the image API. It's knowing the employer's real domain, and that the browser tells the provider which companies the user is looking at.

| Provider | Free use | Attribution | Store or proxy logos | Useful features | Fit |
| --- | --- | --- | --- | --- | --- |
| [Logo.dev](https://www.logo.dev/docs/logo-images/introduction) | 500,000 image requests a month ([pricing](https://logo.dev/pricing)) | Only for commercial projects on the free plan ([rules](https://www.logo.dev/docs/platform/attribution)) | Browser cache 24 h; storing copies needs the paid API and licence ([caching](https://www.logo.dev/docs/platform/caching)) | `fallback=404`, `theme`, `retina`, `size`, `format`, name lookup `img.logo.dev/name/{brand}`, publishable key limited to your domains | **Recommended.** The 404 fallback lets the app show its own initials. |
| [Brandfetch](https://docs.brandfetch.com/logo-api/guidelines) | Free, public client ID | None | Must hotlink; scripted fetches are redirected | Domain, ticker, ISIN; brand search by name | Good backup; switchable in the adapter |
| Clearbit | — | — | — | — | Shut down on 8 Dec 2025 ([notice](https://www.logo.dev/docs/clearbit-logo-docs)); don't use |
| Initials only | Free | None | Nothing leaves the app | Deterministic colour from the name | Always the fallback; the default in offline mode and tests |

### How it should work

1. **Find the domain on the server, once per company.** Check sources in this order and store the result as `company_domain` with `company_domain_source` (`user`, `posting`, `greenhouse`, `gmail`, `name-lookup`):
   1. A domain the user typed in the job details (always wins).
   2. The posting or apply URL's host, reduced to its registrable domain, **unless** it belongs to a job platform (greenhouse.io, lever.co, personio.de, workday, smartrecruiters, join.com, arbeitnow.com, linkedin.com, stepstone.de, xing.com, …).
   3. The sender domain of a Gmail match, with the same platform blocklist and mail services (gmail.com, outlook.com, mailgun, sendgrid) excluded.
   4. Name lookup only when the name is distinctive: longer than 3 characters, not a common word, and one clear result. Otherwise leave it empty.
2. **Render in the browser.** Use `<img src="https://img.logo.dev/{domain}?token=pk_…&size=…&retina=true&format=webp&fallback=404" referrerpolicy="origin" loading="lazy">`. On error or a missing domain, show initials in the same 8 px rounded box, at 24 px in rows, 32 to 40 px on cards and 48 px on details. Set `alt=""` when the company name is next to it.
3. **No proxy and no server cache on the free plan.** Logo.dev's [fair-use page](https://logo.dev/docs/platform/fair-use) rules out a server that fetches its images and passes them on, and storing logos needs the paid licence. The browser's 24-hour cache is enough at this scale.
4. **Privacy.** Every logo request tells Logo.dev the user's IP address and an employer domain. Add a Settings switch "Show company logos (loaded from Logo.dev)", mention it in the privacy note, and turn logos off in offline mode. `referrerpolicy="origin"` sends only the app's origin, never the job URL. Add `img.logo.dev` to the CSP `img-src`.
5. **Configuration.** Use `NEXT_PUBLIC_LOGO_DEV_KEY` in `.env.example` and the README, with a note that a personal or class project needs no attribution. If the project ever becomes commercial on the free plan, add a footer link.

**Done when** these show the right result: known employers, a Greenhouse-hosted posting (the employer's logo, not Greenhouse's), ambiguous names (initials), no key, a 404 image, offline mode, dark mode, and old jobs saved before the domain field existed.

## Where the plan departs from the mockups and the Final prompt

The mockups are a strong visual target, but several details would make the product less honest, less private or harder to maintain. These are the changes I recommend, most important first.

| # | Mockup or prompt shows | Recommendation | Why |
| --- | --- | --- | --- |
| 1 | Inbox shows the full email ("Hi Esmaeil, We'd like to invite you…") | An event card: sender, subject, date, what was detected ("interview invitation"), the phrases that triggered it, the matched job, the stage change, Undo and Open in Gmail | The app deliberately never stores bodies. Showing them would mean fetching mail on every view or storing it, and both break the privacy model. |
| 2 | "How your CV matches: Kotlin — listed in your CV" for every search result | Label it **Quick skills check**. Each ✓ links to the CV line it came from, ⚠ says "not found in your documents", and a button runs the full evidence-based fit analysis | A real fit analysis is a paid model run. A cheap check is fine if it says what it is and cites its source; "listed in your CV" without proof breaks the app's no-invented-claims rule. |
| 3 | Salary card: "€85,000 – €100,000, illustrative annual base salary" | Show the range with what it's based on: number of figures, sources with dates, base vs total, location, seniority, and a "not enough data" state | The salary tool already refuses to guess. The card must show that, not hide it. "Illustrative" is mockup wording, not product wording. |
| 4 | 4 board columns, no Rejected | 4 columns by default plus a collapsible **Closed** column (Rejected) with its count | Hiding Rejected loses history and undo targets. Collapsing keeps the mockup's look. |
| 5 | Breadcrumb "Workspace / Find jobs" on every page | Breadcrumbs only on nested pages (Applications / Zalando — Senior Android Engineer) | "Workspace" is a level that doesn't exist; on top-level pages it repeats the title. |
| 6 | Paperclip in the chat composer | Leave it out. Link to "Add documents" in Memory instead | Chat has no attachment pipeline. An upload there would bypass the document ingest and trust rules. |
| 7 | Help practice with a drawn mouse cursor | Highlight ring + step text read by screen readers; practice runs only in the browser, with no API calls | A cursor graphic means nothing to keyboard users. A client-only sandbox makes "won't affect your board" true by construction. |
| 8 | Notifications with stored read state and dedup (Final prompt) | Start with a **derived** feed (review items, stage moves, interviews within 48 h, failed runs) plus one `notifications_seen_at` per user | Same user value with no new event table to keep in sync. Add stored per-item state only if needed later. |
| 9 | Global search as a header icon | Mantine Spotlight (`@mantine/spotlight`) as a command palette on ⌘K / Ctrl+K and the search icon | One component gives search, keyboard navigation and quick actions, and it's an official Mantine package. |
| 10 | Final prompt sections 4 to 8 (Gmail, ATS, discovery, six findings, production) | Keep them as "don't regress" checks, not tasks | They were built and verified on 13 Dec. Re-running them as tasks invites churn in tested code. |
| 11 | Final prompt: compare screenshots to the mockups at 1585 × 992 | Seed a fixture that mirrors the mockup data, review side by side, then lock Playwright `toHaveScreenshot` baselines in Docker | A pixel diff against a mockup always fails (different data and fonts). Baselines catch the regressions that matter afterwards. |
| 12 | New page names | Keep the URLs (`/board`, `/jobs`, `/cv`, `/gmail`) and change only the labels | Renaming routes breaks bookmarks and many test URLs for no user benefit. |
| 13 | Serif-free, dashboard-like density everywhere | Keep a readable measure (about 70 characters) for postings, CVs, letters and chat answers | The app's main job is still reading long text. That rule from the current DESIGN.md is worth keeping. |

## Technical decisions

Change the look in this order: tokens, then theme defaults, then shared components, then pages. Each layer restyles everything above it, so pages need little work of their own.

### Design tokens and theme

- **Tokens (`tokens.ts`):** swap the values to the mockup palette (canvas `#F3F6FA`, surface `#FFFFFF`, border `#DCE3EE`, primary `#0032FA`, focus `#2456ED`, …) and add the new semantic tokens: `lane`, `selected`, `active`, `info`, `infoBorder`, `extracted`, `suggestion`, `highlight`, and stage dot/chip pairs for Saved, Applied, Interview, Offer and Closed. Every new text pair goes into `tokens.test.ts`, so WCAG AA is checked in both themes.
- **Mantine colours:** a 10-shade `brand` tuple built around `#0032FA` replaces `pine`. A cool `slate` tuple replaces `stone`. `primaryShade` is set per theme.
- **Dark mode:** the mockups are light only. Derive a navy and slate dark palette with the same token names, and check it with the same contrast test. This is design work that has no reference, so it needs your review in phase 1.
- **Type:** self-host Inter variable (OFL) with `next/font/local`, the same pattern as today's fonts, so there's no CDN. Drop the serif heading font. Use tabular numbers for dates and counts. Sizes follow the Final prompt's appendix (page title 40/48 at weight 750, card title 18/24, body 16/24, metadata 14/20).
- **Shape and spacing:** 4 px grid; corners 10 px on cards and controls, 14 px on panels; 48 px primary and 40 px compact controls; sidebar 264 px, top bar 60 px, page padding 32 px (20 px below 1200 px, 16 px below 960 px).
- **Component defaults** go in `theme.components` and the Styles API: Button, ActionIcon, Card, Paper, Tabs (4 px underline), Badge (status chip), TextInput/Select (48 px), Menu, Modal, Drawer, Table, Tooltip, Notification. Avoid one-off overrides in page CSS.
- **Icons:** Tabler outline icons at stroke 1.8, size 20 in controls, 22 in the sidebar and 16 next to metadata, all wrapped in one `<Icon>` helper so stroke and size stay consistent.

### Shared components to build or rebuild first

| Component | Used by | Notes |
| --- | --- | --- |
| `AppShell` (Mantine AppShell) | All pages | Grouped sidebar with icons and counts, drawer under 960 px, header with search, bell and avatar |
| `PageHeader` v2 | All pages | 40 px title, one action area, optional tabs row |
| `StageDot`, `StageChip` | Board, Inbox, Overview, job details | Colour + label, never colour alone |
| `CompanyLogo` | Everywhere a company is named | Logo or initials, see logos section |
| `SplitView` | Find jobs, Inbox, Chat, Help | List and detail side by side; on narrow screens switches between them and keeps the selection and scroll |
| `FilterMenu` | Board, Find jobs | Outlined chip that opens a Menu with checkboxes |
| `IssueCard` | CV Studio | Extracted (amber), suggestion (green), Apply / Dismiss |
| `EventCard` | Inbox, job history | Stage change, date, reason, Undo |
| `EmptyState`, `RunProgress`, `ErrorAlert`, `UntrustedText`, `SideBySideDiff`, `EvidenceList` | Existing | Restyle only; keep behaviour and props |

Use `/dev/components`, which already exists, as the living style guide. Every shared component is shown there in light and dark.

### Backend additions (each with a migration, tests and a regenerated OpenAPI client)

| Change | Size | Phase |
| --- | --- | --- |
| Board response adds `location`, `work_mode`, `company_domain`; `POST /jobs` accepts a starting stage | S | 2 |
| `company_domain` + `company_domain_source` on `Job` and `JobListing`, resolver and backfill | M | 3 |
| Saved searches: `name`, `pinned` on `SearchRecord`; rename and pin endpoints | S | 4 |
| Skills check: compare listing skills/tags against the user's indexed CV chunks with lexical search, return matches with chunk ids | M | 4 |
| ATS findings carry page and bounding boxes for PDF excerpts (from `pdfplumber`) | M | 4 |
| Inbox updates list: one paginated, per-user endpoint over Gmail evidence, review items and alert imports | M | 5 |
| Optional: interview date/time found by local rules during sync, stored only as a *proposed* datetime the user confirms | M | 5 |
| Chat message feedback (up/down + optional note) linked to message, model and prompt versions | S | 5 |
| Activity feed across jobs (stage events, reviews, runs) for Overview and notifications | S | 6 |
| Global search endpoint (jobs, listings, companies, chat titles) for the current user only | S | 7 |
| `notifications_seen_at` per user + derived notifications endpoint | S | 7 |

P9 adds: daily-run fields and a lease on `SearchRecord` (M), a per-user timezone preference if missing (S), Adzuna and Bundesagentur adapters with fixtures and offline replacements (M each), an Indeed alert parser (S), and a "new since last viewed" marker per saved search (S).

### New frontend dependencies

- `pdfjs-dist` (through `react-pdf` or used directly) for the CV page preview, loaded only on CV Studio, with its worker bundled locally (no CDN).
- `@mantine/spotlight` for the command palette. Pin it to the same version as the other Mantine packages.
- Nothing else. No drag-and-drop library is needed: native drag plus the "Move to…" menu already covers mouse, keyboard and touch.

## Phased plan

The redesign runs in nine phases (P0 to P8), and P9 adds daily new jobs after it. You approve the look once, on Applications, before it spreads to other pages. Every phase ends with all checks green and one commit or PR.

```text
P0 Baseline ──> P1 Foundation ──> P2 Applications
                                        │  gate: you approve the look of Applications
             ┌──────────────┬───────────┴──┬──────────────────┐
             v              v              v                  v
         P3 Logos   P4 Find jobs +   P5 Inbox +        P6 Overview, Help,
                    CV Studio        Copilot Chat      Interview prep, Memory, Settings
             └──────────────┴──────┬───────┴──────────────────┘
                                   v
                              P7 Search ──> P8 Verify and hand over
                                                   │
                                                   v
                                            P9 Daily new jobs
```

P3 to P6 depend only on the shell and the shared components, so they can run in any order or in separate Claude Code sessions. **Must** = needed for the redesign to be complete; **Should** = strongly recommended; **Could** = valuable, can wait.

### P0 · Baseline and safety net — Must, small

Create branch `redesign/ui`. Record lint, types, unit, e2e, build and offline eval results. Capture screenshots of every route in light, dark and 390 px with the demo data. Add a synthetic **mockup fixture** (the jobs, companies, stages and messages from the six images) that loads in offline mode. Start `docs/design/PROGRESS.md` so another session can pick up the work.

- [ ] All existing checks pass and the numbers are written down
- [ ] Before-screenshots saved under `docs/design/baseline/`
- [ ] Mockup fixture loads with one command in offline mode

### P1 · Design foundation and shell — Must, medium

Tokens, Inter, theme defaults, icon helper, the new `AppShell` (grouped sidebar, counts, drawer, header with avatar), `PageHeader` v2 and status components. Rename the nav labels (Applications, Find jobs, CV Studio, Inbox, Copilot Chat, Memory) and update test selectors in the same commit.

- [ ] No colour value outside `tokens.ts`; contrast tests pass for every pair in light and dark
- [ ] Every page renders in the new shell; keyboard nav, focus ring and the mobile drawer work at 390 px
- [ ] `/dev/components` shows every shared component in both themes
- [ ] Unit and e2e suites green

### P2 · Applications (first visual milestone) — Must, medium

Card anatomy (logo slot, company, role, location · mode, date line, interview row, offer chip), stage columns with dots and counts, the collapsible Closed column, Board/List tabs, sort, per-column Add.

- [ ] Side-by-side review against the mockup at 1585 × 992 with the fixture; differences listed and either fixed or explained
- [ ] Move by drag, by menu and by keyboard; undo; the state survives a refresh
- [ ] List view is a real table with sortable headers and accessible names
- [ ] **Gate:** you approve the look before P3 to P6 start

### P3 · Company logos — Should, small to medium

The domain resolver and backfill, `CompanyLogo`, the Settings switch, CSP, offline fallback (details in the logos section).

- [ ] Every case listed under "Done when" in the logos section is covered by a test
- [ ] No logo request in offline mode, with the switch off, or without a key

### P4 · Find jobs and CV Studio — Must, large

Find jobs: search bar, filter menus, saved searches, `SplitView`, Quick skills check with cited CV lines, a Tailor my CV link. CV Studio: three tabs, the PDF page preview with zoom and page nav, highlighted issue regions (PDF), the issue cards, the summary line.

- [ ] The reference search "Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack Compose" works on fixture and live sources
- [ ] Opening "Apply on company site" never marks a job Applied; confirming does
- [ ] Every ✓ in the skills check links to an indexed CV chunk; a missing skill shows ⚠, never a guess
- [ ] Accepting a fix creates a new revision; the original stays; export and re-extraction still pass
- [ ] DOCX uploads show the reading-order view, because the page preview is PDF only

### P5 · Inbox and Copilot Chat — Must (Inbox), Should (Chat extras), medium to large

Inbox: updates endpoint, `SplitView`, tabs, `EventCard`, Open in Gmail, review actions, optional interview-time proposal. Chat: recent chats on the right, company and salary cards with sources, copy, feedback, follow-up chips.

- [ ] No email body, excerpt or attachment is stored, logged or sent to a model (a test checks the stored columns)
- [ ] Undo restores the previous stage; a second sync makes no duplicates
- [ ] Salary card shows its basis and handles "not enough data"
- [ ] Feedback is stored with message, model and prompt version, scoped to the user

### P6 · Overview, Interview prep, Help, Memory, Settings — Should, medium

Overview from the activity feed (counts link to filtered views, upcoming interviews, items to review, next actions, a first-use state). An Interview prep list page. Help: five guided tutorials with a client-only practice mode, guide search, the help bot as a tab. Memory: same meaning, clearer groups (profile, preferences, learned rules, chat history, documents), each with review, correct and delete where the API allows.

- [ ] Practice mode makes zero API writes (checked in an e2e test with request interception)
- [ ] Overview numbers match the board for the same user
- [ ] Login, register, welcome and settings use the new design and keep their validation

### P7 · Global search and notifications — Could, medium

Spotlight on ⌘K / Ctrl+K with results from the search endpoint. Bell with the derived feed and unread count.

- [ ] Two-user test: neither search nor notifications ever show another user's data
- [ ] Fully keyboard-operable; results link to the right page

### P8 · Verify and hand over — Must, medium

Full checks, Playwright `toHaveScreenshot` baselines in Docker for every route (light, dark, 1280, 768, 390), accessibility pass, long German labels, empty, slow and error states. Rewrite `web/DESIGN.md`, refresh `docs/assets/` screenshots and the user guide.

- [ ] All suites green; production build and Docker stack start; restart and resume still work
- [ ] Before and after screenshots for every page, with any remaining differences from the mockups listed
- [ ] README, DESIGN.md, USER\_GUIDE and the privacy note updated (logos, notifications)

### P9 · Daily new jobs — Should, medium to large

Runs after the redesign, because it needs saved searches (P4) and notifications (P7). Every morning, pinned saved searches run on their own, new matches appear in Find jobs marked **New**, and one notification says how many there are. Of the portals, only Indeed has an official MCP connector, and it works only inside Claude, so it can't feed the app. LinkedIn, StepStone and XING have no job-search API this project may use. They come in through their daily job-alert emails, which the Gmail sync already imports.

| Source | How it arrives | Work in P9 |
| --- | --- | --- |
| Arbeitnow, Greenhouse | Existing API adapters | Run them on a daily schedule |
| Adzuna | Official API, free key, about 1,000 calls a month | New adapter with a monthly call budget |
| Bundesagentur für Arbeit (Jobsuche) | Public search service with no official API status | New adapter, off by default, user opts in. **Removed on 15 Dec 2026**: its terms (§2a(3)) forbid automated access (DISCOVERY.md §13.2) |
| LinkedIn, StepStone, XING | Daily job-alert emails via Gmail | Already imported; add a setup guide per portal |
| Indeed | Daily job-alert emails via Gmail | New alert parser and opt-in |

Scraping portal pages and paid "scraper APIs" stay out: they break the portals' terms and can stop working at any time.

- [ ] A daily search runs at its local time after a restart, and exactly once with two API workers
- [ ] The same job from several sources counts once as new
- [ ] Adzuna stops at its monthly budget; Bundesagentur is off until switched on (source removed after P9)
- [ ] Indeed alerts import like the other portals, with no email body stored
- [ ] Provider requests contain only search criteria; no model calls
- [ ] One notification per run with new jobs, none for a run without

## Risks and challenges

The biggest risk is scope: the mockups quietly add about ten features, and one long Claude Code session that tries everything will leave many pages half done. The phase gate and the progress file are there to prevent that.

| Risk | Why it matters | Mitigation |
| --- | --- | --- |
| Scope creep | 9 phases, about 11 backend additions, 30,000 lines of UI | One phase per session; Must before Should; P7 can be dropped without hurting the redesign |
| Dark mode has no reference | All six mockups are light | Derive it from tokens in P1; you review it once; contrast tests enforce AA |
| Test churn from renamed labels | 887 role-based selectors use visible names | Rename labels in P1 and update selectors in the same commit; never weaken an assertion |
| Wrong company logo | A wrong brand next to a job looks careless and misleading | Strict domain rules, platform blocklist, initials when unsure, user can correct the domain |
| Logo privacy | The browser tells Logo.dev which employers the user views | Settings switch, origin-only referrer, off in offline mode, stated in the privacy note |
| Open in Gmail link format | Gmail's web URL with an API thread id works in practice but isn't documented | Test with the fixture and a real account; fall back to a Gmail search for the subject and sender |
| PDF preview cost | `pdfjs-dist` is large and needs a worker | Load it only on CV Studio, bundle the worker locally, keep the extracted-text view as fallback |
| Highlight accuracy | Matching an excerpt to page positions can miss on hyphenation or columns | Highlight only on an exact match; otherwise show the excerpt without a box |
| Inter changes text widths | Longer German labels can wrap or clip in 48 px controls | Test long German labels at 1280, 768 and 390 px in P8 |
| Losing reading comfort | Dashboard density works against long postings and letters | Keep a 70-character measure and 16/24 body text in reading areas |
| Mantine Styles API overrides | Deep overrides can break on Mantine upgrades | Prefer theme defaults and `classNames`; no `!important`; pin Mantine versions together |
| Model cost creep | Follow-ups, skills checks or notifications could call the model | None of the new features call a model; follow-ups are templates, skills check is lexical |
| Context limits in Claude Code | A large repo and a long prompt crowd out the code | Give it this plan plus one phase at a time; keep `PROGRESS.md` current |

## Additional improvements

These aren't in the mockups but would make the redesign feel finished. Each is small and builds on data the app already has.

- **Command palette actions:** besides search, Spotlight can offer "Add job", "Upload CV", "Sync Gmail" and "New chat", which gives power users a fast keyboard path.
- **"New since last visit" on saved searches:** show a count of new listings on each saved search. It's derived from stored results, with no background job.
- **Stage timeline on the job details page:** the move history already exists; show it as a vertical timeline with source icons (manual, Gmail, discovery) and the undo action next to the latest move.
- **Next action surfaced everywhere:** `next_action` and `next_action_date` exist but are easy to miss. Show them on cards, in Overview and in notifications.
- **Calendar export:** an `.ics` download for a confirmed interview time. No calendar permission is needed.
- **Skeletons that match the layout:** loading placeholders shaped like the real cards and panes, so pages don't jump when data arrives.
- **Consistent undo toasts:** every reversible action (move, dismiss, accept fix, delete) shows the same toast with Undo for a few seconds.
- **Board keyboard shortcuts:** arrow keys between cards and `M` for "Move to…", listed in Help.
- **Print and PDF view for a job:** posting, fit evidence and approved draft on one page, for interview prep.
- **Style-guide page as a test:** add `/dev/components` to the Playwright screenshot baselines, so a theme change shows its effect on every component in one diff.

## Decisions needed before implementation

All eleven recommendations were accepted on 13 Dec 2026, so the right-hand column is now the decision.

| # | Decision | Recommendation |
| --- | --- | --- |
| 1 | Keep URLs and rename only labels? | Yes |
| 2 | Rejected: collapsible Closed column, or hidden behind a filter? | Collapsible column |
| 3 | Landing page after login: Overview or Applications? | Overview, once P6 is done; Applications until then |
| 4 | Logo provider and default | Logo.dev, on when a key is set, with a Settings switch |
| 5 | Extract interview date and time from email as a proposed value you confirm? | Yes, stored as a datetime only, never text |
| 6 | Chat follow-ups from templates (free) or from the model (paid)? | Templates |
| 7 | Add `pdfjs-dist` for the CV page preview? | Yes, CV Studio only |
| 8 | Notifications: derived feed, or stored per-item read state? | Derived feed first |
| 9 | Final prompt sections 4 to 8: tasks, or "don't regress" checks? | "Don't regress" checks |
| 10 | Demo fixture: real brand names as in the mockups (Zalando, N26), or fictional companies? | Fictional names in the repo; real names only for local comparison screenshots |
| 11 | Dark mode: required in this redesign, or a follow-up? | Required, since it exists today and removing it would be a regression |

Added with P9 on 13 Dec 2026: the Bundesagentur source is opt-in and off by default, and Adzuna runs only when you add your own free key. The Bundesagentur source was removed on 15 Dec 2026 (its terms forbid automated access).

The Claude Code prompts for each phase are in `docs/design/prompts/` in the repository, next to a Markdown copy of this plan.
