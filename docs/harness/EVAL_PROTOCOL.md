# Eval Protocol — comparing proposed harness changes (P0-1)

> The golden suite (`evals/`) is the objective arbiter for every harness
> change: skill edits, prompt changes, model routing, context cuts, guard
> additions/removals. Governed by `HARNESS_PRINCIPLES.md` (Principle 3:
> articles are hypotheses — compare against a baseline; Principle 4:
> definition of improvement).

## Components

| Piece | Path | What it is |
|---|---|---|
| Frozen task evals | `evals/fixtures/fNN.json` | 24 frozen tasks mined from real failures (kanban friction logs, task resolutions, media-pipeline handoff evidence, creative-regression findings). Each carries a deterministic rubric + a sample output that satisfies it. |
| Runner + comparator | `evals/golden.py` | `validate` / `self-test` / `run` / `compare`. Dry-run by default; `--live` calls the LiteLLM gateway. |
| Artifact baselines | `evals/baselines.json` + `evals/baselines.py` | P0a: named, versioned, diffable best-of-breed artifacts (song, comic, infographic, presentation, brief, video) with sha256/size stamps. |
| Run records | `evals/results/<ts>-<tag>.json` | One JSON per suite run; `latest.json` points at the most recent. Diffable in git. |

## Fixtures are frozen

A fixture is mined from a REAL recorded failure (its `source.refs` cite the
kanban card / handoff doc / regression run). Never edit a fixture in place:
bump `version` and add a note. New capability → new id (f25, f26, …).
Target size: 20–50 (currently 24).

## Scoring rules

1. **Deterministic first.** Every rubric check is a plain function of the
   output (word counts, key terms, JSON shape, forbidden content). No LLM in
   a check.
2. **LLM-judge only where unavoidable** (`"judge": "llm"`), and those evals
   are EXCLUDED from the arbiter verdict by default (`--include-llm-judge`
   to override). They always carry ≥1 deterministic sanity check.
3. **Stochastic media evals**: `--samples N` runs N samples and requires
   EVERY sample to pass — never one lucky generation. With `--samples 0`
   (default) stochastic evals are recorded `skipped-stochastic`.
4. An eval that ERRORS (call failure/timeout) counts as a failure of the
   run, never as a skip.

## Comparison protocol (before/after)

Any proposed harness change — including `harness_reflection` Tier 1
proposals — is measured before accept/dismiss:

```bash
cd /home/chuck/homelab

# 1. BASELINE: current config, model fixed
python3 evals/golden.py run --tag baseline --live --model matrix-main

# 2. PROPOSED: apply the change (branch/worktree/config swap — ONE change),
#    then re-run with the SAME model and tag it after the change
python3 evals/golden.py run --tag post-change --live --model matrix-main

# 3. COMPARE (writes a verdict JSON)
python3 evals/golden.py compare evals/results/<ts>-baseline.json \
    evals/results/<ts>-post-change.json --out evals/results/cmp-<slug>.json
```

Rules:

- **Model fixed, one change at a time.** Both runs use the same
  `--model`; a comparison that changes two things proves nothing. For a
  deliberate model-cutover measurement, record the old-model baseline and
  new-model after run separately rather than calling that a fixed-model
  behavior comparison.
- **Flips are the signal**: a stable eval going pass→fail = regression
  (verdict `REGRESSION — do not apply`); fail→pass = the change fixed
  something. Pass-rate delta is the summary, flips are the evidence.
- **Record the result in the proposal file** before accept/dismiss (the
  proposal's `## Eval` section — target case + before/after scores).
- **Equal-or-better is the bar** (Principle 4): lower token spend or tool
  count alone is NOT an improvement; a pass-rate drop with zero flips needs
  investigation before accept, never a shrug.
- Dry runs (`run` without `--live`) validate the suite wiring and produce
  `validated` records — use them to prove a comparison is a no-op before
  spending model calls. The `self-test` includes exactly that proof.

## Metrics

Primary (from the golden suite): **pass rate** over scored evals + the flip
list. Supporting, already live server-side (do not rebuild):

- **First-pass task success rate** (the P2-1 KPI) —
  `skills/runner/execution_metrics.py` → `task_first_pass_success_total{outcome}`
  on skill-runner `/metrics` (accepted / corrected / rejected / unknown;
  never infer success from silence). `golden.py run --live` snapshots it
  into the run record (`first_pass_kpi`, best-effort — a DB outage degrades
  the snapshot, never the run).
- Job failure/rerun rates — `skills/runner/jobs_metrics.py`.
- Token spend — LiteLLM spend tracking (diagnostic only, never the goal).

## Baselines (P0a refresh procedure)

`evals/baselines.json` registers Chuck's best past output per creative
capability (media store path + sha256 + size + workflow provenance).

```bash
python3 evals/baselines.py verify    # drift check (run before trusting a comparison)
python3 evals/baselines.py show      # inspect the registry
# DELIBERATE refresh after Chuck accepts a new best-of-breed artifact:
python3 evals/baselines.py capture --id song-country-roads \
    --path /home/chuck/data/media/public/audio/dreams-of-vt/<new>.mp3 \
    --reason "accepted best take, <date>"
```

`capture` bumps `baseline_version`, archives the previous manifest as
`evals/baselines.<ts>.json`, and re-stamps the entry — the history is
diffable. `verify` failing means an artifact changed WITHOUT a deliberate
capture: investigate before comparing anything against it. Creative-quality
judgement (is the take good?) remains a human/LLM-judge pass at run time;
the manifest guarantees you are comparing against the artifact Chuck
actually accepted.

## Cadence

- **Per proposal**: before/after comparison recorded in the proposal file.
- **Quarterly**: ablation pass — see `docs/harness/ABLATION.md`.
- **On any creative-stack change**: the existing `creative-regression`
  skill run complements this suite (it measures the creative stack; this
  suite measures harness behavior). Commit run records with the change
  they measure.