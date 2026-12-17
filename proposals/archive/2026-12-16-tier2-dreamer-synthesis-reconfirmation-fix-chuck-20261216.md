# dreamer synthesis: re-confirmation matches the statement form

- slug: tier2-dreamer-synthesis-reconfirmation-fix-chuck-20261216
- date: 2026-12-16
- status: applied
- applied: 2026-12-16 (chuck-directed) — synthesis.py statement-form containment arm; regression test test_reconfirmation_statement_form (suite 79/79); deployed 2026-12-16 21:23 UTC, chuck-approved recreate, md5 host==container 0551d9dd…; stale-twin backlog cleaned same session (26 deletes, 32→0)
- type: harness-behavior
- tier: 2
- source: chuck (direct ask 2026-12-16: "review the dedup logic and see if
  changes are needed there") — review of the dreamer's own proposal
  tier2-dreamer-dedupe-detection-chuck-20261216 found this gap
- target user: chuck, dylan (all family users)
- scope: private

## What

`memory/synthesis.py` re-confirmation (the mechanism that should bump an
existing inferred fact's confidence instead of writing a duplicate)
measured token containment of the stored fact against the RAW cluster
texts only. A stored fact in the deterministic statement form ("User
shows a recurring pattern around: … (observed Nx)") carries boilerplate
tokens that never appear in raw cluster texts, diluting containment
below the 0.6 floor — so the dreamer re-wrote an IDENTICAL pattern fact
every night instead of re-confirming.

Fix: containment is now measured against BOTH the raw cluster texts and
the deterministic statement built from the same cluster
(`build_candidate_statement`) — boilerplate cancels, comparison is
apples-to-apples. Threshold unchanged (0.6); raw-text arm unchanged.

## Evidence (live, 2026-12-16)

- Four identical copies of "User shows a recurring pattern around: 2026,
  file, publish, the (observed 3x)" (created 12-13/14/15/16), plus six
  more duplicated pattern facts — ALL at the initial confidence 0.4,
  proving re-confirmation had never fired on statement-form facts.
- Reproduction: containment of the stored statement's tokens vs the raw
  cluster texts = 0.25 (< 0.6, miss); vs the statement form = 1.0.
- Regression test `test_reconfirmation_statement_form` (test_synthesis.py,
  suite 79/79): write → re-confirm (0.4→0.5) → re-confirm (0.5→0.6),
  no duplicate writes.

## Companion action (same session, per chuck's ask)

Stale-twin backlog cleanup (the "4a" cleanup): 26 pre-fix duplicates
deleted via the admin API (16 chuck incl. 10 dreamer_synthesis copies,
10 dylan scheduled restatements), keep-latest-per-cluster. Audit:
workspace/dedupe-analysis-20261216/deleted-audit.jsonl + corpus.json
pre-delete snapshot. Post-clean duplication pass: 32 findings → 0.

## Risk + rollback

Low risk: the fix only ADDS a match arm (a stored fact can now re-confirm
in cases that previously wrote duplicates) — it cannot suppress a write
that the raw-text arm would have caught, and the 0.6 floor is unchanged.
Rollback = revert the synthesis.py containment block; duplicates resume
(the backlog cleanup is not rolled back — tombstoned deletes are
restorable from the corpus.json snapshot if ever needed).