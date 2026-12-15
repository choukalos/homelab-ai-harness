# Require an explicit 'Accepted deviations' section in handover/verification docs

- slug: handover-accepted-deviations-section
- date: 2026-12-13
- status: applied
- applied: 2026-12-15 — implemented: docs/harness/HANDOVER_TEMPLATE.md with a mandatory top-level "## Accepted deviations" table (item / what was accepted / why / owner / revisit-by) and a completeness note that the doc is not complete until the table is filled; referenced from docs/harness/README.md.
- target user: chuck

## What
Add docs/harness/HANDOVER_TEMPLATE.md with a mandatory top-level '## Accepted deviations' table (item, what was accepted, why, owner, revisit-by date) and instruct the verification/handover procedure to fill it for every signed-off or accepted-for-the-window finding before a handover doc is considered complete.

## Why (evidence)
On 2026-12-10 Chuck had to ask for the accepted gaps to be spelled out; the accepted items (F-3 max_parallel, F-7 rpm limit, F-8 /model/info exposure) were only discoverable by reading the plan doc, not the handover doc.

Evidence refs:
- session:2026-12-10T17-21-03-439Z_01a260f9-09cd-739c-b1b7-1572f350a56d
- user:2026-12-10 "In the handoff doc it looks like there were a few gaps/excpetions that you accepted.  Can you clearly spell those out?"

## Prediction (falsifiable — checked next cycle)
The next handover/verification doc produced contains a '## Accepted deviations' section listing every accepted item with a revisit date: `grep -c '^## Accepted deviations' docs/*handover*.md` >= 1 for the newest handover doc; baseline this week was 0 handover docs with such a section.

## Risk + rollback
Template drift if docs are hand-written outside the template; rollback is reverting the template commit. No runtime impact.

## Eval
_(no golden-suite case matched this proposal yet — run the suite before accept/dismiss per docs/harness/EVAL_PROTOCOL.md: `python3 evals/golden.py run --tag <before> --live`, apply, `--tag <after> --live`, `compare`)..._

## Files touched
- docs/harness/HANDOVER_TEMPLATE.md

---
_Proposed by the weekly harness_reflection run (Tier 1, propose-only). Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._
