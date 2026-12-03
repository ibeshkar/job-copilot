# What: the ATS CV review: read an uploaded CV the way a simple parser does, show what
#       survived, flag measured problems against a source-backed rubric, offer grounded edits
#       the user accepts one by one, export the approved revision and verify the export.
# Why: "tailor CV" is the middle step of discover → tailor CV → track. A revision can be
#      linked to a board card (`Job.cv_revision_id`).
# Used by: app/api/routers/ats.py, app/db/migrations.py (imports app.ats.models).
#
# Layout:
#   schema.py     the data shapes passed between the modules and returned by the API
#   extract.py    PDF/DOCX → lines in parser order and in the visually intended order
#   sections.py   section headings (English and German) and contact details
#   rubric.py     the checks and the vendor documentation behind each of them
#   checks.py     measurements and findings
#   content.py    the CV as ordered blocks; applying edits
#   grounding.py  the fact-preservation check (no new figures, dates, names or skills)
#   suggest.py    the suggested edits
#   tailoring.py  skill terms of a job posting that the CV does not mention
#   export.py     single-column DOCX and text-based PDF
#   verify.py     re-reads an exported file and compares before and after
#   models.py     the tables
#   views.py      the shapes the API returns
#   service.py    everything the API does, scoped to the current user
#
# Nothing in this package calls a model or the network.


def _delete_my_cv_data() -> None:
    """ "Delete all my data": remove the current user's CV files, revisions and findings."""
    from app.ats import service

    service.delete_all_for_current_user()


def _register_delete_hook() -> None:
    from app.services.my_data import DELETE_HOOKS

    if _delete_my_cv_data not in DELETE_HOOKS:
        DELETE_HOOKS.append(_delete_my_cv_data)


_register_delete_hook()
