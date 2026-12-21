# Model cost archive — retired litellm entries

Durable record of retired model aliases: their full `model_info` (costs,
windows, capability flags) at retirement, the retirement date, the reason,
and the successor. Costs in this harness are informational (local models,
no budget cap) — they drive spend tracking, Grafana dashboards, kanban
cost estimates, and creative-regression measurements, so the history must
be auditable.

Convention: when a model alias is retired from `litellm/config.yml`, its
full entry is appended here BEFORE the retirement lands. The live config
never carries retired entries.

---

## 2026-12-21 — matrix-coder + matrix-coder-fast (qwen38-27b, vLLM matrix:8000)

**Deprecated** at the matrix-main switch (proposals/2026-12-21-tier1-litellm-
matrix-main-alias.md) — entries KEPT in the config, marked DEPRECATED (chuck
2026-12-21: "keep the old names but mark deprecated; clean up later").
Superseded by **matrix-main** / **matrix-main-fast** (nemo chonk 95B mxfp4 on
Basalt, matrix:8000). Reason: the new main model is larger (95B vs 27B dense)
and the 27B's port-8000 slot is taken by Basalt. After the switch the
aliases' api_base points at Basalt, so they 404 upstream (qwen38-27b not
found) until vLLM is re-homed — inert, not broken-in-use (nothing routes to
them: knob, skill defaults, and fallbacks all moved). The `qwen38-27b`
weights remain on the matrix host; the aliases can be revived (re-home vLLM
+ re-point api_base) if a cheap/fast tier is wanted again.

**Rollback value (matrix, 2026-12-21)**: keeping the entries makes the
switch reversible at the KNOB level, not just the config level. If the new
model misbehaves after the switch, rollback is `HARNESS_DEFAULT_MODEL=
matrix-coder` + a recreate window — NO litellm config rollback needed,
because the matrix-coder entries are already live in the config. Precondition:
vLLM must be serving qwen38-27b on matrix:8000 (if Basalt owns 8000 and
vLLM is re-homed, re-point the two deprecated entries' api_base — one line
each — so the light rollback works while Basalt stays up). The heavy
rollback (config backup restore + force-recreate via
`scripts/litellm-config-rollback.sh`) remains the fallback for config-level
problems.

**Cleanup pass (later)**: remove both entries from the config, drop the
deprecated-scope note in `.env` (`HOMELAB_QWEN_VLLM_MODELS`), bump the
creative-regression challenge set (critic model matrix-coder → matrix-main),
and remove the DEPRECATED banners.

### matrix-coder (deprecated entry, as staged 2026-12-21)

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

### matrix-coder-fast (deprecated entry, as staged 2026-12-21)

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
| matrix-coder / -fast (27B, deprecated) | 0.75 | 4.50 | original main; set "like an opus model" at a fraction (chuck, 2026-12-21) |
| **matrix-main (95B mxfp4)** | **3.00** | **15.00** | Sonnet-4 public frontier anchor; 4x the 27B |
| **matrix-main-fast (95B mxfp4, thinking off)** | **3.00** | **15.00** | same backend + cost as matrix-main |
| matrix-copywriter (gemma4:31b) | 0.10 | 0.10 | unchanged |
| studio-inkling-mini | 0.25 | 2.00 | unchanged (backup) |
