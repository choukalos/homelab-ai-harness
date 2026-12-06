"""roadtrip_route_cache read/write (homelab MySQL DB).

Keying (locked decision, requirements §6): sha256 over
(user_key_alias | origin | destination | waypoints | vehicle) — the raw
inputs never form the key, and the caller is the LiteLLM key ALIAS
(never the raw key). Write-through: every paid call stores its full
response + polyline; lookups happen BEFORE the paid call.

Schema: migrations/001_roadtrip_tables.sql (already applied — do not
re-apply). JSON columns may come back as str or bytes depending on
connector path, so cache_lookup normalizes both.
"""

from __future__ import annotations

import hashlib
import json
import logging

logger = logging.getLogger("mcp_roadtrip.cache")


def cache_key(user_key_alias: str, origin: str, destination: str,
              waypoints: list | None = None, vehicle: str | None = None) -> str:
    """Deterministic 64-hex-char cache key (sha256 of the pipe-joined inputs)."""
    wp = "|".join(waypoints or [])
    raw = f"{user_key_alias}|{origin}|{destination}|{wp}|{vehicle or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _as_dict(payload) -> dict:
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    if isinstance(payload, str):
        return json.loads(payload)
    return payload


def cache_lookup(conn, table: str, key: str) -> dict | None:
    """Return {"response": {...}, "polyline": str} on hit, else None."""
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            f"SELECT response, polyline FROM {table} WHERE cache_key = %s",
            (key,))
        row = cursor.fetchone()
    finally:
        cursor.close()
    if not row:
        return None
    return {"response": _as_dict(row["response"]),
            "polyline": row.get("polyline")}


def cache_store(conn, table: str, key: str, user_key_alias: str,
                origin: str, destination: str, waypoints: list | None,
                vehicle: str | None, response: dict,
                polyline: str | None = None) -> None:
    """Write-through: insert or refresh the cached response for `key`."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"""INSERT INTO {table}
                    (cache_key, user_key_alias, origin, destination,
                     waypoints, vehicle, response, polyline)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    response = VALUES(response),
                    polyline = VALUES(polyline),
                    accessed_at = CURRENT_TIMESTAMP""",
            (key, user_key_alias, (origin or "")[:255],
             (destination or "")[:255], json.dumps(waypoints or []),
             vehicle, json.dumps(response), polyline),
        )
        conn.commit()
    finally:
        cursor.close()