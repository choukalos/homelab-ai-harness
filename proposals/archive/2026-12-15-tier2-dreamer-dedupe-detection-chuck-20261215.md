# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261215
- date: 2026-12-15
- status: dismissed
- type: harness-behavior
- tier: 2
- source: memory_dreamer (memory dreaming loop — propose-only)
- target user: chuck
- scope: private

## What
Review the write-time dedupe/supersede detection (skills/runner/memory/policy.py: is_supersede / snapshot_is_restatement) — the dream pass found stored pairs the write-time guard should have caught. Any policy change is propose-only until a human applies it.

## Why (rationale + evidence)
write-time dedupe detection (policy.snapshot_is_restatement) missed a stored restatement — review the dedupe policy; any change is propose-only via proposals/

Evidence refs:
- 643019d5-a2e6-41c1-8e82-ad4f67b13bd5
- 96deca66-b3a5-47c8-b590-e6781c548d3e
- c0d36886-dcc5-4154-8c6b-86ad49950e83
- c94b0f9b-2cb6-47a3-8cae-90c9b2f7b22f

## Risk + rollback
Low risk: this is a record only — nothing is applied by the dreamer. Rollback = dismiss the proposal (cli/proposals.sh dismiss). A later human-applied change carries its own risk assessment.

## Files touched
- (decided at apply time by a human)

## Dismissed (2026-12-15, chuck)

Superseded — duplicate of `tier2-dreamer-dedupe-detection-chuck-20261214`
(strict superset: same body, two extra evidence refs), and both record the
review completed 2026-12-13 (commits `de622bf` + `eedb2e9`: root cause
identified, 33 deletes, 48 -> 0 flagged pairs; original proposal dismissed
as review-complete). The genuine fixes live on as the accepted follow-ups
`tier2-recent-activity-fact-lifecycle-chuck-20261213` (root cause) and
`tier2-dedupe-wording-arm-floor-chuck-20261213` (guard hardening).

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._
