# What: job discovery: search open roles through approved provider adapters, import the user's
#       job-alert emails, add roles by hand, de-duplicate them and hand a role to the board.
# Why: "discover → tailor CV → track" is one journey. This package owns the first step and
#      links it to the board card (`Job.listing_id`), never the other way round.
# Used by: app/api/routers/discovery.py, app/tools/job_search.py (the copilot's search tool),
#          app/gmail/ (calls app/discovery/alerts.py for job-alert emails).
#
# Layout:
#   models.py         the tables (listings, per-source state, searches, imported alert emails)
#   links.py          URL validation and canonical links (pure string work, no network)
#   derive.py         plain text, remote/seniority/language derived from provider data
#   adapters/         the ONLY code that calls a job provider (fixed endpoints)
#   matching.py       search criteria and how a listing matches them
#   dedupe.py         exact duplicates and conservative cross-posting groups
#   portals.py        LinkedIn / Stepstone / XING: access status and "continue on the portal"
#   alert_parsers.py  job cards out of alert emails
#   alerts.py         the interface the mailbox sync calls
#   service.py        everything the API does, scoped to the current user


def _delete_my_discovery_data() -> None:
    """ "Delete all my data": remove the current user's discovery rows."""
    from app.discovery import service

    service.delete_all_for_current_user()


def _register_delete_hook() -> None:
    from app.services.my_data import DELETE_HOOKS

    if _delete_my_discovery_data not in DELETE_HOOKS:
        DELETE_HOOKS.append(_delete_my_discovery_data)


_register_delete_hook()
