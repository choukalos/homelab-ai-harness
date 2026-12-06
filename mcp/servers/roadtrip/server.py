#!/usr/bin/env python3
"""MCP Road Trip Planner server — Phase 0 scaffold.

Plan: /home/chuck/homelab/mcp_roadtrip_todo.md. Requirements:
/home/chuck/homelab/mcp_roadtrip_requirements.md.

Phase 0 surface: `ping` (real) + the nine planner tools registered as
fail-closed UNAVAILABLE stubs (get_route, plan_trip_days, distance_matrix,
search_hotels, search_pois, place_details, render_map, apple_maps_links,
usage_report) so the LiteLLM wiring (`family-mcp-full`) can be smoke-tested
before the Google Maps key exists. Phases 1–3 replace stub bodies per the
plan; EV tools (plan_ev_route / search_chargers) are PARKED and intentionally
NOT registered (requirements §5 phase 4 skipped).

Per-user behavior: `user` param on preference-sensitive tools (never
hardcoded); per-key usage attribution via the caller's LiteLLM key alias
(forwarded Authorization header — wiring lands in Phase 1).

Transport: streamable HTTP at /mcp (stateless), filebridge idiom.
"""

from __future__ import annotations

import json
import logging
import os
import time

from mcp.server import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from config import CONFIG

logger = logging.getLogger("mcp_roadtrip")

mcp = FastMCP(
    "mcp_roadtrip",
    instructions=(
        "Family road-trip planner: multi-day drive routing honoring each "
        "user's daily mileage/hour limits (from memory), hotel + POI search "
        "near overnight stops, static map rendering and Apple Maps deep "
        "links. Paid Google Maps calls are budget-guarded (monthly cap per "
        "user; cache-first). EV charging tools are parked (no family EV yet)."
    ),
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["mcp_roadtrip:*", "127.0.0.1", "127.0.0.1:*",
                       "localhost", "localhost:*", "[::1]", "[::1]:*"],
        allowed_origins=["http://mcp_roadtrip:*", "http://127.0.0.1:*",
                         "http://localhost:*", "http://[::1]:*"],
    ),
)
mcp.settings.streamable_http_path = "/mcp"
mcp.settings.stateless_http = True
# Bind all interfaces inside the container (FastMCP default is 127.0.0.1 —
# unreachable from LiteLLM over ai-net). No published ports: ai-net only.
mcp.settings.host = os.environ.get("MCPS_HOST", "0.0.0.0")


def _unavailable(component: str) -> dict:
    return {
        "status": "UNAVAILABLE",
        "component": component,
        "detail": f"{component} backend not configured/implemented yet "
                  f"(phase in progress); missing env: "
                  f"{', '.join(CONFIG.missing()) or 'none'}",
    }


# ---------------------------------------------------------------------------
# Tools — Phase 0: ping real; planner tools are UNAVAILABLE stubs.
# ---------------------------------------------------------------------------


@mcp.tool()
def ping() -> dict:
    """Liveness probe: returns server identity + configured state. Always works."""
    return {
        "status": "ok",
        "server": "mcp_roadtrip",
        "missing_config": CONFIG.missing(),
        "mysql_ready": CONFIG.mysql_ready(),
        "google_ready": CONFIG.google_ready(),
        "monthly_cap_usd": CONFIG.monthly_cap_usd,
    }


@mcp.tool()
def get_route(origin: str, destination: str, waypoints: list | None = None,
              avoid_tolls: bool = False, user: str = "") -> dict:
    """Route between origin and destination (optional waypoints). Returns
    distance, duration, encoded polyline, per-leg summary. Cache-first."""
    return _unavailable("google-directions")


@mcp.tool()
def plan_trip_days(origin: str, destination: str, waypoints: list | None = None,
                   user: str = "") -> dict:
    """Split a trip into daily legs honoring the user's max_miles_per_day /
    max_driving_hours_per_day (from memory; prompt constraints win on
    conflict). Returns per-day legs + overnight-stop suggestions with dates
    for hotel search."""
    return _unavailable("google-directions")


@mcp.tool()
def distance_matrix(origins: list, destinations: list, user: str = "") -> dict:
    """Compare route/stop options via the Distance Matrix API."""
    return _unavailable("google-distance-matrix")


@mcp.tool()
def search_hotels(location: str = "", lat: float = 0.0, lng: float = 0.0,
                  check_in: str = "", check_out: str = "",
                  min_rating: float = 4.0, max_price_usd: float = 0.0,
                  user: str = "") -> dict:
    """Hotels near an overnight stop. min_rating defaults to 4.0 (the
    '3-star or better' proxy — configurable per user). Price LEVEL only;
    live pricing is out of scope."""
    return _unavailable("google-places")


@mcp.tool()
def search_pois(lat: float, lng: float, category: str = "attraction",
                radius_km: float = 10.0, user: str = "") -> dict:
    """Family-relevant points of interest near a point
    (attraction/restaurant/park/family)."""
    return _unavailable("google-places")


@mcp.tool()
def place_details(place_id: str) -> dict:
    """Hours, photos, top reviews for one place_id."""
    return _unavailable("google-places")


@mcp.tool()
def render_map(stops: list, polyline: str = "") -> dict:
    """Static map image (Google Static Maps) with numbered stops. Image
    delivery per the Phase-0 spike verdict (image block vs path+publish)."""
    return _unavailable("google-static-maps")


@mcp.tool()
def apple_maps_links(origin: str, destination: str, waypoints: list | None = None) -> dict:
    """Apple Maps deep links (maps://): full route + per-stop, for the phone
    to open turn-by-turn. No API needed — pure link generation (phase 3)."""
    return _unavailable("apple-maps-links")


@mcp.tool()
def usage_report(user: str = "") -> dict:
    """Month-to-date Google Maps spend per user (from the roadtrip_usage
    ledger) + headroom vs the monthly cap."""
    if not CONFIG.mysql_ready():
        return _unavailable("mysql-ledger")
    return _unavailable("mysql-ledger")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    missing = CONFIG.missing()
    if missing:
        logger.warning("starting with missing config: %s — planner tools "
                       "will return UNAVAILABLE", ", ".join(missing))
    logger.info("mcp-roadtrip starting: cap=$%.0f/mo user, tables=%s/%s",
                CONFIG.monthly_cap_usd, CONFIG.route_cache_table, CONFIG.usage_table)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()