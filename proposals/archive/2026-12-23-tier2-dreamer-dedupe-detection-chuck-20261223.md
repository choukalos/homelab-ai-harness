# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261223
- date: 2026-12-23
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
- 10c40d64-ae74-4607-8d14-8a1837f8848c
- 2cc344c4-f096-416a-9221-00a6b8d71488

## Risk + rollback
Low risk: this is a record only — nothing is applied by the dreamer. Rollback = dismiss the proposal (cli/proposals.sh dismiss). A later human-applied change carries its own risk assessment.

## Files touched
- (decided at apply time by a human)

## Dismissed (2026-12-24, chuck)

Stale duplicate — superseded by the applied `tier2-dreamer-dedupe-detection-chuck-20261224` proposal, which records the source-aware dedupe fix and verification. This row carried the same two evidence IDs as the Dec 22 and Dec 24 records; no independent work remained.

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._
