"""Phase-3 unit tests: Static Maps URL building (numbered labels 1..n,
path=enc: overlay only when a polyline is supplied), PNG magic check,
render_map tool flow (geocode ledger rows + staticmap ledger row + PNG
written under the mounted maps dir + host path reported), budget guard
on the maps path, image-content-block delivery option. NO network — the
HTTP seam (fetch_static_map / places _post_json) is monkeypatched."""

from urllib.parse import parse_qs, urlparse

import pytest

import server as server_mod
import usage
from google import GoogleApiError
from google import places as places_mod
from google import staticmap as staticmap_mod

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40  # valid magic, fake body
STOPS = [
    {"name": "Austin, TX", "latitude": 30.27, "longitude": -97.74},
    {"name": "Amarillo, TX", "latitude": 35.22, "longitude": -80.84},
    {"name": "Denver, CO", "latitude": 39.74, "longitude": -104.99},
]


# ---------------------------------------------------------------------------
# Static Maps URL building
# ---------------------------------------------------------------------------


def test_build_url_labels_stops_1_to_n():
    url = staticmap_mod.build_static_map_url(STOPS, api_key="K")
    qs = parse_qs(urlparse(url).query)
    markers = qs["markers"][0].split("|")
    assert markers == [
        "label:1", "30.27,-97.74",
        "label:2", "35.22,-80.84",
        "label:3", "39.74,-104.99",
    ]
    assert qs["key"] == ["K"]
    assert "path" not in qs  # no polyline supplied


def test_build_url_path_overlay_only_with_polyline():
    url = staticmap_mod.build_static_map_url(STOPS, polyline="poly-abc",
                                             api_key="K")
    qs = parse_qs(urlparse(url).query)
    assert qs["path"] == ["enc:poly-abc"]


def test_build_url_shrinks_long_polyline():
    points = [(30.0 + i * 0.001, -100.0 + i * 0.001) for i in range(3000)]
    long_encoded = staticmap_mod.encode_polyline(points)
    url = staticmap_mod.build_static_map_url(STOPS, polyline=long_encoded,
                                             api_key="K")
    path = parse_qs(urlparse(url).query)["path"][0]
    assert path.startswith("enc:")
    assert len(path) < len(long_encoded)  # resampled under the cap


def test_build_url_accepts_lat_lng_aliases_and_rejects_bad_coords():
    url = staticmap_mod.build_static_map_url([{"lat": 1.0, "lng": 2.0}])
    assert "1.0,2.0" in parse_qs(urlparse(url).query)["markers"][0]
    with pytest.raises(GoogleApiError):
        staticmap_mod.build_static_map_url([{"name": "no coords"}])
    with pytest.raises(GoogleApiError):
        staticmap_mod.build_static_map_url([{"latitude": 999, "longitude": 0}])


def test_build_url_empty_and_too_many_stops_raise():
    with pytest.raises(GoogleApiError):
        staticmap_mod.build_static_map_url([])
    with pytest.raises(GoogleApiError):
        staticmap_mod.build_static_map_url(
            [{"latitude": i, "longitude": i}
             for i in range(staticmap_mod.MAX_STOPS + 1)])


def test_is_png_magic():
    assert staticmap_mod.is_png(PNG_BYTES)
    assert not staticmap_mod.is_png(b"<html>error</html>")
    assert not staticmap_mod.is_png(b"")


def test_polyline_decode_encode_round_trip():
    points = [(30.27, -97.74), (35.22, -80.84), (39.74, -104.99)]
    encoded = staticmap_mod.encode_polyline(points)
    assert staticmap_mod.decode_polyline(encoded) == [
        (round(a, 5), round(b, 5)) for a, b in points]


def test_shrink_polyline_passes_short_through_and_resamples_long():
    short = "abcde"
    assert staticmap_mod.shrink_polyline(short, max_chars=100) == short
    assert staticmap_mod.shrink_polyline("", max_chars=100) == ""
    # long synthetic polyline: resampled under the cap, endpoints kept
    points = [(30.0 + i * 0.01, -100.0 + i * 0.01) for i in range(4000)]
    long_encoded = staticmap_mod.encode_polyline(points)
    assert len(long_encoded) > 1000
    shrunk = staticmap_mod.shrink_polyline(long_encoded, max_chars=600)
    assert len(shrunk) <= 700  # resampled vertices ≈ max_chars // 6
    sampled = staticmap_mod.decode_polyline(shrunk)
    assert sampled[0] == (round(points[0][0], 5), round(points[0][1], 5))
    # endpoint preserved within the 1e5 encoding precision
    assert abs(sampled[-1][0] - points[-1][0]) < 1e-5
    assert abs(sampled[-1][1] - points[-1][1]) < 1e-5


def test_fetch_static_map_png_ok_and_non_png_raises(monkeypatch):
    class FakeResp:
        def __init__(self, status, content, ctype="image/png"):
            self.status_code = status
            self.content = content
            self.headers = {"content-type": ctype}
            self.text = content[:200].decode("latin-1", "replace")

    responses = []

    class FakeClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return responses.pop(0)

    monkeypatch.setattr(staticmap_mod.httpx, "Client", FakeClient)

    responses.append(FakeResp(200, PNG_BYTES))
    assert staticmap_mod.fetch_static_map("http://x") == PNG_BYTES

    responses.append(FakeResp(200, b"<html>gateway error</html>",
                              ctype="text/html"))
    with pytest.raises(GoogleApiError):
        staticmap_mod.fetch_static_map("http://x")

    responses.append(FakeResp(403, b"{}"))
    with pytest.raises(GoogleApiError):
        staticmap_mod.fetch_static_map("http://x")


# ---------------------------------------------------------------------------
# render_map tool flow (fake ledger + monkeypatched Google seams)
# ---------------------------------------------------------------------------


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.executed = []

    def execute(self, sql, args=None):
        self.executed.append((sql, args))

    def fetchone(self):
        batch = self.conn.batches.pop(0) if self.conn.batches else []
        return batch[0] if batch else None

    def fetchall(self):
        return self.conn.batches.pop(0) if self.conn.batches else []

    def close(self):
        pass


class FakeConn:
    def __init__(self, results=None):
        self.batches = [list(b) for b in (results or [])]
        self.cursors = []
        self.commits = 0

    def cursor(self, dictionary=True):
        cur = FakeCursor(self)
        self.cursors.append(cur)
        return cur

    def commit(self):
        self.commits += 1

    def close(self):
        pass

    def inserts(self):
        return [(sql, args) for cur in self.cursors
                for sql, args in cur.executed if "INSERT" in sql]


@pytest.fixture()
def google_on(monkeypatch):
    """Fake a configured Google key + fake ledger + fake maps fetch."""
    cfg = server_mod.CONFIG
    saved = (cfg.google_maps_api_key,)
    object.__setattr__(cfg, "google_maps_api_key", "TESTKEY")
    monkeypatch.setattr(server_mod, "_open_ledger", lambda: _LEDGER_CONN[0])
    fetched = {}

    def fake_fetch(url, timeout_s=20.0):
        fetched["url"] = url
        return PNG_BYTES

    monkeypatch.setattr(staticmap_mod, "fetch_static_map", fake_fetch)

    def fake_geocode(url, headers, body, timeout_s=15.0):
        return {"places": [{"id": "g1",
                            "displayName": {"text": body["textQuery"]},
                            "formattedAddress": body["textQuery"],
                            "location": {"latitude": 30.27,
                                         "longitude": -97.74}}]}

    monkeypatch.setattr(places_mod, "_post_json", fake_geocode)
    try:
        yield fetched
    finally:
        object.__setattr__(cfg, "google_maps_api_key", saved[0])


_LEDGER_CONN = [None]


def test_render_map_coords_stops_writes_png_and_ledgers_call(google_on,
                                                             monkeypatch):
    # default maps dir (/data/roadtrip/maps) — writable inside the test
    # container; exercises the real host-path mapping
    _LEDGER_CONN[0] = FakeConn()
    out = server_mod.render_map(STOPS, polyline="poly-abc", user="chuck")
    assert out["status"] == "ok"
    assert out["delivery"] == "path"
    assert out["png_bytes"] == len(PNG_BYTES)
    assert [s["label"] for s in out["stops"]] == [1, 2, 3]
    assert out["polyline"] is True
    # PNG on disk under the maps dir, decodes as PNG
    assert "/data/roadtrip/maps/" in out["png_path"]
    assert open(out["png_path"], "rb").read() == PNG_BYTES
    # host view of the already-mounted volume (no new compose mount)
    assert out["host_path"] == \
        "/home/chuck/data/roadtrip" + out["png_path"][len("/data/roadtrip"):]
    # static map URL carries numbered labels + enc: path
    qs = parse_qs(urlparse(google_on["url"]).query)
    assert qs["path"] == ["enc:poly-abc"]
    assert "label:3" in qs["markers"][0]
    # ledger: one staticmap row at the rate-card price, no geocodes
    # (coords resolve free)
    inserts = _LEDGER_CONN[0].inserts()
    assert ("unknown", "render_map", "staticmap", 0.002, 0) in \
        [args for _, args in inserts]


def test_render_map_address_stops_geocode_with_ledger_rows(google_on,
                                                           tmp_path,
                                                           monkeypatch):
    monkeypatch.setenv("ROADTRIP_MAPS_DIR", str(tmp_path))
    _LEDGER_CONN[0] = FakeConn()
    out = server_mod.render_map(["Austin, TX", "30.27,-97.74"])
    assert out["status"] == "ok"
    inserts = _LEDGER_CONN[0].inserts()
    # one places_geocode row for the ADDRESS stop only ("lat,lng" is free)
    geocodes = [args for _, args in inserts if args[2] == "places_geocode"]
    assert geocodes == [("unknown", "render_map", "places_geocode",
                         server_mod.CONFIG.cost_places_text_usd, 0)]
    assert out["stops"][0]["name"] == "Austin, TX"


def test_render_map_budget_exceeded_refuses_before_calling(google_on,
                                                           monkeypatch):
    monkeypatch.setattr(usage, "budget_status",
                        lambda conn, table, alias, **kw:
                        {"status": "exceeded", "spend_usd": 250.0,
                         "cap_usd": 200.0, "pct_of_cap": 1.25})
    called = {"n": 0}
    orig_fetch = staticmap_mod.fetch_static_map

    def counting_fetch(url, timeout_s=20.0):
        called["n"] += 1
        return orig_fetch(url)

    monkeypatch.setattr(staticmap_mod, "fetch_static_map", counting_fetch)
    _LEDGER_CONN[0] = FakeConn()
    out = server_mod.render_map(STOPS)
    assert out["status"] == "BUDGET_EXCEEDED"
    assert called["n"] == 0


def test_render_map_image_block_option(google_on, tmp_path, monkeypatch):
    from mcp.types import ImageContent, TextContent
    monkeypatch.setenv("ROADTRIP_MAPS_DIR", str(tmp_path))
    _LEDGER_CONN[0] = FakeConn()
    out = server_mod.render_map(STOPS, include_image_block=True)
    assert isinstance(out, list)
    assert isinstance(out[0], TextContent)
    assert isinstance(out[1], ImageContent)
    import base64
    assert base64.b64decode(out[1].data) == PNG_BYTES
    assert out[1].mimeType == "image/png"


def test_render_map_empty_stops_error(google_on):
    _LEDGER_CONN[0] = FakeConn()
    out = server_mod.render_map([])
    assert out["status"] == "ERROR"


def test_render_map_registered_and_no_stub_left():
    names = {t.name for t in server_mod.mcp._tool_manager.list_tools()}
    assert "render_map" in names
    assert "apple_maps_links" in names
    # Phase 1–3 surface complete; EV tools still parked/absent
    for name in ("get_route", "plan_trip_days", "distance_matrix",
                 "search_hotels", "search_pois", "place_details",
                 "usage_report", "ping"):
        assert name in names
    assert "plan_ev_route" not in names
    assert "search_chargers" not in names