"""Google Static Maps client — numbered-stop map images (Phase 3).

Live finding 2026-12-06: the legacy Static Maps endpoint WORKS on
chuck's project (image/png 200 verified) — unlike the legacy Directions /
Distance Matrix APIs, which are denied (see google/directions.py).

URL shape:

  https://maps.googleapis.com/maps/api/staticmap
    ?size=640x640&scale=2&maptype=roadmap&zoom=auto
    &markers=label:1|<lat>,<lng>|label:2|<lat>,<lng>|...
    &path=enc:<encoded polyline>          (only when a polyline is known)
    &key=<API key>

Stops carry labels 1..n so the map reads as an ordered itinerary. The
`path` overlay is added when the caller supplies an encoded overview
polyline (e.g. from get_route / plan_trip_days).

Stops MUST be coordinates — the server geocodes address strings via
Places API (New) first (legacy geocoding is denied on this project), and
Static Maps markers here use lat,lng only.

Polyline overlays: a full-route encoded polyline can be tens of KB
(Austin→Denver ≈ 17 KB) and Google's frontend rejects the resulting
request URL with a 400 (verified live 2026-12-06). `shrink_polyline`
therefore decodes, evenly resamples, and re-encodes long polylines down
to MAX_POLYLINE_CHARS — visually identical for a trip-overview map.

`fetch_static_map` is the only seam that performs HTTP; tests
monkeypatch it. The response must be a real PNG (magic bytes) — Google
answers some request errors with an HTTP 200 PNG error-overlay, so the
caller also inspects the returned dict/bytes before trusting the image.
"""

from __future__ import annotations

import urllib.parse

import httpx

from google import GoogleApiError

STATICMAPS_URL = "https://maps.googleapis.com/maps/api/staticmap"
DEFAULT_TIMEOUT_S = 20.0
DEFAULT_SIZE = "640x640"
DEFAULT_SCALE = 2
# Sanity cap: Static Maps markers are bounded in practice by the request
# URL length; a road-trip itinerary never approaches this.
MAX_STOPS = 12
# Encoded-polyline overlay cap (chars). Google 400s on very long request
# URLs (live finding 2026-12-06: a 17 KB Austin→Denver polyline failed);
# longer polylines are resampled down to this many chars.
MAX_POLYLINE_CHARS = 8000

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _coord(stop: dict) -> tuple[float, float]:
    lat = stop.get("latitude", stop.get("lat"))
    lng = stop.get("longitude", stop.get("lng"))
    if lat is None or lng is None:
        raise GoogleApiError("INVALID_REQUEST",
                             f"stop missing coordinates: {stop!r}")
    lat, lng = float(lat), float(lng)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise GoogleApiError("INVALID_REQUEST",
                             f"stop coordinates out of range: {lat},{lng}")
    return lat, lng


def build_static_map_url(stops: list, polyline: str = "",
                         size: str = DEFAULT_SIZE, scale: int = DEFAULT_SCALE,
                         zoom: str = "auto", maptype: str = "roadmap",
                         api_key: str = "") -> str:
    """Static Maps URL with numbered markers 1..n for the stops (ordered)
    and an `path=enc:` overlay when a polyline is supplied."""
    if not stops:
        raise GoogleApiError("INVALID_REQUEST", "at least one stop required")
    if len(stops) > MAX_STOPS:
        raise GoogleApiError("INVALID_REQUEST",
                             f"too many stops ({len(stops)} > {MAX_STOPS})")
    markers = []
    for index, stop in enumerate(stops, start=1):
        lat, lng = _coord(stop)
        markers.append(f"label:{index}|{lat},{lng}")
    params = {
        "size": size,
        "scale": str(int(scale)),
        "maptype": maptype,
        "zoom": zoom,
        "markers": "|".join(markers),
    }
    if polyline:
        params["path"] = f"enc:{shrink_polyline(polyline)}"
    if api_key:
        params["key"] = api_key
    query = urllib.parse.urlencode(params)
    return f"{STATICMAPS_URL}?{query}"


def is_png(data: bytes) -> bool:
    return bool(data) and data.startswith(PNG_MAGIC)


def _decode_chunk(encoded: str, index: int) -> tuple[int, int]:
    """One delta value from an encoded polyline; returns (value, new_index)."""
    result = shift = 0
    while True:
        b = ord(encoded[index]) - 63
        index += 1
        result |= (b & 0x1f) << shift
        shift += 5
        if b < 0x20:
            break
    delta = ~(result >> 1) if (result & 1) else (result >> 1)
    return delta, index


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """Google-encoded polyline → [(lat, lng)] at 1e5 precision."""
    points = []
    lat = lng = 0
    index = 0
    while index < len(encoded):
        dlat, index = _decode_chunk(encoded, index)
        dlng, index = _decode_chunk(encoded, index)
        lat += dlat
        lng += dlng
        points.append((lat / 1e5, lng / 1e5))
    return points


def encode_polyline(points: list[tuple[float, float]]) -> str:
    """Inverse of decode_polyline (1e5 precision deltas)."""
    out = []

    def _chunk(value: int) -> None:
        value = value << 1
        if value < 0:
            value = ~value
        while value >= 0x20:
            out.append(chr((0x20 | (value & 0x1f)) + 63))
            value >>= 5
        out.append(chr(value + 63))

    prev_lat = prev_lng = 0
    for lat, lng in points:
        dla = round(lat * 1e5)
        dlng = round(lng * 1e5)
        _chunk(dla - prev_lat)
        _chunk(dlng - prev_lng)
        prev_lat, prev_lng = dla, dlng
    return "".join(out)


def shrink_polyline(encoded: str,
                    max_chars: int = MAX_POLYLINE_CHARS) -> str:
    """Evenly resample an encoded polyline until it fits max_chars
    (Google rejects very long request URLs). Endpoints are preserved;
    the route shape is visually unchanged for a trip-overview map.
    Short polylines pass through untouched."""
    if not encoded or len(encoded) <= max_chars:
        return encoded
    points = decode_polyline(encoded)
    if len(points) <= 2:
        return encoded
    keep = max(2, max_chars // 6)  # ~6 chars per resampled vertex (estimate)
    last = len(points) - 1
    while True:
        step = last / (keep - 1)
        sampled = [points[round(i * step)] for i in range(keep)]
        sampled[-1] = points[-1]  # keep the exact endpoint
        shrunk = encode_polyline(sampled)
        if len(shrunk) <= max_chars or keep <= 2:
            return shrunk
        # vertex estimate was optimistic — resample harder and retry
        keep = max(2, int(keep * max_chars / len(shrunk)) - 1)


def fetch_static_map(url: str,
                     timeout_s: float = DEFAULT_TIMEOUT_S) -> bytes:
    """GET the Static Maps image; raises GoogleApiError on HTTP errors and
    on non-PNG bodies (Google serves a PNG error overlay for some bad
    requests — those DO pass the magic check, but a gateway/HTML error
    page does not). Returns the raw PNG bytes."""
    with httpx.Client(timeout=timeout_s) as client:
        response = client.get(url)
    if response.status_code >= 400:
        raise GoogleApiError(str(response.status_code),
                             response.text[:200])
    data = response.content
    if not is_png(data):
        raise GoogleApiError("NOT_AN_IMAGE",
                             f"static maps returned non-PNG "
                             f"({response.headers.get('content-type', '?')})")
    return data