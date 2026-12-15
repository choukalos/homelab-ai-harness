# Fail the security scan when scratch/tmp artifacts live inside the homelab repo

- slug: repo-tmp-artifact-guard
- date: 2026-12-13
- status: applied
- applied: 2026-12-15 — implemented: repo-hygiene assertion group in scripts/security-scan.sh (check_repo_hygiene — the scan's only exit-code driver: tmp/ dirs, *.bak* files, scratch handoff/plan/verification markdown outside docs/, transcript files) + REPO_HYGIENE_EXCLUDES/REPO_HYGIENE_TOOL_OUTPUT in scripts/security-scan.conf + the scratch-artifact rule in agents-skills/docs-housekeeping/SKILL.md. 2026-12-15 false-positive follow-up: tmp/pi-long-task/ (tool output) and docs/ markdown excluded; stray scratch moved to /home/chuck/workspace. Verified: repo-hygiene group passes clean on the tree; fixture exits 1 on real scratch.
- target user: chuck

## What
Add a `repo-hygiene` assertion group to scripts/security-scan.sh that exits non-zero when scratch artifacts (a tmp/ directory, *.bak files, handoff/plan/verification markdown, or transcript files) are present under the homelab repo root, and add one rule line to agents-skills/docs-housekeeping/SKILL.md: scratch and handoff artifacts are written to /home/chuck/workspace, never under /home/chuck/homelab (the checked-in tree).

## Why (evidence)
On 2026-12-10 Chuck flagged that the assistant kept a tmp/ folder inside the homelab repo as bad hygiene with secret-leak risk; the same day's closeout also had to clean todo/plan files out of the repo.

Evidence refs:
- session:2026-12-10T17-21-03-439Z_01a260f9-09cd-739c-b1b7-1572f350a56d
- user:2026-12-10 "Its bad hygene to have it under the homelab (/home/chuck/homelab) directory structure as thats what we check into github and you may be leaking secrets/etc."

## Prediction (falsifiable — checked next cycle)
After applying, `bash scripts/security-scan.sh` prints a `repo-hygiene` group; with a fixture it exits non-zero and names the offending path, and on the clean tree it exits 0. Measured by: `mkdir -p tmp && touch tmp/probe.md; bash scripts/security-scan.sh; echo $?` (expect non-zero), then `rm -rf tmp; bash scripts/security-scan.sh; echo $?` (expect 0).

## Risk + rollback
False positives on legitimately tracked docs; the group is additive and exit-code only, so rollback is `git revert` of the scanner commit with no runtime behavior change.

## Eval
_(no golden-suite case matched this proposal yet — run the suite before accept/dismiss per docs/harness/EVAL_PROTOCOL.md: `python3 evals/golden.py run --tag <before> --live`, apply, `--tag <after> --live`, `compare`)..._

## Files touched
- scripts/security-scan.sh
- agents-skills/docs-housekeeping/SKILL.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._
