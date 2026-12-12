#!/usr/bin/env bash
# =====================================================================
# memory-eval.sh — M5 memory eval suite runner (memory_todo §4 Phase M5)
# =====================================================================
# Runs the frozen scenario suite (skills/runner/memory/eval/) against the
# LIVE memory store for THROWAWAY eval users (memory_eval, memory_eval2)
# in a throwaway container on ai-net (skill-runner:local image, working
# tree mounted read-only, no published ports). Deterministic scorers only
# for the baseline; the suite cleans up its own users afterwards.
#
# Baseline artifact: /home/chuck/data/media/homelab_reports/memory_eval/
# (latest.json + stamped copy) — record it when the deployed config
# changes (dreamer/extraction prompt-or-model changes + quarterly).
#
# Model A/B (G11 adjacent): pass --extraction-model MODEL --label NAME to
# re-run with a different extraction model and compare artifacts.
#
# Usage:
#   scripts/memory-eval.sh                     # baseline run
#   scripts/memory-eval.sh --label my-run      # labeled run
#   scripts/memory-eval.sh --extraction-model cheap-model --label ab-cheap
#
# NOTE: unlike memory-regression.sh there is NO clean-tree preflight —
# commits are disabled for the current work cycle; the mounted tree IS
# the code under test by design.
# Exit: 0 = all scenarios pass, 1 = any failure / setup error
# =====================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${REPO_ROOT}/.env"
IMAGE="skill-runner:local"
CONTAINER="memory-eval"
NETWORK="ai-net"
ARTIFACT_HOST="${REPO_ROOT}/../data/media/homelab_reports/memory_eval"
# Fall back to the absolute host path if the relative layout differs.
[[ -d "$(dirname "$ARTIFACT_HOST")" ]] || \
  ARTIFACT_HOST="/home/chuck/data/media/homelab_reports/memory_eval"

log() { echo "==> $*"; }
fail() { echo "ERROR: $*" >&2; exit 1; }

# --- [0/3] preflight ------------------------------------------------------
log "[0/3] preflight"
[[ -f "$ENV_FILE" ]] || fail "$ENV_FILE not found"
set -a; source "$ENV_FILE"; set +a

# A/B runs may need a key with access to the extraction model: the default
# MEMORY_LITELLM_KEY is scoped to the coding/embedding models and 403s on
# others (key_model_access_denied, verified 2026-12-12 for matrix-copywriter).
# An explicit override wins, e.g.:
#   MEMORY_EVAL_LITELLM_KEY=<key with model access> scripts/memory-eval.sh \
#     --extraction-model matrix-copywriter --label ab-gemma
MEMORY_LITELLM_KEY="${MEMORY_EVAL_LITELLM_KEY:-$MEMORY_LITELLM_KEY}"
docker image inspect "$IMAGE" >/dev/null 2>&1 || fail "image $IMAGE not found"
mkdir -p "$ARTIFACT_HOST" 2>/dev/null || \
  fail "cannot create artifact dir $ARTIFACT_HOST"

# --- [1/3] suite in a throwaway container ----------------------------------
log "[1/3] eval suite (throwaway container on $NETWORK)"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
docker run -d --name "$CONTAINER" --network "$NETWORK" \
  -v "${REPO_ROOT}/skills/runner:/app:ro" \
  -v "${ARTIFACT_HOST}:/home/chuck/data/media/homelab_reports/memory_eval:rw" \
  -e MEMORY_ENABLED=true \
  -e MEMORY_RETRIEVAL_ENABLED=true \
  -e MEMORY_WRITEBACK_ENABLED=true \
  -e MEMORY_LITELLM_BASE_URL="${MEMORY_LITELLM_BASE_URL:-http://litellm-proxy:4000/v1}" \
  -e MEMORY_LITELLM_KEY="$MEMORY_LITELLM_KEY" \
  -e MEMORY_EXTRACTION_MODEL="${MEMORY_EXTRACTION_MODEL:-matrix-coder}" \
  -e MEMORY_EMBED_MODEL="${MEMORY_EMBED_MODEL:-homelab-embedding-v1}" \
  -e MEMORY_QDRANT_URL="${MEMORY_QDRANT_URL:-http://qdrant:6333}" \
  -e MEMORY_QDRANT_API_KEY="${MEMORY_QDRANT_JWT:-}" \
  -e MEMORY_COLLECTION="${MEMORY_COLLECTION:-mem0_memories}" \
  -e MEMORY_EMBED_DIM="${MEMORY_EMBED_DIM:-768}" \
  -e MEMORY_TOP_K="${MEMORY_TOP_K:-6}" \
  -e MEMORY_SCORE_THRESHOLD="${MEMORY_SCORE_THRESHOLD:-0.5}" \
  -e MEMORY_TIMEOUT_MS="${MEMORY_TIMEOUT_MS:-1500}" \
  -e MEMORY_ADMIN_TIMEOUT_MS="${MEMORY_ADMIN_TIMEOUT_MS:-10000}" \
  -e MEMORY_WRITEBACK_TIMEOUT_MS="${MEMORY_WRITEBACK_TIMEOUT_MS:-30000}" \
  -e MEMORY_HOUSEHOLD_ENABLED="${MEMORY_HOUSEHOLD_ENABLED:-true}" \
  -e MEMORY_USER_KEYS="memory_eval=EVAL_KEY,memory_eval2=EVAL_KEY2" \
  -e MEMORY_PROFILE_DIR="/tmp/eval-profile" \
  -e MEMORY_EVAL_ARTIFACT_DIR="/home/chuck/data/media/homelab_reports/memory_eval" \
  -e MYSQL_DB_HOST="${MYSQL_DB_HOST:-192.168.4.54}" \
  -e MYSQL_DB_PORT="${MYSQL_DB_PORT:-3306}" \
  -e AI_DB_USER="${AI_DB_USER:-}" \
  -e AI_DB_PASS="${AI_DB_PASS:-}" \
  -e AI_DB_NAME="${AI_DB_NAME:-homelab}" \
  "$IMAGE" sleep infinity >/dev/null || fail "could not start $CONTAINER"

docker exec "$CONTAINER" python3 /app/memory/eval/run_eval.py "$@"
RC=$?

# --- [2/3] cleanup ----------------------------------------------------------
log "[2/3] cleanup"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true

log "[3/3] result"
if [[ $RC -eq 0 ]]; then
  echo "RESULT: PASS (eval suite green; baseline at $ARTIFACT_HOST/latest.json)"
  exit 0
else
  echo "RESULT: FAIL (eval suite rc=$RC)"
  exit 1
fi
