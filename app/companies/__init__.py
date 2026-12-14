# What: the employer behind a job: its web domain (for the company logo) and where that
#       domain came from.
# Why: board cards, listings, Gmail evidence and interview pages all show a company; they
#      share one set of rules for its domain (app/companies/domain.py), so a logo never
#      depends on which page shows it.
# Used by: app/db/repo.py, app/discovery/service.py, app/gmail/sync.py, app/db/migrations.py.
