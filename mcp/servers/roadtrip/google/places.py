"""Google Places API (New) client — Phase 1 slice: geocoding.

Live finding 2026-12-06: the legacy Geocoding/Directions APIs are DENIED
on chuck's project, so address→lat/lng resolution for Routes API v2 goes
through Places API (New) text search (which IS enabled). Phase 2 adds
the hotels/POIs/details surface on this same client.

X-Goog-FieldMask header is REQUIRED on every Places API (New) call.
`_post_json` is the only seam that performs HTTP; tests monkeypatch it.
"""

from __future__ import annotations

import httpx

from google import GoogleApiError

PLACES_SEARCH_TEXT_URL = "https://places.googleapis.com/v1/places:searchText"
GEOCODE_FIELD_MASK = ("places.id,places.displayName,"
                      "places.formattedAddress,places.location")
DEFAULT_TIMEOUT_S = 15.0


def _post_json(url: str, headers: dict, body: dict,
               timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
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


def search_text(text_query: str, api_key: str = "",
                field_mask: str = GEOCODE_FIELD_MASK,
                timeout_s: float = DEFAULT_TIMEOUT_S) -> list[dict]:
    """Places (New) text search → list of parsed places (no network in
    tests: monkeypatch _post_json)."""
    headers = {"X-Goog-Api-Key": api_key,
               "Content-Type": "application/json",
               "X-Goog-FieldMask": field_mask}
    data = _post_json(PLACES_SEARCH_TEXT_URL, headers,
                      {"textQuery": text_query}, timeout_s)
    places = []
    for p in data.get("places", []):
        loc = p.get("location", {})
        places.append({
            "id": p.get("id", ""),
            "name": p.get("displayName", {}).get("text", ""),
            "address": p.get("formattedAddress", ""),
            "latitude": loc.get("latitude"),
            "longitude": loc.get("longitude"),
        })
    return places


def _try_parse_coords(text: str) -> dict | None:
    """'30.2672,-97.7431' → {"latitude":..,"longitude":..} else None."""
    parts = text.split(",")
    if len(parts) != 2:
        return None
    try:
        lat = float(parts[0].strip())
        lng = float(parts[1].strip())
    except ValueError:
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return {"latitude": lat, "longitude": lng}


def geocode_text(query: str, api_key: str = "",
                 timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Resolve an address (or 'lat,lng' passthrough) to
    {"latitude", "longitude", "name"}. Raises GoogleApiError when the
    place cannot be resolved."""
    coords = _try_parse_coords(query)
    if coords:
        return {**coords, "name": query}
    places = search_text(query, api_key=api_key, timeout_s=timeout_s)
    if not places or places[0].get("latitude") is None:
        raise GoogleApiError("ZERO_RESULTS", f"cannot geocode: {query}")
    top = places[0]
    return {"latitude": top["latitude"], "longitude": top["longitude"],
            "name": top.get("name") or query}