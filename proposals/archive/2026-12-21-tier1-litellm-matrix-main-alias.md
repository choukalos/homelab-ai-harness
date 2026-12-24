# LiteLLM: add matrix-main (nemo chonk 95B mxfp4 on Basalt), retire matrix-coder/-fast from active use

- slug: tier1-litellm-matrix-main-alias
- date: 2026-12-21
- tier: 1
- status: applied
- applied: 2026-12-24 (chuck-directed closeout) — live Thor LiteLLM proxy verified: `matrix-main` completion HTTP 200; `/v1/models` contains exactly six models including `matrix-main` and `matrix-main-fast`; both legacy aliases are hidden and direct completions return HTTP 403 `Model is blocked`. Host/container config MD5 matches (`7895246debab2566e8dd3f63f8722525`) and `litellm-proxy` is healthy. Accepted then marked applied through the admin CLI.

> **Decision selected 2026-12-22:** Chuck selected **full blocking** with
> `model_info.blocked: true` (hidden from `/v1/models`; direct calls return
> 403). Hide-only `discoverable: false` was not selected. The apply/rollback
> verifiers implement these full-block semantics. The cutover is applied;
> live verification and the 2026-12-24 closeout are recorded below.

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
3. **DEPRECATE + BLOCK `matrix-coder` + `matrix-coder-fast` in the
   proposed config** — the committed config keeps them as deprecated
   aliases; the proposed config on the task branch (not applied) adds
   `model_info.blocked: true`, so they
   disappear from `/v1/models` and direct requests return 403. Nothing
   routes to them (knob, skill defaults, creative pins, and fallbacks all
   moved). A blocked alias is NOT a knob-only rollback path: a full legacy
   revert must restore an inspected unblocked backup, re-home/start qwen38,
   restore the legacy reasoning/key scopes, and then switch the knob.
   Costs + windows archived in `litellm/model-cost-archive.md`.
4. **FALLBACKS** — `matrix-main -> studio-inkling-mini` (as normal); the
   old `matrix-copywriter -> matrix-coder` leg moves to
   `matrix-copywriter -> matrix-main` (matrix-coder is deprecated and no
   longer a fallback target). `matrix-copywriter` itself is unchanged
   (Ollama 11434 — not affected by the port-8000 swap).
5. **GUARDRAIL SCOPE** — `.env` gains
   `HOMELAB_QWEN_VLLM_MODELS=matrix-main,matrix-main-fast` (the
   reasoning-effort normalization scope in `litellm/homelab_guardrails.py`;
   last-resort scope is now `matrix-main,matrix-main-fast`, and the
   thinking-off default is `matrix-main-fast`. The legacy aliases stay OUT
   of the normal scope; a full legacy revert must explicitly restore
   `matrix-coder,matrix-coder-fast` and `matrix-coder-fast`. The drift test
   documents the vars as exceptions (scope lists, not defaults).
6. **Apply-script future-proofing** — `scripts/litellm-config-apply.sh`'s
   verify step hardcoded the 6-model set and a `matrix-coder` completion
   test; applying this config would have failed its own verify. The verify
   now DERIVES the expected model set from the config and probes a
   three-tier probe model: `APPLY_PROBE_MODEL` env > the
   `HARNESS_DEFAULT_MODEL` knob (if in the config) > first chat-mode
   model. For this apply: `APPLY_PROBE_MODEL=matrix-main` is required when
   the current knob is retired/blocked, so the new Basalt path is tested.
   The verify step also hides blocked aliases, rejects direct blocked calls
   with 403, rejects blocked fallback edges, and fails on unexpected
   DB-backed models. `scripts/switch-default-model.sh` refuses blocked aliases
   and runs a live completion test after the drift test.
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
  (vLLM/qwen38-27b stopped or re-homed; a full legacy revert requires
  starting/re-homing qwen38 as described in the rollback section). Matrix
  side is staged per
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
  - `tests/test_homelab_guardrails.py` — legacy matrix-coder scopes are set
    explicitly at test import, independent of the production matrix-main
    defaults; the reasoning-remap tests do not claim Basalt vocabulary.
  - `tests/test_litellm_context_sync.py` — synthetic fixtures, no change.
  - `tests/test_execution_traces.py` — synthetic event payload, no change.
  - `tests/test_default_model_drift.py` — rewritten to require every explicit
    skill manifest alias to match the active knob (legacy aliases only during
    an explicit full revert), and to treat the reasoning scope variables as
    documented exceptions rather than defaults.
  - `evals/fixtures/f03.json` — FROZEN golden fixture; still honest (the
    deprecated matrix-coder alias remains in the config), no change.
  - `evals/golden.py` — last-resort default is now `matrix-main`; eval runs
    still require an explicit fixed `--model`/`GOLDEN_EVAL_MODEL` for a
    before/after comparison (Eval below).
- **`lib/litellm-keys.sh`** — FIXED a latent consolidation bug:
  `pipeline_model="${KANBAN_MODEL:-matrix-coder}"` resolved to the literal
  after KANBAN_MODEL left .env (minted keys would have been scoped to the
  deprecated model). Now knob-driven with a matrix-main last resort:
  `coding) models="${HARNESS_DEFAULT_MODEL:-matrix-main}"` and
  `pipeline_model="${KANBAN_MODEL:-${HARNESS_DEFAULT_MODEL:-matrix-main}}"`.
  Help/output text updated (the stale "matrix-gemma4-moe" list is gone).
- **`agents-skills/creative-regression/references/challenges.json`** —
  staged as **v2** with both critic challenges on `matrix-main` (prompts and
  deterministic checks unchanged). This is a deliberate measurement-baseline
  bump; a fresh live baseline and reasoning-floor calibration are required
  after cutover, and v1 results remain archived for comparison history.

## Rollout

1. Matrix side lands (preconditions above) + probe checklist recorded.
2. `APPLY_PROBE_MODEL=matrix-main scripts/litellm-config-apply.sh` in an
   idle window (explicit ask; severs active proxy sessions). The apply
   verifies: health, md5 host==container, six active models in `/v1/models`,
   two blocked legacy aliases hidden and direct calls 403, no unexpected
   DB-backed models, a matrix-main completion 200, and 6-image guardrail 400.
3. `scripts/switch-default-model.sh matrix-main` — knob switch + skill.yml
   catalog + drift test + live completion test.
4. Manual steps (printed by the switch script): batched recreate window
   (skill-runner rebuild + mcp/presenton recreates), **memory service key
   scope** (inspect the live DB; target `[matrix-main,
   homelab-embedding-v1]` or memory extraction 403s),
   `~/.pi/agent/settings.json` defaultModel, alias-registry + README_SIRI
   docs, `GOLDEN_EVAL_MODEL=matrix-main` (the eval pin moves with the
   default), the staged creative-regression v2 live baseline,
   `MEMORY_INJECT_MODELS` decision (default: matrix-main STAYS OUT —
   coding surfaces keep the lean treatment matrix-coder had; add later
   deliberately).
5. `cli/proposals.sh mark-applied tier1-litellm-matrix-main-alias` +
   archive per convention.

**Rollback (normal and full legacy are separate)**:
- **Normal proxy rollback**: `scripts/litellm-config-rollback.sh <backup>`
  using the exact snapshot printed by apply. It restores that config and
  verifies its derived model set; follow its default-model recommendation
  and recreate consumers if the knob is absent.
- **Full legacy revert**: choose an inspected older, unblocked pre-cutover
  backup (not automatically the latest), restore it with the same script,
  run Matrix's `scripts/basalt-daily-rollback.sh`, restore qwen38 boot/media
  settings, then run `scripts/switch-default-model.sh matrix-coder` and
  restore `GOLDEN_EVAL_MODEL`, `HOMELAB_QWEN_VLLM_MODELS`,
  `HOMELAB_QWEN_THINKING_OFF_MODELS`, pi `defaultModel`, key scopes, and the
  v1 creative-regression baseline. Exact commands are in
  `docs/basalt_daily_swap_runbook.md` and
  `docs/thor_model_alias_registry.md`. A blocked alias cannot be selected
  by the knob alone.

Note: the `HARNESS_DEFAULT_MODEL` consolidation
(`tier2-harness-default-model-consolidation`, accepted 2026-12-21) is the
enabler — this switch is its first use.

## Applied (2026-12-24, chuck-directed)

Closed through `cli/proposals.sh accept` followed by `cli/proposals.sh mark-applied` and archived with this file. Live closeout checks against `http://192.168.4.54:4000`:

- `matrix-main` completion: HTTP 200.
- `/v1/models`: exactly `embeddings`, `homelab-embedding-v1`, `matrix-copywriter`, `matrix-main`, `matrix-main-fast`, and `studio-inkling-mini`.
- `matrix-coder` and `matrix-coder-fast`: absent from `/v1/models`; direct completion attempts both returned HTTP 403 with `Model is blocked`.
- `litellm-proxy`: healthy; host and container config MD5 both `7895246debab2566e8dd3f63f8722525`.

This lifecycle closeout did not re-verify consumer recreates, memory key-scope migration, or a fresh creative-v2 baseline; Chuck directed the applied status after the proxy checks above.

## Eval

This is a MODEL change, not a behavior-neutral refactor — the protocol is
before/after with the model fixed per change (EVAL_PROTOCOL.md):

- **Baseline (before)**: `python3 evals/golden.py run` with
  `GOLDEN_EVAL_MODEL=matrix-coder` (the pre-cutover legacy main) — the
  historical pre-switch reference.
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
  silently fall back; with the proposed blocked config, direct matrix-coder
  calls must be hidden from `/v1/models` and return 403 (not silently serve
  the new model). The committed deprecated/unblocked config's upstream 404
  is a different state and must not be documented as the blocked behavior.
