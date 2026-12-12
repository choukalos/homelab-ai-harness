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

## Current state (2026-12-10)

- **open (0):** the 2026-12-06 reflection batch — `memory-fact-truncation-guard`,
  `memory-snapshot-dedupe-key`, `review-doc-write-preflight`,
  `scheduled-job-cooldown-guard` — ALL **applied 2026-12-10** (chuck approved
  all four in the evening session; implemented + tested + deployed same
  evening: memory truncation guard + snapshot event-key dedupe in the
  runner image, review-skill write preflight, scheduler cooldown guard in
  observe-only mode until ~2026-12-17 — see each file's `applied:` note in
  `archive/`). 2026-12-10 housekeeping pass: file↔DB state verified in
  agreement (slug + status, all 40 rows); three archive files aligned to
  their DB rows (tier2-mcp-kanban-mcp-first and tier3-housekeeping: file
  said `implemented`/`accepted`, DB `applied` — files updated;
  tier2-mcp-kanban-phase2-user-spend: slug metadata line added to match
  the DB row).
- **tier1:** **1 open — `tier1-litellm-context-sync` (2026-12-12, draft
  patch staged); previously `tier1-litellm-reasoning-effort-normalize` applied
  2026-12-05 (21:20 UTC, first try): `homelab_guardrails.reasoning_guard`
  is LIVE — rewrites `reasoning_effort` for matrix's vLLM (Qwen4 template):
  matrix-coder medium→high / minimal→low / off→none; matrix-coder-fast
  (thinking-off) any→none. Fixes the 2026-12-05 matrix 400s AND the silent
  router fallback to studio-inkling-mini that served wrong-model answers
  for short prompts (32k-token sessions surfaced the raw 400 when the
  fallback also blew OMLX's ~30k limit). Applied via
  `scripts/litellm-config-apply.sh` (healthy ~26 s; E2E: all effort values
  200 on both model groups, answered BY the requested model; 31 unit
  tests). Rollback:
  `scripts/litellm-config-rollback.sh litellm/backups/config.yml.2026-12-05T212048Z.bak`.
  Follow-up candidates noted in the proposal: studio-inkling-mini
  `model_info` claims 128k but OMLX enforces ~30k (fallback only viable
  for short prompts); matrix-coder-fast has no fallback entry.
  (Prior: `cf524-image-guardrail-live` applied 2026-12-05
  (16:08 UTC, first try): the CF-524 guardrail is LIVE on the litellm-proxy
  — chat completions with >5 images or >15 MB image payload get an actionable
  400 before any model (batch ≤5 or use mcp_vision, which batches at ≤5 on
  Docker-internal); `timeout: 110/180` canonical key. Applied via
  `scripts/litellm-config-apply.sh` (baseline → snapshot → pre-validate →
  atomic swap → **compose force-recreate** — plain restart doesn't re-init
  the DB-backed model state, operator-verified → wait → verify: healthy ~28 s,
  md5 host==container, /v1/models complete, text 200, 6-image request 400).
  Rollback: `scripts/litellm-config-rollback.sh` (backup
  `litellm/backups/config.yml.2026-12-05T160730Z.bak`). 2026-12-05
  housekeeping: the missing 12-04 proposal `cf524-image-cap-and-deadline`
  (referenced from `config.broken`'s header but never committed, no DB row)
  closed as **applied** per chuck — archive file reconstructed + DB row
  inserted (tipcalc precedent, 2026-11-24). Matrix (192.168.4.55) work:
  none required — guardrail + timeout live entirely in the thor proxy; one
  verification item (media-pipeline LLM calls) in the proposal.**
  (Earlier: `extract-frame-param-validation` applied
  2026-12-01: the pipeline `/extract_frame` submit-time validation is live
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
- **tier2:** **0 open — `creative-store-takes-all-kinds` applied 2026-12-04
  (matrix change verified live from thor ~02:07Z): the project store now
  accepts the root `takes.json` + `state.json` for every kind
  (kind-agnostic; per-kind content-prefix rules unchanged — `bogus/x.json`
  for kind `comic` still 400s with the prefix-list error). M1 backfill
  registered: the 104 job IDs (39 units, $0.1188) are now NAS-durable (NAS
  copy md5-verified); contract docs updated (commit `0f285e3`) — see
  `archive/2026-11-30-tier2-creative-store-takes-all-kinds.md`.** (Earlier:
  `film-production-tier-param` applied 2026-12-04
  (commit `12b248d`): media-film F9 production tier — `draft` (ltxv2b,
  ~8–18 s/shot) / `480p` (wan14b 832×480, ~10–12 min/shot) / `720p`
  (wan14b 1280×720, ~55 min/shot, current implicit default) — tier-driven
  P3 I2V, tighter draft QC budgets, P0 `tier` state field + P7
  publish-preflight; skill/docs only (no pipeline change) — see
  `archive/2026-11-30-tier2-film-production-tier-param.md`. Earlier:
  `reflection-kanban-capture` applied 2026-12-04 (implementation already
  committed 2026-12-01: `fc0d964` + `4addd93`): the weekly reflection now
  has a fifth best-effort input (`_collect_kanban`: tasks state/stuck,
  task_events friction logs + qa/deploy/merge, usage spend; heartbeats
  excluded; `kanban:<card_id>` evidence-ref form; caps 20 tasks / 100
  events) — 106/106 skill tests pass — see
  `archive/2026-11-30-tier2-reflection-kanban-capture.md`. Earlier:
  kanban-remote-client-file-intake applied 2026-11-23:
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
