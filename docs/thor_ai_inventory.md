# Thor AI Capability Inventory

> Phase 1 — Classify current capabilities and decide what becomes MCP, a skill, a regular app, or remains as-is.
> Date: 2026-07-03 (design baseline)
> Status: Historical planning doc. The table below reflects the July inventory;
> read the **Current-state delta** first.
>
> **2026-12-21 cutover overlay:** target active aliases are `matrix-main`,
> `matrix-main-fast`, `matrix-copywriter`, `studio-inkling-mini`, `embeddings`,
> and `homelab-embedding-v1`; the default is `matrix-main`. The proposed
> config on the task branch (committed but not applied) blocks
> `matrix-coder`/`matrix-coder-fast`; the live config still lists them as
> deprecated/unblocked. See
> `docs/thor_model_alias_registry.md` for the two rollback procedures. The
> dated entries below are historical and are not a live alias inventory.

## Current-state delta (2026-08-29)

- **Family KB v2 (2026-08-29):** `mcp_knowledge` rebuilt — Qdrant `kb_*`
  collections (one per domain, 768-dim nomic, created on the fly; the
  `kb_` prefix code-gate is the security boundary), LLM-driven ingest
  (`kb_ingest_file` / `kb_add_fact`), vision fallback via matrix-coder.
  Legacy `family_kb` (384-dim) snapshotted + dropped; family-wiki
  (MkDocs) container removed; `family_kb_ingest` skill retired.
  Backups: `scripts/backup-kb.sh` → `/home/chuck/data/backups/kb/`.
- **Images pinned:** `litellm-proxy` `ghcr.io/berriai/litellm:v1.104.0`
  (was `main-latest`; v1.92.0 until 2026-11-19), `qdrant`
  `qdrant/qdrant:v1.19.2` (was `latest`; v1.18.1 until 2026-11-15) — memory
  project Phase 9 + tier1-litellm-model-config-pass, verified live.
  **2026-11-20 (tier3-housekeeping H1):** the three remaining `:latest`
  images pinned to their running digests — `searxng/searxng@sha256:c642712f…`,
  `unclecode/crawl4ai@sha256:9021b3cb…`,
  `ghcr.io/presenton/presenton@sha256:ddf0d1f2…` (all ai-core images now
  pinned; config-only change, no containers restarted).
- **Qdrant auth enabled:** `JWT_RBAC=true`. Three scoped credentials:
  `QDRANT_ADMIN_API_KEY` (OPS-only — backups/ops scripts),
  `QDRANT_READ_ONLY_API_KEY` (mcp_knowledge), scoped JWT (skill-runner memory,
  `mem0_memories` rw, no expiry). Collections (2026-08-29): `mem0_memories`
  (768-dim, Cosine — long-term memory), `mem0migrations` (empty), and the
  family-KB `kb_*` collections (`kb_family`, `kb_gaming`, `kb_guitar`,
  `kb_house`, `kb_media_test`, `kb_travel`, `kb_vehicles` — 614 points;
  `mcp_knowledge` uses a global-`m` JWT, boundary enforced by the `kb_`
  prefix code-gate). Legacy `family_kb` (384-dim) dropped 2026-08-29.
  Port 0.0.0.0:6333 unchanged (decision §0.5).
- **Skill Runner** is the production normalized AI gateway (`THOR_IP:8091`):
  `POST /api/chat` intent dispatch, 15 launchable skills (+2 TODO placeholders), cron scheduler
  (definitions git-tracked in `homelab/scheduler/schedules.json`, hot-reloaded;
  run state in untracked `/home/chuck/data/scheduler/state.json` — split 2026-09-04),
  8 MCP dispatch,
  **in-process long-term memory** (Mem0 OSS → Qdrant `mem0_memories`, identity
  map, retrieval/writeback, admin REST + CLI, `/metrics`) — see
  `docs/memory/IMPLEMENTATION_STATE.md` (Phases 0–9 complete 2026-08-28;
  current state 2026-10-21 — retrieval quality, mcp_memory, cold-start flag;
  memory-plan M1–M3 landed 2026-12-12 — record layer, dreamer write
  passes, profile pipeline incl. `memory_get_profile` MCP tool +
  `/api/memory/profile` endpoints; M6 landed 2026-12-12/13 — capture,
  guest unwind, project layer (G6) and the G9 user-scoped tools
  `memory_correct` / `memory_get_project` / `memory_explain`
  (`/api/memory/correct|project|explain`)). Admin endpoints use the `X-Api-Key` header.
- **LiteLLM:** 6 live aliases (2026-11-26) — `matrix-coder` (+
  router-level fallback → `studio-inkling-mini` via `router_settings.fallbacks`,
  2026-11-26 — the per-entry `fallbacks:` idiom bypasses the router and 500s
  on group aliases), `matrix-coder-fast` (thinking OFF),
  `matrix-copywriter` (GPU-1 copywriter, added 2026-11-25),
  `studio-inkling-mini` (OMLX backup; **swapped in 2026-11-26** from
  `studio-gemma4-26b` — Inkling-2-Mini via key-gated OMLX; capability tags
  verified 2026-11-26 — tool calling + JSON schema + vision + native
  reasoning), `embeddings`,
  `homelab-embedding-v1` (memory path). 2026-11-19 model-config pass:
  capability tags, fast alias, fallback, `hf-sd3` removed. **CF-524
  guardrail live 2026-12-05** (`homelab_guardrails.cf_guard` proxy callback in
  `litellm/config.yml`): chat completions with >5 images or >15 MB image
  payload get an actionable 400 before any model — a >5-image turn 524s on
  Cloudflare's 120 s origin read timeout (llm.choukalos.com) and poisons the
  session (images persist in context); per-deployment `timeout: 110/180`
  deadlines. Config changes via `scripts/litellm-config-apply.sh` /
  `scripts/litellm-config-rollback.sh` (snapshot → pre-validate → atomic swap
  → compose **force-recreate** — plain restart doesn't re-init the DB-backed
  model state → verify; severs active sessions — approval-gates.md). 11 MCP servers / **71 tools** registered (was 4 servers / 11 in July; 34 → 44 with the media-pipeline tools, 44 → 40 when the legacy media tools were removed, 40 → 41 with `mcp_mysql.schema_overview`, 41 → 46 with `mcp_vision` — all on 2026-08-28; 46 → 56 with `mcp_knowledge` v2 + `mcp_skills` on 2026-08-29; 56 → 64 with the 8 media post-gen edit/file-movement tools on 2026-09-07; 64 → 71 on 2026-09-20: `mcp_memory` added (2 tools) + `mcp_knowledge` digest tools (5) — and transport migrated streamable-http → SSE; 71 → 75 on 2026-09-25 (`media_job_result` + 3 voice tools). **Live count as of 2026-10-31: 87 tools (23 on `mcp_media`, including `media_transcribe_song`)** — the history line was not maintained through the Sept–Oct additions; counts are authoritative from LiteLLM `/mcp-rest/tools/list`. **Live count as of 2026-11-20: 89 tools across 12 servers** (`mcp_datahub` 10, `mcp_media` 25, `mcp_memory` 3 — verified per-server 2026-11-20). **Live count as of 2026-11-21: 92 tools across 13 servers** (`mcp_sessions` added 2026-11-21 — `sessions_ingest`, `sessions_list`, `sessions_get`; verified via `/mcp-rest/tools/list`). **Live count as of 2026-11-21 (late): 94 tools across 13 servers** (`mcp_media` 25 → 27 with the M1–M5 client layer — `media_kill_job` + `media_queue_status`; verified via `/mcp-rest/tools/list` + MCP-level E2E through the proxy). **Live count as of 2026-11-21 (kanban): 110 tools across 14 servers** (`mcp_kanban` added 2026-11-21 — 16 tools: `list_projects`, `get_project`, `create_project`, `update_project`, `list_ideas`, `add_idea`, `groom_idea`, `move_to_backlog`, `start_task`, `pause_task`, `resume_task`, `stop_task`, `retry_deploy`, `restart_task`, `task_status`, `project_status`; bare names, no server prefix — LiteLLM v1.104 exposes native tool names; verified via `/mcp-rest/tools/list` + E2E `tools/call` through the proxy with chuck/dylan/unknown keys). **Live count as of 2026-11-28: 141 tools** (`mcp_media` 40 — +13 Films B1–B5 tools 2026-11-28: 8 project-store sync tools + `media_animatic` + `media_extract_frame` + `media_qc_montage` + `media_montage` + `media_lipsync` + `end_keyframe`/`lut`/`grain` params; verified via `/mcp-rest/tools/list` + in-container 40/40 README cross-check). **Live count as of 2026-12-06: 161 tools across 17 servers** (`mcp_office_admin` +7 — calendar live/mail parked, chuck-personal only; `mcp_roadtrip` +10 — Phases 1–4 shipped, family-mcp-full; verified via `/mcp-rest/tools/list`).
  Memory service key scoped to exactly `[matrix-coder, homelab-embedding-v1]`.
- **Observability:** VictoriaMetrics scrapes skill-runner `/metrics`
  (job `skill-runner`, target alias `thor-lan` — `thor`/`host.docker.internal`
  resolve to 127.0.1.1 from inside containers); 12 `memory_*` series live.
  **Matrix remote scrapes (2026-09-09):** vLLM engine metrics (`matrix:8000`,
  operational tokens/latency), media-pipeline work meter (`matrix:8189`,
  per-user `media_*` cost/work series), DCGM (`matrix:9400`, GPU
  power/util/VRAM/temp/XID **per GPU index** — `gpu="0"` RTX PRO 5000 72GB
  (daily LLM) + `gpu="1"` RTX PRO 4000 24GB (media/copywriter), 2-GPU since
  2026-11-14; live again after the DCGM 3.x pin fix). New **"AI Work &
  Spend"** Grafana dashboard (`/d/ai-work-spend`): per-user LLM + media cost,
  total work $, GPU $ & payback (per-GPU panels since 2026-11-21; dedicated
  **"Matrix GPUs (2-GPU)"** dashboard at `/d/matrix-2gpu`). See `METRICS.md`
  ("Media Work Metering (v2)").
- **Backups:** `scripts/backup-memory.sh` (.env copy + `mem0_memories` snapshot,
  restore-tested) + git for config/code. The July "backup NOT DONE" gap is closed.
- **MCP servers (10 live):** search (3), crawl (1), knowledge (11, v2 Qdrant
  `kb_*`), filesystem_readonly (3), filesystem (5), homelab_status (4),
  media (18 — 10 generation + 8 post-gen edit/file movement),
  mysql (11), vision (5 — image/video analysis via matrix-coder; artifacts are
  ephemeral + non-public in `workspace/vision/`), skills (3). See
  `docs/thor_mcp_architecture.md`.
- **Memory write path (2026-11-20, tier3-memory-dedupe-supersede):**
  `harness_reflection` lessons are deduped/superseded at write time — a
  near-duplicate (raw cosine ≥ `MEMORY_DEDUPE_THRESHOLD`, default 0.85)
  refreshes the existing entry in place instead of appending a variant
  (mem0 2.x fused-search scores are NOT raw cosine — the dedupe path runs
  the raw semantic stage directly). One-time cleanup of existing
  duplicates: 28 → 5 lesson entries (23 deleted, 1 updated). See
  `docs/operations/2026-11-20-memory-dedupe-cleanup.md`.
- **recent_activity skill (2026-11-20,
  tier3-recent-activity-slow-run-optimization):** default lookback 7d →
  24h, 300s summary cache (`RECENT_ACTIVITY_CACHE_TTL`, 0 = off), scan
  window + run duration in the job log (runs were 100–176s; near-instant
  on repeat runs).
- **Ops policy (2026-11-20, tier3-housekeeping H2):**
  `docs/operations/approval-gates.md` — no thor host reboots / whole-stack
  shutdowns without explicit owner approval (extends the standing
  no-restart rule; references the job-checkpoint mechanism).

---

## Capability Inventory

| Capability | Current Location | Current Form | Future Form | Risk | Notes |
|---|---|---|---|---|---|
| **LiteLLM** | `compose/compose.ai-core.yml`, `litellm/config.yml` | Standalone proxy on ai-net:4000, 4 model defs, postgres backend, prometheus callback | **As-is (foundation)** — stays as the single model gateway; future: add model aliases, per-key restrictions, MCP tool routes | Low | Production core. Zero-touch. New config drafted separately, never edited in-place. |
| **Open WebUI** | ~~`compose/compose.ai-core.yml`~~ | LAN-only UI on :3000, connects to LiteLLM as OpenAI backend | **✅ REMOVED 2026-11-15** — owner decision (unused; family uses pi/Siri/CLI instead). Container + data removed (data tarball in `/home/chuck/data/backups/open-webui-data-20261115.tar.gz`); also resolves security_todo 9.3-O1 (placeholder `WEBUI_SECRET_KEY` + stale image). | Done | Removed 2026-11-15. |
| **AI Harness** | ~~`compose/compose.ai-harness.yml` + `ai-harness/`~~ | FastAPI uvicorn on LAN :8090, 2 celery workers, beat scheduler, kb-watcher | **✅ Replaced by Skill Runner** — channels call skills via skill runner, not apps directly. Harness code archived. | **Done** | Refactored 2026-07-06. Source archived to `ai-harness-decommissioned/`. |
| **AI Harness — Channels** | `ai-harness-decommissioned/channels/` (openwebui/, siri/) | Channel-specific routers (Siri API, Open WebUI callbacks) | **MCP + Skill Gateway** — each channel gets a thin adapter; shared capabilities go through skill runner | **High** | Siri already has X-API-Key auth in Caddy. Open WebUI uses harness for image gen + actions. |
| **AI Harness — Research** | `ai-harness-decommissioned/research/` (deep_research/, market_research/, web_search/) | Deep research pipeline, market research, web search via Crawl4AI/SearXNG | **MCP servers** — web_search, deep_research, market_research as discrete MCP tools | Medium | Well-structured. Good MCP candidates. Uses Crawl4AI + SearXNG internally. |
| **AI Harness — Knowledge** | `ai-harness-decommissioned/knowledge/family_kb/` + kb-watcher | File watcher → Qdrant embedding pipeline, BAAI/bge-small-en-v1.5 | **MCP server (knowledge-mcp)** — Qdrant-based RAG for family knowledge base | Medium | kb-watcher is a background daemon. RAG queries become an MCP tool. |
| **AI Harness — Creative** | `ai-harness-decommissioned/creative/` (charts/, layout/, presentation/) | Chart generation, layout, presentation modules | **Skills** — self-contained scripts the skill runner executes | Low | Presenton already handles presentations. Charts/layout could be skills or merged into Presenton. |
| **AI Harness — Media** | `ai-harness-decommissioned/media/` (comfy_client.py, workflows/) | ComfyUI client on Matrix:8188, filename utils, media workflows | **Skills** — image generation workflows run by skill runner on Matrix | Medium | Depends on ComfyUI on Matrix. Skill runner needs to orchestrate remote workflow. |
| **AI Harness — Filetools** | `ai-harness-decommissioned/filetools/` (service.py, router.py, schemas.py) | File operations service with REST API | **Skill + MCP** — file read/write/list as a skill or MCP tool | Low | Straightforward refactor. |
| **AI Harness — Infra** | `ai-harness-decommissioned/infra/` (core/, scheduler/, tasks/, workflows/) | Celery core, redbeat scheduler, task definitions, workflow orchestration | **As-is (infra)** — task queue/scheduler stays; skill runner may eventually replace Celery for simple tasks | Low | Not touched. Celery handles async/background work. |
| **Qdrant** | `compose/compose.ai-core.yml` | Vector DB on ai-net:6333, storage at /data/qdrant | **As-is** — RAG backend. Query access through knowledge MCP or skill | Low | Production. No config changes. |
| **Redis (ai-redis)** | `compose/compose.ai-core.yml` | Celery broker/cache on ai-net:6379 | **As-is** — Celery message broker for harness workers | Low | Production. Not touched. |
| **SearXNG** | `compose/compose.ai-core.yml` | Private search on ai-net:8088, valkey cache | **MCP server (search-mcp)** — expose as `web_search` MCP tool | Low | Already running well. MCP just wraps the API. |
| **SearXNG Valkey** | `compose/compose.ai-core.yml` | SearXNG cache (valkey:9) | **As-is** — cache backend for SearXNG | Low | Not touched. |
| **Crawl4AI** | `compose/compose.ai-core.yml` | Web crawler on ai-net:11235 | **MCP server** — `web_crawl` tool for deep research | Low | Already running. MCP wraps the API. |
| **MkDocs Family Wiki** | `compose/compose.ai-core.yml` | LAN-only wiki on :8011, docs at /data/ai-kb/repo | **As-is** — human-readable reference; also indexed into Qdrant by kb-watcher | Low | Not an AI capability per se. Stays as documentation source. |
| **Presenton** | `compose/compose.ai-core.yml` | LAN-only presentation tool on :5000, LiteLLM as LLM backend, SearXNG for search, auth-enabled | **As-is** — standalone presentation app; could be exposed to channels via skill later | Low | Already well-integrated with LiteLLM. Low priority to change. |
| **n8n** | `compose/compose.n8n.yml` (NOT RUNNING) | Workflow automation platform | **As-is (future)** — re-enable when needed for scheduled/automated workflows | Low | Compose file exists but project not running. Keep for future automation needs. |
| **Caddy** | `compose/compose.core.yml`, `caddy/Caddyfile` | Reverse proxy on ports 80/443, routes all public services, on 3 networks | **As-is (foundation)** — routing layer for all public access | Low | Production core. New routes drafted separately, never edited in-place. |
| **Cloudflare Tunnel** | `compose/compose.edge.yml` | `cloudflared` with tunnel token, routes HTTPS → Caddy | **As-is (foundation)** — zero-trust internet ingress | Low | Production core. Tunnel routes managed in Cloudflare dashboard. |
| **Victoria Metrics** | `compose/compose.monitoring.yml` | Metrics backend on :9090; scrapes LiteLLM, node/cadvisor, skill-runner, + Matrix remotes (vLLM :8000, media-pipeline :8189, DCGM :9400) | **As-is** — observability backend; scrape config extended 2026-09-09 for AI-work metering | Low | `prometheus/prometheus.yml` (hot-reloads in 30 s). |
| **Grafana** | `compose/compose.monitoring.yml` | Dashboards on :3001, file-provisioned from `grafana/dashboards/`; incl. **AI Work & Spend** (per-user LLM + media cost, GPU $ & payback) | **As-is** — observability UI; new dashboards added, not edited | Low | Provisioned config stays. Generator: `grafana/dashboards/gen_ai_work_spend.py`. |
| **Invest Hub** | `compose/compose.invest-hub.yml` | Client + server on public-net, GitHub runner for CI/CD | **Not Thor** — separate project (invest-hub), not part of AI platform refactor | N/A | Out of scope. Leave untouched. |
| **Hugo Portal** | `compose/compose.portal.yml` | Static blog portal (git-sync + portal) on public-net, serves choukalos.com; replaced Ghost 2026-08-28 (blog-todo.md) | **Not Thor** — content site, not AI platform | N/A | Out of scope. Leave untouched. |
| **Plausible** | `compose/compose.monitoring.yml` | Analytics (postgres + clickhouse), admin on LAN :8082, narrow public routes | **Not Thor** — analytics, not AI platform | N/A | Out of scope. Leave untouched. |
| **MySQL (bare-metal)** | Host docker, not in Docker | Database for invest-hub, AI harness (AI_DB_*) | **As-is** — shared database on host | Low | Not managed by Thor. Used by multiple services. |

---

## Classification Summary

### As-Is (Foundation — Zero Touch)
These stay exactly as they are. New work drafts alongside, never edits in-place.

| Capability | Reason |
|---|---|
| LiteLLM | Single model gateway. Foundation of the platform. |
| Qdrant | Vector DB. RAG backend. |
| Redis | Celery broker. |
| SearXNG Valkey | SearXNG cache. |
| Caddy | Reverse proxy. Public ingress. |
| Cloudflare Tunnel | Internet ingress. |
| Victoria Metrics | Observability backend. |
| Grafana | Observability UI. |
| MkDocs Family Wiki | Documentation source. |
| MySQL (bare-metal) | Host DB. Not Thor-managed. |

### As-Is (Application — No Changes Needed)
These work well and don't need structural changes.

| Capability | Reason |
|---|---|
| Presenton | Well-integrated with LiteLLM. Low priority. |
| n8n | Not running, but keep for future automation. |

### → MCP Servers (New)
Current harness capabilities that should become discrete MCP tools.

| New MCP Server | Source Capability | Description |
|---|---|---|
| **search-mcp** | SearXNG + Crawl4AI | `web_search`, `web_crawl` tools |
| **knowledge-mcp** | Harness knowledge/family_kb + Qdrant | RAG query over family knowledge base |
| **research-mcp** | Harness research/ (deep_research, market_research) | Deep research pipeline, market research |

### → Skills (New)
Current harness capabilities that should become executable skill scripts.

| Skill | Source Capability | Description |
|---|---|---|
| **chart-gen** | Harness creative/charts | Generate charts from data |
| **layout** | Harness creative/layout | Layout design |
| **image-gen** | Harness media/comfy_client | Image generation via ComfyUI on Matrix |
| **file-tools** | Harness filetools/ | File read/write/list operations |

### → Rebuild: Skill Gateway (New)
The current AI Harness is too monolithic. It becomes a thin gateway that routes channel requests to the right MCP server or skill.

| New Component | Replaces | Description |
|---|---|---|
| **Skill Runner** | harness apps/channels/creative/media/filetools | Executable skill scripts with isolated context |
| **Channel Adapters** | harness channels/siri/, channels/openwebui/ | Thin adapters per channel (Siri, OWUI, llm.choukalos.com, etc.) |
| **Workflow Orchestrator** | harness infra/workflows/, infra/scheduler/ | Multi-step workflows composed of MCP calls + skills |

### Out of Scope
| Capability | Reason |
|---|---|
| Invest Hub | Separate project, not AI platform |
| Hugo Portal | Content site, not AI platform |
| Plausible | Analytics, not AI platform |

---

## Observations

1. **LiteLLM is the right gateway layer.** It handles model routing, budgeting, and metrics. The only gap is no model aliases or per-key restrictions yet.
2. **The harness does too much.** It mixes channel routing, app logic, and orchestration. The goal is to extract capabilities into MCP servers and skills, leaving the harness as a thin gateway.
3. **SearXNG and Crawl4AI are perfect MCP candidates.** They're already clean APIs on ai-net. Wrapping them as MCP tools is low-risk.
4. **Qdrant knowledge is a natural RAG MCP.** The kb-watcher handles ingestion; an MCP just adds the query interface.
5. **Creative/media skills are self-contained.** They execute in isolation and produce files. Perfect for the skill runner.
6. **Presenton is already well-architected.** It talks to LiteLLM directly, uses SearXNG for search, and has its own auth. Low priority to change.
7. **Caddy and Cloudflare are the public ingress.** All public access flows through them. Any new public endpoint needs a Caddy route + optional Cloudflare tunnel route.
8. **n8n is parked but not dead.** The compose file exists. It can be re-enabled for scheduled/automated workflows when needed.

---

## Next Step

Phase 2 — Channel Architecture. Design how each channel (Siri, OWUI, llm.choukalos.com, PI, Claude Code, etc.) accesses the MCP servers and skill runner.
