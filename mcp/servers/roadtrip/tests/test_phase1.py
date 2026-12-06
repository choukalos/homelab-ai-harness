"""Phase-1 unit tests: cache keying + hit path, budget guard thresholds
(fake near-cap / over-cap ledger rows), ledger rows, Google client
request-building + parsing, prom rendering. NO network — the HTTP seam
(_get_json) and the DB connection are monkeypatched/faked."""

import hashlib
import json

import pytest

import cache
import metrics
import usage
from config import Config
from google import GoogleApiError
from google import directions as directions_mod
from google import distance_matrix as matrix_mod
from google import places as places_mod
from google.directions import parse_routes
from google.distance_matrix import parse_matrix
from google.places import geocode_text


# ---------------------------------------------------------------------------
# Fake MySQL plumbing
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
    """Results are batches: one list of rows consumed per fetch
    (fetchone or fetchall), so a single cursor can serve several queries.
    A single list of dict rows is treated as one batch; flat non-dict
    rows (e.g. [(12.5,)]) become one batch per row."""

    def __init__(self, results=None):
        results = list(results or [])
        if results and isinstance(results[0], dict):
            self.batches = [results]
        elif results and not any(isinstance(r, (list, tuple)) for r in results):
            self.batches = [[r] for r in results]
        else:
            self.batches = [list(b) for b in results]
        self.cursors = []
        self.commits = 0
        self.closed = False

    def cursor(self, dictionary=True):
        cur = FakeCursor(self)
        self.cursors.append(cur)
        return cur

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True

    def all_sql(self):
        return "\n".join(sql for cur in self.cursors for sql, _ in cur.executed)

    def last_args(self):
        for cur in reversed(self.cursors):
            for _, args in reversed(cur.executed):
                if args is not None:
                    return args
        return None


# ---------------------------------------------------------------------------
# Cache keying + hit path
# ---------------------------------------------------------------------------


def test_cache_key_deterministic_and_input_sensitive():
    a = cache.cache_key("key-abc", "Austin, TX", "Denver, CO", ["Amarillo, TX"], "sedan-ice")
    b = cache.cache_key("key-abc", "Austin, TX", "Denver, CO", ["Amarillo, TX"], "sedan-ice")
    assert a == b
    assert len(a) == 64 and all(c in "0123456789abcdef" for c in a)
    # each key component must change the key
    assert a != cache.cache_key("key-xyz", "Austin, TX", "Denver, CO", ["Amarillo, TX"], "sedan-ice")
    assert a != cache.cache_key("key-abc", "Austin, TX", "Denver, CO", [], "sedan-ice")
    assert a != cache.cache_key("key-abc", "Austin, TX", "Denver, CO", ["Amarillo, TX"], "ev-x")
    assert a != hashlib.sha256(b"").hexdigest()  # not a raw/empty hash
    assert "Austin" not in a and "key-abc" not in a  # raw inputs never in key


def test_cache_lookup_hit_parses_json_str_and_bytes():
    conn = FakeConn([{"response": json.dumps({"distance": "940 mi"}),
                      "polyline": "abc polyline"}])
    hit = cache.cache_lookup(conn, "roadtrip_route_cache", "k" * 64)
    assert hit == {"response": {"distance": "940 mi"}, "polyline": "abc polyline"}


def test_cache_lookup_miss_returns_none():
    conn = FakeConn([])
    assert cache.cache_lookup(conn, "roadtrip_route_cache", "k" * 64) is None


def test_cache_store_write_through_payload():
    conn = FakeConn()
    cache.cache_store(conn, "roadtrip_route_cache", "k" * 64, "key-abc",
                      "Austin, TX", "Denver, CO", ["Amarillo, TX"], "",
                      {"distance": "940 mi"}, "poly-xyz")
    assert "INSERT INTO roadtrip_route_cache" in conn.all_sql()
    assert "ON DUPLICATE KEY UPDATE" in conn.all_sql()
    args = conn.last_args()
    assert args[0] == "k" * 64 and args[1] == "key-abc"
    assert json.loads(args[6]) == {"distance": "940 mi"}
    assert args[7] == "poly-xyz"
    assert conn.commits == 1


# ---------------------------------------------------------------------------
# Budget guard: GLOBAL spend vs the shared-key cap — 0.7 warn / 1.0 refuse
# (2026-12-06: $50 cap, $35 warn — one Google key for the whole family)
# ---------------------------------------------------------------------------


def _budget(monkeypatch, spend, cap=50.0):
    monkeypatch.setattr(usage, "month_spend",
                        lambda conn, table, alias=None: spend)
    out = usage.budget_status(FakeConn(), "roadtrip_usage", "key-abc",
                              cap_usd=cap)
    # global check: the spend query must NOT filter by caller
    return out


def test_budget_ok_below_warn(monkeypatch):
    out = _budget(monkeypatch, 34.9)  # 69.8% — under the 70% line
    assert out["status"] == "ok"


def test_budget_warning_at_70_percent(monkeypatch):
    out = _budget(monkeypatch, 35.0)  # exactly 70% ($35 of $50) → warning
    assert out["status"] == "warning"
    assert out["pct_of_cap"] == 0.7
    assert out["caller"] == "key-abc"  # carried for context, not scoped


def test_budget_exceeded_at_100_percent(monkeypatch):
    out = _budget(monkeypatch, 50.0)  # exactly the cap → refuse
    assert out["status"] == "exceeded"
    out = _budget(monkeypatch, 62.5)  # over cap
    assert out["status"] == "exceeded"


def test_budget_spend_query_filters_by_alias_and_month():
    conn = FakeConn([[(12.5,)]])
    spend = usage.month_spend(conn, "roadtrip_usage", "key-abc")
    assert spend == 12.5
    sql, args = conn.cursors[0].executed[0]
    assert "SUM(est_cost_usd)" in sql and "created_at >=" in sql
    assert args[1] == "key-abc"


def test_log_call_paid_and_cache_hit_rows():
    conn = FakeConn()
    usage.log_call(conn, "roadtrip_usage", "key-abc", "get_route",
                   "directions", 0.005)
    usage.log_call(conn, "roadtrip_usage", "key-abc", "get_route",
                   "cache_hit", 0.0, cache_hit=True)
    inserts = [cur.executed[0] for cur in conn.cursors]
    assert "INSERT INTO roadtrip_usage" in inserts[0][0]
    assert inserts[0][1] == ("key-abc", "get_route", "directions", 0.005, 0)
    # cache-hit row: $0 + cache_hit flag (google_api "cache_hit")
    assert inserts[1][1] == ("key-abc", "get_route", "cache_hit", 0.0, 1)
    assert conn.commits == 2


def test_usage_report_totals_and_headroom():
    conn = FakeConn([
        # by_caller rows
        [{"bucket": "key-aaa", "calls": 3, "spend_usd": 0.015, "cache_hits": 1},
         {"bucket": "key-bbb", "calls": 1, "spend_usd": 0.005, "cache_hits": 0}],
        # by_api rows
        [{"bucket": "directions", "calls": 3, "spend_usd": 0.015, "cache_hits": 1},
         {"bucket": "cache_hit", "calls": 1, "spend_usd": 0.0, "cache_hits": 1}],
    ])
    report = usage.usage_report(conn, "roadtrip_usage", cap_usd=200.0)
    assert report["total_spend_usd"] == 0.02
    assert report["headroom_usd"] == pytest.approx(199.98)
    assert report["by_caller"][0]["bucket"] == "key-aaa"
    assert report["by_api"][0]["bucket"] == "directions"
    # this_caller omitted when no alias
    assert "this_caller" not in report


# ---------------------------------------------------------------------------
# Google clients: request building + parsing (no network)
# ---------------------------------------------------------------------------

ROUTES_OK = {
    "routes": [{
        "distanceMeters": 1465626,
        "duration": "50064s",
        "legs": [
            {"distanceMeters": 700000, "duration": "24000s"},
            {"distanceMeters": 765626, "duration": "26064s"},
        ],
        "polyline": {"encodedPolyline": "poly-abc"},
    }],
}


def test_parse_routes_ok():
    out = parse_routes(ROUTES_OK)
    assert out["distance_m"] == 1465626
    assert out["distance_km"] == 1465.6
    assert out["duration_s"] == 50064
    assert out["duration_min"] == 834
    assert out["overview_polyline"] == "poly-abc"
    assert len(out["legs"]) == 2
    assert out["legs"][0]["distance_km"] == 700.0


def test_parse_routes_empty_raises():
    with pytest.raises(GoogleApiError):
        parse_routes({"routes": []})


def test_get_route_body_and_seam(monkeypatch):
    captured = {}

    def fake_post_json(url, headers, body, timeout_s=20.0):
        captured["url"], captured["headers"] = url, headers
        captured["body"] = body
        return ROUTES_OK

    monkeypatch.setattr(directions_mod, "_post_json", fake_post_json)
    out = directions_mod.get_route(
        {"latitude": 30.27, "longitude": -97.74},
        {"latitude": 39.74, "longitude": -104.99},
        intermediates=[{"latitude": 35.22, "longitude": -80.84}],
        avoid_tolls=True, api_key="TESTKEY")
    assert captured["url"].endswith("directions/v2:computeRoutes")
    assert captured["headers"]["X-Goog-FieldMask"]  # FieldMask required
    assert captured["body"]["origin"]["location"]["latLng"]["latitude"] == 30.27
    assert captured["body"]["intermediates"][0]["location"]["latLng"]["longitude"] == -80.84
    assert captured["body"]["routeModifiers"]["avoidTolls"] is True
    assert out["overview_polyline"] == "poly-abc"


def test_post_json_raises_on_http_error(monkeypatch):
    class FakeResp:
        status_code = 400
        text = '{"error": {"code": 400, "message": "bad payload"}}'

        def json(self):
            return {"error": {"code": 400, "message": "bad payload"}}

    class FakeClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers=None, json=None):
            return FakeResp()

    monkeypatch.setattr(directions_mod.httpx, "Client", FakeClient)
    with pytest.raises(GoogleApiError) as exc_info:
        directions_mod._post_json("http://x", {}, {})
    assert "bad payload" in str(exc_info.value)


MATRIX_CELLS = [
    {"originIndex": 0, "destinationIndex": 0, "condition": "ROUTE_EXISTS",
     "distanceMeters": 1465628, "duration": "50065s"},
    {"originIndex": 1, "destinationIndex": 0, "condition": "ROUTE_EXISTS",
     "distanceMeters": 2516106, "duration": "84468s"},
]


def test_parse_matrix_rebuilds_grid():
    out = parse_matrix(MATRIX_CELLS)
    assert len(out["rows"]) == 2 and len(out["rows"][0]) == 1
    cell = out["rows"][0][0]
    assert cell["status"] == "OK"
    assert cell["distance_km"] == 1465.6
    assert cell["duration_min"] == 834


def test_parse_matrix_empty_raises():
    with pytest.raises(GoogleApiError):
        parse_matrix([])


def test_get_distance_matrix_body_and_seam(monkeypatch):
    captured = {}

    def fake_post_json(url, headers, body, timeout_s=25.0):
        captured["url"], captured["headers"], captured["body"] = url, headers, body
        return MATRIX_CELLS

    monkeypatch.setattr(matrix_mod, "_post_json", fake_post_json)
    out = matrix_mod.get_distance_matrix(
        [{"latitude": 30.27, "longitude": -97.74}],
        [{"latitude": 39.74, "longitude": -104.99}], api_key="TESTKEY")
    assert captured["url"].endswith("distanceMatrix/v2:computeRouteMatrix")
    assert captured["headers"]["X-Goog-FieldMask"]
    assert captured["body"]["travelMode"] == "DRIVE"
    assert out["rows"][1][0]["distance_km"] == 2516.1


def test_geocode_text_coordinate_passthrough():
    out = geocode_text("30.2672, -97.7431")
    assert out == {"latitude": 30.2672, "longitude": -97.7431,
                   "name": "30.2672, -97.7431"}


def test_geocode_text_uses_places_search_and_field_mask(monkeypatch):
    captured = {}

    def fake_post_json(url, headers, body, timeout_s=15.0):
        captured["url"], captured["headers"], captured["body"] = url, headers, body
        return {"places": [{"id": "p1",
                            "displayName": {"text": "Austin, TX, USA"},
                            "formattedAddress": "Austin, TX, USA",
                            "location": {"latitude": 30.267, "longitude": -97.743}}]}

    monkeypatch.setattr(places_mod, "_post_json", fake_post_json)
    out = geocode_text("Austin, TX", api_key="TESTKEY")
    assert captured["url"].endswith("places:searchText")
    assert captured["headers"]["X-Goog-FieldMask"]  # required on every call
    assert captured["body"] == {"textQuery": "Austin, TX"}
    assert out == {"latitude": 30.267, "longitude": -97.743, "name": "Austin, TX, USA"}


def test_geocode_text_zero_results_raises(monkeypatch):
    monkeypatch.setattr(places_mod, "_post_json",
                        lambda url, headers, body, timeout_s=15.0: {"places": []})
    with pytest.raises(GoogleApiError):
        geocode_text("Nowhere, ZZ")


# ---------------------------------------------------------------------------
# Metrics: render + atomic write
# ---------------------------------------------------------------------------


def test_render_prom_lines():
    agg = {"by_api": [{"google_api": "directions", "calls": 2, "spend_usd": 0.01},
                      {"google_api": "cache_hit", "calls": 1, "spend_usd": 0.0}],
           "by_api_caller": [
               {"google_api": "directions", "user": "key-abc", "calls": 2,
                "spend_usd": 0.01},
               {"google_api": "cache_hit", "user": "key-abc", "calls": 1,
                "spend_usd": 0.0}],
           "by_caller": [{"user": "key-abc", "spend_usd": 0.01}]}
    text = metrics.render_prom(agg)
    assert ('roadtrip_api_calls_total{google_api="directions",'
            'user="key-abc"} 2') in text
    assert 'roadtrip_est_cost_usd_month{user="key-abc"} 0.01' in text
    assert "# TYPE roadtrip_api_calls_total counter" in text


def test_write_prom_atomic_into_each_dir(tmp_path):
    conn = FakeConn([
        [{"google_api": "directions", "calls": 1, "spend_usd": 0.005}],
        [{"google_api": "directions", "user_key_alias": "key-abc",
          "calls": 1, "spend_usd": 0.005}],
        [{"user_key_alias": "key-abc", "spend_usd": 0.005}],
    ])
    dirs = (str(tmp_path / "a"), str(tmp_path / "b"))
    written = metrics.write_prom(conn, usage_table="roadtrip_usage",
                                 metrics_dirs=dirs)
    assert len(written) == 2
    for path in written:
        content = open(path).read()
        assert 'roadtrip_est_cost_usd_month{user="key-abc"}' in content
    # atomic writer leaves no tmp files behind
    for d in dirs:
        leftovers = [p for p in __import__("os").listdir(d)
                     if p.startswith(".roadtrip.prom.")]
        assert leftovers == []


# ---------------------------------------------------------------------------
# Caller alias: hashed, never the raw key
# ---------------------------------------------------------------------------


def test_caller_alias_hashed_and_unknown_fallback():
    import server as server_mod
    alias = server_mod.caller_alias_from_auth("Bearer sk-secret-litellm-key")
    assert alias.startswith("key-") and len(alias) == 16
    assert "sk-secret" not in alias
    assert alias == server_mod.caller_alias_from_auth("sk-secret-litellm-key")
    assert server_mod.caller_alias_from_auth("") == "unknown"
    assert server_mod.caller_alias_from_auth(None) == "unknown"


def test_config_metrics_dirs_default():
    c = Config()
    assert c.metrics_dir == "/data/roadtrip/metrics"
    assert c.security_metrics_dir == "/data/security-metrics"
    assert c.metrics_filename == "roadtrip.prom"