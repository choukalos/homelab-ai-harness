# Basalt Daily Swap Runbook — NemoChonk 95B MXFP4 → `matrix-main`

Staged: 2026-12-21 (Phase 0 complete on both boxes).
Status: **LITELLM CUTOVER APPLIED + VERIFIED 2026-12-24; full proposal closeout pending.**

> **Completion overlay:** the default-switch commit `2ba2e9d` and legacy-blocking
> commit `81c4250` are applied. On both proxy endpoints, `matrix-main` and
> `matrix-main-fast` chat returned 200; `matrix-coder` and `matrix-coder-fast`
> returned 403; Basalt serves `nemochonk-95b-mxfp4`. The staged/pending wording
> below is historical. Consumer recreates, key-scope migration, and a fresh
> creative-v2 baseline were not re-verified in this review, and the proposal
> lifecycle remains open pending the admin-key CLI transitions.

## What the swap does

- **Matrix :8000**: `qwen38` vLLM 27B (the `matrix-coder` daily) → Basalt v0.10.0
  NemoChonk 95B MXFP4 via the `basalt-daily` user unit (59.2 GiB pack, vision on,
  4 concurrent slots, 256K ctx, int8 KV, MTP spec 4).
- **Thor litellm**: new names `matrix-main` / `matrix-main-fast` →
  `openai/nemochonk-95b-mxfp4` @ `http://matrix:8000/v1` with
  the Basalt API key from the `BASALT_API_KEY` environment variable; in the
  live Thor config retains `matrix-coder` / `matrix-coder-fast` with
  `model_info.blocked: true` (hidden from `/v1/models`, direct calls 403).
  They are not active rollback aliases until an unblocked config is restored
  and qwen38 is re-homed/serving. Costs on matrix-main/-fast: $3/M input,
  $15/M output; cached: $0.30/M write, $0.03/M read (10%/1% convention).
- **Vision**: on (`vision: dynamic`; the 3.11 GiB tower is in the pack — verified).
- **Boot persistence**: `basalt-daily` user unit + linger replaces qwen38's
  `unless-stopped` as the boot path; qwen38 becomes a manual rollback target.

## Staged state (Phase 0, verified with evidence)

**Matrix (192.168.4.55)**
- `basalt/configs/nemochonk-95b-daily.json` — `basalt config check` → ok:true
- `basalt/start-basalt.sh` — passes `--api-key` from `BASALT_API_KEY` env (never argv)
- `~/.config/systemd/user/basalt-daily.service` — installed, **disabled**, `systemd-analyze verify` clean
- `models/profiles/matrix-main.yaml` + model-manager mode `main` (synced into `preflight.sh` + `matrix_health.sh`); `preflight main` → PASS=24 WARN=1 (pre-existing) FAIL=0
- `scripts/basalt-daily-rollback.sh` — tested (no-op path, exit 0)
- `.env` — `BASALT_API_KEY` (prefix `601cae76`) + commented `# SWAP-WINDOW` media block
- pi `models.json` — `matrix-main` (+ `-fast`) entries (costs 3/15 per M, cache 0.03/0.30, ctx 229376, text+image)
- `state/current_mode` — `daily` (was stale `experiment`)

**Thor (192.168.4.54)**
- `litellm/config.proposed.yml` — thor's work: `matrix-main` entries, blocked
  legacy aliases retained for rollback material, new costs, fallbacks,
  `HOMELAB_QWEN_VLLM_MODELS` scope env, `BASALT_API_KEY` in the litellm service
  env list, centralized default-model var. The proposed config is committed
  on the task branch but is not live; do not apply it as part of a read-only
  audit.
- `.env` — `BASALT_API_KEY` (value carried from Matrix by chuck — **never via chat/git**)

## Window (idle: no kanban agent jobs, no media jobs, between cron slots)

Preflights:
- Thor: `docker ps` → `litellm-proxy` healthy; no long in-flight jobs
- Matrix: `bash scripts/preflight.sh main` → expect PASS (1 pre-existing WARN)

| # | Box | Command | Expected |
|---|-----|---------|----------|
| 1 | Matrix | `loginctl enable-linger chuck` | user manager starts at boot (unit survives reboots) |
| 2 | Matrix | `systemctl --user enable basalt-daily.service` | symlink in `default.target.wants` |
| 3 | Matrix | `docker update --restart no qwen38` | 27B no longer auto-starts at boot |
| 4 | Matrix | `model-manager mode switch --yes main` | `docker stop qwen38` (container kept) → port guard → `systemctl --user start basalt-daily` → polls :8000 for `nemochonk-95b-mxfp4` (≤300 s) → `state/current_mode=main`. The engine itself refuses to start if :8000 is still held. |
| 5 | Matrix | uncomment the `# SWAP-WINDOW` block in `.env` **and** comment out the old active `MEDIA_MATRIX_CODER_IN_USD/OUT_USD` lines | media metering at the frontier rates ($3/$15); transcribe calls the new model name. Note: the media pipeline container needs a recreate to pick up the env — batched post-swap |
| 6 | Thor | `APPLY_PROBE_MODEL=matrix-main scripts/litellm-config-apply.sh` | snapshot → pre-validate (including blocked fallback edges) → context-sync (needs Basalt up) → atomic swap → force-recreate → ≤150 s health wait → md5 → exact active `/v1/models` set + blocked-alias 403 checks + live completion + guardrail 400. **Severs active proxy sessions**; on failure use the printed rollback command. |
| 7 | Thor | `scripts/switch-default-model.sh matrix-main`, then recreate the container consumers that read it at startup (per thor's consumer list) | harness defaults now `matrix-main`; drift test and live completion must pass |
| 8 | Matrix | edit `~/.pi/agent/settings.json` → `defaultModel: matrix-main` | pi sessions on Matrix use the new name |
| 9 | both | verify | Matrix: `curl -s localhost:8000/v1/models` → `nemochonk-95b-mxfp4`; `journalctl --user -u basalt-daily` shows `images=on`. Thor: `/v1/models` carries `matrix-main`. End-to-end: one pi turn on Matrix through the proxy (the Matrix session is the canary — if it answers, the whole path works). |

**If a pi session drops after step 6 (expected):** sessions pinned to `matrix-coder` fail after the apply — 403 when the proposed blocked config is live, or an upstream 404 while the committed deprecated alias still points at Basalt. In pi: `/model matrix-main` (or start a new session). The apply+switch chain logs to `/tmp/basalt-swap-apply.log` — read it first, then resume from step 7.

## Rollback (apply failure, or soak failure)

**Normal proxy rollback:** use the exact backup printed by the apply script:

```bash
scripts/litellm-config-rollback.sh <backup-file>
```

The script restores the YAML atomically, force-recreates LiteLLM, derives the
expected model set from that backup, and verifies health, MD5, blocked aliases,
and DB-backed reconciliation. If the restored backup contains matrix-main and
Basalt is up, optionally add `ROLLBACK_VERIFY_COMPLETION=1
ROLLBACK_PROBE_MODEL=matrix-main`. If the script prints a default-model
recommendation, run `scripts/switch-default-model.sh <alias>` and complete the
consumer recreate/key-scope steps. Do not switch to matrix-coder merely because
it appears in an old backup: if that alias is blocked, restore an unblocked
config first.

**Full legacy revert (matrix-coder / qwen38):** inspect and choose an older
pre-matrix-main backup explicitly; the latest apply backup may still contain
matrix-main. Then:

1. **Thor**: `scripts/litellm-config-rollback.sh <chosen-unblocked-backup>`.
2. **Matrix** (script is on Matrix, not in this repo):
   `scripts/basalt-daily-rollback.sh`; then
   `docker update --restart unless-stopped qwen38` and
   `systemctl --user disable basalt-daily.service`. Re-comment the
   `# SWAP-WINDOW` media block and restore the old rate lines. Wait for
   `qwen38-27b` on `:8000/v1/models`.
3. **Thor**: after both are live, run
   `scripts/switch-default-model.sh matrix-coder`; then restore the legacy
   local pins/scopes with a backup and an idempotent upsert (the switch script
   has already set the knob and manifests):
   ```bash
   backup=".env.bak-full-revert-$(date -u +%Y%m%dT%H%M%SZ)"
   cp -p .env "$backup"
   printf 'backup: %s\n' "$backup"
   sed -i \
     -e 's/^HARNESS_DEFAULT_MODEL=.*/HARNESS_DEFAULT_MODEL=matrix-coder/' \
     -e 's/^GOLDEN_EVAL_MODEL=.*/GOLDEN_EVAL_MODEL=matrix-coder/' \
     -e 's/^HOMELAB_QWEN_VLLM_MODELS=.*/HOMELAB_QWEN_VLLM_MODELS=matrix-coder,matrix-coder-fast/' \
     -e 's/^HOMELAB_QWEN_THINKING_OFF_MODELS=.*/HOMELAB_QWEN_THINKING_OFF_MODELS=matrix-coder-fast/' \
     .env
   for assignment in \
     'HARNESS_DEFAULT_MODEL=matrix-coder' \
     'GOLDEN_EVAL_MODEL=matrix-coder' \
     'HOMELAB_QWEN_VLLM_MODELS=matrix-coder,matrix-coder-fast' \
     'HOMELAB_QWEN_THINKING_OFF_MODELS=matrix-coder-fast'; do
     grep -q "^${assignment%%=*}=" .env || printf '%s\n' "$assignment" >> .env
   done
   python3 tests/test_default_model_drift.py
   ```
   Set pi `~/.pi/agent/settings.json` `defaultModel` to `matrix-coder`.
4. **Restore the legacy creative/story routing and v1 baseline.** Inspect the
   diff first. For this staged cutover, the recorded pre-cutover commit is
   `60cb6acddca3064fe7d8c337110341f312639217`; verify it with `git log` and
   substitute another inspected pre-cutover SHA if your checkout differs:
   ```bash
   PRE_CUTOVER_SHA=60cb6acddca3064fe7d8c337110341f312639217
   git diff -- agents-skills/creative-regression agents-skills/story-studio \
     agents-skills/story-doctor agents-skills/creative-studio \
     agents-skills/media-film
   git restore --source="$PRE_CUTOVER_SHA" --worktree -- \
     agents-skills/creative-regression/SKILL.md \
     agents-skills/creative-regression/references/challenges.json \
     agents-skills/creative-regression/tools/run.py \
     agents-skills/story-studio/SKILL.md \
     agents-skills/story-studio/references/model-routing.md \
     agents-skills/story-studio/tools/llm_call.py \
     agents-skills/story-doctor/SKILL.md \
     agents-skills/creative-studio/SKILL.md \
     agents-skills/media-film/SKILL.md
   ```
   This restores the v1 critic aliases and token floors; do not use it as a
   blanket revert of unrelated edits. Update key scopes and recreate all
   affected consumers in the explicit idle window. See
   `docs/thor_model_alias_registry.md` for the full checklist and verification
   commands.

## Optional pre-swap dry-run window (de-risk, ~30–60 min, before the swap)

Run the daily config as an experiment (port 8001 copy of
`nemochonk-95b-daily.json`): vision gate (`tools/mistral5_vision_gate.py` + one
image request through the proxy), 4-concurrent 256K stress, and read the
`hit=`/`pcie=` + per-stream t/s telemetry from the engine log. Keep-it rule:
hit ≥ ~90% and t/s ≥ ~200. Then restore the daily (the experiment flow does this).

## Post-soak (2–3 days)

- `model-manager judge score --force` — re-baseline under the new judge (the judge IS the daily)
- Exp 15 verdict → `EXPERIMENTS_RESULTS.md`
- Cleanup (separate window, after the rollback window closes): remove the
  blocked `matrix-coder`/`matrix-coder-fast` entries only when no legacy
  rollback is needed; the apply/rollback scripts derive model sets from YAML,
  so no expected-models patch is required. The creative-regression v2 set is
  staged on matrix-main and needs a fresh live baseline. Fix
  `metering.py:66` `MODEL_BY_FLOW["storyboard"] = "qwen38-27b"` (hardcoded
  label, goes stale post-swap).
