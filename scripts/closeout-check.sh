#!/usr/bin/env bash
# =====================================================================
# closeout-check.sh — the session closeout checklist as ONE script.
#
# Spec: proposals/2026-12-13-session-closeout-checklist.md — runs, in
# order, printing one summary line per step:
#   1. proposal file-vs-DB drift count   (via scripts/proposal-drift-check.sh)
#   2. completed todo/plan file retirement (REPORT ONLY — never deletes)
#   3. README "Current state" date refresh check
#   4. session memory capture            (pointer — agent action)
#   5. transcript sync                   (pointer — agent action)
#   6. commit & push                     (report-only status)
#
# Read-only by design: this script mutates nothing. Retirement, memory
# capture, transcript sync, and the actual commit/push remain human/agent
# decisions (see agents-skills/docs-housekeeping/SKILL.md for the rules —
# this script measures and reports, it does not decide).
#
# Config (env var NAMES only — no secret values):
#   REPO_DIR              repo root (default: this script's repo root)
#   STALE_DAYS            "Current state" staleness threshold
#                         (default 7; a dated Current-state section older
#                         than this is reported stale)
# Proposals DB access for step 1 is delegated to proposal-drift-check.sh
# (SKILL_RUNNER_URL / MEMORY_ADMIN_API_KEY / MEMORY_ADMIN_KEY_FILE).
# =====================================================================
set -u

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
STALE_DAYS="${STALE_DAYS:-7}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$REPO_DIR" || { echo "ERROR: cannot cd to $REPO_DIR" >&2; exit 2; }

echo "=== session closeout check ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="

# --- 1. Proposal file-vs-DB drift count --------------------------------
drift_out="$("$SCRIPT_DIR/proposal-drift-check.sh" 2>&1)"
drift_rc=$?
drift_line="$(printf '%s\n' "$drift_out" | grep -E '^proposal drift: ' | tail -1)"
if printf '%s\n' "$drift_out" | grep -q '^WARNING:'; then
  printf '%s\n' "$drift_out" | grep '^WARNING:'
fi
printf 'proposal drift: %s\n' "$(printf '%s\n' "$drift_line" | sed -E 's/^proposal drift: //; s/[^0-9].*$//')"
if [[ "${drift_line#proposal drift: }" != "0" ]]; then
  printf '%s\n' "$drift_out" | grep '^DRIFT:' | sed 's/^/  /'
  echo "step 1: FAIL — fix each drift item (two-place state: file + DB row must agree)"
else
  echo "step 1: OK — no proposal drift"
fi

# --- 2. Completed todo/plan file retirement (report only) ---------------
echo "step 2: todo/plan file retirement (report only — never delete):"
found_any=0
while IFS= read -r f; do
  found_any=1
  open_boxes="$(grep -cE '^[[:space:]]*- \[ \]' "$f" 2>/dev/null || true)"
  done_boxes="$(grep -cE '^[[:space:]]*- \[[xX]\]' "$f" 2>/dev/null || true)"
  open_boxes="${open_boxes:-0}"; done_boxes="${done_boxes:-0}"
  if [[ "$open_boxes" -eq 0 && "$done_boxes" -gt 0 ]]; then
    echo "  COMPLETE  $f (${done_boxes} done, 0 open) — retire per the skill rules"
  elif [[ "$open_boxes" -eq 0 && "$done_boxes" -eq 0 ]]; then
    echo "  NO-BOXES  $f — check manually whether it is done"
  else
    echo "  OPEN      $f (${open_boxes} open, ${done_boxes} done)"
  fi
done < <(find "$REPO_DIR" -maxdepth 2 -type f \
  \( -iname 'todo*.md' -o -iname '*_todo.md' -o -iname 'TODO.md' \) \
  -not -path "$REPO_DIR/.git/*" -not -path "$REPO_DIR/node_modules/*" \
  -not -path "$REPO_DIR/tmp/*" | sort)
[[ "$found_any" -eq 0 ]] && echo "  (none found)"

# --- 3. README "Current state" date refresh ------------------------------
echo "step 3: 'Current state' date refresh:"
readme_cs=0
for doc in "$REPO_DIR/README.md" "$REPO_DIR/proposals/README.md"; do
  [[ -f "$doc" ]] || continue
  line="$(grep -nE '^#+ .*Current state' "$doc" | tail -1 || true)"
  if [[ -z "$line" ]]; then
    echo "  ${rel:-$(basename "$doc")}: NO 'Current state' section — add one (dated) if this doc describes current state"
    continue
  fi
  readme_cs=1
  rel="${doc#"$REPO_DIR/"}"
  [[ "$rel" == "$doc" ]] && rel="$(basename "$doc")"
  dated="$(printf '%s\n' "$line" | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' | head -1 || true)"
  if [[ -z "$dated" ]]; then
    echo "  $rel: 'Current state' section is UNDATED ($line) — date it"
  else
    dated_epoch="$(date -d "$dated" +%s 2>/dev/null || echo 0)"
    age_days=$(( ( $(date +%s) - dated_epoch ) / 86400 ))
    if [[ "$age_days" -gt "$STALE_DAYS" ]]; then
      echo "  $rel: 'Current state' dated $dated — ${age_days}d old (> ${STALE_DAYS}d) — refresh if work landed since"
    else
      echo "  $rel: 'Current state' dated $dated — ${age_days}d old (fresh)"
    fi
  fi
done
[[ "$readme_cs" -eq 0 ]] && echo "  (no Current-state sections found)"

# --- 4. Session memory capture (agent action — pointer only) ------------
echo "step 4: session memory capture: PENDING — run the session-memory skill"
echo "        (agents-skills/session-memory/SKILL.md): capture durable session"
echo "        outcomes via mcp_memory before ending the session."

# --- 5. Transcript sync (agent action — pointer only) --------------------
echo "step 5: transcript sync: PENDING — with the user's agreement, run the"
echo "        session-sync skill (agents-skills/session-sync/SKILL.md) to ingest"
echo "        this session's transcript (mcp_sessions sessions_ingest or the"
echo "        LAN fallback POST /api/sessions/ingest)."

# --- 6. Commit & push (report-only status) --------------------------------
echo "step 6: commit & push status (this script never commits):"
dirty="$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')"
unpushed="$(git log origin/main..HEAD --oneline 2>/dev/null | wc -l | tr -d ' ' || echo '?')"
echo "  uncommitted changes: ${dirty:-?} file(s)"
echo "  unpushed commits:    ${unpushed:-?}"
if [[ "${dirty:-0}" -gt 0 || "${unpushed:-0}" != "0" ]]; then
  echo "  ACTION: review, then commit & push per the git-flow skill (human decision)."
else
  echo "  OK — working tree clean and pushed."
fi

echo "=== closeout check complete ==="
exit 0
