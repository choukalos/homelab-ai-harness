#!/usr/bin/env python3
"""MCP Road Trip Planner server — Phases 1–4 shipped.

Docs: /home/chuck/homelab/mcp/servers/roadtrip/README.md (usage, env,
cost model, budget guard, metrics, decision log, future work). The
original requirements doc was retired 2026-12-10 (content salvaged into
the README).

Phase 1 (real): get_route, distance_matrix (Google Routes API v2
via httpx — no googlemaps SDK; the legacy Directions/Distance Matrix
APIs are denied on this project, and Routes v2 needs lat/lng, so
addresses are geocoded through Places API (New) first), usage_report
(MySQL ledger), ping. Phase 2 (real): plan_trip_days (mcp_memory
`roadtrip/preferences` + prompt-wins limits + day splitting),
search_hotels / search_pois / place_details (Places API New, capped),
apple_maps_links (pure deep-link builder, free). Phase 3 (real):
render_map (Google Static Maps, numbered stops 1..n + optional enc:
polyline overlay; PNG written under the already-mounted
/data/roadtrip/maps dir and the path returned — image-through-LiteLLM
live check is a documented follow-up; the approved path+publish
fallback ships meanwhile). Behind them: cache.py
(route cache write-through), usage.py (spend ledger + budget guard 80%
warn / 100% refuse), metrics.py (Prometheus textfile writer). No
UNAVAILABLE stubs remain except genuinely unconfigured branches (missing
google key / ledger). EV
tools (plan_ev_route / search_chargers) are PARKED and intentionally NOT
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
import links
import memory_client
import metrics
import planner
import usage
from config import CONFIG
from google import GoogleApiError
from google import directions as directions_client
from google import distance_matrix as matrix_client
from google import places as places_client
from google import staticmap as staticmap_client

logger = logging.getLogger("mcp_roadtrip")

mcp = FastMCP(
    "mcp_roadtrip",
    instructions=(
        "Family road-trip planner: multi-day drive routing honoring each "
        "user's daily mileage/hour limits (from memory), hotel + POI search "
        "near overnight stops, static map rendering and Apple Maps deep "
        "links. Paid Google Maps calls are budget-guarded against the "
        "shared monthly key cap (cache-first). EV charging tools are parked "
        "(no family EV yet)."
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
    return caller_alias_from_auth(_caller_auth(ctx))


def _caller_auth(ctx: Context | None) -> str:
    """Raw forwarded Authorization header (forwarded to mcp_memory for
    per-caller memory scoping; never stored)."""
    try:
        request = ctx.request_context.request
        return request.headers.get("authorization") or ""
    except Exception:  # no request context / not an HTTP request
        return ""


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
    log it as its own paid ledger row (each text search is billable).
    "lat,lng" passthrough coordinates are FREE (no API call, no ledger
    row)."""
    coords = places_client._try_parse_coords(query)
    if coords:
        return {**coords, "name": query}
    point = places_client.geocode_text(query, api_key=CONFIG.google_maps_api_key)
    usage.log_call(conn, CONFIG.usage_table, alias, tool,
                   "places_geocode", CONFIG.cost_places_text_usd)
    return point


class _BudgetExceeded(Exception):
    """Raised inside _resolve_route on a cache miss when the caller is
    at/over the monthly cap."""

    def __init__(self, budget: dict):
        super().__init__("budget exceeded")
        self.budget = budget


def _resolve_route(conn, alias: str, tool: str, origin: str,
                   destination: str, waypoints: list | None = None,
                   avoid_tolls: bool = False) -> tuple[dict, str, dict]:
    """Cache-first route resolution shared by get_route + plan_trip_days.

    Paid-call order: budget guard check → cache lookup → API call →
    ledger row → cache write-through. Returns (route, source, budget);
    source is "cache" or "google". Raises _BudgetExceeded on a cache miss
    when the caller is at/over the cap (cache HITS are still served)."""
    budget = usage.budget_status(conn, CONFIG.usage_table, alias)

    key = cache.cache_key(alias, origin, destination, waypoints, "")
    hit = cache.cache_lookup(conn, CONFIG.route_cache_table, key)
    if hit:
        # cache read is free — served even when the budget is exceeded
        usage.log_call(conn, CONFIG.usage_table, alias, tool,
                       "cache_hit", 0.0, cache_hit=True)
        route = dict(hit["response"])
        if hit.get("polyline"):
            route["overview_polyline"] = hit["polyline"]
        return route, "cache", budget
    if budget["status"] == "exceeded":
        raise _BudgetExceeded(budget)

    # paid path: geocode addresses (Places New) → Routes API v2
    origin_pt = _geocode_paid(conn, alias, tool, origin)
    dest_pt = _geocode_paid(conn, alias, tool, destination)
    wp_pts = [_geocode_paid(conn, alias, tool, wp)
              for wp in (waypoints or [])]
    route = directions_client.get_route(
        origin_pt, dest_pt, intermediates=wp_pts,
        avoid_tolls=avoid_tolls, api_key=CONFIG.google_maps_api_key)
    usage.log_call(conn, CONFIG.usage_table, alias, tool,
                   "routes", CONFIG.cost_directions_usd)
    cache.cache_store(conn, CONFIG.route_cache_table, key, alias,
                      origin, destination, waypoints, "", route,
                      route.get("overview_polyline"))
    return route, "google", budget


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
        route, source, budget = _resolve_route(
            conn, alias, "get_route", origin, destination, waypoints,
            avoid_tolls)
        result = {"status": "ok", "source": source}
        result.update(route)
        _attach_budget(result, budget, user)
        metrics.write_prom(conn)
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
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
                   user: str = "", max_miles_per_day: float = 0.0,
                   max_driving_hours_per_day: float = 0.0,
                   start_date: str = "", ctx: Context = None) -> dict:
    """Split a trip into daily legs honoring the user's max_miles_per_day /
    max_driving_hours_per_day (from mcp_memory `roadtrip/preferences`;
    prompt-provided constraints win on conflict). Returns per-day legs
    with dates + overnight stops (check-in/check-out) ready for hotel
    search. On memory-read failure, degrades to default limits with a
    note in the output — never crashes."""
    if not CONFIG.google_ready():
        return _unavailable("google-directions")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        # prefs: memory first; prompt-provided constraints win on conflict
        mem = memory_client.load_prefs(user=user, auth=_caller_auth(ctx) or None)
        prefs = mem.get("prefs", {})
        eff_miles = (max_miles_per_day if max_miles_per_day and max_miles_per_day > 0
                     else float(prefs.get("max_miles_per_day") or 500))
        eff_hours = (max_driving_hours_per_day
                     if max_driving_hours_per_day and max_driving_hours_per_day > 0
                     else float(prefs.get("max_driving_hours_per_day") or 8))

        route, source, budget = _resolve_route(
            conn, alias, "plan_trip_days", origin, destination, waypoints)
        legs = route.get("legs") or []
        stops = ([origin, *(waypoints or []), destination])
        if len(legs) != len(stops) - 1:
            return {"status": "ERROR",
                    "detail": f"route returned {len(legs)} legs for "
                              f"{len(stops) - 1} segments — cannot split"}
        leg_miles = [leg.get("distance_m", 0) / 1609.344 for leg in legs]
        leg_minutes = [leg.get("duration_s", 0) / 60.0 for leg in legs]
        stop_points = [{"name": s} for s in stops]
        plan = planner.split_trip(stop_points, leg_miles, leg_minutes,
                                  eff_miles, eff_hours, start_date or None)
        result = {"status": "ok", "source": source,
                  "prefs_source": mem.get("source"),
                  "limits": {"max_miles_per_day": eff_miles,
                             "max_driving_hours_per_day": eff_hours}}
        if mem.get("note"):
            result["prefs_note"] = mem["note"]
        result.update(plan)
        _attach_budget(result, budget, user)
        metrics.write_prom(conn)
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("plan_trip_days failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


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


def _places_guarded_call(conn, alias: str, tool: str, google_api: str,
                         est_cost: float, call) -> dict:
    """Budget-guarded paid Places call + ledger row + metrics refresh.
    Returns the call's result dict; raises _BudgetExceeded when the
    caller is at/over the cap (no cache for Places — routing only)."""
    budget = usage.budget_status(conn, CONFIG.usage_table, alias)
    if budget["status"] == "exceeded":
        raise _BudgetExceeded(budget)
    result = call()
    usage.log_call(conn, CONFIG.usage_table, alias, tool, google_api, est_cost)
    _attach_budget(result, budget, "")
    metrics.write_prom(conn)
    return result


@mcp.tool()
def search_hotels(location: str = "", lat: float = 0.0, lng: float = 0.0,
                  check_in: str = "", check_out: str = "",
                  min_rating: float = 0.0, max_price_usd: float = 0.0,
                  user: str = "", ctx: Context = None) -> dict:
    """Hotels near an overnight stop. min_rating defaults to 4.0 (the
    '3-star or better' proxy — configurable per user). Price LEVEL only;
    live pricing is out of scope. Capped at 20 results."""
    if not CONFIG.google_ready():
        return _unavailable("google-places")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        area = location or (f"{lat},{lng}" if (lat or lng) else "")
        if not area:
            return {"status": "ERROR",
                    "detail": "location (or lat/lng) required"}
        result = _places_guarded_call(
            conn, alias, "search_hotels", "places",
            CONFIG.cost_places_text_usd,
            lambda: places_client.search_hotels(
                area,
                min_rating=min_rating if min_rating and min_rating > 0
                else places_client.DEFAULT_MIN_HOTEL_RATING,
                api_key=CONFIG.google_maps_api_key))
        result["status"] = "ok"
        result["user"] = user
        if check_in:
            result["check_in"] = check_in
        if check_out:
            result["check_out"] = check_out
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("search_hotels failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


@mcp.tool()
def search_pois(lat: float, lng: float, category: str = "attraction",
                radius_km: float = 10.0, user: str = "",
                ctx: Context = None) -> dict:
    """Family-relevant points of interest near a point
    (attraction/restaurant/park/family). Capped at 20 results."""
    if not CONFIG.google_ready():
        return _unavailable("google-places")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        result = _places_guarded_call(
            conn, alias, "search_pois", "places_nearby",
            CONFIG.cost_places_text_usd,
            lambda: places_client.search_pois(
                lat, lng, category=category, radius_km=radius_km,
                api_key=CONFIG.google_maps_api_key))
        result["status"] = "ok"
        result["user"] = user
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("search_pois failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


@mcp.tool()
def place_details(place_id: str, ctx: Context = None) -> dict:
    """Hours, photos, top reviews for one place_id (cap: 1 place per
    call)."""
    if not CONFIG.google_ready():
        return _unavailable("google-places")
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        result = _places_guarded_call(
            conn, alias, "place_details", "places_details",
            CONFIG.cost_places_text_usd,
            lambda: places_client.place_details(place_id,
                                                api_key=CONFIG.google_maps_api_key))
        result["status"] = "ok"
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("place_details failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


@mcp.tool()
def render_map(stops: list, polyline: str = "", user: str = "",
               include_image_block: bool = False,
               ctx: Context = None) -> dict:
    """Static map image (Google Static Maps) with numbered stops (labels
    1..n) and an optional enc:-polyline route overlay. Delivery: the PNG
    is written under /home/chuck/data/roadtrip/maps/ and its path is
    returned (image-content-block-through-LiteLLM is a documented
    follow-up; path delivery is the approved fallback). Set
    include_image_block=True to ALSO get the PNG as an MCP image content
    block (spike-verified under FastMCP; LiteLLM passthrough unverified).
    Address-string stops are geocoded first (each geocode a ledger row);
    "lat,lng" stops and {latitude,longitude} dicts resolve free.
    Budget-guarded, ledgered (google_api "staticmap")."""
    if not CONFIG.google_ready():
        return _unavailable("google-static-maps")
    if not stops:
        return {"status": "ERROR", "detail": "at least one stop required"}
    alias = _caller_alias(ctx)
    conn = _open_ledger()
    if conn is None:
        return _unavailable("mysql-ledger")
    try:
        budget = usage.budget_status(conn, CONFIG.usage_table, alias)
        if budget["status"] == "exceeded":
            return _budget_exceeded(budget)

        # resolve stops: lat/lng dicts + "lat,lng" strings are free;
        # address strings geocode via Places (New) — each its own ledger row
        points = []
        for index, stop in enumerate(stops, start=1):
            if isinstance(stop, dict) and stop.get("latitude") is not None:
                point = {"name": str(stop.get("name") or ""),
                         "latitude": float(stop["latitude"]),
                         "longitude": float(stop["longitude"])}
            else:
                query = str(stop)
                # "lat,lng" passthrough is free (no ledger row); address
                # strings geocode via Places (New) — each its own row
                point = {"name": query,
                         **_geocode_paid(conn, alias, "render_map", query)}
            point["label"] = index
            points.append(point)

        url = staticmap_client.build_static_map_url(
            points, polyline=polyline, api_key=CONFIG.google_maps_api_key)
        png = staticmap_client.fetch_static_map(url)
        usage.log_call(conn, CONFIG.usage_table, alias, "render_map",
                       "staticmap", CONFIG.cost_staticmap_usd)

        png_path, host_path = _write_map_png(png)
        result = {
            "status": "ok",
            "source": "google",
            "delivery": "path",
            "png_path": png_path,
            "host_path": host_path,
            "png_bytes": len(png),
            "stops": [{"label": p["label"], "name": p["name"] or
                       f"{p['latitude']},{p['longitude']}"} for p in points],
            "polyline": bool(polyline),
            "note": ("PNG written under /home/chuck/data/roadtrip/maps/ "
                     "(host path in host_path) — surface via the "
                     "publish-file pattern; image-through-LiteLLM is a "
                     "documented follow-up"),
        }
        _attach_budget(result, budget, user)
        metrics.write_prom(conn)
        if include_image_block:
            import base64

            from mcp.types import ImageContent, TextContent
            return [
                TextContent(type="text",
                            text=f"Trip map ({len(points)} numbered stops; "
                                 f"host path {host_path})"),
                ImageContent(type="image",
                             data=base64.b64encode(png).decode("ascii"),
                             mimeType="image/png"),
            ]
        return result
    except _BudgetExceeded as exc:
        return _budget_exceeded(exc.budget)
    except GoogleApiError as exc:
        return {"status": "GOOGLE_API_ERROR", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - structured, never a crash
        logger.exception("render_map failed")
        return {"status": "ERROR", "detail": str(exc)}
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _write_map_png(png: bytes) -> tuple[str, str]:
    """Atomically write the rendered PNG under the maps dir (a subdir of
    the already-mounted /data/roadtrip host volume — no new compose
    mount). Returns (container_path, host_path)."""
    import tempfile
    from datetime import datetime, timezone

    directory = os.environ.get("ROADTRIP_MAPS_DIR", CONFIG.maps_dir)
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"render-map-{stamp}-{hashlib.sha256(png).hexdigest()[:8]}.png"
    path = os.path.join(directory, name)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".render-map.",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(png)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    host_dir = os.environ.get("ROADTRIP_HOST_DATA_DIR", CONFIG.host_data_dir)
    container_root = CONFIG.maps_dir.rsplit("/", 1)[0]  # /data/roadtrip
    if directory.startswith(container_root):
        host_path = host_dir + path[len(container_root):]
    else:
        host_path = path
    return path, host_path


@mcp.tool()
def apple_maps_links(origin: str, destination: str, waypoints: list | None = None) -> dict:
    """Apple Maps deep links (maps://): full route + per-stop, for the phone
    to open turn-by-turn. Pure link generation — free, no ledger row."""
    return links.build_apple_maps_links(origin, destination, waypoints)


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