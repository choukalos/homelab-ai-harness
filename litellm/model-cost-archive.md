# Model cost archive — retired litellm entries

Durable record of retired model aliases: their full `model_info` (costs,
windows, capability flags) at retirement, the retirement date, the reason,
and the successor. Costs in this harness are informational (local models,
no budget cap) — they drive spend tracking, Grafana dashboards, kanban
cost estimates, and creative-regression measurements, so the history must
be auditable.

Convention: when a model alias leaves the active set, its full pre-retirement
entry is appended here BEFORE the change lands. A blocked alias may remain in
`config.proposed.yml` solely as rollback material with
`model_info.blocked: true`; it is not an active/live model. The archived YAML
below records the pre-block entry and does not imply that the alias is still
selectable.

---

## 2026-12-21 — matrix-coder + matrix-coder-fast (qwen38-27b, vLLM matrix:8000)

**Deprecated in the committed config; blocked in the uncommitted proposed
config** (proposals/2026-12-21-tier1-litellm-matrix-main-alias.md). The
committed config kept the entries as deprecated aliases per chuck 2026-12-21
("keep the old names but mark deprecated; clean up later"). The proposed
config adds `model_info.blocked: true`, hiding them from `/v1/models` and
rejecting direct calls with 403. Superseded by **matrix-main** /
**matrix-main-fast** (nemo chonk 95B mxfp4 on Basalt, matrix:8000). The new
main model is larger (95B vs 27B dense), and Basalt takes the port-8000 slot.
The legacy aliases' api_base still points at Basalt, so they cannot serve
qwen38-27b until vLLM is re-homed. The weights remain on the matrix host;
revival requires an unblocked config plus the appropriate upstream re-home.

**Rollback semantics (2026-12-21 follow-up)**: in the committed
deprecated/unblocked config, a knob revert to matrix-coder is possible only
after qwen38-27b is serving and the legacy reasoning scopes/key allowlists
are restored. In the proposed blocked config that shortcut is invalid: use
`scripts/litellm-config-rollback.sh <chosen-unblocked-backup>` first, then run
`scripts/switch-default-model.sh matrix-coder` after Matrix qwen38 is live.
The normal latest-backup proxy rollback and the full pre-matrix-main revert
are documented separately in `docs/basalt_daily_swap_runbook.md` and
`docs/thor_model_alias_registry.md`; do not confuse them.

**Cleanup pass (later, after the rollback window)**: remove both entries from
the config, drop the deprecated-scope note in `.env`
(`HOMELAB_QWEN_VLLM_MODELS`), and remove the DEPRECATED/BLOCKED banners. The
creative-regression challenge set is already staged as v2 with critic model
matrix-main; a fresh live baseline is still required.

### matrix-coder (pre-block deprecated entry, archived 2026-12-21)

```yaml
- model_name: matrix-coder
  model_info:
    mode: chat
    max_input_tokens: 163840
    max_output_tokens: 32768
    supports_function_calling: true
    supports_parallel_function_calling: true
    supports_vision: true
    supports_reasoning: true
    supports_response_schema: true
    supports_prompt_caching: true
    input_cost_per_token: 0.00000075     # $0.75 / 1M input tokens
    output_cost_per_token: 0.0000045     # $4.50 / 1M output tokens
    cache_creation_input_token_cost: 0.000000075   # $0.075 / 1M
    cache_read_input_token_cost: 0.0000000075      # $0.0075 / 1M
  litellm_params:
    model: openai/qwen38-27b
    api_base: http://matrix:8000/v1
    api_key: "unused"
    num_retries: 0
    timeout: 110
```

Cost summary: **$0.75/M in, $4.50/M out, $0.075/M cache-write, $0.0075/M
cache-read.** Window: 229376 (synced 2026-12-13 from upstream max_model_len
262144 − 32768 output) — **re-synced 2026-12-21 to 163840** (upstream vLLM
max_model_len now 196608; the live config was over-declaring by ~65k tokens
— the 2026-12-12 incident class; the next litellm apply lands the honest
number). This was the harness default model
(`HARNESS_DEFAULT_MODEL` knob) from 2026-12-21 (consolidation) until the
matrix-main switch.

### matrix-coder-fast (pre-block deprecated entry, archived 2026-12-21)

```yaml
- model_name: matrix-coder-fast
  model_info:
    mode: chat
    max_input_tokens: 163840
    max_output_tokens: 32768
    supports_function_calling: true
    supports_parallel_function_calling: true
    supports_vision: true
    supports_reasoning: false
    supports_response_schema: true
    supports_prompt_caching: true
    input_cost_per_token: 0.00000075     # $0.75 / 1M input tokens
    output_cost_per_token: 0.0000045     # $4.50 / 1M output tokens
    cache_creation_input_token_cost: 0.000000075   # $0.075 / 1M
    cache_read_input_token_cost: 0.0000000075      # $0.0075 / 1M
  litellm_params:
    model: openai/qwen38-27b
    api_base: http://matrix:8000/v1
    api_key: "unused"
    num_retries: 0
    timeout: 110
    extra_body:
      chat_template_kwargs:
        enable_thinking: false
```

Cost summary: **same as matrix-coder** ($0.75/M in, $4.50/M out).
Difference: `supports_reasoning: false` + `enable_thinking: false`
(straightforward-task fast mode). The reasoning-guard callback's
`HOMELAB_QWEN_VLLM_THINKING_OFF_MODELS` scope referenced this alias; after
deprecation that scope is inert (no matching live model) — extend the
scopes only if a thinking-off alias returns.

### Cost lineage (for the record)

| Model | in $/M | out $/M | note |
|---|---|---|---|
| matrix-coder / -fast (27B, legacy; blocked in proposed config) | 0.75 | 4.50 | original main; set "like an opus model" at a fraction (chuck, 2026-12-21) |
| **matrix-main (95B mxfp4)** | **3.00** | **15.00** | Sonnet-4 public frontier anchor; 4x the 27B |
| **matrix-main-fast (95B mxfp4, thinking off)** | **3.00** | **15.00** | same backend + cost as matrix-main |
| matrix-copywriter (gemma4:31b) | 0.10 | 0.10 | unchanged |
| studio-inkling-mini | 0.25 | 2.00 | unchanged (backup) |
