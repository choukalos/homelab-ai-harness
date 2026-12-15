#!/usr/bin/env bash
# session-resume-check.sh — read-only crash-resume state check.
#
# Proposal: proposals/2026-12-13-crash-resume-state-check.md
# Doc:      docs/harness/SESSION_RESUME.md
#
# Prints, IN ORDER, the six sections a "you crashed, pick up where you left
# off" session needs to reconstruct state without manual archaeology:
#   1. git status --porcelain                (uncommitted working tree)
#   2. git log -1 --oneline                  (last commit)
#   3. unpushed commits                      (origin/main..HEAD)
#   4. kanban In-Progress/paused cards       (mcp_kanban read-only GUI)
#   5. handoff/plan docs newer than the last commit
#   6. last ~20 lines of the most recent pi transcript
#
# STRICTLY READ-ONLY: no writes, no restarts, no service changes.
# Secrets: configuration is by env var NAMES only — no secret values here.
#   REPO_DIR        repo to inspect        (default: this script's repo root)
#   KANBAN_GUI_URL  kanban read-only GUI   (default: http://192.168.4.54:3000)
#   PI_SESSIONS_DIR pi sessions root       (default: ~/.pi/agent/sessions)
#   TRANSCRIPT_TAIL transcript lines shown (default: 20)
set -u

REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
KANBAN_GUI_URL="${KANBAN_GUI_URL:-http://192.168.4.54:3000}"
PI_SESSIONS_DIR="${PI_SESSIONS_DIR:-$HOME/.pi/agent/sessions}"
TRANSCRIPT_TAIL="${TRANSCRIPT_TAIL:-20}"

hr() { printf -- '------------------------------------------------------------\n'; }
section() { printf '\n== %s ==\n' "$1"; }

cd "$REPO_DIR" || { echo "cannot cd to $REPO_DIR" >&2; exit 1; }

# --- 1. Working tree ------------------------------------------------------
section "1. git status --porcelain"
git status --porcelain
[ -n "$(git status --porcelain)" ] || echo "(clean tree)"

# --- 2. Last commit -------------------------------------------------------
section "2. git log -1 --oneline (HEAD)"
git log -1 --oneline

# --- 3. Unpushed commits --------------------------------------------------
section "3. unpushed commits (origin/main..HEAD)"
if git rev-parse --verify -q origin/main >/dev/null; then
  unpushed="$(git log origin/main..HEAD --oneline)"
  if [ -n "$unpushed" ]; then
    printf '%s\n' "$unpushed"
  else
    echo "(none — HEAD is pushed or equal to origin/main)"
  fi
else
  echo "(origin/main not found locally — run 'git fetch' if this matters)"
fi

# --- 4. Kanban In-Progress / paused cards ---------------------------------
section "4. kanban in-progress / paused cards (read-only GUI)"
board_html="$(curl -s -m 10 "$KANBAN_GUI_URL/" 2>/dev/null || true)"
if [ -z "$board_html" ]; then
  echo "(kanban GUI unreachable at $KANBAN_GUI_URL — check board state manually)"
else
  in_progress="$(printf '%s\n' "$board_html" \
    | sed -n '/<h2>Running/,/<\/section>/p' \
    | grep -E 'class="card-title"' \
    | sed -E 's/.*<div class="card-title">([^<]*)<\/div>.*/  - \1/' || true)"
  if [ -n "$in_progress" ]; then
    printf '%s\n' "$in_progress"
  else
    echo "(no cards in the Running column)"
  fi
  paused="$(printf '%s\n' "$board_html" | grep -c 'badge">paused' || true)"
  echo "paused cards on the board: ${paused:-0}"
fi

# --- 5. Handoff/plan docs newer than the last commit ----------------------
section "5. handoff/plan docs newer than the last commit"
last_commit_time="$(git log -1 --format=%cI)"
recent_docs="$(find "$REPO_DIR" \( -path "$REPO_DIR/.git" -o -path "$REPO_DIR/node_modules" \) -prune -o -type f \
  \( -iname 'handoff*.md' -o -iname '*plan*.md' -o -iname 'todo*.md' -o -iname 'task_result*.md' \
     -o -ipath '*pi-long-task*/todo.md' \) \
  -newermt "$last_commit_time" -print 2>/dev/null | sed "s|^$REPO_DIR/||" | sort || true)"
if [ -n "$recent_docs" ]; then
  printf '%s\n' "$recent_docs" | sed 's/^/  - /'
  echo "(these changed since $last_commit_time — likely mid-flight plans/handoffs)"
else
  echo "(none newer than the last commit)"
fi

# --- 6. Tail of the most recent pi transcript -----------------------------
section "6. last $TRANSCRIPT_TAIL lines of the most recent pi transcript"
latest_transcript="$(find "$PI_SESSIONS_DIR" -maxdepth 2 -type f -name '*.jsonl' -printf '%T@ %p\n' 2>/dev/null \
  | sort -rn | head -1 | cut -d' ' -f2- || true)"
if [ -z "$latest_transcript" ]; then
  echo "(no pi transcripts found under $PI_SESSIONS_DIR)"
else
  echo "file: $latest_transcript"
  if command -v jq >/dev/null 2>&1; then
    tail -n "$TRANSCRIPT_TAIL" "$latest_transcript" | jq -r '
      def txt:
        if (.message.content | type) == "string" then .message.content
        elif (.message.content | type) == "array" then
          [ .message.content[]? | select(.type == "text") | .text ] | join(" ")
        else "" end;
      select(.message != null)
      | "  [\(.timestamp // "?")] \(.message.role // .type // "?"): \((txt // "") | gsub("\\s+"; " ") | .[0:160])"
    ' 2>/dev/null | head -n "$TRANSCRIPT_TAIL" \
      || tail -n "$TRANSCRIPT_TAIL" "$latest_transcript" | cut -c1-200
  else
    tail -n "$TRANSCRIPT_TAIL" "$latest_transcript" | cut -c1-200
  fi
fi

hr
echo "session-resume-check complete (read-only). Review each section, then"
echo "re-deliver any closeout summary lost to the crash — see"
echo "docs/harness/SESSION_RESUME.md."
