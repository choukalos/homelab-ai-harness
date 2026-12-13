#!/usr/bin/env bash
# =====================================================================
# memory-lessons.sh — CLI wrapper for the P1-2 skill-scoped lesson
# endpoints (harness_todo P1-2 procedural memory; store:
# skills/runner/memory/lessons.py under MEMORY_LESSONS_DIR /
# MEMORY_PROFILE_DIR — outside the repo, 0600).
#
# Talks to the skill-runner's USER-key-scoped lesson endpoints (same
# auth model as cli/memory-profile.sh):
#
#   POST /api/memory/lessons            -> list/query lessons
#   POST /api/memory/lessons/validate   -> promote a candidate (HUMAN
#                                          sign-off; shared = Tier C)
#
# Config (env vars):
#   SKILL_RUNNER_URL       base URL (default http://192.168.4.54:8091)
#   MEMORY_PROFILE_API_KEY the USER key to authenticate with (or read
#                          from MEMORY_PROFILE_KEY_FILE — the same key
#                          the profile CLI uses; the endpoints are
#                          per-user by construction).
#
# Usage:
#   memory-lessons.sh list [--skill S] [--status S] [--category C]
#                          list/query lessons (validated first;
#                          candidates labeled)
#   memory-lessons.sh rendered [--skill S] [--budget N]
#                          the compact injection block (skill startup)
#   memory-lessons.sh show <id>       one lesson row (JSON)
#   memory-lessons.sh validate <id>   promote a candidate to validated
#                          (HUMAN path — the loop never validates;
#                          shared-scope validation is Tier C and is
#                          logged in the uniform tier log)
#   memory-lessons.sh stats           counts by skill + status
#
# The loop-side writes (harness_reflection skill_lessons candidates,
# archive seeding) never touch this CLI: candidates enter only via the
# reflection run / seed_lessons; validation is always human.
#
# Exit codes: 0 = ok, 1 = usage/config error, 2 = API error.
# =====================================================================
set -euo pipefail

SKILL_RUNNER_URL="${SKILL_RUNNER_URL:-http://192.168.4.54:8091}"

USER_KEY="${MEMORY_PROFILE_API_KEY:-}"
if [[ -z "$USER_KEY" && -n "${MEMORY_PROFILE_KEY_FILE:-}" && -f "${MEMORY_PROFILE_KEY_FILE}" ]]; then
  USER_KEY="$(tr -d '[:space:]' < "$MEMORY_PROFILE_KEY_FILE")"
fi
if [[ -z "$USER_KEY" ]]; then
  echo "ERROR: no lessons key. Set MEMORY_PROFILE_API_KEY or MEMORY_PROFILE_KEY_FILE." >&2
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
  sed -n '3,42p' "$0" | sed 's/^# \{0,1\}//'
  exit 1
}

# Parse --flag value pairs into a JSON payload via python3.
build_body() {
  python3 - "$@" <<'PYEOF'
import json, sys
body = {}
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--skill" and i + 1 < len(args):
        body["skill"] = args[i + 1]; i += 2
    elif args[i] == "--status" and i + 1 < len(args):
        body["status"] = args[i + 1]; i += 2
    elif args[i] == "--category" and i + 1 < len(args):
        body["category"] = args[i + 1]; i += 2
    elif args[i] == "--budget" and i + 1 < len(args):
        body["budget_tokens"] = int(args[i + 1]); i += 2
    else:
        i += 1
print(json.dumps(body))
PYEOF
}

cmd="${1:-}"
case "$cmd" in
  list)
    shift
    body=$(build_body "$@")
    post "/api/memory/lessons" "$body" | json
    ;;
  rendered)
    shift
    body=$(build_body "$@")
    post "/api/memory/lessons" "$body" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print(d.get('rendered') or '(no lessons fit the budget)')
"
    ;;
  show)
    shift
    want="${1:-}"
    [[ -n "$want" ]] || usage
    post "/api/memory/lessons" "{}" | python3 -c "
import json, sys
d = json.load(sys.stdin)
for l in d.get('lessons') or []:
    if str(l.get('id')) == '${want}':
        print(json.dumps(l, indent=2))
        break
else:
    print('(no such lesson)', file=sys.stderr)
    sys.exit(2)
"
    ;;
  validate)
    shift
    lid="${1:-}"
    [[ -n "$lid" ]] || usage
    body=$(python3 -c "import json,sys;print(json.dumps({'id':sys.argv[1]}))" "$lid")
    resp=$(post "/api/memory/lessons/validate" "$body")
    echo "$resp" | json
    echo "$resp" | grep -q '"ok": *true' || exit 2
    ;;
  stats)
    post "/api/memory/lessons" '{"limit":50}' | python3 -c "
import json, sys
d = json.load(sys.stdin)
by_skill, by_status = {}, {}
for l in d.get('lessons') or []:
    by_skill[l.get('skill')] = by_skill.get(l.get('skill'), 0) + 1
    by_status[l.get('status')] = by_status.get(l.get('status'), 0) + 1
print(json.dumps({'count': d.get('count'), 'by_skill': by_skill,
                  'by_status': by_status}, indent=2))
"
    ;;
  *)
    usage
    ;;
esac