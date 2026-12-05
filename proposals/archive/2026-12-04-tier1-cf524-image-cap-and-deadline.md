# CF-524 image cap + 110 s deadline: LiteLLM guardrail callback + per-deployment timeouts

- slug: tier1-cf524-image-cap-and-deadline
- date: 2026-12-04
- status: applied
- tier: 1
- applied: 2026-12-05 (chuck: accept/close as implemented) — re-applied and
  expanded by `2026-12-05-tier1-cf524-image-guardrail-live` (safe
  apply/rollback scripts, force-recreate runbook, `timeout` key fix)
- **Reconstructed 2026-12-05** from the `litellm/config.broken` header, the
  `compose/compose.ai-core.yml` comment, and the DB row — the original file
  was never committed and never had a DB row (tipcalc precedent, 2026-11-24).

## What

1. `homelab_guardrails.cf_guard` callback in `litellm_settings.callbacks`:
   rejects chat completions with >5 images (or >15 MB image payload) with a
   clean actionable 400 BEFORE the model. A >5-image turn 524s on
   Cloudflare's 120 s origin read timeout (llm.choukalos.com, non-Enterprise
   — not configurable) AND poisons the session: the images persist in the
   conversation context, so every later turn re-prefills them and 524s too.
   Model-agnostic by design: the cap is on the REQUEST, not the model.
   Module loads from `/app/homelab_guardrails.py` (file-mounted by
   `compose.ai-core.yml`; entry names the instance `cf_guard`, not the
   class). Pure counting logic host-unit-tested
   (`tests/test_homelab_guardrails.py`, 17 tests).
2. `timeout: 110` on the agent-facing chat models (180 s matrix-copywriter
   for Ollama's ~46 s cold load): any remaining turn >110 s gets a clean
   proxy error instead of a CF 524 at 120 s (session survives, agent can
   retry/split). `num_retries: 0` on the matrix twins so a timed-out attempt
   doesn't stretch the deadline (router-level fallbacks still fire on first
   failure).

## Why (evidence)

- `proposals/archive/2026-11-19-tier1-cloudflare-524-read-timeout.md`
  (dismissed 2026-11-19): the CF zone read timeout is not configurable on
  the non-Enterprise plan — the 524 symptom remained a known limitation.
- 2026-11-16/17 SW Holiday Spoof run: 11 of 36 shot-director children died
  on `524 origin_response_timeout` (120 s) in one wave.
- 2026-08-27 probe (video-analyze SKILL.md): matrix-coder accepts at most 5
  images per request; a 5-image turn stays under the 120 s CF budget, 6+
  does not.

## What happened on 2026-12-04 (incident + rollback)

- The proposed config (kept as `litellm/config.broken`) was applied and the
  proxy **died at startup with ModuleNotFoundError** —
  `homelab_guardrails.py` was not yet mounted into the container.
- Rolled back to the no-callback config (the live `litellm/config.yml`);
  the compose volume mount (`../litellm/homelab_guardrails.py:
  /app/homelab_guardrails.py:ro`) was added the same day.
- Review note (2026-12-04): the canonical deployment key is `timeout` —
  `request_timeout` only works as a low-precedence fallback in v1.104.0
  (`router._get_timeout` precedence: caller > `litellm_params.timeout` >
  `litellm_params.request_timeout` > router settings).

## Risk + rollback

Low-moderate. The guardrail only rejects requests that would otherwise 524
(worse) or error upstream. Rollback = remove the callback entry + restore
the prior config (done manually 2026-12-04; automated since 2026-12-05 by
`scripts/litellm-config-apply.sh` / `scripts/litellm-config-rollback.sh`).

## Files touched

- `litellm/config.yml` (live — the no-callback rollback state after the
  incident)
- `litellm/config.broken` (the 2026-12-04 proposed config — superseded by
  `litellm/config.proposed.yml` 2026-12-05)
- `litellm/homelab_guardrails.py` (new — the guardrail module)
- `compose/compose.ai-core.yml` (volume mount for the module)
- `tests/test_homelab_guardrails.py` (new — 17 host unit tests)
