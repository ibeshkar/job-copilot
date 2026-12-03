# What: the provider adapters of job discovery. The only code that calls a job provider.
# Why: provider network access stays inside adapters with fixed endpoints. An adapter never
#      requests a URL that came from a posting, an email or the user.
# Used by: app/discovery/service.py, app/tools/job_search.py, app/discovery/verify_live.py.
