#!/usr/bin/env bash
# =====================================================================
# litellm-proxy-down-probe.sh — write the Grafana "proxy down" metric
# ONLY when the LiteLLM proxy is down (2026-11-30).
#
# Replaces the litellm_health_check 5-min poller skill (removed the same
# day — it wrote an alert file every 5 min; SSD wear + the Grafana
# dashboard covers visibility). Design (per chuck): the metric is
# written only when down, so a healthy proxy produces ZERO writes:
#
#   DOWN:  create /home/chuck/data/security/metrics/litellm_proxy_health.prom
#          (litellm_proxy_healthy 0 + litellm_proxy_down_since_timestamp_seconds
#          + litellm_proxy_down_seconds). The original down-since is preserved
#          for the whole episode; while it stays down the file is rewritten
#          once per probe run with an updated down_seconds (a ~400-byte write,
#          only during an actual outage).
#   UP:    delete the file (the metric disappears from VictoriaMetrics).
#
# Why the probe maintains down_seconds instead of the dashboard computing
# time() - down_since: VictoriaMetrics time() evaluates ~30s behind the wall
# clock on default instant queries (measured 2026-11-30), which skews the
# duration and can go negative for sub-30s episodes. A probe-maintained gauge
# is always >= 0 and accurate to one probe cycle (5 min).
#
# The file lands in the node-exporter textfile dir (compose.monitoring.yml
# mounts /home/chuck/data/security/metrics read-only into the collector),
# so it flows to VictoriaMetrics -> Grafana (dashboard
# "LiteLLM Model Health", panels "Proxy status (down-alert)" +
# "Down for (hours)").
#
# Probe: GET /health/liveliness (no key, ~instant) against the LAN
# published port. Fail-closed: any curl error (timeout, connection
# refused, non-200) counts as DOWN — an outage detector that goes quiet
# when it cannot verify is worse than one that over-alerts.
#
# Runs every 5 min under litellm-proxy-down-probe.timer (User=chuck —
# the metrics dir is chuck-owned). Env overrides (testing):
#   PROBE_URL     default http://192.168.4.54:4000/health/liveliness
#   METRIC_FILE   default /home/chuck/data/security/metrics/litellm_proxy_health.prom
#   TIMEOUT_SECS  default 10
# =====================================================================
set -euo pipefail

PROBE_URL="${PROBE_URL:-http://192.168.4.54:4000/health/liveliness}"
METRIC_FILE="${METRIC_FILE:-/home/chuck/data/security/metrics/litellm_proxy_health.prom}"
TIMEOUT_SECS="${TIMEOUT_SECS:-10}"

probe_up() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time "${TIMEOUT_SECS}" "${PROBE_URL}" 2>/dev/null || true)"
  [[ "${code}" == "200" ]]
}

if probe_up; then
  # UP: metric must be absent. Delete only if present (no write otherwise).
  if [[ -f "${METRIC_FILE}" ]]; then
    rm -f "${METRIC_FILE}"
    echo "litellm-proxy-down-probe: proxy UP — removed ${METRIC_FILE} (down episode over)"
  fi
  exit 0
fi

# DOWN (or unverifiable — fail-closed).
now="$(date +%s)"
if [[ -f "${METRIC_FILE}" ]]; then
  # Already alerting: keep the original down-since, refresh the duration.
  down_since="$(sed -n 's/^litellm_proxy_down_since_timestamp_seconds //p' "${METRIC_FILE}" | head -1)"
  [[ "${down_since:-}" =~ ^[0-9]+$ ]] || down_since="${now}"
  down_seconds=$(( now - down_since ))
else
  down_since="${now}"
  down_seconds=0
fi
tmp="$(mktemp "${METRIC_FILE}.XXXXXX")"
{
  echo "# HELP litellm_proxy_healthy 0 when the LiteLLM proxy /health/liveliness does not answer (file exists only while down)."
  echo "# TYPE litellm_proxy_healthy gauge"
  echo "litellm_proxy_healthy 0"
  echo "# HELP litellm_proxy_down_since_timestamp_seconds Unix time the proxy was first observed down (this episode)."
  echo "# TYPE litellm_proxy_down_since_timestamp_seconds gauge"
  echo "litellm_proxy_down_since_timestamp_seconds ${down_since}"
  echo "# HELP litellm_proxy_down_seconds Seconds the proxy has been down this episode (updated every probe run while down)."
  echo "# TYPE litellm_proxy_down_seconds gauge"
  echo "litellm_proxy_down_seconds ${down_seconds}"
} > "${tmp}"
# mktemp creates 0600 — node-exporter (user: nobody) must be able to READ
# the textfile (the other .prom files here are 0664).
chmod 644 "${tmp}"
mv "${tmp}" "${METRIC_FILE}"
echo "litellm-proxy-down-probe: proxy DOWN (probe ${PROBE_URL} failed) — ${METRIC_FILE} (down_since=${down_since}, down_seconds=${down_seconds})"
