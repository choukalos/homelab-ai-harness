"""Phase-0 unit tests: config + tool stub contract."""

import importlib


def test_config_defaults(monkeypatch):
    for var in ("GOOGLE_MAPS_API_KEY",):
        monkeypatch.delenv(var, raising=False)
    from config import Config
    c = Config()
    assert not c.google_ready()
    assert "GOOGLE_MAPS_API_KEY" in c.missing()
    assert c.monthly_cap_usd == 200.0
    assert c.route_cache_table == "roadtrip_route_cache"
    assert c.usage_table == "roadtrip_usage"
    assert c.prefs_namespace == "roadtrip/preferences"


def test_ping_and_stub_shapes(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "")
    import config as config_mod
    importlib.reload(config_mod)
    import server as server_mod
    importlib.reload(server_mod)

    ping = server_mod.ping()
    assert ping["status"] == "ok"
    assert "GOOGLE_MAPS_API_KEY" in ping["missing_config"]

    for call in (
        lambda: server_mod.get_route("Austin, TX", " Denver, CO"),
        lambda: server_mod.plan_trip_days("Austin, TX", "Denver, CO", user="chuck"),
        lambda: server_mod.distance_matrix(["A"], ["B"]),
        lambda: server_mod.search_hotels(location="Amarillo, TX", user="chuck"),
        lambda: server_mod.search_pois(35.0, -101.0),
        lambda: server_mod.place_details("abc"),
        lambda: server_mod.render_map([{"lat": 1, "lng": 2}]),
        lambda: server_mod.usage_report(user="chuck"),
    ):
        out = call()
        assert out["status"] == "UNAVAILABLE"
        assert out["component"]

    # apple_maps_links is a FREE pure builder (Phase 2) — real even with
    # no config, no ledger row.
    links_out = server_mod.apple_maps_links("Austin, TX", "Denver, CO")
    assert links_out["status"] == "ok"
    assert links_out["maps"]["route"].startswith("maps://")


def test_ev_tools_absent():
    """Parked phase: EV tools must NOT be registered (requirements §5)."""
    import server as server_mod
    names = {t.name for t in server_mod.mcp._tool_manager.list_tools()}
    assert "plan_ev_route" not in names
    assert "search_chargers" not in names
    assert "get_route" in names and "usage_report" in names