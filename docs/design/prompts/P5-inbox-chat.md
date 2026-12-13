# P5 · Inbox and Copilot Chat

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (gap analysis → Inbox and
Copilot Chat, deviations 1, 3 and 6, phase P5), `docs/GMAIL.md` and `docs/design/PROGRESS.md`
first. You are doing **Phase P5 only**. P2 must be approved. Targets:
`docs/design/reference/04-inbox.png` and
`docs/design/reference/05-chat.png`.

Do Inbox first and commit it, then Chat and commit that.

## Part A · Inbox (`/gmail`)

The privacy model doesn't change: **no email body, excerpt, raw payload or attachment is stored,
logged, traced, embedded or sent to a model**. Add a test that inspects the Gmail tables' columns
and fails if a body-like column appears.

### Backend

1. `GET /gmail/updates?tab=all|review|alerts&cursor=…`: one paginated, per-user list built from
   `GmailEvidence`, open `GmailReviewItem`s and `AlertImport`s, newest first. Each item: id,
   kind, sender name/domain, `company_domain`, subject (already truncated), received time,
   detected type ("Interview invitation", "Application received", "Rejection", "Job alert"…),
   the matched phrases (`signals_json`), the matched job (id, title, company), the stage change
   (from → to) with its event id, the review state, and `thread_id`.
2. **Interview time proposal**: during sync, local deterministic rules (no model) look for a
   date and time in **interview** messages (English and German formats: "December 16 at 10:00
   CET", "16.12. um 10 Uhr", …). Keep only the resulting datetime and timezone as a
   *proposed* value on the evidence row; never the text around it. The UI asks the user to
   confirm, which sets the job's `next_action_date` and next action "Interview". Tests with
   fixture messages in both languages, plus ambiguous ones that produce no proposal.
3. Open in Gmail: build `https://mail.google.com/mail/?authuser={account email}#all/{thread_id}`
   on the client. Check it opens the thread for a real account if one is available; otherwise
   write in PROGRESS.md that it's unverified. Fallback link: a Gmail search for the subject.

### Frontend

1. Header: "Inbox"; the Gmail chip "Synced N min ago" and **Sync now**. Tabs: **All updates**,
   **Needs review** (count), **Job alerts**. When Gmail isn't connected, show the existing
   consent and setup flow in the new style instead of the list.
2. `SplitView` about 37% / 63%. List: search field (filters the loaded items on the client),
   rows with logo, company, short type line, time, and a status chip ("Board updated" green,
   "Needs review" amber, "Job alert" neutral). The selected row has a blue leading edge.
3. Detail, as an `EventCard` (**no message body**): sender + time + "Open in Gmail ↗"; the
   subject as a title; "What we detected": type plus the matched phrases as small chips; then
   the "Application updated" panel (logo, role at company, StageChip from → to, interview
   date/time when confirmed, **View application**, **Undo change**). Needs-review items show the
   candidate jobs and the existing confirm/dismiss actions. Alerts show "Imported N listings" and
   link to Find jobs filtered to that import.
4. Keep data controls (disconnect, delete imported data), the move timeline and the fixture demo
   reachable (a "Settings" link in the header to a restyled panel).

## Part B · Copilot Chat (`/chat`)

### Backend

1. `POST /chat/threads/{id}/messages/{message_id}/feedback` with `rating` (up/down) and an
   optional note (≤ 500 characters). If chat messages have no stable id today, add one (from
   the checkpointed message, never the message index) before building this. Feedback is stored with user, thread, message, model, provider and
   prompt versions (reuse the provenance helpers). Re-rating updates; per-user isolation tests.
2. Tool results that the UI renders as cards: make sure the message API returns the
   **structured** output of `estimate_salary` (range, currency, period, base/total, number of
   figures, sources with title, URL and date, location, seniority, enough-data flag) and of
   `research_company` (name, domain, short facts with source links). If they're only returned as
   text today, add a structured field. No change to what the tools compute.

### Frontend

1. Layout: conversation about 70% / **Recent chats** about 30% on the right (existing
   `ThreadList`), **New chat** primary in the header. Narrow screens: recent chats in a drawer.
2. Messages: user bubbles on the right (selected fill) with the avatar; Copilot answers on the
   left with the logo mark, readable width (about 70 characters).
   Answers are plain text today, so model lists show as "-Range …" lines (P0 baseline note).
   Render a **safe Markdown subset** (paragraphs, lists, bold, italic, inline code, links that
   open in a new tab with `rel="noopener noreferrer"`) with a renderer that never outputs raw
   HTML (for example `react-markdown` without `rehype-raw`; ask before adding it if no Markdown
   renderer is in `package.json`). Text from web sources stays marked as untrusted. Add tests
   that `<script>`, `<img onerror>` and `javascript:` links render as inert text.
3. **Company card**: logo + "Company · City", then the answer text with source links.
4. **Salary card** (info background): "Role · City", the range in large tabular numbers, then a
   line like "Annual base salary, gross EUR · based on 7 figures from 4 sources · updated 12 Dec"
   and the source list (collapsed). Not enough data → a clear "Not enough salary data" state, no
   range. Never the word "illustrative".
5. Under each answer: Copy (copies the plain text), 👍 / 👎 (feedback endpoint; 👎 opens an
   optional note) with accessible labels and pressed state.
6. Follow-up chips from **templates** keyed by the tools used in that answer (salary → "Compare
   with {other company in the user's board}", "Draft a salary reply"; company → "What do they
   build?", "Prepare interview questions"; …). Clicking one fills and sends the composer.
7. Composer: "Ask a follow-up…" with a send button (no paperclip; a small "Add documents" link to
   Memory instead). Keep tool toggles, the approval card, the setup notice, retry, and
   untrusted-text marking.

## Done when

- [ ] No body-like column in Gmail tables (test) and no body text in any API response (test)
- [ ] Undo from the Inbox restores the previous stage; syncing twice makes no duplicates
- [ ] Interview-time proposals: confirmed ones set `next_action_date`; ambiguous text
      proposes nothing
- [ ] Salary card shows its basis and sources, and the not-enough-data state
- [ ] Chat feedback is stored with message, model and prompt versions, scoped to the user
- [ ] Follow-up chips make no extra model call
- [ ] Side-by-side reviews at 1585 × 992 for both pages, plus 1280, 768, 390 px and dark
- [ ] All checks in RULES.md are green

Commit as `redesign(p5a): Inbox …` and `redesign(p5b): Copilot Chat …`, then stop and send the
phase report.
