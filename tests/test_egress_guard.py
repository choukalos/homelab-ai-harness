#!/usr/bin/env python3
"""Unit tests for the shared egress guard (mcp/egress_guard.py).

Guest-access plan (2026-12-10-guest-access.md) rev 2 item 2: the guard
must refuse loopback / RFC1918 / link-local (incl. 169.254.169.254 and
IPv6 equivalents), DNS answers that point internal, and redirect hops
that land internal — while allowing genuine public URLs.

Run: python3 -m pytest tests/test_egress_guard.py -v
Or:  python3 tests/test_egress_guard.py
"""

import importlib.util
import os
import sys
import unittest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GUARD_PATH = os.path.join(_REPO, "mcp", "egress_guard.py")

_spec = importlib.util.spec_from_file_location("egress_guard", _GUARD_PATH)
egress_guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(egress_guard)

EgressError = egress_guard.EgressError


def resolver_for(mapping):
    """Build an injectable resolver: hostname -> [ip, ...] from a dict."""
    def resolve(host, port):
        if host not in mapping:
            raise OSError(f"nodename nor servname provided, or not known: {host}")
        return list(mapping[host])
    return resolve


class TestBlockedLiteralIPs(unittest.TestCase):
    """Literal IPs (URL hosts and validate_ip) that must be refused."""

    BLOCKED = [
        # IPv4 loopback + RFC1918
        "127.0.0.1", "127.1.2.3", "10.0.0.5", "10.255.255.255",
        "172.16.0.1", "172.31.255.255",          # docker-internal range
        "192.168.1.1", "192.168.4.54",           # the homelab proxy itself
        # Link-local incl. cloud metadata + 0.0.0.0
        "169.254.169.254", "169.254.1.1", "0.0.0.0",
        # Multicast / reserved / broadcast
        "224.0.0.1", "240.0.0.1", "255.255.255.255",
        # IPv6 loopback / link-local / unique-local / unspecified
        "::1", "fe80::1", "fc00::1", "fd12:3456::1", "::",
        # IPv4-mapped IPv6 (must be unwrapped and checked as v4)
        "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254",
    ]

    def test_validate_ip_blocks(self):
        for ip in self.BLOCKED:
            with self.subTest(ip=ip):
                with self.assertRaises(EgressError):
                    egress_guard.validate_ip(ip)

    def test_url_hosts_blocks(self):
        urls = [
            "http://127.0.0.1:4000/v1/models",
            "http://192.168.4.54:4000/some/path",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/admin",
            "http://[fe80::1]/",
            "http://[fd00::1]/",
            "https://10.0.0.1/",
            # classic userinfo trick: real host is 127.0.0.1
            "http://public.example.com@127.0.0.1/x",
        ]
        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(EgressError):
                    egress_guard.validate_url(url)

    def test_decimal_ip_encoding_blocked(self):
        # http://2130706433/ is glibc-resolvable as 127.0.0.1 — the
        # resolved answer must be blocked even though the literal form
        # is not an ipaddress literal.
        resolver = resolver_for({"2130706433": ["127.0.0.1"]})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("http://2130706433/", resolver=resolver)


class TestAllowedIPs(unittest.TestCase):
    ALLOWED = [
        "8.8.8.8", "1.1.1.1", "93.184.216.34",
        "2606:2800:220:1:248:1893:25c8:1946",
    ]

    def test_validate_ip_allows(self):
        for ip in self.ALLOWED:
            with self.subTest(ip=ip):
                egress_guard.validate_ip(ip)  # must not raise

    def test_url_hosts_allows(self):
        for url in ("https://93.184.216.34/",):
            with self.subTest(url=url):
                egress_guard.validate_url(url)  # must not raise

    def test_url_hostname_allows(self):
        resolver = resolver_for({"www.youtube.com": ["142.250.0.1"]})
        egress_guard.validate_url("https://www.youtube.com/watch?v=abc12345",
                                  resolver=resolver)


class TestSchemesAndMalformed(unittest.TestCase):
    def test_non_http_schemes_blocked(self):
        for url in ("ftp://example.com/file", "file:///etc/passwd",
                    "gopher://example.com/", "data:image/png;base64,AAA",
                    "example.com/no-scheme", ""):
            with self.subTest(url=url):
                with self.assertRaises(EgressError):
                    egress_guard.validate_url(url)

    def test_no_host_blocked(self):
        with self.assertRaises(EgressError):
            egress_guard.validate_url("http:///path-only")

    def test_malformed_ip_blocked(self):
        with self.assertRaises(EgressError):
            egress_guard.validate_ip("999.999.999.999")


class TestDNSResolution(unittest.TestCase):
    """Hostname resolution: every resolved IP must be public."""

    def test_dns_to_internal_blocked(self):
        resolver = resolver_for({"internal.corp.example": ["10.1.2.3"]})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("https://internal.corp.example/x",
                                      resolver=resolver)

    def test_dns_any_internal_answer_blocks(self):
        # One public + one internal answer (rebinding / split-horizon):
        # ANY internal answer must refuse the whole host.
        resolver = resolver_for(
            {"mixed.example": ["93.184.216.34", "192.168.1.5"]})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("https://mixed.example/",
                                      resolver=resolver)

    def test_dns_to_metadata_blocked(self):
        resolver = resolver_for({"metadata.example": ["169.254.169.254"]})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("http://metadata.example/",
                                      resolver=resolver)

    def test_dns_public_allowed(self):
        resolver = resolver_for({"example.com": ["93.184.216.34"]})
        egress_guard.validate_url("https://example.com/", resolver=resolver)

    def test_unresolvable_host_blocked(self):
        resolver = resolver_for({})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("https://does-not-exist.invalid/",
                                      resolver=resolver)

    def test_ipv6_dns_internal_blocked(self):
        resolver = resolver_for({"v6internal.example": ["fd00::5"]})
        with self.assertRaises(EgressError):
            egress_guard.validate_url("https://v6internal.example/",
                                      resolver=resolver)


_REDIRECT_RESOLVER = resolver_for({
    "public.example": ["93.184.216.34"],
    "other-public.example": ["1.1.1.1"],
    "evil.example": ["169.254.169.254"],
    "internal.example": ["192.168.4.54"],
})


class TestRedirectChain(unittest.TestCase):
    """Per-hop redirect revalidation (manual hop loop helper)."""

    def setUp(self):
        self.RESOLVER = _REDIRECT_RESOLVER

    def test_relative_hop_joined_and_validated(self):
        hop = egress_guard.resolve_redirect(
            "https://public.example/a", "/b/c", resolver=self.RESOLVER)
        self.assertEqual(hop, "https://public.example/b/c")

    def test_public_to_public_chain_ok(self):
        hop1 = egress_guard.resolve_redirect(
            "https://public.example/", "https://other-public.example/x",
            resolver=self.RESOLVER)
        hop2 = egress_guard.resolve_redirect(
            hop1, "/final", resolver=self.RESOLVER)
        self.assertEqual(hop2, "https://other-public.example/final")

    def test_redirect_to_metadata_blocked(self):
        with self.assertRaises(EgressError):
            egress_guard.resolve_redirect(
                "https://public.example/", "http://evil.example/meta",
                resolver=self.RESOLVER)

    def test_redirect_to_rfc1918_blocked(self):
        with self.assertRaises(EgressError):
            egress_guard.resolve_redirect(
                "https://public.example/", "http://internal.example:4000/",
                resolver=self.RESOLVER)

    def test_chain_dies_on_internal_hop(self):
        # public -> public -> internal: hop 3 must raise, so a 3-hop
        # chain that lands internal is caught before any fetch of it.
        hop1 = egress_guard.resolve_redirect(
            "https://public.example/", "https://other-public.example/y",
            resolver=self.RESOLVER)
        self.assertEqual(hop1, "https://other-public.example/y")
        with self.assertRaises(EgressError):
            egress_guard.resolve_redirect(
                hop1, "http://internal.example/admin",
                resolver=self.RESOLVER)

    def test_redirect_status_helper(self):
        for code in (301, 302, 303, 307, 308):
            self.assertTrue(egress_guard.is_redirect_status(code))
        for code in (200, 204, 404, 500):
            self.assertFalse(egress_guard.is_redirect_status(code))

    def test_max_redirects_constant(self):
        self.assertEqual(egress_guard.MAX_REDIRECTS, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)