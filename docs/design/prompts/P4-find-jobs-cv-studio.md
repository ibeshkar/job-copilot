# P4 · Find jobs and CV Studio

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (gap analysis → Find jobs
and CV Studio, deviation 2, phase P4) and `docs/design/PROGRESS.md` first. You are doing
**Phase P4 only**. P2 must be approved. Targets: `docs/design/reference/02-find-jobs.png` and
`docs/design/reference/03-cv-studio.png`.

This is the largest phase. Do Find jobs first, commit it, then CV Studio, and commit that.

## Part A · Find jobs (`/jobs`, `/jobs/sources`)

### Backend

1. **Saved searches**: add `name` (nullable) and `pinned` (bool) to `SearchRecord`, with a
   migration. Endpoints to save (name + pin) the current search, rename, unpin and delete;
   `GET /searches` returns pinned ones first. Per-user isolation tests.
2. **Quick skills check**: `GET /discovery/listings/{id}/skills-check` compares the listing's
   skills (tags plus a fixed skill vocabulary matched in the title and description) with the
   user's indexed documents using the existing **lexical** retrieval (`app/rag/lexical.py`). For
   each skill: `found` (with `chunk_id`, `doc_name` and a short snippet) or `not_found`. No model
   call. Cache the result per listing and document-index version. Tests for found, not found,
   no documents, other user's documents never used.

### Frontend

1. Header: "Find jobs" + a **Saved searches** button (Menu with pinned searches; save, rename,
   delete).
2. One search bar: role/keywords field + location field (pin icon) + primary **Search**. Under
   it the filter menus: Remote & hybrid, Experience, Date posted, All sources (with counts per
   source). Keep every existing criterion (keywords any/all, language, include-unknown);
   advanced ones go in a "More filters" menu.
3. `SplitView` (new shared component): results list about 39% / detail about 61%. Under 960 px
   it switches between list and detail and keeps the selection and scroll position. The
   selected result is in the URL (`?listing=ID`).
4. Results header: "N jobs" and a sort menu (Best match, Newest).
5. Result card: logo, role, company, location · mode, source label ("LinkedIn alert", "Stepstone
   alert", "Arbeitnow", "Greenhouse", "Manual") · age, and the "…" menu (open posting, hide,
   ungroup). Selected card: blue outline and selected fill.
6. Detail pane: large logo, title (30/38), company · location, chips for known facts only (work
   mode, language, posted date; never invented employment type); **Apply on company site** (opens
   the apply link through the existing endpoint; afterwards a non-blocking "Did you apply?"
   prompt calls confirm-applied) and **Save** / **Saved**.
7. **Quick skills check** panel (info background): title "Quick skills check", ✓ for skills
   found (the CV document name and line, linking to it in Memory/documents), ⚠ "Not found in
   your documents" for the others, and **Run full fit analysis** (saves the job if needed and
   starts the existing workflow). Plus **Tailor my CV →** to CV Studio → Tailor with the job
   preselected. Short text under the panel: "Word match against your documents. The full fit
   analysis checks evidence."
8. "About the role" / description in a readable column (max about 70 characters per line),
   shown as untrusted text, as today.
9. Restyle `/jobs/sources` (LinkedIn, Stepstone, XING alert import, Arbeitnow, Greenhouse boards)
   in the same language.

## Part B · CV Studio (`/cv`, `/cv/[documentId]`)

### Backend

1. ATS findings: for PDF documents add, where the excerpt is found exactly, `page` and
   `boxes` (list of `[x0, y0, x1, y1]` in PDF points) using `pdfplumber` character positions,
   computed when the review runs and stored with the finding. When there's no exact match, leave
   them empty. Tests with the synthetic two-column and header CVs.
2. The mockup shows an "Inconsistent date format" issue, but no ATS check produces it today
   (P0 note). Add it only if a current ATS vendor source supports dates as a parsing problem
   (for example dates the parser can't read). Record the source and date in the rubric like
   the other checks. If no source supports it, don't add it, and list it in PROGRESS.md as a
   deliberate difference.
3. An endpoint that serves the original uploaded PDF to its owner only (if one doesn't exist),
   with `Content-Disposition: inline` and the same security headers as other downloads.

### Frontend

1. Header: "CV Studio" + **Upload CV** (secondary) + **Export CV** (primary with a menu: PDF,
   Word). Export uses the approved revision exactly as today.
2. Tabs: **ATS review** | **Tailor to job** | **Versions** (existing panels moved into tabs; the
   selected tab is in the URL).
3. ATS review layout: document preview about 56% / review about 44%.
   - Preview (PDF): `pdfjs-dist` loaded with a dynamic import on this page only, worker
     bundled locally; toolbar with file name, zoom (−, %, +) and page (‹ 1 / 2 ›); white page on
     the lane background; highlights drawn from `boxes` for the selected issue, with a small
     comment marker. Keyboard: zoom and page buttons labelled.
   - DOCX, or a PDF where rendering fails: the existing reading-order view styled as a page.
   - Review panel: "ATS readability", summary "N checks passed | M issues" (no score). Each issue
     is an `IssueCard` (expandable): title, one-line impact, **Extracted** (amber), **Suggested
     fix** (green), **Apply fix** / **Dismiss** (existing accept/reject). Passed checks listed
     with ✓. "View extracted text ↗" opens the existing extracted-text view.
   - The scanned-PDF notice and the disclaimer stay.
4. Tailor to job and Versions: restyle the existing panels (side-by-side diff, approve revision,
   tailoring questions) with the new components.

## Visual review

Screenshot both pages with the mockup fixture at 1585 × 992 next to their references; list and
fix differences. Also 1280, 768, 390 px and dark mode.

## Done when

- [ ] The reference search works on fixture sources (and live Arbeitnow if the network allows;
      say which you ran)
- [ ] Opening "Apply on company site" never marks a job Applied; confirming does (e2e)
- [ ] Every ✓ links to an indexed document chunk; missing skills show ⚠; no model call
      (test asserts zero model calls)
- [ ] Saved searches: save, rename, pin, delete, restore; isolated per user
- [ ] Accepting a fix creates a new revision; the original stays; PDF/Word export and
      re-extraction tests still pass
- [ ] DOCX shows the reading-order view; a PDF with no exact excerpt match shows no box
- [ ] `pdfjs-dist` isn't in any other page's bundle (check the build output)
- [ ] All checks in RULES.md are green

Commit as `redesign(p4a): Find jobs …` and `redesign(p4b): CV Studio …`, then stop and send the
phase report.
