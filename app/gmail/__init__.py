# What: Gmail application tracking: connect a mailbox read-only, find application mail in a
#       window the user chose, link it to board cards with evidence, and move a card when a
#       message clearly confirms a stage.
# Why: "discover → tailor CV → track" is one journey; this package is the last step. It only
#      reads mail (scope `gmail.readonly`), classifies it with fixed rules on the server (no
#      model sees a message) and keeps a few facts per job-related message (docs/GMAIL.md).
# Used by: app/api/routers/gmail.py, app/api/main.py (background sync), app/db/migrations.py
#          (`MODEL_MODULES` creates the tables), app/services/my_data.py (delete hook).
#
# Layout:
#   models.py          the tables: mailbox + encrypted tokens + cursor, evidence, review queue
#   crypto.py          Fernet encryption of tokens (TOKEN_ENCRYPTION_KEY)
#   oauth.py           Google sign-in: state, PKCE, exact-scope check, refresh, revoke
#   client.py          the mailbox interface, the Gmail REST client, bounded Google HTTP
#   fixture_client.py  the same interface over the synthetic mailbox (offline mode, tests)
#   queries.py         the fixed Gmail searches (German and English)
#   classify.py        rule-based classification and extraction (no model)
#   match.py           message → card matching and what may happen (move, create, review)
#   sync.py            preview, import (full sync) and incremental sync with a cursor
#   review.py          review queue, evidence views, undo
#   service.py         connection, window, runs, disconnect, delete
#   scheduler.py       the background sync thread
#   schemas.py         the API's response shapes


def _delete_my_gmail_data() -> None:
    """ "Delete all my data": revoke the access and remove the current user's Gmail rows."""
    from app.gmail import service

    service.delete_everything()


def _register_delete_hook() -> None:
    from app.services.my_data import DELETE_HOOKS

    if _delete_my_gmail_data not in DELETE_HOOKS:
        DELETE_HOOKS.append(_delete_my_gmail_data)


_register_delete_hook()
