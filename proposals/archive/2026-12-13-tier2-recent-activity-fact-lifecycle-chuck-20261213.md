# recent_activity: fact lifecycle — stop the daily re-regeneration of duplicate events (propose-only)

- slug: tier2-recent-activity-fact-lifecycle-chuck-20261213
- date: 2026-12-13
- tier: 2
- status: applied
- type: harness-behavior
- source: dreamer-dedupe review (tier2-dreamer-dedupe-detection-chuck-20261212, review 2026-12-13, recommendation 4b)
- target user: chuck
- scope: private

## What

Fix the duplicate-memory accumulation at its source. `recent_activity`
(scheduler, daily 17:00 CT) writes LLM-extracted facts with
`source="scheduled"` on EVERY run — it re-summarizes the lookback window,
so events inside the window get re-stated as new fact variants daily. The
write-time dedupe guard covers only `source="harness_reflection"` +
`infer=False` deterministic writes (interface.py dedupe gate), and mem0's
own LLM dedupe does not consolidate these self-contained dated sentences —
so the same events accumulate as near-duplicates.

Recommendation (skill-side, minimal): the skill owns the lifecycle of its
own facts — e.g. tag the facts it writes (metadata marker) and on each run
either UPDATE the existing recent-activity fact(s) in place instead of
appending, or delete the previous run's tagged facts before writing the
new one (replace semantics). No write-path change.

Alternatives considered:
- (b) post-extraction restatement check in `learn_from_turn` for
  `source="scheduled"` writes — benefits every infer=True source, but it
  is a larger write-path change and widens the unbounded
  `supersed\w*` wording-arm blast radius; land
  `tier2-dedupe-wording-arm-floor-chuck-20261213` FIRST if this route is
  ever chosen.
- (c) shrink the lookback window — reduces but does not eliminate
  regeneration; loses cross-day coverage.

## Why (rationale + evidence)

- 2026-12-13 dreamer-dedupe review (proposal
  `tier2-dreamer-dedupe-detection-chuck-20261212`, review section): the
  current detector re-run on the live 224-fact corpus flagged 48 GENUINE
  duplicate pairs; 43/48 involve `scheduled`/`pi_chat` facts dated
  2026-12-05→12-12 — post-guard, i.e. accumulating NOW.
- Clusters: STATIC SAINTS x5, reflection-count x5, kb_medical x5, kanban
  discard_idea x5, extract_frame x4, creative_spend x4, kb_ingest x4,
  office-admin x4, scheduler-guard x3, roadtrip x2, retirement-PDF x2,
  media_generate_shot x2, charter x2, publish_file x2.
- Write path: `skills/recent_activity/skill.py` `_mem0_write` →
  `interface.learn_from_turn(source="scheduled", <work-log extraction
  prompt>)`; the interface.py dedupe gate requires
  `source == "harness_reflection"` and `not infer` (docstring: "Other
  sources ... and infer=True extractions are untouched").
- Backlog cleanup (26 stale twins, recommendation 4a) is accepted and
  tracked separately; THIS proposal stops future accumulation.

## Risk + rollback

Low: the change is bounded to the skill's OWN writes (its own tagged
facts). Rollback: revert the skill change; facts written meanwhile are
ordinary mem0 facts (the dreamer dedupe pass still detects/flags
regenerations, and merge remains available as the bounded cleanup path).

## Files touched

- `skills/recent_activity/skill.py` (lifecycle: update-in-place or
  replace-previous-run + its tests).
- `skills/runner/memory/interface.py` ONLY if alternative (b) is chosen
  (not recommended now — see wording-arm-floor proposal).

## Decision (2026-12-15, chuck)

ACCEPTED — implement FIRST of the two dedupe follow-ups (root cause: the
scheduled recent_activity path bypasses write-time dedupe). Recommended
approach: skill-side lifecycle (update-in-place / replace-previous-run),
which does not depend on the wording-arm floor. The write-path alternative
(b) stays gated on `tier2-dedupe-wording-arm-floor-chuck-20261213` landing
first.

---

## Applied (2026-12-16)

Implemented skill-side replace semantics in `skills/recent_activity/skill.py`
(recommended approach — no write-path change): every mem0 write tagged
`agent_id=recent_activity` (free-form `metadata.agent` survives mem0);
after a SUCCESSFUL write (>= 1 id) the previous runs' tagged facts are
deleted (new ids kept; untagged and other agents' facts never touched);
failed/empty writes delete nothing; lookup/delete failures degrade
per-fact. The stale-twin backlog cleanup (4a) stays separate.

**Verified:** `skills/recent_activity/test_skill.py` 19/19 (host
standalone — tagging, replace, untouched-facts, failed/empty-write
safety, degradation, tag filter); live `scripts/memory-regression.sh`
71/71 + Qdrant net-neutral; skill-runner rebuilt + recreated (chuck ask
2026-12-16), container code verified live. Commit `c21d15b`. By pi
session under chuck's explicit ask ("lets do 1 then 2", 2026-12-16).

---
_Propose-only — behavior change; applying is a human decision (`cli/proposals.sh`)._