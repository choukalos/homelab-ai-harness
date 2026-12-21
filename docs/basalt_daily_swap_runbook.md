# Basalt Daily Swap Runbook — NemoChonk 95B MXFP4 → `matrix-main`

Staged: 2026-12-21 (Phase 0 complete on both boxes; everything inert until the window).
Status: **PENDING — manual swap window, driven by chuck, idle window only.**

## What the swap does

- **Matrix :8000**: `qwen38` vLLM 27B (the `matrix-coder` daily) → Basalt v0.10.0
  NemoChonk 95B MXFP4 via the `basalt-daily` user unit (59.2 GiB pack, vision on,
  4 concurrent slots, 256K ctx, int8 KV, MTP spec 4).
- **Thor litellm**: new names `matrix-main` / `matrix-main-fast` →
  `openai/nemochonk-95b-mxfp4` @ `http://matrix:8000/v1` with
  `api_key: os.environ/BASALT_API_KEY`; `matrix-coder` / `matrix-coder-fast` kept
  as **deprecated aliases on the same backend** (transition; removed after the
  reference migration). Costs on all four entries: $3/M input, $15/M output
  (frontier anchor); cached: $0.30/M write, $0.03/M read (10%/1% convention).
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
- `litellm/config.proposed.yml` — thor's work: `matrix-main` entries, deprecated
  aliases, new costs, fallbacks, `HOMELAB_QWEN_VLLM_MODELS` scope env,
  `BASALT_API_KEY` in the litellm service env list, centralized default-model var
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
| 6 | Thor | `scripts/litellm-config-apply.sh` | snapshot → pre-validate → context-sync (needs Basalt up — it is) → atomic swap → force-recreate → ≤150 s health wait → md5 → `/v1/models` + live completion + guardrail 400. **Severs active proxy sessions** (pi sessions on both boxes may drop a turn; the script only returns after the proxy is verified healthy, or prints the exact rollback command). |
| 7 | Thor | flip the centralized default-model env var to `matrix-main` + recreate the container consumers that read it at startup (per thor's consumer list) | harness defaults now `matrix-main` |
| 8 | Matrix | edit `~/.pi/agent/settings.json` → `defaultModel: matrix-main` | pi sessions on Matrix use the new name |
| 9 | both | verify | Matrix: `curl -s localhost:8000/v1/models` → `nemochonk-95b-mxfp4`; `journalctl --user -u basalt-daily` shows `images=on`. Thor: `/v1/models` carries `matrix-main`. End-to-end: one pi turn on Matrix through the proxy (the Matrix session is the canary — if it answers, the whole path works). |

**If a pi session drops after step 6 (expected):** sessions pinned to `matrix-coder` 404 after the apply — the deprecated names 404 by design. In pi: `/model matrix-main` (or start a new session). The apply+switch chain logs to `/tmp/basalt-swap-apply.log` — read it first, then resume from step 7.

## Rollback (apply failure, or soak failure)

Order matters: **Thor config first, Matrix second** (restore the name→URL mapping
before the backend).

1. **Thor**: `scripts/litellm-config-rollback.sh <backup>` — the apply script
   prints the exact command (with the backup path) on any failure.
2. **Matrix**: `scripts/basalt-daily-rollback.sh` — stops `basalt-daily`
   (unit + pkill fallback), `docker start qwen38`, waits ≤300 s for :8000 to
   report `qwen38-27b`, sets `state/current_mode=daily`. Never stops qwen38.
   `--dry-run` available.
3. **Matrix** (undo the boot-persistence flips): `docker update --restart unless-stopped qwen38` and `systemctl --user disable basalt-daily.service` (linger can stay enabled — it's harmless).
4. **Matrix**: re-comment the `# SWAP-WINDOW` `.env` block, restore the old rate lines.
5. (If step 7 ran) **Thor**: flip the default-model var back + recreate affected containers.

## Optional pre-swap dry-run window (de-risk, ~30–60 min, before the swap)

Run the daily config as an experiment (port 8001 copy of
`nemochonk-95b-daily.json`): vision gate (`tools/mistral5_vision_gate.py` + one
image request through the proxy), 4-concurrent 256K stress, and read the
`hit=`/`pcie=` + per-stream t/s telemetry from the engine log. Keep-it rule:
hit ≥ ~90% and t/s ≥ ~200. Then restore the daily (the experiment flow does this).

## Post-soak (2–3 days)

- `model-manager judge score --force` — re-baseline under the new judge (the judge IS the daily)
- Exp 15 verdict → `EXPERIMENTS_RESULTS.md`
- Cleanup (separate window): remove the deprecated `matrix-coder`/`matrix-coder-fast`
  aliases + patch the apply script's expected-models set; migrate remaining
  references to `matrix-main`; fix `metering.py:66`
  `MODEL_BY_FLOW["storyboard"] = "qwen38-27b"` (hardcoded label, goes stale post-swap)
