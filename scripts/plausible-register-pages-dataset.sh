#!/usr/bin/env bash
# plausible-register-pages-dataset.sh — register the Plausible PER-PAGE
# dataset in the data-hub v2 generic-datasets registry (idempotent: skips
# if it exists). Companion to plausible-register-dataset.sh (site-level).
#
# Registers `plausible_pages` (UNDERSCORE — target table hub.ds_plausible_pages):
# source_pattern `plausiblepages-*.csv` (no hyphen — files plausible-pages-
# export.sh drops into the inbox), explicit column_map, key_columns
# (date, site_id, path) so re-exports upsert in place.
#
# WHY the odd naming (2026-12-17 incident): the hyphenated first attempt
# (`plausible-pages` / `plausible-pages-*.csv`) collided with the site-level
# dataset's glob `plausible-*.csv` — the watcher picks the first fnmatch in
# name order ("plausible" < "plausible-pages"), so the OLD dataset claimed
# the per-page files and ingested them with the WRONG schema (151 corrupted
# rows in hub.ds_plausible; repaired by re-running plausible-export.sh).
# `plausible-*.csv` does not match `plausiblepages-*.csv` — feeds can no
# longer cross. The deactivated hyphenated registration (is_active=0) is
# harmless; its pattern matches nothing anymore.
set -euo pipefail

DATAHUB_URL="${DATAHUB_URL:-http://192.168.4.54:8100}"
NAME="plausible_pages"

exists=$(curl -sf "${DATAHUB_URL}/api/datasets" 2>/dev/null \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(any(x['name']=='${NAME}' for x in d.get('datasets',[])))" 2>/dev/null || echo "False")
if [ "$exists" = "True" ]; then
  echo "dataset '${NAME}' already registered at ${DATAHUB_URL} — nothing to do"
  exit 0
fi

resp=$(curl -sf -X POST "${DATAHUB_URL}/api/datasets" \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "plausible-pages",
    "description": "Plausible web analytics: per-page daily detail (pageviews, unique visitors per path per site per day). Source: Plausible ClickHouse events_v2 (name=pageview, column pathname), exported by homelab/scripts/plausible-pages-export.sh as plausiblepages-*.csv. Top-N paths per site/day + __other__ rollup. Powers the Web Analytics Site Detail report-hub dashboard + on-demand detail reports.",
    "source_pattern": "plausiblepages-*.csv",
    "delimiter": ",",
    "has_header": 1,
    "column_map": {
      "date": "date DATE",
      "site_id": "site_id BIGINT",
      "domain": "domain VARCHAR(255)",
      "path": "path VARCHAR(500)",
      "pageviews": "pageviews BIGINT",
      "visitors": "visitors BIGINT"
    },
    "key_columns": ["date", "site_id", "path"]
  }') || { echo "ERROR: dataset registration failed (data-hub at ${DATAHUB_URL} up?)" >&2; exit 1; }

echo "$resp" | python3 -c "import json,sys; d=json.load(sys.stdin); print(f\"registered dataset '{d['name']}' -> {d['target_table']} (pattern {d['source_pattern']})\")"