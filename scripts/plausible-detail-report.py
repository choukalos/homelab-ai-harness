#!/usr/bin/env python3
"""plausible-detail-report.py — Plausible SITE-DETAIL report (what people are
actually doing on the tracked sites).

Companion to the plausible-kpi skill's site-level KPI report: this one drills
into per-path detail from Plausible's ClickHouse (plausible.events_v2) —
top pages, top files (/files/...), top posts/articles, daily trends, plus
referrers / devices / countries when those columns exist in this Plausible
version (columns are discovered via DESCRIBE, never assumed).

Runs on thor (queries ClickHouse via `docker exec plausible-events-db
clickhouse client`). Writes a Markdown artifact and prints a JSON summary to
stdout: {"status": "ok", "artifact_path": ..., "totals": {...}}.

Usage:
  python3 scripts/plausible-detail-report.py --days 30 --top 15 \
      --out /home/chuck/data/media/plausible_kpi/web-detail-YYYY-MM-DD.md
"""

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone

CH_CONTAINER = os.environ.get("PLAUSIBLE_CH_CONTAINER", "plausible-events-db")
CH_DB = os.environ.get("PLAUSIBLE_CH_DB", "plausible")
PG_CONTAINER = os.environ.get("PLAUSIBLE_PG_CONTAINER", "plausible-db")
PG_USER = os.environ.get("PLAUSIBLE_PG_USER", "plausible")
PG_DB = os.environ.get("PLAUSIBLE_PG_DB", "plausible")

# Path buckets for the "what are people looking at" story. Order matters:
# first match wins. /files/ = published drop-zone files; post prefixes are
# matched case-insensitively against the blog's article paths.
FILE_PREFIXES = ("/files/",)
POST_PREFIXES = ("/blog/", "/posts/", "/articles/", "/writing/")


def ch_query(sql):
    sql = sql.rstrip().rstrip(";")
    cmd = ["docker", "exec", CH_CONTAINER, "clickhouse", "client",
           "--query", sql + " FORMAT JSONEachRow"]
    out = subprocess.check_output(cmd, stderr=subprocess.PIPE, timeout=120).decode()
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def pg_site_map():
    cmd = ["docker", "exec", PG_CONTAINER, "psql", "-U", PG_USER, "-d", PG_DB,
           "-t", "-A", "-F", "\t", "-c", "SELECT id, domain FROM sites ORDER BY id"]
    out = subprocess.check_output(cmd, stderr=subprocess.PIPE, timeout=30).decode()
    m = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[0]:
            m[int(parts[0])] = parts[1]
    return m


def ch_columns():
    """DESCRIBE events_v2 -> set of column names (defensive: never assume)."""
    try:
        rows = ch_query(f"DESCRIBE TABLE {CH_DB}.events_v2")
        return {r.get("name") for r in rows}
    except Exception:
        return set()


def md_table(headers, rows):
    if not rows:
        return "_no data in window_\n"
    out = "| " + " | ".join(headers) + " |\n"
    out += "|" + "|".join(["---"] * len(headers)) + "|\n"
    for r in rows:
        out += "| " + " | ".join(str(c) for c in r) + " |\n"
    return out


def bucket(path):
    p = path.lower()
    for pre in FILE_PREFIXES:
        if p.startswith(pre):
            return "file"
    for pre in POST_PREFIXES:
        if p.startswith(pre):
            return "post"
    return "page"


def fmt_day(d):
    try:
        return datetime.strptime(str(d)[:10], "%Y-%m-%d").strftime("%a %m-%d")
    except Exception:
        return str(d)[:10]


def main():
    ap = argparse.ArgumentParser(description="Plausible site-DETAIL report.")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--sites", default=None, help="comma-separated domains (default: all)")
    ap.add_argument("--out", default=None, help="output markdown path")
    args = ap.parse_args()

    out_path = args.out or os.path.join(
        "/home/chuck/data/media/plausible_kpi",
        f"web-detail-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.md")

    try:
        site_map = pg_site_map()
        cols = ch_columns()
        want = {s.strip() for s in args.sites.split(",")} if args.sites else None
        sites = [(sid, dom) for sid, dom in sorted(site_map.items())
                 if dom != "unknown" and (want is None or dom in want)]
        if not sites:
            raise RuntimeError("no matching sites (check --sites against the Plausible sites table)")

        where = (f"site_id IN ({','.join(str(s) for s, _ in sites)}) "
                 f"AND toDate(timestamp) >= today() - INTERVAL {args.days} DAY "
                 f"AND toDate(timestamp) < today()")

        md = [f"# Web detail report — last {args.days} complete days",
              f"_Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} from "
              f"plausible.events_v2 (ClickHouse). Window excludes the current (incomplete) day._", ""]

        totals = {"sites": len(sites), "pageviews": 0, "visitors": 0}
        # Column names verified against the working plausible_kpi_report.py:
        # path = `pathname`, country = `country_code` (events_v2 has NO
        # `location`/`country` columns). referrer/device are probed via
        # DESCRIBE and skipped gracefully when absent.
        PATH_COL = "pathname"
        COUNTRY_COL = "country_code"
        discovered = {"referrer": "referrer" in cols, "device": "device" in cols,
                      "country": COUNTRY_COL in cols}

        for sid, dom in sites:
            md.append(f"\n## {dom}\n")

            # --- headline per site -------------------------------------
            head = ch_query(
                f"SELECT countIf(name='pageview') AS pageviews, uniq(session_id) AS visitors "
                f"FROM {CH_DB}.events_v2 WHERE site_id={sid} AND {where}")
            pv = int(head[0]["pageviews"]) if head else 0
            uv = int(head[0]["visitors"]) if head else 0
            totals["pageviews"] += pv
            totals["visitors"] += uv
            md.append(f"**{pv:,} pageviews · {uv:,} unique visitors (sessions)** in window.\n")

            # --- top paths (all kinds) ----------------------------------
            paths = ch_query(
                f"SELECT {PATH_COL} AS path, count() AS pageviews, uniq(session_id) AS visitors "
                f"FROM {CH_DB}.events_v2 WHERE site_id={sid} AND name='pageview' AND {where} "
                f"GROUP BY path ORDER BY pageviews DESC LIMIT {args.top}")
            md.append(f"### Top {args.top} paths\n")
            md.append(md_table(["path", "kind", "pageviews", "visitors"],
                               [(r["path"], bucket(r["path"]), r["pageviews"], r["visitors"])
                                for r in paths]))

            # --- files & posts focus ------------------------------------
            files = ch_query(
                f"SELECT {PATH_COL} AS path, count() AS pageviews, uniq(session_id) AS visitors "
                f"FROM {CH_DB}.events_v2 WHERE site_id={sid} AND name='pageview' AND {where} "
                f"AND lower({PATH_COL}) LIKE '/files/%' "
                f"GROUP BY path ORDER BY pageviews DESC LIMIT {args.top}")
            md.append(f"### Top files (/files/...)\n")
            md.append(md_table(["file", "pageviews", "visitors"],
                               [(r["path"], r["pageviews"], r["visitors"]) for r in files]))

            post_where = " OR ".join([f"lower({PATH_COL}) LIKE '{p}%'" for p in POST_PREFIXES])
            posts = ch_query(
                f"SELECT {PATH_COL} AS path, count() AS pageviews, uniq(session_id) AS visitors "
                f"FROM {CH_DB}.events_v2 WHERE site_id={sid} AND name='pageview' AND {where} "
                f"AND ({post_where}) "
                f"GROUP BY path ORDER BY pageviews DESC LIMIT {args.top}")
            md.append(f"### Top posts/articles\n")
            md.append(md_table(["post", "pageviews", "visitors"],
                               [(r["path"], r["pageviews"], r["visitors"]) for r in posts]))

            # --- daily trend --------------------------------------------
            trend = ch_query(
                f"SELECT toDate(timestamp) AS date, countIf(name='pageview') AS pageviews, "
                f"uniq(session_id) AS visitors FROM {CH_DB}.events_v2 "
                f"WHERE site_id={sid} AND {where} GROUP BY date ORDER BY date")
            if trend:
                md.append("### Daily trend\n")
                md.append(md_table(["day", "pageviews", "visitors"],
                                   [(fmt_day(r["date"]), r["pageviews"], r["visitors"]) for r in trend]))

            # --- referrers / devices / countries (when columns exist) ----
            if discovered["referrer"]:
                refs = ch_query(
                    f"SELECT referrer AS ref, count() AS n FROM {CH_DB}.events_v2 "
                    f"WHERE site_id={sid} AND name='pageview' AND {where} "
                    f"AND referrer != '' GROUP BY referrer ORDER BY n DESC LIMIT 10")
                md.append("### Top referrers\n")
                md.append(md_table(["referrer", "pageviews"],
                                   [(r["ref"] or "(direct/none)", r["n"]) for r in refs]))
            if discovered["device"]:
                dev = ch_query(
                    f"SELECT device AS device, countIf(name='pageview') AS pageviews, "
                    f"uniq(session_id) AS visitors FROM {CH_DB}.events_v2 "
                    f"WHERE site_id={sid} AND {where} GROUP BY device ORDER BY pageviews DESC")
                md.append("### Devices\n")
                md.append(md_table(["device", "pageviews", "visitors"],
                                   [(r["device"], r["pageviews"], r["visitors"]) for r in dev]))
            if discovered["country"]:
                cty = ch_query(
                    f"SELECT {COUNTRY_COL} AS country, countIf(name='pageview') AS pageviews, "
                    f"uniq(session_id) AS visitors FROM {CH_DB}.events_v2 "
                    f"WHERE site_id={sid} AND {where} AND {COUNTRY_COL} != '' "
                    f"GROUP BY country ORDER BY pageviews DESC LIMIT 10")
                md.append("### Top countries\n")
                md.append(md_table(["country", "pageviews", "visitors"],
                                   [(r["country"], r["pageviews"], r["visitors"]) for r in cty]))

        if cols:
            md.append(f"\n---\n_Columns discovered in events_v2: "
                      f"{', '.join(sorted(c for c in cols if c))[:400]}..._\n")
        else:
            md.append("\n---\n_WARNING: could not DESCRIBE events_v2 — referrer/device/"
                      "country sections skipped.\n")

        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w") as f:
            f.write("\n".join(md))

        print(json.dumps({"status": "ok", "artifact_path": out_path,
                          "sites": [d for _, d in sites], "totals": totals,
                          "columns_discovered": discovered}, indent=2))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"status": "error", "error": str(e)}))
        sys.exit(1)


if __name__ == "__main__":
    main()