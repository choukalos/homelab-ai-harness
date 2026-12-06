"""Phase-2 unit tests: leg-splitting math (exact-fit day, zero-buffer
edge), deep-link encoding round trips, Places field-mask/request building
+ caps + rating filter, memory prefs parsing + degradation, EV-tools
absence. NO network — every HTTP seam is monkeypatched."""

from urllib.parse import parse_qs, urlparse

import pytest

import links
import memory_client
import planner
from google import GoogleApiError
from google import places as places_mod


# ---------------------------------------------------------------------------
# Leg-splitting math (todo doc §5: exact-fit day, zero-buffer edge)
# ---------------------------------------------------------------------------

STOPS = [
    {"name": "Austin, TX", "latitude": 30.27, "longitude": -97.74},
    {"name": "Amarillo, TX", "latitude": 35.22, "longitude": -80.84},
    {"name": "Denver, CO", "latitude": 39.74, "longitude": -104.99},
]


def test_split_exact_fit_day():
    """A day's legs summing to EXACTLY the limit fit that day (<=)."""
    plan = planner.split_trip(
        STOPS, [300.0, 200.0], [300.0, 200.0],  # 500 total = limit
        max_miles_per_day=500, max_hours_per_day=100)
    assert len(plan["days"]) == 1
    assert plan["days"][0]["miles"] == 500.0
    assert plan["days"][0]["over_limit"] is False


def test_split_zero_buffer_edge():
    """One mile over the limit starts a NEW day — zero buffer."""
    plan = planner.split_trip(
        STOPS, [300.0, 201.0], [300.0, 201.0],
        max_miles_per_day=500, max_hours_per_day=100)
    assert len(plan["days"]) == 2
    assert plan["days"][0]["miles"] == 300.0
    assert plan["days"][1]["miles"] == 201.0


def test_split_hour_limit_forces_extra_day():
    """Hours can force MORE days than miles would."""
    plan = planner.split_trip(
        STOPS, [300.0, 200.0], [600.0, 100.0],  # 500 mi fits, 700min>600
        max_miles_per_day=500, max_hours_per_day=10)
    assert len(plan["days"]) == 2


def test_split_single_leg_over_limit_flagged():
    """A leg longer than the daily limit becomes its own flagged day."""
    plan = planner.split_trip(
        STOPS, [700.0, 100.0], [700.0, 100.0],
        max_miles_per_day=500, max_hours_per_day=100)
    assert len(plan["days"]) == 2
    assert plan["days"][0]["over_limit"] is True
    assert plan["days"][1]["over_limit"] is False


def test_split_dates_and_overnight_stops():
    plan = planner.split_trip(
        STOPS, [300.0, 400.0], [300.0, 400.0],
        max_miles_per_day=500, max_hours_per_day=100,
        start_date="2026-12-10")
    assert [d["date"] for d in plan["days"]] == ["2026-12-10", "2026-12-11"]
    stops = plan["overnight_stops"]
    assert len(stops) == 1  # final destination is not an overnight stop
    assert stops[0]["city"] == "Amarillo, TX"
    assert stops[0]["check_in"] == "2026-12-10"
    assert stops[0]["check_out"] == "2026-12-11"
    assert plan["totals"]["miles"] == 700.0
    assert plan["totals"]["days"] == 2


def test_split_length_mismatch_raises():
    with pytest.raises(ValueError):
        planner.split_trip(STOPS, [300.0], [300.0], 500, 100)


# ---------------------------------------------------------------------------
# Deep links: encoding round trip
# ---------------------------------------------------------------------------


def test_apple_maps_links_round_trip():
    origin = "Main St & 5th, Austin, TX"
    dest = "1600 Pennsylvania Ave NW, Washington, DC"
    wps = ["Oklahoma City, OK", "St. Louis, MO"]
    out = links.build_apple_maps_links(origin, dest, wps)

    route = out["maps"]["route"]
    assert route.startswith("maps://?")
    qs = parse_qs(urlparse(route).query)
    assert qs["saddr"] == [origin]
    assert qs["daddr"] == [dest]
    assert qs["dirflg"] == ["d"]
    # no raw spaces survive unencoded in the link; '&' in addresses is
    # percent-encoded
    assert " " not in route
    assert "%26" in route  # 'Main St & 5th' → %26

    stops = out["maps"]["stops"]
    assert [s["stop"] for s in stops] == [origin, *wps, dest]
    for s in stops:
        q = parse_qs(urlparse(s["link"]).query)
        assert q["q"] == [s["stop"]]  # decodes back to the original
    # https equivalent present and encodes identically
    https_route = out["https"]["route"]
    assert https_route.startswith("https://maps.apple.com/?saddr=")
    assert parse_qs(urlparse(https_route).query)["saddr"] == [origin]


def test_apple_maps_links_no_waypoints():
    out = links.build_apple_maps_links("A", "B")
    assert len(out["maps"]["stops"]) == 2  # origin + destination


# ---------------------------------------------------------------------------
# Places: field masks, request building, caps, rating filter
# ---------------------------------------------------------------------------


def test_search_text_sends_field_mask_and_page_size(monkeypatch):
    captured = {}

    def fake_post(url, headers, body, timeout_s=15.0):
        captured.update(url=url, headers=headers, body=body)
        return {"places": [{"id": "p1",
                            "displayName": {"text": "Hilton"},
                            "formattedAddress": "1 Main St",
                            "location": {"latitude": 1.0, "longitude": 2.0},
                            "rating": 4.5, "userRatingCount": 100,
                            "priceLevel": "PRICE_LEVEL_MODERATE"}]}

    monkeypatch.setattr(places_mod, "_post_json", fake_post)
    out = places_mod.search_hotels("Denver, CO", min_rating=4.0,
                                   max_results=20, api_key="K")
    assert captured["headers"]["X-Goog-FieldMask"]  # required on every call
    assert "places.rating" in captured["headers"]["X-Goog-FieldMask"]
    assert captured["body"]["textQuery"] == "hotels in Denver, CO"
    assert captured["body"]["pageSize"] == 20
    assert out["returned"] == 1
    assert out["hotels"][0]["price_level"] == "PRICE_LEVEL_MODERATE"


def test_search_hotels_rating_filter_and_cap(monkeypatch):
    rows = [{"id": f"h{i}", "displayName": {"text": f"H{i}"},
             "formattedAddress": "", "location": {},
             "rating": 3.5 if i % 2 else 4.5}
            for i in range(30)]

    def fake_post(url, headers, body, timeout_s=15.0):
        return {"places": rows}

    monkeypatch.setattr(places_mod, "_post_json", fake_post)
    out = places_mod.search_hotels("X", min_rating=4.0)
    assert all(h["rating"] >= 4.0 for h in out["hotels"])
    assert len(out["hotels"]) <= 20  # hard cap
    assert out["cap"] == 20


def test_search_hotels_cap_clamped(monkeypatch):
    captured = {}

    def fake_post(url, headers, body, timeout_s=15.0):
        captured["body"] = body
        return {"places": []}

    monkeypatch.setattr(places_mod, "_post_json", fake_post)
    places_mod.search_hotels("X", max_results=99)
    assert captured["body"]["pageSize"] == 20


def test_search_pois_request_building_and_cap(monkeypatch):
    captured = {}

    def fake_post(url, headers, body, timeout_s=15.0):
        captured.update(url=url, headers=headers, body=body)
        return {"places": [{"id": f"p{i}", "displayName": {"text": f"P{i}"},
                            "location": {"latitude": 0, "longitude": 0},
                            "rating": 4.2} for i in range(30)]}

    monkeypatch.setattr(places_mod, "_post_json", fake_post)
    out = places_mod.search_pois(35.2, -80.8, category="family",
                                 radius_km=5, max_results=50)
    assert captured["url"].endswith("places:searchNearby")
    assert captured["headers"]["X-Goog-FieldMask"]
    assert captured["body"]["includedTypes"] == \
        ["amusement_park", "zoo", "museum"]  # family category mapping
    circle = captured["body"]["locationRestriction"]["circle"]
    assert circle["radius"] == 5000.0
    assert circle["center"] == {"latitude": 35.2, "longitude": -80.8}
    assert len(out["pois"]) == 20  # hard cap even though 30 came back
    assert out["cap"] == 20


def test_place_details_uses_unprefixed_field_mask_and_get(monkeypatch):
    captured = {}

    def fake_get(url, headers, timeout_s=15.0):
        captured.update(url=url, headers=headers)
        return {"id": "abc", "displayName": {"text": "Place"},
                "rating": 4.6, "regularOpeningHours": {
                    "weekdayText": ["Monday: 9-5"]},
                "reviews": [{"rating": 5,
                             "originalText": {"text": "great"},
                             "authorAttribution": {"displayName": "chuck"}}],
                "photos": [{"name": "places/abc/photos/1"}]}

    monkeypatch.setattr(places_mod, "_get_json", fake_get)
    out = places_mod.place_details("abc", api_key="K")
    assert captured["url"].endswith("/v1/places/abc")
    mask = captured["headers"]["X-Goog-FieldMask"]
    assert mask and not mask.startswith("places.")  # details mask is unprefixed
    assert "regularOpeningHours" in mask and "reviews" in mask
    detail = out["detail"]
    assert detail["opening_hours"] == ["Monday: 9-5"]
    assert detail["top_reviews"][0]["text"] == "great"
    assert detail["photo_names"] == ["places/abc/photos/1"]
    assert out["cap"] == 1  # details cap: 1 place per call


def test_place_details_empty_id_raises():
    with pytest.raises(GoogleApiError):
        places_mod.place_details("")


# ---------------------------------------------------------------------------
# Memory prefs: parsing + degradation (missing-prefs path, todo doc §5)
# ---------------------------------------------------------------------------


def test_parse_prefs_json_memory():
    mem = [{'text': 'User prefs: {"max_miles_per_day": 600, '
                    '"max_driving_hours_per_day": 10, '
                    '"hotel_min_stars": 3, "vehicle": "sedan-ice"}'}]
    prefs = memory_client.parse_prefs(mem)
    assert prefs["max_miles_per_day"] == 600
    assert prefs["max_driving_hours_per_day"] == 10
    assert prefs["hotel_min_stars"] == 3
    assert prefs["vehicle"] == "sedan-ice"


def test_parse_prefs_plain_text_memories():
    mem = ["chuck drives up to 600 miles per day",
           "chuck's max driving hours per day is 10",
           "hotel minimum rating is 4 stars"]
    prefs = memory_client.parse_prefs(mem)
    assert prefs["max_miles_per_day"] == 600
    assert prefs["max_driving_hours_per_day"] == 10
    assert prefs["hotel_min_stars"] == 4


def test_load_prefs_from_memory_seam():
    def seam(tool, args, auth=None, timeout_s=12.0):
        assert tool == "memory_search"
        assert "roadtrip/preferences" in args["query"]
        return {"memories": [{"text": '{"max_miles_per_day": 550}'}]}

    out = memory_client.load_prefs(user="chuck", seam=seam)
    assert out["source"] == "memory"
    assert out["prefs"]["max_miles_per_day"] == 550
    assert out["note"] is None
    # defaults merged for keys the memory didn't specify
    assert out["prefs"]["max_driving_hours_per_day"] == \
        memory_client.DEFAULT_PREFS["max_driving_hours_per_day"]


def test_load_prefs_memory_failure_degrades_with_note():
    def boom(tool, args, auth=None, timeout_s=12.0):
        raise memory_client.MemoryUnavailable("connection refused")

    out = memory_client.load_prefs(user="chuck", seam=boom)
    assert out["source"] == "defaults"
    assert out["prefs"]["max_miles_per_day"] == \
        memory_client.DEFAULT_PREFS["max_miles_per_day"]
    assert out["note"] and "unavailable" in out["note"]


def test_load_prefs_no_hits_degrades_with_note():
    out = memory_client.load_prefs(user="nobody",
                                   seam=lambda *a, **k: {"memories": []})
    assert out["source"] == "defaults"
    assert out["note"] and "no roadtrip preferences" in out["note"]


# ---------------------------------------------------------------------------
# Parked EV tools must stay absent (also asserted in test_phase0)
# ---------------------------------------------------------------------------


def test_ev_tools_absent_phase2():
    import server as server_mod
    names = {t.name for t in server_mod.mcp._tool_manager.list_tools()}
    assert "plan_ev_route" not in names
    assert "search_chargers" not in names
    # Phase 2 surface registered
    for name in ("plan_trip_days", "search_hotels", "search_pois",
                 "place_details", "apple_maps_links"):
        assert name in names