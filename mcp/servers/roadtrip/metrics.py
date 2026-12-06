"""Prometheus textfile metrics writer (atomic: tmp + os.replace).

Exports (todo doc §Metrics):
  roadtrip_api_calls_total{google_api="...",user="..."}
                                               month-to-date call counter
                                               (user = caller key ALIAS)
  roadtrip_est_cost_usd_month{user="..."}      month-to-date est. spend
                                               (user = caller key ALIAS)

Drop-dir policy (compose/compose.mcp.yml mounts both):
  1. canonical:  $ROADTRIP_METRICS_DIR/roadtrip.prom
                 (host /home/chuck/data/roadtrip/metrics)
  2. scrape dir: $ROADTRIP_SECURITY_METRICS_DIR/roadtrip.prom
                 (host /home/chuck/data/security/metrics)

Why a copy and not a symlink into the scrape dir: node-exporter runs as
`nobody` and only bind-mounts the security metrics dir, so it cannot
follow a symlink whose target lives under /home/chuck (mode 0750) —
verified empirically 2026-12-06. Writing an identical atomic copy into
the scrape dir is equivalent for the textfile collector and stays within
the "metrics drop dir" scope (compose.monitoring.yml untouched).

All failures degrade to a logged warning — metrics must never break a
tool call.
"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime

import mysql.connector

import usage
from config import CONFIG

logger = logging.getLogger("mcp_roadtrip.metrics")

METRICS_FILENAME = "roadtrip.prom"


def _atomic_write(path: str, content: str) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".roadtrip.prom.",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        # mkstemp defaults to 0600 — node-exporter (nobody) must be able
        # to read the scraped file.
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def month_agg(conn, usage_table: str) -> dict:
    """Month-to-date {calls, spend_usd} per google_api + per caller alias."""
    month_start = datetime.now().replace(day=1, hour=0, minute=0,
                                         second=0, microsecond=0)
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            f"""SELECT google_api, COUNT(*) AS calls,
                       COALESCE(SUM(est_cost_usd), 0) AS spend_usd
                FROM {usage_table}
                WHERE created_at >= %s
                GROUP BY google_api""", (month_start,))
        by_api = [
            {"google_api": str(r["google_api"]), "calls": int(r["calls"]),
             "spend_usd": round(float(r["spend_usd"]), 6)}
            for r in cursor.fetchall()
        ]
        cursor.execute(
            f"""SELECT google_api, user_key_alias, COUNT(*) AS calls,
                       COALESCE(SUM(est_cost_usd), 0) AS spend_usd
                FROM {usage_table}
                WHERE created_at >= %s
                GROUP BY google_api, user_key_alias""", (month_start,))
        by_api_caller = [
            {"google_api": str(r["google_api"]),
             "user": str(r["user_key_alias"]),
             "calls": int(r["calls"]),
             "spend_usd": round(float(r["spend_usd"]), 6)}
            for r in cursor.fetchall()
        ]
        cursor.execute(
            f"""SELECT user_key_alias,
                       COALESCE(SUM(est_cost_usd), 0) AS spend_usd
                FROM {usage_table}
                WHERE created_at >= %s
                GROUP BY user_key_alias""", (month_start,))
        by_caller = [
            {"user": str(r["user_key_alias"]),
             "spend_usd": round(float(r["spend_usd"]), 6)}
            for r in cursor.fetchall()
        ]
    finally:
        cursor.close()
    return {"by_api": by_api, "by_api_caller": by_api_caller,
            "by_caller": by_caller}


def render_prom(agg: dict) -> str:
    lines = [
        "# HELP roadtrip_api_calls_total Month-to-date Google API calls by "
        "endpoint and caller (google_api=cache_hit counts served-from-cache "
        "calls; user = LiteLLM key alias).",
        "# TYPE roadtrip_api_calls_total counter",
    ]
    # (google_api, user) grain — the per-API totals are a sum over users.
    for row in sorted(agg.get("by_api_caller", []),
                      key=lambda r: (r["google_api"], r["user"])):
        lines.append(
            f'roadtrip_api_calls_total{{google_api="{row["google_api"]}",'
            f'user="{row["user"]}"}} {row["calls"]}')
    lines += [
        "# HELP roadtrip_est_cost_usd_month Month-to-date estimated Google "
        "Maps spend in USD per caller (user = LiteLLM key alias).",
        "# TYPE roadtrip_est_cost_usd_month gauge",
    ]
    for row in sorted(agg.get("by_caller", []), key=lambda r: r["user"]):
        lines.append(
            f'roadtrip_est_cost_usd_month{{user="{row["user"]}"}} '
            f'{row["spend_usd"]}')
    lines += [
        "# HELP roadtrip_est_spend_usd_month Month-to-date estimated Google "
        "Maps spend in USD per endpoint (google_api).",
        "# TYPE roadtrip_est_spend_usd_month gauge",
    ]
    for row in sorted(agg.get("by_api", []), key=lambda r: r["google_api"]):
        lines.append(
            f'roadtrip_est_spend_usd_month{{google_api="{row["google_api"]}"}} '
            f'{row["spend_usd"]}')
    return "\n".join(lines) + "\n"


def write_prom(conn=None, usage_table: str | None = None,
               metrics_dirs: tuple | None = None) -> list[str]:
    """Aggregate the ledger and atomically write roadtrip.prom into each
    metrics dir. Returns the paths written; never raises."""
    usage_table = usage_table or CONFIG.usage_table
    dirs = metrics_dirs or (CONFIG.metrics_dir, CONFIG.security_metrics_dir)
    try:
        if conn is None:
            conn = usage.get_connection()
            own_conn = True
        else:
            own_conn = False
        try:
            agg = month_agg(conn, usage_table)
        finally:
            if own_conn:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001 - best-effort close
                    pass
        content = render_prom(agg)
    except Exception as exc:  # noqa: BLE001 - metrics must never break calls
        logger.warning("metrics aggregation failed: %s", exc)
        return []
    written = []
    for directory in dirs:
        if not directory:
            continue
        path = os.path.join(directory, METRICS_FILENAME)
        try:
            _atomic_write(path, content)
            written.append(path)
        except OSError as exc:
            logger.warning("metrics write failed for %s: %s", path, exc)
    return written