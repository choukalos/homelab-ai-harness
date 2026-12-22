---
name: creative-regression
description: Creative regression testing for the creative studio — run the fixed challenge set (writing, critic, visual, music) against the creative stack (matrix-copywriter, matrix-main, Qwen-Image-2.1, ACE-Step) and record a machine-checkable measurement (deterministic checks, wall-time, tokens, cost) diffed against the previous run. Use when a model changes or is reloaded, a studio skill is revised, the media pipeline is upgraded, before/after any creative-stack change, or when asked to measure/verify creative output quality or "run the creative regression / baseline".
---

# Creative Regression (studio plan P5)

A model or skill change is a **measurement, not a vibe**. This skill runs the
fixed challenge set against the creative stack and records the result so
changes are diffed, not remembered.

## When to run

- **Before/after any creative-stack change**: model swap or reload
  (matrix-copywriter / matrix-main), pipeline upgrade (Qwen-Image-2.1,
  ACE-Step), studio-skill revision (story-studio, comic-book, art-director,
  album-production, song-create), prompt-template change.
- **After a smoke run or incident** — capture the post-state as the new
  baseline.
- **Periodically** (monthly org review window) — drift check.

## The no-conflict rules (live work wins)

The smoke run / media queue is live work. The runner enforces:

1. **GPU challenges skip when the pipeline queue is busy** (running or
   queued jobs > 0) — never queue behind live work. Use `--force-gpu` only
   when you own the queue (e.g. between smoke-run milestones).
2. **LLM challenges are time-boxed** (per-challenge budget, default 300 s) —
   a timeout is recorded as an error, never retried into the budget.
3. **GPU jobs are tagged** `client=creative-regression/<challenge-id>` — the
   durable ledger + `scripts/creative_spend.py --slug creative-regression`
   attribute them.
4. Writer-XOR: LLM writing challenges run degraded while the media pipeline
   holds GPU 1 — **that is data, not failure**. Wall-time deltas track the
   degradation; the diff section says so.

## Run

```bash
cd /home/chuck/homelab
# plan only (validates the set, shows the GPU gate) — no calls
python3 agents-skills/creative-regression/tools/run.py --dry-run

# LLM subset (writing + critic — safe alongside a running smoke run)
python3 agents-skills/creative-regression/tools/run.py --tag baseline

# full run (LLM + GPU) — only when the pipeline queue is idle or you own it
python3 agents-skills/creative-regression/tools/run.py --tag baseline --gpu

# targeted (one challenge each, e.g. after a writer-model reload)
python3 agents-skills/creative-regression/tools/run.py --tag post-reload --only w01,w04,c02
```

- `--tag`: the run's identity (`baseline`, `post-model-swap`, `post-skill-rev`…).
- Results: `docs/creative-regression/results/<ts>-<tag>.{json,md}` — JSON is
  the record (machine-diffable), MD is the human report (results table,
  totals, delta vs the previous run). Commit them with the change they
  measure.
- The JSON record is self-describing: `meta.cost_basis` (where costs came
  from), `meta.model_max_token_floors` (the reasoning-model floors in
  effect), and per-LLM-challenge `max_tokens_effective` +
  `reasoning_tokens` (the measurement is auditable, not inferred).
- Exit 0 = no errors (skips/fails are OK — they are data); 1 = a challenge
  errored (call/timeout); 2 = challenge set failed validation.

## Reading a run

- **Status flips are the signal**: a stable challenge going pass→fail/error
  after a change = regression. fail→pass = the change fixed something.
- **Cost deltas**: material jump without a prompt change = model/pricing or
  behavior change (e.g. the writer reasoning longer).
- **Wall-time deltas**: track the writer-XOR degradation (GPU contention) —
  compare against runs made under similar queue conditions.
- **Skips are not failures** — they are the no-conflict rule working. Re-run
  the GPU subset when the queue is idle and diff against that.

## The challenge set (references/challenges.json)

v2 = 16 challenges: 8 writing (matrix-copywriter — scene construction,
dialogue subtext, foreshadowing, continuity-clean, style transfer, structure,
hook, machine-checkable scene spec), 2 critic (matrix-main — specific
critique of planted flaws, continuity report on planted contradictions),
4 visual (Qwen-Image-2.1 — spec portrait, gritty-90s style block, character
sheet + consistency pair), 2 music (ACE-Step — fixed 30 s briefs). v2 changes
only the two critic aliases from the v1 legacy matrix-coder set; a fresh
live baseline is required before comparing quality or cost.

**Rules:**

- Prompts + params are FIXED — they are the measurement baseline. Do not
  edit an existing challenge without bumping `version` and noting it in the
  run's tag. New capability → new id (w09, v05, …).
- v2 checks are **deterministic only** (word/line counts, presence/absence,
  JSON shape, job success). Quality judgement (is the scene good? does the
  character look consistent?) is the optional run-time pass: vision QC on
  the GPU outputs (`media_pull` + the art-director three-way QC), reader
  personas on the writing outputs (story-doctor). Note any judgement-pass
  findings in the run's MD file by hand — they are evidence, not checks.
- The v03/v04 pair is the consistency baseline: the deterministic pass
  checks job success; the consistency judgement compares the two outputs at
  run time.

## Extending

- **New check type**: add it to `run_check()` in `tools/run.py` + `CHECK_TYPES`.
  Keep it deterministic (no LLM in a check — the critic is a challenge, not
  a check).
- **Audio QC (v2)**: pull the music output (`media_fetch`) + ffprobe
  duration check — adds a `duration_range` check for music challenges.
- **Spend**: `python3 scripts/creative_spend.py --slug creative-regression`
  pulls the GPU side from the ledger; the LLM side is in the run record.

## Gotchas

- The LiteLLM call uses `LITELLM_KEY_INTERNAL` (internal-service key —
  access to all aliases; same pattern as story-studio's `llm_call.py`).
- **Reasoning-model token floors** — `matrix-copywriter` (gemma4:31b) and
  `matrix-main` (nemo chonk 95B) are reasoning models: reasoning tokens count
  against `max_tokens`, so a budget below the reasoning length returns
  EMPTY content (the text lands in the reasoning field). The runner
  enforces `MODEL_MAX_TOKEN_FLOORS` (matrix-copywriter 8000 — story-
  studio's proven default, w04 exhausted 4000 on reasoning alone;
  matrix-main 4000 is a provisional v2 floor and must be calibrated from
  the first fresh baseline):
  a challenge's `max_tokens` is a CONTENT target, the effective budget =
  max(set, floor). If a challenge still comes back empty it is recorded
  `error` with a budget-exhaustion diagnostic (raise the floor), not a
  cascade of trivial check fails.
- **Cost basis** — LLM cost is computed from the proxy `/model_info`
  catalog rates (matrix-copywriter $0.10/M in+out; matrix-main $3/M in,
  $15/M out). A model with no configured rate shows **—** (null),
  never $0.00 — unknown is not free. If the proxy is unreachable the run
  proceeds with all-LLM costs null (`meta.cost_basis` says so).
- GPU poll budget is per-challenge (`timeout_s`: 900 s images, 1800 s music
  in v2) — a job that outlives the budget is recorded
  `timeout-runner-budget` (the job itself keeps running; check the ledger).
- A partial run (crash) leaves a `<ts>-<tag>.json.partial` file — the
  completed challenges are in it; the run is not resumable (re-run with a
  new tag; the partial is the post-mortem).
- Running the LLM subset during a smoke run is fine (vLLM batches; the
  writer-XOR only degrades it) — but a GPU challenge submitted with
  `--force-gpu` WILL queue behind live work.
