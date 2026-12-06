"""Apple Maps deep-link builder — pure, free (no API, no ledger row).

Contract (requirements §3.4): `maps://` deep links for the full route +
each stop, so the phone opens Apple Maps turn-by-turn. Apple Maps has no
public API — this is link generation only.

Both schemes are emitted: `maps://` (phone-native) and the
`https://maps.apple.com/` equivalent (desktop/testable). All components
are URL-encoded with urllib (quote, safe="") so addresses with spaces,
commas, ampersands survive a round trip.
"""

from __future__ import annotations

from urllib.parse import quote

MAPS_SCHEME = "maps://"
MAPS_HTTPS = "https://maps.apple.com/"


def _encode(text: str) -> str:
    return quote(str(text).strip(), safe="")


def _base(scheme: str) -> str:
    return scheme if scheme.endswith(("://", "/")) else scheme + "/"


def build_apple_maps_links(origin: str, destination: str,
                           waypoints: list | None = None) -> dict:
    """Deep links for the full route + per-stop.

    Full route: saddr=<origin> daddr=<destination> dirflg=d (driving).
    Per stop: q=<stop> — one tappable link per waypoint + origin +
    destination, in trip order.
    """
    waypoints = list(waypoints or [])
    stops = [origin, *waypoints, destination]

    def links(base: str) -> dict:
        route = (f"{base}?saddr={_encode(origin)}"
                 f"&daddr={_encode(destination)}&dirflg=d")
        stop_links = [
            {"stop": stop, "link": f"{base}?q={_encode(stop)}"}
            for stop in stops
        ]
        return {"route": route, "stops": stop_links}

    return {
        "status": "ok",
        "maps": links(_base(MAPS_SCHEME)),
        "https": links(_base(MAPS_HTTPS)),
    }