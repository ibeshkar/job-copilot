# What: test doubles for the Gmail integration: a clock the test moves, and `GoogleStub`, an
#       in-memory stand-in for Google's token, revoke and Gmail endpoints behind an httpx mock
#       transport.
# Why: the tests must exercise the real OAuth and HTTP client code without any network. The
#      stub serves the committed synthetic mailbox in Gmail's own response shapes, so the
#      "live" code path (tokens, refresh, paging, history) runs end to end against it.
# Used by: tests/test_gmail_*.py.

import base64
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx

from app.gmail import clock
from app.gmail.client import GoogleHttp
from app.gmail.errors import HistoryExpiredError
from app.gmail.fixture_client import FixtureGmailClient
from app.gmail.oauth import GMAIL_READONLY

# Before the real "now", so a manual board move made during a test (stamped with the real
# time by app/services/board.py) is always newer than any synthetic email.
START = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
# A Fernet key made of the bytes 0..31: obviously not a secret, valid only for tests.
FERNET_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()
REDIRECT_URI = "http://localhost:8010/api/v1/gmail/oauth/callback"


class FakeClock:
    """`clock.now()` for tests: starts at START and moves only when told to."""

    def __init__(self, start: datetime = START) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> datetime:
        self.current += timedelta(**delta)
        return self.current


def install_clock(monkeypatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(clock, "_now", fake)
    return fake


def json_response(status: int, body: dict, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers or {})


class GoogleStub:
    """Google's OAuth and Gmail endpoints, in memory, over the synthetic mailbox.

    Attributes a test may change: `scope` (what the token endpoint grants), `refresh_error`
    ("invalid_grant"), `revoke_status`, `step` (which synthetic mail has arrived), `queued`
    (responses returned before anything else, e.g. a 429). `requests` records every request.
    """

    def __init__(self, anchor: datetime = START, step: int = 0) -> None:
        self.anchor = anchor
        self.step = step
        self.scope = GMAIL_READONLY
        self.code = "auth-code-1"
        self.refresh_error: str | None = None
        self.revoke_status = 200
        self.revoke_error = "invalid_token"  # the error code sent with a non-200 revoke answer
        self.queued: list[httpx.Response] = []
        self.requests: list[httpx.Request] = []
        self.token_forms: list[dict[str, str]] = []
        self.revoked: list[str] = []
        self.valid_access_tokens = {"at-1"}
        self._issued = 1

    # ------------------------------------------------------------ plumbing

    def http(self, **options) -> GoogleHttp:
        """A bounded sender wired to this stub (no network, no real waiting)."""
        options.setdefault("sleep", lambda _seconds: None)
        return GoogleHttp(transport=httpx.MockTransport(self), **options)

    def paths(self, host: str = "gmail.googleapis.com") -> list[str]:
        return [r.url.path for r in self.requests if r.url.host == host]

    def _mailbox(self) -> FixtureGmailClient:
        return FixtureGmailClient(step=self.step, anchor=self.anchor)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queued:
            return self.queued.pop(0)
        host, path = request.url.host, request.url.path
        if host == "oauth2.googleapis.com" and path == "/token":
            return self._token(request)
        if host == "oauth2.googleapis.com" and path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            body = {"error": self.revoke_error} if self.revoke_status != 200 else {}
            return httpx.Response(self.revoke_status, json=body)
        if host == "gmail.googleapis.com" and path.startswith("/gmail/v1/users/me"):
            return self._gmail(request, path.removeprefix("/gmail/v1/users/me"))
        return json_response(404, {"error": {"code": 404, "status": "NOT_FOUND"}})

    # ------------------------------------------------------------ OAuth

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        self.token_forms.append(form)
        if form.get("grant_type") == "authorization_code":
            if form.get("code") != self.code:
                return json_response(400, {"error": "invalid_grant"})
            self.valid_access_tokens = {"at-1"}  # a new grant: its access token works
            body = {"access_token": "at-1", "refresh_token": "rt-1"}
        else:
            if self.refresh_error:
                return json_response(400, {"error": self.refresh_error})
            self._issued += 1
            token = f"at-{self._issued}"
            self.valid_access_tokens = {token}
            body = {"access_token": token}
        return json_response(
            200, body | {"expires_in": 3600, "scope": self.scope, "token_type": "Bearer"}
        )

    # ------------------------------------------------------------ Gmail

    def _gmail(self, request: httpx.Request, path: str) -> httpx.Response:
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        if bearer not in self.valid_access_tokens:
            return json_response(401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}})
        if request.method != "GET":
            return json_response(403, {"error": {"code": 403, "status": "PERMISSION_DENIED"}})
        mailbox, params = self._mailbox(), request.url.params
        if path == "/profile":
            profile = mailbox.get_profile()
            return json_response(
                200, {"emailAddress": profile.email, "historyId": profile.history_id}
            )
        if path == "/labels":
            labels = [{"id": x.id, "name": x.name, "type": x.type} for x in mailbox.list_labels()]
            return json_response(200, {"labels": labels})
        if path == "/messages":
            page = mailbox.list_messages(
                query=params.get("q", ""),
                label_id=params.get("labelIds"),
                page_token=params.get("pageToken"),
                max_results=int(params.get("maxResults", 100)),
            )
            body: dict = {
                "messages": [{"id": m.id, "threadId": m.thread_id} for m in page.messages]
            }
            if page.next_page_token:
                body["nextPageToken"] = page.next_page_token
            return json_response(200, body)
        if path == "/history":
            return self._history(mailbox, params)
        if path.startswith("/messages/") and path.count("/") == 2:
            message = mailbox._messages.get(path.rsplit("/", 1)[-1])
            if message is None or int(message.get("step", 0)) > self.step:
                return json_response(404, {"error": {"code": 404, "status": "NOT_FOUND"}})
            full = params.get("format") == "full"
            return json_response(200, mailbox._resource(message, full=full))
        # Anything else (attachments, send, modify, …) does not exist for this stub.
        return json_response(404, {"error": {"code": 404, "status": "NOT_FOUND"}})

    def _history(self, mailbox: FixtureGmailClient, params) -> httpx.Response:
        try:
            page = mailbox.list_history(
                start_history_id=params["startHistoryId"],
                label_id=params.get("labelId"),
                page_token=params.get("pageToken"),
                max_results=int(params.get("maxResults", 100)),
            )
        except HistoryExpiredError:
            return json_response(404, {"error": {"code": 404, "status": "NOT_FOUND"}})
        records = [
            {"id": str(index), "messagesAdded": [{"message": {"id": message_id}}]}
            for index, message_id in enumerate(page.message_ids)
        ]
        body: dict = {"history": records}
        if page.next_page_token:
            body["nextPageToken"] = page.next_page_token
        if page.history_id:
            body["historyId"] = page.history_id
        return json_response(200, body)
