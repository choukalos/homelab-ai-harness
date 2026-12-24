# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261224
- date: 2026-12-24
- status: applied
- applied: 2026-12-24 — code commit `c4d5032`; skill-runner image rebuilt/recreated (image `74f3bfa31fff…`), `/health` 200, host/container source hashes matched, deployed 62-check dreamer suite and provenance/cross-day smoke passed. Live-golden variability remains documented in `## Eval`.
- type: harness-behavior
- tier: 2
- source: memory_dreamer (memory dreaming loop — propose-only)
- target user: chuck
- scope: private

## What
Implement the review as two bounded code changes:
- `skills/runner/memory/dreaming.py`: only reflection-eligible records can turn a lexical duplicate into a harness-policy proposal; capture/inferred preference pairs remain flag-only findings.
- `skills/runner/memory/proposal_bridge.py`: suppress recurrence when the same slug or substantial evidence overlap is already open in a proposal DB row or markdown file. This is read-only dedupe; it does not transition proposals or merge memories.

## Why (rationale + evidence)
The cited pair normalized as `litellm_capture` records with `origin=inferred` and `type=preference`, not `harness_reflection` lessons. The write-time guard in `interface.py` applies to deterministic `source=harness_reflection` writes, so this was a detector/routing false positive rather than evidence for a `policy.py` change. The same evidence IDs also have open DB rows dated 2026-12-22 and 2026-12-23, confirming the cross-day recurrence.

Evidence refs:
- 10c40d64-ae74-4607-8d14-8a1837f8848c
- 2cc344c4-f096-416a-9221-00a6b8d71488

## Eval
Target cases: (1) capture/inferred supersede/restatement pairs produce no harness proposal; (2) reflection-eligible pairs retain proposal generation; (3) identical evidence on a later day is suppressed when an open DB row or file exists; (4) different evidence still emits.
- Host and throwaway-container regressions passed: 62 dreaming, 93 propose-only, 50 dedupe, 33 truncation/snapshot, and 79 synthesis checks (2026-12-24).
- Golden self-test passed 23/23 checks.
- Live golden baseline `20261224T151153Z-baseline-dedupe-source-aware`: 19/24; post-change `20261224T151642Z-post-dedupe-source-aware`: 19/24. The comparator reported f04 pass→fail and f06 fail→pass. A diagnostic rerun of f04/f06 changed the model wording again and both missed exact-keyword checks; those fixtures do not import the memory pipeline. The live comparison is therefore recorded as inconclusive, not as a clean pass; direct dreamer/proposal regressions are the deployment evidence.

## Risk + rollback
Low behavior risk: genuine reflection duplicates still produce proposals, while capture/inferred pairs remain visible as flag-only findings. Unknown provenance retains the legacy fallback only for explicit lesson-shaped text. Rollback is reverting this commit and recreating `skill-runner`; the patch performs no proposal transitions or memory merges.

## Files touched
- `skills/runner/memory/dreaming.py`
- `skills/runner/memory/proposal_bridge.py`
- `skills/runner/memory/tests/test_dreaming.py`
- `skills/runner/memory/tests/test_propose_only_guard.py`
- Golden baseline/post-change/comparison/diagnostic run records under `evals/results/`
- `proposals/README.md` current-state refresh and archive placement

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._
