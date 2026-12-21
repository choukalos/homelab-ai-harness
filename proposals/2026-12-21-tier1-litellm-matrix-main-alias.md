# LiteLLM: add matrix-main (nemo chonk 95B mxfp4 on Basalt), deprecate matrix-coder/-fast

- slug: tier1-litellm-matrix-main-alias
- date: 2026-12-21
- tier: 1
- status: open

## What

The new main model — **nemo chonk 95B mxfp4** (`openai/nemochonk-95b-mxfp4`,
chuck's "more frontier-y" successor to the 27B; model id per matrix
2026-12-21) — will be served by **Basalt** on the matrix host at
`matrix:8000` (the slot vLLM/qwen38-27b currently occupies). This proposal
stages the litellm side of the switch:

1. **ADD `matrix-main`** to `litellm/config.proposed.yml` —
   `openai/nemochonk-95b-mxfp4` at `http://matrix:8000/v1`, **API-key
   gated** (`os.environ/BASALT_API_KEY` — Basalt requires a key, unlike
   vLLM's `unused`). The `.env` entry (`BASALT_API_KEY=`, chuck populates
   the value manually) and the compose pass-through
   (`compose/compose.ai-core.yml` litellm env) are staged in the same
   change.
2. **ADD `matrix-main-fast`** — same backend, `supports_reasoning: false`
   (the fast convention: matrix-coder-fast was the 27B with thinking off).
   No fallback (convention: fast aliases hard-fail, the main falls back).
   If Basalt exposes a thinking toggle (the vLLM convention was
   `extra_body.chat_template_kwargs.enable_thinking=false`), add it to the
   entry and register the alias in `HOMELAB_QWEN_THINKING_OFF_MODELS`.
3. **DEPRECATE (kept, marked) `matrix-coder` + `matrix-coder-fast`** —
   entries stay in the config with DEPRECATED banners (chuck 2026-12-21:
   "keep the old names but mark deprecated; clean up later"; matrix:
   keeping them makes rollback easier). Nothing routes to them (knob,
   skill defaults, and fallbacks all moved). **Rollback value**: if the
   new model misbehaves after the switch, the knob goes back to
   `matrix-coder` (one `.env` line + recreate window) with NO litellm
   config rollback — the entries are already live. Precondition for that
   light rollback: vLLM serving qwen38-27b on matrix:8000 (if Basalt owns
   8000 and vLLM is re-homed, re-point the two deprecated entries'
   `api_base` — one line each). As written (api_base = 8000 = Basalt),
   they 404 upstream — inert, not broken-in-use. Costs + windows archived
   in `litellm/model-cost-archive.md` (the durable record).
4. **FALLBACKS** — `matrix-main -> studio-inkling-mini` (as normal); the
   old `matrix-copywriter -> matrix-coder` leg moves to
   `matrix-copywriter -> matrix-main` (matrix-coder is deprecated and no
   longer a fallback target). `matrix-copywriter` itself is unchanged
   (Ollama 11434 — not affected by the port-8000 swap).
5. **GUARDRAIL SCOPE** — `.env` gains
   `HOMELAB_QWEN_VLLM_MODELS=matrix-main,matrix-main-fast` (the
   reasoning-effort normalization scope in `litellm/homelab_guardrails.py`;
   the code default `matrix-coder,matrix-coder-fast` no longer matches the
   live models — matrix asked for the new aliases in it). The deprecated
   aliases stay OUT of scope (their upstream is Basalt after the switch —
   they 404 regardless of effort); re-add only if vLLM is re-homed and the
   aliases are revived. The drift test documents the var as an exception
   (a scope list, not a default).
6. **Apply-script future-proofing** — `scripts/litellm-config-apply.sh`'s
   verify step hardcoded the 6-model set and a `matrix-coder` completion
   test; applying this config would have failed its own verify. The verify
   now DERIVES the expected model set from the config and probes a
   three-tier probe model: `APPLY_PROBE_MODEL` env > the
   `HARNESS_DEFAULT_MODEL` knob (if in the config) > first chat-mode
   model. For this apply: `APPLY_PROBE_MODEL=matrix-main` (the knob still
   points at the deprecated matrix-coder at apply time — without the
   override the probe would fall back to the backup and the new Basalt
   path would go untested). `scripts/switch-default-model.sh` gains a
   step-4b live completion test on the new knob model (proxy -> upstream)
   after the drift test.
7. **Costs** (see below) — the switch's "up the prices" step.

## Costs

matrix-main/-fast are priced at **$3.00/M input, $15.00/M output** — the
public **Sonnet-4 frontier anchor** (chuck: "align to what frontier models
would cost"). Cache convention kept from the 27B: write = 10% of input
($0.30/M), read = 1% of input ($0.03/M).

| Model | in $/M | out $/M | basis |
|---|---|---|---|
| matrix-coder/-fast (27B, deprecated) | 0.75 | 4.50 | original main — set "like an opus model" at a fraction (chuck) |
| **matrix-main (95B mxfp4)** | **3.00** | **15.00** | Sonnet-4 public API price; 4x the 27B |
| **matrix-main-fast (95B mxfp4, thinking off)** | **3.00** | **15.00** | same backend + cost as matrix-main |
| matrix-copywriter (gemma4:31b) | 0.10 | 0.10 | unchanged |
| studio-inkling-mini (backup) | 0.25 | 2.00 | unchanged |

Alternatives considered: strict 3x param ratio ($2.25/$13.50) — rejected
in favour of the real, verifiable frontier anchor; Opus anchor ($5/$25) —
reserved for a genuinely top-tier model. Costs are informational (local
models, no budget cap) — they drive spend tracking, Grafana, kanban
estimates, creative-regression.

## Preconditions (Matrix side — NOT in this repo)

- Basalt deployed on matrix, serving `nemochonk-95b-mxfp4` on **port 8000**
  (vLLM/qwen38-27b stopped or re-homed — re-homing is preferable: it keeps
  the light-rollback path live, see What #3). Matrix side is staged per
  `docs/basalt_daily_swap_runbook.md` (Basalt v0.10.0, 256K ctx, vision
  on, `basalt-daily` user unit disabled until the window; qwen38 kept as
  the manual rollback target).
- `BASALT_API_KEY` populated in `.env` — **DONE 2026-12-21** (chuck
  carried the value from Matrix; never via chat/git).
- **Probe checklist** (run against Basalt before the apply; record results
  in this proposal's Applied section):
  - `GET /v1/models` — model id + whether `max_model_len` is reported
    (the apply's context-sync step 3b verifies/adjusts the declared
    229376 — grounded in the staged runbook's 256K ctx — from Basalt's
    live max_model_len).
  - tool calling (OpenAI function-calling round-trip) — harness + pi agent
    depend on it.
  - vision (a 1-image completion) — mcp_vision's fallback path uses the
    main model.
  - `reasoning_effort` handling — the scope var is pre-set
    (HOMELAB_QWEN_VLLM_MODELS); confirm Basalt accepts the remapped
    values (none/low/high/xhigh) and rejects nothing the remap produces.
  - `response_format: json_schema` round-trip (skills rely on it).
  - whether Basalt has a thinking-off toggle (for matrix-main-fast's
    extra_body, if it does).

## Audits (2026-12-21 — what was checked for hardcoded model refs)

- **Crontabs**: user crontab + /etc/crontab + /etc/cron.d — NO model
  references. **systemd timers** (key-watch, litellm-proxy-down-probe,
  security-*, plausible-*, key-audit-monthly) — NO model references.
- **Grafana**: `grafana/dashboards/ai-work-spend.json` had ONE reference —
  a panel DESCRIPTION ("matrix-coder dominates output tokens"), not a
  query; the queries are dynamic (`{{requested_model}}` variable). Fixed
  in the generator (`gen_ai_work_spend.py`) + the generated JSON.
  `litellm-model-health.json` and all other dashboards: no model refs.
  **The spend/LLM dashboards work unchanged after the switch** — they
  read per-model labels from the Prometheus metrics.
- **Tests**:
  - `tests/test_homelab_guardrails.py` — uses matrix-coder as a test model
    name against the guard's DEFAULT scope; model-agnostic logic, no
    change needed (and the .env scope change doesn't affect host tests,
    which don't source .env).
  - `tests/test_litellm_context_sync.py` — synthetic fixtures, no change.
  - `tests/test_execution_traces.py` — synthetic event payload, no change.
  - `tests/test_default_model_drift.py` — `HOMELAB_QWEN_VLLM_MODELS`
    (+ `_THINKING_OFF_MODELS`) added to ENV_EXCEPTIONS (scope list, not a
    default).
  - `evals/fixtures/f03.json` — FROZEN golden fixture; still honest (the
    deprecated matrix-coder alias remains in the config), no change.
  - `evals/golden.py` — `GOLDEN_EVAL_MODEL` default stays the literal
    last-resort; the pin moves via env at switch time (Eval below).
- **`lib/litellm-keys.sh`** — FIXED a latent consolidation bug:
  `pipeline_model="${KANBAN_MODEL:-matrix-coder}"` resolved to the literal
  after KANBAN_MODEL left .env (minted keys would have been scoped to the
  deprecated model). Now knob-driven:
  `coding) models="${HARNESS_DEFAULT_MODEL:-matrix-coder}"` and
  `pipeline_model="${KANBAN_MODEL:-${HARNESS_DEFAULT_MODEL:-matrix-coder}}"`.
  Help/output text updated (the stale "matrix-gemma4-moe" list is gone).
- **`agents-skills/creative-regression/references/challenges.json`** —
  FROZEN challenge set (measurement baseline): 2 critic challenges pinned
  to `matrix-coder`. After the switch those 404 upstream (deprecated
  alias). **Action at switch time: version-bump the set (v2) with the
  critic model → matrix-main** — deliberate, since the set is the
  baseline; not done now.

## Rollout

1. Matrix side lands (preconditions above) + probe checklist recorded.
2. `APPLY_PROBE_MODEL=matrix-main scripts/litellm-config-apply.sh` in an
   idle window (explicit ask; severs active proxy sessions). The apply
   verifies: health, md5 host==container, all 8 config models in
   `/v1/models` (5 live + 2 deprecated + embeddings), a matrix-main
   completion 200 (the Basalt path), 6-image guardrail 400.
3. `scripts/switch-default-model.sh matrix-main` — knob switch + skill.yml
   catalog + drift test + live completion test.
4. Manual steps (printed by the switch script): batched recreate window
   (skill-runner rebuild + mcp/presenton recreates), **memory service key
   scope** (currently `[matrix-coder, homelab-embedding-v1]` — must move
   to `[matrix-main, homelab-embedding-v1]` or memory extraction 403s),
   `~/.pi/agent/settings.json` defaultModel, alias-registry + README_SIRI
   docs, `GOLDEN_EVAL_MODEL=matrix-main` (the eval pin moves with the
   default), creative-regression challenge-set version bump,
   `MEMORY_INJECT_MODELS` decision (default: matrix-main STAYS OUT —
   coding surfaces keep the lean treatment matrix-coder had; add later
   deliberately).
5. `cli/proposals.sh mark-applied tier1-litellm-matrix-main-alias` +
   archive per convention.

**Rollback (two tiers)**:
- **Light (model problems)**: `HARNESS_DEFAULT_MODEL=matrix-coder` in
  `.env` + recreate window. Works because the deprecated entries stay in
  the config (What #3). Requires vLLM serving qwen38-27b on matrix:8000.
- **Heavy (config problems)**:
  `scripts/litellm-config-rollback.sh <backup>` — the apply script's
  snapshot; restores the 2026-12-15 config (matrix-coder live, no
  matrix-main) + force-recreate.

Note: the `HARNESS_DEFAULT_MODEL` consolidation
(`tier2-harness-default-model-consolidation`, accepted 2026-12-21) is the
enabler — this switch is its first use.

## Eval

This is a MODEL change, not a behavior-neutral refactor — the protocol is
before/after with the model fixed per change (EVAL_PROTOCOL.md):

- **Baseline (before)**: `python3 evals/golden.py run` with
  `GOLDEN_EVAL_MODEL=matrix-coder` (the current main) — the pre-switch
  reference.
- **After**: the same suite with `GOLDEN_EVAL_MODEL=matrix-main` (the
  golden eval's model pin must move with the default — matrix-coder is
  deprecated after the switch; `GOLDEN_EVAL_MODEL` is the documented
  exception pin, not a default). Stochastic evals: every sample must pass.
- **Target case**: matrix-main completions 200 through the proxy with
  honest cost metadata ($3/$15) in the spend logs; fallback to
  studio-inkling-mini fires when Basalt is down (router fallback live);
  the 6-image guardrail still 400s; the reasoning guard remaps
  medium→high on matrix-main (scope var live).
- **Negative controls**: an empty `BASALT_API_KEY` must 401 on the
  matrix-main route without affecting the other models; a bad upstream
  model id must fail at the apply's verify step (probe model), not
  silently fall back; a call to the deprecated matrix-coder must 404
  upstream (not silently serve the new model).
