# Dedupe hardening: topicality floor on the write-time supersede-wording arm (propose-only)

- slug: tier2-dedupe-wording-arm-floor-chuck-20261213
- date: 2026-12-13
- tier: 2
- status: applied
- type: harness-behavior
- source: dreamer-dedupe review (tier2-dreamer-dedupe-detection-chuck-20261212, review 2026-12-13, recommendation 4c)
- target user: chuck
- scope: private

## What

`policy.is_supersede`'s explicit-supersede-wording arm
(`_SUPERSEDE_WORDING_RE` = `(?i)\b(?:supersed\w*|replac\w*\s+(?:the\s+)?(?:earlier|prior|previous|old)\b)`)
returns True for ANY candidate when the new text contains the word
"supersedes"/"superseding"/... — no object requirement, no topicality
check. The DREAMER detector now gates this arm on a Jaccard floor
(`stem_similarity_floor`=0.5, commit `4065937`), but the WRITE-TIME path
does not: `interface._dedupe_find` → `kind="supersede"` → in-place
refresh. A supersede-worded new fact could therefore refresh its top hit
(cosine above the relevance floor, e.g. 0.3) even when topically
unrelated — overwriting an unrelated fact's text.

Change (small, call-site gated): in `interface._dedupe_find`, when a hit
would qualify as "supersede" via the WORDING arm (not the lesson-stem
arm — that one already requires textually identical stems), require token
overlap between the new text and the hit text (Jaccard >= floor, default
0.5 mirroring the detector's `stem_similarity_floor`; env-tunable).
`policy.is_supersede` itself stays pure — the detector applies its own
floor externally.

## Why (rationale + evidence)

- 2026-12-13 review of `tier2-dreamer-dedupe-detection-chuck-20261212`:
  the unbounded wording arm was the root cause of the 2,038-finding
  detector artifact (one kb_medical fact containing "...supersedes prior
  ..." paired with EVERY corpus fact at hardcoded similarity 1.0). The
  detector is fixed and deployed; the write-time path still carries the
  unbounded arm.
- Current blast radius is small (harness_reflection-only writes + the
  semantic query surfaces nearest facts), but it widens if source coverage
  is ever extended (`tier2-recent-activity-fact-lifecycle-chuck-20261213`
  alternative (b) — this floor should land FIRST).
- Precedent: the detector's Jaccard floor (`4065937`) — same mechanism,
  same default; this just applies it where it was always missing.

## Risk + rollback

Low: the gate can only SUPPRESS a supersede refresh (falling back to a
plain insert — the behavior for unrelated pairs before `4065937`).
False-negative risk (a genuine supersede with low token overlap gets
inserted instead of refreshed) is bounded: the floor is env-tunable and
the dreamer dedupe pass still detects/flags any resulting pair.
Rollback: revert the call-site gate.

## Files touched

- `skills/runner/memory/interface.py` (call-site floor in `_dedupe_find`).
- tests (interface dedupe suite: wording arm + low overlap -> no
  supersede; high overlap -> supersede; lesson-stem arm unaffected).

## Decision (2026-12-15, chuck)

ACCEPTED — implement SECOND, after
`tier2-recent-activity-fact-lifecycle-chuck-20261213` (root cause first,
guard hardening second). Ordering nuance from the evidence: this floor must
land before any EXTENSION of write-path source coverage (e.g. alternative
(b) of the lifecycle proposal), not before the skill-side lifecycle itself.

---

## Applied (2026-12-16)

Implemented the call-site floor in `interface._dedupe_find`: a
wording-arm supersede now requires Jaccard token overlap between the new
text and the hit >= the floor (default 0.5, `MEMORY_DEDUPE_WORDING_FLOOR`
env-tunable, mirrors `dreaming._token_set`); the lesson-stem arm is
topical by construction and stays ungated; `policy.is_supersede` stays
pure; a suppressed refresh falls back to a plain insert (the dreamer
dedupe pass still detects/flags any resulting pair).

**Verified:** `test_dedupe.py` 50/50 (41 pre-existing unchanged + 9 new —
unit-level floor/arms/env parsing + write-path cases f/g/h); throwaway
container suites green (test_unit 194, test_truncation_snapshot_key 33,
test_dreaming 57); deployed with the skill-runner rebuild (2026-12-16,
chuck ask) — container `interface.py` md5 == host; live in-container
smoke: topical pair True / unrelated pair False / floor 0.5. Commit
`15501ff`. By pi session under chuck's explicit ask ("lets do 1 then
2", 2026-12-16).

---
_Propose-only — behavior change; applying is a human decision (`cli/proposals.sh`)._