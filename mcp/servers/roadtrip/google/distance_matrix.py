"""Google Routes API v2 Distance Matrix client — thin + pure.

Live finding 2026-12-06: the legacy Distance Matrix API is DENIED on
chuck's project; the replacement is Routes API v2 Compute Route Matrix:

  POST https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix
  headers: X-Goog-Api-Key + X-Goog-FieldMask (required)

Response is a FLAT list of cells (originIndex/destinationIndex), unlike
the legacy rows/elements shape — parse_matrix rebuilds rows for callers.
Waypoints are lat/lng; server.py geocodes addresses first (google/
places.py `geocode_text`).

`_post_json` is the only seam that performs HTTP; tests monkeypatch it.
"""

from __future__ import annotations

import httpx

from google import GoogleApiError

MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
FIELD_MASK = ("distanceMeters,duration,originIndex,destinationIndex,"
              "status,condition")
DEFAULT_TIMEOUT_S = 25.0


def _post_json(url: str, headers: dict, body: dict,
               timeout_s: float = DEFAULT_TIMEOUT_S) -> list:
    with httpx.Client(timeout=timeout_s) as client:
        response = client.post(url, headers=headers, json=body)
    if response.status_code >= 400:
        try:
            payload = response.json()
            if isinstance(payload, list):  # matrix errors come back as an array
                payload = payload[0] if payload else {}
            err = payload.get("error", {})
            raise GoogleApiError(str(err.get("code", response.status_code)),
                                 err.get("message", response.text[:200]))
        except (ValueError, AttributeError):
            raise GoogleApiError(str(response.status_code),
                                 response.text[:200])
    return response.json()


def parse_matrix(cells: list) -> dict:
    """Rebuild the flat cell list into rows of per-element dicts."""
    if not cells:
        raise GoogleApiError("EMPTY", "no cells in matrix response")
    max_o = max(c.get("originIndex", 0) for c in cells)
    max_d = max(c.get("destinationIndex", 0) for c in cells)
    grid = [[None] * (max_d + 1) for _ in range(max_o + 1)]
    for cell in cells:
        o, d = cell.get("originIndex", 0), cell.get("destinationIndex", 0)
        condition = cell.get("condition", "")
        element = {"status": condition or "UNKNOWN"}
        if condition == "ROUTE_EXISTS":
            meters = cell.get("distanceMeters", 0)
            seconds = int(str(cell.get("duration", "0s")).rstrip("s") or 0)
            element.update({
                "status": "OK",
                "distance": f"{meters / 1609.344:.0f} mi",
                "distance_km": round(meters / 1000.0, 1),
                "distance_m": meters,
                "duration": f"{seconds // 3600} h {(seconds % 3600) // 60} min",
                "duration_s": seconds,
                "duration_min": round(seconds / 60.0),
            })
        grid[o][d] = element
    return {"rows": grid}


def get_distance_matrix(origins: list[dict], destinations: list[dict],
                        api_key: str = "",
                        timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """One computeRouteMatrix call. origins/destinations are lists of
    {"latitude": float, "longitude": float}. Raises GoogleApiError."""
    if not origins or not destinations:
        raise GoogleApiError("INVALID_REQUEST",
                             "origins/destinations required")
    body = {
        "origins": [{"waypoint": {"location": {"latLng": o}}} for o in origins],
        "destinations": [{"waypoint": {"location": {"latLng": d}}}
                         for d in destinations],
        "travelMode": "DRIVE",
    }
    headers = {"X-Goog-Api-Key": api_key,
               "Content-Type": "application/json",
               "X-Goog-FieldMask": FIELD_MASK}
    return parse_matrix(_post_json(MATRIX_URL, headers, body, timeout_s))