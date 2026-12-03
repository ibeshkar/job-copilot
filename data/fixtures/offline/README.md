# Offline fixtures

Synthetic data for offline mode (`JOBCOPILOT_OFFLINE=true`, see docs/OFFLINE.md). Every company,
page, salary figure and posting here is made up; none describes a real employer, a real salary
survey or a real web page. The company names match the discovery and Gmail fixtures, so the demo
story connects: discover a role, tailor the CV, track the emails.

- `postings/`: three demo job postings, read by `app/offline/web.py` (as the pages behind their
  demo links) and by `python -m app.offline.seed` (saved as job cards with their text).
  - `kranich_health_ai_engineer.md`: English, a good fit for the demo persona (Kubernetes is
    the one gap).
  - `nordlicht_mobility_android_engineer.md`: English, a poor fit (Kotlin and Android required).
  - `hafenlicht_energie_data_engineer.md`: German, asks for German C1 (the persona has A2).
- `web.json`: what the offline web search returns.
  - `companies`: per company, `match` (lower-case text a query must contain), `pages` (company
    research results) and `news` (`days_ago` is counted back from today, so news stays recent).
  - `salaries`: role families with a typical yearly gross, level and city factors; the offline
    salary search builds its sample pages from them.
  - `postings`: the demo link, file, title and company of each posting, and its role in the demo.

Every search result title ends with "(synthetic sample)"; keep that when adding entries. The
demo CV is the persona in `data/samples/persona/`, not a file here. Changing a fixture changes the
offline results: run `uv run pytest tests/test_offline_*.py` afterwards.
