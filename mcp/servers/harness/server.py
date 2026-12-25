#!/usr/bin/env python3
"""MCP harness tools — initially remote proposal CRUD.

This is deliberately a thin client over skill-runner. The caller's
Authorization header is forwarded as X-API-Key; there is no Chuck/service-key
fallback. Authorization is enforced by skill-runner, so family propose-only
callers cannot transition proposals even if they can see the tool schema.

The harness_ namespace leaves room for future harness tools beyond proposals.
Transport: SSE (0.0.0.0:8000, path /sse), reachable only on the internal ai-net.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Optional
from urllib.parse import quote, urlencode

import httpx
from mcp.server import FastMCP
from mcp.server.fastmcp import Context

SKILL_RUNNER_URL = os.environ.get(
    "SKILL_RUNNER_URL", "http://skill-runner:8091"
).rstrip("/")
MCPS_HOST = os.environ.get("MCPS_HOST", "0.0.0.0")
TIMEOUT_S = float(os.environ.get("HARNESS_TIMEOUT_S", "20"))

logger = logging.getLogger("mcp_harness")

mcp = FastMCP(
    name="mcp_harness",
    instructions=(
        "Harness tools for the authenticated caller. The initial proposal "
        "tools list/get/create/transition harness change proposals. Family "
        "keys are read/create only; Chuck/lifecycle and admin keys can also "
        "transition proposals. Transitions are human-driven and are never "
        "performed by automated reflection or dreamer loops."
    ),
    host=MCPS_HOST,
)


def _caller_key(ctx: Optional[Context]) -> Optional[str]:
    """Extract the forwarded caller key without logging or persisting it."""
    try:
        request = ctx.request_context.request
        auth = request.headers.get("authorization")
        if not auth:
            return None
        if auth.lower().startswith("bearer "):
            return auth[7:].strip() or None
        return auth.strip() or None
    except Exception:
        return None


def _headers(ctx: Optional[Context]) -> dict:
    key = _caller_key(ctx)
    if not key:
        raise RuntimeError(
            "mcp_harness requires the caller Authorization header; "
            "no service-key fallback is configured"
        )
    return {"Content-Type": "application/json", "X-API-Key": key}


def _error_detail(response: httpx.Response, key: str) -> str:
    """Return a useful runner detail without echoing the caller key/body."""
    try:
        payload = response.json()
        detail = payload.get("detail") if isinstance(payload, dict) else payload
    except (ValueError, json.JSONDecodeError):
        detail = "upstream request failed"
    if not isinstance(detail, str):
        detail = json.dumps(detail, default=str)
    return detail.replace(key, "[redacted]")


def _request(
    method: str,
    path: str,
    ctx: Optional[Context],
    *,
    payload: Optional[dict] = None,
    params: Optional[dict] = None,
) -> dict:
    key = _caller_key(ctx)
    if not key:
        # Use the same fail-closed path as _headers, without a fallback key.
        _headers(ctx)
    headers = _headers(ctx)
    url = f"{SKILL_RUNNER_URL}{path}"
    try:
        with httpx.Client(timeout=TIMEOUT_S) as client:
            response = client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=payload if payload is not None else None,
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"skill-runner {method} {path} is unavailable") from exc
    if response.status_code >= 400:
        detail = _error_detail(response, key)
        raise RuntimeError(
            f"skill-runner {method} {path} failed: {response.status_code} {detail}"
        )
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError(f"skill-runner {method} {path} returned invalid JSON") from exc


@mcp.tool(
    name="harness_proposals_list",
    description=(
        "List harness change proposals. Family keys can read; lifecycle/admin "
        "keys can read and transition. Optional status is open, accepted, "
        "dismissed, or applied; limit is 1-200 (default 50)."
    ),
)
def harness_proposals_list(
    status: Optional[str] = None,
    limit: int = 50,
    ctx: Context = None,
) -> dict:
    params = {"limit": max(1, min(int(limit), 200))}
    if status is not None:
        params["status"] = status
    return _request("GET", "/api/proposals", ctx, params=params)


@mcp.tool(
    name="harness_proposals_get",
    description="Get one harness change proposal by its canonical slug.",
)
def harness_proposals_get(slug: str, ctx: Context = None) -> dict:
    return _request("GET", f"/api/proposals/{quote(slug, safe='')}", ctx)


@mcp.tool(
    name="harness_proposals_create",
    description=(
        "Create an OPEN harness change proposal. Requires slug, title, What "
        "(what), Why (why), Risk + rollback (risk), Eval (eval), and a "
        "falsifiable Prediction. Evidence refs and repo-relative target files "
        "are optional lists. The caller cannot select a lifecycle status; "
        "repeated identical slugs are idempotent."
    ),
)
def harness_proposals_create(
    slug: str,
    title: str,
    what: str,
    why: str,
    risk: str,
    eval: str,
    prediction: str,
    evidence: Optional[list[str]] = None,
    target_files: Optional[list[str]] = None,
    tier: int = 2,
    ctx: Context = None,
) -> dict:
    payload = {
        "slug": slug,
        "title": title,
        "what": what,
        "why": why,
        "risk": risk,
        "eval": eval,
        "prediction": prediction,
        "evidence": evidence or [],
        "target_files": target_files or [],
        "tier": tier,
    }
    return _request("POST", "/api/proposals", ctx, payload=payload)


@mcp.tool(
    name="harness_proposals_transition",
    description=(
        "Transition a proposal lifecycle status. Allowed: open -> accepted or "
        "dismissed; accepted -> applied. Chuck/lifecycle and admin keys only; "
        "family propose-only callers receive 403. This is a human-driven "
        "operation, not an automated reflection/dreamer transition."
    ),
)
def harness_proposals_transition(
    slug: str, new_status: str, ctx: Context = None
) -> dict:
    return _request(
        "POST",
        f"/api/proposals/{quote(slug, safe='')}/{quote(new_status, safe='')}",
        ctx,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("Starting mcp_harness, skill-runner=%s", SKILL_RUNNER_URL)
    mcp.run(transport="sse")


if __name__ == "__main__":
    main()
