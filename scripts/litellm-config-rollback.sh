#!/usr/bin/env bash
# litellm-config-rollback.sh — restore a known-good LiteLLM proxy config.
#
# Usage:
#   scripts/litellm-config-rollback.sh                  # latest backup
#   scripts/litellm-config-rollback.sh <backup-file>    # specific backup
#   ROLLBACK_VERIFY_COMPLETION=1 \
#     ROLLBACK_PROBE_MODEL=matrix-main \
#     scripts/litellm-config-rollback.sh <backup-file>
#
# Restores litellm/backups/<backup> over litellm/config.yml (atomic), force
# recreates the litellm service (docker compose up -d --force-recreate — a
# plain restart does not re-init the DB-backed model state cleanly; operator
# verified 2026-12-05), waits for health, and verifies the restored model set.
#
# The expected set is DERIVED from the backup YAML, not hardcoded. Entries
# with model_info.blocked: true are expected to be absent from /v1/models and
# to reject direct requests with 403. Unexpected live models are a failure:
# with store_model_in_db: true, a partial DB reconciliation must not be
# mistaken for a complete rollback.
#
# This script restores ONLY the proxy config. It deliberately does not edit
# HARNESS_DEFAULT_MODEL, skill manifests, or Matrix's backend. After a
# successful restore, use the printed switch-default-model.sh command and
# the Basalt rollback steps in docs/basalt_daily_swap_runbook.md. In
# particular, a blocked legacy alias cannot be selected until an unblocked
# config is restored.
#
# Optional upstream verification:
#   ROLLBACK_VERIFY_COMPLETION=1 ...   # one text completion after restore
#   ROLLBACK_PROBE_MODEL=<alias> ...   # override the probe alias
# The default probe is ROLLBACK_PROBE_MODEL, then the current knob if active,
# then the first active chat model. Run this after the corresponding backend
# is serving; config-only rollback does not require an upstream call.
#
# Backups are created by scripts/litellm-config-apply.sh before every swap:
#   litellm/backups/config.yml.<timestamp>.bak
# The newest backup is the config that was live (and healthy) before the
# last apply — the correct rollback target for the last apply.

set -euo pipefail

REPO="${HOMELAB_REPO:-/home/chuck/homelab}"
LIVE="$REPO/litellm/config.yml"
BACKUP_DIR="$REPO/litellm/backups"
CONTAINER="litellm-proxy"
COMPOSE_FILE="compose/compose.ai-core.yml"
COMPOSE_SERVICE="litellm"
ENV_FILE="$REPO/.env"
WAIT_BUDGET_S=150

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
die() { log "FAIL: $*"; exit 1; }

if [ $# -gt 1 ] || { [ $# -eq 1 ] && [[ "${1:-}" == -h || "${1:-}" == --help ]]; }; then
  sed -n '1,45p' "$0"
  exit 0
fi
if [ $# -eq 1 ]; then
  BACKUP="$1"
else
  BACKUP="$(ls -1t "$BACKUP_DIR"/config.yml.*.bak 2>/dev/null | head -1 || true)"
fi
if [ -n "${BACKUP:-}" ] && [ ! -f "$BACKUP" ] && [ -f "$BACKUP_DIR/$BACKUP" ]; then
  BACKUP="$BACKUP_DIR/$BACKUP"
fi
[ -n "${BACKUP:-}" ] && [ -f "$BACKUP" ] \
  || die "no backup found (looked in $BACKUP_DIR) — pass a backup path explicitly"
[ -f "$LIVE" ] || die "live config not found: $LIVE"
[ -f "$ENV_FILE" ] || die "env file not found: $ENV_FILE"

# Parse and validate before touching the live file. The JSON is passed to the
# container only as data; no credentials or upstream response bodies are logged.
MODEL_SETS="$(python3 - "$BACKUP" <<'PY'
import json
import sys
import yaml

path = sys.argv[1]
with open(path) as f:
    cfg = yaml.safe_load(f)
models = cfg.get("model_list") if isinstance(cfg, dict) else None
assert isinstance(models, list) and models, "backup model_list missing/empty"
names = [m.get("model_name") for m in models]
assert all(isinstance(name, str) and name for name in names), "invalid model_name"
assert len(names) == len(set(names)), "duplicate model_name in backup"
blocked = {m["model_name"] for m in models
           if (m.get("model_info") or {}).get("blocked") is True}
active = [name for name in names if name not in blocked]
assert active, "backup has no active models"
chat = [m["model_name"] for m in models
        if m["model_name"] not in blocked
        and (m.get("model_info") or {}).get("mode", "chat") == "chat"]
assert chat, "backup has no active chat model"
preferred = next((name for name in ("matrix-main", "matrix-coder")
                  if name in chat), chat[0])
print(json.dumps({"active": sorted(active), "blocked": sorted(blocked),
                  "chat": chat, "recommended_default": preferred}))
PY
)" || die "backup YAML is invalid: $BACKUP"
RECOMMENDED_DEFAULT="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["recommended_default"])' "$MODEL_SETS")"

log "rollback: restoring $BACKUP -> $LIVE"
set -a; . "$ENV_FILE"; set +a
VERIFY_KEY="${LITELLM_KEY_INTERNAL:-${LITELLM_MASTER_KEY:-}}"
[ -n "$VERIFY_KEY" ] || die "LITELLM_KEY_INTERNAL or LITELLM_MASTER_KEY not set in $ENV_FILE"

health() {
  docker exec "$CONTAINER" python3 -c \
    "import urllib.request; urllib.request.urlopen('http://localhost:4000/metrics/', timeout=5)" 2>/dev/null
}

# --- Atomic restore -------------------------------------------------------------
TMP="$(mktemp "$LIVE.tmp.XXXXXX")"
cp "$BACKUP" "$TMP"
chmod 644 "$TMP"   # mktemp defaults to 600; keep the live config's perms
mv "$TMP" "$LIVE"   # same-directory rename: atomic

# --- Force recreate + wait (NOT a plain restart — DB-backed model state) ------
log "recreate: docker compose up -d --force-recreate $COMPOSE_SERVICE ..."
(cd "$REPO" && docker compose -f "$COMPOSE_FILE" up -d --force-recreate "$COMPOSE_SERVICE") >/dev/null \
  || die "compose force-recreate failed — check: docker logs $CONTAINER"

log "wait: up to ${WAIT_BUDGET_S}s for health..."
deadline=$(( $(date +%s) + WAIT_BUDGET_S ))
ok=0
while [ "$(date +%s)" -lt "$deadline" ]; do
  if health; then ok=1; break; fi
  sleep 5
done
[ "$ok" = 1 ] || die "proxy still unhealthy after rollback — check: docker logs $CONTAINER"
log "health: ok"

# md5sum host-vs-container (repo idiom — prove the container serves the
# restored file)
HOST_MD5="$(md5sum "$LIVE" | cut -d' ' -f1)"
CONT_MD5="$(docker exec "$CONTAINER" md5sum /app/config.yaml | cut -d' ' -f1)"
[ "$HOST_MD5" = "$CONT_MD5" ] \
  || die "config md5 mismatch host($HOST_MD5) vs container($CONT_MD5) — check: docker logs $CONTAINER"
log "md5: host == container ($HOST_MD5)"

# --- Verify restored model set and, optionally, its upstream -------------------
log "verify: /v1/models against the restored YAML..."
docker exec -i \
  -e VERIFY_KEY="$VERIFY_KEY" \
  -e MODEL_SETS="$MODEL_SETS" \
  -e HARNESS_DEFAULT_MODEL="${HARNESS_DEFAULT_MODEL:-}" \
  -e ROLLBACK_VERIFY_COMPLETION="${ROLLBACK_VERIFY_COMPLETION:-0}" \
  -e ROLLBACK_PROBE_MODEL="${ROLLBACK_PROBE_MODEL:-}" \
  "$CONTAINER" python3 - <<'EOF'
import json
import os
import urllib.error
import urllib.request

key = os.environ["VERIFY_KEY"]
base = "http://localhost:4000"
sets = json.loads(os.environ["MODEL_SETS"])
expected = set(sets["active"])
blocked = set(sets["blocked"])


def post(path, body):
    req = urllib.request.Request(
        base + path, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=130) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


req = urllib.request.Request(base + "/v1/models",
                             headers={"Authorization": f"Bearer {key}"})
with urllib.request.urlopen(req, timeout=30) as response:
    live = {m["id"] for m in json.load(response)["data"]}
missing = expected - live
unexpected = live - expected
assert not missing, f"restored models missing from /v1/models: {sorted(missing)}"
assert not (blocked & live), f"blocked models still listed: {sorted(blocked & live)}"
assert not unexpected, (
    f"unexpected models after restore: {sorted(unexpected)}; "
    "inspect DB-backed model reconciliation before declaring rollback complete")
print(f"  ok: {len(expected)} restored active models present; "
      f"{len(blocked)} blocked models hidden; no unexpected models")

for model in sorted(blocked):
    status, body = post("/chat/completions", {
        "model": model, "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}]})
    assert status == 403, f"blocked model {model} returned {status}: {body[:200]}"
if blocked:
    print(f"  ok: {len(blocked)} blocked aliases rejected with 403")

if os.environ.get("ROLLBACK_VERIFY_COMPLETION") == "1":
    probe = os.environ.get("ROLLBACK_PROBE_MODEL", "")
    if not probe:
        knob = os.environ.get("HARNESS_DEFAULT_MODEL", "")
        probe = knob if knob in expected else sets["chat"][0]
    assert probe in expected, f"probe model is not active in restored config: {probe}"
    status, body = post("/chat/completions", {
        "model": probe, "max_tokens": 5,
        "messages": [{"role": "user", "content": "ping"}]})
    assert status == 200, f"rollback completion failed on {probe}: {status} {body[:300]}"
    print(f"  ok: restored upstream completion 200 on {probe}")
EOF

CURRENT_DEFAULT="${HARNESS_DEFAULT_MODEL:-}"
if python3 -c 'import json,sys; raise SystemExit(0 if sys.argv[2] in json.loads(sys.argv[1])["active"] else 1)' \
    "$MODEL_SETS" "$CURRENT_DEFAULT"; then
  log "default: HARNESS_DEFAULT_MODEL=$CURRENT_DEFAULT is active in the restored config"
else
  log "default: HARNESS_DEFAULT_MODEL=${CURRENT_DEFAULT:-<unset>} is NOT active in the restored config"
  log "next: scripts/switch-default-model.sh $RECOMMENDED_DEFAULT"
  log "      (run after the matching backend is serving; then complete the recreate/key-scope steps)"
fi
log "SUCCESS: proxy config rollback and model-set verification complete."
log "      Config rollback does not switch the harness default or Matrix backend."
