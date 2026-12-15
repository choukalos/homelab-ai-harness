# SESSION_RESUME.md — crash-resume procedure

> Source: `proposals/2026-12-13-crash-resume-state-check.md` (open Tier-1
> proposal). This is the authoritative procedure for resuming work after a
> crash or session loss.

## The mandatory first step

Any "you crashed — pick up where you left off" request (or any session
opening that implies prior in-flight work) MUST begin with:

```bash
scripts/session-resume-check.sh
```

Run this BEFORE any implementation step. It is strictly read-only (no
writes, no restarts, no service changes) and prints, in order:

1. **`git status --porcelain`** — the uncommitted working tree (what the
   crashed session left mid-edit).
2. **`git log -1 --oneline`** — the last commit (the last durable state).
3. **Unpushed commits** (`git log origin/main..HEAD --oneline`) — work
   that exists locally but not on the remote.
4. **Kanban In-Progress/paused cards** — board state from the read-only
   `mcp_kanban` GUI (`KANBAN_GUI_URL`, default
   `http://192.168.4.54:3000`); paused cards stay paused until explicitly
   resumed.
5. **Handoff/plan docs newer than the last commit** — TODO/plan/handoff/
   task-result markdown changed since HEAD; these usually name the exact
   in-flight task and its remaining checklist.
6. **Last ~20 lines of the most recent pi transcript** — the tail of the
   newest session under `~/.pi/agent/sessions/` (`PI_SESSIONS_DIR`),
   showing where the crashed session actually stopped.

Configuration is by env var NAMES only: `REPO_DIR`, `KANBAN_GUI_URL`,
`PI_SESSIONS_DIR`, `TRANSCRIPT_TAIL`. No secret values.

## After the check: reconstruct, then re-deliver the closeout

1. Read the six sections and identify the in-flight task from the newest
   plan/handoff doc (section 5) and the transcript tail (section 6).
2. Verify uncommitted changes (section 1) belong to that task — do NOT
   revert or "clean up" another session's working-tree changes; the prior
   TODO file's constraints (e.g. untouched surfaces like
   `litellm/config.yml`, grafana dashboards) still apply.
3. Continue from the first incomplete checklist item in the plan file,
   not from the beginning.
4. **Re-deliver the closeout summary if the crash lost it.** One known
   failure mode (2026-12-10 sessions) is a session that completed its work
   but lost its closing summary entirely to the crash. If the transcript
   tail or plan file shows work reached a Done/verified state but no
   summary was delivered, reconstruct the summary from: the working-tree
   diff, the plan file's verification evidence, and the transcript tail —
   and deliver it to the user before starting anything new. A closeout
   summary is part of the task's output; a crash does not cancel it.

## Why (evidence)

Both sessions ingested the week of 2026-12-07 opened with a crash-resume
request (2026-12-10 17:21 and 22:11); each required manual reconstruction
across git, the board, handover docs, and transcript tails, and one session
lost its closing summary entirely. See the proposal for evidence refs.

## Rollback

Read-only checks that may report noise on a clean tree; rollback is
deleting `scripts/session-resume-check.sh` and this doc (no writes, no
service changes).
