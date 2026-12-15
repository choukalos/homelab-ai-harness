# Run a deterministic state check before resuming work after a crash

- slug: crash-resume-state-check
- date: 2026-12-13
- status: applied
- applied: 2026-12-15 — implemented: scripts/session-resume-check.sh (read-only crash-resume state check: git status/log/unpushed, kanban In-Progress/paused cards, handoff/plan docs newer than the last commit, latest transcript tail) + docs/harness/SESSION_RESUME.md documented as the mandatory first step of any crash-resume request (referenced from docs/harness/README.md).
- target user: chuck

## What
Add scripts/session-resume-check.sh (read-only) that prints, in order: `git status --porcelain`, `git log -1 --oneline`, unpushed commits (`git log origin/main..HEAD --oneline`), kanban In-Progress/paused cards, handoff/plan docs newer than the last commit, and the last ~20 lines of the most recent pi transcript; document it in docs/harness/SESSION_RESUME.md as the mandatory first step of any 'you crashed, pick up where you left off' request, including re-delivering a closeout summary lost to the crash.

## Why (evidence)
Both sessions ingested this week opened with a crash-resume request (2026-12-10 17:21 and 22:11); each required manual reconstruction across git, the board, handover docs and transcript tails, and one session lost its closing summary entirely.

Evidence refs:
- session:2026-12-10T22-11-02-200Z_01a26202-85b6-77ee-94af-7902382ae356
- session:2026-12-10T17-21-03-439Z_01a260f9-09cd-739c-b1b7-1572f350a56d

## Prediction (falsifiable — checked next cycle)
The next session that opens with a crash-resume request runs the check before any implementation step: `grep -c 'session-resume-check' <newest ingested session transcript>` >= 1 within the first assistant tool calls; baseline this week was 0 of 2 crash-resume sessions using a scripted check.

## Risk + rollback
Read-only checks that may report noise on a clean tree; rollback is deleting the script and doc section (no writes, no service changes).

## Eval
_(no golden-suite case matched this proposal yet — run the suite before accept/dismiss per docs/harness/EVAL_PROTOCOL.md: `python3 evals/golden.py run --tag <before> --live`, apply, `--tag <after> --live`, `compare`)..._

## Files touched
- scripts/session-resume-check.sh
- docs/harness/SESSION_RESUME.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._
