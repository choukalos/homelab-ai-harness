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
#   POST /api/memory/profile/bullet   -> add (the human promotion path, P1-1)
#   POST /api/memory/profile/core/approve -> approve a core section (P1-1)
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
#   memory-profile.sh core                   show the synthesized core profile
#                                            (layer 1) + steering rules (P1-1)
#   memory-profile.sh add <field> <text>     add ONE bullet — the human path
#                                            for promotion candidates (P1-1):
#                                              [--kind preference|pitfall|steer]
#                                              [--scope personal|household]
#                                              [--domain D] [--trigger T]...
#                                              [--evidence R]...
#   memory-profile.sh approve-core <section> approve a core section (freezes it
#                                            against machine re-drafting)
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
  sed -n '3,45p' "$0" | sed 's/^# \{0,1\}//'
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
  core)
    post "/api/memory/profile" | python3 -c "
import json,sys
d = json.load(sys.stdin)
print('=== core profile (layer 1 — machine drafts, Chuck approves) ===')
core = d.get('core') or {}
if not core:
    print('(none yet — the weekly profile pass drafts sections from bullets)')
for section in sorted(core):
    sec = core[section] or {}
    status = sec.get('status') or 'draft'
    print(f\"[{section}] ({status})\")
    for ln in str(sec.get('text') or '').splitlines():
        if ln.strip():
            print(f'  {ln}')
print()
print('=== steering rules (Tier C — human-added only) ===')
steer = d.get('steering') or {}
if not steer:
    print('(none — add with: memory-profile.sh add <field> \"<text>\" --kind steer)')
for key in sorted(steer):
    b = steer[key] or {}
    dom = b.get('domain') or 'general'
    scope = '' if dom == 'general' else f' [scope: {dom}]'
    print(f\"- {key}{scope}: {b.get('text','')}\")
"
    ;;
  add)
    shift
    field="${1:-}"
    text="${2:-}"
    [[ -n "$field" && -n "$text" ]] || usage
    shift 2
    kind="preference"; scope="personal"; domain="general"
    args=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --kind) kind="$2"; shift 2;;
        --scope) scope="$2"; shift 2;;
        --domain) domain="$2"; shift 2;;
        --trigger|--evidence) args+=("$1=$2"); shift 2;;
        *) shift;;
      esac
    done
    body=$(python3 - "$field" "$text" "$kind" "$scope" "$domain" "${args[@]}" <<'PYEOF'
import json, sys
field, text, kind, scope, domain = sys.argv[1:6]
rest = sys.argv[6:]
triggers = [a.split("=", 1)[1] for a in rest if a.startswith("--trigger=")]
evidence = [a.split("=", 1)[1] for a in rest if a.startswith("--evidence=")]
print(json.dumps({"field": field, "text": text, "kind": kind,
                  "scope": scope, "domain": domain,
                  "triggers": triggers, "evidence": evidence}))
PYEOF
)
    resp=$(post "/api/memory/profile/bullet" "$body")
    echo "$resp" | json
    echo "$resp" | grep -q '"added": *true' || exit 2
    ;;
  approve-core)
    shift
    section="${1:-}"
    [[ -n "$section" ]] || usage
    body=$(python3 -c "import json,sys;print(json.dumps({'section':sys.argv[1]}))" "$section")
    resp=$(post "/api/memory/profile/core/approve" "$body")
    echo "$resp" | json
    echo "$resp" | grep -q '"approved": *true' || exit 2
    ;;
  *)
    usage
    ;;
esac