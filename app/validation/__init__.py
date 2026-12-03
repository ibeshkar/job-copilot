# What: the central input validation package: validators.py (one rule per kind of input),
#       models.py (one Pydantic model per form or service input). The web app renders user
#       text as plain text (React escapes it), so no output escaping happens here.
# Why: every API route, service and storage function checks input with the same rules; see
#      docs/DECISIONS.md D91 and docs/SECURITY.md.
