# Key scheduled memory snapshots on (repo, action, date) so closed-out items are not re-recorded nightly

- slug: memory-snapshot-dedupe-key
- date: 2026-12-06
- status: applied
- applied: 2026-12-10 (pi, thor) — `policy.event_key` (component/action/dates, computed on the lesson STEM so the snapshot date is noise) + `policy.snapshot_is_restatement` (same component+action, no new dates, no new detail tokens — sha/$/%/multi-digit, not >1.5x longer). Wired into `learn_from_turn`'s harness_reflection path as a second-chance check after the similarity dedupe misses: `_snapshot_key_find` searches the write scope (raw cosine, no threshold gate) and suppresses a detail-free restatement — existing id returned, text/updated_at untouched, suppression audited via log line + `dedupe-key` writeback metric (the 'seen counter' is the metric counter + log; mem0 update would bump updated_at and misrepresent the entry as changed). Detail-bearing candidates fall through to the normal insert/merge. Failed search degrades to plain insert. Verified: the exact evidence case (the /extract_frame fact re-stated on 12-01/12-05/12-06) now suppresses; new-sha / new-date / different-action cases still insert; 33 new checks in `memory/tests/test_truncation_snapshot_key.py`; deployed with the runner rebuild, live memory E2E clean.
- target user: chuck

## What
Extend the existing memory write-time dedupe so that, in addition to exact/near text matching, a candidate fact is compared against existing facts by a normalized event key derived from (target repo/component, action verb, event date). When a scheduled snapshot produces a fact whose event key already exists and adds no new detail (no new date, no new artifact, no new status), suppress the write and increment a 'seen' counter on the existing entry instead. When the candidate does add detail, append/merge rather than create a parallel entry. Do not change scoping, privacy, or visibility rules — matching only.

## Why (evidence)
The same closed-out event — `/extract_frame` submit-time validation shipped, deployed, and closed on 2026-12-01 — was written as three separate memory facts by the scheduled snapshots on 2026-12-01, 2026-12-05, and 2026-12-06, each re-stating the completed work as if new; this inflates the memory set and forces manual supersede cleanup.

Evidence refs:
- memory:0fc144f6-8ca1-488c-9449-c4ccd2a291e6
- memory:3d555361-1552-4da1-be90-e303d86a35d4
- memory:71eeafd2-9068-48cb-914b-1c01a9a7aa31

## Risk + rollback
Medium — over-aggressive keying could swallow a genuinely new update to a long-running item. Mitigated by the 'adds detail -> merge' branch and by logging every suppression so suppressed writes are auditable. Rollback: disable key-based matching and revert to text-only dedupe; already-written entries are untouched.

## Files touched
- agents-skills/proposals/memory-snapshot-dedupe-key.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._
