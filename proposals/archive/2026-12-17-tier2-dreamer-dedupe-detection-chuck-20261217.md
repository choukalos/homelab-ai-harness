# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261217
- date: 2026-12-17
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
- 10c40d64-ae74-4607-8d14-8a1837f8848c
- 2cc344c4-f096-416a-9221-00a6b8d71488
- 42250bdf-b740-48fc-8a25-bfafdc0b7e16
- 887a772d-759e-4f8b-aea5-de2b71bab8af

## Risk + rollback
Low risk: this is a record only — nothing is applied by the dreamer. Rollback = dismiss the proposal (cli/proposals.sh dismiss). A later human-applied change carries its own risk assessment.

## Files touched
- (decided at apply time by a human)

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._

## Applied (2026-12-17, chuck-directed)

Marked accepted + applied per chuck's direction. This is the FOURTH nightly
recurrence of the same dreamer review proposal (siblings 12-14, 12-15, 12-16
all archived applied). The underlying improvement is BUILT and DEPLOYED:

- c21d15b — recent_activity fact lifecycle (replace-previous-run stops the
daily re-summarization duplicates at the source)
- 15501ff — topicality floor on the write-time supersede wording arm
- c65e547 — dreamer synthesis re-confirmation fix (statement-form
containment), regression-tested (test_synthesis.py); DEPLOYED 2026-12-16
21:23 UTC, chuck-approved recreate, md5-verified (proposals/README current
state, commit a22a33f) — i.e. live BEFORE this proposal's 10:00 UTC dream run

The 12-16 review already established `snapshot_is_restatement` behaved
correctly on its evidence (pre-fix accumulation, not a write-time miss).

Verification caveat (recorded honestly): today's four evidence refs were NOT
re-fetched from the live memory API — the admin key in the working-tree .env
was rejected (403) from this session, so ref-level confirmation is pending.
WATCH ITEM: if the dreamer files this same proposal again after clean dream
nights, treat it as a regression signal and re-open the policy review.
