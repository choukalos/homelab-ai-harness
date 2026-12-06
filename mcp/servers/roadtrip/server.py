#!/usr/bin/env python3
"""MCP Road Trip Planner server — Phase 1: routing live.

Plan: /home/chuck/homelab/mcp_roadtrip_todo.md. Requirements:
/home/chuck/homelab/mcp_roadtrip_requirements.md.

Phase 1 surface (real): get_route, distance_matrix (Google Routes API v2
via httpx — no googlemaps SDK; the legacy Directions/Distance Matrix
APIs are denied on this project, and Routes v2 needs lat/lng, so
addresses are geocoded through Places API (New) first), usage_report
(MySQL ledger), ping. Behind them: cache.py (route cache write-through),
usage.py (spend ledger + budget guard 80% warn / 100% refuse), metrics.py
(Prometheus textfile writer). Remaining UNAVAILABLE stubs are Phase 2/3
tool families (hotels/POIs/details, render_map, apple_maps_links) and
plan_trip_days (memory integration — separate build step). EV tools
(plan_ev_route / search_chargers) are PARKED and intentionally NOT
registered (requirements §5 phase 4 skipped).

Paid-call order (locked): budget guard check → cache lookup → API call →
ledger row (cost + caller alias) → cache write-through. Cache hits:
ledger row with est_cost_usd 0, google_api "cache_hit". Budget exceeded
→ {"status": "BUDGET_EXCEEDED"}; cache reads + free tools (usage_report,
ping) still served. Caller identity: LiteLLM key ALIAS derived from the
forwarded Authorization header (mcp_sessions idiom), sha256-hashed —
the raw key is never stored; "unknown" when absent.

Transport: streamable HTTP at /mcp (stateless), bind 0.0.0.0 (ai-net).
"""

from __future__ import annotations

import hashlib
import logging
import os

from mcp.server import FastMCP
from mcp.server.fastmcp import Context
from mcp.server.transport_security import TransportSecuritySettings

import cache
import metrics
import usage
from config import CONFIG
from google import GoogleApiError
from google import directions as directions_client
from google import distance_matrix as matrix_client
from google import places as places_client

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


def _budget_exceeded(budget: dict) -> dict:
    return {
        "status": "BUDGET_EXCEEDED",
        "detail": "monthly Google Maps cap reached — paid calls refused; "
                  "cache hits and free tools (usage_report, ping) still "
                  "served",
        "budget": budget,
    }


def caller_alias_from_auth(auth: str) -> str:
    """Stable alias for a LiteLLM key: sha256 of the raw key, truncated.
    The raw key is NEVER stored or logged. Empty/missing → "unknown"."""
    auth = (auth or "").strip()
    if auth.lower().startswith("bearer "):
        auth = auth[7:].strip()
    if not auth:
        return "unknown"
    return "key-" + hashlib.sha256(auth.encode("utf-8")).hexdigest()[:12]


def _caller_alias(ctx: Context | None) -> str:
    """Caller LiteLLM key alias from the forwarded Authorization header
    (mcp_sessions idiom). Falls back to "unknown" outside an HTTP request."""
    try:
        request = ctx.request_context.request
        auth = request.headers.get("authorization") or ""
    except Exception:  # no request context / not an HTTP request
        auth = ""
    return caller_alias_from_auth(auth)


def _open_ledger():
    """MySQL ledger connection, or None when not configured/reachable
    (fail-closed: paid tools need the ledger)."""
    if not CONFIG.mysql_ready():
        return None
    try:
        return usage.get_connection(CONFIG)
    except Exception as exc:  # noqa: BLE001 - surface as UNAVAILABLE
        logger.error("ledger connection failed: %s", exc)
        return None


def _attach_budget(result: dict, budget: dict, user: str) -> dict:
    result["user"] = user
    result["budget"] = budget
    if budget.get("status") == "warning":
        result["warning"] = (
            f"Budget warning: ${budget['spend_usd']:.2f} of "
            f"${budget['cap_usd']:.0f}/mo cap used "
            f"({budget['pct_of_cap'] * 100:.1f}%) — paid calls will be "
            f"refused at 100%."
        )
    return result


# ---------------------------------------------------------------------------
# Tools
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


def _geocode_paid(conn, alias: str, tool: str, query: str) -> dict:
    """Resolve one address to lat/lng via Places (New) text search and
    log it as its own paid ledger row (each text search is billable)."""
    point = places_client.geocode_text(query, api_key=CONFIG.google_maps_api_key)
    usage.log_call(conn, CONFIG.usage_table, alias, tool,
                   "places_geocode", CONFIG.cost_places_text_usd)
    return point


@mcp.tool()
def get_route(origin: str, destination: str, waypoints: list | None = None,
              avoid_tolls: bool = False, user: str = "",
              ctx: Context = None) -> dict:
    """Route between origin and destination (optional waypoints). Returns
    distance, duration, encoded polyline, per-leg summary. Cache-first:
    repeats of the same route for the same caller cost $0."""
    if not CONFIG.google_ready():
        return _unavailable("google-directions")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        budget = usage.budget_status(conn, CONFIG.usage_table, alias)

        key = cache.cache_key(alias, origin, destination, waypoints, "")
        hit = cache.cache_lookup(conn, CONFIG.route_cache_table, key)
        if hit:
            # cache read is free — served even when the budget is exceeded
            usage.log_call(conn, CONFIG.usage_table, alias, "get_route",
                           "cache_hit", 0.0, cache_hit=True)
            result = {"status": "ok", "source": "cache"}
            result.update(hit["response"])
            if hit.get("polyline"):
                result["overview_polyline"] = hit["polyline"]
            _attach_budget(result, budget, user)
            metrics.write_prom(conn)
            return result
        if budget["status"] == "exceeded":
            return _budget_exceeded(budget)

        # paid path: geocode addresses (Places New) → Routes API v2
        origin_pt = _geocode_paid(conn, alias, "get_route", origin)
        dest_pt = _geocode_paid(conn, alias, "get_route", destination)
        wp_pts = [_geocode_paid(conn, alias, "get_route", wp)
                  for wp in (waypoints or [])]
        route = directions_client.get_route(
            origin_pt, dest_pt, intermediates=wp_pts,
            avoid_tolls=avoid_tolls, api_key=CONFIG.google_maps_api_key)
        usage.log_call(conn, CONFIG.usage_table, alias, "get_route",
                       "routes", CONFIG.cost_directions_usd)
        cache.cache_store(conn, CONFIG.route_cache_table, key, alias,
                          origin, destination, waypoints, "", route,
                          route.get("overview_polyline"))
        result = {"status": "ok", "source": "google"}
        result.update(route)
        _attach_budget(result, budget, user)
        metrics.write_prom(conn)
        return result
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("get_route failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


@mcp.tool()
def plan_trip_days(origin: str, destination: str, waypoints: list | None = None,
                   user: str = "") -> dict:
    """Split a trip into daily legs honoring the user's max_miles_per_day /
    max_driving_hours_per_day (from memory; prompt constraints win on
    conflict). Returns per-day legs + overnight-stop suggestions with dates
    for hotel search."""
    return _unavailable("google-directions")


@mcp.tool()
def distance_matrix(origins: list, destinations: list, user: str = "",
                    ctx: Context = None) -> dict:
    """Compare route/stop options via the Distance Matrix API. Cache-first,
    budget-guarded like get_route."""
    if not CONFIG.google_ready():
        return _unavailable("google-distance-matrix")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        budget = usage.budget_status(conn, CONFIG.usage_table, alias)
        if budget["status"] == "exceeded":
            return _budget_exceeded(budget)

        key = cache.cache_key(alias, " | ".join(origins),
                              " | ".join(destinations), None, "")
        hit = cache.cache_lookup(conn, CONFIG.route_cache_table, key)
        if hit:
            # cache read is free — served even when the budget is exceeded
            usage.log_call(conn, CONFIG.usage_table, alias, "distance_matrix",
                           "cache_hit", 0.0, cache_hit=True)
            result = {"status": "ok", "source": "cache"}
            result.update(hit["response"])
            _attach_budget(result, budget, user)
            metrics.write_prom(conn)
            return result
        if budget["status"] == "exceeded":
            return _budget_exceeded(budget)

        # paid path: geocode every origin/destination (Places New) → matrix
        origin_pts = [{"latitude": p["latitude"], "longitude": p["longitude"]}
                      for p in (_geocode_paid(conn, alias, "distance_matrix", o)
                                for o in origins)]
        dest_pts = [{"latitude": p["latitude"], "longitude": p["longitude"]}
                    for p in (_geocode_paid(conn, alias, "distance_matrix", d)
                              for d in destinations)]
        matrix = matrix_client.get_distance_matrix(
            origin_pts, dest_pts, api_key=CONFIG.google_maps_api_key)
        usage.log_call(conn, CONFIG.usage_table, alias, "distance_matrix",
                       "distance_matrix", CONFIG.cost_distance_matrix_usd)
        cache.cache_store(conn, CONFIG.route_cache_table, key, alias,
                          " | ".join(origins), " | ".join(destinations),
                          None, "", matrix)
        result = {"status": "ok", "source": "google"}
        result.update(matrix)
        _attach_budget(result, budget, user)
        metrics.write_prom(conn)
        return result
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("distance_matrix failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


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
def usage_report(user: str = "", ctx: Context = None) -> dict:
    """Month-to-date Google Maps spend per user/caller (from the
    roadtrip_usage ledger) + headroom vs the monthly cap. Free tool —
    served even when the budget guard has refused paid calls."""
    if not CONFIG.mysql_ready():
        return _unavailable("mysql-ledger")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        report = usage.usage_report(conn, CONFIG.usage_table,
                                    user_key_alias=alias,
                                    cap_usd=CONFIG.monthly_cap_usd)
        report["user"] = user
        metrics.write_prom(conn)
        return report
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("usage_report failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    missing = CONFIG.missing()
    if missing:
        logger.warning("starting with missing config: %s — planner tools "
                       "will return UNAVAILABLE", ", ".join(missing))
    logger.info("mcp-roadtrip starting: cap=$%.0f/mo user, tables=%s/%s, "
                "metrics_dirs=%s,%s", CONFIG.monthly_cap_usd,
                CONFIG.route_cache_table, CONFIG.usage_table,
                CONFIG.metrics_dir, CONFIG.security_metrics_dir)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()