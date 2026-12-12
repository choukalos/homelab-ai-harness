#!/usr/bin/env python3
"""MCP Memory Server — per-user long-term memory retrieval (Phase 11).

Thin client over skill-runner's SCOPED memory endpoints:

  - memory_search(query, top_k?)   Semantic search over the caller's own
                                    private + household memories.
  - memory_list(limit?)            List the caller's stored memories.
  - memory_remember(text, importance?, household?)  Store a durable fact
                                    for the caller (Phase 12 write path).
  - memory_get_profile(section?)   The caller's auto-learned profile
                                    (memory_todo M3, pulled forward from
                                    M4 per Q13): evidence-backed bullets
                                    with provenance + one-command revert.

Backend: skill-runner (FastAPI, :8091) — ``POST /api/memory/search``,
``POST /api/memory/list``, ``POST /api/memory/remember`` and
``POST /api/memory/profile``. All are
user-key authenticated: the caller's LiteLLM key is resolved by
skill-runner's IdentityResolver to a user_id, and reads/writes are scoped
TO THAT user (+ household). This MCP server therefore can never return or
write another user's memories — cross-user isolation is enforced
server-side, not here.

Identity threading: the caller's LiteLLM key (forwarded via the Authorization
header when the call routes through LiteLLM) is passed to skill-runner as
X-API-Key. When absent (e.g. pi connecting directly), the configured
MEMORY_USER_KEY is used — a SINGLE key that must be in skill-runner's
SKILL_RUNNER_API_KEY allow-list (exact-match semantics).

Transport: SSE (HTTP, default 0.0.0.0:8000, path /sse)
"""

import os
import logging
from typing import Optional

import httpx
from mcp.server import FastMCP
from mcp.server.fastmcp import Context

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SKILL_RUNNER_URL: str = os.environ.get(
    "SKILL_RUNNER_URL", "http://skill-runner:8091"
).rstrip("/")
# Fallback identity key (SINGLE value — skill-runner exact-matches against its
# comma-split allow-list). Set to the user this deployment serves (e.g.
# Chuck's LiteLLM key for the pi-on-Mac deployment).
MEMORY_USER_KEY: str = os.environ.get("MEMORY_USER_KEY", "")
MCPS_HOST: str = os.environ.get("MCPS_HOST", "0.0.0.0")
TIMEOUT_S: float = float(os.environ.get("MEMORY_TIMEOUT_S", "15"))
# memory_remember runs LLM fact-extraction server-side (30s writeback
# budget) — give the HTTP call a generous margin.
REMEMBER_TIMEOUT_S: float = float(os.environ.get("MEMORY_REMEMBER_TIMEOUT_S", "90"))

logger = logging.getLogger("mcp_memory")

# ---------------------------------------------------------------------------
# Identity threading (same pattern as mcp_skills)
# ---------------------------------------------------------------------------


def _caller_key(ctx: Optional[Context]) -> Optional[str]:
    """Extract the caller's API key from the forwarded Authorization header."""
    try:
        request = ctx.request_context.request
        auth = request.headers.get("authorization")
        if not auth:
            return None
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return auth.strip()
    except Exception:  # no request context / not an HTTP request
        return None


def _headers(ctx: Optional[Context]) -> dict:
    """X-API-Key = caller's key (forwarded) or the configured user key."""
    key = _caller_key(ctx) or (MEMORY_USER_KEY or None)
    h = {"Content-Type": "application/json"}
    if key:
        h["X-API-Key"] = key
    return h


def _post(path: str, payload: dict, ctx: Optional[Context], timeout_s: float = None) -> dict:
    with httpx.Client(timeout=timeout_s or TIMEOUT_S) as client:
        r = client.post(f"{SKILL_RUNNER_URL}{path}", json=payload, headers=_headers(ctx))
    if r.status_code >= 400:
        raise RuntimeError(f"skill-runner {path} failed: {r.status_code} {r.text}")
    return r.json()


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="mcp_memory",
    instructions=(
        "Long-term memory for the authenticated user (Mem0 via skill-runner). "
        "memory_search(query) semantically searches the user's own stored "
        "memories (private + household); memory_list() lists stored memories; "
        "memory_remember(text) stores a durable fact for the user; "
        "memory_get_profile(section?) returns the user's auto-learned "
        "profile (identity/communication/decision_style/interests/goals) "
        "with per-bullet evidence + revert instructions. "
        "Use memory_search to answer 'what do you know about me / what have I "
        "been doing recently' — combine with kb_search (mcp_knowledge) for the "
        "family knowledge base. Use memory_remember when the user shares "
        "durable personal information (health/medical, projects, preferences, "
        "family matters, key dates) or explicitly says 'remember this'. "
        "Results and writes are strictly per-user: you will never see or "
        "write another user's memories."
    ),
    host=MCPS_HOST,
)


@mcp.tool(
    name="memory_search",
    description=(
        "Semantic search over the authenticated user's long-term memories "
        "(private + household). Returns hits with id, text, score, source. "
        "Response also carries degraded/retry: if degraded=true the backend "
        "retrieval partially failed (e.g. cold-start timeout right after a "
        "restart) and results may be empty — if retry=true, call "
        "memory_search again ONCE before concluding there are no memories."
    ),
)
def memory_search(
    query: str,
    top_k: Optional[int] = None,
    ctx: Context = None,
) -> dict:
    """Search the user's stored memories.

    Args:
        query: Natural-language query (e.g. "what do you know about my car?").
        top_k: Max hits to return (1-20; default: server config, usually 6).

    Returns:
        {user_id, count, memories: [{id, text, score, source, metadata}],
         degraded, degraded_reason, retry}. degraded=true means the search
        backend partially failed (transient) — retry once when retry=true.
    """
    payload: dict = {"query": query}
    if top_k is not None:
        payload["top_k"] = max(1, min(int(top_k), 20))
    return _post("/api/memory/search", payload, ctx)


@mcp.tool(
    name="memory_list",
    description=(
        "List the authenticated user's stored long-term memories (no query "
        "needed). Useful for 'what do you know about me?'"
    ),
)
def memory_list(
    limit: int = 20,
    ctx: Context = None,
) -> dict:
    """List the user's stored memories.

    Args:
        limit: Max memories to return (1-100; default 20).

    Returns:
        {user_id, count, memories: [{id, text, score, source, metadata}]}.
    """
    return _post("/api/memory/list", {"limit": max(1, min(int(limit), 100))}, ctx)


@mcp.tool(
    name="memory_remember",
    description=(
        "Store a durable fact in the authenticated user's long-term memory. "
        "Call this when the user shares personal information worth keeping "
        "across sessions and machines (health/medical, projects, preferences, "
        "family matters, key dates) or explicitly says 'remember this'. "
        "household=true stores a family-shared fact (visible to all family "
        "users, e.g. a parent's medical status a child should know about). "
        "importance='high' for critical facts (medical conditions, allergies, "
        "key dates). The fact is LLM-extracted and stored under the caller's "
        "own identity — never another user's."
    ),
)
def memory_remember(
    text: str,
    importance: str = "normal",
    household: bool = False,
    ctx: Context = None,
) -> dict:
    """Store a durable fact for the authenticated user.

    Args:
        text: The fact or conversation content to remember (the memory LLM
            extracts the durable facts from it).
        importance: "normal" or "high" (high for medical/critical facts).
        household: True for family-shared facts (visible to all family users).

    Returns:
        {user_id, scope, stored, memory_ids} — stored=0 means the extractor
        found nothing durable in the text (not an error).
    """
    return _post(
        "/api/memory/remember",
        {
            "text": text,
            "importance": importance if importance in ("normal", "high") else "normal",
            "household": bool(household),
        },
        ctx,
        timeout_s=REMEMBER_TIMEOUT_S,
    )


@mcp.tool(
    name="memory_get_profile",
    description=(
        "Fetch the authenticated user's auto-learned profile: evidence-"
        "backed bullets grouped by section (identity, communication, "
        "decision_style, interests, goals, general) with origin (stated/"
        "inferred), scope, source-memory evidence refs, and the recent "
        "change log. Use at session start (with the session-memory skill) "
        "to ground responses in known preferences, and whenever the user "
        "asks 'what do you know about me / what have you learned about "
        "me'. Each bullet shows its field key so the user can revert a "
        "wrong inference with one command. "
        "section filters to one section (e.g. 'communication')."
    ),
)
def memory_get_profile(
    section: Optional[str] = None,
    ctx: Context = None,
) -> dict:
    """Return the caller's profile document.

    Args:
        section: Optional section filter (identity, communication,
            decision_style, interests, goals, general). Omit for all.

    Returns:
        {user_id, available, consent, updated_at, bullet_count,
         sections: {section: {field: bullet}}, history, history_total,
         markdown}. available=false (with a consent reason) means the
        profile could not be read for this caller — say so, never
        fabricate profile facts.
    """
    out = _post("/api/memory/profile", {}, ctx)
    if not out.get("available"):
        return out
    if section:
        want = str(section).strip().lower()
        sections = out.get("sections") or {}
        if want in sections:
            out["sections"] = {want: sections[want]}
            out["section_filter"] = want
        else:
            out["sections"] = {}
            out["section_filter"] = want
            out["note"] = f"no such section (known: {', '.join(sorted(sections))})"
    return out


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Run the MCP memory server over SSE transport (0.0.0.0:8000, path /sse)."""
    logging.basicConfig(level=logging.INFO)
    logger.info(
        "Starting mcp_memory, skill-runner=%s, fallback_key=%s",
        SKILL_RUNNER_URL,
        "configured" if MEMORY_USER_KEY else "MISSING (direct calls will 403)",
    )
    #mcp.run(transport="sse")  # defaults to 0.0.0.0:8000
    mcp.run(transport="sse")

if __name__ == "__main__":
    main()
