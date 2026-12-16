# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261216
- date: 2026-12-16
- status: applied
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
- 042c1edd-ffbe-4a55-9c77-e89cf55df093
- 3dfff914-c43e-4cc5-aaa1-dc2e434bcfa9
- 0a438198-bafd-4234-a7ca-669eded7e91f
- a677bde2-9788-4aaa-93fa-7b097f86e0b8
- 47bf31bc-c298-485f-98ff-3b25da59aa12
- 5c94b18a-ab4b-4ee4-93c2-49ccdf6bcba1
- 643019d5-a2e6-41c1-8e82-ad4f67b13bd5
- 76b04e4c-bb09-4c9b-8d5c-1811b2640f14
- 96deca66-b3a5-47c8-b590-e6781c548d3e

## Risk + rollback
Low risk: this is a record only — nothing is applied by the dreamer. Rollback = dismiss the proposal (cli/proposals.sh dismiss). A later human-applied change carries its own risk assessment.

## Files touched
- (decided at apply time by a human)

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._

## Applied (2026-12-16, chuck-directed review)

Reviewed as chuck asked ("review the dedup logic and see if changes are
needed there"). Findings — all 9 evidence refs are `source=scheduled`
recent_activity facts: the write-time guard did NOT miss them; they are
the pre-fix re-summarization accumulation that yesterday's lifecycle
deploy (recent-activity fact lifecycle, replace semantics — commit
c21d15b) stops at the source. The review DID find one real detection
gap on a different path: the dreamer's own synthesis pass re-wrote
identical pattern facts nightly (re-confirmation containment diluted by
statement boilerplate) — fixed in
tier2-dreamer-synthesis-reconfirmation-fix-chuck-20261216. Stale-twin
backlog cleared same session (26 deletes, duplication pass 32 → 0).
No policy.py change needed: `snapshot_is_restatement` behaved correctly
on the evidence it was given.
