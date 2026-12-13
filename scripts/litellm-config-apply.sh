#!/usr/bin/env bash
# litellm-config-apply.sh — apply the proposed LiteLLM proxy config safely.
#
# Context: the litellm-proxy (v1.104.0) has NO config-file watcher in this
# build (verified 2026-12-05 in the container source) — a config change
# takes effect only on container restart, and the restart severs active
# proxy sessions (pi sessions, mcp_vision, agents). This script makes the
# change safe and reversible:
#
#   1. Baseline  — the proxy must be healthy RIGHT NOW (refuse otherwise).
#   2. Snapshot  — current live config -> litellm/backups/ (this change's
#                  rollback source).
#   3. Pre-validate — proposed config parses as YAML; if it references the
#                  homelab_guardrails or homelab_memory_inject callback,
#                  the module must import in the running container AND the
#                  .py mount must exist (the 2026-12-04 incident was exactly
#                  this: missing mount -> ModuleNotFoundError at startup).
#   4. Swap      — atomic (tmp + rename, same directory) copy proposed ->
#                  live.
#   5. Recreate   — docker compose up -d --force-recreate litellm. A plain
#                  `docker restart` is NOT sufficient: with store_model_in_db
#                  the proxy's model state is DB-backed, and operator-verified
#                  behavior (chuck, 2026-12-05) is that config hot-reloads
#                  crash the proxy and a plain restart does not re-init
#                  cleanly against the DB — a force recreate (fresh
#                  container) is required.
#   6. Wait+verify — health endpoint (up to 150 s), /v1/models carries the
#                  config models, a text-only matrix-coder completion 200s,
#                  and a 6-image request is rejected with a 400 (guardrail
#                  live).
#   7. Verdict   — on ANY failure: print the exact rollback command and
#                  exit non-zero. NO auto-rollback — chuck runs the
#                  rollback deliberately (docs/operations/approval-gates.md).
#
# Usage:
#   scripts/litellm-config-apply.sh                # litellm/config.proposed.yml
#   scripts/litellm-config-apply.sh /path/to/cfg   # explicit proposed config
#
# Run only when no long in-flight job depends on the proxy (media jobs,
# kanban workers) — the restart severs active sessions.

set -euo pipefail

REPO="/home/chuck/homelab"
LIVE="$REPO/litellm/config.yml"
PROPOSED="${1:-$REPO/litellm/config.proposed.yml}"
BACKUP_DIR="$REPO/litellm/backups"
CONTAINER="litellm-proxy"
COMPOSE_FILE="compose/compose.ai-core.yml"
COMPOSE_SERVICE="litellm"
ENV_FILE="$REPO/.env"
WAIT_BUDGET_S=150

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }
die() { log "FAIL: $*"; exit 1; }

[ -f "$PROPOSED" ] || die "proposed config not found: $PROPOSED"
[ -f "$LIVE" ] || die "live config not found: $LIVE"
[ ! "$PROPOSED" = "$LIVE" ] || die "refusing to apply the live config onto itself"

# --- API key for verification (internal service key; never printed) --------
set -a; . "$ENV_FILE"; set +a
[ -n "${LITELLM_KEY_INTERNAL:-}" ] || die "LITELLM_KEY_INTERNAL not set in $ENV_FILE"

# --- 1. Baseline health ------------------------------------------------------
health() {
  docker exec "$CONTAINER" python3 -c \
    "import urllib.request; urllib.request.urlopen('http://localhost:4000/metrics/', timeout=5)" 2>/dev/null
}
log "baseline: checking proxy health..."
health || die "proxy is NOT healthy right now — fix that first, then re-run (refusing to apply over a broken baseline)"
log "baseline: proxy healthy"

# --- 2. Snapshot the current live config (rollback source) ------------------
mkdir -p "$BACKUP_DIR"
TS="$(date -u +%Y-%m-%dT%H%M%SZ)"
BACKUP="$BACKUP_DIR/config.yml.${TS}.bak"
cp "$LIVE" "$BACKUP"
log "snapshot: live config -> $BACKUP"

# --- 3. Pre-validate the proposed config -------------------------------------
log "validate: YAML parse..."
python3 - "$PROPOSED" <<'EOF'
import sys, yaml
cfg = yaml.safe_load(open(sys.argv[1]))
assert isinstance(cfg.get("model_list"), list) and cfg["model_list"], "model_list missing/empty"
print(f"  ok: {len(cfg['model_list'])} models, {len(cfg.get('mcp_servers', {}))} mcp servers")
EOF

if grep -q 'homelab_guardrails' "$PROPOSED"; then
  log "validate: guardrail module import in container (the 2026-12-04 failure mode)..."
  docker exec "$CONTAINER" python3 -c "
import sys; sys.path.insert(0, '/app')
import homelab_guardrails as hg
assert hasattr(hg, 'cf_guard'), 'cf_guard instance missing'
print(f'  ok: {type(hg.cf_guard).__name__} (max_images={hg.MAX_IMAGES}, max_bytes={hg.MAX_IMAGE_PAYLOAD_BYTES})')
" || die "guardrail module does not import in the container — STOP (2026-12-04 incident class)"
  docker inspect "$CONTAINER" --format '{{json .Mounts}}' | grep -q '/app/homelab_guardrails.py' \
    || die "homelab_guardrails.py is not mounted in the running container — STOP (2026-12-04 incident class)"
  log "validate: guardrail module + mount ok"
fi

if grep -q 'homelab_memory_inject' "$PROPOSED"; then
  log "validate: memory-inject module import in container (same incident class)..."
  docker exec "$CONTAINER" python3 -c "
import sys; sys.path.insert(0, '/app')
import homelab_memory_inject as mi
assert hasattr(mi, 'memory_inject'), 'memory_inject instance missing'
print(f'  ok: {type(mi.memory_inject).__name__}')
" || die "homelab_memory_inject does not import in the container — STOP (2026-12-04 incident class)"
  docker inspect "$CONTAINER" --format '{{json .Mounts}}' | grep -q '/app/homelab_memory_inject.py' \
    || die "homelab_memory_inject.py is not mounted in the running container — STOP (2026-12-04 incident class)"
  log "validate: memory-inject module + mount ok"
fi

if grep -q 'homelab_memory_capture' "$PROPOSED"; then
  log "validate: memory-capture module import (host-side; same incident class)..."
  (cd "$REPO/litellm" && python3 -c "
import homelab_memory_capture as mc
assert hasattr(mc, 'memory_capture'), 'memory_capture instance missing'
print(f'  ok: {type(mc.memory_capture).__name__}')
") || die "homelab_memory_capture does not import — STOP (2026-12-04 incident class)"
  # The mount must exist in the running container OR be declared in the
  # compose file: a compose-declared mount lands in the recreated
  # container BEFORE the proxy starts (single-recreate activation; the
  # incident class is config referencing a module absent at STARTUP).
  if docker inspect "$CONTAINER" --format '{{json .Mounts}}' | grep -q '/app/homelab_memory_capture.py'; then
    log "validate: memory-capture mount present in running container"
  elif grep -q 'homelab_memory_capture.py' "$COMPOSE_FILE"; then
    log "validate: memory-capture mount declared in compose (lands at the recreate below)"
  else
    die "homelab_memory_capture.py is neither mounted in the container nor declared in $COMPOSE_FILE — STOP (2026-12-04 incident class)"
  fi
  log "validate: memory-capture module + mount ok"
fi

if grep -q 'homelab_telemetry' "$PROPOSED"; then
  log "validate: telemetry module import (host-side; same incident class)..."
  (cd "$REPO/litellm" && python3 -c "
import homelab_telemetry as ht
assert hasattr(ht, 'telemetry'), 'telemetry instance missing'
print(f'  ok: {type(ht.telemetry).__name__}')
") || die "homelab_telemetry does not import — STOP (2026-12-04 incident class)"
  # Same mount rule as memory-capture above: running container OR
  # compose-declared (lands at the recreate before the proxy starts).
  if docker inspect "$CONTAINER" --format '{{json .Mounts}}' | grep -q '/app/homelab_telemetry.py'; then
    log "validate: telemetry mount present in running container"
  elif grep -q 'homelab_telemetry.py' "$COMPOSE_FILE"; then
    log "validate: telemetry mount declared in compose (lands at the recreate below)"
  else
    die "homelab_telemetry.py is neither mounted in the container nor declared in $COMPOSE_FILE — STOP (2026-12-04 incident class)"
  fi
  log "validate: telemetry module + mount ok"
fi

# --- 3b. Context sync — refresh model_info from upstream max_model_len --------
# model_info.max_input_tokens is static config; the real window lives upstream
# (OMLX/vLLM report max_model_len at /v1/models). Sync the proposed config so
# the swap lands honest numbers — drift evidence 2026-12-12: studio-inkling-mini
# declared 128000 vs upstream 30000 (4.3x over). The edit is surgical (comments
# preserved byte-for-byte) and post-validated (yaml re-parse + re-scan); upstream
# errors WARN + leave values untouched, so an outage never blocks an unrelated
# config apply. Proposal: proposals/2026-12-12-tier1-litellm-context-sync.md.
log "context-sync: refreshing model_info.max_input_tokens from upstream..."
python3 "$REPO/scripts/litellm-context-sync.py" --config "$PROPOSED" --fix --env-file "$ENV_FILE" \
  || log "WARN: context-sync reported errors above — review the swapped config's model_info"

# --- 4. Atomic swap -----------------------------------------------------------
TMP="$(mktemp "$LIVE.tmp.XXXXXX")"
cp "$PROPOSED" "$TMP"
chmod 644 "$TMP"   # mktemp defaults to 600; keep the live config's perms
mv "$TMP" "$LIVE"   # same-directory rename: atomic
log "swap: $PROPOSED -> $LIVE (atomic)"

# --- 5. Force recreate (NOT a plain restart — see header) ----------------------
log "recreate: docker compose up -d --force-recreate $COMPOSE_SERVICE (severs active proxy sessions)..."
(cd "$REPO" && docker compose -f "$COMPOSE_FILE" up -d --force-recreate "$COMPOSE_SERVICE") >/dev/null

# --- 6. Wait + verify -----------------------------------------------------------
log "wait: up to ${WAIT_BUDGET_S}s for health..."
deadline=$(( $(date +%s) + WAIT_BUDGET_S ))
ok=0
while [ "$(date +%s)" -lt "$deadline" ]; do
  if health; then ok=1; break; fi
  sleep 5
done
[ "$ok" = 1 ] || die "proxy did not become healthy within ${WAIT_BUDGET_S}s — ROLLBACK NOW: scripts/litellm-config-rollback.sh $BACKUP"
log "health: ok"

# md5sum host-vs-container (repo idiom — mounted configs only take effect
# after the recreate; prove the container actually serves the new file)
HOST_MD5="$(md5sum "$LIVE" | cut -d' ' -f1)"
CONT_MD5="$(docker exec "$CONTAINER" md5sum /app/config.yaml | cut -d' ' -f1)"
[ "$HOST_MD5" = "$CONT_MD5" ] \
  || die "config md5 mismatch host($HOST_MD5) vs container($CONT_MD5) — ROLLBACK NOW: scripts/litellm-config-rollback.sh $BACKUP"
log "md5: host == container ($HOST_MD5)"

log "verify: /v1/models + text completion + 6-image guardrail rejection..."
docker exec -e LITELLM_KEY_INTERNAL="$LITELLM_KEY_INTERNAL" "$CONTAINER" python3 - <<'EOF'
import json, os, urllib.request, urllib.error

key = os.environ["LITELLM_KEY_INTERNAL"]
base = "http://localhost:4000"

def post(path, body):
    req = urllib.request.Request(
        base + path, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=130) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

# (a) all config models present in /v1/models
req = urllib.request.Request(base + "/v1/models",
                             headers={"Authorization": f"Bearer {key}"})
with urllib.request.urlopen(req, timeout=30) as r:
    models = {m["id"] for m in json.load(r)["data"]}
expected = {"studio-inkling-mini", "matrix-coder", "matrix-coder-fast",
            "matrix-copywriter", "embeddings", "homelab-embedding-v1"}
missing = expected - models
assert not missing, f"models missing from /v1/models: {missing}"
print(f"  ok: all {len(expected)} config models present")

# (b) text-only completion succeeds (proxy -> vLLM path intact)
status, body = post("/chat/completions", {
    "model": "matrix-coder", "max_tokens": 5,
    "messages": [{"role": "user", "content": "ping"}]})
assert status == 200, f"text completion failed: {status} {body[:200]}"
print("  ok: matrix-coder text completion 200")

# (c) 6-image request rejected by the guardrail (400 + actionable message)
png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
parts = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}
         for _ in range(6)]
status, body = post("/chat/completions", {
    "model": "matrix-coder", "max_tokens": 5,
    "messages": [{"role": "user",
                  "content": [{"type": "text", "text": "describe"}, *parts]}]})
assert status == 400 and "homelab guardrail" in body, \
    f"guardrail did not reject the 6-image request: {status} {body[:300]}"
print("  ok: 6-image request rejected with 400 (guardrail live)")
EOF
log "verify: all checks passed"

# --- 7. Verdict ------------------------------------------------------------------
log "SUCCESS: proposed config is live."
log "  rollback (if needed): scripts/litellm-config-rollback.sh $BACKUP"
