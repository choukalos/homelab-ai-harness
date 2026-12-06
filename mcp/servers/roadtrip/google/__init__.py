"""Thin Google Maps JSON clients — httpx only, NO googlemaps SDK.

Live finding 2026-12-06: chuck's project DENIES the legacy Directions /
Distance Matrix / Geocoding APIs ("legacy API not enabled"). The working
surface is: Routes API v2 (computeRoutes + computeRouteMatrix), Places
API (New), and legacy Static Maps. Clients here target exactly that.

Each module exposes a `_post_json`/`_get_json`-style seam (single httpx
call) plus pure parse functions, so unit tests monkeypatch the seam and
never touch the network. Every client raises GoogleApiError on a Google
error — callers surface that as a structured error, never a fallback.
"""


class GoogleApiError(RuntimeError):
    """Google returned an error (or an unparseable payload)."""

    def __init__(self, status, message: str = ""):
        super().__init__(f"{status}: {message}" if message else str(status))
        self.status = str(status)
        self.message = message