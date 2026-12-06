"""Google Routes API v2 client (computeRoutes) — thin + pure.

NOTE (live finding 2026-12-06): chuck's Google project has the LEGACY
Directions/Distance Matrix APIs DENIED ("legacy API not enabled — switch
to Routes API"). So routing goes through Routes API v2:

  POST https://routes.googleapis.com/directions/v2:computeRoutes
  headers: X-Goog-Api-Key + X-Goog-FieldMask (required)

Routes v2 takes lat/lng (or place id), not address strings — the tool
contract accepts addresses, so server.py geocodes via Places API (New)
first (google/places.py `geocode_text`), then routes the coordinates.

`_post_json` is the only seam that performs HTTP; tests monkeypatch it.
"""

from __future__ import annotations

import httpx

from google import GoogleApiError

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = ("routes.distanceMeters,routes.duration,routes.staticDuration,"
              "routes.legs,routes.polyline.encodedPolyline")
DEFAULT_TIMEOUT_S = 20.0


def _post_json(url: str, headers: dict, body: dict,
               timeout_s: float = DEFAULT_TIMEOUT_S) -> dict | list:
    with httpx.Client(timeout=timeout_s) as client:
        response = client.post(url, headers=headers, json=body)
    if response.status_code >= 400:
        try:
            err = response.json().get("error", {})
            raise GoogleApiError(str(err.get("code", response.status_code)),
                                 err.get("message", response.text[:200]))
        except (ValueError, AttributeError):
            raise GoogleApiError(str(response.status_code),
                                 response.text[:200])
    return response.json()


def _lat_lng(point: dict) -> dict:
    lat = point.get("latitude", 0.0)
    lng = point.get("longitude", 0.0)
    return {"latitude": lat, "longitude": lng}


def parse_routes(data: dict) -> dict:
    """Parse a computeRoutes response into a compact, JSON-safe dict."""
    routes = data.get("routes") or []
    if not routes:
        raise GoogleApiError("NO_ROUTES", "no routes in response")
    route = routes[0]
    # duration is a seconds string ("50064s"); distanceMeters is numeric.
    distance_m = route.get("distanceMeters", 0)
    duration_s = int(str(route.get("duration", "0s")).rstrip("s") or 0)

    legs = []
    for leg in route.get("legs", []):
        leg_m = leg.get("distanceMeters", 0)
        leg_s = int(str(leg.get("duration", "0s")).rstrip("s") or 0)
        legs.append({
            "start_address": leg.get("startLocation", {}).get(
                "shortLocation", "") or "",
            "end_address": leg.get("endLocation", {}).get(
                "shortLocation", "") or "",
            "distance_m": leg_m,
            "distance_km": round(leg_m / 1000.0, 1),
            "duration_s": leg_s,
            "duration_min": round(leg_s / 60.0),
        })
    return {
        "distance": f"{distance_m / 1609.344:.0f} mi",
        "distance_km": round(distance_m / 1000.0, 1),
        "distance_m": distance_m,
        "duration": f"{duration_s // 3600} h {(duration_s % 3600) // 60} min",
        "duration_s": duration_s,
        "duration_min": round(duration_s / 60.0),
        "legs": legs,
        "overview_polyline": route.get("polyline", {}).get(
            "encodedPolyline", ""),
    }


def get_route(origin: dict, destination: dict,
              intermediates: list | None = None, avoid_tolls: bool = False,
              api_key: str = "",
              timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """One computeRoutes call. `origin`/`destination` are
    {"latitude": float, "longitude": float}; intermediates the same.
    Raises GoogleApiError."""
    body = {
        "origin": {"location": {"latLng": _lat_lng(origin)}},
        "destination": {"location": {"latLng": _lat_lng(destination)}},
        "travelMode": "DRIVE",
    }
    if intermediates:
        body["intermediates"] = [
            {"location": {"latLng": _lat_lng(p)}} for p in intermediates]
    if avoid_tolls:
        body["routeModifiers"] = {"avoidTolls": True}
    headers = {"X-Goog-Api-Key": api_key,
               "Content-Type": "application/json",
               "X-Goog-FieldMask": FIELD_MASK}
    return parse_routes(_post_json(ROUTES_URL, headers, body, timeout_s))