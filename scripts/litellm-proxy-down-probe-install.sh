#!/usr/bin/env bash
# =====================================================================
# litellm-proxy-down-probe-install.sh — install + enable the probe timer.
#
#   sudo scripts/litellm-proxy-down-probe-install.sh
#
# Copies the unit files from scripts/systemd/ into /etc/systemd/system,
# reloads systemd, and enables + starts the 5-min down-alert timer.
# Idempotent — safe to re-run (same pattern as
# scripts/security-install-timers.sh).
#
# 2026-11-30: replaces the litellm_health_check poller skill (removed —
# 5-min file writes for SSD wear); the Grafana dashboard
# (LiteLLM Model Health) is the visibility surface, and the metric is
# written ONLY while the proxy is down.
# =====================================================================
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ $EUID -eq 0 ]] || { echo "must run as root (sudo)" >&2; exit 1; }

UNITS=(litellm-proxy-down-probe.service litellm-proxy-down-probe.timer)

for u in "${UNITS[@]}"; do
  src="$SCRIPT_DIR/systemd/$u"
  [[ -f "$src" ]] || { echo "missing unit file: $src" >&2; exit 1; }
  cp "$src" "/etc/systemd/system/$u"
  echo "installed /etc/systemd/system/$u"
done

systemctl daemon-reload
echo "systemd reloaded"

systemctl enable litellm-proxy-down-probe.timer >/dev/null
systemctl restart litellm-proxy-down-probe.timer
echo "enabled + started litellm-proxy-down-probe.timer"

echo
echo "=== timer (next scheduled run) ==="
systemctl list-timers 'litellm-proxy-down-probe*' --all --no-pager 2>/dev/null || true
echo
echo "=== run one on demand (no timer needed) ==="
echo "  sudo systemctl start litellm-proxy-down-probe.service"
echo "  journalctl -u litellm-proxy-down-probe.service -n 20"
echo
echo "=== done ==="
