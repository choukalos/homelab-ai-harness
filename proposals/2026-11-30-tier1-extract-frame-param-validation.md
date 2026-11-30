# Pipeline `/extract_frame`: clean 400 at submit for invalid frame params (not a job-level ValueError)

- slug: tier1-extract-frame-param-validation
- date: 2026-11-30
- status: open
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
- Pipeline server source on matrix (`/extract_frame` submit validation —
  location under `/home/chuck/data/comfyui/`, verify first)
- `mcp/servers/media/README.md` (thor-side, after the change lands — record
  the string-in-`frame` 400 behavior)

---
_Drafted 2026-11-30 (pi, thor) from the M3 smoke run + chuck's
improvement-suggestion request. Review with `cli/proposals.sh`; applying is
a human decision._
