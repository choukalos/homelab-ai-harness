# P2-3 audit remediation: delete/consent-revoke cascade + work-confidential exclusion (propose-only)

- slug: tier2-p2-3-audit-remediation
- date: 2026-12-13
- tier: 2
- status: applied

## What

The 2026-12-13 P2-3 audit (vs the LIVE M5 gateway injection
`litellm/homelab_memory_inject.py` and the G9 user-scoped MCP tools
`memory_correct`/`memory_get_project`/`memory_explain`, plus `memory_get_profile`
from M3) found P2-3 substantially SHIPPED — 6 of 8 safeguards live, the
layered injection live and verified, pi correctly excluded, the
inspectability tools landed. Two safeguard items have NO shipped
implementation and are behavior-changing, so per shared constraint (d)
they are proposed here rather than implemented:

1. **Delete/consent-revoke cascade (P2-3 safeguards list, "delete-the-
   derived-data support").** Session delete or consent revoke must purge
   derived profile bullets / lessons / memory facts that cite the deleted
   evidence (evidence-ref check), per `docs/harness/EXTRACTION_PRIVACY.md`
   §1/§4 ("a P2-3 build requirement, not a later cleanup"). Shape:
   - a runner-side `memory.cascade` module: on session delete or consent
     revoke, scan the caller's own derived stores (profile bullets,
     lessons, mem0 facts with evidence refs) for refs to the deleted
     evidence ids; matched rows are either purged or flagged for human
     confirmation (Chuck decides purge-vs-flag at apply time);
   - every cascade action lands in the uniform tier log
     (`MEMORY_TIER_LOG`) with evidence + revert path (Tier A/B semantics
     per the P1-4 ladder — a purge of derived data is reversible via the
     change log);
   - cross-user safety: a cascade triggered by one user's revoke NEVER
     touches another user's derived rows (household rows are admin-only
     on every existing surface — same rule).
   Interim mitigation already shipped (no action needed until apply):
   the weekly `memory_review` digest decay pass FLAGS derived data citing
   deleted sessions (flag-only, never silent — EXTRACTION_PRIVACY.md §4).
2. **Work-confidential exclusion (P2-3 safeguards list, "work-confidential
   data kept out").** No classifier or gate exists anywhere in the
   capture/inject path for this item; `EXTRACTION_PRIVACY.md` does not
   cite it. Options for Chuck to choose at apply time (the audit does not
   pick for him):
   - (a) lightweight deterministic pre-filter on the capture path (same
       pattern as `memory.policy.is_secret_like`): refuse writes whose
       content matches an explicit work-context marker list Chuck
       maintains (env var NAMES only); OR
   - (b) identity-level exclusion: work-adjacent chats run under separate
       (unenrolled) keys, so the existing enrollment allowlist already
       keeps them out — document the key-hygiene rule in
       EXTRACTION_PRIVACY.md instead of building a classifier.
   The audit's default recommendation is (b): a content classifier for
   "work-confidential" has high false-negative risk and adds a failure
   mode to a path whose contract is conservative-skip; key hygiene is
   zero-code and matches the existing fail-closed design.

## Why (evidence)

- Audit table (requirement → shipped file → delta) recorded in
  `docs/harness/IMPROVEMENT_STATE.md`, entry
  "2026-12-13 — P2-3: audit vs live M5/G9".
- Shipped, no delta: layered injection (`interface.render_context` —
  profile ~750 query-filtered + project summary relevance-gated + top
  scoped memories under `MEMORY_INJECT_BUDGET` default 4000), all six
  other safeguards (server-validated identity fail-closed, scope
  enforcement, internal/dreamer exclusion, marker dedupe, non-blocking,
  temp-chat gate), pi skill-driven exclusion, and the M3/G9 MCP tools.
- Grep evidence for the gaps: no delete/cascade path exists
  (`grep -rn "cascade|purge" skills/runner/memory/*.py` → only the M6
  guest-unwind revoke in `admin.py`, a different mechanism); "work-
  confidential" appears only in `harness_todo.md`'s own checklist.
- Both gaps were already flagged as deferred in the P1-4 state-log entry
  ("no delete path exists yet — the weekly digest decay pass (flag-only)
  provides visibility in the meantime").

## Risk

- **Cascade over-purges legitimate derived data.** Mitigations:
  evidence-ref match is exact-id, not fuzzy; purge-vs-flag is Chuck's
  apply-time decision; every action is tier-logged with a revert path;
  household rows admin-only; own-user scope only.
- **Work-confidential classifier false negatives create false comfort.**
  Mitigation: recommendation (b) avoids the classifier entirely; if (a)
  is chosen, the marker list is Chuck-maintained and the filter is
  additive (refuse-and-log, never mutate), and EXTRACTION_PRIVACY.md is
  updated to state the filter's limits explicitly.
- **Scope creep into session-sync work.** The cascade hook should land
  WITH the session-sync delete path (P2-3-adjacent per the P1-4 entry);
  building it before a delete path exists would be dead code.

## Eval

- Target case: (1) delete a session whose facts are cited by a profile
  bullet → bullet is purged/flagged per the chosen mode, tier log shows
  the action + revert; a second user's identical bullet is untouched.
  (2) capture-path test with a work-marker string → stored:0 under
  option (a), or documented key-hygiene exclusion under option (b).
- Before/after: `python3 evals/golden.py run/compare` per
  `docs/harness/EVAL_PROTOCOL.md` (model fixed, one change at a time);
  two-sided host tests (must-fire AND must-not-fire per P2-5 convention)
  in the existing throwaway-container pattern
  (`docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local`).
- Not yet runnable: no scored cascade baseline exists; the eval is
  written so the first run after apply is the "before" capture.

## Files touched

- None at proposal time (propose-only — the audit changed no behavior).
- At apply time (Chuck's decision): `skills/runner/memory/` (new cascade
  module + tier-log hooks), `skills/runner/main.py` (cascade endpoint
  wiring on the existing delete/revoke surfaces), `docs/harness/
  EXTRACTION_PRIVACY.md` (work-confidential section), tests.
## Decision + applied (2026-12-13)

**Decided (Chuck, 2026-12-13, after reviewing the audit report):**

- **Work-confidential: option (b) — key hygiene.** No classifier is built;
  the rule is documented in `docs/harness/EXTRACTION_PRIVACY.md` §8 (added
  in this change). Option (a) (deterministic marker pre-filter, Chuck-
  maintained list) stays the documented fallback; revisit IMMEDIATELY on
  any work-data leak incident.
- **Delete/consent-revoke cascade: DEFERRED** until the session-sync delete
  path exists — building it before a delete path exists is dead code (the
  audit's finding). It remains a standing build requirement with its spec
  kept in EXTRACTION_PRIVACY.md §4 (updated with the decision). The interim
  flag-only weekly decay pass keeps running.

applied: 2026-12-13 — option (b) documented in EXTRACTION_PRIVACY.md §8
(verified: the rule matches the audited fail-closed allow-list behaviour —
`MEMORY_CAPTURE_IDENTITIES`/`MEMORY_INJECT_IDENTITIES` are the only choke
point; §4 cascade wording updated with the decided deferral). Cascade
implementation deliberately out of scope (dependency: session-sync delete
path). Negative-results registry rows updated in
`docs/harness/DECLINED_PROPOSALS.md`.
