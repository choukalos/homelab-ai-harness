# Proposals — harness change proposals

Durable change proposals for the homelab harness. Created by the weekly
`harness_reflection` run (propose-only) or by humans/pi. Humans drive the
lifecycle; applying is always a human decision.

## Lifecycle

```
open ──> accepted ──> applied
  └────> dismissed   (terminal)
```

Review + transition via the CLI (admin key, talks to skill-runner
`/api/proposals/*`):

```
cli/proposals.sh list [status] [--limit N]
cli/proposals.sh show <slug>
cli/proposals.sh accept <slug>
cli/proposals.sh dismiss <slug>
cli/proposals.sh mark-applied <slug>
```

State lives in two places, keyed by **slug** (canonical):

- **Markdown file** in this directory — the human-readable proposal
  (What / Why / Risk / Files touched).
- **`proposals` table** in the homelab MySQL DB (see
  `skills/runner/proposals.py`) — the durable index the reflection skill
  reads for dedup ("N open before run").

## Layout

- **Top level: active proposals only.** Filename = `YYYY-MM-DD-tierN-<slug>.md`
  where `YYYY-MM-DD` is the creation date and the slug (for files created
  2026-11-19 onward) starts with the tier prefix, e.g.
  `2026-11-19-tier1-cloudflare-524-read-timeout.md` → slug
  `tier1-cloudflare-524-read-timeout`.
- **`archive/`:** closed proposals (applied/dismissed), kept for history.
- Legacy files (pre-2026-11-19) may have a slug that does not match the
  filename (e.g. `2026-11-08-tier3-recent-activity-slow-run-optimization.md`
  has slug `recent-activity-slow-run-optimization`) — the slug in the file
  metadata + DB row is canonical.

## Tiers

| Tier | Meaning |
|---|---|
| **tier1** | Do this week — small, high value (config edits, doc fixes, host-side restarts) |
| **tier2** | Focused session — multi-file, cross-host, or new-surface work |
| **tier3** | Backlog — real but slower-burn |

Tier is a priority bucket, not a reflection-pipeline tier (the
"Tier 1 propose-only / Tier 2 human applies" language in older footers
refers to the reflection pipeline's own roles).

## Current state (2026-12-01)

- **tier1:** **1 open — `media-qc-image-cap` (2026-12-01, high_noon_duel
  524 investigation): hard QC rule — ≤4 images per LLM turn, one shot at a
  time, never storyboard page + keyframes in the same turn (media-film skill
  + vision tool docs + memory wording); verified 2026-12-01 that the
  matrix-coder origin hard-hangs on ≥6 images per request (no first byte →
  CF 524 at 120 s; 5 full-size 2 MB PNGs complete in 3.7 s) — companion to
  tier2 `matrix-structural-image-cap`.** (Earlier: `extract-frame-param-validation`
  applied 2026-12-01: the pipeline `/extract_frame` submit-time validation is live
  on matrix (branch `extract-frame-submit-validation` 814a80e, image
  rebuilt + container recreated after the GPU queue drained); a string in
  `frame` (e.g. `"last"`) is now a clean 400 at submit with the hint to use
  `positions: ["last"]` instead of a mid-flight `ValueError` — 4-case live
  verification passed (bug case → 400 + hint; `frame=5` /
  `positions=["last"]` / `n=3` → jobs done). Follow-up: branch push +
  merge-to-main gate (the running image was built from the branch) — see
  `docs/matrix_extract_frame_closeout_handoff.md`.** (Earlier: pinned-reference-values +
  reference-json-overwrite-guard applied 2026-11-23: market-research-brief
  reference rebuilds now preserve `pinned`/verified market-size + context
  values across runs, and every `references/<market>.json` write goes through
  a validate-then-atomic-rename guard that refuses profile-block payloads
  (20 new stdlib tests; both live datasets pass the guard). Earlier:
  macstudio-omlx-restart applied 2026-11-21: OMLX
  reloaded on the Mac Studio, `/v1/models` + proxy chat completion verified
  200; capability probes run and `litellm/config.yml` flags updated to match,
  staged pending a litellm-proxy restart)
- **tier2:** **5 open — `reflection-kanban-capture` (2026-11-30, chuck's
  question): the weekly reflection has no kanban input — add a fifth
  best-effort capture (`_collect_kanban`: tasks state/stuck, task_events
  friction logs + qa/deploy/merge, usage spend; heartbeats excluded) + a
  `kanban:<card_id>` evidence-ref form; `ai_kanban` DB verified reachable
  from the skill-runner container (same MySQL host, SELECT-only). **and
  `film-production-tier-param` (2026-11-30, M3 smoke
  run + chuck's speed question): a workflow-level production tier for
  media-film F3 — `draft` (ltxv2b, ~8–18 s/shot) / `480p` (wan14b 832×480,
  ~10–12 min/shot) / `720p` (wan14b 1280×720, ~55 min/shot, current implicit
  default); the M3 13-hero pass took ~12 h serial at 720p for a 30–60 s
  piece; `/shots` already takes per-shot model/dims/frames so this is
  skill/orchestrator-level (no pipeline change) — smoke runs could run the
  whole production at draft tier in minutes. **and `creative-store-takes-all-kinds` (2026-11-30, M1
  smoke-run closeout): the project store auto-creates a root `takes.json`
  for every kind but the per-kind asset validation rejects writing it for
  `comic` (400: must be under characters/art-direction/panels/pages/
  exports); film allows it. Allow the two durable-record paths (`takes.json`
  + `state.json`) for all kinds — matrix-side change, restart when the GPU
  queue is idle. Without it the new comic-book takes convention (commit
  `dba886f`) is unenforceable for comics; M1's 104 job IDs were backfilled
  repo-durable instead (`docs/creative-studio/m1-smoke-run-takes-backfill.
  json`). **and `matrix-structural-image-cap` (2026-12-01, high_noon_duel
  524 investigation): fix the matrix-coder origin hang (verified 2026-12-01:
  ≥6 images per request never emits a first byte → CF 524 at 120 s; count-based,
  payload size irrelevant) + structural fast-fail guard at the proxy so the
  image cap stops depending on a client-side memory note — companion to
  tier1 `media-qc-image-cap`. **and `remote-proposals-crud` (2026-12-01,
  chuck): the proposals lifecycle (all CRUD) works remotely with the family
  LiteLLM key — caddy route on siri.choukalos.com + per-key role model
  (lifecycle key = chuck: accept/dismiss/mark-applied; any other family
  key: propose-only, read + create, 403 on transitions) so remote pi
  sessions can index proposals without a LAN hop; motivated by the
  2026-12-01 image-cap proposals that could be pushed to GitHub but not
  indexed in the DB from the Mac.** (Earlier: kanban-remote-client-file-intake
  applied 2026-11-23:
  durable per-project file store `/home/chuck/data/ai-kanban-files` → `/files`
  + `stage_file`/`stage_ref` intake (MCP + REST) + spec-path reachability
  preflight at `move_to_backlog`/`start_task`, so remote clients can author
  specs with client-local file paths; deployed + verified E2E 2026-11-23 —
  see `archive/2026-11-23-tier2-kanban-remote-client-file-intake.md`;
  2026-11-23: kanban-start-task-mysql-returning applied (the `transition()`
  MySQL `.returning()` crash — driver-conditional affectedRows fix +
  driver-realism test, commit 58ba806; deployed with the mcp_kanban rebuild
  2026-11-23 21:43 UTC; live transitions verified in the PWV2 session) and
  tipcalc-ship-docs applied (TipCalc user-facing docs shipped on tipcalc
  task/9; the tipcalc E2E test project was torn down 2026-11-24 — compose
  stack removed, test.choukalos.com reserved for future public-facing tests;
  its proposal file was never committed and was reconstructed from the DB row
  2026-11-24 — see `archive/2026-11-23-tier2-tipcalc-ship-docs.md`))
- **tier3:** (none open — housekeeping complete 2026-11-28: H1 image pins +
  H2 approval gate applied 2026-11-20; H3 `/model/info` restriction
  **dismissed 2026-11-28 by chuck** — not easily supported in v1.104.0 (no
  native per-endpoint key roles; the `custom_auth` route rejected: a broken
  script locks out every key, low-risk benefit not worth it; residual
  accepted: `/model/info` stays key-gated-but-reachable-with-any-key); H4
  Dylan scoping deferred by design → see
  `archive/2026-11-19-tier3-housekeeping.md`)
- **archive:** 7 closed 2026-11-08 proposals (window guard, publish-file
  dedup, checkpoint, etc. — the reflection pipeline's first batch) +
  2026-11-19: litellm-model-config-pass, litellm-health-visibility,
  media-film-tool-names, media-film-production-lessons (all applied) +
  cloudflare-524-read-timeout (dismissed — no CF Enterprise plan) +
  pi-subagents-timeout-handling (dismissed) +
  2026-11-20: recent-activity-slow-run-optimization, memory-dedupe-supersede
  (both applied) + 2026-11-21: macstudio-omlx-restart (applied),
  mcp-sessions-remote-ingest (applied — Phase 1),
  matrix-media-pipeline-improvements (applied — M1–M5 landed on matrix,
  thor client layer `7f2d0d3`), media-queue-mcp-tools (applied —
  `media_kill_job` + `media_queue_status` live), and the mcp-kanban series —
  tier2-mcp-kanban (original), tier2-mcp-kanban-mcp-first,
  tier2-mcp-kanban-phase2-user-spend, tier2-mcp-kanban-improvements
  (all applied + verified live; durable content in the kanban README + ops
  docs) + 2026-11-23: pinned-reference-values,
  reference-json-overwrite-guard (both applied — `skills/market_research_brief/
  reference.py`; verified: 20 stdlib tests pass, both live reference datasets
  pass the write guard, skill.py render path exercised end-to-end) +
  2026-11-23: kanban-remote-client-file-intake (applied — durable file store
  + intake + preflight live on mcp_kanban; E2E round-trip + GC verified) +
  2026-11-28: tier3-housekeeping (terminal — H1+H2 applied, H3 dismissed,
  H4 deferred by design)
  + 2026-11-24 housekeeping: kanban-start-task-mysql-returning (applied —
  the MySQL transition() fix; file moved from repo root + DB row added) and
  tier2-tipcalc-ship-docs (applied — reconstructed from the DB row; the
  original file was never committed)
