# Harness: consolidate "the default model" to a single knob (HARNESS_DEFAULT_MODEL)

- slug: tier2-harness-default-model-consolidation
- date: 2026-12-21
- tier: 2
- status: accepted

> **Implementation follow-up (2026-12-21, staged; not applied):** the
> matrix-main cutover follow-up changes the final last-resort literal from
> `matrix-coder` to `matrix-main` across the wired code, Compose, MCP
> standalone fallbacks, memory scripts, key minting, and golden-eval default.
> MCP code defaults now honor `HARNESS_DEFAULT_MODEL` too, and the drift guard
> covers them. The original design/audit below records the pre-switch state;
> use `docs/thor_model_alias_registry.md` for the current rollback procedures.
> In particular, the proposed blocked legacy aliases require an unblocked
> config restore before a matrix-coder knob revert.

## What

Today "the default model" (`matrix-coder`) is pinned in ~15 places across 4
layers (audit table below). Switching the daily model means editing all of
them, and a missed pin fails SILENTLY — the surface just keeps running the
old model. This proposal makes one env var the single source of truth so a
default-model switch = **one line in `.env` + one litellm alias entry + one
batched recreate window** — now and in the far future.

**Design:**

1. **One canonical var**: `.env` gains `HARNESS_DEFAULT_MODEL` (the single
   knob). The existing `HARNESS_MODEL` (used only by presenton's
   `CUSTOM_MODEL`) is renamed into it — no second variable meaning the same
   thing. The four redundant model lines that all equal the default
   (`DEMO_WORKFLOW_MODEL`, `MEMORY_EXTRACTION_MODEL`,
   `SKILL_RUNNER_DEFAULT_MODEL`, `KANBAN_MODEL`) are deleted; the override
   env var NAMES remain valid escape hatches (documented in a `.env` comment
   block), they just no longer need to be set. `KANBAN_OWNER_MODELS`
   (strategist/marketing → matrix-copywriter) stays — intentional routing,
   not a default.
2. **Fallback chain everywhere**: every model-default site resolves
   `surface override → HARNESS_DEFAULT_MODEL → "matrix-coder"` last-resort.
   - Code (the `or` idiom, empty-string-safe):
     `os.environ.get("X_MODEL", os.environ.get("HARNESS_DEFAULT_MODEL") or "matrix-coder")`
     applied to `skills/runner/main.py` (`DEFAULT_CHAT_MODEL`),
     `skills/runner/memory/config.py` (`extraction_model`), and the 20
     `skills/*/skill.py` `MODEL_ALIAS` constants (per-skill override var
     kept, hardcoded default replaced).
   - Compose (nested defaults, always-set in production):
     `VAR=${VAR:-${HARNESS_DEFAULT_MODEL:-matrix-coder}}` applied to
     `compose.mcp.yml` (`VISION_MODEL` ×2, `LITELLM_MODEL`, kanban `MODEL`),
     `compose.skill-runner.yml` (`SKILL_RUNNER_DEFAULT_MODEL`),
     `compose.ai-core.yml` (presenton `CUSTOM_MODEL`).
   - MCP server code defaults (`knowledge`/`vision` `VISION_MODEL`, `mysql`
     `LITELLM_MODEL`): **deliberately untouched** — compose always sets the
     env var in production, so the code default is a standalone-execution
     fallback only. Drift test allowlists them with this reason (avoids 3
     image rebuilds for zero production effect).
   - `skills/*/skill.yml` `model_alias:` stays (catalog metadata) but is
     drift-checked against the knob so the `/skills` catalog never lies.
3. **Drift guard**: new standalone test `tests/test_default_model_drift.py`
   (repo convention: `python3 <file>.py`, no pytest) statically proves the
   invariant — no bare `"matrix-coder"` model default survives in the wired
   files, compose fallbacks reference the knob, `skill.yml` values match,
   and no `.env` model var diverges from the knob except the documented
   exceptions. A future pin that drifts fails loudly instead of silently
   running the old model.
4. **Switch tool**: new `scripts/switch-default-model.sh <new-alias>` —
   validates the alias is served by the live proxy (`GET /v1/models`,
   kanban's fail-fast pattern) AND present in the live config's
   `model_list`; surgically rewrites the `HARNESS_DEFAULT_MODEL=` line;
   runs the drift test (must pass); prints the remaining manual steps
   (batched recreate list, key scopes to widen, pi `defaultModel` one-liner,
   doc updates). It changes nothing else and never recreates anything
   (repo rule: recreates are explicit-ask, batched).
5. **Docs**: `docs/thor_model_alias_registry.md` gains a "Default model"
   section (the knob, the surface table, the exception list);
   `README_SIRI.md` default-model lines updated.

**Audit — every current pin (2026-12-21, verified by grep):**

| # | Surface | Current pin | Disposition |
|---|---|---|---|
| 1 | `litellm/config.yml` `model_list` | `matrix-coder` alias entry | switch phase (alias entry, not a default) |
| 2 | `.env` `HARNESS_MODEL` | matrix-coder | renamed → `HARNESS_DEFAULT_MODEL` (the knob) |
| 3 | `.env` `SKILL_RUNNER_DEFAULT_MODEL` | matrix-coder | deleted (override point kept) |
| 4 | `.env` `KANBAN_MODEL` | matrix-coder | deleted (override point kept) |
| 5 | `.env` `DEMO_WORKFLOW_MODEL` | matrix-coder | deleted (override point kept) |
| 6 | `.env` `MEMORY_EXTRACTION_MODEL` | matrix-coder | deleted (override point kept) |
| 7 | `.env` `KANBAN_OWNER_MODELS` | strategist/marketing→copywriter | **exception** (intentional routing) |
| 8 | `.env` `MEMORY_INJECT_MODELS` | copywriter,inkling | **exception** (consent/enrollment allowlist, not a default) |
| 9 | `compose.ai-core.yml` presenton `CUSTOM_MODEL` | `${HARNESS_MODEL}` | → `${HARNESS_DEFAULT_MODEL:-matrix-coder}` |
| 10 | `compose.skill-runner.yml` | `${SKILL_RUNNER_DEFAULT_MODEL:-matrix-coder}` | nested default on the knob |
| 11 | `compose.mcp.yml` knowledge `VISION_MODEL` | hardcoded | nested default on the knob |
| 12 | `compose.mcp.yml` mysql `LITELLM_MODEL` | hardcoded | nested default on the knob |
| 13 | `compose.mcp.yml` vision `VISION_MODEL` | hardcoded | nested default on the knob |
| 14 | `compose.mcp.yml` kanban `MODEL` | `${KANBAN_MODEL:-matrix-coder}` | nested default on the knob |
| 15 | `skills/runner/main.py` `DEFAULT_CHAT_MODEL` | env, default matrix-coder | fallback chain on the knob |
| 16 | `skills/runner/memory/config.py` `extraction_model` | env, default matrix-coder | fallback chain on the knob |
| 17 | 20 × `skills/*/skill.py` `MODEL_ALIAS` | env, default matrix-coder | fallback chain on the knob (mounted — no rebuild) |
| 18 | 3 × MCP server code defaults | env, default matrix-coder | **exception** (compose always overrides) |
| 19 | ~24 × `skills/*/skill.yml` `model_alias` | matrix-coder | drift-checked, updated at switch |
| 20 | `~/.pi/agent/settings.json` `defaultModel` | matrix-coder | **exception** (out of repo; runbook one-liner) |
| 21 | `evals/golden.py` `GOLDEN_EVAL_MODEL` | env, default matrix-coder | **exception** (eval protocol fixes the model by design) |
| 22 | creative-stack pins (story-studio writer/critic, creative-regression fixtures) | matrix-copywriter/matrix-coder | **exception** (intentional model separation + test fixtures) |
| 23 | `lib/litellm-keys.sh` work-type default | matrix-coder | **exception** (key minting is a deliberate scoping act; switch runbook reminds) |
| 24 | memory service key scope (LiteLLM DB) | [matrix-coder, homelab-embedding-v1] | switch phase (DB, not repo) |

## Why (evidence)

- Chuck, 2026-12-21: switching the daily model to a new frontier-class
  model (`matrix-main`, "nemo chonk") is the near-term plan; "I think that's
  something we want to be able to easily do in the future as well." This is
  the enabling work, landed BEFORE the switch so the switch itself is one
  line.
- The pin audit above (2026-12-21, fresh grep): 15+ effective pins, 4
  layers, no single knob. The silent-failure mode is real: every code site
  is `os.environ.get(OVERRIDE, "matrix-coder")` — a missed `.env`/compose
  edit doesn't error, it just keeps the old model (the repo's own
  context-sync incident class: stale declarations cause user-visible
  incidents, proposals/2026-12-12-tier1-litellm-context-sync.md).
- The aliasing architecture is already sound (clients never reference
  Matrix ports — `docs/thor_model_alias_registry.md`); only the DEFAULT is
  unconsolidated. This proposal fixes the default without touching the
  alias mechanism, the fallback chain, or any model behavior.
- Behavior-neutral by construction: every resolved value is identical
  before/after (the knob is set to `matrix-coder`); only the resolution
  path changes.

## Risk

- **Behavior-neutral drift**: mitigated by the drift test (static,
  pre-deploy) + golden-suite before/after with the model fixed (dynamic,
  per `docs/harness/EVAL_PROTOCOL.md`) + post-recreate live verification
  (every surface still logs `matrix-coder`).
- **Compose nested-default syntax** (`${A:-${B:-c}}`): verified with
  `docker compose config` on all three files BEFORE any restart
  (host-side, zero side effects). If a compose version rejects nesting,
  fallback: set the intermediate vars explicitly in `.env` (the override
  points already exist).
- **Rebuild/recreate window**: `main.py` + `memory/config.py` are baked
  into `skill-runner:local` (rebuild); `skills/*/skill.py` is volume-mounted
  (recreate only); the 3 MCP code files are NOT changed (no image rebuild).
  All behavior-neutral; batched into ONE explicit-ask window (repo rule —
  no production rebuilds/recreates without Chuck's ask; avoid the 04:00 CT
  dreamer window). Can be the same window as the nemo chonk switch, in
  which case the window does: this phase's neutral recreate + the litellm
  apply + the one-line switch.
- **`.env` is local (gitignored, 0600)**: the knob lives outside git —
  the drift test + this proposal document it; `.env` edits are surgical
  line replacements (the switch script does the only future edit).
- **Rollback**: git revert of the code/compose changes + restore the six
  `.env` lines + recreate (or simply defer — the changes are inert until
  the recreate window). The litellm config is untouched by this proposal.
  For the matrix-main follow-up, use the normal config rollback or the full
  legacy procedure in `docs/basalt_daily_swap_runbook.md`; a blocked alias
  is not a knob-only rollback target.

## Eval

Behavior-neutral (same model, same prompts, same code paths — only the
default-resolution mechanism changes), so the protocol is identity, not
improvement:

- **Target case**: every default-model surface still resolves to
  `matrix-coder` after the change (the drift test asserts this statically).
- **Golden suite** (`python3 evals/golden.py`, model fixed at
  `matrix-coder` per EVAL_PROTOCOL): before/after runs must score
  IDENTICAL (deterministic scorers; stochastic evals need every sample to
  pass). Any diff = regression → roll back.
- **Host suites**: `tests/test_default_model_drift.py` (new) green;
  existing guardrails/memory-inject/context-sync suites green (unaffected,
  cheap, catches collateral breakage).
- **Live verification (post-recreate window)**: `/api/chat` default =
  matrix-coder; a skill job log shows `Model alias: matrix-coder`; kanban
  sessions run on matrix-coder (startup validation against `/v1/models`
  unchanged); mcp_vision/mysql still call matrix-coder; presenton
  `CUSTOM_MODEL` resolves (no 400 invalid-model).

## Files touched

- `.env` (local — knob line + 4 deletions + override-point comment block)
- `skills/runner/main.py` (DEFAULT_CHAT_MODEL fallback chain)
- `skills/runner/memory/config.py` (extraction_model fallback chain)
- `skills/*/skill.py` ×20 (MODEL_ALIAS fallback chain)
- `compose/compose.mcp.yml` (4 lines: VISION_MODEL ×2, LITELLM_MODEL, kanban MODEL)
- `compose/compose.skill-runner.yml` (1 line)
- `compose/compose.ai-core.yml` (1 line: presenton CUSTOM_MODEL)
- `tests/test_default_model_drift.py` (new — standalone drift guard)
- `scripts/switch-default-model.sh` (new — the switch tool)
- `docs/thor_model_alias_registry.md` (Default-model section)
- `README_SIRI.md` (default-model lines)
- `proposals/README.md` (Current state refresh)

## Rollout

1. Chuck reviews + accepts:
   `cli/proposals.sh accept tier2-harness-default-model-consolidation`
2. Implement host-side (no deploy): code/compose/`.env` changes + new test
   + new script + docs.
3. Verify pre-deploy: drift test green; host suites green;
   `docker compose config` on ai-core/skill-runner/mcp; golden before/after
   (model fixed) identical.
4. Batched deploy window (explicit ask; may be the same window as the
   nemo chonk switch): skill-runner rebuild + recreate; mcp_kanban
   recreate (env change); litellm NOT touched. Live verification per Eval.
5. `cli/proposals.sh mark-applied tier2-harness-default-model-consolidation`
   + archive.
6. THEN the nemo chonk switch (separate proposal, unblocked): Matrix-side
   deploy of the 72 GB model (GPU 0) → `matrix-main` alias entry in
   `litellm/config.proposed.yml` (costs = the "up the prices" step) +
   router fallback → `scripts/litellm-config-apply.sh` →
   `scripts/switch-default-model.sh matrix-main` → widen the memory service
   key scope + per-key allowlists → pi `defaultModel` one-liner → alias
   registry row → batched recreate.

## Follow-ups (deliberately NOT in this proposal)

- **The nemo chonk / `matrix-main` switch itself** — separate proposal;
  this one is the enabling work (Chuck: "put that in place before we do
  anything else").
- **Memory-injection enrollment of the new main** (`MEMORY_INJECT_MODELS`):
  Chuck's call, one `.env` line. Current posture is deliberate (coding
  surfaces stay lean; memory flows via the session-memory skill +
  runner-side /api/chat retrieval) — see the 2026-12-12 model A/B record in
  `docs/memory/IMPLEMENTATION_STATE.md` ("keep matrix-coder", negative
  control: chuck × matrix-coder off-allowlist → 27 prompt tokens, no
  injection).
- **`lib/litellm-keys.sh` work-type default** (documented exception):
  optionally read the knob at mint time; key scoping stays a deliberate act.
- **kanban `buildModelsJson()` hardcoded `contextWindow: 200000`**
  (carried over from the context-sync proposal's follow-ups): a new
  frontier-class model makes honest windows load-bearing — read
  `max_input_tokens` from `/model/info`.
- **`~/.pi/agent/models.json` static list is stale** (still lists
  studio-gemma4-26b): `models-store.json` auto-discovers from the proxy, so
  this is cosmetic — tidy at the switch.
