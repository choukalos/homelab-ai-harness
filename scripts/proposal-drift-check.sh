#!/usr/bin/env bash
# =====================================================================
# proposal-drift-check.sh — detect drift between the proposal markdown
# files and the `proposals` MySQL table (the two-place state).
#
# Spec: proposals/2026-12-13-session-closeout-checklist.md and
# agents-skills/docs-housekeeping/SKILL.md ("Proposal lifecycle").
# The lifecycle rules live in that skill + proposals/README.md; this
# script only MEASURES agreement — it never mutates anything.
#
# Drift checks (each finding = 1 drift item):
#   A. two-place status disagreement: the file's base status word (first
#      token of `- status:`; annotations like "applied (2026-11-21 — …)"
#      are the norm) != DB row status
#   B. archive placement: applied/dismissed status but file not in
#      proposals/archive/ (or file in archive/ with open/accepted status)
#   C. missing half: file without a DB row, or DB row without a file
#   D. missing evidence: DB status applied but the file carries no
#      `applied:`/`reviewed:` metadata line and no "Applied" section
#
# Config (env var NAMES only — no secret values):
#   SKILL_RUNNER_URL      runner base URL (default http://192.168.4.54:8091)
#   MEMORY_ADMIN_API_KEY  admin key, or read from:
#   MEMORY_ADMIN_KEY_FILE path to a file containing the admin key
#   REPO_DIR              repo root (default: this script's repo root)
#
# Output: detail lines per finding, then a final summary line
#   proposal drift: N
# Exit codes: 0 = no drift, 1 = drift found (2 = internal error).
# When the DB is unreachable the file-side checks still run and a
# warning is printed (degrade, never fail — same pattern as the runner).
# =====================================================================
set -u

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SKILL_RUNNER_URL="${SKILL_RUNNER_URL:-http://192.168.4.54:8091}"

ADMIN_KEY="${MEMORY_ADMIN_API_KEY:-}"
if [[ -z "$ADMIN_KEY" && -n "${MEMORY_ADMIN_KEY_FILE:-}" && -f "${MEMORY_ADMIN_KEY_FILE}" ]]; then
  ADMIN_KEY="$(tr -d '[:space:]' < "$MEMORY_ADMIN_KEY_FILE")"
fi

PROPOSALS_DIR="$REPO_DIR/proposals"
[[ -d "$PROPOSALS_DIR" ]] || { echo "ERROR: $PROPOSALS_DIR not found" >&2; exit 2; }

# --- Fetch DB rows (slug<TAB>status), best effort ---------------------
db_file="$(mktemp)"
trap 'rm -f "$db_file"' EXIT
db_ok=0
if [[ -n "$ADMIN_KEY" ]]; then
  body="$(curl -s -m 10 -H "X-API-Key: $ADMIN_KEY" \
    "$SKILL_RUNNER_URL/api/proposals?limit=500" 2>/dev/null || true)"
  if printf '%s' "$body" | jq -e '.proposals' >/dev/null 2>&1; then
    printf '%s' "$body" | jq -r '.proposals[] | [.slug, .status] | @tsv' > "$db_file"
    db_ok=1
  fi
fi
if [[ "$db_ok" -ne 1 ]]; then
  echo "WARNING: proposals DB unavailable (no admin key or runner unreachable) —"
  echo "         file-side checks only; row-vs-file drift cannot be measured."
  : > "$db_file"
fi

# --- Helpers -----------------------------------------------------------
field() { # field NAME FILE -> first "- NAME: value" value
  grep -m1 -E "^[[:space:]]*-[[:space:]]+$1:" "$2" 2>/dev/null \
    | sed -E "s/^[[:space:]]*-[[:space:]]+$1:[[:space:]]*//" | tr -d '\r'
}

findings=0
report() { echo "DRIFT: $1"; findings=$((findings + 1)); }

# Indexed lookups built from the DB dump
db_status() { awk -F'\t' -v s="$1" '$1 == s { print $2; exit }' "$db_file"; }

# --- Walk every proposal file (active + archive) ----------------------
declare -A seen_files=()
while IFS= read -r f; do
  base="$(basename "$f")"
  [[ "$base" == "README.md" ]] && continue
  slug="$(field slug "$f")"
  status="$(field status "$f")"
  if [[ -z "$slug" ]]; then
    report "$base has no '- slug:' metadata line (slug is the canonical key)"
    continue
  fi
  seen_files["$slug"]="$f"

  in_archive=0
  [[ "$f" == "$PROPOSALS_DIR/archive/"* ]] && in_archive=1

  row_status="$(db_status "$slug")"

  # The file's base status = first token (annotations are common and fine).
  base_status="$(printf '%s' "$status" | awk '{print $1}')"

  # C. file without a DB row (only measurable when the DB is reachable)
  if [[ "$db_ok" -ne 1 ]]; then
    :
  elif [[ -z "$row_status" ]]; then
    report "$slug ($base): file exists but NO proposals DB row"
  else
    # A. status disagreement (compare the BASE status word only)
    if [[ -n "$base_status" && "$base_status" != "$row_status" ]]; then
      report "$slug ($base): file base status '$base_status' != DB status '$row_status'"
    fi
    # B. archive placement (use the DB status as canonical when they differ)
    eff="$row_status"
    case "$eff" in
      applied|dismissed)
        [[ "$in_archive" -eq 1 ]] || report "$slug ($base): status '$eff' but file not in proposals/archive/"
        # D. applied needs an evidence record (applied:/reviewed: line or section)
        if [[ "$eff" == "applied" ]]; then
          if ! grep -qE '^[[:space:]]*-[[:space:]]+(applied|reviewed):' "$f" \
             && ! grep -qE '^##+ .*[Aa]pplied' "$f"; then
            report "$slug ($base): applied but NO 'applied:'/'reviewed:' evidence line/section"
          fi
        fi
        ;;
      open|accepted)
        [[ "$in_archive" -eq 0 ]] || report "$slug ($base): status '$eff' but file sits in proposals/archive/" ;;
    esac
  fi
done < <(find "$PROPOSALS_DIR" -maxdepth 2 -type f -name '*.md' | sort)

# --- C (other direction): DB rows without any file --------------------
while IFS=$'\t' read -r slug status; do
  [[ -n "$slug" ]] || continue
  if [[ -z "${seen_files[$slug]:-}" ]]; then
    report "$slug (DB status '$status'): DB row exists but NO markdown file in proposals/ or archive/"
  fi
done < "$db_file"

echo "proposal drift: $findings"
[[ "$findings" -eq 0 ]] && exit 0 || exit 1
