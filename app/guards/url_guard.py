# What: decides whether a URL is safe for the app to download (SSRF protection), and which
#       IP address the download must connect to.
# Why: if the app fetched any URL a user (or a web page) gave it, an attacker could make it read
#      internal addresses like http://127.0.0.1 or cloud metadata at http://169.254.169.254.
#      We only allow http(s) URLs without credentials whose host resolves to globally routable
#      addresses. `checked_destination()` returns the addresses that passed, so the HTTP client
#      connects to exactly those (app/services/web_fetch.py) instead of resolving the name a
#      second time: a DNS answer that changes between check and connect (DNS rebinding) can't
#      redirect the request to an internal address.
# Used by: app/services/web_fetch.py (every hop of a download, redirects included).

import hashlib
import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.utils.errors import GuardBlockedError

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}
BLOCKED_MESSAGE = "I can't open that link. Please paste the job text instead."

Resolver = Callable[[str], list[str]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


@dataclass(frozen=True)
class Destination:
    """Where one request may connect: the URL's host and the addresses that passed the check."""

    scheme: str
    host: str
    port: int
    addresses: tuple[str, ...]


def url_label(url: str) -> str:
    """A log-safe name for a URL: its host and a short hash, never the path or query.

    Example: "jobs.example.com#3f9c2a1b". Paths and query strings can carry personal data or
    tokens, so they are never written to the log or put into error details.
    """
    try:
        host = urlsplit(url.strip()).hostname or "?"
    except ValueError:
        host = "?"
    digest = hashlib.sha256(url.strip().encode("utf-8", "replace")).hexdigest()[:8]
    return f"{host[:80]}#{digest}"


def _blocked(url: str, why: str) -> GuardBlockedError:
    return GuardBlockedError(f"Blocked URL {url_label(url)}: {why}", user_message=BLOCKED_MESSAGE)


def is_public_address(ip: IPAddress) -> bool:
    """True only for globally routable unicast addresses.

    `is_global` is False for private ranges, loopback, link-local, documentation ranges and
    the carrier-grade NAT range 100.64.0.0/10; multicast and reserved ranges are refused
    explicitly. An IPv4 address wrapped in IPv6 (::ffff:10.0.0.1) is judged as that IPv4
    address.
    """
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_global) and not (
        ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_private
        or ip.is_unspecified
    )


def ip_literal(host: str) -> str | None:
    """The address if `host` is an IP literal ("10.0.0.1", "::1", "[::1]"), else None."""
    bare = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        return str(ipaddress.ip_address(bare.split("%")[0]))
    except ValueError:
        return None


def resolve_host(host: str) -> list[str]:
    """Return all IP addresses a host name resolves to (IP literals return themselves)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        raise GuardBlockedError(
            f"Cannot resolve host of {url_label('//' + host)}",
            user_message="I couldn't find that website.",
        ) from exc
    # Keep the resolver's order (the system's preference), without duplicates.
    return list(dict.fromkeys(info[4][0] for info in infos))


def check_url_shape(url: str) -> tuple[str, str, int]:
    """Check what can be checked without the network; return (scheme, host, port).

    Rules: http or https, a host name, no `user:password@` part, a valid port.

    Raises:
        GuardBlockedError: the URL is not allowed.
    """
    text = url.strip()
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as exc:
        raise _blocked(text, "malformed") from exc
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise _blocked(text, "scheme not allowed")
    if not parts.hostname:
        raise _blocked(text, "no host")
    if parts.username is not None or parts.password is not None:
        raise _blocked(text, "credentials in URL")
    return scheme, parts.hostname, port or DEFAULT_PORTS[scheme]


def checked_host(
    scheme: str, host: str, port: int, resolver: Resolver | None = None, label: str = ""
) -> Destination:
    """Resolve `host` once and return the addresses a client may connect to.

    Every address the name resolves to must be public; one internal address blocks the host
    (a name that answers with both a public and a private address is not trusted). A host
    that is already an IP address ("127.0.0.1", "::1") is judged as exactly that address and
    is never handed to a resolver, so no DNS answer can vouch for it.

    Raises:
        GuardBlockedError: the scheme or one of the addresses is not allowed.
    """
    label = label or url_label(f"{scheme}://{host}")
    blocked = GuardBlockedError(f"Blocked URL {label}", user_message=BLOCKED_MESSAGE)
    if scheme not in ALLOWED_SCHEMES or not host:
        raise blocked
    literal = ip_literal(host)
    addresses = [literal] if literal is not None else (resolver or resolve_host)(host)
    if not addresses:
        raise blocked
    for address in addresses:
        try:
            # Strip an IPv6 zone like "fe80::1%en0" before parsing.
            ip = ipaddress.ip_address(address.split("%")[0])
        except ValueError:
            raise blocked from None
        if not is_public_address(ip):
            raise blocked
    return Destination(scheme, host, port, tuple(a.split("%")[0] for a in addresses))


def checked_destination(url: str, resolver: Resolver | None = None) -> Destination:
    """Check a URL's shape, resolve its host once and return where a client may connect.

    Raises:
        GuardBlockedError: the URL's shape or one of its addresses is not allowed.
    """
    scheme, host, port = check_url_shape(url)
    return checked_host(scheme, host, port, resolver, url_label(url))


def validate_url(url: str, resolver: Resolver | None = None) -> str:
    """Check that `url` is safe to fetch.

    Rules: scheme is http or https, there is a host name, no credentials, and every IP address
    the host resolves to is globally routable (not private, loopback, link-local, carrier-grade
    NAT, multicast or reserved).

    A caller that goes on to download the URL must use `checked_destination()` and connect to
    the returned addresses; resolving the name again would reopen the DNS-rebinding gap.

    Returns:
        The URL, stripped, if it is safe.

    Raises:
        GuardBlockedError: the URL is not allowed.
    """
    checked_destination(url, resolver)
    return url.strip()
