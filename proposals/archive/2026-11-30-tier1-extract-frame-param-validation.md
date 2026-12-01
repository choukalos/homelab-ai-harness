# Pipeline `/extract_frame`: clean 400 at submit for invalid frame params (not a job-level ValueError)

- slug: tier1-extract-frame-param-validation
- date: 2026-11-30
- status: applied
- tier: 1
- target user: chuck
- source: M3 smoke-run observation (task #27, 2026-11-30) — chain-frame
  failures in `hero_orchestrator.log` + the user's improvement-suggestion
  request (2026-11-30 session)

## ⚠️ Work host: MATRIX (192.168.4.55), not thor
The pipeline server (API `:8189`) source lives on matrix (under
`/home/chuck/data/comfyui/` — verify exact path first); it is not in this
repo. `mcp_media` on thor is a thin proxy to matrix:8189.

## What
- **Validate `/extract_frame` params at submit time.** The contract is
  "exactly one of `frame` (int index) / `time` (seconds) / `positions`
  (list of `first`|`middle`|`last`) / `n` (int) — anything else → clean 400
  at submit" (documented in `mcp/servers/media/README.md` + the
  `media_extract_frame` MCP tool). Today a **string** in `frame`
  (e.g. `"last"`) sails past submit and the job dies mid-flight with a raw
  `ValueError: invalid literal for int() with base 10: 'last'` — visible
  only by polling job status.
- Fix: type-check at submit — `frame`/`n` must parse as int, `time` as
  number, `positions` as a list of the three valid names; otherwise 400
  with a hint: "`frame` must be an int frame index — use
  `positions: [\"last\"]` for named frames."
- Companion (thor-side, one line): the M3 task-local orchestrator
  (`/home/chuck/workspace/task-27/.../hero_orchestrator.py`) sent
  `{"frame": "last"}` — if the crash-proof I2V orchestrator pattern gets
  codified as a reusable asset for future film tasks, its chain-frame step
  must call `positions: ["last"]`.

## Why (evidence)
- Task #27 (M3 STATIC SAINTS video, 2026-11-30 ~12:35Z): the orchestrator's
  sh07 chain-frame step (last frame of sh06 → sh07 start keyframe) submitted
  3 `/extract_frame` jobs with `frame: "last"`; all 3 failed with
  `ValueError: invalid literal for int() with base 10: 'last'`
  (`hero_orchestrator.log`, jobs 81850bcfc4eb / 118ebc628088 / 350eff715229).
  The worker had to work around it manually (the shot itself is done +
  QC'd — no production loss).
- A clean 400 at submit would have surfaced the param bug in seconds (one
  failed submit, obvious error text) instead of 3 failed jobs + a manual
  workaround — and the named-frame path (`positions`) already exists, so the
  fix is validation, not a new capability.

## Risk + rollback
Low — input validation only; the happy path (int `frame`, `time`,
`positions`, `n`) is untouched. Test with `qa_*` scratch jobs:
`frame="last"` → 400; `frame=5` → job; `positions=["last"]` → job;
`n=3` → job. Rollback = revert the endpoint.
**Timing: restart the pipeline only when the GPU queue is idle** — M3
(task #27) was in production at drafting; a mid-run restart kills in-flight
I2V jobs.

## Files touched
- **`/home/chuck/homelab/media-pipeline/server.py` on matrix** (NOT under
  `/home/chuck/data/comfyui/` as this draft assumed — the pipeline server
  source lives in the homelab repo on matrix; the deploy path is the
  `media-pipeline` Docker image, `model-manager rebuild media-pipeline`).
  Adds `validate_extract_frame_payload()` called from the `POST
  /extract_frame` handler before job creation: exactly one of
  frame/time/positions/n; `frame`/`n` int or base-10-int string (bool
  rejected); `time` JSON number only; `positions` a list of exactly
  `first`/`middle`/`last`; violations → HTTP 400 JSON detail; bad `frame`
  returns exactly `frame must be an int frame index - use positions:
  ["last"] for named frames`. Happy path untouched.
- `media-pipeline/test_extract_frame_validation.py` on matrix (branch unit
  tests; the host has no fastapi to run them, so the validator was validated
  standalone against 17 cases instead).
- `mcp/servers/media/README.md` (thor-side — the string-in-`frame` 400
  behavior, updated from "staged, not yet deployed" to deployed 2026-12-01).

## Applied + verified (2026-12-01)

- **Deployed 2026-12-01 ~02:41Z on matrix** by the matrix agent job (thor
  launcher `scripts/matrix-agent-launch.sh`, log
  `/tmp/matrix-deploy-20261201b.log` on thor, exit 0). Branch
  `extract-frame-submit-validation` (814a80e — matches this spec exactly;
  the looser `stage/extract-frame-400-validation` d2bbeb7 variant was NOT
  used) → image rebuilt → container recreated after the GPU queue drained
  (gate check PASS at 02:40:57Z: `gpu_locked=false`, no running/queued).
- **Verified live (4-case, source `media_jobs/9dfe734ec1c4/seg_001.mp4`):**
  `frame: "last"` → **400** with the exact hint (the bug case); `frame: 5`
  → job `04f3a0d0f9ba` done (`frame_00005.png`); `positions: ["last"]` →
  job `0fea46dda56a` done (last frame, clamped 100 ms pre-end); `n: 3` →
  job `4fb0b90f5c50` done (3 PNGs at 0.000/3.042/5.983 s). Live container
  `/app/server.py` md5 matches the new image; `/health` ok.
- **Matrix-side git closeout (done 2026-12-01):** branch pushed to the
  workstation origin and merged to workstation `main` as `5f0a89f`
  (`--no-ff`, verified from thor via `git ls-remote` on
  `choukalos/homelab-ai-workstation`). Note: matrix's repo is
  `homelab-ai-workstation` — a DIFFERENT GitHub repo from thor's
  `homelab-ai-harness` (the thor-side doc closeout commits c271cdf / 06bdbaf
  / 36df0de live there and were never expected on the workstation's main —
  the "missing thor doc commits" report was that cross-repo confusion, not a
  missing push). See `docs/matrix_extract_frame_closeout_handoff.md`.

---
_Drafted 2026-11-30 (pi, thor) from the M3 smoke run + chuck's
improvement-suggestion request. Applied 2026-12-01 (deploy approved by
chuck; verified per the note above)._
