#!/usr/bin/env bash
# =====================================================================
# backup-memory.sh — Long-term memory backup (memory_todo.md, Phase 1)
# =====================================================================
# Per decision §0.3, the memory backup is three parts:
#   1. homelab/.env           -> /home/chuck/data/backups/env-<stamp>.env
#      (gitignored secrets; chmod 600)
#   2. Qdrant collection      -> /home/chuck/data/backups/mem0_memories-<stamp>.snapshot
#      (the actual memories — git cannot cover Qdrant data)
#   3. config/code            -> git (this script verifies the working
#      tree is clean so the git backup is complete)
#
# M1 extension (memory_todo §4 Phase M1 / Q11), 2026-12-12:
#   4. user-model profile dir -> /home/chuck/data/backups/user-model-<stamp>.tar.gz
#      (/home/chuck/data/user-model/ — the M3 profile files; skipped with a
#      warning when the dir does not exist yet)
#   5. memory_records dump    -> /home/chuck/data/backups/memory_records-<stamp>.sql
#      (single-table mysqldump of the M1 structured record layer in the
#      homelab MySQL; skipped with a warning when the table is absent —
#      e.g. before the first backfill run)
#
# No cron in v1 — run manually: before any storage change and at every
# phase gate (~10s).
#
# Restore (see docs/memory/IMPLEMENTATION_STATE.md phase log):
#   docker run -d --name qdrant-restore-test -p 16333:6333 \
#     -v /home/chuck/data/backups/mem0_memories-<stamp>.snapshot:/qdrant/snapshots/restore.snapshot:ro \
#     qdrant/qdrant:v1.19.2   # match production (pinned, Phase 9)
#   curl -s -X PUT http://localhost:16333/collections/mem0_memories/snapshots/recover \
#     -H 'Content-Type: application/json' \
#     -d '{"location":"file:///qdrant/snapshots/restore.snapshot","priority":"snapshot"}'
#   docker rm -f qdrant-restore-test
#   (Qdrant >= 1.18: the endpoint is PUT .../snapshots/recover with a file:
#   URI, NOT POST .../snapshots/restore. priority MUST be "snapshot" on an
#   empty node — the default "replica" priority restores an EMPTY collection.)
#
# NOTE: Qdrant writes snapshots to /qdrant/snapshots/ INSIDE the container
# (workdir /qdrant), NOT on the mounted volume (/qdrant/storage) — they are
# ephemeral. This script extracts the fresh snapshot via read-only
# `docker exec qdrant cat`.
#
# Usage: scripts/backup-memory.sh
# Exit codes: 0 = ok, 1 = backup failed or git tree dirty (backup incomplete)
# =====================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="/home/chuck/data/backups"
QDRANT_DATA="/home/chuck/data/qdrant"
ENV_FILE="${REPO_ROOT}/.env"
QDRANT_URL="${QDRANT_URL:-http://192.168.4.54:6333}"
COLLECTION="mem0_memories"
STAMP="$(date +%Y%m%d-%H%M)"

# Phase 9 least-privilege: Qdrant now requires an API key. The backup tool is
# an OPS credential holder, so it uses the ADMIN key (full access). Read it
# from the environment if present, else from .env (the file is backed up in
# step 1, so the key is included in the env backup — expected for ops tools).
QDRANT_ADMIN_API_KEY="${QDRANT_ADMIN_API_KEY:-}"
if [[ -z "$QDRANT_ADMIN_API_KEY" && -f "$ENV_FILE" ]]; then
  QDRANT_ADMIN_API_KEY="$(grep -E '^QDRANT_ADMIN_API_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2- || true)"
fi
# api-key header (empty when unset = pre-hardening / unauthenticated node).
QDRANT_AUTH_HEADER=()
if [[ -n "$QDRANT_ADMIN_API_KEY" ]]; then
  QDRANT_AUTH_HEADER=(-H "api-key: ${QDRANT_ADMIN_API_KEY}")
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

echo "==> [1/5] .env -> ${BACKUP_DIR}/env-${STAMP}.env"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: $ENV_FILE not found — fix: create it from the template (see the script header) or set ENV_FILE" >&2
  exit 1
fi
ENV_DEST="${BACKUP_DIR}/env-${STAMP}.env"
cp "$ENV_FILE" "$ENV_DEST"
chmod 600 "$ENV_DEST"
echo "    wrote $(stat -c%s "$ENV_DEST") bytes (mode 600)"

echo "==> [2/5] Qdrant snapshot of '${COLLECTION}'"
HTTP_CODE="$(curl -s -o /tmp/qdrant-snap-resp.json -w '%{http_code}' \
  "${QDRANT_AUTH_HEADER[@]}" \
  -X POST "${QDRANT_URL}/collections/${COLLECTION}/snapshots")"
if [[ "$HTTP_CODE" == "404" ]]; then
  echo "    WARNING: collection '${COLLECTION}' does not exist yet — skipping snapshot."
  echo "    (Expected before Phase 1 step 4. Re-run after the collection exists.)"
  SNAP_DEST="skipped"
else
  if [[ "$HTTP_CODE" != "200" ]]; then
    echo "ERROR: Qdrant snapshot request failed (HTTP $HTTP_CODE): — fix: check Qdrant is up and the response body below" >&2
    cat /tmp/qdrant-snap-resp.json >&2
    exit 1
  fi
  # Qdrant >= 1.18: {"result": {"name": "...", ...}}; older versions:
  # {"result": "<relative path>"}. Handle both.
  SNAP_NAME="$(jq -r '.result.name // empty' /tmp/qdrant-snap-resp.json)"
  if [[ -z "$SNAP_NAME" ]]; then
    SNAP_NAME="$(basename "$(jq -r '.result | select(type == "string")' /tmp/qdrant-snap-resp.json)")"
  fi
  if [[ -z "$SNAP_NAME" ]]; then
    echo "ERROR: could not parse snapshot name from response — fix: check the response body (snapshot API shape changed?)" >&2
    cat /tmp/qdrant-snap-resp.json >&2
    exit 1
  fi
  # Snapshot lives inside the container at /qdrant/snapshots/<coll>/<name>
  # (NOT on the mounted volume) — extract via read-only exec.
  SNAP_DEST="${BACKUP_DIR}/${COLLECTION}-${STAMP}.snapshot"
  if ! docker exec qdrant cat "/qdrant/snapshots/${COLLECTION}/${SNAP_NAME}" > "$SNAP_DEST"; then
    echo "ERROR: docker exec qdrant cat failed for ${SNAP_NAME}" >&2
    rm -f "$SNAP_DEST"
    exit 1
  fi
  chmod 600 "$SNAP_DEST"
  if [[ ! -s "$SNAP_DEST" ]]; then
    echo "ERROR: extracted snapshot is empty — fix: check disk space + Qdrant snapshot size" >&2
    rm -f "$SNAP_DEST"
    exit 1
  fi
  echo "    wrote $(stat -c%s "$SNAP_DEST") bytes (${SNAP_NAME})"
fi
rm -f /tmp/qdrant-snap-resp.json

# --- M1 additions (Q11): profile dir + memory_records dump ---------------
USER_MODEL_DIR="/home/chuck/data/user-model"
echo "==> [3/5] user-model profile dir (${USER_MODEL_DIR})"
UM_DEST="skipped"
if [[ -d "$USER_MODEL_DIR" ]]; then
  UM_DEST="${BACKUP_DIR}/user-model-${STAMP}.tar.gz"
  if ! tar -czf "$UM_DEST" -C "$(dirname "$USER_MODEL_DIR")" "$(basename "$USER_MODEL_DIR")"; then
    echo "ERROR: user-model tar failed — fix: check disk space and the source paths above" >&2
    rm -f "$UM_DEST"
    exit 1
  fi
  chmod 600 "$UM_DEST"
  echo "    wrote $(stat -c%s "$UM_DEST") bytes"
else
  echo "    WARNING: ${USER_MODEL_DIR} does not exist yet — skipping (expected before M3 seed bootstrap)."
fi

echo "==> [4/5] memory_records dump (homelab MySQL)"
MR_DEST="skipped"
MR_DB="${AI_DB_NAME:-homelab}"
MR_TABLE="memory_records"
if [[ -z "${AI_DB_USER:-}" || -z "${AI_DB_PASS:-}" ]]; then
  # Fall back to .env (the same file backed up in step 1).
  MR_USER_FALLBACK="$(grep -E '^AI_DB_USER=' "$ENV_FILE" | head -1 | cut -d= -f2- || true)"
  MR_PASS_FALLBACK="$(grep -E '^AI_DB_PASS=' "$ENV_FILE" | head -1 | cut -d= -f2- || true)"
  AI_DB_USER="${AI_DB_USER:-$MR_USER_FALLBACK}"
  AI_DB_PASS="${AI_DB_PASS:-$MR_PASS_FALLBACK}"
fi
if [[ -n "${AI_DB_USER:-}" && -n "${AI_DB_PASS:-}" ]]; then
  MR_HOST="${MYSQL_DB_HOST:-thor.local}"
  MR_PORT="${MYSQL_DB_PORT:-3306}"
  if mysqldump -h "$MR_HOST" -P "$MR_PORT" -u "$AI_DB_USER" -p"$AI_DB_PASS" \
       "$MR_DB" "$MR_TABLE" > /tmp/memory_records-dump.sql 2>/tmp/memory_records-dump.err; then
    if grep -q "CREATE TABLE" /tmp/memory_records-dump.sql; then
      MR_DEST="${BACKUP_DIR}/${MR_TABLE}-${STAMP}.sql"
      mv /tmp/memory_records-dump.sql "$MR_DEST"
      chmod 600 "$MR_DEST"
      echo "    wrote $(stat -c%s "$MR_DEST") bytes"
    else
      echo "    WARNING: '${MR_DB}.${MR_TABLE}' is empty/absent — skipping dump (expected before the first M1 backfill)." >&2
      rm -f /tmp/memory_records-dump.sql
    fi
  else
    echo "    WARNING: mysqldump failed (MySQL unreachable or table absent) — skipping dump:" >&2
    sed 's/^/      /' /tmp/memory_records-dump.err >&2 || true
    rm -f /tmp/memory_records-dump.sql /tmp/memory_records-dump.err
  fi
else
  echo "    WARNING: AI_DB_USER/AI_DB_PASS not set — skipping memory_records dump." >&2
fi
rm -f /tmp/memory_records-dump.err

echo "==> [5/5] git working tree (config/code backup)"
cd "$REPO_ROOT"
DIRTY="$(git status --porcelain)"
if [[ -n "$DIRTY" ]]; then
  echo "ERROR: git working tree is dirty — the git part of the backup is incomplete." >&2
  echo "Uncommitted changes:" >&2
  echo "$DIRTY" >&2
  echo "Commit (or stash) and re-run." >&2
  exit 1
fi
echo "    clean (HEAD $(git rev-parse --short HEAD))"

echo "==> Backup complete: ${BACKUP_DIR}/"
echo "    env:     env-${STAMP}.env"
echo "    qdrant:  ${SNAP_DEST}"
echo "    user-model: ${UM_DEST}"
echo "    memory_records: ${MR_DEST}"