# Gmail application tracking

Connect a Gmail mailbox read-only, find application mail in a window the user chose, link
it to board cards with evidence, and move a card when a message clearly confirms a stage.

- Setting up Google OAuth (local testing, and separately the requirements for public
  distribution): [GMAIL_SETUP.md](GMAIL_SETUP.md).
- Code: `app/gmail/` (package layout in `app/gmail/__init__.py`), API in
  `app/api/routers/gmail.py`, synthetic mailbox in `data/fixtures/gmail/mailbox.json`.

> **What was verified.** Everything on this page is covered by offline tests: the synthetic
> mailbox, and Google's token, revoke and Gmail endpoints replaced by an in-memory stub
> (`tests/gmail_fakes.py`). **The live Google flow was not exercised**: no OAuth client
> credentials exist in this environment. See "Not verified live" at the end.

## 1. What the user sees, in order

1. **Status** (`GET /gmail/status`): connected or not, masked address, window, last
   successful sync, next sync, "reconnect needed", and whether the data is `live` or
   `fixture`.
2. **Explanation before connecting** (`GET /gmail/consent-info`): the scope in plain words,
   what is read, what is stored, what never happens, and the chosen window. Connecting
   requires `consent_acknowledged: true`.
3. **Connect**: Google sign-in (`POST /gmail/oauth/start` → Google →
   `GET /gmail/oauth/callback`), or in offline mode the demo mailbox
   (`POST /gmail/fixture/connect`).
4. **Limit**: a date range and/or one Gmail label (`PUT /gmail/window`, `GET /gmail/labels`).
5. **Preview** (`POST /gmail/preview`): what an import would do. Nothing is written.
6. **Import** (`POST /gmail/import`): the user's explicit choice. Only now are cards created
   and evidence stored, and only now does the background sync start.
7. **Sync**: in the background every `GMAIL_SYNC_INTERVAL_MINUTES`, and on demand
   (`POST /gmail/sync`).
8. **The Inbox** (`GET /gmail/updates?tab=all|review|alerts&cursor=…`, section 6a): every
   kept message and imported job-alert email, newest first, with the review queue
   (`GET /gmail/review`, accept / reject), **why a card moved**
   (`GET /gmail/jobs/{job_id}/evidence`), **undo** (`POST /gmail/events/{event_id}/undo`)
   and the interview time to confirm (`POST /gmail/evidence/{id}/interview/confirm|dismiss`).
9. **Disconnect** (`POST /gmail/disconnect`) and **delete imported data**
   (`DELETE /gmail/data`).

## 2. Access: read-only, nothing else

- The only scope requested is `https://www.googleapis.com/auth/gmail.readonly`. There is no
  send, modify or delete permission anywhere in the code
  (`tests/test_gmail_oauth.py::test_no_other_google_scope_appears_anywhere_in_the_integration`).
- The scope Google returns is compared with exactly that one. A grant with more, less or a
  different scope is revoked and discarded (`ScopeMismatchError`). The same check runs on
  every token refresh.
- Hosts called: `accounts.google.com` (the browser's consent page), `oauth2.googleapis.com`
  (token, revoke) and `gmail.googleapis.com`. `GoogleHttp.request` refuses any other host and
  any non-HTTPS URL before sending.
- Gmail methods used, all `GET` under `/gmail/v1/users/me`: `profile`, `labels`, `messages`
  (list), `messages/{id}` (get), `history` (list). Attachments are never requested.
- Every Google call goes through `GoogleHttp` → `app/utils/deadline.py::call_with_retries`:
  one retry owner, at most 3 attempts, a 30-second budget per call (10 seconds for a
  revoke), each attempt's timeout taken from what is left, `Retry-After` honoured on 429.
  A whole sync has its own budget (10 minutes for "Sync now" and the import, 2 minutes per
  mailbox in the background); when it runs out the sync stops at a checkpoint and continues
  next time.

## 3. Sign-in security

| Property | How |
|---|---|
| `state` | 32 random bytes; stored only as a SHA-256 hash, with the user id and the hash of the session cookie that started the sign-in. Valid 10 minutes, single use (deleted on the first callback, valid or not). A new sign-in invalidates the previous link. |
| Session binding | The callback must arrive with the same session cookie and the same signed-in user. The callback is a browser redirect and cannot carry the CSRF header; `state` is its protection. |
| PKCE | `code_challenge` (S256) on the consent URL; the verifier is stored Fernet-encrypted and sent with the code exchange. |
| Redirect URI | Fixed in the server's settings (`GOOGLE_REDIRECT_URI`); never taken from a request. After the callback the browser is sent to `GMAIL_RETURN_PATH` (a path on the same origin) with `?gmail=connected` or `?gmail=error&reason=<code>`. |
| Tokens at rest | Access and refresh token as one Fernet ciphertext (`TOKEN_ENCRYPTION_KEY`) in `gmail_account.token_ciphertext`. Never returned, never logged; `TokenSet.__repr__` hides them. |
| Missing key | Outside offline mode, without a valid `TOKEN_ENCRYPTION_KEY` the sign-in is refused with `gmail_token_key_missing` (HTTP 503) and setup instructions. There is no unencrypted fallback. |
| Refused refresh | `invalid_grant` → the mailbox is marked `reconnect_needed`, background sync stops, the page offers "Reconnect". Reconnecting the same address keeps the cursor and the imported data. |

## 4. What is searched and how mail is classified

**Search.** The mailbox is searched, not read end to end. `app/gmail/queries.py` builds the
Gmail `q` strings from fixed German and English phrase lists plus the window dates; nothing
from an email or a free-text field can change a query. Searches: applications the user sent
(`in:sent`), receipts ("Ihre Bewerbung", "Eingangsbestätigung", "your application", …),
outcomes ("Vorstellungsgespräch", "Absage", "Vertragsangebot", "interview invitation", …),
generic words only next to a word about applications, and mail from applicant-tracking
systems (Greenhouse, Lever, Workday, Personio, SmartRecruiters, …). Job-alert senders are
searched only for portals the user opted in for; their domains come from discovery's own
list (`app.discovery.links.PORTAL_DOMAINS`, the one `detect_portal` reads, including
country domains such as stepstone.at), so there is no second list of portal senders.

**Classification** is rule-based and runs on the server (`app/gmail/classify.py`). Kinds:
`application_sent`, `application_received`, `interview_invitation`, `offer`, `rejection`,
`recruiter_outreach`, `job_alert`, `other`. Each result lists the words that matched and a
confidence. Rules that are part of the design:

- A rejection needs an explicit rejection phrase. **Silence is never a rejection**: no code
  path creates a transition from the absence of mail.
- "We will invite you if your profile fits" is a receipt: interview and offer phrases inside
  a conditional sentence do not count.
- **A recruiter's interest is not an application.** It never creates or moves a card. If it
  names an employer already on the board it goes to the review queue; otherwise nothing is
  kept.
- **A job alert belongs to discovery.** It is handed to `app.discovery.alerts.import_alert`
  only when `alerts_enabled(portal)` is true for that portal; its body is not read
  otherwise. It never becomes a card or an evidence row. `detect_portal` decides which
  sender is a portal. The sync reports an alert as imported only when discovery really
  imported it (not for `already_imported`, `reason="not_an_alert"` or `"sender_mismatch"`).
  An alert handed over during the first import, or one that arrived before the user started
  it, is passed as `backfill=True`: its jobs are the backlog and never show as "New" in a
  saved search (`docs/DISCOVERY.md` §13.5).
- **A portal's mail about an application is not an alert.** Portals send both kinds from
  the same address. A receipt ("Your application was sent to …") or a message whose
  subject is about an application the user sent (discovery's `is_application_mail`, plus
  the classifier's own check) is judged by the same rules as an employer's mail: a
  rejection that LinkedIn passes on moves the matched card; "your application was viewed"
  confirms no stage and is dropped. Neither is handed to discovery.

### External model processing: off, and absent

No mailbox content is sent to any model. There is no setting that enables it and no code
path that could: `app/gmail/` does not import the LLM layer. Enabling model processing of
mail would need a separately documented and permitted data path (Google's Limited Use rules
for restricted scopes apply, see GMAIL_SETUP.md) and the user's informed opt-in. That is
deliberately out of scope here.

## 5. Matching a message to a card

`app/gmail/match.py` scores every card against the message's evidence:

| Evidence | Effect |
|---|---|
| Thread | The message is in a Gmail thread already linked to the card. |
| Requisition id | The same id on a linked message or in the card's posting text, notes or link. A different id counts against the card. |
| Employer | Sender domain or extracted employer name against the card's company (legal forms ignored). For ATS senders the employer comes from the display name or the subject. |
| Role | Title similarity (gender marks, seniority words, common abbreviations normalised). A clearly different role counts against the card. |
| Dates | A reply dated before the card's application date counts against it. |

Outcomes:

- **Clear** → the stage the message confirms is applied through the board.
- **Uncertain** (for example two open cards at the same employer and no role or id named) →
  review queue, with the candidate cards and the reasons. Never applied automatically.
- **No card** → for a sent application or a receipt that names employer and role, exactly
  one new card is created (if the user allowed card creation at import). A later reply
  without a card is a review item; it never creates a card on its own.

Unclear wording (confidence below 0.8) is never applied automatically.

## 6. Board changes

Every stage change goes through `board.transition(job_id, to_status, source="gmail",
source_ref="gmail:<message id>", evidence_at=<email date>, reason=…, session=…)`. The board
stores the previous stage, the email's date and the source reference, and enforces:

- the same message moves a card at most once, also after an undo;
- a manual correction newer than the message wins;
- newer evidence already applied wins over older mail arriving late;
- evidence never moves a card backwards (except to Rejected).

When the board declines a move the message is still linked to the card, with the board's
reason ("You changed this card after the message was sent, so your change is kept.").
`GET /gmail/jobs/{job_id}/evidence` returns, per message, the kind, date, sender domain,
subject, matched words and the move (`from_status`, `to_status`, `evidence_at`,
`source_ref`, `reason`, `can_undo`). Undo calls `board.undo`, which records a manual
correction, so no mail re-applies the move.

## 6a. The Inbox

`GET /gmail/updates` (`app/gmail/updates.py`) is one per-user list of
- the kept messages (`gmail_evidence`, except rows still `pending`), each with its review
  item when there is one, the card it is about (as the card is now) and its move;
- the imported job-alert emails (`discovery_alert_import`): portal, counts, and whether the
  import kept its listing ids (then Find jobs opens exactly those:
  `GET /discovery/listings?alert_import=<id>`, UI `/jobs?view=saved&alert=<id>`).

Newest first by the email's date; on the same moment messages come before alerts, then the
higher id. Tabs: `all`, `review` (messages with an open review item) and `alerts`. Pages of up
to 100 rows; `next_cursor` is an opaque key of the last row (base64 of date, kind and id),
and a malformed cursor answers 422. `counts` gives each tab's size, `gmail_account` the
connected address for "Open in Gmail" (null for the demo mailbox). Each row's `state` is
`board_updated`, `needs_review`, `job_alert`, `linked`, `dismissed` or `undone`.

Nothing in a row comes from a message body: subject, sender domain and name, the matched
words, extracted employer/role/requisition id, and the move. `tests/test_gmail_updates.py`
checks that no sentence of any fixture body appears in any Inbox, evidence or review response,
and that no Gmail table has a column for message text.

**Interview time proposal.** For an *interview invitation* the sync reads the body (in
memory, as for classification) and `app/gmail/interview_time.py` looks for one date with a
time next to it, with fixed rules, no model: English ("December 16 at 10:00 CET",
"Tuesday, Dec 16th, 2:30 pm (UTC)", "at 10:00 CET on December 16") and German
("am 16.12. um 10 Uhr", "16. Dezember 2026 um 14:30 Uhr", "16.12.2026, 10:00 Uhr MEZ").
CET/CEST/MEZ/MESZ read as Europe/Berlin, UTC/GMT as UTC; **a time without a zone is read as
Europe/Berlin** (the app's market). A date without a year is this year's, or next year's when
this year's is more than half a year before the email. No proposal when anything is unclear:
no date, a date without a time, a relative day ("next Tuesday"), two different times ("Monday
or Tuesday"), a day in the past or more than a year ahead. Only the moment (UTC), its zone and
the proposal's state (`proposed` / `confirmed` / `dismissed`) are kept on the evidence row
(`interview_at`, `interview_tz`, `interview_state`), never the text around it. Confirming
(`POST /gmail/evidence/{id}/interview/confirm`) sets the card's next action to "Interview"
with that date and time through the same path as editing it on the board; dismissing changes
nothing on the card. Both work once; a message without a card cannot be confirmed.

**Open in Gmail** is built in the browser:
`https://mail.google.com/mail/?authuser=<connected address>#all/<thread id>`, or a Gmail search
for the subject when the thread id cannot be used. Demo messages say "Sample message, not in
Gmail" instead. Not verified against a real account (section 11).

## 7. Sync engine

Checked against Google's [Gmail synchronization guide][sync] and the
[`users.history.list` reference][history] (both read on 2026-12-01).

**Full sync (the import).** For each fixed search: `messages.list` page by page
(`nextPageToken`), then per new message `messages.get` with `format=metadata` (From, To,
Subject, Date); `format=full` only when the headers look like application mail and the
classifier needs the text. When all searches are listed, the collected evidence is applied
to the board oldest first, so an application creates its card before the reply that answers
it, whatever order Gmail lists them in.

**Incremental sync.** `history.list(startHistoryId=<cursor>, historyTypes=messageAdded)`
(plus `labelAdded` and `labelId` when the user limited the sync to a label), page by page.
The cursor advances to the response's `historyId` when there is no `nextPageToken`.

**Expired cursor.** Google: an out-of-date `startHistoryId` "typically returns an HTTP 404
error code" and the client "should perform a full sync"; history is "typically valid for at
least a week, but in some rare circumstances may be valid for only a few hours". On a 404
the engine runs a full sync **bounded** to the days since the last successful sync (one day
of overlap, never earlier than the user's window start; the whole window if there was no
successful sync yet).

**Where the cursor comes from.** The guide suggests storing the `historyId` of the most
recent message of the list. This engine lists only search results, so the newest *matching*
message can be months old and its history id already expired. It therefore reads the
mailbox's current `historyId` from `users.getProfile` **before** listing and uses that:
mail arriving during the listing is then delivered again by history, where it is a no-op.
This is a deliberate deviation and is covered by the stub only (see "Not verified live").

**Consistency.** One database transaction per batch holds the evidence rows, the card moves
they cause (`board.transition(..., session=session)`) and the checkpoint
(`sync.save_checkpoint`). A crash leaves all three or none
(`tests/test_gmail_sync.py::test_a_failure_after_the_move_rolls_back_move_evidence_and_checkpoint`).

**Cursor fields** on `gmail_account`: `history_id`, `history_page_token`; for a full sync in
progress `sync_phase` (`listing` / `applying`), `listing_query_index`,
`listing_page_token`, `listing_after`, `pending_history_id`.

| Situation | Behaviour |
|---|---|
| Pagination | Page token persisted after every page, together with that page's evidence. |
| Duplicate delivery | A message with an evidence row is skipped; the unique key `(account_id, message_id)` and the board's `source_ref` check are the second and third line. |
| Restart mid-sync | The next sync continues from the persisted phase and page token; finished searches are not repeated. |
| Two syncs at once | A lease on the account row (10 minutes, renewed at every checkpoint). The second caller gets `mode: "busy"`. Leases are cleared at API startup. |
| Rate limit / outage | Bounded retries; then the error is recorded as `last_error`, and the background sync tries again one interval later. |
| Deleted message | A 404 on `messages.get` skips the message. |

**Background sync.** `app/gmail/scheduler.py` runs one daemon thread, started from the API's
`STARTUP_HOOKS` and stopped from `SHUTDOWN_HOOKS`. Every 30 seconds it selects mailboxes
that are connected, imported and whose `next_sync_at` has passed, and syncs each inside
`use_user(...)` as its owner. `next_sync_at` is stored, so a restart keeps the cadence.
Disconnecting, a needed reconnect and deleting the imported data all set `next_sync_at` to
NULL. `GMAIL_SCHEDULER_ENABLED=false` switches the thread off. One API process is the
supported deployment (the same scope as `docs/PERSISTENCE.md`).

## 8. What is stored, and what never is

Per job-related message (`gmail_evidence`; migration 60 adds the interview-time columns to
databases made before them):

| Kept | Notes |
|---|---|
| Gmail message id, thread id | To link, to de-duplicate, to reference the source email. |
| Internal date | The evidence date for the board. |
| Direction | `sent` or `received`. |
| Sender **domain** | For sent mail the recipient's domain. No address. |
| Sender display name | Only when it is the employer's name (ATS senders). |
| Subject | At most 200 characters, control characters removed. |
| Kind, confidence, matched rule phrases | The rule phrase that matched and where (subject or body), at most 6 of 80 characters. Words a phrase leaves free (a role, a company, "video" in "invite you to a video interview") are kept as "…" (`classify._matched_words`), so only the rule's own wording is stored. On read every signal is matched again against the phrase tables (`classify.rule_phrases`): older rows are served the same way, and a signal no phrase matches whole is dropped. The Inbox shows them grouped: "In the subject: …", "In the email: …". |
| Employer, role, requisition id | Extracted values. |
| Card link, outcome, event id | What the message did. |
| Interview time, zone, state | Interview invitations only: the proposed start (section 6a). |

Also stored: the mailbox address (shown masked), the encrypted tokens, the cursor, and
review items (candidate card ids, scores, reasons).

Never stored: message bodies, snippets, attachments or their names, recipient lists,
addresses of senders, and **anything about mail that is not job-related** (it is dropped
after classification; recruiter outreach that matches no card and job alerts leave no
evidence row either). Bodies exist in memory only while a candidate message is classified.
Logs contain no subject, body, address or token.

A preview's rows (date, sender domain, subject, kind, proposed action) are stored as the
result of its run so the page can show them; they are deleted when the import runs and
with "delete imported data".

## 9. Disconnect and deletion

- **Disconnect**: the tokens are deleted and `next_sync_at` cleared first, then the refresh
  token is revoked at Google (`POST https://oauth2.googleapis.com/revoke`). The answer says
  whether Google confirmed (`revoked: true`), could not be reached (`false`: the user is told
  to remove the access in their Google account as well), or there was nothing to revoke
  (`null`, the demo mailbox). Imported data stays unless `delete_imported_data` is set.
- **Delete imported data**: evidence, review items, stored previews and runs, and the
  cursor. Cards stay by default; `delete_created_cards` also removes the cards the import
  created. A disconnected mailbox is then forgotten entirely.
- **Delete all my data** (the account-wide action) revokes and removes all of the above
  through the hook in `app/gmail/__init__.py`.
- Deleted SQLite rows stay in free pages until `VACUUM` (known gap, `docs/SECURITY.md` §5).

## 10. Offline mode and the synthetic mailbox

With `JOBCOPILOT_OFFLINE=true` Google is never contacted. `POST /gmail/fixture/connect`
connects `data/fixtures/gmail/mailbox.json`: invented people and employers (German and
English), relative dates. Every response carries `data_origin: "fixture"`. The mailbox has
"steps": step 0 exists at connection time; `POST /gmail/fixture/advance` lets the next
batch arrive, which the next sync finds through history.

| Step | Messages |
|---|---|
| 0 | Four sent applications (one with a reference number), a direct receipt, a Greenhouse receipt, a LinkedIn "application was sent" receipt, two recruiter messages, job alerts from LinkedIn, Stepstone and XING, unrelated mail (a newsletter, an invoice with a PDF, a private reply, a portal notification). |
| 1 | An interview invitation in the thread of the first application (delivered twice), an ambiguous reply from an employer with two cards, a rejection, an interview invitation matched by requisition id. |
| 2 | An offer, a reply the user wrote, a recruiter follow-up. |

A demo mailbox is never synced outside offline mode, and a real mailbox never inside it.

### Offline acceptance demo

```bash
# Terminal 1: the API on a throwaway data folder. Pick a free port (8010 is an example).
# RUNS_INLINE=true makes preview / import / sync answer with the finished run, so the demo
# needs no polling; without it they answer "queued" and you poll GET /runs/{id}.
export RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false \
       COOKIE_SECURE=false STARTUP_KEY_CHECK=false RUNS_INLINE=true
uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8010
```

```bash
# Terminal 2
B=http://127.0.0.1:8010/api/v1; J=$(mktemp)
c() { curl -s -b $J -c $J -H 'X-Requested-With: jobcopilot' -H 'Content-Type: application/json' "$@"; echo; }

c $B/auth/register -d '{"email":"demo@example.com","password":"correct horse battery"}'
c "$B/gmail/consent-info"                                          # the explanation
c $B/gmail/fixture/connect -d '{"consent_acknowledged":true}'      # data_origin: fixture
c $B/gmail/preview -d '{}'          # → run id; then:  c $B/gmail/preview
c $B/gmail/import -d '{}'           # 6 cards created; then:  c $B/gmail/sync/latest
c -X POST $B/gmail/fixture/advance  # new mail arrives
c -X POST $B/gmail/sync             # interview → card moves; ambiguous reply → review
c $B/gmail/review                   # one open item with two candidate cards
c $B/gmail/jobs/1/evidence          # why the card moved (previous stage, date, gmail:m020)
c -X POST $B/gmail/sync             # again: nothing changes
c -X POST $B/gmail/events/7/undo    # undo the move (event id from the evidence above)
c $B/gmail/disconnect -d '{}'       # tokens deleted, next_sync_at null
c -X DELETE $B/gmail/data           # imported data deleted, cards stay
```

These commands were run against a local server on 2026-12-01 (fixture data) and gave: 6
cards created; after new mail 3 cards moved and 1 review item; the second sync "No new
application mail."; undo back to `applied`; disconnect with `next_sync_at: null`.

The same journey as an automated test:
`uv run pytest tests/test_gmail_acceptance.py -q`.

## 11. Not verified live

No Google OAuth client exists in this environment, so these points rest on Google's
documentation and on the in-memory stub only:

- the real consent screen, code exchange, refresh and revoke answers;
- that Google's token endpoint accepts the PKCE parameters for a "Web application" client
  that also sends its client secret (the web-server guide read on 2026-12-01 does not
  mention `code_challenge`; Google documents PKCE for installed apps). If Google rejected
  them, the sign-in would fail at the consent step, not silently lose protection: `state`
  and the session binding do not depend on PKCE;
- Gmail's real search results for the fixed queries (the fixture evaluates the same syntax,
  not Gmail's ranking or tokenisation, in particular for German compound words);
- real history behaviour: using the profile's `historyId` as the first cursor, `labelId`
  filtering, and how soon a cursor expires;
- "Open in Gmail": that `#all/<thread id>` with `authuser=<address>` opens the thread in the
  right account (Gmail's address format is not documented as an API);
- quota behaviour under a large mailbox. The engine reads messages one by one (no batch
  requests) and relies on bounded retries.

The classifier is a fixed set of rules tested on the synthetic mailbox and on table cases.
Real mail will contain wording it does not know; such mail is ignored or sent to the review
queue, never applied automatically.

[sync]: https://developers.google.com/workspace/gmail/api/guides/sync
[history]: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list
