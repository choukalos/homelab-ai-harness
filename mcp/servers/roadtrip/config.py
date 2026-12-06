"""Roadtrip config — env-driven (homelab .env is the source).

Phase 0 contract (same as office_admin): the server always starts; missing
config surfaces per-tool as structured UNAVAILABLE — fail-closed, never a
fallback. Phase 1 adds the Google Maps client + MySQL ledger wiring.

DB (locked decision 2026-12-06): tables live in the existing `homelab`
MySQL DB (user `ai`, bare-metal Thor) — reuse AI_DB_* env from .env;
backups already cover the schema (scripts/backup-hosts/thor.json).
NOTE: connect via MYSQL_DB_HOST IP — thor.local resolves IPv6-only from
containers (mcp_mysql idiom).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    # --- Google Maps Platform (phases 1–3) ----------------------------------
    google_maps_api_key: str = field(
        default_factory=lambda: _env("GOOGLE_MAPS_API_KEY"))

    # --- MySQL (route cache + usage ledger; homelab DB) -----------------------
    mysql_host: str = field(
        default_factory=lambda: _env("MYSQL_DB_HOST", "192.168.4.54"))
    mysql_port: int = field(default_factory=lambda: _env_int("MYSQL_DB_PORT", 3306))
    mysql_user: str = field(default_factory=lambda: _env("AI_DB_USER"))
    mysql_password: str = field(default_factory=lambda: _env("AI_DB_PASS"))
    mysql_database: str = field(default_factory=lambda: _env("AI_DB_NAME", "homelab"))

    # --- budget guard (requirements §7; cap reset 2026-12-06 by chuck) -------
    # ONE Google Cloud key serves the whole family, so the guard is GLOBAL
    # (month-to-date spend across all callers) vs the key's hard budget cap.
    # Chuck set the Google Cloud budget to $50/mo with an email alert at $35;
    # warn_threshold 0.7 mirrors that ($35). If a second key/project ever
    # lands (son), revisit per-key scoping.
    monthly_cap_usd: float = field(
        default_factory=lambda: float(_env("ROADTRIP_MONTHLY_CAP_USD", "50")))
    warn_threshold: float = 0.7  # 70% ($35) -> warn in tool output

    # --- rate card (est_cost_usd per call; requirements §1 — refresh with the
    # live pricing page when Phase 1 lands) -------------------------------------
    cost_directions_usd: float = 0.005
    cost_distance_matrix_usd: float = 0.007
    cost_places_text_usd: float = 0.017
    cost_staticmap_usd: float = 0.002

    # --- tables (roadtrip_ prefix, checked-in SQL in migrations/) --------------
    route_cache_table: str = "roadtrip_route_cache"
    usage_table: str = "roadtrip_usage"

    # --- memory namespace (user prefs via mcp_memory / skill-runner) -----------
    prefs_namespace: str = "roadtrip/preferences"

    # --- maps output (Phase 3) --------------------------------------------------
    # Rendered PNGs land in a subdir of the ALREADY-mounted host dir
    # /home/chuck/data/roadtrip (compose mounts it at /data/roadtrip) —
    # no new compose volume. host_data_dir is the host-side view, reported
    # back in tool output so agents can surface the file.
    maps_dir: str = field(
        default_factory=lambda: _env("ROADTRIP_MAPS_DIR", "/data/roadtrip/maps"))
    host_data_dir: str = field(
        default_factory=lambda: _env("ROADTRIP_HOST_DATA_DIR",
                                     "/home/chuck/data/roadtrip"))

    # --- metrics (prometheus textfile; node-exporter scrapes the security dir) --
    # Canonical drop dir + the node-exporter scrape dir, as mounted inside this
    # container (compose/compose.mcp.yml). See metrics.py for why the writer
    # drops a copy in both instead of a symlink.
    metrics_dir: str = field(
        default_factory=lambda: _env("ROADTRIP_METRICS_DIR", "/data/roadtrip/metrics"))
    security_metrics_dir: str = field(
        default_factory=lambda: _env("ROADTRIP_SECURITY_METRICS_DIR", "/data/security-metrics"))
    metrics_filename: str = "roadtrip.prom"

    def google_ready(self) -> bool:
        return bool(self.google_maps_api_key)

    def mysql_ready(self) -> bool:
        return bool(self.mysql_user and self.mysql_password and self.mysql_database)

    def missing(self) -> list[str]:
        out = []
        if not self.google_maps_api_key:
            out.append("GOOGLE_MAPS_API_KEY")
        if not self.mysql_user:
            out.append("AI_DB_USER")
        if not self.mysql_password:
            out.append("AI_DB_PASS")
        return out


CONFIG = Config()