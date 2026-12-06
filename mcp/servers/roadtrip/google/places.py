"""Google Places API (New) client — geocoding, hotels, POIs, details.

Live finding 2026-12-06: the legacy Geocoding/Directions APIs are DENIED
on chuck's project, so address→lat/lng resolution for Routes API v2 goes
through Places API (New) text search (which IS enabled). Phase 2 adds the
hotels/POIs/details surface on this same client.

X-Goog-FieldMask header is REQUIRED on EVERY Places API (New) call
(searchText / searchNearby use `places.`-prefixed fields; the Details GET
on /v1/places/{id} uses unprefixed field names).

Caps (todo doc): hotels 20, POIs 20, details 1 (single place_id per call
by contract). Hotel rating filter: client-side `rating >= min_rating`
(default 4.0 = the "3-star or better" proxy — Places (New) text search
has no server-side rating filter); unrated places are excluded from
filtered results.

HTTP seams: `_post_json` / `_get_json` — monkeypatched in unit tests,
never real network.
"""

from __future__ import annotations

import httpx

from google import GoogleApiError

PLACES_BASE = "https://places.googleapis.com/v1/places"
PLACES_SEARCH_TEXT_URL = f"{PLACES_BASE}:searchText"
PLACES_SEARCH_NEARBY_URL = f"{PLACES_BASE}:searchNearby"
GEOCODE_FIELD_MASK = ("places.id,places.displayName,"
                      "places.formattedAddress,places.location")
HOTEL_FIELD_MASK = ("places.id,places.displayName,places.formattedAddress,"
                    "places.location,places.rating,places.userRatingCount,"
                    "places.priceLevel,places.websiteUri")
POI_FIELD_MASK = ("places.id,places.displayName,places.formattedAddress,"
                  "places.location,places.rating,places.userRatingCount")
DETAILS_FIELD_MASK = ("id,displayName,formattedAddress,location,rating,"
                      "userRatingCount,websiteUri,regularOpeningHours,"
                      "reviews,photos")
DEFAULT_TIMEOUT_S = 15.0

MAX_HOTELS = 20
MAX_POIS = 20
MAX_DETAILS = 1
DEFAULT_MIN_HOTEL_RATING = 4.0

# POI category → Places (New) includedTypes (requirements §3.3).
POI_CATEGORIES = {
    "attraction": ["tourist_attraction"],
    "restaurant": ["restaurant"],
    "park": ["park"],
    "family": ["amusement_park", "zoo", "museum"],
    "cafe": ["cafe"],
    "bakery": ["bakery"],
    "grocery": ["grocery_or_supermarket"],
    "museum": ["museum"],
    "zoo": ["zoo"],
}


def _raise_http_error(response) -> None:
    if response.status_code >= 400:
        try:
            payload = response.json()
            if isinstance(payload, list):
                payload = payload[0] if payload else {}
            err = payload.get("error", {})
            raise GoogleApiError(str(err.get("code", response.status_code)),
                                 err.get("message", response.text[:200]))
        except (ValueError, AttributeError):
            raise GoogleApiError(str(response.status_code),
                                 response.text[:200])


def _post_json(url: str, headers: dict, body: dict,
               timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    with httpx.Client(timeout=timeout_s) as client:
        response = client.post(url, headers=headers, json=body)
    _raise_http_error(response)
    return response.json()


def _get_json(url: str, headers: dict,
              timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    with httpx.Client(timeout=timeout_s) as client:
        response = client.get(url, headers=headers)
    _raise_http_error(response)
    return response.json()


def parse_place(p: dict, rich: bool = False) -> dict:
    """Parse one Places (New) place object into a compact dict."""
    loc = p.get("location", {})
    out = {
        "id": p.get("id", ""),
        "name": p.get("displayName", {}).get("text", ""),
        "address": p.get("formattedAddress", ""),
        "latitude": loc.get("latitude"),
        "longitude": loc.get("longitude"),
        "rating": p.get("rating"),
        "user_rating_count": p.get("userRatingCount"),
    }
    if rich:
        out["price_level"] = p.get("priceLevel")
        out["website_uri"] = p.get("websiteUri")
        hours = p.get("regularOpeningHours")
        if hours:
            out["opening_hours"] = hours.get("weekdayText", [])[:3]
        out["top_reviews"] = [
            {"rating": r.get("rating"),
             "text": (r.get("originalText") or {}).get("text", "")[:200],
             "author": r.get("authorAttribution", {}).get("displayName", "")}
            for r in (p.get("reviews") or [])[:3]
        ]
        out["photo_names"] = [
            photo.get("name", "") for photo in (p.get("photos") or [])[:3]
        ]
    return out


def search_text(text_query: str, api_key: str = "",
                field_mask: str = GEOCODE_FIELD_MASK,
                page_size: int | None = None,
                timeout_s: float = DEFAULT_TIMEOUT_S) -> list[dict]:
    """Places (New) text search → list of parsed places (no network in
    tests: monkeypatch _post_json)."""
    headers = {"X-Goog-Api-Key": api_key,
               "Content-Type": "application/json",
               "X-Goog-FieldMask": field_mask}
    body: dict = {"textQuery": text_query}
    if page_size:
        body["pageSize"] = max(1, min(int(page_size), 20))
    data = _post_json(PLACES_SEARCH_TEXT_URL, headers, body, timeout_s)
    rich = "rating" in field_mask
    return [parse_place(p, rich=rich) for p in data.get("places", [])]


def search_hotels(location: str, min_rating: float = DEFAULT_MIN_HOTEL_RATING,
                  max_results: int = MAX_HOTELS, api_key: str = "",
                  timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Hotels near an area via text search; client-side rating filter
    (>= min_rating, default 4.0 — the '3-star or better' proxy), capped
    at max_results (hard cap 20). Price LEVEL only — live pricing is out
    of scope (requirements §3.3)."""
    max_results = max(1, min(int(max_results), MAX_HOTELS))
    places = search_text(f"hotels in {location}", api_key=api_key,
                         field_mask=HOTEL_FIELD_MASK, page_size=max_results,
                         timeout_s=timeout_s)
    filtered = [p for p in places
                if p.get("rating") is not None and p["rating"] >= min_rating]
    return {
        "hotels": filtered[:max_results],
        "returned": min(len(filtered), max_results),
        "min_rating": min_rating,
        "cap": MAX_HOTELS,
    }


def _poi_types(category: str) -> list[str]:
    types: list[str] = []
    for part in str(category).replace(";", ",").split(","):
        part = part.strip().lower()
        if not part:
            continue
        types.extend(POI_CATEGORIES.get(part, [part]))
    return types or ["tourist_attraction"]


def search_pois(lat: float, lng: float, category: str = "attraction",
                radius_km: float = 10.0, max_results: int = MAX_POIS,
                api_key: str = "",
                timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Family-relevant POIs via nearby search (capped at 20)."""
    max_results = max(1, min(int(max_results), MAX_POIS))
    headers = {"X-Goog-Api-Key": api_key,
               "Content-Type": "application/json",
               "X-Goog-FieldMask": POI_FIELD_MASK}
    body = {
        "includedTypes": _poi_types(category),
        "maxResultCount": max_results,
        "locationRestriction": {
            "circle": {
                "center": {"latitude": lat, "longitude": lng},
                "radius": max(0.0, float(radius_km)) * 1000.0,
            },
        },
    }
    data = _post_json(PLACES_SEARCH_NEARBY_URL, headers, body, timeout_s)
    places = [parse_place(p) for p in data.get("places", [])][:max_results]
    return {"pois": places, "returned": len(places), "cap": MAX_POIS,
            "categories": _poi_types(category)}


def place_details(place_id: str, api_key: str = "",
                  timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """Hours, photos, top reviews for ONE place (cap: 1 per call — the
    single place_id contract). GET /v1/places/{id}; field names are
    UNPREFIXED in the Details field mask."""
    if not place_id:
        raise GoogleApiError("INVALID_REQUEST", "place_id required")
    headers = {"X-Goog-Api-Key": api_key,
               "X-Goog-FieldMask": DETAILS_FIELD_MASK}
    data = _get_json(f"{PLACES_BASE}/{place_id}", headers, timeout_s)
    return {"detail": parse_place(data, rich=True), "cap": MAX_DETAILS}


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