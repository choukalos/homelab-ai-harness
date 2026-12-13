# P2-2 skill-gate adoption: wire the bounded revision loop into production skills, gated on golden-suite A/B (propose-only)

- slug: tier2-p2-2-skill-gate-adoption
- date: 2026-12-13
- tier: 2
- status: open

## What

The P2-2 gate machinery is built and tested (2026-12-13):
`skills/runner/quality_gates.py` (6 family rubrics — song, comic,
infographic, presentation, research_brief, video — deterministic checks
first, LLM-judge second and advisory only; critical facts/privacy/
functional failures block delivery regardless of score;
`run_bounded_revision` hard-capped at 2 cycles, default 1, escalating
propose-only with weak spots flagged; handoff depth capped at 4;
calibration hook over the P2-1 accept/reject feed) plus the runner
endpoints `POST /api/quality-gates/evaluate`,
`GET /api/quality-gates/rubrics`, `POST /api/quality-gates/calibration`
(staged; live at the batched skill-runner rebuild).

What is NOT built here — and must not be built without the A/B below —
is the per-skill ADOPTION: editing the production skill bodies
(song-create, comic-book, story-studio, the infographic/presentation/
research-brief/media-film families) so that, at job time, they

1. run their output through `quality_gates.evaluate()` before delivery,
2. on `fail`, invoke ONE bounded revision cycle (hard cap 2) and hand
   back with known-weak spots flagged if the cap is reached,
3. on `blocked` (critical facts/privacy/functional), refuse delivery
   outright and escalate propose-only.

Skill-body edits are Tier C / direct-edit-banned for automated loops
(P0-2, `docs/harness/PRESERVATION.md`) and are a behavior change to
every creative/production job — so this adoption goes through the
`proposals/` lifecycle, per shared constraint (d).

## Why (evidence — the doc's own counter-evidence note, P2-2 bullet 4)

harness_todo.md P2-2: "Note the counter-evidence before doubling down:
the one published ablation (NLAH arXiv 2603.25723) found a reviewer
agent *lowered* success 8%, and >4 handoffs 'almost always failed'
(Microsoft). Our QA chain earns its keep only if the golden suite says
so — A/B it. Cap handoff depth at 4."

The gate primitive honors that: the cap is enforced in code
(`MAX_REVISION_CYCLES = 2`, `MAX_HANDOFF_DEPTH = 4`, two-sided tested in
`skills/runner/tests/test_quality_gates.py`), and the evaluator/approval
gates stay outside the loop (Principle 5 — the module is pure, AST-
guarded via `test_propose_only_guard.py` PIPELINE_MODULES, never writes,
never transitions a proposal). But turning gates ON for production jobs
without A/B evidence would be exactly the doubling-down the doc warns
against: a reviewer pass that lowers success is worse than no gate.

## Risk

- **Gates lower first-pass success** (the NLAH result): a strict gate
  can reject/revise outputs a human would have accepted. Mitigation:
  the A/B gate below; `blocked` is reserved for critical classes only;
  `fail` triggers at most ONE revision cycle by default.
- **Revision loops burn budget/latency**: capped at 2 cycles (default
  1) in code; no agent-critic chains of unbounded depth; handoff depth
  capped at 4 (Microsoft evidence).
- **Rubric drift**: rubrics are code-reviewed module data with explicit
  versions; any rubric change is a code change (never runtime-editable
  by a loop) and must re-pass the two-sided tests.
- **False comfort from deterministic checks**: the checks are structural
  (shape, placeholders, sources presence, secrets); aesthetic judgement
  stays in the advisory LLM-judge pass and the human review — the gate
  never claims to measure "is it good", only "is it deliverable".

## Eval

- Target case: golden-suite A/B per `docs/harness/EVAL_PROTOCOL.md` —
  `python3 evals/golden.py run` (gates OFF = current behavior) vs
  `python3 evals/golden.py compare` after enabling the gate for one
  family (song first — it has the richest deterministic structure).
- Verdict rule: adoption of the gate for a family proceeds ONLY if the
  comparison shows no first-pass-KPI regression (correction rates flat
  or better) — otherwise the family is dismissed and the null result
  recorded in the §3 registry (Principle 6).
- Before/after scores are recorded in THIS file before accept/dismiss
  (the required `## Eval` section contract).
- Not yet runnable: no scored gate-on baseline exists — the first
  `golden.py run` after the batched rebuild is the "before" capture.

## Files touched

- None at proposal time (propose-only — the gate module + endpoints are
  already built and staged; nothing in this proposal is applied yet).
- At apply time (Chuck's decision, after the A/B): the adopting skill
  bodies (one family at a time), `docs/harness/EVAL_PROTOCOL.md` (the
  gate A/B protocol line), and this file's Eval section filled with the
  measured before/after.
## Review (2026-12-13) — DEFERRED (baseline prerequisite)

Chuck reviewed and agreed to defer. Adoption is gated on the golden-suite
A/B, which needs the scored gate-off baseline — the first live
`golden.py run --live` (not yet run; needs Chuck's model-budget go-ahead).
Sequence once the baseline exists: enable the song-family gate on
song-create → A/B against the baseline → adopt only on a flat-or-better
first-pass KPI. The machinery itself is built, tested, and staged
(`quality_gates.py`, 6 rubrics; endpoints await the next skill-runner
rebuild).
