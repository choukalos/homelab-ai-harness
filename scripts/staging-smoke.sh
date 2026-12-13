#!/usr/bin/env bash
#
# staging-smoke.sh — P3-3 (harness_todo.md): the deterministic smoke script.
#
# Freezes the manual "boot the staging compose, drive it, read the logs,
# prove the fix" check into one script qa-verify (or any agent) can run:
#
#   1. boots compose/compose.staging.yml under its own project (ai-staging,
#      container skill-runner-staging, localhost-only :18091) — the
#      production skill-runner / litellm stacks are NEVER touched;
#   2. drives the working-tree runner through its health, metrics, traces,
#      telemetry, quality-gates, and skills surfaces (the working-tree code
#      is what runs — /api/quality-gates/rubrics does not exist in the baked
#      image, so its presence proves the working-tree mount);
#   3. reads the container logs (the "read logs" half of the P3-3 loop);
#   4. tears EVERYTHING down on exit (trap), including on failure.
#
# Usage:
#   scripts/staging-smoke.sh            # full boot -> drive -> teardown
#
# Exit codes: 0 = all checks PASS; 1 = one or more FAIL; 2 = preflight
# refused (missing image / compose file / docker unavailable).
#
# No secret values: the staging key is a non-secret placeholder declared in
# compose.staging.yml (env NAME passthrough only).

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO"

COMPOSE_FILE="compose/compose.staging.yml"
PROJECT="ai-staging"
CONTAINER="skill-runner-staging"
BASE="http://127.0.0.1:18091"
COMPOSE=(docker compose -f "$COMPOSE_FILE" -p "$PROJECT")
# Caller-scoped surfaces need a key that resolves to a user
# (MEMORY_USER_KEYS=staging=SKILL_RUNNER_API_KEY). Same non-secret
# placeholder default as compose.staging.yml; override together via
# STAGING_SMOKE_KEY. This is a placeholder, never a real secret.
KEY="${STAGING_SMOKE_KEY:-staging-smoke-not-a-secret}"
AUTH=(-H "X-API-Key: ${KEY}")

PASS=0
FAIL=0

check() {
  # check <name> <command...> — PASS/FAIL per check; never aborts the run.
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "PASS: $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $name"
    FAIL=$((FAIL + 1))
  fi
}

cleanup() {
  "${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true
  # Belt and braces: the container must be gone even if compose state was
  # odd (fix: docker rm -f skill-runner-staging).
  if [ -n "$(docker ps -aq --filter "name=^${CONTAINER}$" 2>/dev/null)" ]; then
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# --- Preflight (refuse, never improvise) -----------------------------------
[ -f "$COMPOSE_FILE" ] || {
  echo "FAIL: $COMPOSE_FILE not found — fix: restore it from git (P3-3 staging compose)"
  exit 2
}
command -v docker >/dev/null 2>&1 || {
  echo "FAIL: docker not on PATH — fix: start Docker and retry"
  exit 2
}
if ! docker image inspect skill-runner:local >/dev/null 2>&1; then
  # fix hint, not an action: image rebuilds are Chuck's batched production
  # operation (constraint (b)); a host-local build is the sanctioned source.
  echo "FAIL: image skill-runner:local missing — fix: docker build -t skill-runner:local skills/runner"
  exit 2
fi
# Production collision guard: if a container with the staging name is
# somehow already running, refuse rather than fight it (fix: down the old
# project first).
if [ -n "$(docker ps -q --filter "name=^${CONTAINER}$" 2>/dev/null)" ]; then
  echo "FAIL: $CONTAINER already running — fix: ${COMPOSE[*]} down, then retry"
  exit 2
fi

# --- Boot --------------------------------------------------------------------
echo "== staging-smoke: booting $PROJECT (working-tree code, mocked externals) =="
if ! "${COMPOSE[@]}" up -d --wait >/dev/null 2>&1; then
  echo "FAIL: compose up --wait (healthcheck never passed) — fix: ${COMPOSE[*]} logs skill-runner-staging"
  "${COMPOSE[@]}" logs --tail 30 skill-runner-staging 2>&1 || true
  exit 1
fi
echo "PASS: compose up --wait (healthcheck green)"
PASS=$((PASS + 1))

# --- Drive -------------------------------------------------------------------
# Health + observability surfaces.
check "GET /health is 200" \
  curl -fsS -o /dev/null "$BASE/health"
check "GET /metrics exposes skill_jobs_total (jobs_metrics exposition)" \
  bash -c "curl -fsS '$BASE/metrics' | grep -q 'skill_jobs_total'"
check "GET /api/traces/summary is 200 (P2-1 trace surface)" \
  curl -fsS "${AUTH[@]}" -o /dev/null "$BASE/api/traces/summary"
# Working-tree proof: the quality-gates surface was added in the working
# tree (P2-2) and does NOT exist in the baked image — a 200 with a known
# rubric family proves the read-only working-tree mount is what runs.
check "GET /api/quality-gates/rubrics serves the working-tree rubrics (P2-2 surface absent from the baked image — proves the working-tree mount)" \
  bash -c "curl -fsS -H 'X-API-Key: $KEY' '$BASE/api/quality-gates/rubrics' | grep -q '\"song\"'"
check "GET /skills serves 200 (discovery code path; catalog empty in staging — see compose note)" \
  curl -fsS "${AUTH[@]}" -o /dev/null "$BASE/skills"
# Telemetry round-trip: POST one synthetic metadata event (the gateway
# callback's payload shape), then confirm the summary counts it.
check "POST /api/traces/telemetry accepts a synthetic tool_call event" \
  curl -fsS "${AUTH[@]}" -o /dev/null -X POST "$BASE/api/traces/telemetry" \
    -H 'Content-Type: application/json' \
    -d '{"event":"tool_call","tool":"staging-smoke","ok":true,"latency_ms":1}'
check "GET /api/traces/summary reflects the telemetry event (tool_calls>=1)" \
  bash -c "curl -fsS -H 'X-API-Key: $KEY' '$BASE/api/traces/summary' | grep -q '\"tool_calls\": *1\|\"tool_calls\":1'"

# --- Read the logs (the P3-3 loop's 'read logs' half) ------------------------
check "container logs are readable and mention the scheduler load" \
  bash -c "${COMPOSE[*]} logs skill-runner-staging 2>&1 | grep -qi 'Scheduler loaded'"

# --- Teardown (trap also runs this; explicit here for the report) -----------
"${COMPOSE[@]}" down --remove-orphans >/dev/null 2>&1 || true
check "teardown removed the staging container" \
  bash -c "[ -z \"\$(docker ps -aq --filter name=^${CONTAINER}\$ 2>/dev/null)\" ]"

echo
echo "== staging-smoke: RESULT $PASS PASS, $FAIL FAIL =="
if [ "$FAIL" -gt 0 ]; then
  echo "fix: re-run with '${COMPOSE[*]} up -d' left running and inspect" \
       "'${COMPOSE[*]} logs skill-runner-staging'; the trap already tore the stack down."
  exit 1
fi
exit 0
