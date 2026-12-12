#!/usr/bin/env bash
# =====================================================================
# memory-profile.sh — CLI wrapper for the per-user profile endpoints
# (memory_todo.md Phase M3 / Q13 — one-command revert per bullet).
#
# Day-to-day inspection and rollback of the AUTO-LEARNED profile
# (skills/runner/memory/profile.py, MEMORY_PROFILE_DIR — outside the
# repo, 0600). Talks to the skill-runner's USER-key-scoped profile
# endpoints (same auth model as /api/memory/search):
#
#   POST /api/memory/profile          -> show
#   POST /api/memory/profile/revert   -> revert
#
# Config (env vars):
#   SKILL_RUNNER_URL       base URL (default http://192.168.4.54:8091)
#   MEMORY_PROFILE_API_KEY the USER key to authenticate with (or read
#                          from MEMORY_PROFILE_KEY_FILE). The key must
#                          map to the target user in the identity map;
#                          the endpoints are per-user by construction
#                          (a key never reads/reverts another user).
#
# Usage:
#   memory-profile.sh show [user]            dump the profile JSON (bullets +
#                                            sections + recent change log)
#   memory-profile.sh history [user] [--n N] recent change-log entries (default 20)
#   memory-profile.sh fields [user]          list bullet field keys (one per line)
#   memory-profile.sh revert <field>         revert ONE bullet to its prior
#                                            value (a created bullet is removed)
#
# The optional positional user is informational only (the endpoints are
# caller-key scoped — the key decides the user, never the argument).
#
# Exit codes: 0 = ok, 1 = usage/config error, 2 = API error.
# =====================================================================
set -euo pipefail

SKILL_RUNNER_URL="${SKILL_RUNNER_URL:-http://192.168.4.54:8091}"

# Resolve the user key: env var wins, else the key file, else error.
USER_KEY="${MEMORY_PROFILE_API_KEY:-}"
if [[ -z "$USER_KEY" && -n "${MEMORY_PROFILE_KEY_FILE:-}" && -f "${MEMORY_PROFILE_KEY_FILE}" ]]; then
  USER_KEY="$(tr -d '[:space:]' < "$MEMORY_PROFILE_KEY_FILE")"
fi
if [[ -z "$USER_KEY" ]]; then
  echo "ERROR: no profile key. Set MEMORY_PROFILE_API_KEY or MEMORY_PROFILE_KEY_FILE." >&2
  exit 1
fi

json() { python3 -m json.tool 2>/dev/null || cat; }

post() {
  # post PATH [JSON_BODY]
  local path="$1" body="${2:-}"
  local args=(-s -X POST -H "X-API-Key: $USER_KEY" -H "Content-Type: application/json")
  if [[ -n "$body" ]]; then
    args+=(-d "$body")
  fi
  curl "${args[@]}" "${SKILL_RUNNER_URL}${path}"
}

usage() {
  sed -n '3,33p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
}

cmd="${1:-}"
case "$cmd" in
  show)
    post "/api/memory/profile" | json
    ;;
  history)
    shift
    [[ "${1:-}" != "" && "${1:-}" != --* ]] && shift || true
    n=20
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --n) n="$2"; shift 2;;
        *) shift;;
      esac
    done
    post "/api/memory/profile" | python3 -c "
import json,sys
d = json.load(sys.stdin)
print(json.dumps({'user_id': d.get('user_id'),
                  'history_total': d.get('history_total'),
                  'history': (d.get('history') or [])[-${n}:]},
                 indent=2))
"
    ;;
  fields)
    shift || true
    post "/api/memory/profile" | python3 -c "
import json,sys
d = json.load(sys.stdin)
for section, bullets in sorted((d.get('sections') or {}).items()):
    for key, b in sorted(bullets.items()):
        print(f\"{key}\t{section}\t{str(b.get('text',''))[:70]}\")
"
    ;;
  revert)
    shift
    field="${1:-}"
    [[ -n "$field" ]] || usage
    body=$(python3 -c "import json,sys;print(json.dumps({'field':sys.argv[1]}))" "$field")
    resp=$(post "/api/memory/profile/revert" "$body")
    echo "$resp" | json
    echo "$resp" | grep -q '"reverted": *true' || exit 2
    ;;
  *)
    usage
    ;;
esac