#!/usr/bin/env python3
"""Standalone MCP harness client tests with mocked HTTP transport.

Run in the harness image:
  python3 test_server.py
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import server  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []
CALLER_KEY = "caller-test-key"


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS: {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  FAIL: {name}" + (f" — {detail}" if detail else ""))


class FakeContext:
    def __init__(self, authorization="Bearer caller-test-key"):
        headers = {"authorization": authorization} if authorization else {}
        self.request_context = SimpleNamespace(
            request=SimpleNamespace(headers=headers)
        )


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload if payload is not None else {"ok": True}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.response


def call_with(response, function, *args, ctx=None, **kwargs):
    client = FakeClient(response)
    with mock.patch.object(server.httpx, "Client", lambda timeout: client):
        result = function(*args, ctx=ctx or FakeContext(), **kwargs)
    return result, client.calls


def main():
    print("== identity ==")
    check("Bearer identity extracted",
          server._caller_key(FakeContext()) == CALLER_KEY)
    try:
        server._headers(FakeContext(authorization=None))
        check("missing caller identity fails closed", False)
    except RuntimeError as exc:
        check("missing caller identity fails closed",
              "no service-key fallback" in str(exc))

    print("== routes + payloads ==")
    result, calls = call_with(
        FakeResponse(payload={"count": 0, "proposals": []}),
        server.harness_proposals_list,
        status="open",
        limit=500,
    )
    method, url, kwargs = calls[0]
    check("list uses GET runner route", method == "GET" and url.endswith("/api/proposals"))
    check("list clamps limit and forwards status",
          kwargs["params"] == {"limit": 200, "status": "open"})
    check("caller key forwarded as X-API-Key",
          kwargs["headers"]["X-API-Key"] == CALLER_KEY)
    check("list returns runner JSON", result["count"] == 0)

    _, calls = call_with(FakeResponse(), server.harness_proposals_get, "tier2/a b")
    check("get quotes slug", calls[0][1].endswith("/api/proposals/tier2%2Fa%20b"))

    create_args = {
        "slug": "tier2-mcp-test",
        "title": "MCP create",
        "what": "Create through MCP",
        "why": "Regression coverage",
        "risk": "Dismiss the proposal",
        "eval": "Endpoint checks",
        "prediction": "The record starts open",
    }
    _, calls = call_with(FakeResponse(payload={"created": True}), server.harness_proposals_create,
                         **create_args)
    method, url, kwargs = calls[0]
    check("create uses POST /api/proposals", method == "POST" and url.endswith("/api/proposals"))
    check("create maps eval field", kwargs["json"]["eval"] == "Endpoint checks")
    check("create does not accept status", "status" not in kwargs["json"])

    _, calls = call_with(FakeResponse(), server.harness_proposals_transition,
                         "tier2-mcp-test", "accepted")
    check("transition uses lifecycle route",
          calls[0][1].endswith("/api/proposals/tier2-mcp-test/accepted"))

    print("== errors ==")
    try:
        call_with(
            FakeResponse(403, {"detail": "Proposal lifecycle requires the Chuck/lifecycle role"}),
            server.harness_proposals_transition,
            "tier2-mcp-test",
            "accepted",
        )
        check("runner 403 propagated", False)
    except RuntimeError as exc:
        check("runner 403 propagated", "403" in str(exc) and "lifecycle" in str(exc))
        check("error does not contain caller key", CALLER_KEY not in str(exc))

    try:
        call_with(
            FakeResponse(400, {"detail": f"bad key {CALLER_KEY}"}),
            server.harness_proposals_list,
        )
        check("runner error surfaced", False)
    except RuntimeError as exc:
        check("error detail redacts caller key", CALLER_KEY not in str(exc)
              and "[redacted]" in str(exc))

    try:
        server.harness_proposals_list(ctx=FakeContext(authorization=None))
        check("MCP missing identity never calls runner", False)
    except RuntimeError:
        check("MCP missing identity never calls runner", True)

    print(f"\n{PASS} passed, {FAIL} failed")
    if FAILURES:
        print("Failures: " + ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
