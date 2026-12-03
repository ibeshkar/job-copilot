# What: small database helpers for the Gmail tables, all scoped to the current user.
# Why: every module here needs "this user's mailbox" and none may ever load another user's;
#      one place for that lookup keeps the ownership check from being forgotten.
# Used by: app/gmail/oauth.py, sync.py, review.py, service.py, scheduler.py.

from sqlmodel import Session, select

from app.gmail.errors import GmailNotConnectedError, GmailReconnectNeededError
from app.gmail.models import CONNECTED, RECONNECT_NEEDED, GmailAccount
from app.identity import current_user_id


def get_account(session: Session) -> GmailAccount | None:
    """The current user's mailbox row, connected or not (None if there never was one)."""
    return session.exec(
        select(GmailAccount).where(GmailAccount.user_id == current_user_id())
    ).first()


def require_connected(session: Session) -> GmailAccount:
    """The current user's connected mailbox.

    Raises:
        GmailReconnectNeededError: Google rejected the stored authorisation.
        GmailNotConnectedError: no mailbox is connected.
    """
    account = get_account(session)
    if account is not None and account.status == RECONNECT_NEEDED:
        raise GmailReconnectNeededError("reconnect needed")
    if account is None or account.status != CONNECTED:
        raise GmailNotConnectedError("no connected mailbox")
    return account
