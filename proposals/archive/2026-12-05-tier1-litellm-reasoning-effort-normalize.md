# LiteLLM: normalize reasoning_effort for matrix vLLM (fix silent model fallback + 400s)

- slug: tier1-litellm-reasoning-effort-normalize
- date: 2026-12-05
- tier: 1
- status: applied
- applied: 2026-12-05 (chuck: "let's give it a shot") — applied 21:20 UTC
  via `scripts/litellm-config-apply.sh`: healthy ~26 s, md5 host==container,
  /v1/models complete, text 200, 6-image guardrail rejection intact.
  E2E post-apply proof: matrix-coder + medium/off/high and
  matrix-coder-fast + medium/off/high all 200 and answered BY THE REQUESTED
  model (no silent inkling fallback); guard log shows each rewrite
  (medium→high, off→none; fast: any→none). Rollback source:
  `litellm/backups/config.yml.2026-12-05T212048Z.bak`.

## What

Add a second guardrail callback, `homelab_guardrails.reasoning_guard`
(`litellm/homelab_guardrails.py`), registered in
`litellm_settings.callbacks` (`litellm/config.proposed.yml`). It rewrites
`reasoning_effort` before the request leaves the proxy:

- **matrix-coder** (qwen38-27b, thinking on): `medium`→`high`,
  `minimal`→`low`, `off`→`none`. `none`/`low`/`high`/`xhigh` and unknown
  values pass through untouched.
- **matrix-coder-fast** (same model, `enable_thinking: false` via
  extra_body): ANY `reasoning_effort` → `none` — upstream rejects effort +
  thinking-off as "conflicting Qwen4 thinking settings" (probed 2026-12-05:
  even `high`/`low` conflict; only `none`/omit passes).

Scoped by model name (`HOMELAB_QWEN_VLLM_MODELS`,
`HOMELAB_QWEN_THINKING_OFF_MODELS` env-overridable) — the OMLX
(studio-inkling-mini) and Ollama (matrix-copywriter, embeddings) backends
accept other vocabularies and are untouched. Normalization logic is a pure
function (`_normalize_reasoning_effort`), host-unit-tested
(`tests/test_homelab_guardrails.py`, 31 tests).

## Why (evidence)

- Upstream probe, direct against `matrix:8000` (2026-12-05):
  `reasoning_effort` — `xhigh/high/low/none` → 200; `medium`/`minimal` →
  400 `unsupported Qwen4 reasoning_effort`; `off` → 400 at vLLM's request
  deserializer (unknown variant). With `chat_template_kwargs.
  enable_thinking=false`: any effort → 400 `conflicting Qwen4 thinking
  settings`; only `none` → 200.
- Client-visible failure (matrix, 2026-12-05, proxy logs 14:40–14:45):
  `400 unsupported reasoning effort "medium"` on model group matrix-coder.
- **The nastier half**: on `matrix-coder` the 400 triggered the router
  fallback to `studio-inkling-mini` — short prompts were silently served by
  the WRONG model (observed: `"model":"Inkling-2-Mini-oQ4e-mtp"` on a
  matrix-coder request). The user-visible 400 only happened when the
  fallback ALSO failed (`Prompt is too long: 32313 > 30000` — OMLX's
  context limit on the 32k-token session). On `matrix-coder-fast` there is
  no fallback entry, so the raw 400 surfaced (log 14:45:03, the
  conflicting-settings variant).

## Files touched

- `litellm/homelab_guardrails.py` — `QWEN_VLLM_MODELS`,
  `QWEN_THINKING_OFF_MODELS`, `QWEN_EFFORT_REMAP`,
  `_normalize_reasoning_effort()`, `ReasoningEffortGuard` + `reasoning_guard`
  instance (module docstring updated).
- `litellm/config.proposed.yml` — `+ homelab_guardrails.reasoning_guard`
  in `litellm_settings.callbacks` (+ header note). No other config delta.
- `tests/test_homelab_guardrails.py` — 14 new tests (normalize pure
  function + hook behavior on both model groups, thinking-off rule,
  pass-through guarantees).

## Risk + rollback

Low. The guard only fires on requests that would otherwise 400 (known-bad
effort values on the two vLLM model groups); everything else is a no-op.
Mapping choice `medium`→`high` keeps reasoning engaged for a coder model;
chuck can retune the remap table (one dict) if `high` proves too heavy.
Failure mode is fail-closed: if the guard misfires, requests get the same
upstream 400 they get today.

Apply: `scripts/litellm-config-apply.sh` (baseline → snapshot → validate
including in-container guardrail import → atomic swap → force-recreate →
wait+verify; severs active proxy sessions).
Rollback: `scripts/litellm-config-rollback.sh <backup>` (prints at apply
time).