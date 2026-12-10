#!/usr/bin/env python3
"""Shared bounded-egress guard for MCP servers (stdlib-only).

Guest-access plan (2026-12-10-guest-access.md) rev 2 item 2: SSRF
read-back risk — a fetcher follows redirects to internal endpoints and
the response content goes back through an LLM, which reads internal
endpoints aloud. This guard is the shared resolve-validate-reject
helper every URL-accepting MCP server routes outbound fetches through
(first adopter: mcp/servers/vision/server.py; Phase 5 rolls it out to
crawl / media / knowledge).

Contract:
  - scheme must be http/https (nothing else);
  - the hostname is resolved (or parsed as a literal IP) and EVERY
    resulting address must be publicly routable — loopback, RFC1918 /
    other private ranges, link-local (incl. the 169.254.169.254 cloud
    metadata address and docker-internal names that resolve to 172.x),
    IPv6 unique-local, multicast, reserved and unspecified are all
    refused; IPv4-mapped IPv6 literals are unwrapped and checked as v4;
  - redirects are the CALLER's job to follow manually
    (``follow_redirects=False``), revalidating EVERY hop with
    :func:`resolve_redirect` — at most ``MAX_REDIRECTS`` hops.

Deliberately stdlib-only (socket/ipaddress/urllib) so every MCP server
image can import it with zero new dependencies. Pure + unit-tested
(tests/test_egress_guard.py); no network I/O unless a real resolver is
used (tests inject ``resolver``).

Known limit (accepted for the window, per plan rev 2 item 2): resolve-
then-connect leaves a DNS-rebinding gap between validation and the
actual connection. The stretch fix (pin the validated IP into the
connection via a custom transport) is post-window.
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.parse
from typing import Callable, Iterable, Optional

#: Maximum number of redirect hops a caller may follow (plan rev 2 item 2).
MAX_REDIRECTS: int = 3

_ALLOWED_SCHEMES = ("http", "https")

_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})


class EgressError(ValueError):
    """Raised when a URL or host is refused by the egress guard."""


def _default_resolver(host: str, port: Optional[int]) -> Iterable[str]:
    """Resolve host -> all address strings (socket.getaddrinfo)."""
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    return [info[4][0] for info in infos]


def _blocked_reason(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> Optional[str]:
    """Return a human-readable block reason for an address, or None if public."""
    # Unwrap IPv4-mapped IPv6 (::ffff:127.0.0.1) so the v4 rules apply.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link-local (incl. cloud metadata 169.254.169.254)"
    if ip.is_private:
        return "private / RFC1918"
    if ip.is_reserved:
        return "reserved"
    if ip.is_multicast:
        return "multicast"
    if ip.is_unspecified:
        return "unspecified"
    return None


def validate_ip(ip_str: str) -> None:
    """Raise EgressError unless ip_str is a publicly routable address."""
    try:
        ip = ipaddress.ip_address(ip_str.strip())
    except ValueError as exc:
        raise EgressError(f"not a valid IP address: {ip_str!r}") from exc
    reason = _blocked_reason(ip)
    if reason:
        raise EgressError(f"address {ip} refused by egress guard: {reason}")


def validate_host(host: str, *, resolver: Optional[Callable] = None) -> list:
    """Validate a hostname (or literal IP); returns the resolved addresses.

    Literal IPs are validated directly. Hostnames are resolved and EVERY
    resolved address must be public — a single internal answer (DNS
    rebinding-to-internal, docker-internal name resolving to 172.x, split-
    horizon DNS) refuses the whole host.
    """
    host = (host or "").strip().strip("[]")
    if not host:
        raise EgressError("empty host")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        validate_ip(host)
        return [host]

    resolve = resolver or _default_resolver
    try:
        addrs = list(resolve(host, None))
    except EgressError:
        raise
    except Exception as exc:  # gaierror etc.
        raise EgressError(f"cannot resolve host {host!r}: {exc}") from exc
    if not addrs:
        raise EgressError(f"host {host!r} resolved to no addresses")
    for addr in addrs:
        validate_ip(addr)
    return addrs


def validate_url(url: str, *, resolver: Optional[Callable] = None) -> str:
    """Validate a full URL: scheme + host (resolved, every IP public).

    Returns the url unchanged on success; raises EgressError otherwise.
    Note urlparse's ``hostname`` already strips userinfo, so the classic
    ``http://public.example@127.0.0.1/`` trick validates 127.0.0.1 and
    is refused.
    """
    if not isinstance(url, str) or not url:
        raise EgressError("empty url")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise EgressError(f"malformed url: {url!r}") from exc
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise EgressError(
            f"scheme {parsed.scheme!r} refused by egress guard "
            f"(allowed: {', '.join(_ALLOWED_SCHEMES)})")
    host = parsed.hostname
    if not host:
        raise EgressError(f"url has no host: {url!r}")
    validate_host(host, resolver=resolver)
    return url


def resolve_redirect(base_url: str, location: str, *,
                     resolver: Optional[Callable] = None) -> str:
    """Join a redirect Location against base_url and validate the result.

    Use inside a manual hop loop (``follow_redirects=False``) so EVERY
    hop is revalidated — this is the per-hop redirect revalidation the
    plan requires (rev 2 item 2). Raises EgressError on a bad scheme or
    an internal target.
    """
    if not location:
        raise EgressError("redirect with empty Location")
    try:
        target = urllib.parse.urljoin(base_url, location)
    except ValueError as exc:
        raise EgressError(f"cannot resolve redirect {location!r}: {exc}") from exc
    return validate_url(target, resolver=resolver)


def is_redirect_status(status_code: int) -> bool:
    """True for HTTP redirect statuses the hop loop should follow."""
    return status_code in _REDIRECT_STATUS