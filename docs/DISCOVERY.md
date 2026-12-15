# Job discovery

How the app finds open roles, where they come from, what each provider allows, how results are
matched and de-duplicated, and how a discovered role becomes a board card.

**One sentence:** two live sources that need no key (Arbeitnow, and company boards on
Greenhouse) are read through fixed endpoints and filtered on this machine, and Adzuna is
searched with the server operator's free key; LinkedIn, Stepstone, XING and Indeed are covered
by importing the job-alert emails the
user already receives, plus a link to continue the search on the portal; saved searches can be
checked daily and mark what is new; every result says where it came from, and a card becomes
"Applied" only when the user confirms it or the mailbox sync finds evidence. (Adzuna, Indeed
and the daily runs came with P9: section 13. The Bundesagentur's Jobsuche came with P9 too and
was removed again: 13.2.)

**Analogy:** a newsstand and a mailbox. The app walks to two newsstands that hand out their
papers for free (the adapters) and reads them at home. For three clubs that only post
newsletters to members, it reads the newsletters the user chose to forward (alert emails). It
never climbs over a club's fence (no scraping), and it never rings a doorbell because an
address was printed in a paper (no link is fetched by the server).

Code: `app/discovery/` (layout in `app/discovery/__init__.py`), API in
`app/api/routers/discovery.py`, tests in `tests/test_discovery_*.py`.

---

## 1. Providers

Access was checked on **2026-12-01** against each provider's own pages (developer or partner
documentation, help centre, terms). "Opened" means the page was read on that date; where a
page could not be opened this is said, and nothing is filled in from memory.

| Provider | Integration in this app | Access | Coverage | Permitted use (source) | Missing for a live search |
|---|---|---|---|---|---|
| **Arbeitnow** | **Live search** (`adapters/arbeitnow.py`) | Open API, no key | The newest ads of Arbeitnow's boards for Germany, the UK, France, Switzerland and the Netherlands, 300 per page, newest first. Not a full market search | Free API, no key; the only documented parameter is `visa_sponsorship`. Terms, section 11: link back to arbeitnow.com required, "We may revoke the permission to use API at any time"; commercial use: "please get in touch and propose a monthly fee". The feed's own `meta.terms`: "please do not abuse" | Nothing |
| **Greenhouse Job Board API** | **Live search, one company per board** (`adapters/greenhouse.py`); the user adds boards by their token | Public company feed, no key for reading | Only the jobs of the companies whose boards the user added. Every result and the setup screen say "Only jobs of <company>" | Documented endpoint `GET /v1/boards/{board_token}/jobs`, `content=true` adds the description. Only the application POST needs Basic Auth. "Requests may be rate limited for security and traffic reasons." The documentation is written for a company's own careers page and has no wording on other uses | Nothing |
| **LinkedIn** | **Job-alert email import** (own opt-in) + link to continue on LinkedIn | Partner credentials required | Only the jobs LinkedIn emails the user. No live search | "Most permissions and partner programs require explicit approval from LinkedIn." The Talent APIs post or sync jobs for ATS partners; no endpoint to search postings is documented. "We are currently not accepting new partnerships for LinkedIn's Job Posting API." User Agreement 8.2 and the help page forbid bots, crawlers and scraping | LinkedIn Talent Solutions partner approval and a signed API agreement; even then no search API is documented |
| **Stepstone** | **JobAgent email import** (own opt-in) + link to continue on Stepstone | No public API | Only the jobs the JobAgent emails the user. No live search | `api.stepstone.com` documents job feeds from customers (pull/push XML) and "Stepstone Connect" apply/ATS integrations for HR-tech partners; no search interface. Terms of use (version of 27.04.2022) 4.3.4 and 4.3.5 forbid scraping, bots and scripts | A Stepstone customer or HR-tech partner agreement; even then no search interface is documented |
| **XING** | **Job-alert email import** (own opt-in) + link to continue on XING | **Not verified** (assumed: no public API). The API reports `access_verified: false` | Only the jobs XING emails the user. No live search | Not verified: `help.xing.com`, `dev.xing.com` and `www.xing.com/terms` all refused automated access on 2026-12-01 | Not verified; presumably a partner agreement, if XING offers one |

Sources, all accessed 2026-12-01:

- Arbeitnow: <https://www.arbeitnow.com/blog/job-board-api> (opened; "Last updated on August 1st,
  2026"), <https://www.arbeitnow.com/terms> section 11 (opened), the feed itself (called, see
  section 2). Pagination and rate limits are **not documented** on a page that could be read
  (the linked Postman documentation needs JavaScript); what the app relies on was observed live.
- Greenhouse: <https://docs.greenhouse.io/job-board.html> (opened). Pagination and caching of
  the jobs list are not mentioned there.
- LinkedIn: <https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access>,
  <https://learn.microsoft.com/en-us/linkedin/talent/>,
  <https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview>,
  <https://www.linkedin.com/help/linkedin/answer/a1341387> (prohibited software),
  <https://www.linkedin.com/legal/user-agreement> (effective 3 November 2025, section 8.2),
  <https://www.linkedin.com/help/linkedin/answer/a511279> (job alerts) — all opened. That no
  search endpoint exists is our reading of these pages; none of them says so in one sentence.
- Stepstone: <https://api.stepstone.com/> and its `knowledge-base/pull/` and `terms-of-use/`
  pages, <https://www.stepstone.de/e-recruiting/en/products/connect/>,
  <https://www.stepstone.de/content/at/at/help/jobagent.html> (JobAgent, an older Austrian help
  page), <https://www.stepstone.de/Ueber-StepStone/legal-notes/general-terms-use/> — opened.
  **Not verified:** the current applicant terms page
  (`…/rechtliches/nutzungsbedingungen-bewerber/`) opened without its text, so whether the 2022
  clauses still stand is unconfirmed; `…/faq/hilfe/jobagent.html` was not opened.
- XING: <https://help.xing.com/hc/de/articles/31499233653661>, <https://dev.xing.com/>,
  <https://www.xing.com/terms> — **none could be opened** (the hosts refuse automated
  access). Someone has to read these three pages in a browser to close this gap.

What "alert import" means: the user sets up a job alert on the portal (LinkedIn: search, then
the alert switch; Stepstone: a JobAgent with search criteria), the portal emails new matching
jobs, and the mailbox sync hands such an email to discovery **only if the user switched on
alert import for that portal**. A portal search link is navigation for the user; it is never
counted as a search result and the server never opens it.

## 2. Live verification

Run on 2026-12-01 with `python -m app.discovery.verify_live` (no credentials, a temporary
`RUNTIME_DIR`, nothing stored). It calls only the adapters' fixed endpoints and sends no
keywords.

| Provider | Request | When (UTC) | Answer | Result after mapping |
|---|---|---|---|---|
| Arbeitnow | `GET https://www.arbeitnow.com/api/job-board-api?page=1` and `?page=2` | 18:18:00 | HTTP 200 twice, `x-ratelimit-limit: 50`, `x-ratelimit-remaining: 49`, 300 ads per page, `links.next` set | 600 listings in 0.8 s; company 600, location 573, posting date 600 (30 Nov – 1 Dec); 36 remote, 10 hybrid |
| Greenhouse `gitlab` | `GET https://boards-api.greenhouse.io/v1/boards/gitlab/jobs?content=true` | 18:18:01 | HTTP 200, `meta.total: 243` | 243 listings in 0.6 s, all with link, language `en`, posting date; 222 remote by location text |
| Greenhouse `n26` | same endpoint, board `n26` | 18:19:59 | HTTP 200, `meta.total: 22` | 22 listings, links on `n26.com` (a board may link to the company's own site) |
| Greenhouse, a board that does not exist | same endpoint | 18:19:59 | HTTP 404 | typed error `board_not_found`, one request, no retry |
| LinkedIn, Stepstone, XING | none | — | — | No live check is possible: no search API is available to this app |

In total 4 requests went to Arbeitnow and 5 to Greenhouse (the script plus one saved copy of
each answer to check the shapes).

What the live answers changed in the code (each now has a test):

- Arbeitnow's feed mixes five country boards: links are on `arbeitnow.com`, `.co.uk`, `.fr`,
  `.ch` and `.nl`. The first run stored only 200 of 600 links, because only `arbeitnow.com` was
  accepted; all five are accepted now, anything else is still dropped. Re-mapping the saved
  answers afterwards gave 600 of 600 links.
- Some descriptions arrive entity-encoded twice; they are decoded layer by layer and stripped.
- The language detector labelled Dutch ads "en" and French ads "de"; it now knows German,
  English, French and Dutch and leaves the rest empty (on the 600 saved ads: 321 en, 163 de,
  70 fr, 43 nl, 3 not detected).

**Not verified live:** a real 429 from either provider (the back-off is tested against a
scripted one), the time window of Arbeitnow's limit of 50, Arbeitnow beyond page 2, and the
example query's result (no ad matched it in the 600 newest on that day, which says nothing
about the matcher; the fixtures test that).

## 3. Calls to providers

- **Fixed endpoints only.** The two URLs above are constants in the adapters. A Greenhouse
  board token must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` before it is put into the URL.
  Redirects are not followed. No other module of discovery makes a request.
- **One retry owner, one deadline** (`app/utils/deadline.py`): at most 3 attempts per request
  on timeouts, connection errors, 429 and 5xx; every attempt's timeout is what is left of the
  budget (at most 10 s); the wait between attempts comes out of the same budget. A search has
  25 s in total (`DISCOVERY_SEARCH_DEADLINE_SECONDS`), each source at most 15 s of it; adding a
  board 8 s; the copilot's `search_jobs` tool 20 s.
- **Rate limits.** A 429 is retried within those bounds, waiting as long as `Retry-After`
  says. If it stays, the source gets a back-off (`Retry-After`, else 60 s, at most 1 h) during
  which no request is sent at all, and the search reports `rate_limited` with the typed error
  `provider_rate_limited` and, if there are any, "Showing cached results from <time>".
- **Cache.** Pages and boards are kept in memory for 10 minutes
  (`DISCOVERY_CACHE_SECONDS`), shared by all users and by the copilot tool: the feeds are
  public and the provider counts requests per server. A restart empties the cache.
- **Partial results.** A failing source never fails the search. Each source reports `ok`,
  `partial` (some pages), `rate_limited`, `stale` (cached data after a failure), `failed` or
  `skipped` (out of time), with a typed `error` (`provider_rate_limited`,
  `provider_unavailable`, `provider_bad_response`, `deadline_exceeded`, `board_not_found`).
- **Size.** An answer larger than 40 MB is cut off and reported as unreadable.
- The copilot's `search_jobs` tool (`app/tools/job_search.py`) uses the same adapter, cache
  and back-off: one implementation.

## 4. Matching

Neither live source has search parameters, so the app downloads the newest listings and
filters them locally. Words match as whole words, without case or accents ("Java" is not
"JavaScript"; "Köln" is "Koln").

| Criterion | Rule |
|---|---|
| `role` | Every word must be in the **title**. Level words (Senior, Junior, Lead, …) are read as the seniority filter. Engineer, Developer and Entwickler count as the same word |
| `keywords_all` | Each must appear in the title, the tags or the description |
| `keywords_any` | At least one must appear there |
| `locations` | The listing's location names one of them (Munich = München, Cologne = Köln, …), **or** |
| `remote_in` | … the listing is remote and its location is inside one of these regions (the country, or one of its larger cities) |
| `work_modes` | remote, hybrid, onsite; empty means any |
| `seniority` | The level in the title; "senior" also accepts lead, principal and staff |
| `language` | The posting's language |
| `posted_within_days` | Posted in the last N days |
| `include_unknown` | Keep listings that do not state a filtered detail (default: yes) |
| `include_saved_listings` | Also match the user's imported alerts and manual entries (default: yes) |

The reproducible example, "Senior Android Engineer, Berlin or remote in Germany, Kotlin or
Jetpack Compose", is `role="Senior Android Engineer"`, `locations=["Berlin"]`,
`remote_in=["Germany"]`, `keywords_any=["Kotlin", "Jetpack Compose"]`
(`GET /discovery/example-search`). All criteria stay editable.

**Missing information is labelled, never guessed.** A value the source did not give is `null`
and its name is in the card's `not_provided` list. A listing that does not state a filtered
detail is kept and flagged in `unknown` (for example "seniority" or "remote region"), ranks
below complete matches, and is dropped when `include_unknown` is off. Where each value comes
from:

| Field | Arbeitnow | Greenhouse | Alert email | Manual entry |
|---|---|---|---|---|
| Work mode | The feed's `remote` flag: true → remote; false → on-site, or hybrid if title, location or tags say so | No field: read from title and location, else unknown | From title and location, else unknown | From title and location, else unknown |
| Seniority | From the title, else not provided | same | same | same |
| Language | Not in the feed: detected from the description when clearly de, en, fr or nl (`language_source: "detected"`) | The board's `language` field (`"provider"`) | Not provided | Not provided |
| Posting date | `created_at` | `first_published` | Not provided (the email's date is "first seen") | Not provided |
| Description | Plain text of the ad | Plain text of the post | Not provided | The pasted text |

Each source's status lists the filters it could not fully apply (`filter_gaps`), for example
"Alert emails carry no description, so keywords are checked against the title only."

Results are sorted by score (role 5; a keyword up to 3, more in the title or tags than in the
text; exact level 2; named place 2; remote in the region 1; minus 1 per unknown detail), then
by posting date. Pages are served from the stored result
(`GET /discovery/searches/{id}?page=`), without another request to a provider. At most 200
matches per search are stored (`DISCOVERY_MAX_RESULTS`).

## 5. Duplicates and cross-postings

- **Exact duplicate → one row.** The same `(provider, provider job id)` or the same validated
  canonical link updates the existing listing and keeps what the user did with it. Provider
  ids: Arbeitnow's `slug`; Greenhouse `<board>:<job post id>`; LinkedIn, Stepstone and XING the
  job id in the link.
- **Cross-posting → one group, several rows.** Listings are grouped only when the normalised
  company (legal forms such as GmbH removed), the normalised title (gender markers such as
  "(m/w/d)" removed, nothing else), the **city** and the dates (within 30 days) all agree.
  Each row keeps its own link, source label and freshness; a search shows one card per group
  with the other sources listed.
- **Never grouped:** Senior vs Junior, Engineer vs Developer, another company, another city,
  an unknown city on either side, dates far apart. Two different roles shown as one would
  hide a job, so a missed grouping is the accepted error.
- The user can correct both ways: `POST /listings/{id}/group` merges a listing into another
  one's group, `POST /listings/{id}/ungroup` splits one off for good.

## 6. Links and untrusted content

Posting text, email content and imported links are untrusted.

- Text is stored and returned as **plain text**: tags are removed, scripts and styles with
  their content. Inline tags (bold, links, spans) leave no space behind, so no space comes
  before punctuation ("<strong>Kotlin</strong>, Java" → "Kotlin, Java"); a posting's opening
  "About the role" heading (or "About this job", "Über die Rolle", …) is dropped, because
  Find jobs shows the description under its own "About the role" heading
  (`app/discovery/derive.py`, `description_text`). Listings already stored keep their old
  text until their source delivers them again. The client renders text, never HTML. An instruction inside a posting is just
  text; when a discovered role is analysed, it goes through the same trust boundary as any
  posting (docs/SECURITY.md).
- A link is stored only if it is `https`, has a public host name (no IP address, no
  `user:password@`, default port), and for Arbeitnow and the three portals is on the
  provider's own domain. Tracking parameters and fragments are removed. Portal job links are
  **rebuilt from the job id** (`linkedin.com/jobs/view/<id>`,
  `stepstone.de/stellenangebote--…-<id>-inline.html`, `xing.com/jobs/…-<id>`), so no tracking
  or sign-in token from an email reaches the database. All of this is string work: **no
  request is made**.
- `link_status`: `ok`; `missing` (the source gave none); `rejected` (not https or not the
  provider's domain); `unresolved` (a click-tracking link on the portal's domain that only a
  request could resolve, so it is not stored). Such a listing is kept without a link.
- **The server never fetches a link from a listing or an email.** "Open" and "apply" return
  the stored link for the browser to open. Saving a listing copies its description to the
  board card, so the fit analysis needs no download.

Alert emails: the portal is decided by the sender's domain only (`detect_portal`); a mail about
an application already sent ("Your application was sent to …") is not an alert and is skipped;
the body is parsed in memory and not stored (only title, company, location and the rebuilt
link per job, plus the message id for idempotency); nothing of it is sent to a model.

## 7. From a listing to the board

| Action | Endpoint | Effect |
|---|---|---|
| Open the posting | `POST /listings/{id}/open` | Records `opened_at`, returns the stored link |
| Save to the board | `POST /listings/{id}/save` | Creates a `Job` in "Saved" with `listing_id` and the description as `raw_text`; saving twice returns the same card. `job_id` starts the fit analysis and the CV review |
| Follow the application link | `POST /listings/{id}/apply-link` | Records `apply_link_opened_at` **only**. The card is not moved |
| Confirm the application | `POST /listings/{id}/confirm-applied` | `board.transition(job_id, "applied", source="discovery")`; saves the listing first if needed; never moves a card backwards; the move is in the card's history and can be undone |

"Applied" is set only by this confirmation, by a manual move on the board, or by the mailbox
sync when a matching email supports it. Searching, importing alerts and opening links write
no board event (`test_no_board_event_is_written_by_search_import_or_opening_links`).

## 8. Privacy

- **Keywords stay local.** Arbeitnow is asked for `page=N` (and `visa_sponsorship=true` if the
  copilot tool's visa filter is on); Greenhouse for a board token and `content=true`. Role,
  keywords and places are never sent to a provider
  (`test_the_users_keywords_are_never_sent_to_a_provider`). Opening a "continue on the portal"
  link sends role, required keywords and the first place to that portal **from the user's
  browser**, when the user clicks it.
- Every row has a `user_id`; another user's listing, search or board answers 404.
- "Delete all my data" removes listings, source settings, searches and the record of
  imported alert messages (`app/discovery/__init__.py` registers the hook).
- Logs contain counts and error types, never criteria, posting text or email content.

## 9. Data

Tables (`app/discovery/models.py`, created by `create_all`; migration 50 adds the saved-search
columns and migration 51 the alert imports' listing ids to databases made before them):

| Table | Content |
|---|---|
| `discovery_listing` | One role from one source for one user: provider, provider job id, labels (`source_kind`: `live_search`, `imported_alert`, `manual_entry`; `data_origin`: `live`, `fixture`), title, company, location, work mode, seniority, language, posting date, plain-text description (max 20,000 characters), tags, validated links and `link_status`, group id, first seen / last seen / fetched, `alert_backfill` (from the mailbox's alert backlog, 13.5), and the user's actions (opened, application link opened, saved → `Job.id`, applied confirmed) |
| `discovery_source` | Per user and source (per board for Greenhouse): enabled, alert opt-in and when, last successful fetch, last count, last error, back-off until |
| `discovery_search` | Per user and set of criteria: the criteria, when it ran, how often, the ordered result ids with scores and each source's status; `name` (the user's name for it, else its query is shown) and `pinned` (a saved search). The newest 50 unpinned searches are kept; pinned ones (at most 20) are never pruned |
| `discovery_alert_import` | Per user, portal and message id: when it was received, the counts and the ids of the listings it created or updated (`listing_ids_json`, since migration 51; earlier imports have `[]`). Never the body. The Inbox lists these rows and opens exactly their listings with `GET /discovery/listings?alert_import=<id>` (UI: `/jobs?view=saved&alert=<id>`; another user's import answers 404) |

## 10. Offline mode and fixtures

With `JOBCOPILOT_OFFLINE=true` the adapters read committed synthetic feeds instead of the
network, every result carries `data_origin: "fixture"`, each source's message says "Synthetic
fixture feed (offline mode)", and `POST /discovery/alerts/import-fixtures` imports the sample
alert emails (outside offline mode it answers 409 `fixtures_only_offline`, so fixtures never
mix with real data by accident).

`data/fixtures/discovery/` (all invented; rebuilt by `build_fixtures.py`):

- `arbeitnow_page_1.json`, `arbeitnow_page_2.json`: 16 ads in the feed's shape, including an
  exact duplicate, a hostile ad (script, `javascript:` link, "ignore previous instructions",
  an off-site link), an entity-encoded one and one without a location.
- `greenhouse_nordlicht.json`: the board `nordlicht` (5 posts; one is the same role as an
  Arbeitnow ad, one the same title in another city).
- `alerts/`: LinkedIn, Stepstone and XING alert emails in German and English (HTML and text
  parts; one text-only; one with click-tracking links), a LinkedIn application confirmation
  that must not be imported, and hostile cards (script, `javascript:`, look-alike domain,
  http) inside one LinkedIn alert. `manifest.json` lists them.

**The alert fixtures are synthetic.** They follow the structure the parsers rely on (a job link
per card, then company and location) and were **not** compared with emails from a real
mailbox. The portals change their email markup; a real alert that the parser cannot read gives
fewer or no cards, never a wrong board change.

### Offline acceptance demo

Automated (one API-level test walks the whole path):

```bash
uv run pytest tests/test_discovery_api.py::test_acceptance_search_import_merge_save_open_then_confirm -q
uv run pytest tests/test_discovery_adapters.py tests/test_discovery_matching.py \
  tests/test_discovery_alerts.py tests/test_discovery_dedupe.py \
  tests/test_discovery_service.py tests/test_discovery_api.py -q
```

By hand, against a running API (throwaway data folder, no keys, no network):

```bash
RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false \
  STARTUP_KEY_CHECK=false COOKIE_SECURE=false \
  uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8765
# in a second terminal:
sh data/fixtures/discovery/offline_demo.sh        # API=http://127.0.0.1:<port>/api/v1 to change
```

The script registers a demo account, lists the sources, adds the fixture board, runs the
example search (8 results, `data_origin=fixture`), switches on the three alert opt-ins and
imports the alert fixtures twice (12 listings the first time, nothing the second), shows the
Nordlicht role as one card with five sources, saves it, opens its application link (the card
stays "saved") and confirms the application (the card moves to "applied").

Live check of the two open sources (a handful of requests, no credentials):

```bash
RUNTIME_DIR=$(mktemp -d) uv run python -m app.discovery.verify_live --pages 2 --board gitlab
```

## 11. API

All under `/api/v1/discovery`, session cookie required, `X-Requested-With: jobcopilot` on
changing requests. Errors use the common shape. Models are in `app/discovery/schemas.py` and
the router.

| Method and path | Request | Response |
|---|---|---|
| `GET /sources` | — | `SourcesOut` |
| `PATCH /sources/arbeitnow` | `EnabledRequest` | `SourceOut` |
| `POST /sources/greenhouse/boards` | `BoardRequest` | `SourceOut` (201) |
| `PATCH /sources/greenhouse/boards/{board_token}` | `EnabledRequest` | `SourceOut` |
| `DELETE /sources/greenhouse/boards/{board_token}` | — | 204 |
| `PUT /sources/{portal}/alerts` | `EnabledRequest` | `SourceOut` |
| `GET /example-search` | — | `ExampleSearchOut` |
| `POST /portal-links` | `PortalLinksRequest` | `list[PortalLinkOut]` |
| `POST /searches` | `SearchRequest`, optional `Idempotency-Key` | `RunOut` (202); when it succeeded, `result` is a `SearchPageOut` |
| `GET /searches` | — | `list[SearchSummaryOut]` |
| `GET /searches/{search_id}` | `page`, `page_size` | `SearchPageOut` |
| `PATCH /searches/{search_id}` | `SearchUpdateRequest` (`name`, `pinned`; each optional) | `SearchSummaryOut` |
| `DELETE /searches/{search_id}` | — | 204 |
| `GET /listings` | `source_kind`, `provider`, `data_origin`, `saved`, `q`, `page`, `page_size` | `ListingPageOut` |
| `POST /listings/manual` | `ManualEntryRequest` | `ManualEntryOut` (201) |
| `POST /alerts/import-fixtures` | `FixtureImportRequest` | `AlertFixtureImportOut` |
| `GET /listings/{listing_id}` | — | `ListingDetailOut` |
| `DELETE /listings/{listing_id}` | — | 204 |
| `POST /listings/{listing_id}/open` | — | `LinkOut` |
| `POST /listings/{listing_id}/apply-link` | — | `LinkOut` |
| `POST /listings/{listing_id}/save` | — | `SaveOut` |
| `POST /listings/{listing_id}/confirm-applied` | — | `AppliedOut` |
| `POST /listings/{listing_id}/ungroup` | — | `ListingOut` |
| `POST /listings/{listing_id}/group` | `GroupRequest` | `ListingOut` |
| `GET /listings/{listing_id}/skills-check` | — | `SkillsCheckOut` |

### Saved searches

`GET /searches` lists saved (pinned) searches first, then the rest by last run. `PATCH` saves
(`pinned: true`), renames (`name`, at most 80 characters after trimming; `null` or empty shows
the query again) or unsaves a search; at most 20 can be saved (422 on `pinned` beyond that).
Running the same criteria again updates the same search (results, run count) and keeps its
name and pin. Another user's search answers 404. Opening a saved search in the web app shows
its stored results and fills the search bar with its criteria; nothing is searched again until
the user presses Search.

### Quick skills check

`GET /listings/{id}/skills-check` (`app/discovery/skills.py`) compares a listing's skills with
the user's indexed documents, word for word. **No model is called**, not even for embeddings.

- Skills: the listing's tags (minus job-type words such as "Full Time", "Remote", "Berlin"),
  then a fixed vocabulary of about 75 technical skills found in the title and text, in that
  order, at most 12. Ambiguous words (Go, R, C, React, Rest, Room, Spark) are only taken from
  tags.
- Each skill is looked up in the user's own chunks (read from their Chroma collection, never
  another user's) with the BM25 index of `app/rag/lexical.py`, requiring every word of the
  skill in one chunk. Found: the chunk id, its document's name and id, and the first line of
  the chunk that contains the skill (at most 160 characters). Otherwise `not_found`.
- Cached per user, listing (its title, text and tags) and the documents' index fingerprint, so
  an upload or deletion checks again.
- The answer's `note` says what it is: "Word match against your documents. The full fit
  analysis checks evidence."

## 12. Limits and open points

- Coverage is small by design: Arbeitnow's newest ads (3 pages = 900 by default) and the
  boards the user adds. This is not a market-wide search, and the page must say so.
- The alert parsers were tested on synthetic emails only (section 10).
- XING's access, terms and alert emails are unverified (section 1).
- Greenhouse's documentation does not address reading other companies' boards from a
  third-party app, and Arbeitnow asks to be contacted for commercial use: both need a decision
  before a public or commercial deployment.
- The cache and the rate-limit back-off live in the memory of one process; the back-off is
  also written to `discovery_source` for display, but a second API process would not honour
  the first one's back-off.
- The region check for "remote in <country>" knows German cities only; a remote listing whose
  location names a city elsewhere is treated as outside, one that says only "Remote" as
  unknown.
- Deleting a board card and then reopening a listing shows it as not saved; the listing
  itself is kept.

---

## 13. Daily new jobs (P9)

Added on 2026-12-14. Code: `app/discovery/daily.py` (schedule, runs, "new"),
`app/discovery/scheduler.py` (the background thread), `adapters/adzuna.py`, the Indeed parts
of `alerts.py`, `alert_parsers.py` and `links.py`. Tests: `tests/test_discovery_daily.py`, `tests/test_discovery_new_sources.py`,
the Indeed tests in `tests/test_discovery_alerts.py`, `web/e2e/daily-searches.spec.ts`.

### 13.1 Sources added

| Source | Integration | Access | What is sent | Status in this repository |
|---|---|---|---|---|
| **Adzuna** | Live search with the server's key (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`); "Not configured" without them | Official API, free key | The search's role and keywords (`what`, `what_or`), one place per request (`where`, `distance`, at most 3 places), `max_days_old`; the key pair. Never the user's name, email, CV or documents | **Fixture-tested only.** No key was configured on this machine, so no live call was made. |
| **Indeed** | Job-alert email import (own opt-in, like LinkedIn, Stepstone, XING) | No public search API | Nothing: alert emails are read from the user's mailbox | **Synthetic fixtures only** (`data/fixtures/discovery/alerts/indeed_alert_{de,en}`). |

**Adzuna** (checked 2026-12-14: <https://developer.adzuna.com/>, `/overview`, `/docs/search`,
the swagger spec, <https://developer.adzuna.com/docs/terms_of_service>):

- Endpoint `GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`, a constant in the
  adapter; `country` from `ADZUNA_COUNTRY` (default `de`), `results_per_page=50`,
  `sort_by=date`, `content-type=application/json`.
- The terms permit "personal job search"; each listing is credited "Adzuna" with a link, and
  the user is sent to a job through Adzuna's own `redirect_url` (kept as the listing's link).
  The free plan is "for evaluating" with limits shown in the account.
- A salary is shown only when Adzuna states it (`salary_is_predicted` is `"0"`); predicted
  salaries are dropped. Every salary on a card names its source.
- **Budget.** Every request counts against one server-wide monthly budget
  (`ADZUNA_MONTHLY_CALLS`, default 900), counted atomically in the database before the call;
  retries are off (one attempt per counted call). At the limit the source reports "Monthly
  limit reached" (`monthly_limit_reached`) until the 1st of next month (UTC). A 429 sets a
  back-off that survives a restart (stored with the source state).
- Errors documented: 400, 404, 410 ("Authorisation failed"), 500. A quota answer and
  `Retry-After` are **not documented**; the adapter treats 429 like the other sources.

### 13.2 The Bundesagentur's Jobsuche: removed

P9 added the Jobsuche of the Bundesagentur für Arbeit as a live source, off by default, with
its terms quoted on the sources page. **It was removed on 2026-12-15** (owner's decision): the
agency's terms of use (<https://www.arbeitsagentur.de/nutzungsbedingungen>, "Stand
10.11.2026", read on 2026-12-14), **§2a(3)**, do not allow "Robots, Webspider oder ähnliche
Technologien einzusetzen" or "unautorisiert Kommunikations- bzw. Programmierschnittstellen
einzurichten oder zu nutzen und so Inhalte … zum Zweck der Datensammlung und -auswertung
auszulesen"; §4 allows blocking. The Jobsuche has no official public API (the community project
bundesAPI, <https://github.com/bundesAPI/jobsuche-api>, documents the service the agency's own
website calls), and the official route, HR-BA-XML (§6b), is for employers publishing jobs, not
for searching. A per-user opt-in does not make an unauthorised interface authorised.

What went: the adapter and its fixtures, the `ARBEITSAGENTUR_*` settings, the
`PATCH /discovery/sources/arbeitsagentur` switch, the sources-page card, the
`off_by_default` field and the `unofficial_api` access value of `GET /discovery/sources`, and
the on-demand fetch of a posting's text. **Migration 53** (`remove_jobsuche_source`) deletes
every user's stored switch and last result for it. Listings found through it before the
removal are **kept** (one may be on the board): they keep the name "Bundesagentur für Arbeit"
and its credit (`portals.RETIRED_SOURCES`), and nothing is requested for them. The listing
column `detail_fetched_at` (migration 52) was only for this source and stays, unused.
`tests/test_discovery_new_sources.py::test_the_jobsuche_is_gone_and_never_asked` checks that a
search sends nothing to `arbeitsagentur.de`, even for an account whose switch was on.

The salary research's Entgeltatlas search (a Tavily web search limited to `arbeitsagentur.de`)
is a different service and not affected.

### 13.3 Indeed alert emails

Checked 2026-12-14: Indeed's help on job alerts
(<https://www.indeed.com/help/job-seekers/articles/204488890-starting-stopping-and-managing-job-alerts>,
German version on `de.indeed.com`), the alert settings page
<https://secure.indeed.com/settings/notifications>, and the sender domains from
<https://www.indeed.com/help/job-seekers/articles/211829163-how-to-verify-emails-from-indeed>:
`indeed.com`, `indeedemail.com`, `indeedmail.com`. An email is treated as an Indeed alert only
from these domains and only when the user switched on Indeed's import. As with the other
portals, only title, company, place and the job link are kept; the email is never stored.

**Not verified:** the format of Indeed's job links. Indeed does not document it. The parser
accepts links on `indeed.com` and its country hosts (`de.indeed.com`) with a 16-hex `jk` or
`vjk` key on `/viewjob`, `/rc/clk`, `/pagead/clk` or `/jobs`, and stores
`https://{host}/viewjob?jk={key}`. If real alert emails differ, the parser reports nothing
found rather than guessing.

The portal guides on the sources page link to each portal's own help and, where one exists,
its alert settings. Checked 2026-12-14: LinkedIn
(<https://www.linkedin.com/help/linkedin/answer/a511279>, managing alerts
<https://www.linkedin.com/help/linkedin/answer/a1420165>; menu path "Jobs › Preferences › Job
alerts", no settings URL is documented); Stepstone (help page
`stepstone.de/faq/hilfe/jobagent.html` refused automated access; menu path "My StepStone ›
JobAgent" **not verified**); XING (nothing could be opened; menu path "Jobs › Suchaufträge"
**not verified**).

### 13.4 The schedule

- **Only saved searches** can be checked daily, **at most 5 per user**
  (`DISCOVERY_MAX_DAILY_SEARCHES`). Unsaving a search stops its daily check.
- **Local time.** Each search has a time of day ("07:00"); it runs at that time in the user's
  timezone (`User.timezone`, IANA name). The browser's zone is offered after sign-in and kept
  only if the account has none; Settings › Account changes it; without one, Europe/Berlin.
  Daylight-saving changes follow the zone.
- **Jitter.** Each search's run moves by up to `DISCOVERY_DAILY_JITTER_MINUTES` (default 10),
  the same for one search on one day (a hash of its id and the date), so many searches at
  07:00 don't hit the providers at once.
- **At most once a day.** A daily run records the local date it ran for; the next run is the
  next day. A run that failed still moves the schedule.
- **Restarts and several workers.** The schedule is in the database (`next_run_at`); a thread
  (`daily-searches`, every 30 s, `DISCOVERY_SCHEDULER_ENABLED`) runs what is due. A run takes
  the search's lease with one atomic UPDATE, so two workers never run one search twice; a
  lease ends by itself after 10 minutes. Runs missed while the server was down happen once,
  at the next tick, not once per missed day.
- **Run now** runs a saved search immediately with its stored criteria, as a background run
  (`POST /discovery/searches/{id}/run-now`, an `Idempotency-Key`); it doesn't move the
  schedule and sends no notification.
- **No model calls.** A daily run only asks the sources and matches locally
  (`test_daily_runs_and_their_pages_call_no_model`).

### 13.5 What "new" means

A result is **New** when its job — its cross-posting group, so the same job from Adzuna,
Arbeitnow and an alert counts once — was first seen by this user after the user last
opened that saved search, and isn't on the board. Opening a saved search
(`POST /discovery/searches/{id}/viewed`) resets it; the cards on screen keep their badges for
that visit. For an imported alert "first seen" is when the email arrived, so an old alert
email imported later doesn't count as new.

**The mailbox backlog is never New** (added 2026-12-15). The first mailbox import reads weeks
of alert emails at once; their arrival dates can be later than the user's last look at a
saved search, so before this rule a first import filled the search with "New" jobs. Now the
sync marks an alert as backlog (`app/gmail/sync.py`, `is_alert_backlog`) when it is handed
over **during the first import** (no history cursor yet) or **arrived before the user started
that import** (`GmailAccount.imported_at`; this also covers old mail that is delivered late,
or found again after an expired cursor). Its listings get `alert_backfill = True`
(`import_alert(..., backfill=True)`), and a cross-posting group with such a listing counts as
known before tracking began (`daily.KNOWN_BEFORE_TRACKING`): never New, and neither is the
same job when Adzuna or Arbeitnow lists it later. Alerts that arrive after the import count as
usual. Alerts imported by hand (offline "Import fixtures") are not backlog. **Migration 54**
adds the column and marks listings already stored whose first alert email arrived before the
account's import began; alerts that arrived while that first import was still running cannot
be told apart afterwards and stay as they were. Test:
`tests/test_gmail_sync.py::test_alerts_from_the_first_import_are_never_new_only_later_ones_are`.

- Find jobs: a **New** chip (only for saved searches; `?new=1` lists only new results), a
  "New" badge per card, and a banner "12 new jobs since yesterday · Show them".
- Notifications: **one per daily run that found something new** (id
  `search-{id}-{run time}`, stable across restarts); none for zero, none for Run now.
- Overview: "New jobs today" sums the unseen results of saved searches that ran today (local
  date) and links to the search with the most, filtered to New.

### 13.6 API

| Method and path | What |
|---|---|
| `GET /discovery/searches/{id}?new=true` | Only the new results; every result has `is_new`; the page has `new_count`, `last_viewed_at` |
| `GET /discovery/searches/{id}/summary` | One saved search with its daily fields and last 14 runs |
| `PUT /discovery/searches/{id}/daily` | `{enabled, daily_time}`; 422 when not saved or a sixth |
| `POST /discovery/searches/{id}/run-now` | Background run; result `{search_id, ran, new_count, total, status}` |
| `POST /discovery/searches/{id}/viewed` | The user looked at the search now |
| `GET` / `PUT /discovery/timezone` | `{timezone, only_if_unset}`; invalid zones are refused |
| `PATCH /discovery/sources/adzuna` | Per-user switch |

`GET /discovery/sources` now also reports, per source: `configured`, `calls_used`,
`calls_budget`, `budget_resets_on` (Adzuna), `terms_url`, and for alert
portals `alert_settings_url`, `alert_settings_path`, `alert_senders` and `last_alert_at`.

### 13.7 Limits

- Adzuna was not called live by the app (no key here). The first real run should be watched on
  the sources page (last fetch, last problem).
- Adzuna's budget is per server, not per user: one heavy user can use it up for everyone. The
  sources page shows how much is left.
- The daily thread runs inside the API process. With several API processes each runs the
  thread; the lease keeps runs single, but each process polls.

