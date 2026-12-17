#!/usr/bin/env bash
# bootstrap-web-analytics.sh — one-shot Thor bootstrap for the Plausible
# per-page detail pipeline + Web Analytics dashboard + detail report.
#
# IDEMPOTENT — safe to re-run. Requires sudo (systemd timer install) and
# docker (ClickHouse export, report-hub env for the DB password).
#
#   sudo bash /home/chuck/homelab/scripts/bootstrap-web-analytics.sh
#
# What it does, in order:
#   1. git pull the harness repo (new scripts) + report-hub repo (v4 seed)
#   2. register the `plausible-pages` dataset in data-hub (idempotent API call)
#   3. install + start plausible-pages-export-daily.timer (06:10 America/Chicago)
#   4. run the FIRST per-page export now; wait for data-hub to ingest it
#   5. apply the report-hub `web-analytics` dashboard seed (as dh_reports,
#      password sourced from the report-hub container env)
#   6. generate the first site-DETAIL markdown report (30-day window)
#   7. print the dashboard URL + report path
set -euo pipefail

HOMELAB="${HOMELAB:-/home/chuck/homelab}"
REPORTHUB_REPO="${REPORTHUB_REPO:-/home/chuck/workspace/code/report-hub}"
DATAHUB_URL="${DATAHUB_URL:-http://192.168.4.54:8100}"
REPORTHUB_URL="${REPORTHUB_URL:-http://192.168.4.54:8101}"
DAYS="${DAYS:-30}"

echo "== 1/7 pulling repos"
git -C "$HOMELAB" pull --ff-only 2>&1 | tail -1 || echo "WARN: harness pull failed (continuing — scripts may already be present)"
git -C "$REPORTHUB_REPO" pull --ff-only 2>&1 | tail -1 || echo "WARN: report-hub pull failed (continuing)"

echo "== 2/7 registering plausible-pages dataset (idempotent)"
bash "$HOMELAB/scripts/plausible-register-pages-dataset.sh" || echo "WARN: registration step failed (check data-hub is up)"

echo "== 3/7 installing pages-export timer"
sudo cp "$HOMELAB/scripts/systemd/plausible-pages-export-daily.service" \
        "$HOMELAB/scripts/systemd/plausible-pages-export-daily.timer" \
        /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now plausible-pages-export-daily.timer
systemctl list-timers plausible-pages-export-daily.timer --no-pager || true

echo "== 4/7 exports + ingest (daily repair + per-page detail)"
# The daily export runs FIRST as a self-heal: it re-upserts all 90 days of
# correct site-level aggregates into hub.ds_plausible (idempotent). This
# repairs the 2026-12-17 corruption where the pages file was mis-ingested
# into the site-level dataset (151 rows) before the glob collision was fixed.
if bash "$HOMELAB/scripts/plausible-export.sh"; then
  echo "daily export ok (ds_plausible refreshed/repaired)"
else
  echo "WARN: daily export failed — see errors above (ds_plausible not refreshed)" >&2
fi
# Guarded: a failed pages export must NOT block the dashboard seed (step 5) —
# the KPI cards work off hub.ds_plausible regardless, and the pages cards fill
# in on the next successful export/timer run.
if bash "$HOMELAB/scripts/plausible-pages-export.sh"; then
  echo "waiting 20s for the data-hub watcher to ingest..."
  sleep 20
else
  echo "WARN: per-page export FAILED (see errors above) — continuing so the dashboard seed still applies; pages cards will populate on the next successful export" >&2
fi
preview=$(curl -sf "${DATAHUB_URL}/api/datasets/plausible-pages/preview?limit=3" 2>/dev/null || echo '{}')
rows=$(echo "$preview" | python3 -c "import json,sys
try:
    d = json.load(sys.stdin)
    print(len(d.get('rows', d.get('preview', []))))
except Exception:
    print(0)" 2>/dev/null || echo 0)
echo "preview rows visible: ${rows} (0 is OK if ingest is still running — check ${DATAHUB_URL}/api/loads?db=hub)"

echo "== 5/7 applying web-analytics dashboard seed"
# Seed source order: the HARNESS copy first (Thor's report-hub git clone has
# broken GitHub HTTPS auth — the harness repo pulls fine), falling back to
# the report-hub repo's canonical copy.
SEED_SRC="$HOMELAB/seed/v4_web_analytics.sql"
if [ ! -f "$SEED_SRC" ]; then
  SEED_SRC="$REPORTHUB_REPO/seed/v4_web_analytics.sql"
fi
if [ ! -f "$SEED_SRC" ]; then
  echo "WARN: seed file not found in harness or report-hub repo — skipped" >&2
else
  # Source the dh_reports password from the running report-hub container env
  # (falls back to an interactive prompt if the container isn't running).
  DH_PW=$(docker exec report-hub printenv MYSQL_PASSWORD 2>/dev/null || true)
  if [ -z "${DH_PW:-}" ]; then
    read -rsp "dh_reports password (enter, or Ctrl-C to skip seed): " DH_PW; echo
  fi
  if [ -n "${DH_PW:-}" ]; then
    MYSQL_PWD="$DH_PW" mysql -h thor.local -u dh_reports reports \
      < "$SEED_SRC" \
      && echo "seed applied — dashboard at ${REPORTHUB_URL}/d/web-analytics" \
      || echo "WARN: seed apply failed (see errors above)" >&2
  else
    echo "WARN: no password — skipped seed; apply later: mysql -h thor.local -u dh_reports -p reports < $SEED_SRC" >&2
  fi
fi

echo "== 6/7 first site-detail report"
REPORT_OUT="/home/chuck/data/media/plausible_kpi/web-detail-$(date -u +%Y-%m-%d).md"
python3 "$HOMELAB/scripts/plausible-detail-report.py" --days "$DAYS" --top 15 --out "$REPORT_OUT" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print('report:', d.get('artifact_path', d))" \
  || echo "WARN: detail report generation failed (check ClickHouse container is up)"

echo "== 7/7 done"
echo "Dashboard : ${REPORTHUB_URL}/d/web-analytics"
echo "Detail rpt: ${REPORT_OUT}"
echo "Timer     : systemctl list-timers plausible-pages-export-daily.timer"