"""roadtrip_usage ledger + budget guard + usage_report.

Paid-call contract (todo doc shared constraints): budget guard check →
cache lookup → API call → ledger row (cost + caller alias + user) →
cache write-through. Cache hits also get a ledger row with
est_cost_usd 0 and google_api "cache_hit".

Budget guard (requirements §7): monthly spend per caller (the LiteLLM
key ALIAS — never the raw key) vs the monthly cap; ≥80% → warning
status (caller embeds it in output); ≥100% → "exceeded" (caller refuses
paid calls with {"status": "BUDGET_EXCEEDED"}; cache reads and free
tools still served).

Schema: migrations/001_roadtrip_tables.sql (already applied).
"""

from __future__ import annotations

import logging
from datetime import datetime

import mysql.connector

from config import CONFIG

logger = logging.getLogger("mcp_roadtrip.usage")


def get_connection(cfg=None):
    """New MySQL connection (homelab DB, user `ai`). No read-only session
    here — the ledger writes; mcp_mysql's read-only idiom doesn't apply."""
    cfg = cfg or CONFIG
    return mysql.connector.connect(
        host=cfg.mysql_host,
        port=cfg.mysql_port,
        user=cfg.mysql_user,
        password=cfg.mysql_password,
        database=cfg.mysql_database,
        connect_timeout=10,
        autocommit=False,
    )


def _month_start() -> datetime:
    now = datetime.now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _scalar(conn, sql: str, args: tuple):
    cursor = conn.cursor()
    try:
        cursor.execute(sql, args)
        row = cursor.fetchone()
    finally:
        cursor.close()
    return row[0] if row else 0


def month_spend(conn, table: str, user_key_alias: str | None = None) -> float:
    """Month-to-date est_cost_usd (all callers, or one caller alias)."""
    sql = f"SELECT COALESCE(SUM(est_cost_usd), 0) FROM {table} WHERE created_at >= %s"
    args: tuple = (_month_start(),)
    if user_key_alias:
        sql += " AND user_key_alias = %s"
        args += (user_key_alias,)
    return float(_scalar(conn, sql, args))


def budget_status(conn, table: str, user_key_alias: str,
                  cap_usd: float | None = None,
                  warn_threshold: float | None = None) -> dict:
    """Guard verdict — GLOBAL spend check (2026-12-06: one Google key serves
    the whole family, so the cap applies to month-to-date spend across ALL
    callers, not per-caller): ok / warning (≥70% = $35 of $50) /
    exceeded (≥100%). user_key_alias is carried for context in the output
    and the BUDGET_EXCEEDED message, but does not scope the spend."""
    cap = CONFIG.monthly_cap_usd if cap_usd is None else cap_usd
    warn = CONFIG.warn_threshold if warn_threshold is None else warn_threshold
    spend = month_spend(conn, table, "")  # "" = all callers
    pct = (spend / cap) if cap > 0 else 0.0
    if pct >= 1.0:
        status = "exceeded"
    elif pct >= warn:
        status = "warning"
    else:
        status = "ok"
    return {
        "status": status,
        "caller": user_key_alias,
        "spend_usd": round(spend, 6),
        "cap_usd": cap,
        "warn_threshold": warn,
        "pct_of_cap": round(pct, 4),
    }


def log_call(conn, table: str, user_key_alias: str, tool: str,
             google_api: str, est_cost_usd: float = 0.0,
             cache_hit: bool = False) -> None:
    """One ledger row per call. Cache hits: google_api "cache_hit", $0."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"""INSERT INTO {table}
                    (user_key_alias, tool, google_api, est_cost_usd, cache_hit)
                VALUES (%s, %s, %s, %s, %s)""",
            (user_key_alias, tool, google_api, float(est_cost_usd),
             1 if cache_hit else 0),
        )
        conn.commit()
    finally:
        cursor.close()


def _group_totals(conn, table: str, column: str) -> list[dict]:
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            f"""SELECT {column} AS bucket,
                       COUNT(*) AS calls,
                       COALESCE(SUM(est_cost_usd), 0) AS spend_usd,
                       COALESCE(SUM(cache_hit), 0) AS cache_hits
                FROM {table}
                WHERE created_at >= %s
                GROUP BY {column}
                ORDER BY spend_usd DESC""",
            (_month_start(),))
        rows = cursor.fetchall()
    finally:
        cursor.close()
    return [
        {"bucket": str(r["bucket"]), "calls": int(r["calls"]),
         "spend_usd": round(float(r["spend_usd"]), 6),
         "cache_hits": int(r["cache_hits"])}
        for r in rows
    ]


def usage_report(conn, table: str, user_key_alias: str | None = None,
                 cap_usd: float | None = None) -> dict:
    """Month-to-date spend per caller / per API + headroom vs the cap."""
    cap = CONFIG.monthly_cap_usd if cap_usd is None else cap_usd
    by_caller = _group_totals(conn, table, "user_key_alias")
    by_api = _group_totals(conn, table, "google_api")
    total_spend = round(sum(row["spend_usd"] for row in by_caller), 6)
    report = {
        "status": "ok",
        "month": _month_start().strftime("%Y-%m"),
        "cap_usd": cap,
        "total_spend_usd": total_spend,
        "headroom_usd": round(max(cap - total_spend, 0.0), 6),
        "pct_of_cap": round(total_spend / cap, 4) if cap > 0 else 0.0,
        "by_caller": by_caller,
        "by_api": by_api,
    }
    if user_key_alias:
        report["this_caller"] = budget_status(conn, table, user_key_alias,
                                              cap_usd=cap)
    return report