# What: tests for the outbound destination checks (app/guards/url_guard.py) and the hardened
#       download (app/services/web_fetch.py): address ranges, credentials, redirects, DNS
#       rebinding, size and time limits, and what reaches the log.
# Why: the download code is what stands between a URL and the internal network. Every blocked
#      case must be blocked *before* a request is sent, so each test counts the requests that
#      reached the HTTP transport (zero for a blocked URL). No test touches the real network:
#      DNS is a function, the transport is `httpx.MockTransport`; the two tests that use real
#      sockets talk to a server on this machine's loopback interface only.
# Used by: pytest.

import datetime
import http.server
import ipaddress
import logging
import ssl
import threading

import httpx
import pytest

from app.guards import url_guard
from app.guards.url_guard import checked_destination, is_public_address, url_label, validate_url
from app.services import web_fetch
from app.services.web_fetch import MAX_BYTES, MAX_REDIRECTS, PinnedTransport, fetch_page_text
from app.utils.errors import FetchError, GuardBlockedError
from tests.copilot_fakes import PUBLIC_IP, FakeWeb, posting_page
from tests.graph_fakes import POSTING

JOB_URL = "https://jobs.example.com/postings/42?ref=mail"


def _redirect(location: str, status: int = 302):
    return lambda request: httpx.Response(status, headers={"location": location})


# ---------------------------------------------------------------- which addresses are public


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT (was missed by the old check)
        "100.127.255.254",
        "0.0.0.0",
        "224.0.0.1",  # multicast
        "240.0.0.1",  # reserved
        "255.255.255.255",
        "192.0.2.1",  # documentation range
        "198.18.0.1",  # benchmarking
        "::1",  # IPv6 loopback
        "fc00::1",  # IPv6 unique local (ULA)
        "fd12:3456:789a::1",
        "fe80::1",  # IPv6 link-local
        "ff02::1",  # IPv6 multicast
        "::",
        "::ffff:127.0.0.1",  # IPv4 inside IPv6
        "::ffff:10.0.0.1",
        "::ffff:100.64.0.1",
        "64:ff9b::7f00:1",  # NAT64 form of 127.0.0.1
        "2001:db8::1",  # documentation
    ],
)
def test_non_public_addresses_are_blocked(address: str) -> None:
    assert not is_public_address(ipaddress.ip_address(address))
    host = f"[{address}]" if ":" in address else address
    with pytest.raises(GuardBlockedError):
        validate_url(f"http://{host}/admin")
    # The same address behind a harmless-looking name.
    with pytest.raises(GuardBlockedError):
        validate_url("https://jobs.example.com/1", resolver=lambda _host: [address])


@pytest.mark.parametrize(
    "address", ["93.184.216.34", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"]
)
def test_public_addresses_pass(address: str) -> None:
    assert is_public_address(ipaddress.ip_address(address))
    destination = checked_destination("https://jobs.example.com:8443/1", lambda _host: [address])
    assert (destination.host, destination.port) == ("jobs.example.com", 8443)
    assert destination.addresses == (address,)


def test_one_private_answer_blocks_a_host_with_public_answers_too() -> None:
    with pytest.raises(GuardBlockedError):
        validate_url("https://jobs.example.com/1", resolver=lambda _h: [PUBLIC_IP, "10.0.0.1"])


@pytest.mark.parametrize(
    "url",
    [
        "https://user:secret@jobs.example.com/1",
        "https://user@jobs.example.com/1",
        "https://:secret@jobs.example.com/1",
        "ftp://jobs.example.com/1",
        "file:///etc/passwd",
        "gopher://jobs.example.com/1",
        "https://jobs.example.com:99999/1",
        "https:///no-host",
        "jobs.example.com/1",
    ],
)
def test_credentials_other_schemes_and_malformed_urls_never_reach_dns(url: str) -> None:
    lookups = []

    def resolver(host: str) -> list[str]:
        lookups.append(host)
        return [PUBLIC_IP]

    with pytest.raises(GuardBlockedError):
        validate_url(url, resolver=resolver)
    assert lookups == []


def test_url_label_shows_the_host_and_a_hash_only() -> None:
    label = url_label("https://jobs.example.com/people/alex?token=s3cr3t")

    assert label.startswith("jobs.example.com#") and len(label) == len("jobs.example.com#") + 8
    assert "alex" not in label and "s3cr3t" not in label
    assert url_label("https://jobs.example.com/other") != label


# ---------------------------------------------------------------- the download


def test_a_page_is_fetched_with_one_request_to_the_checked_address() -> None:
    web = FakeWeb({JOB_URL: posting_page()}, dns={"jobs.example.com": [PUBLIC_IP]})

    text = web.fetch(JOB_URL)

    assert POSTING[:60] in text
    assert web.requests == [JOB_URL]  # the server sees the original host, path and query
    assert web.connections == [PUBLIC_IP]  # ... but the connection went to the checked IP
    assert web.sni == ["jobs.example.com"]  # TLS still names (and verifies) the host
    assert web.lookups == ["jobs.example.com"]  # resolved once, by the guard


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "169.254.169.254", "100.64.0.1", "::1", "fc00::1", "fe80::1"],
)
def test_a_host_on_an_internal_address_gets_zero_requests(address: str) -> None:
    web = FakeWeb({JOB_URL: posting_page()}, dns={"jobs.example.com": [address]})

    with pytest.raises(GuardBlockedError):
        web.fetch(JOB_URL)

    assert web.requests == []


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/admin", "http://100.64.0.1/", "http://[::1]/", "http://[fd00::1]/x"],
)
def test_internal_ip_literals_get_zero_requests(url: str) -> None:
    # This fake DNS would call any name public. An address written in the URL is judged as
    # that address and never handed to a resolver, so no DNS answer can vouch for it.
    web = FakeWeb()

    with pytest.raises(GuardBlockedError):
        web.fetch(url)

    assert web.requests == [] and web.lookups == []


@pytest.mark.parametrize("host", ["2130706433", "0x7f.0.0.1", "127.1", "017700000001"])
def test_other_spellings_of_an_internal_address_are_judged_by_what_they_resolve_to(
    host: str,
) -> None:
    """Forms like "127.1" are not IP literals for Python, but the system resolver turns them
    into 127.0.0.1. They take the resolver path, and the resolved address is what is checked
    (and the only address a connection could go to)."""
    web = FakeWeb(dns={host: ["127.0.0.1"]})

    with pytest.raises(GuardBlockedError):
        web.fetch(f"http://{host}/admin")

    assert web.requests == []


def test_a_public_ipv6_address_is_pinned_too() -> None:
    address = "2606:2800:220:1:248:1893:25c8:1946"
    web = FakeWeb({JOB_URL: posting_page()}, dns={"jobs.example.com": [address]})

    assert POSTING[:40] in web.fetch(JOB_URL)
    assert web.connections == [address] and web.requests == [JOB_URL]


def test_credentials_in_the_url_get_zero_requests() -> None:
    web = FakeWeb({"https://jobs.example.com/1": posting_page()})

    with pytest.raises(GuardBlockedError):
        web.fetch("https://alex:hunter2@jobs.example.com/1")

    assert web.requests == [] and web.lookups == []


def test_dns_rebinding_cannot_move_the_connection() -> None:
    """The name answers with a public address when it is checked and would answer with an
    internal one afterwards. The download resolves once and connects to what it checked."""
    answers = iter([[PUBLIC_IP], ["127.0.0.1"], ["127.0.0.1"]])
    web = FakeWeb({JOB_URL: posting_page()}, dns={"jobs.example.com": lambda _host: next(answers)})

    web.fetch(JOB_URL)

    assert web.lookups == ["jobs.example.com"]  # no second lookup that could be rebound
    assert web.connections == [PUBLIC_IP]


def test_rebinding_between_two_hops_is_checked_again() -> None:
    """A redirect back to the same host is a new hop: resolved and checked again."""
    answers = iter([[PUBLIC_IP], ["10.0.0.7"]])
    web = FakeWeb(
        {
            "https://jobs.example.com/a": _redirect("/b"),
            "https://jobs.example.com/b": posting_page(),
        },
        dns={"jobs.example.com": lambda _host: next(answers)},
    )

    with pytest.raises(GuardBlockedError):
        web.fetch("https://jobs.example.com/a")

    assert web.requests == ["https://jobs.example.com/a"]  # /b was never requested
    assert web.connections == [PUBLIC_IP]


def test_the_next_checked_address_is_tried_when_one_is_down() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "1.1.1.1":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, html=posting_page())

    text = fetch_page_text(
        JOB_URL, transport=httpx.MockTransport(handler), resolver=lambda _h: ["1.1.1.1", PUBLIC_IP]
    )

    assert POSTING[:40] in text
    assert seen == ["1.1.1.1", PUBLIC_IP]


# ---------------------------------------------------------------- redirects


def test_redirects_are_followed_and_every_hop_is_checked() -> None:
    web = FakeWeb(
        {
            "https://short.example/x": _redirect("https://jobs.example.com/a", 301),
            "https://jobs.example.com/a": _redirect("/postings/42?ref=mail", 307),
            JOB_URL: posting_page(),
        },
        dns={"short.example": ["1.1.1.1"], "jobs.example.com": [PUBLIC_IP]},
    )

    text = web.fetch("https://short.example/x")

    assert POSTING[:40] in text
    assert web.requests == ["https://short.example/x", "https://jobs.example.com/a", JOB_URL]
    assert web.connections == ["1.1.1.1", PUBLIC_IP, PUBLIC_IP]
    assert web.lookups == ["short.example", "jobs.example.com", "jobs.example.com"]


@pytest.mark.parametrize(
    "target",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8501/admin",
        "http://[::1]/",
        "https://internal.example/secret",  # a name that resolves to a private address
        "https://100.64.0.1/",
    ],
)
def test_redirect_to_an_internal_address_stops_after_the_first_hop(target: str) -> None:
    body_read = []

    class _Body(httpx.SyncByteStream):
        def __iter__(self):
            body_read.append(True)
            yield b"<html>redirecting</html>"

    def first_hop(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": target}, stream=_Body())

    web = FakeWeb(
        {"http://jobs.example.com/go": first_hop},
        dns={"jobs.example.com": [PUBLIC_IP], "internal.example": ["10.1.2.3"]},
    )

    with pytest.raises(GuardBlockedError):
        web.fetch("http://jobs.example.com/go")

    assert web.requests == ["http://jobs.example.com/go"]  # the target got zero requests
    assert body_read == []  # and the redirect's body was never read


@pytest.mark.parametrize(
    "target",
    [
        "http://jobs.example.com/postings/42",  # https → http
        "ftp://jobs.example.com/file",
        "file:///etc/passwd",
        "https://user:pw@jobs.example.com/x",
        "javascript:alert(1)",
    ],
)
def test_redirect_to_a_downgrade_or_another_scheme_is_refused(target: str) -> None:
    web = FakeWeb({"https://jobs.example.com/go": _redirect(target)})

    with pytest.raises(GuardBlockedError):
        web.fetch("https://jobs.example.com/go")

    assert web.requests == ["https://jobs.example.com/go"]


@pytest.mark.parametrize("location", ["javascript:alert(1)", "https://[not-an-address]/x", ""])
def test_a_redirect_the_client_cannot_address_is_an_app_error_not_a_crash(location: str) -> None:
    """A server controls the Location header. Whatever it sends, the caller gets one of the
    app's typed errors (never a raw httpx exception), and nothing more is requested."""
    web = FakeWeb({"https://jobs.example.com/go": _redirect(location)})

    with pytest.raises((GuardBlockedError, FetchError)):
        web.fetch("https://jobs.example.com/go")

    assert web.requests == ["https://jobs.example.com/go"]


def test_http_may_redirect_up_to_https() -> None:
    web = FakeWeb({"http://jobs.example.com/a": _redirect(JOB_URL), JOB_URL: posting_page()})

    assert POSTING[:40] in web.fetch("http://jobs.example.com/a")


def test_too_many_redirects_stop_the_download() -> None:
    web = FakeWeb()
    web.pages = {f"https://jobs.example.com/{i}": _redirect(f"/{i + 1}") for i in range(20)}

    with pytest.raises(FetchError):
        web.fetch("https://jobs.example.com/0")

    assert len(web.requests) == MAX_REDIRECTS + 1


# ---------------------------------------------------------------- limits and errors


def test_a_page_over_the_size_limit_is_cut_off() -> None:
    chunks_sent = []

    class _Endless(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(1000):
                chunks_sent.append(1)
                yield b"x" * 64 * 1024

    web = FakeWeb({JOB_URL: lambda request: httpx.Response(200, stream=_Endless())})

    with pytest.raises(FetchError):
        web.fetch(JOB_URL)

    assert len(chunks_sent) * 64 * 1024 <= MAX_BYTES + 2 * 64 * 1024  # stopped right at the cap


def test_the_whole_download_has_one_time_budget() -> None:
    now = [0.0]

    class _Slow(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(100):
                now[0] += 4.0  # each chunk "takes" 4 seconds on the fake clock
                yield b"<p>still loading</p>"

    web = FakeWeb({JOB_URL: lambda request: httpx.Response(200, stream=_Slow())})

    with pytest.raises(FetchError, match="too long"):
        web.fetch(JOB_URL, clock=lambda: now[0])

    assert now[0] <= web_fetch.TOTAL_TIMEOUT_SECONDS + 4.0  # no real waiting, no endless read


def test_time_spent_on_redirects_counts_towards_the_budget() -> None:
    now = [0.0]

    def slow_redirect(request: httpx.Request) -> httpx.Response:
        now[0] += 20.0
        return httpx.Response(302, headers={"location": "/next"})

    web = FakeWeb({"https://jobs.example.com/next": slow_redirect})
    web.pages["https://jobs.example.com/start"] = slow_redirect

    with pytest.raises(FetchError, match="too long"):
        web.fetch("https://jobs.example.com/start", clock=lambda: now[0])

    assert len(web.requests) == 2  # the third hop was not started


def test_http_errors_and_empty_pages_are_fetch_errors() -> None:
    web = FakeWeb({"https://jobs.example.com/empty": "<html><body></body></html>"})

    with pytest.raises(FetchError):
        web.fetch("https://jobs.example.com/missing")  # 404
    with pytest.raises(FetchError):
        web.fetch("https://jobs.example.com/empty")


def test_logs_and_errors_never_contain_the_path_or_query(caplog) -> None:
    secret_url = "https://jobs.example.com/people/alex-novak?token=s3cr3t-value"
    web = FakeWeb({secret_url: posting_page()}, dns={"internal.example": ["10.0.0.1"]})

    with caplog.at_level(logging.DEBUG):
        web.fetch(secret_url)
        with pytest.raises(FetchError) as not_found:
            web.fetch(secret_url + "&missing=1")
        with pytest.raises(GuardBlockedError) as blocked:
            web.fetch("https://internal.example/people/alex-novak?token=s3cr3t-value")

    written = caplog.text + str(not_found.value) + str(blocked.value)
    assert "s3cr3t-value" not in written and "alex-novak" not in written
    assert not_found.value.__cause__ is None  # no chained httpx error carrying the URL
    assert "jobs.example.com#" in caplog.text  # the host and a short hash are logged


def test_the_environment_cannot_add_a_proxy(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    web = FakeWeb({JOB_URL: posting_page()})

    assert POSTING[:40] in web.fetch(JOB_URL)
    assert web.connections == [PUBLIC_IP]


# ---------------------------------------------------------------- real sockets (loopback only)


class _Echo(http.server.BaseHTTPRequestHandler):
    """Answers every GET with the Host header it received."""

    def do_GET(self) -> None:  # noqa: N802 (the name is fixed by http.server)
        body = f"host={self.headers['Host']} path={self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def loopback_server():
    """A real HTTP server on 127.0.0.1 (never reachable from outside this machine)."""
    server = http.server.HTTPServer(("127.0.0.1", 0), _Echo)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _allow_loopback(monkeypatch) -> None:
    """Only for the socket tests: let the pinned transport connect to this machine."""
    monkeypatch.setattr(url_guard, "is_public_address", lambda ip: True)


def test_pinned_transport_really_connects_to_the_checked_address(
    loopback_server, monkeypatch
) -> None:
    """The host name `jobs.example.test` does not exist in DNS. The request can only succeed
    if the client connects to the address the resolver returned and never resolves the name
    itself, while the server still sees the original Host header."""
    _allow_loopback(monkeypatch)
    port = loopback_server.server_address[1]
    transport = PinnedTransport(resolver=lambda host: ["127.0.0.1"])

    with httpx.Client(transport=transport, trust_env=False) as client:
        response = client.get(f"http://jobs.example.test:{port}/postings/42?ref=mail")

    assert response.text == f"host=jobs.example.test:{port} path=/postings/42?ref=mail"


def _certificate(tmp_path, host: str):
    """A self-signed certificate for `host`, written as PEM files."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / f"{host}.crt", tmp_path / f"{host}.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_file, key_file


def test_pinned_https_verifies_the_certificate_for_the_host_name(tmp_path, monkeypatch) -> None:
    """Connecting to an IP address must not weaken TLS: SNI and the certificate check use the
    host name. A server whose certificate is for that name is accepted; the same server is
    refused when the URL names another host (same pinned address)."""
    _allow_loopback(monkeypatch)
    cert_file, key_file = _certificate(tmp_path, "jobs.example.test")
    server = http.server.HTTPServer(("127.0.0.1", 0), _Echo)
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert_file, key_file)
    sni_seen = []
    server_tls.sni_callback = lambda sock, name, ctx: sni_seen.append(name)
    server.socket = server_tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    trust = ssl.create_default_context(cafile=str(cert_file))  # trusts only this certificate
    try:
        transport = PinnedTransport(
            inner=httpx.HTTPTransport(verify=trust, retries=0),
            resolver=lambda host: ["127.0.0.1"],
        )
        with httpx.Client(transport=transport, trust_env=False) as client:
            good = client.get(f"https://jobs.example.test:{port}/x")
            with pytest.raises(httpx.ConnectError):  # certificate is not valid for this name
                client.get(f"https://other.example.test:{port}/x")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert good.text == f"host=jobs.example.test:{port} path=/x"
    assert sni_seen[0] == "jobs.example.test"  # the host name was sent as SNI, not the IP
