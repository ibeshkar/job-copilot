# What: the offline workflow evaluation: labelled cases run through the REAL application
#       graph, services, judge and approval checks with a scripted model (no provider, no key,
#       no network). Entry point: `uv run python -m evals.offline.run`.
# Why: CI must catch a regression in grounding, fact checking, review states, approvals and
#      failure handling for free and the same way every time.
# Used by: CI (.github/workflows/ci.yml), tests/test_offline_workflow_eval.py.
