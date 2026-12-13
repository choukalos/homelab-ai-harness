# Quarterly Ablation Pass — Principle 2 removal evidence (P0-1)

> Principle 2 (`HARNESS_PRINCIPLES.md`): remove capabilities **only** with
> explicit approval + regression evidence. "Never fired in 60 days" is a
> proposal *trigger*, not a removal warrant. This doc is the procedure that
> produces the evidence.

## What ablation is

Ablation = run the golden suite (`evals/`) with a candidate capability
DISABLED vs. the normal suite, and compare. It answers: *what breaks, and
how much, if this skill/tool/guard/context-block goes away?* Removal
proposals cite the ablation record; humans approve (propose-only
lifecycle — the ablation never removes anything itself).

## Procedure (quarterly, ~30 min + suite runtime)

1. **Pick candidates.** From usage telemetry (P2-1 / context-budget work):
   skills/MCP servers that never fired, overlapping skill families, guard
   candidates. List them in the ablation record with the trigger data
   ("0 fires in 60d" is the *trigger*, recorded as such).
2. **Baseline run** (normal config, model fixed):
   ```bash
   python3 evals/golden.py run --tag ablation-baseline-<YYYYQ> --live
   ```
3. **Ablated run** — disable ONE candidate at a time (context removal:
   drop its description/allowlist entry in the candidate config; tool
   removal: pi project config / LiteLLM allowlist in a *test* config —
   never edit production config for the experiment):
   ```bash
   python3 evals/golden.py run --tag ablation-<candidate>-<YYYYQ> --live
   ```
   For skill-body/guard ablations the "disabled" state is a branch/worktree
   with the piece removed; the suite runs against that config.
4. **Compare** each ablated run vs baseline:
   ```bash
   python3 evals/golden.py compare \
     evals/results/<ts>-ablation-baseline-<Q>.json \
     evals/results/<ts>-ablation-<candidate>-<Q>.json \
     --out evals/results/ablation-<candidate>-<Q>.json
   ```
5. **Record** in `evals/results/ablation-<YYYYQ>.md`: per candidate —
   trigger data, pass-rate delta, flip list, verdict. Null results
   ("ablating X changed nothing") are FIRST-CLASS: they mean the capability
   is a safe removal candidate, and they get recorded, not dropped
   (Principle 6).
6. **Propose, don't apply.** Each removal candidate with clean ablation
   evidence becomes a `proposals/` entry (Tier C per the autonomy ladder)
   carrying: the ablation record path, the flip list, and a rollback path.
   Chuck accepts/dismisses. Nothing is deleted on "it looks unused".

## Evidence standard for a removal proposal

A removal proposal is evidence-complete only when it carries:

- the ablation run record path (before/after JSONs + comparison),
- the flip list (which evals broke — each is a named user-visible behavior),
- the trigger data that motivated the candidate,
- an explicit rollback path (the config/commit to restore).

If the ablation shows ANY pass→fail flip, the default verdict is **keep**
(or rescope to dynamic context loading per Principle 2's preference) —
removal proceeds only with explicit Chuck approval acknowledging the
broken behaviors.

## Cadence + ownership

- Quarterly, aligned with the monthly-org-review cadence family (first
  week after quarter start is fine; the pass is manual or a pi session,
  never an autonomous loop — Principle 5: the evaluator stays outside the
  self-improvement loop).
- Records live in `evals/results/` and are committed with the quarter's
  proposals.