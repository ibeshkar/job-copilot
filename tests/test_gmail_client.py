# What: tests for the Gmail REST client and the bounded HTTP helper every Google call uses.
# Why: these pin the outbound guarantees: only Google's fixed hosts, bounded retries inside
#      one deadline, rate limits honoured, read-only GET requests, attachments never
#      downloaded, an expired history cursor reported as such, and no token in an error.
#      No network: an httpx mock transport answers.

import httpx
import pytest

from app.gmail.client import (
    ALLOWED_HOSTS,
    GoogleHttp,
    HttpGmailClient,
    html_to_text,
    parse_message,
)
from app.gmail.errors import (
    GmailApiDisabledError,
    GmailApiError,
    GmailReconnectNeededError,
    HistoryExpiredError,
    MessageGoneError,
)
from tests.gmail_fakes import GoogleStub, json_response

PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"


class Recorder:
    """A mock transport that answers from a list and records requests and timeouts."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


class StepClock:
    """A monotonic clock that jumps `step` seconds every time it is read."""

    def __init__(self, step: float) -> None:
        self.value, self.step = 0.0, step

    def __call__(self) -> float:
        self.value += self.step
        return self.value


def sender(recorder: Recorder, **options) -> tuple[GoogleHttp, list[float]]:
    sleeps: list[float] = []
    options.setdefault("sleep", sleeps.append)
    return GoogleHttp(transport=httpx.MockTransport(recorder), **options), sleeps


# ---------------------------------------------------------------- bounded HTTP


def test_only_googles_fixed_hosts_are_ever_called() -> None:
    recorder = Recorder(json_response(200, {}))
    http, _ = sender(recorder)
    assert {"accounts.google.com", "oauth2.googleapis.com", "gmail.googleapis.com"} == ALLOWED_HOSTS

    for url in (
        "https://evil.example/gmail/v1/users/me/profile",
        "https://gmail.googleapis.com.evil.example/x",
        "http://gmail.googleapis.com/gmail/v1/users/me/profile",  # not HTTPS
    ):
        with pytest.raises(GmailApiError):
            http.request("GET", url)
    assert recorder.requests == []  # refused before anything was sent


def test_a_rate_limit_waits_as_long_as_google_asks_then_succeeds() -> None:
    recorder = Recorder(
        httpx.Response(429, headers={"Retry-After": "2"}, json={}),
        json_response(200, {"ok": True}),
    )
    http, sleeps = sender(recorder)

    response = http.request("GET", PROFILE_URL, bearer="at-1")

    assert response.status_code == 200 and sleeps == [2.0]
    assert len(recorder.requests) == 2


def test_a_quota_403_is_retried_like_a_rate_limit() -> None:
    limited = json_response(403, {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}})
    recorder = Recorder(limited, json_response(200, {}))
    http, sleeps = sender(recorder)

    assert http.request("GET", PROFILE_URL).status_code == 200
    assert len(sleeps) == 1


def test_attempts_are_bounded() -> None:
    recorder = Recorder(json_response(503, {}))
    http, sleeps = sender(recorder, max_attempts=3)

    with pytest.raises(GmailApiError):
        http.request("GET", PROFILE_URL)
    assert len(recorder.requests) == 3 and len(sleeps) == 2


def test_the_deadline_bounds_the_whole_call_and_every_attempt() -> None:
    recorder = Recorder(json_response(503, {}))
    # Every look at the clock costs 4 "seconds": a 10-second budget is gone after two attempts.
    http, _ = sender(recorder, budget_seconds=10.0, max_attempts=50, clock=StepClock(4.0))

    with pytest.raises(GmailApiError):
        http.request("GET", PROFILE_URL)

    assert 1 <= len(recorder.requests) <= 2  # not 50
    for request in recorder.requests:
        assert request.extensions["timeout"]["read"] <= 10.0  # from the remaining budget


def test_an_error_never_contains_the_token_or_the_url() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect to {request.url}", request=request)

    http = GoogleHttp(transport=httpx.MockTransport(explode), sleep=lambda _s: None)
    with pytest.raises(GmailApiError) as caught:
        http.request("POST", "https://oauth2.googleapis.com/revoke", data={"token": "rt-secret"})

    text = f"{caught.value} {caught.value.user_message} {caught.value.__cause__}"
    assert "rt-secret" not in text and "oauth2.googleapis.com" not in text


# ---------------------------------------------------------------- the Gmail client


def client_over(stub: GoogleStub, tokens: list[str] | None = None) -> HttpGmailClient:
    """A client whose access token comes from `tokens` (first, then after a forced refresh)."""
    supply = tokens or ["at-1"]
    calls: list[bool] = []

    def access_token(force_refresh: bool) -> str:
        calls.append(force_refresh)
        return supply[min(len(calls) - 1, len(supply) - 1)]

    client = HttpGmailClient(access_token, stub.http())
    client.token_calls = calls  # for assertions
    return client


def test_listing_sends_the_query_the_page_token_and_the_label() -> None:
    stub = GoogleStub()
    client = client_over(stub)
    query = 'in:sent {"Bewerbung als"}'

    first = client.list_messages(query=query, label_id=None, page_token=None, max_results=2)
    second = client.list_messages(
        query=query, label_id=None, page_token=first.next_page_token, max_results=2
    )
    labelled = client.list_messages(
        query=query, label_id="Label_jobsuche", page_token=None, max_results=10
    )

    # Newest first, like Gmail. m016 is a private "Re: Bewerbung als …" the search also finds.
    assert [m.id for m in first.messages] == ["m016", "m006"] and first.next_page_token == "2"
    assert [m.id for m in second.messages] == ["m005", "m001"] and second.next_page_token is None
    assert [m.id for m in labelled.messages] == ["m006", "m005", "m001"]
    paged, with_label = stub.requests[1].url.params, stub.requests[2].url.params
    assert paged["pageToken"] == "2" and paged["maxResults"] == "2"
    assert paged["q"] == query and "labelIds" not in paged
    assert with_label["labelIds"] == "Label_jobsuche" and "pageToken" not in with_label


def test_headers_are_read_first_and_a_full_read_never_downloads_attachments() -> None:
    stub = GoogleStub()
    client = client_over(stub)

    headers_only = client.get_message("m001", full=False)
    full = client.get_message("m001", full=True)

    metadata_request, full_request = stub.requests
    assert metadata_request.url.params["format"] == "metadata"
    assert metadata_request.url.params.get_list("metadataHeaders") == [
        "From",
        "To",
        "Subject",
        "Date",
    ]
    assert headers_only.text is None and headers_only.is_sent
    assert headers_only.recipients == ("jobs@nordlicht-robotics.example",)
    assert full_request.url.params["format"] == "full"
    assert "hiermit bewerbe ich mich" in full.readable_text
    assert "Lebenslauf" not in (full.html or "")  # the PDF part is skipped, not decoded
    assert not any("attachments" in path for path in stub.paths())


def test_parsing_skips_every_part_with_a_file_name_or_an_attachment_id() -> None:
    resource = {
        "id": "x1",
        "threadId": "t1",
        "labelIds": ["INBOX"],
        "internalDate": "1780000000000",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [{"name": "Subject", "value": "Hello"}],
            "parts": [
                {"mimeType": "text/plain", "filename": "", "body": {"data": "SGFsbG8"}},
                {
                    "mimeType": "text/plain",
                    "filename": "notes.txt",
                    "body": {"data": "U0VDUkVU"},  # "SECRET", inline but a file
                },
                {"mimeType": "application/pdf", "filename": "", "body": {"attachmentId": "a1"}},
            ],
        },
    }
    message = parse_message(resource, full=True)
    assert message.text == "Hallo" and "SECRET" not in message.readable_text
    assert message.headers == {"subject": "Hello"}


def test_an_expired_history_cursor_and_a_deleted_message_are_told_apart() -> None:
    stub = GoogleStub()
    client = client_over(stub)

    with pytest.raises(HistoryExpiredError):
        client.list_history(start_history_id="5", label_id=None, page_token=None, max_results=10)
    with pytest.raises(MessageGoneError):
        client.get_message("m999", full=False)
    with pytest.raises(MessageGoneError):
        client.get_message("../labels", full=False)  # never put into a URL
    assert len(stub.requests) == 2


def test_history_returns_new_message_ids_and_the_mailbox_position() -> None:
    stub = GoogleStub(step=1)
    client = client_over(stub)
    start = GoogleStub(step=0)._mailbox().get_profile().history_id

    page = client.list_history(
        start_history_id=start, label_id=None, page_token=None, max_results=100
    )

    assert set(page.message_ids) == {"m020", "m021", "m022", "m023"}
    assert page.message_ids.count("m020") == 2  # Gmail may deliver a message twice
    assert page.next_page_token is None and int(page.history_id) > int(start)
    params = stub.requests[-1].url.params
    assert params["startHistoryId"] == start and params["historyTypes"] == "messageAdded"


def test_a_rejected_access_token_is_refreshed_once_then_reconnect_is_needed() -> None:
    stub = GoogleStub()
    stub.valid_access_tokens = {"at-2"}

    refreshed = client_over(stub, ["at-stale", "at-2"])
    assert refreshed.get_profile().email == "mira.sandhof@example.com"
    assert refreshed.token_calls == [False, True]

    still_rejected = client_over(stub, ["at-stale", "at-also-stale"])
    with pytest.raises(GmailReconnectNeededError):
        still_rejected.get_profile()


@pytest.mark.parametrize(
    ("reason", "error"),
    [
        ("insufficientPermissions", GmailReconnectNeededError),
        ("accessNotConfigured", GmailApiDisabledError),
        ("forbidden", GmailApiError),
    ],
)
def test_a_403_is_translated_by_its_reason(reason: str, error: type[Exception]) -> None:
    stub = GoogleStub()
    stub.queued.append(json_response(403, {"error": {"errors": [{"reason": reason}]}}))
    with pytest.raises(error):
        client_over(stub).get_profile()


def test_every_gmail_request_is_a_get_under_users_me() -> None:
    stub = GoogleStub(step=1)
    client = client_over(stub)
    client.get_profile()
    client.list_labels()
    client.list_messages(query="in:sent", label_id=None, page_token=None, max_results=5)
    client.get_message("m020", full=True)
    client.list_history(start_history_id="1000", label_id=None, page_token=None, max_results=5)

    assert {request.method for request in stub.requests} == {"GET"}
    assert all(path.startswith("/gmail/v1/users/me/") for path in stub.paths())
    assert len(stub.paths()) == len(stub.requests) == 5


def test_html_bodies_become_plain_text() -> None:
    markup = "<html><head><style>p{}</style></head><body><p>Hi&nbsp;Mira,</p><p>A &amp; B</p>"
    assert html_to_text(markup + "<script>alert(1)</script></body></html>") == "Hi Mira,\nA & B"
