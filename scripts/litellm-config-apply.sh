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
#   6. Wait+verify — health endpoint (up to 150 s), /v1/models carries active
#                  config models and omits blocked ones (expected sets DERIVED
#                  from the config), blocked aliases reject requests with 403,
#                  no fallback edge references a blocked alias, a text-only
#                  completion 200s on the probe model (APPLY_PROBE_MODEL > the
#                  HARNESS_DEFAULT_MODEL knob > first active chat-mode model),
#                  and a 6-image request is rejected with a 400 (guardrail
#                  live).
#   7. Verdict   — on ANY failure: print the exact rollback command and
#                  exit non-zero. NO auto-rollback — chuck runs the
#                  rollback deliberately (docs/operations/approval-gates.md).
#
# Usage:
#   scripts/litellm-config-apply.sh                # litellm/config.proposed.yml
#   scripts/litellm-config-apply.sh /path/to/cfg   # explicit proposed config
#   APPLY_PROBE_MODEL=<alias> scripts/litellm-config-apply.sh
#       probe <alias> (if it's in the config) in the post-apply completion
#       test instead of the knob model. Needed when the apply RETIRES or
#       blocks the current knob model: without this the probe would fall
#       back to another model and the new upstream path would go untested.
#
# Run only when no long in-flight job depends on the proxy (media jobs,
# kanban workers) — the restart severs active sessions.

set -euo pipefail

REPO="${HOMELAB_REPO:-/home/chuck/homelab}"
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

# Once the atomic swap has happened, every failure must point the operator at
# the exact restore command. Pre-swap validation failures need no rollback.
SWAPPED=0
apply_exit() {
  rc=$?
  if [ "$rc" -ne 0 ] && [ "$SWAPPED" -eq 1 ]; then
    log "FAIL: apply failed after swap — ROLLBACK NOW: scripts/litellm-config-rollback.sh $BACKUP"
  fi
}
trap apply_exit EXIT

# --- 3. Pre-validate the proposed config -------------------------------------
log "validate: YAML parse..."
python3 - "$PROPOSED" <<'EOF'
import sys, yaml
cfg = yaml.safe_load(open(sys.argv[1]))
models = cfg.get("model_list")
assert isinstance(models, list) and models, "model_list missing/empty"
blocked = {m["model_name"] for m in models
           if (m.get("model_info") or {}).get("blocked") is True}

def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]

def target_name(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("model")
    return None

# Blocked aliases are not valid fallback sources or targets. Check both the
# router-level graph and the legacy per-entry idiom before taking the proxy down.
edges = []
for key in ("fallbacks", "context_window_fallbacks", "content_policy_fallbacks"):
    for entry in as_list((cfg.get("router_settings") or {}).get(key)):
        if not isinstance(entry, dict):
            continue
        for source, targets in entry.items():
            edges.extend((source, target_name(target)) for target in as_list(targets))
for model in models:
    source = model.get("model_name")
    params = model.get("litellm_params") or {}
    edges.extend((source, target_name(target))
                 for target in as_list(params.get("fallbacks")))
bad = [(source, target) for source, target in edges
       if source in blocked or target in blocked]
assert not bad, f"blocked model fallback edges: {bad}"
print(f"  ok: {len(models)} models ({len(blocked)} blocked), "
      f"{len(cfg.get('mcp_servers', {}))} mcp servers; no blocked fallback edges")
EOF
# The verify step (6) parses /app/config.yaml in-container — PyYAML must be
# importable there (it is: litellm depends on it). Check now, not after the
# swap (a verify-stage failure means ROLLBACK NOW; a pre-stage failure is
# free).
docker exec "$CONTAINER" python3 -c "import yaml" 2>/dev/null \
  || die "PyYAML is not importable in the container — the verify step needs it (should not happen: litellm depends on it)"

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
SWAPPED=1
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
docker exec -i -e LITELLM_KEY_INTERNAL="$LITELLM_KEY_INTERNAL" \
  -e HARNESS_DEFAULT_MODEL="${HARNESS_DEFAULT_MODEL:-}" \
  -e APPLY_PROBE_MODEL="${APPLY_PROBE_MODEL:-}" "$CONTAINER" python3 - <<'EOF'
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

# (a) active config models present and blocked models hidden in /v1/models.
# Expected sets are DERIVED from the config; blocked aliases remain in the
# file for rollback but must not be advertised as active models.
import yaml
cfg = yaml.safe_load(open("/app/config.yaml"))
all_models = {m["model_name"] for m in cfg["model_list"]}
blocked = {m["model_name"] for m in cfg["model_list"]
           if (m.get("model_info") or {}).get("blocked") is True}
expected = all_models - blocked
req = urllib.request.Request(base + "/v1/models",
                             headers={"Authorization": f"Bearer {key}"})
with urllib.request.urlopen(req, timeout=30) as r:
    models = {m["id"] for m in json.load(r)["data"]}
missing = expected - models
unexpected = models - expected
assert not missing, f"active models missing from /v1/models: {missing}"
assert not (blocked & models), f"blocked models still listed: {blocked & models}"
assert not unexpected, (
    f"unexpected models after apply: {unexpected}; inspect DB-backed "
    "model reconciliation before declaring the apply complete")
print(f"  ok: {len(expected)} active models present; {len(blocked)} blocked models hidden; no unexpected models")

# (b) text-only completion succeeds (proxy -> upstream path intact) —
# probe model: APPLY_PROBE_MODEL (if in the config) > the knob
# (HARNESS_DEFAULT_MODEL, if in the config) > first chat-mode model.
chat_models = [m["model_name"] for m in cfg["model_list"]
               if (m.get("model_info") or {}).get("mode", "chat") == "chat"
               and m["model_name"] not in blocked]
probe = os.environ.get("APPLY_PROBE_MODEL", "")
if probe:
    assert probe in expected, f"probe model is not active: {probe}"
else:
    probe = os.environ.get("HARNESS_DEFAULT_MODEL", "")
    if probe not in expected:
        probe = chat_models[0] if chat_models else sorted(expected)[0]
status, body = post("/chat/completions", {
    "model": probe, "max_tokens": 5,
    "messages": [{"role": "user", "content": "ping"}]})
assert status == 200, f"text completion failed on {probe}: {status} {body[:200]}"
print(f"  ok: {probe} text completion 200")

# (c) blocked aliases must not serve requests, even when called directly.
for model in sorted(blocked):
    status, body = post("/chat/completions", {
        "model": model, "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}]})
    assert status == 403, f"blocked model {model} returned {status}: {body[:200]}"
print(f"  ok: {len(blocked)} blocked aliases rejected with 403")

# (d) 6-image request rejected by the guardrail (400 + actionable message)
png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
parts = [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}
         for _ in range(6)]
status, body = post("/chat/completions", {
    "model": probe, "max_tokens": 5,
    "messages": [{"role": "user",
                  "content": [{"type": "text", "text": "describe"}, *parts]}]})
assert status == 400 and "homelab guardrail" in body, \
    f"guardrail did not reject the 6-image request: {status} {body[:300]}"
print("  ok: 6-image request rejected with 400 (guardrail live)")
EOF
log "verify: all checks passed"

# --- 7. Verdict ------------------------------------------------------------------
SWAPPED=0
trap - EXIT
log "SUCCESS: proposed config is live."
log "  rollback (if needed): scripts/litellm-config-rollback.sh $BACKUP"
