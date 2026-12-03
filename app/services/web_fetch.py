# What: downloads a job page safely and extracts its main text with trafilatura.
# Why: users often paste a link instead of the text. Every hop of the download (the first URL
#      and each redirect) is checked by the URL guard, and the connection goes to the very IP
#      address that was checked (`PinnedTransport`), so a DNS answer that changes after the
#      check cannot send the request to an internal address. Downloads have a time limit per
#      hop, one overall time budget and a size limit (docs/SECURITY.md).
#      *Whether* a URL may be fetched at all is decided elsewhere, outside the model:
#      app/guards/url_authorization.py and the copilot graph's tool step.
# Used by: app/agent/nodes/ingest.py (the user's own "add job" link, via GraphDeps.fetch_url),
#          app/tools/job_posting.py (the copilot's fetch_job_posting tool).

import logging
import time
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura

from app.config import get_settings
from app.guards.url_guard import (
    BLOCKED_MESSAGE,
    DEFAULT_PORTS,
    Destination,
    Resolver,
    check_url_shape,
    checked_host,
    ip_literal,
    url_label,
)
from app.utils.deadline import Deadline, DeadlineExceededError
from app.utils.errors import FetchError, GuardBlockedError
from app.utils.logging import get_logger

logger = get_logger(__name__)

TIMEOUT_SECONDS = 10  # per network operation of one hop (connect, read)
TOTAL_TIMEOUT_SECONDS = 30  # the whole download: every redirect and the body together
MAX_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_REDIRECTS = 5
MAX_ADDRESSES = 3  # checked addresses tried for one host before giving up
_HEADERS = {"User-Agent": "JobApplicationCopilot/0.1 (+personal job-search assistant)"}

# httpx logs every request URL at INFO, query string included. Links can carry personal data
# or tokens, so only warnings and errors of the HTTP client reach the log.
logging.getLogger("httpx").setLevel(logging.WARNING)


class PinnedTransport(httpx.BaseTransport):
    """An HTTP transport that only connects to addresses the URL guard has just checked.

    For every request it resolves the host once (`checked_destination`), refuses the request
    if any address is not public, and then sends the request to one of the checked IP
    addresses. The `Host` header and, for https, the TLS server name (SNI and certificate
    check) stay the original host name, so the server and its certificate are verified
    exactly as for a normal request. The HTTP client never resolves the name itself.

    Args:
        inner: the transport that really sends the request (tests pass `httpx.MockTransport`).
        resolver: host name → IP addresses (tests fake DNS here).
    """

    def __init__(
        self, inner: httpx.BaseTransport | None = None, resolver: Resolver | None = None
    ) -> None:
        self._inner = inner or httpx.HTTPTransport(retries=0)
        self._resolver = resolver

    @staticmethod
    def pin(request: httpx.Request, destination: Destination, address: str) -> httpx.Request:
        """The same request, addressed to `address` but still meant for the original host."""
        extensions = dict(request.extensions)
        if ip_literal(destination.host) is None:
            # httpcore uses this name for SNI and for checking the certificate.
            extensions["sni_hostname"] = destination.host
        return httpx.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=request.headers,  # carries "Host: <original host>" from the client
            stream=request.stream,
            extensions=extensions,
        )

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # Checked on the URL exactly as the HTTP client parsed it (no second parser that
        # could disagree about which part is the host).
        url = request.url
        label = url_label(str(url))
        if url.userinfo:
            raise GuardBlockedError(f"Blocked URL {label}", user_message=BLOCKED_MESSAGE)
        host = url.raw_host.decode("ascii")  # the ASCII (punycode) form that DNS sees
        port = url.port or DEFAULT_PORTS.get(url.scheme, 0)
        destination = checked_host(url.scheme, host, port, self._resolver, label)
        last_error: httpx.TransportError | None = None
        for address in destination.addresses[:MAX_ADDRESSES]:
            try:
                return self._inner.handle_request(self.pin(request, destination, address))
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_error = exc  # that address is down: try the next checked one
        assert last_error is not None  # `checked_destination` never returns no address
        raise last_error

    def close(self) -> None:
        self._inner.close()


def _next_hop(current: str, location: str) -> str:
    """The absolute URL a redirect points to.

    Raises:
        GuardBlockedError: the target is not an http(s) URL, carries credentials, or moves
            from https down to http.
        FetchError: the redirect names no target.
    """
    if not location.strip():
        raise FetchError(f"Redirect without a target: {url_label(current)}")
    target = urljoin(current, location)
    scheme, _host, _port = check_url_shape(target)
    if urlsplit(current).scheme.lower() == "https" and scheme != "https":
        raise GuardBlockedError(
            f"Redirect from https to http refused: {url_label(target)}",
            user_message=BLOCKED_MESSAGE,
        )
    return target


def _read_capped(response: httpx.Response, deadline: Deadline, url: str) -> str:
    """Read the body, stopping at MAX_BYTES or when the time budget is used up."""
    body = bytearray()
    for part in response.iter_bytes():
        body += part
        if len(body) > MAX_BYTES:
            raise FetchError(f"Page larger than {MAX_BYTES} bytes: {url_label(url)}")
        if deadline.expired:
            raise FetchError(f"Download took too long: {url_label(url)}")
    return bytes(body).decode(response.encoding or "utf-8", errors="replace")


def _download(
    url: str,
    transport: httpx.BaseTransport | None,
    resolver: Resolver | None,
    clock: Callable[[], float],
) -> str:
    """Return the HTML of `url`. Redirects are followed by hand, at most MAX_REDIRECTS, and
    every hop passes the destination check inside `PinnedTransport` before any connection."""
    deadline = Deadline(TOTAL_TIMEOUT_SECONDS, clock=clock)
    pinned = PinnedTransport(transport, resolver)
    # trust_env=False: no proxy from the environment (a proxy would resolve the name itself
    # and undo the pinning) and no credentials from ~/.netrc.
    with httpx.Client(
        transport=pinned, follow_redirects=False, headers=_HEADERS, trust_env=False
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            timeout = deadline.attempt_timeout(cap=TIMEOUT_SECONDS)
            try:
                with client.stream("GET", url, timeout=timeout) as response:
                    if response.is_redirect:
                        # The redirect's body is never read; the next hop is checked like
                        # the first.
                        url = _next_hop(url, response.headers.get("location", ""))
                        continue
                    response.raise_for_status()
                    return _read_capped(response, deadline, url)
            except httpx.InvalidURL:
                # The URL, or the `Location` a server answered with (e.g. "javascript:…"),
                # is not something the HTTP client can address. httpx raises this outside
                # its HTTPError family; nothing was sent to such a target.
                raise GuardBlockedError(
                    f"Malformed URL or redirect target refused: {url_label(url)}",
                    user_message=BLOCKED_MESSAGE,
                ) from None
    raise FetchError(f"Too many redirects: {url_label(url)}")


def fetch_page_text(
    url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    resolver: Resolver | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Download a web page and return its main text (no menus, ads or footers).

    Args:
        url: an http(s) URL. The caller is responsible for *who asked* for it (see
            app/guards/url_authorization.py); this function checks *where it points*.
        transport: replaces the real network (tests); it sits behind the destination check.
        resolver: replaces DNS (tests).
        clock: the time source of the overall time budget (tests).

    Raises:
        GuardBlockedError: the URL (or a redirect) points somewhere unsafe.
        FetchError: download failed, timed out, was too large, or had no readable text
            (for example a login page).
    """
    if transport is None and get_settings().offline_mode:  # demo pages only, no download
        from app.offline.web import page_text

        return page_text(url)
    label = url_label(url)
    try:
        html = _download(url, transport, resolver, clock)
    except httpx.HTTPError as exc:
        # Only the error type, and no chained exception: httpx messages (and so a logged
        # traceback) contain the full URL with its query string.
        raise FetchError(f"Download failed for {label}: {type(exc).__name__}") from None
    except DeadlineExceededError:
        raise FetchError(f"Download took too long: {label}") from None

    text = trafilatura.extract(html, include_comments=False, include_tables=True)
    if not text or not text.strip():
        raise FetchError(f"No readable text at {label}")
    logger.info("Fetched %s (%d characters of text)", label, len(text))
    return text
