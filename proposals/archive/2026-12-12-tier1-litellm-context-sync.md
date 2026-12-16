# LiteLLM: sync model_info context windows from upstream max_model_len (kill the static-declaration drift)

- slug: tier1-litellm-context-sync
- date: 2026-12-12
- tier: 1
- status: applied

## What

New `scripts/litellm-context-sync.py` keeps every litellm model's declared
context window honest against the backend that actually serves it:

- For each model that declares `model_info.max_input_tokens` and routes to an
  OpenAI-compatible backend (`model: openai/<id>`), the script GETs
  `{api_base}/models`, reads the upstream `max_model_len` (OMLX and vLLM both
  report it — verified live 2026-12-12), and recomputes
  `max_input_tokens = max(4096, max_model_len - max_output_tokens)`.
- `--check` (default): report drift, exit 1 on drift/error (cron-ready).
  `--fix`: rewrite the `max_input_tokens` lines in place — surgical
  line-level edit, comments/formatting preserved byte-for-byte (no YAML
  round-trip on this heavily-commented config) — then re-parse + re-scan to
  validate; a failed validation refuses to write.
- `--json` for machine consumption. Hostname resolution: DNS first, then the
  repo `.env` convention (`<HOST>_IP` → hostname: MAC_STUDIO_IP→macstudio,
  MATRIX_IP→matrix). `os.environ/VAR` api_key indirection resolves from the
  env file. One fetch per unique api_base (models sharing a backend reuse it).
- Upstream errors never rewrite a value: `--fix` leaves the declared number
  and WARNs (an outage must not corrupt config or block an unrelated apply).

Apply-runbook integration: `scripts/litellm-config-apply.sh` gains step 3b
(between pre-validate and atomic swap) — the proposed config is synced
before the swap, so every apply lands honest numbers automatically. The
sync is advisory to the apply: errors log a WARN, never die the runbook.

Tests: `tests/test_litellm_context_sync.py` — 14 offline tests (compute rule
+ floor clamp, scanning, shape validation, host-map/key resolution, URL
construction, end-to-end check/fix with mocked upstream: comment
preservation, idempotency, outage-leaves-values-intact, missing-upstream-model).

## Why (evidence)

Live drift, measured 2026-12-12 (`litellm-context-sync.py --check` against
the running backends):

| model | declared | upstream max_model_len | honest new | direction |
|---|---|---|---|---|
| studio-inkling-mini | 128000 | 30000 (OMLX @ macstudio:8000) | 13616 | **4.3x OVER — dangerous** |
| matrix-coder | 196608 | 262144 (vLLM @ matrix:8000) | 229376 | under — 32768 wasted |
| matrix-coder-fast | 196608 | 262144 | 229376 | under — 32768 wasted |

- The over-declaration reaches agents through two channels, both verified:
  the running proxy serves `max_input=128000` at `/model/info`, and pi's
  `models-store.json` caches `contextWindow: 128000` for studio-inkling-mini.
  Kanban workers are worse: `mcp/servers/kanban/src/agent/sessions.ts`
  `buildModelsJson()` hardcodes `contextWindow: 200000` for every model.
- **This drift has already caused a user-visible incident**: the 2026-12-05
  reasoning-effort proposal's record (proposals/README.md Current state)
  notes 32k-token sessions that "blew OMLX's ~30k limit" when the router
  fell back to studio-inkling-mini — the ~30k limit was known a week ago;
  the declaration still said 128000.
- Chuck, 2026-12-12: "We should do 4. Especially if I change models it'll
  just be reflected." — model swaps/renames in config go through an apply
  (step 3b re-syncs automatically); the periodic backend-side-retune case
  is a listed follow-up.

## Risk

- **Restart window unchanged**: the sync runs inside the existing apply
  runbook (two HTTP GETs, <1s); the recreate still needs chuck's approval
  window like any config apply.
- **Comment/formatting safety**: surgical line edit + post-validation
  (yaml re-parse + re-scan + refuse-on-failure); proven on a copy of the
  live proposed config — 74 comment lines preserved, only the 3 target lines
  changed, re-check clean (idempotent).
- **Outage safety**: unreachable backends leave declared values untouched +
  WARN; the apply never dies on sync.
- **studio-inkling-mini's honest number is smaller (13616)** — that's the
  point: agents get a true budget instead of silently overflowing. If 30k
  total is too tight, the fix is upstream (more OMLX memory, or route to
  gemma-4-26B-A4B which OMLX already serves at max_model_len 262144, or
  gemma-4-E4B at 131072) — never inflate the declaration.
- **matrix-coder grows to 229376** — vLLM's `max_model_len` is its launch
  cap (KV already allocated for 262144), so advertising the true headroom
  is safe; if a future vLLM launch lowers the cap, the next sync follows it
  down automatically.
- Floor clamp (window − output < 4096) is reported loudly, never silent.

## Files touched

- `scripts/litellm-context-sync.py` (new — the sync tool)
- `tests/test_litellm_context_sync.py` (new — 14 offline tests)
- `scripts/litellm-config-apply.sh` (step 3b: sync proposed config pre-swap)
- `proposals/README.md` (Current state refresh)
- Apply-time (post-approval, no manual edits): `litellm/config.proposed.yml`
  and `litellm/config.yml` get synced values via step 3b.

## Rollout

1. chuck reviews + accepts: `cli/proposals.sh accept tier1-litellm-context-sync`
2. Apply window (same gates as any config apply — severs active proxy
   sessions): `scripts/litellm-config-apply.sh` — step 3b rewrites the three
   values pre-swap; the verify step proves host==container md5 + completions.
3. Verify: `/model/info` shows 13616/229376/229376; pi's models-store
   refreshes on next model fetch; an over-budget prompt to studio-inkling-mini
   now fails fast client-side (honest budget) instead of truncating upstream.
4. `cli/proposals.sh mark-applied tier1-litellm-context-sync` + archive.

## Follow-ups (deliberately NOT in this proposal)

- **Scheduled drift check** (tier2): daily scheduler skill running
  `--check --json`; on drift → kanban idea (propose-only, never auto-apply).
  Catches backend-side retunes (same model id, new max_model_len) that no
  config apply triggers.
- **kanban `sessions.ts`**: `buildModelsJson()` hardcodes
  `contextWindow: 200000` — should read `max_input_tokens` from
  `/model/info` (the `modelCostRates` pattern already fetches that endpoint).
- **Ollama backends**: matrix-copywriter/embeddings declare no syncable
  window; ollama reports context via `/api/show` (different shape) — future
  extension if ever needed.

## Applied

**Applied 2026-12-15** (config apply via `scripts/litellm-config-apply.sh`,
step 3b — commit `e566531` "context-sync at apply — studio-inkling-mini
13616->105616 (upstream reachable, real window)"; the tool re-synced
inkling-mini to the upstream's RETUNED window at apply time — 105616, not
the proposal-time 13616 — which is exactly the auto-tracking behavior the
proposal asked for). Lifecycle closed 2026-12-16 at chuck's ask
("make sure it is both accepted and deployed and archive it").

**Verified 2026-12-16** (pi session, all read-only):
- step 3b present in `scripts/litellm-config-apply.sh` (sync --fix runs
  pre-swap; errors WARN, never kill the apply)
- live proxy `/model/info`: matrix-coder 229376, matrix-coder-fast 229376,
  studio-inkling-mini 105616 (synced values)
- `litellm-context-sync.py --check`: **drifted=0** on both reachable
  upstreams (matrix: 262144 declared 229376 ok); macstudio OMLX currently
  unreachable — tool correctly REFUSED to rewrite inkling-mini (the
  outage-safety design working as specified)
- `litellm/config.yml` md5 host == litellm-proxy container
  (`1198efffc57f1006e2151c8da28b2502`)

Follow-ups remain deliberately out of scope (scheduled drift check,
kanban `sessions.ts` contextWindow read, Ollama backends) — see the
proposal's Follow-ups section.