#!/usr/bin/env bash
# litellm-config-rollback.sh — restore a known-good LiteLLM proxy config.
#
# Usage:
#   scripts/litellm-config-rollback.sh                  # latest backup
#   scripts/litellm-config-rollback.sh <backup-file>    # specific backup
#
# Restores litellm/backups/<backup> over litellm/config.yml (atomic), force
# recreates the litellm service (docker compose up -d --force-recreate — a
# plain restart does not re-init the DB-backed model state cleanly; operator
# verified 2026-12-05), waits for health, verifies /v1/models. This is the
# recovery path when an apply crashes the proxy (bad config -> crash
# loop); it does NOT require a healthy baseline.
#
# Backups are created by scripts/litellm-config-apply.sh before every swap:
#   litellm/backups/config.yml.<timestamp>.bak
# The newest backup is the config that was live (and healthy) before the
# last apply — the correct rollback target for the last apply.

set -euo pipefail

REPO="/home/chuck/homelab"
LIVE="$REPO/litellm/config.yml"
BACKUP_DIR="$REPO/litellm/backups"
CONTAINER="litellm-proxy"
COMPOSE_FILE="compose/compose.ai-core.yml"
COMPOSE_SERVICE="litellm"
ENV_FILE="$REPO/.env"
WAIT_BUDGET_S=150

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
die() { log "FAIL: $*"; exit 1; }

if [ $# -ge 1 ]; then
  BACKUP="$1"
else
  BACKUP="$(ls -1t "$BACKUP_DIR"/config.yml.*.bak 2>/dev/null | head -1 || true)"
fi
[ -n "${BACKUP:-}" ] && [ -f "$BACKUP" ] \
  || die "no backup found (looked in $BACKUP_DIR) — pass a backup path explicitly"
log "rollback: restoring $BACKUP -> $LIVE"

set -a; . "$ENV_FILE"; set +a
[ -n "${LITELLM_KEY_INTERNAL:-}" ] || die "LITELLM_KEY_INTERNAL not set in $ENV_FILE"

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

# --- Verify models ------------------------------------------------------------------
log "verify: /v1/models..."
docker exec -i -e LITELLM_KEY_INTERNAL="$LITELLM_KEY_INTERNAL" "$CONTAINER" python3 - <<'EOF'
import json, os, urllib.request

key = os.environ["LITELLM_KEY_INTERNAL"]
req = urllib.request.Request("http://localhost:4000/v1/models",
                             headers={"Authorization": f"Bearer {key}"})
with urllib.request.urlopen(req, timeout=30) as r:
    models = {m["id"] for m in json.load(r)["data"]}
expected = {"studio-inkling-mini", "matrix-coder", "matrix-coder-fast",
            "matrix-copywriter", "embeddings", "homelab-embedding-v1"}
missing = expected - models
assert not missing, f"models missing from /v1/models: {missing}"
print(f"  ok: all {len(expected)} config models present")
EOF

log "SUCCESS: rollback complete — the pre-apply config is live again."
