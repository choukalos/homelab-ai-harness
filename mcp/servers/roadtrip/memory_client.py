"""mcp_memory client — reads `roadtrip/preferences` for plan_trip_days.

Live finding 2026-12-06: mcp_memory serves the MCP **SSE** transport at
`http://mcp_memory:8000/sse` (POST /mcp is 404), so this client speaks MCP
over SSE with the official `mcp` SDK client (already a dependency) instead
of a bare httpx JSON-RPC call. The caller's Authorization header (when
present) is forwarded so skill-runner scopes the memory read to the actual
caller; without it mcp_memory falls back to its configured user key.

Contract (requirements §2): prefs live in mcp_memory under the
`roadtrip/preferences` namespace, e.g.
{"max_miles_per_day": 600, "max_driving_hours_per_day": 10, ...}.
Mem0 stores natural-language memories, so parsing accepts both raw/embedded
JSON and plain-text key: value forms.

Degradation (todo doc §5 negative test): ANY failure (connection, timeout,
no hits, unparseable) → sane defaults + a note in the caller's output.
Never crash, never block planning.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import os
import re

logger = logging.getLogger("mcp_roadtrip.memory")

MEMORY_URL: str = os.environ.get("ROADTRIP_MEMORY_URL",
                                 "http://mcp_memory:8000/sse")
PREFS_NAMESPACE: str = "roadtrip/preferences"
DEFAULT_TIMEOUT_S: float = float(os.environ.get("ROADTRIP_MEMORY_TIMEOUT_S", "12"))

# Sane defaults when memory is unreachable/empty (todo doc §5).
DEFAULT_PREFS: dict = {
    "max_miles_per_day": 500,
    "max_driving_hours_per_day": 8,
}

PREFS_KEYS = ("max_miles_per_day", "max_driving_hours_per_day",
              "hotel_min_stars", "hotel_max_nightly_usd", "vehicle")


class MemoryUnavailable(RuntimeError):
    """mcp_memory could not be reached / returned nothing usable."""


# ---------------------------------------------------------------------------
# MCP-over-SSE seam (monkeypatched in unit tests)
# ---------------------------------------------------------------------------


def _mcp_call(tool: str, args: dict, auth: str | None = None,
              timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """One MCP tools/call against mcp_memory over SSE. Returns the parsed
    result dict (structuredContent preferred, text-JSON fallback)."""
    async def run() -> dict:
        from mcp import ClientSession
        from mcp.client.sse import sse_client
        headers = {"Authorization": auth} if auth else None
        async with sse_client(MEMORY_URL, headers=headers, timeout=timeout_s,
                              sse_read_timeout=timeout_s + 30) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool, args)
                if getattr(result, "structuredContent", None):
                    return result.structuredContent
                for block in getattr(result, "content", []):
                    text = getattr(block, "text", None)
                    if text:
                        try:
                            return json.loads(text)
                        except ValueError:
                            continue
                return {}

    try:
        # FastMCP may invoke sync tools from a thread that still has a
        # running event loop — asyncio.run() would fail there, so run on
        # a dedicated worker thread with its own loop.
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, run()).result()
    except MemoryUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 — degrade, never crash
        raise MemoryUnavailable(str(exc)) from exc


# ---------------------------------------------------------------------------
# Preference parsing (JSON or plain text memories)
# ---------------------------------------------------------------------------

_NUM_PATTERNS = {
    "max_miles_per_day": [
        r"max[_\s]?miles[_\s]?per[_\s]?day\D{0,12}?(\d+)",
        r"(\d+)\s*miles?\s*(?:per|a|/)\s*day",
    ],
    "max_driving_hours_per_day": [
        r"max[_\s]?(?:driving[_\s]?)?hours[_\s]?per[_\s]?day\D{0,12}?(\d+)",
        r"(\d+)\s*(?:driving\s+)?hours?\s*(?:per|a|/)\s*day",
    ],
    "hotel_min_stars": [
        r"hotel[_\s]?min(?:imum)?[_\s]?(?:stars?|rating)\D{0,12}?(\d+(?:\.\d+)?)",
    ],
}


def _json_chunks(text: str) -> list[dict]:
    """Best-effort JSON object extraction from a memory text."""
    out = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            out.append(parsed)
    except ValueError:
        pass
    for match in re.finditer(r"\{[^{}]*\}", text):
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                out.append(parsed)
        except ValueError:
            continue
    return out


def parse_prefs(memories: list) -> dict:
    """Extract known preference keys from memory texts (JSON first, then
    numeric regex fallback). Returns {} when nothing is recognizable."""
    prefs: dict = {}
    texts = []
    for mem in memories:
        if isinstance(mem, dict):
            texts.append(str(mem.get("text", "")))
        else:
            texts.append(str(mem))
    for text in texts:
        for chunk in _json_chunks(text):
            for key in PREFS_KEYS:
                if key in chunk and chunk[key] is not None:
                    prefs[key] = chunk[key]
        lowered = text.lower()
        for key, patterns in _NUM_PATTERNS.items():
            if key in prefs:
                continue
            for pattern in patterns:
                match = re.search(pattern, lowered)
                if match:
                    value = match.group(1)
                    prefs[key] = float(value) if "." in value else int(value)
                    break
    return prefs


def _memories_from(result: dict) -> list:
    memories = result.get("memories") or []
    out = []
    for mem in memories:
        if isinstance(mem, dict):
            out.append(mem.get("text", ""))
        else:
            out.append(str(mem))
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def load_prefs(user: str = "", auth: str | None = None,
               timeout_s: float = DEFAULT_TIMEOUT_S,
               seam=_mcp_call) -> dict:
    """Read the user's roadtrip preferences from mcp_memory.

    Returns {"source": "memory"|"defaults", "prefs": {...},
             "note": str|None}. On ANY failure: defaults + note — planning
    must degrade, never crash (todo doc §5).
    """
    query = (f"{PREFS_NAMESPACE} road trip driving preferences"
             + (f" for {user}" if user else ""))
    try:
        result = seam("memory_search",
                      {"query": query, "top_k": 8}, auth=auth,
                      timeout_s=timeout_s)
    except MemoryUnavailable as exc:
        logger.warning("mcp_memory unreachable (%s) — using default prefs", exc)
        return {"source": "defaults", "prefs": dict(DEFAULT_PREFS),
                "note": f"mcp_memory unavailable ({exc}); using default "
                        f"drive limits ({DEFAULT_PREFS['max_miles_per_day']} "
                        f"mi / {DEFAULT_PREFS['max_driving_hours_per_day']} h "
                        f"per day)"}
    memories = _memories_from(result) if isinstance(result, dict) else []
    prefs = parse_prefs(memories)
    if not prefs:
        return {"source": "defaults", "prefs": dict(DEFAULT_PREFS),
                "note": "no roadtrip preferences found in mcp_memory; using "
                        "default drive limits"}
    merged = {**DEFAULT_PREFS, **prefs}
    return {"source": "memory", "prefs": merged, "note": None}