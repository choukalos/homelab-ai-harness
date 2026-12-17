#!/usr/bin/env bash
# plausible-pages-export.sh — export Plausible PER-PAGE daily detail to the
# data-hub inbox (companion to plausible-export.sh, which does site-level
# daily aggregates).
#
# Queries Plausible's ClickHouse (events_v2) for pageview counts + unique
# sessions per (date, site_id, path), joins the site_id -> domain mapping
# from Plausible's Postgres, and writes a CSV into the data-hub generic-
# datasets inbox. The data-hub watcher picks the file up by source_pattern
# (plausible-pages-*.csv) and upserts it into hub.ds_plausible_pages —
# idempotent, keyed on (date, site_id, path).
#
# Bounding: the top PAGES_TOP_N paths per (date, site) are exported
# individually; everything else rolls up into a single "__other__" row per
# (date, site) so the table stays bounded even if a site has a long tail of
# unique URLs. PAGES_TOP_N default 300.
#
# Same completeness rule as plausible-export.sh: the current (incomplete)
# day is EXCLUDED — only complete days are exported.
#
# Config (env overrides):
#   INBOX_DIR     data-hub generic inbox (default /home/chuck/data/finance/inbox)
#   DAYS          lookback window for the detail rows (default 90)
#   PAGES_TOP_N   top paths per (date, site) before rollup (default 300)
#   OUT_NAME      output CSV basename (default plausiblepages-YYYY-MM-DD.csv)
#   CH_CONTAINER  Plausible ClickHouse container (default plausible-events-db)
#   PG_CONTAINER  Plausible Postgres container (default plausible-db)
#   PG_USER/PG_DB Plausible Postgres user/db (default plausible/plausible)
#
# NOTE ON THE FILENAME (2026-12-17 incident): the output prefix is
# `plausiblepages-` (no hyphen) DELIBERATELY. An earlier `plausible-pages-`
# prefix collided with the site-level dataset's glob `plausible-*.csv`,
# which sorts first (ORDER BY name) and claimed the files — they were
# ingested into hub.ds_plausible with the wrong schema, corrupting 151 rows
# (repaired by re-running plausible-export.sh) and never populating
# hub.ds_plausible_pages. `plausible-*.csv` does NOT match
# `plausiblepages-*.csv`, so the two feeds can never cross again.
set -euo pipefail

INBOX_DIR="${INBOX_DIR:-/home/chuck/data/finance/inbox}"
DAYS="${DAYS:-90}"
PAGES_TOP_N="${PAGES_TOP_N:-300}"
OUT_NAME="${OUT_NAME:-plausiblepages-$(date -u +%Y-%m-%d).csv}"
CH_CONTAINER="${CH_CONTAINER:-plausible-events-db}"
PG_CONTAINER="${PG_CONTAINER:-plausible-db}"
PG_USER="${PG_USER:-plausible}"
PG_DB="${PG_DB:-plausible}"
CH_DB="${CH_DB:-plausible}"

# --- site_id -> domain mapping (Plausible Postgres), TSV ---------------------
domains=$(docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" \
  -t -A -F $'\t' -c "SELECT id, domain FROM sites ORDER BY id" 2>/dev/null) \
  || { echo "ERROR: could not query Plausible Postgres (sites table) — fix: check the postgres container is up (docker ps) and PG_CONTAINER/PG_DB are correct" >&2; exit 1; }

# --- per-path daily detail (Plausible ClickHouse), TSV -------------------------
# pageview events only (name = 'pageview'); visitors = distinct sessions on
# that path that day. The path column is `pathname` (verified against the
# working plausible_kpi_report.py — events_v2 has NO `location` column).
# Two parts UNIONed:
#   (a) top PAGES_TOP_N paths per (date, site_id) by pageviews
#   (b) "__other__" rollup = everything outside the top N. NOTE: the rollup's
#       `visitors` is a SUM of per-path uniques (approximate — sessions on
#       multiple non-top paths count more than once); pageviews are exact.
#       The dashboards exclude __other__ from ranking tables anyway.
# stderr is NOT suppressed: a failed query must be visible (journal/console),
# not silently produce an empty CSV (2026-12-16 incident: suppressed error
# aborted the bootstrap before the dashboard seed ran).
detail=$(docker exec "$CH_CONTAINER" clickhouse client --query "
  WITH per_path AS (
    SELECT toDate(timestamp) AS date, site_id, pathname AS path,
      count() AS pageviews, uniq(session_id) AS visitors
    FROM ${CH_DB}.events_v2
    WHERE name = 'pageview'
      AND toDate(timestamp) >= today() - INTERVAL ${DAYS} DAY
      AND toDate(timestamp) < today()
    GROUP BY date, site_id, path
  ),
  ranked AS (
    SELECT *, row_number() OVER (PARTITION BY date, site_id ORDER BY pageviews DESC, path) AS rn
    FROM per_path
  )
  SELECT date, site_id, path, pageviews, visitors FROM ranked WHERE rn <= ${PAGES_TOP_N}
  UNION ALL
  SELECT date, site_id, '__other__' AS path,
    sum(pageviews) AS pageviews, sum(visitors) AS visitors
  FROM ranked WHERE rn > ${PAGES_TOP_N}
  GROUP BY date, site_id
  ORDER BY date, site_id, pageviews DESC")

if [ -z "$detail" ]; then
  echo "WARNING: no pageview events in the last ${DAYS} complete days — writing a header-only CSV" >&2
fi

# --- build the CSV ------------------------------------------------------------
mkdir -p "$INBOX_DIR"
{
  echo "date,site_id,domain,path,pageviews,visitors"
  declare -A DOMAIN=()
  while IFS=$'\t' read -r id domain; do
    [ -n "${id:-}" ] && DOMAIN["$id"]="$domain"
  done <<< "$domains"
  while IFS=$'\t' read -r d sid p pv v; do
    [ -z "${d:-}" ] && continue
    domain="${DOMAIN[$sid]:-unknown}"
    # CSV-quote the path if it contains a comma or quote (URLs rarely do,
    # but utm junk can sneak commas in).
    case "$p" in
      *[,\"]*) printf '%s,%s,%s,"%s",%s,%s\n' "$d" "$sid" "$domain" "${p//\"/\"\"}" "$pv" "$v" ;;
      *)       echo "$d,$sid,$domain,$p,$pv,$v" ;;
    esac
  done <<< "$detail"
} > "$INBOX_DIR/$OUT_NAME"

rows=$(( $(wc -l < "$INBOX_DIR/$OUT_NAME") - 1 ))
echo "wrote $INBOX_DIR/$OUT_NAME ($rows data rows, last ${DAYS} days, top ${PAGES_TOP_N} paths/site/day + __other__ rollup)"
echo "data-hub watcher will ingest it into hub.ds_plausible_pages (key: date+site_id+path)"