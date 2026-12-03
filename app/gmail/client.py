# What: the mailbox interface the sync uses (`GmailClient`), its real implementation over the
#       Gmail REST API, and the bounded HTTP helper every Google call goes through.
# Why: the sync logic must not know whether it reads Google or the synthetic demo mailbox, and
#      every outbound call needs the same guarantees: only Google's fixed hosts, one retry
#      owner with a deadline, rate limits honoured, read-only methods, no attachments.
# Used by: app/gmail/sync.py, app/gmail/oauth.py, app/gmail/fixture_client.py,
#          tests/test_gmail_client.py.
#
# Endpoints (all GET, all under https://gmail.googleapis.com/gmail/v1/users/me):
#   /profile · /labels · /messages · /messages/{id} · /history
# There is no call to /attachments, /send, /modify or any other writing method in this module.

import base64
import html as html_lib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import getaddresses
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from app.gmail.errors import (
    GmailApiDisabledError,
    GmailApiError,
    GmailReconnectNeededError,
    HistoryExpiredError,
    MessageGoneError,
)
from app.gmail.models import ORIGIN_LIVE
from app.utils.deadline import Deadline, DeadlineExceededError, call_with_retries

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
# The only hosts this integration talks to.
ALLOWED_HOSTS = frozenset({"accounts.google.com", "oauth2.googleapis.com", "gmail.googleapis.com"})
METADATA_HEADERS = ("From", "To", "Subject", "Date")
TEXT_MAX_CHARS = 200_000  # how much body text is decoded at most (in memory only)
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
_DISABLED_REASONS = frozenset({"accessNotConfigured", "SERVICE_DISABLED"})
_SCOPE_REASONS = frozenset({"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})


# ---------------------------------------------------------------- data shapes


@dataclass(frozen=True)
class Profile:
    email: str
    history_id: str


@dataclass(frozen=True)
class Label:
    id: str
    name: str
    type: str  # "system" | "user"


@dataclass(frozen=True)
class MessageRef:
    id: str
    thread_id: str


@dataclass(frozen=True)
class MessagePage:
    messages: tuple[MessageRef, ...]
    next_page_token: str | None


@dataclass(frozen=True)
class HistoryPage:
    message_ids: tuple[str, ...]
    next_page_token: str | None
    history_id: str | None  # the mailbox position after this page (on the last page)


@dataclass(frozen=True)
class MailMessage:
    """One message. `text` and `html` are only filled for a full read; attachments never."""

    id: str
    thread_id: str
    label_ids: tuple[str, ...]
    internal_date: datetime
    history_id: str | None
    snippet: str
    headers: dict[str, str]  # lower-cased header name → value
    text: str | None = None
    html: str | None = None

    @property
    def is_sent(self) -> bool:
        return "SENT" in self.label_ids

    @property
    def sender(self) -> tuple[str, str]:
        """(display name, address) of the From header."""
        pairs = getaddresses([self.headers.get("from", "")])
        return pairs[0] if pairs else ("", "")

    @property
    def recipients(self) -> tuple[str, ...]:
        return tuple(addr for _name, addr in getaddresses([self.headers.get("to", "")]) if addr)

    @property
    def readable_text(self) -> str:
        """The body as plain text (HTML stripped when there is no text part)."""
        if self.text:
            return self.text
        return html_to_text(self.html or "")


class GmailClient(Protocol):
    """Read-only mailbox access. Implemented by `HttpGmailClient` and `FixtureGmailClient`."""

    data_origin: str

    def get_profile(self) -> Profile: ...

    def list_labels(self) -> list[Label]: ...

    def list_messages(
        self, *, query: str, label_id: str | None, page_token: str | None, max_results: int
    ) -> MessagePage: ...

    def get_message(self, message_id: str, *, full: bool) -> MailMessage:
        """Raises MessageGoneError if the message no longer exists."""
        ...

    def list_history(
        self,
        *,
        start_history_id: str,
        label_id: str | None,
        page_token: str | None,
        max_results: int,
    ) -> HistoryPage:
        """Raises HistoryExpiredError if Gmail no longer has history from that id."""
        ...


# ---------------------------------------------------------------- parsing


def html_to_text(markup: str) -> str:
    """A rough plain-text view of an HTML body (tags dropped, entities decoded)."""
    without_code = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", markup)
    with_breaks = re.sub(r"(?i)<(?:br|/p|/div|/tr|/li|/h[1-6])\b[^>]*>", "\n", without_code)
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", with_breaks))
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _decode(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode()).decode("utf-8", errors="replace")


def _collect_bodies(part: dict[str, Any], texts: list[str], htmls: list[str]) -> None:
    """Gather inline text of a MIME tree. Anything with a file name or an attachment id is an
    attachment and is skipped: it is never requested from Gmail."""
    body = part.get("body") or {}
    if part.get("filename") or body.get("attachmentId"):
        return
    mime = (part.get("mimeType") or "").lower()
    data = body.get("data")
    if data and mime == "text/plain":
        texts.append(_decode(data))
    elif data and mime == "text/html":
        htmls.append(_decode(data))
    for child in part.get("parts") or []:
        _collect_bodies(child, texts, htmls)


def parse_message(resource: dict[str, Any], *, full: bool) -> MailMessage:
    """Turn a Gmail `Message` resource into a MailMessage."""
    payload = resource.get("payload") or {}
    headers = {
        str(h.get("name", "")).lower(): str(h.get("value", ""))
        for h in payload.get("headers") or []
    }
    text = html = None
    if full:
        texts: list[str] = []
        htmls: list[str] = []
        _collect_bodies(payload, texts, htmls)
        text = "\n".join(texts)[:TEXT_MAX_CHARS]
        html = "\n".join(htmls)[:TEXT_MAX_CHARS]
    millis = int(resource.get("internalDate") or 0)
    return MailMessage(
        id=str(resource["id"]),
        thread_id=str(resource.get("threadId") or resource["id"]),
        label_ids=tuple(resource.get("labelIds") or ()),
        internal_date=datetime.fromtimestamp(millis / 1000, tz=UTC),
        history_id=str(resource["historyId"]) if resource.get("historyId") else None,
        snippet=html_lib.unescape(str(resource.get("snippet") or "")),
        headers=headers,
        text=text,
        html=html,
    )


# ---------------------------------------------------------------- bounded HTTP


class _Transient(Exception):
    """An answer worth retrying (429, 5xx, a rate-limit 403)."""

    def __init__(self, response: httpx.Response) -> None:
        super().__init__(f"HTTP {response.status_code}")
        self.response = response


def _error_reasons(response: httpx.Response) -> set[str]:
    """The machine-readable reasons of a Google error body (never its free text)."""
    try:
        error = response.json().get("error")
    except ValueError:
        return set()
    if isinstance(error, str):
        return {error}
    if not isinstance(error, dict):
        return set()
    reasons = {str(item.get("reason")) for item in error.get("errors") or [] if item.get("reason")}
    for detail in error.get("details") or []:
        if isinstance(detail, dict) and detail.get("reason"):
            reasons.add(str(detail["reason"]))
    if error.get("status"):
        reasons.add(str(error["status"]))
    return reasons


def _retry_after(exc: BaseException) -> float | None:
    if isinstance(exc, _Transient):
        value = exc.response.headers.get("retry-after", "")
        if value.isdigit():
            return float(value)
    return None


def _is_transient(exc: BaseException) -> bool:
    return isinstance(exc, _Transient | httpx.TimeoutException | httpx.TransportError)


class GoogleHttp:
    """Sends one request to a Google endpoint with a deadline and bounded retries.

    One owner retries (`call_with_retries`): at most `max_attempts`, each attempt's timeout
    taken from what is left of `budget_seconds`, waiting as long as a 429 asks.
    `transport`, `clock` and `sleep` are injectable so tests need neither network nor time.
    """

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        budget_seconds: float = 30.0,
        max_attempts: int = 3,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(transport=transport, follow_redirects=False)
        self._budget = budget_seconds
        self._max_attempts = max_attempts
        self._clock = clock
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        bearer: str | None = None,
    ) -> httpx.Response:
        """Returns the response for every final status below 500 except 429.

        Raises:
            GmailApiError: no usable answer within the attempts or the time budget.
        """
        if urlsplit(url).hostname not in ALLOWED_HOSTS or not url.startswith("https://"):
            raise GmailApiError("refusing to call a host that is not Google's")
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}

        def attempt(timeout: float) -> httpx.Response:
            response = self._http.request(
                method, url, params=params, data=data, headers=headers, timeout=timeout
            )
            limited = response.status_code == 403 and _error_reasons(response) & (
                _RATE_LIMIT_REASONS | {"RESOURCE_EXHAUSTED"}
            )
            if response.status_code == 429 or response.status_code >= 500 or limited:
                raise _Transient(response)
            return response

        try:
            return call_with_retries(
                attempt,
                deadline=Deadline(self._budget, clock=self._clock),
                max_attempts=self._max_attempts,
                is_transient=_is_transient,
                attempt_timeout_cap=10.0,
                retry_after=_retry_after,
                sleep=self._sleep,
            )
        except (_Transient, httpx.HTTPError, DeadlineExceededError) as exc:
            # The exception text may hold a URL with a token; log and report only its type.
            raise GmailApiError(f"Google call failed: {type(exc).__name__}") from None


# ---------------------------------------------------------------- the real client


class HttpGmailClient:
    """Read-only Gmail over HTTPS for one connected account.

    Args:
        access_token: returns a valid access token; called with True to force a refresh after
            Gmail answered 401. Raises GmailReconnectNeededError when Google refuses.
        http: the bounded sender (tests pass one with a mock transport).
    """

    data_origin = ORIGIN_LIVE

    def __init__(self, access_token: Callable[[bool], str], http: GoogleHttp | None = None) -> None:
        self._access_token = access_token
        self._http = http or GoogleHttp()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        """GET a Gmail resource. A 404 is returned to the caller, who knows what it means."""
        url = f"{GMAIL_API}{path}"
        response = self._http.request("GET", url, params=params, bearer=self._access_token(False))
        if response.status_code == 401:
            response = self._http.request(
                "GET", url, params=params, bearer=self._access_token(True)
            )
        if response.status_code == 401:
            raise GmailReconnectNeededError("Gmail rejected a fresh access token")
        if response.status_code == 403:
            reasons = _error_reasons(response)
            if reasons & _DISABLED_REASONS:
                raise GmailApiDisabledError("Gmail API not enabled")
            if reasons & _SCOPE_REASONS:
                raise GmailReconnectNeededError("token lacks the read-only scope")
            raise GmailApiError("Gmail refused the request (403)")
        if response.status_code >= 400 and response.status_code != 404:
            raise GmailApiError(f"Gmail answered HTTP {response.status_code}")
        return response

    def get_profile(self) -> Profile:
        response = self._get("/profile")
        if response.status_code == 404:
            raise GmailApiError("mailbox not found")
        body = response.json()
        return Profile(email=str(body["emailAddress"]), history_id=str(body["historyId"]))

    def list_labels(self) -> list[Label]:
        response = self._get("/labels")
        if response.status_code == 404:
            raise GmailApiError("labels not found")
        return [
            Label(
                id=str(item["id"]), name=str(item.get("name", "")), type=str(item.get("type", ""))
            )
            for item in response.json().get("labels") or []
        ]

    def list_messages(
        self, *, query: str, label_id: str | None, page_token: str | None, max_results: int
    ) -> MessagePage:
        params: dict[str, Any] = {"q": query, "maxResults": max_results}
        if label_id:
            params["labelIds"] = label_id
        if page_token:
            params["pageToken"] = page_token
        response = self._get("/messages", params)
        if response.status_code == 404:
            raise GmailApiError("message list not found")
        body = response.json()
        refs = tuple(
            MessageRef(id=str(item["id"]), thread_id=str(item.get("threadId", item["id"])))
            for item in body.get("messages") or []
        )
        return MessagePage(messages=refs, next_page_token=body.get("nextPageToken"))

    def get_message(self, message_id: str, *, full: bool) -> MailMessage:
        if not _ID.match(message_id):
            raise MessageGoneError("not a Gmail message id")
        params: dict[str, Any] = {"format": "full" if full else "metadata"}
        if not full:
            params["metadataHeaders"] = list(METADATA_HEADERS)
        response = self._get(f"/messages/{message_id}", params)
        if response.status_code == 404:
            raise MessageGoneError("message deleted")
        return parse_message(response.json(), full=full)

    def list_history(
        self,
        *,
        start_history_id: str,
        label_id: str | None,
        page_token: str | None,
        max_results: int,
    ) -> HistoryPage:
        params: dict[str, Any] = {
            "startHistoryId": start_history_id,
            "maxResults": max_results,
            "historyTypes": ["messageAdded", "labelAdded"] if label_id else ["messageAdded"],
        }
        if label_id:
            params["labelId"] = label_id
        if page_token:
            params["pageToken"] = page_token
        response = self._get("/history", params)
        if response.status_code == 404:
            raise HistoryExpiredError("history cursor too old")
        body = response.json()
        ids: list[str] = []
        for record in body.get("history") or []:
            for change in (record.get("messagesAdded") or []) + (record.get("labelsAdded") or []):
                message = change.get("message") or {}
                if message.get("id"):
                    ids.append(str(message["id"]))
        return HistoryPage(
            message_ids=tuple(ids),
            next_page_token=body.get("nextPageToken"),
            history_id=str(body["historyId"]) if body.get("historyId") else None,
        )
