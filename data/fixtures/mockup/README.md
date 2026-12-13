# Mockup fixture (synthetic)

Data with the same *structure* as the six reference images of the redesign
(`docs/design/reference/`), loaded by `app/offline/seed_mockup.py` in offline mode. Every
company, person, school and message is invented; employer domains use the reserved `.example`
TLD. The reference images show real brands; this fixture never does (decision 10 of
`docs/design/REDESIGN_PLAN.md`).

| File | What it holds | Loaded through |
|---|---|---|
| `board.json` | 9 cards: 2 Saved, 3 Applied, 1 Applied that the mailbox moves to Interview, 1 Interview with a next action date, 1 Offer, 1 Rejected; location, work mode and relative dates | `repo.create_job`, `board.transition` |
| `mailbox.json` | 4 messages: an interview invitation (moves Nordlicht Mobility from Applied to Interview), two vague messages that go to the review queue, a LinkedIn job alert | the Gmail sync (`sync.run_sync`) over `FixtureGmailClient` |
| `alerts/` | Stepstone and XING job-alert emails (3 jobs each) | `discovery.alerts.import_alert` |
| `arbeitnow_page_1.json` | 19 Arbeitnow-shaped ads (16 match the reference search); `hours_ago` becomes `created_at` when the seed runs | the reference search (`discovery.service.run_search`) |
| `Android_Engineer_CV.pdf` | A two-page CV; contact details only in the page header, mixed date formats | `ats.service.create_review` and the knowledge base |
| `chats.json` | 4 chats: salary estimate, company research, board, CV question | the chat service with the offline model |
| `build_fixtures.py` | Builds `arbeitnow_page_1.json` and the PDF | `uv run python data/fixtures/mockup/build_fixtures.py` |

The reference search ("Senior Android Engineer, Berlin or remote in Germany, Kotlin or Jetpack
Compose") returns 24 results over four sources (Arbeitnow, LinkedIn, Stepstone, XING); two
alert jobs are cross-postings of Arbeitnow ads and are grouped with them.

How to load it and what it does not cover: `docs/OFFLINE.md`, section "Mockup fixture".
