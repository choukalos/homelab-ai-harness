# CF-524 image guardrail: make it live, with a safe apply/rollback path

- slug: tier1-cf524-image-guardrail-live
- date: 2026-12-05
- status: applied
- tier: 1
- applied: 2026-12-05 16:08 UTC — `scripts/litellm-config-apply.sh` first
  try: baseline healthy → snapshot `litellm/backups/config.yml.2026-12-05T160730Z.bak`
  → pre-validate (YAML 6 models/15 mcp servers, in-container guardrail
  import, mount) → atomic swap → compose force-recreate → healthy in ~28 s
  → md5 host==container (71985aed2bd9d7bc40dc61a91d3c4774) → /v1/models
  complete, matrix-coder text 200, **6-image request rejected 400
  (guardrail live)**. Full log: `litellm/backups/apply-2026-12-05T160730Z.log`
  (timestamped at run start). Rollback (not needed):
  `scripts/litellm-config-rollback.sh litellm/backups/config.yml.2026-12-05T160730Z.bak`
- target user: chuck
- source: chuck request 2026-12-05 (agents calling for >5 images at once →
  session crashes) + the 2026-12-04 attempt (`litellm/config.broken`, rolled
  back after the ModuleNotFoundError startup incident) +
  `proposals/archive/2026-11-19-tier1-cloudflare-524-read-timeout.md`
  (dismissed — CF 120 s origin read timeout not configurable on the
  non-Enterprise plan). Supersedes the missing
  `2026-12-04-tier1-cf524-image-cap-and-deadline` proposal (see Housekeeping).

## What

1. Re-apply the CF-524 guardrail as a live LiteLLM proxy callback
   (`homelab_guardrails.cf_guard`): chat completions with **>5 images** or
   **>15 MB image payload** get an actionable **400 before any model**
   (batch ≤5 or use the mcp_vision tools, which batch at ≤5 and reach the
   proxy on Docker-internal).
2. Canonical timeout key: `request_timeout` → `timeout` on the four chat
   models (same values — 110 s agent-facing, 180 s matrix-copywriter for
   Ollama's ~46 s cold load). `timeout` is the canonical, higher-precedence
   v1.104.0 deployment key (`router._get_timeout`: caller >
   `litellm_params.timeout` > `litellm_params.request_timeout` > router
   settings); `request_timeout` only works as a fallback.
3. Safe-change tooling: good-config backup + proposed config +
   `scripts/litellm-config-apply.sh` / `scripts/litellm-config-rollback.sh`
   (baseline → snapshot → pre-validate → atomic swap → **force recreate** →
   wait → verify → verdict).

## Why (evidence)

- **The crash.** llm.choukalos.com sits behind Cloudflare (non-Enterprise;
  120 s origin read timeout, not configurable — the 2026-11-19 proposal was
  dismissed on exactly this). A chat completion with >5 images: vision
  prefill alone takes >120 s → 524. Worse: the images persist in the
  conversation context, so EVERY later turn re-sends them and 524s too —
  the session is poisoned until restarted ("any command/action" 524s).
- **The guardrail** turns that into a clean 400 whose message tells the
  agent what to do (split into ≤5-image batches, or use mcp_vision /
  downscale ≤640 px).
- **The guardrail exists and is tested but is NOT live.**
  `litellm/homelab_guardrails.py` (17 host unit tests,
  `tests/test_homelab_guardrails.py` — all passing 2026-12-05) was applied
  2026-12-04 and the proxy died at startup with ModuleNotFoundError — the
  .py was not yet mounted (compose volume added the same day; `config.broken`
  kept as the proposed config). Verified 2026-12-05: the running container
  now carries the `/app/homelab_guardrails.py` mount and the module imports
  cleanly in-container (`cf_guard` instance, MAX_IMAGES=5,
  MAX_BYTES=15728640).
- **Invariants hold.** mcp_vision truncates at `VISION_MAX_IMAGES`=5 per
  model call (`mcp/servers/vision/server.py`) and calls the proxy on
  Docker-internal — it can never trip the guardrail. Skills already assume
  ≤5 (video-analyze probe 2026-08-27; media-film's `media_qc_montage`
  one-montage-one-call pattern).
- **Timeout bonus.** The live config's `request_timeout: 110` works only as
  a low-precedence fallback in this build; `timeout: 110` is the canonical
  key — same value, robust to future litellm bumps. Any remaining turn >110 s
  gets a clean proxy error instead of a CF 524 (session survives, agent can
  retry/split).

## Design

- **Model-agnostic request cap** (the existing tested code), NOT a
  tag-scoped cap. The cap is on the REQUEST, not the model:
  - It holds for every vision model in the harness (matrix-coder,
    matrix-coder-fast, studio-inkling-mini, matrix-copywriter, any future
    VLM) — including untagged ones. Tag-scoping would miss exactly the
    dangerous case: `matrix-copywriter` has no `supports_vision` tag, but
    if gemma4:31b accepts images, a 6-image turn to it 524s the session the
    same way.
  - Tag-scoping would also require parsing config.yaml inside the callback
    (fragile: aliases, DB-added models via `store_model_in_db`, fallback
    routing) with no safety benefit.
  - A >5-image request to a non-vision model errors upstream anyway; the 400
    is strictly more actionable.
  - The `supports_vision` tags remain the documentation of which models are
    VLMs; the guardrail is the enforcement layer in front of them.
- **Caps:** 5 images / 15 MB payload — the conservative min of the probed
  per-model caps and mcp_vision's batch size. Env-overridable
  (`HOMELAB_MAX_IMAGES_PER_REQUEST`, `HOMELAB_MAX_IMAGE_PAYLOAD_BYTES`).
- **Invariant:** mcp_vision's `VISION_MAX_IMAGES` must stay ≤
  `HOMELAB_MAX_IMAGES_PER_REQUEST` (its internal calls go through this
  proxy too).

## Matrix work

- **No matrix-side code change needed.** The guardrail + timeout live
  entirely in the thor proxy (litellm-proxy container). vLLM (matrix:8000),
  Ollama (matrix:11434), ComfyUI (matrix:8188) are untouched — requests are
  rejected upstream of them.
- **Verification item (quick, on matrix):** confirm the media-pipeline
  server (matrix:8189) does not make its own LLM chat completions with >5
  images per request. If it calls the LLM via the public CF route or the LAN
  proxy, the new 400/110 s behavior affects it; if it calls vLLM directly
  (matrix:8000), it is unaffected (no CF in the path). Suggested check:
  `grep -rn 'chat/completions\|litellm' /home/chuck/data/comfyui/<pipeline-src>/`
  (verify the exact pipeline source path first — see
  `docs/matrix_media_pipeline_improvements_handoff.md`).
- **Agent/skill side (thor, not matrix):** no skill changes needed — the 400
  message is self-explanatory and the existing skills already batch ≤5.
- **Future (out of scope):** if the cap ever needs raising (e.g., matrix
  prefill gets faster), that is a matrix handoff (vLLM image preprocessing /
  prefill tuning) + raising `HOMELAB_MAX_IMAGES_PER_REQUEST` + the mcp_vision
  invariant.

## Apply / rollback runbook

1. Confirm no long in-flight job depends on the proxy (media jobs, kanban
   workers) — the restart severs active sessions
   (`docs/operations/approval-gates.md`; this proposal + chuck's 2026-12-05
   request are the explicit authorization).
2. `scripts/litellm-config-apply.sh` — baseline health → snapshot live
   config to `litellm/backups/` → pre-validate proposed config (YAML parse +
   in-container guardrail import + mount check) → atomic swap →
   `docker compose -f compose/compose.ai-core.yml up -d --force-recreate
   litellm` → wait ≤150 s → verify (health, /v1/models, text completion 200,
   6-image request 400).
   **Force recreate, not a plain restart** (operator-verified 2026-12-05):
   this build has no config-file watcher, config hot-reloads crash the
   proxy, and with `store_model_in_db: true` the proxy's model state is
   DB-backed — a plain `docker restart` does not re-initialize cleanly
   against the DB. A fresh container (force recreate) is the reliable path.
   The "wait" covers recreate + startup.
3. On FAIL: `scripts/litellm-config-rollback.sh <backup>` — the apply script
   prints the exact command. Restores the backup, force recreates, verifies.
   Apply/rollback logs are tee'd to `litellm/backups/apply-<ts>.log` /
   `rollback-<ts>.log` so the verdict survives even if the session is severed
   by the recreate.
4. After SUCCESS: mark this proposal applied, refresh
   `proposals/README.md` Current-state, commit the config + scripts +
   guardrail module (see Housekeeping).

## Verification (post-apply)

- Built into `scripts/litellm-config-apply.sh`: health, /v1/models carries
  all 6 config models, matrix-coder text completion 200, 6-image request
  rejected 400 with the "homelab guardrail" message.
- Pre-apply (already done 2026-12-05): `python3 tests/test_homelab_guardrails.py`
  (17/17 OK), proposed config YAML-parse, in-container module import.
- After apply: `docker logs litellm-proxy | grep cf524` shows the rejection
  lines as agents hit the cap; a 5-image request passes (boundary — manual
  check, kept out of the script for speed).

## Risk + rollback

- **Low-moderate.** The guardrail only rejects requests that would otherwise
  524 (worse) or error upstream. The 110 s deadline converts remaining CF
  524s into clean proxy errors (session survives). The 180 s
  matrix-copywriter deadline is 524-safe (first byte lands after the ~46 s
  Ollama cold load; generation streams).
- **Rollback:** `scripts/litellm-config-rollback.sh` (backup + force
  recreate + verify) — the 2026-12-04 incident was rolled back the same way
  (manually); the script automates it.
- **Residual:** one restart of a session-carrying service (severs active
  pi/agent sessions) — run at a quiet moment.

## Files touched

- `litellm/config.yml` (live — swapped by the apply script)
- `litellm/config.proposed.yml` (new — the proposed config; supersedes
  `config.broken`)
- `litellm/backups/config.yml.2026-12-05T154629Z.bak` (new — good-config
  backup, md5-verified against the live config at creation)
- `scripts/litellm-config-apply.sh` (new)
- `scripts/litellm-config-rollback.sh` (new)
- `litellm/homelab_guardrails.py` (unchanged — already tested; commit it)
- `litellm/config.broken` (housekeeping: superseded by
  `config.proposed.yml` — retained in git as the 2026-12-04 incident
  record; referenced by the reconstructed archive proposal)

## Housekeeping (gaps found 2026-12-05)

- The 2026-12-04 proposal file
  (`proposals/2026-12-04-tier1-cf524-image-cap-and-deadline.md`) was
  referenced from `config.broken`'s header but missing from the repo (no
  file, no DB row). Per chuck 2026-12-05: **closed as applied/implemented**
  — the 12-04 design (guardrail + 110 s deadline) is what this proposal
  re-applies, expanded with the safe apply/rollback tooling + the `timeout`
  key fix. Done 2026-12-05: archive file reconstructed from the
  `config.broken` header + compose comment (tipcalc precedent, 2026-11-24)
  + DB row inserted (status `applied`, reviewed 2026-12-05) so the
  two-place state agrees.
- Git drift in `litellm/`: `config.yml` is tracked but modified (HEAD is
  pre-2026-11-26 — the studio-inkling-mini swap + 12-04 rollback are
  uncommitted); `config.broken` + `homelab_guardrails.py` are untracked.
  Commit all at apply time (no secrets — keys are `os.environ/` references)
  so the rollback source of record is durable in git, not only in
  `backups/`.
