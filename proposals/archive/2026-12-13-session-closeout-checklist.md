# Make session closeout one scripted checklist instead of an ad-hoc pass

- slug: session-closeout-checklist
- date: 2026-12-13
- status: applied
- applied: 2026-12-15 — implemented: scripts/closeout-check.sh (one-run closeout checklist: proposal file-vs-DB drift via scripts/proposal-drift-check.sh, todo/plan retirement report-only, README Current-state check, memory-capture + transcript-sync pointers, commit & push status) + the "Session closeout checklist" section in agents-skills/docs-housekeeping/SKILL.md.
- target user: chuck

## What
Add scripts/closeout-check.sh plus a checklist section in agents-skills/docs-housekeeping/SKILL.md that runs, in order and printing one summary line per step: proposal file-vs-DB drift count (new scripts/proposal-drift-check.sh), completed todo/plan file retirement (report only, never delete), README 'Current state' date refresh, session memory capture, transcript sync, then commit & push.

## Why (evidence)
Chuck asked for closeout twice in the window ('Please do the session close out, commit and push those changes, cleaned up docs, etc.' and 'make sure you've updated our documentation, removed your todo/plan files'); the 2026-12-10 closeout still found 3 proposal drift items and a stale README Current-state section by hand.

Evidence refs:
- session:2026-12-10T22-11-02-200Z_01a26202-85b6-77ee-94af-7902382ae356
- session:2026-12-10T17-21-03-439Z_01a260f9-09cd-739c-b1b7-1572f350a56d

## Prediction (falsifiable — checked next cycle)
On the next closeout, `bash scripts/closeout-check.sh` prints `proposal drift: 0` and an explicit todo-retirement list in a single run, replacing the multi-step manual audit that found 3 drift items on 2026-12-10; measured by running the script on the current tree and comparing its one-run output to that manual audit.

## Risk + rollback
Could over-clean intentionally-open todos (mcp_admin_todo.md, security_todo.md, todo_homebridge.md are legitimately open) - the script must report, not delete; rollback is reverting the doc/script commit.

## Eval
_(no golden-suite case matched this proposal yet — run the suite before accept/dismiss per docs/harness/EVAL_PROTOCOL.md: `python3 evals/golden.py run --tag <before> --live`, apply, `--tag <after> --live`, `compare`)..._

## Files touched
- scripts/closeout-check.sh
- scripts/proposal-drift-check.sh
- agents-skills/docs-housekeeping/SKILL.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._
