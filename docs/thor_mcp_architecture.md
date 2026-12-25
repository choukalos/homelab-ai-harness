# Thor MCP Architecture

> Phase 4.5 — Define the MCP server architecture for the new platform.
> Date: 2026-07-03
> Status: **Implemented** — all 17 servers below are live in LiteLLM
> (161 tools as of 2026-12-06, verified via `/mcp-rest/tools/list`).
> This doc is the design baseline; the "Current state" notes reflect the
> live system.

**Current state (2026-12-06; cutover overlay verified 2026-12-24)**
- Model references below are historical. Current runtime defaults use
  `matrix-main` through `HARNESS_DEFAULT_MODEL`; MCP standalone fallbacks do
  too. The live config blocks the legacy matrix-coder aliases (direct calls
  returned 403 on both proxy endpoints on 2026-12-24); see
  `docs/thor_model_alias_registry.md` before operating or rolling back.
- 17 servers live: `mcp_search` (3), `mcp_crawl` (1), `mcp_knowledge` (16),
  `mcp_filesystem_readonly` (3), `mcp_filesystem` (5), `mcp_homelab_status` (4),
  `mcp_media` (43), `mcp_mysql` (11), `mcp_vision` (5), `mcp_skills` (3),
  `mcp_memory` (3), `mcp_datahub` (10), `mcp_sessions` (3), `mcp_kanban` (29),
  `mcp_filebridge` (5), `mcp_office_admin` (7), `mcp_roadtrip` (10)
  — **161 tools total** (verified live 2026-12-06 via `/mcp-rest/tools/list`).
  `mcp_office_admin` added 2026-12-06 (read-only personal office assistant —
  Google Calendar code done, OAuth consent parked; mail CLOSED 2026-12-10:
  not happening — all Yahoo third-party access paths dead for chuck's
  account + forwarding needs a paid Yahoo plan; streamable HTTP `POST /mcp`,
  `extra_headers: [Authorization]`, chuck-personal access group ONLY —
  never in family-mcp-full; state + token in `/home/chuck/data/ai-admin`
  0700, backed up by thor.json misc tar; docs:
  `mcp/servers/office_admin/README.md`). `mcp_roadtrip` added 2026-12-06
  (family road-trip planner — day-split routing honoring per-user
  mileage/hour limits from `mcp_memory`, hotels/POIs via Places API (New),
  static map + Apple Maps deep links; Routes API v2 (legacy Directions
  denied on the project); MySQL `homelab` DB — `roadtrip_route_cache`
  write-through + `roadtrip_usage` ledger with per-key caller alias;
  global budget guard $50/mo hard cap / $35 warn — one shared Google key;
  prometheus textfile metrics → Grafana "Roadtrip — Maps API Usage &
  Spend" dashboard; family-mcp-full; skill `roadtrip-planner` registered
  in the Skill Hub; docs: `mcp/servers/roadtrip/README.md`).
- **Staged, not live (2026-12-24):** `mcp_harness` adds four caller-scoped
  `harness_proposals_*` tools through skill-runner. It is registered only in
  `litellm/config.proposed.yml` and `compose/compose.mcp.yml`; deployment and
  the `family-mcp-full` access-group grant remain explicit gates. A staged
  Caddy 404 deny for `/api/proposals*` closes the pre-existing generic public
  `/api/*` proxy; it is not applied/reloaded by this branch. The server has no
  service-key fallback. See
  `docs/harness/MCP_HARNESS_PROPOSALS.md` and `mcp/servers/harness/README.md`.
- **(2026-11-27 state, kept as history)** 15 servers live: `mcp_search` (3), `mcp_crawl` (1), `mcp_knowledge` (16),
  `mcp_filesystem_readonly` (3), `mcp_filesystem` (5), `mcp_homelab_status` (4),
  `mcp_media` (27), `mcp_mysql` (11), `mcp_vision` (5), `mcp_skills` (3),
  `mcp_memory` (3), `mcp_datahub` (10), `mcp_sessions` (3), `mcp_kanban` (29),
  `mcp_filebridge` (5)
  — **128 tools total** (verified live 2026-11-27: LiteLLM
  `/mcp-rest/tools/list` + per-server `tools/list`; the kanban count was
  stale at 16 in the prior revision — the grooming suite + Phase 13 work
  had grown it to 27, `agents_switch` brought it to 28, and `merge_task`
  (item 13, 2026-11-27) brings it to 29). `mcp_filebridge` added
  2026-11-27 (Phase 12 P12-B/C — the homelab's single public file edge;
  streamable HTTP at `POST /mcp`, port 8000, `transport: http` +
  `extra_headers: [Authorization]` — the second non-SSE entry after
  `mcp_kanban`; tools: `file_pull`, `file_push`, `file_publish`,
  `file_work_areas`, `file_targets`; default-deny work-area/publish-target
  registry `filebridge.yaml`; 1b bridge-minted path-bound TTL'd tokens at
  `GET /media/files/dl/{token}`; granted to the `family-mcp-full` access
  group — chuck + dylan). `mcp_sessions` added
  2026-11-21 (mcp_sessions Phase 1 — remote session ingest + owner-scoped
  read-back; `sessions_ingest`, `sessions_list`, `sessions_get`).
  `mcp_kanban` added 2026-11-21 (LLM task queue + grooming + execution;
  stateful self-contained service — Fastify board UI LAN-only at
  `thor.local:3000`, streamable-HTTP MCP at `POST /mcp` — the only
  non-SSE MCP entry; tools surface bare, no server prefix; per-key tool
  scoping chuck=admin / dylan=control via `MCP_KEY_CAPABILITIES`; MySQL
  `ai_kanban` on Thor). `agents_switch` added 2026-11-27 (28th tool;
  **admin-only** — the operator's master switch for the standing agents:
  no args reads the durable state (global + per-slug), `state: on|off`
  sets the GLOBAL switch, `{slug, state}` sets one agent's switch (slug
  must be a known AGENT_SLUGS entry); stamped with the caller's USER_KEYS
  alias for the audit trail; kv-backed, fail-safe default **OFF** — a
  missing/malformed row means agents disabled; **v2 hard-kill
  (2026-11-27):** when OFF (global or per-slug) the orchestrator not only
  refuses new agent starts (409) but also kills in-flight agent tasks in
  that scope — session aborted, task returned to the backlog, auto-
  resuming when the switch is flipped back on; global OFF dominates
  per-slug entries; non-agent board work unaffected). `merge_task` added
  2026-11-27 (29th tool; **admin-only** — the deploy gate for agent
  artifacts, item 13): merges a `done` task's pushed branch into the
  project's default branch with a merge commit (`merge task/<id>: ...` +
  note + `by`), already-merged → `{alreadyMerged: true}` no-op, conflict
  → clear rejection (nothing partial, task stays done); audit `merge`
  task_event `{by, note, branch, mergeCommit, defaultBranch}`; the Q7
  single-approval gate made mechanical — chuck reviews the diff, then
  merges from any client session. Board improvements 2026-11-27 (items
  14-16, same rebuild): session loud-fail (an LLM API error inside a
  session → needs_attention with the REAL error, not an empty completion;
  200-empty → one retry), per-owner pipeline models (`KANBAN_OWNER_MODELS`
  — sessions for an owned task run on the mapped model, billed to the
  owner key; `/health` surfaces the map), per-model usage surfacing
  (`byModel` alongside `byRole` in reports + task_status). `mcp_media` 25 → 27 with the M1–M5
  client layer (2026-11-19 pipeline, deployed 2026-11-21): `media_kill_job`
  (queued-only kill, frees the FIFO slot) + `media_queue_status` (queue
  summary + feature list); `media_job_result` now surfaces in-flight
  `progress`, `media_list_jobs` status filter gains `queued|killed`.
- **SSE transport (2026-09-20):** all servers now run FastMCP over the SSE
  transport (`GET /sse`; the streamable-http `/mcp` endpoint is gone). LiteLLM
  connects with `transport: sse`. The skill runner's direct streamable-http MCP
  client was retired the same day — its tool calls now route through LiteLLM's
  `/mcp-rest/tools/call` (which speaks SSE).
- **MCP response-shape contract (2026-09-20 audit):** `/mcp-rest/tools/call`
  returns the **raw FastMCP CallToolResult** — `{content: [{type: text, text}],
  structuredContent: <dict|null>, isError}`. Two shapes coexist: tools with a
  structured output (e.g. `search_web`, `docker_ps`, `run_query`) put the data
  in `structuredContent` (often under a `result` key); tools that return JSON
  as text (e.g. `system_info`, `container_logs`, `kb_search`, `crawl_page`)
  have `structuredContent: null` and the JSON lives in `content[0].text`
  (`mcp_crawl` double-encodes: outer JSON → `content` string → inner JSON →
  `markdown`). The runner's `mcp_call` (skills/runner/main.py) normalizes for
  skill code: `structuredContent` is surfaced as `result`, a `results` alias
  is added when the structured payload is a list under result/results/data/
  items/matches, and JSON-in-text output is parsed into `result`. Skill-side
  extractors (research_brief, deep_research, investment_brief, morning_brief,
  content_writer, marketing_strategy, business_analyst) additionally handle
  the raw shape directly so they work with either client.
- **`mcp_knowledge` v2 (2026-08-29 — D6 closed):** family KB rebuilt on Qdrant
  `kb_*` collections (one per domain, 768-dim nomic, created on the fly;
  11 tools: `kb_search`, `kb_get_document`, `kb_list_documents`, `kb_overview`,
  `kb_recent_changes`, `kb_add_fact`, `kb_ingest_file`, `kb_delete_document`,
  `kb_forget`, `kb_correct`, `kb_backup`). The `kb_` prefix code-gate is the
  security boundary (the server cannot touch any non-`kb_` collection, incl.
  `mem0_memories`). Runs on a **global-`m`** key (`sub=mcp-knowledge`) —
  per-collection scoping cannot cover on-the-fly collection creation (proven
  2026-08-29). Legacy `family_kb` (384-dim) snapshotted + dropped; the
  `family_kb_ingest` skill is retired. See `mcp/servers/knowledge/README.md`.
- **Qdrant has JWT RBAC auth** (2026-08-28, memory project Phase 9):
  `JWT_RBAC=true`; skill-runner memory uses a scoped JWT (`mem0_memories`
  rw, no expiry); `mcp_knowledge` uses the global-`m` key above (prefix
  gate is its boundary). The admin key (`QDRANT_ADMIN_API_KEY`) is
  OPS-only (backups, ops scripts) and is NOT held by any runtime service.
  Qdrant is pinned `qdrant/qdrant:v1.19.2` (bumped from v1.18.1 on
  2026-11-15).
- `mcp_media` now runs the **GPU-host media-pipeline** (192.168.4.55:8189) —
  18 `media_*` tools: 10 generation (storyboard, image gen/edit, I2V shots,
  TTS, music, SFX, upscale, assemble, fetch) live 2026-08-28 + 8 post-gen edit
  & file movement (trim, freeze, caption, info, upload, download, put, pull)
  live 2026-09-07 (media_pipeline_gaps.md Part 2). Legacy ComfyUI/HF tools
  removed 2026-08-28 (old flows decommissioned). See `mcp/servers/media/README.md`
  for the full tool table and pipeline endpoint reference.
- `mcp_mysql` gained **schema intelligence** (2026-08-28): new `schema_overview`
  tool (all columns, FKs, inferred soft relations, join graph, curated hints,
  samples); fixed three key-casing bugs that made the NL-to-SQL schema context
  fail silently; NL-to-SQL now runs on `matrix-coder` with thinking disabled.
  Verified e2e on `investorhub` (portfolio + index join queries).
- `mcp_vision` added (2026-08-28): image/video analysis via `matrix-coder`
  vision (5 images per LLM call — server-side batching, no session budget).
  5 tools: `vision_analyze_image`, `vision_analyze_video` (scene + raw
  full-FPS modes, frame-budget guarded), `vision_extract_frames` (no LLM),
  `vision_cleanup`, `vision_probe`. Sources: local paths (allowlisted), any
  http(s) URL (2 GB cap), YouTube (yt-dlp). `focus=commercial` QA's
  mcp_media-generated media (PASS/FAIL verdict). Artifacts are ephemeral and
  NON-public (`/home/chuck/workspace/vision/<slug>/`; cleaned via
  `vision_cleanup` or `scripts/cleanup-vision.sh`). Registered in LiteLLM with
  `timeout: 7200` (batched owner reload with the `mcp_knowledge` 7200s timeout
  for KB K3). See `mcp/servers/vision/README.md` and `mcp-vision-todo.md`.
- **`mcp_skills` added (2026-08-29 — cross-client skill gateway):** 3 meta-tools
  (`list_skills`, `run_skill`, `get_skill_job`) wrapping the skill-runner so any
  MCP client can list + run skills through LiteLLM (low context: 3 schemas
  always-on, not 15 per-skill tools). `run_skill` is synchronous (blocks up to the
  skill's `max_runtime`, else returns a `job_id`); `get_skill_job` retrieves it.
  Identity threading: LiteLLM forwards the caller's `Authorization` header
  (`extra_headers: [Authorization]`); the server presents it as `X-API-Key` for
  execution (per-user attribution) and uses the service key for discovery
  (`GET /skills`). `timeout: 7200`. See `mcp/servers/skills/README.md` and
  `docs/thor_cross_client_skills.md`.

---

## Principle

MCP servers are discrete, independently deployable tool providers. Each one exposes a specific set of tools with clear permissions, paths, and channel exposure.

```
Channel → Skill Runner → MCP Servers → Backend Services
```

Skills compose multiple MCP tools. MCP servers do not know about skills or channels.

---

## Recommended MCP Servers

| Server | Purpose | Backend |
|---|---|---|
| `mcp_search` | Web search via SearXNG | `searxng:8080` |
| `mcp_crawl` | Page fetching and content extraction | `crawl4ai:11235` |
| `mcp_knowledge` | Family KB (Qdrant kb_* collections): ingest, search, correct, forget, backup | `qdrant:6333` |
| `mcp_filesystem_readonly` | Read-only file access to workspace and media | `/home/chuck/workspace`, `/home/chuck/data/media` |
| `mcp_filesystem` | Writable file ops (workspace/media) — 5 tools | same mounts |
| `mcp_mysql` | Read-mostly MySQL introspection + guarded queries — 10 tools | host MySQL |
| `mcp_homelab_status` | Homelab health, metrics, Docker state | `docker`, `victoria-metrics` |
| `mcp_media` | Media ops: **GPU media-pipeline (18 tools: 10 generation + 8 post-gen edit/file movement, live 2026-08-28 / 2026-09-07)** | GPU host `:8189` |
| `mcp_vision` | Image/video analysis via matrix-coder vision (5 tools, live 2026-08-28) | LiteLLM `matrix-coder` + ffmpeg + yt-dlp |
| `mcp_skills` | Cross-client skill gateway: list/run/get skill jobs (3 tools, live 2026-08-29) | skill-runner `:8091` |
| `mcp_harness` | Staged internal harness namespace; initially role-scoped proposal list/get/create/transition (4 tools) | skill-runner proposals API `:8091` |
| `mcp_memory` | Long-term memory search/list/remember/profile + correct/project/explain (mem0 + Qdrant `mem0_memories`), live 2026-09-02 (`memory_remember` added 2026-10-21; hybrid BM25+dense search since 2026-11-14; `memory_get_profile` added 2026-12-12 — memory plan M3; `memory_correct`/`memory_get_project`/`memory_explain` added 2026-12-12 — memory plan M6 G9) | skill-runner memory API `:8091` |
| `mcp_filebridge` | Homelab file edge (Phase 12, live 2026-11-27): `file_pull`/`file_push`/`file_publish`/`file_work_areas`/`file_targets` + 1b public tokens (`/media/files/dl/{token}`) | `filebridge.yaml` registry (work areas + publish targets); Matrix `:8189` relay |
| `mcp_stocks` | ~~Stock market data~~ (never implemented) | — |
| `mcp_home` | Home automation (future, read-only) | Homebridge on Lego |

### Deferred

| Server | Reason |
|---|---|
| `mcp_code` | Coding workflows are complex with security implications. Revisit after other MCP servers are stable. |

---

## Server Specifications

### 1. `mcp_search`

| Field | Value |
|---|---|
| **Purpose** | Web search via SearXNG |
| **Tools** | `search(query, max_results?, categories?, language?)` |
| **Inputs** | Query string, optional filters |
| **Outputs** | List of results (title, URL, snippet, source) |
| **Read/write** | Read-only (queries SearXNG) |
| **Allowed paths** | `http://searxng:8080/search` |
| **Context impact** | Low — returns compact result summaries |
| **Channel exposure** | CLI, PI, Open WebUI (via skill runner) |
| **Security** | Read-only. No auth needed (internal network). Rate-limit at SearXNG. |

---

### 2. `mcp_crawl`

| Field | Value |
|---|---|
| **Purpose** | Fetch and extract content from web pages |
| **Tools** | `crawl(url, max_chars?, format?)` |
| **Inputs** | URL, optional max characters and output format |
| **Outputs** | Extracted text/markdown from the page |
| **Read/write** | Read-only (fetches external URLs) |
| **Allowed paths** | `http://crawl4ai:11235` |
| **Context impact** | Medium — page content can be large; enforce max_chars |
| **Channel exposure** | CLI, PI (via skill runner) |
| **Security** | Read-only. Crawl4AI runs in container. Rate-limit to avoid abuse. Block internal IPs from being crawled. |

---

### 3. `mcp_knowledge`

| Field | Value |
|---|---|
| **Purpose** | Family KB: ingest, search, correct, forget, backup (Qdrant `kb_*` collections) |
| **Tools (live)** | `kb_search(query, top_k?, kb?)`, `kb_get_document(source, kb)`, `kb_list_documents(kb?)`, `kb_overview()`, `kb_recent_changes(days?)`, `kb_add_fact(text, kb, description?)`, `kb_ingest_file(path, kb, description?)`, `kb_delete_document(source, kb?)`, `kb_forget(query, kb?, confirm?, ids?)`, `kb_correct(old_query, new_text, kb?)`, `kb_backup(include_sources?)` — **read + write** |
| **Inputs** | Query string, KB name (friendly, slugified to `kb_<slug>`), source path, fact text |
| **Outputs** | Ranked chunks with kb/source/page_range, document chunks, KB map, change log, ingest/backup reports |
| **Read/write** | **Read + write** (2026-08-29 v2: server is the KB operator; writes are gated by the `kb_` prefix code-gate, not a read-only key) |
| **Allowed paths** | `http://qdrant:6333`; sources under `/data/media`, `/workspace`, `/data/ai-kb/raw` (ro mounts); embeddings + vision via LiteLLM |
| **Context impact** | Low-Medium — returns compact chunks/snippets |
| **Security** | Global-`m` Qdrant key (`sub=mcp-knowledge`) + **`kb_` prefix code-gate** (structural: every Qdrant operation validates the collection name; adversarial-tested). The prefix gate, not the JWT, is the boundary — `mem0_memories` is unreachable by construction. |

**D6 status: ✅ CLOSED 2026-08-29.** The v1 gaps (allowlisted-but-nonexistent
collections, exact-match scroll instead of vector search, 384-dim legacy
embeddings, broken `family_kb_ingest` skill) were all resolved by the v2
rebuild: real `kb_*` collections with 768-dim nomic embeddings, vector +
keyword search, LLM-driven ingest (`kb_ingest_file` / `kb_add_fact`), and the
retired skill. Restore E2E-verified (`kb_gaming` snapshot → disposable node →
589/589 points byte-identical). See `mcp/servers/knowledge/README.md`.

---

### 4. `mcp_filesystem_readonly`

| Field | Value |
|---|---|
| **Purpose** | Read-only file system access for workspace and media |
| **Tools** | `read_file(path)`, `list_directory(path)`, `search_files(pattern, path?)` |
| **Inputs** | File path, glob pattern |
| **Outputs** | File contents, directory listing, search results |
| **Read/write** | Read-only |
| **Allowed paths** | `/home/chuck/workspace/**`, `/home/chuck/data/media/**` |
| **Context impact** | Low-Medium — file contents can be large; enforce size limits |
| **Channel exposure** | CLI, PI, Claude Code (via skill runner or direct) |
| **Security** | Strict read-only. Path validation prevents escape from allowed directories. No symlink following. Size limits per read. |

---

### 5. `mcp_stocks` — NOT IMPLEMENTED / NOT USED

> This server is documented as a future possibility but has never been built.
> Alpha Vantage and other external stock APIs are **not active providers**.

| Field | Value |
|---|---|
| **Purpose** | ~~Stock market data, prices, financial lookups~~ (not implemented) |
| **Tools** | `get_price(ticker)`, `get_historical(ticker, period?)`, `get_news(ticker)`, `get_financials(ticker)` |
| **Inputs** | Ticker symbol, optional period |
| **Outputs** | Price data, historical series, news snippets, financial statements |
| **Read/write** | Read-only (external APIs) |
| **Allowed paths** | N/A — Alpha Vantage and similar APIs are **not used** |
| **Context impact** | Low — returns compact structured data |
| **Channel exposure** | CLI, n8n, PI (via skill runner) |
| **Security** | Read-only. API keys stored in environment. Rate-limit per external provider limits. |

---

### 6. `mcp_homelab_status`

| Field | Value |
|---|---|
| **Purpose** | Homelab health monitoring, Docker state, service status |
| **Tools** | `docker_ps()`, `service_status(service_name)`, `get_metrics(query?)`, `get_logs(service, tail?)` |
| **Inputs** | Service name, optional query or tail count |
| **Outputs** | Container status, metrics data, log lines |
| **Read/write** | Read-only |
| **Allowed paths** | Docker socket (read-only), Victoria Metrics |
| **Context impact** | Low — returns compact status data |
| **Channel exposure** | CLI (full), n8n (status checks) |
| **Security** | Read-only Docker inspection. No container control. Metrics query limited to pre-approved Victoria Metrics endpoints. |

---

### 7. `mcp_media`

| Field | Value |
|---|---|
| **Purpose** | Media operations via the GPU-host media-pipeline |
| **Tools (live)** | **18** — generation: `media_storyboard`, `media_generate_image`, `media_edit_image`, `media_generate_shot`, `media_text_to_speech`, `media_generate_music`, `media_sfx`, `media_upscale_video`, `media_assemble`, `media_fetch`; post-gen edit + file movement (2026-09-07): `media_trim`, `media_freeze`, `media_caption`, `media_info`, `media_upload`, `media_download`, `media_put`, `media_pull` |
| **Backends** | **GPU-host media-pipeline `192.168.4.55:8189` (live 2026-08-28)** — ComfyUI + VLLM + TTS/music/SFX workers on Matrix |
| **Path model** | No shared FS with GPU host: pipeline tools return **GPU-host paths** (needed for `media_assemble` chaining); `media_fetch` downloads to `/home/chuck/data/media/generated/pipeline/`; input tools auto-fetch GPU-host paths before upload. `media_put` + local trim/freeze/caption sources read the **staging dir** `/home/chuck/workspace/media` (`MEDIA_STAGING_DIR`, rw-mounted; scratch — `scripts/cleanup-media-staging.sh`, `MEDIA_STAGING_MAX_AGE_DAYS` default 7d) and auto-upload. `media_pull` mints a **signed public URL** (`MEDIA_PUBLIC_URL` = `https://siri.choukalos.com/media/pipeline/dl/<token>`, TTL 1–168h) — off-LAN retrieval without publishing. LiteLLM `timeout: 7200` for this server (flows block up to 2h) |
| **Read/write** | Write (generate/edit/assemble to GPU host) + `media_fetch`/`media_pull(local_dir=)` downloads to `/home/chuck/data/media/generated/pipeline/` + `media_put` uploads from staging |
| **Security** | Pipeline + ComfyUI over LAN. Output write-scoped to the media dir. Public route `siri.choukalos.com/media/pipeline/*` (Caddy): `/dl/<token>` public (token is the credential), `/upload` requires `X-Api-Key` (chuck/dylan LiteLLM key); everything else (incl. `/dl_token`) 404 / LAN-only |
| **Notes** | Legacy ComfyUI/HF tools (`generate_image`, `edit_image`, `image_info`, `list_images`) removed 2026-08-28 (old ComfyUI flows decommissioned); `media-generate` skill now uses `media_generate_image` + `media_fetch`. Queue back-pressure: 1 concurrent GPU job + 5 queued; 503 → `retry_after_seconds`. `media_assemble` M4 extensions (2026-09-07): object shots `{path, in?, out?, duration?}`, timestamped `sfx: [{path, at}]`, `vo_start`, `loudnorm` (backward compatible). Qwen-Image-2.1 upgrade (2026-09-23): `/images` + `/images/edit` default to qwen21 (unified create+edit, 25 steps, server clamps to [10,50]); `model` param (`qwen21` \| `legacy` rollback); `references` on edit (≤9 identity/consistency images, qwen21 only); job output carries `model`; new `timeout` job status surfaced as `PipelineError`. `media_assemble` quality extensions (2026-09-24): `upscale_each` (SeedVR2 per-shot → true 1080p; `upscale_resolution`/`noise_scale`/`fps`/`seed`), `text_overlays` (crisp post-I2V titles `{text,start?,end?,position?,size?,color?}`) — assemble-stage, orthogonal to the image model, backward-compatible (default off). Shot-model update (2026-10-31): `/shots` gains `model` (`wan14b` = Wan 2.2 14B quality — 832×480 ONLY, 81f (4n+1), 16fps, ~10–12 min/clip, 720p → clean 400 on the VRAM gate \| `ltxv2b` = LTXV 2B fast draft — 768×512, 97f, 25fps, ~8s); `width/height/frames/fps` now optional (omitted = model-native defaults) and the tool no longer sends the old hardcoded 768×512/97f/24fps (invalid for wan14b → 400); `strength` stays in the signature (ltxv2b-only, ignored by the server for wan14b). Pipeline default flipped to `MEDIA_SHOT_MODEL=wan14b` (QA passed 2026-10-31). 2-GPU topology (2026-11-14): the pipeline host now runs two cards — GPU 0 (RTX PRO 5000 72GB) is dedicated to vLLM `qwen38`; GPU 1 (RTX PRO 4000 24GB, `device_ids: ['1']`) runs the media pipeline XOR the Ollama copywriter, so the pipeline's VRAM budgeting now targets the 24GB card (resolution ceilings measured pre-2-GPU, e.g. the wan14b 720p 400, should be re-verified on the new card). No tool-surface change — mcp_media stays a thin HTTP client. |

**Media pipeline (GPU host, `192.168.4.55:8189`)** — the service `mcp_media` wraps. Stdlib-only client (`media_pipeline_client.py`, vendored verbatim; no auth, LAN-only). Endpoints, each mapped 1:1 to an MCP tool:

| Endpoint | MCP tool | Model/worker | Typical time |
|---|---|---|---|
| `POST /storyboard` | `media_storyboard` | VLLM (shot-list JSON) | ~30s |
| `POST /images` | `media_generate_image` | ComfyUI (Qwen-Image-2.1 default; `model=legacy` = old Qwen-Image-2512) | ~30–120 s @1280×720 (25 steps) |
| `POST /images/edit` | `media_edit_image` | ComfyUI (unified Qwen-Image-2.1 editing; `references` ≤9 identity images; `model=legacy` = old Qwen-Image-Edit-2511) | ~30–120 s |
| `POST /shots` | `media_generate_shot` | I2V: `model=wan14b` (Wan 2.2 14B quality — 832×480 only, 81f @ 16fps; **server default since 2026-10-31**) \| `model=ltxv2b` (LTXV 2B fast draft — 768×512, 97f @ 25fps). Dims/frames/fps optional (omitted = model-native defaults); `strength` ltxv2b-only | wan14b ~10–12 min/clip; ltxv2b ~8s (measured 10s, 97f @ 768×512) |
| `POST /tts` | `media_text_to_speech` | TTS worker (default voice: movie-trailer) | 15–60s |
| `POST /music` | `media_generate_music` | ACE-Step | 10–30 min |
| `POST /sfx` | `media_sfx` | MMAudio (synced to a clip) | 10–30 min |
| `POST /upscale` | `media_upscale_video` | SeedVR2 (`b`) / 4xUltrasharp (`a2`) | 1–5 min |
| `POST /assemble` | `media_assemble` | ffmpeg concat + audio mix (M4: object shots, ts sfx, `vo_start`, `loudnorm`; quality: `upscale_each` SeedVR2 per-shot → 1080p, `text_overlays` post-I2V titles) | 1–10 min (upscale_each ~12 min/shot) |
| `GET /files/{name}` | `media_fetch` | — (download) | seconds |
| `POST /trim` | `media_trim` | ffmpeg trim (libx264 crf 18) | seconds–1 min |
| `POST /freeze` | `media_freeze` | ffmpeg freeze-frame (no generative model) | seconds |
| `POST /caption` | `media_caption` | ffmpeg drawtext (textfile-based) | seconds–1 min |
| `GET /info?path=` | `media_info` | ffprobe (sync) | <1s |
| `POST /upload_local` | `media_upload` | matrix basedir → media_jobs (sync; 400 outside basedir) | seconds |
| `POST /download` | `media_download` | URL → media_jobs (sync) | seconds–1 min |
| `POST /upload` | `media_put` | multipart file → `media_jobs/uploads/` (sync; 500MB cap) | seconds |
| `POST /dl_token` + `GET /dl/<token>` | `media_pull` | signed public URL (TTL 1–168h); public via Caddy `siri.choukalos.com/media/pipeline/dl/*` | <1s |
| `GET /health` | — (probes only) | — | — |

Queue model: **1 concurrent GPU job + 5 queued** (max pending 6); a full queue returns 503 with `retry_after_seconds` — the MCP tools surface it as a structured error. Job artifacts live under `/home/chuck/data/comfyui/run/media_jobs/{job_id}/` on Matrix. Typical video flow: `media_storyboard` → per-shot `media_generate_image` → `media_generate_shot` → `media_text_to_speech` + `media_generate_music` → `media_assemble` (shots must stay GPU-host paths) → `media_fetch` for the final mp4.

**Public route (2026-09-07, `caddy/Caddyfile` `@siri_pipeline`)** — `https://siri.choukalos.com/media/pipeline/*` proxies to matrix `:8189` (option C: under the existing `siri.choukalos.com` tunnel hostname — no new CF DNS record). Exposed: `GET /dl/<token>` (public — the signed token IS the credential; Range supported) and `POST /upload` (`X-Api-Key` = chuck/dylan LiteLLM key). Everything else under the prefix → 404; `/dl_token` (token minting) and the rest of the API stay **LAN-only**. `media_pull` returns `MEDIA_PUBLIC_URL + url_path`.

### 7b. `mcp_mysql` (added after the July design)

| Field | Value |
|---|---|
| **Purpose** | MySQL introspection + guarded query execution for the host MySQL (InvestorHub, homelab) |
| **Tools (live)** | `list_databases`, `list_tables`, `describe_table`, `sample_table`, `schema_overview`, `run_query`, `run_query_to_csv`, `nl_to_sql_then_run`, `explain_sql`, `list_indexes`, `foreign_keys` (11 tools) |
| **Schema intelligence (2026-08-28)** | `schema_overview` returns full per-database intelligence: every table with **all** columns + indexes + row counts, declared FKs, **inferred soft relations** (ORM-style `xxxId` reference columns without declared FKs — the join graph works even for FK-less databases), the join graph, curated domain hints, and sample rows. NL-to-SQL receives this as prompt context. |
| **NL-to-SQL** | `matrix-coder` (Qwen3.6-27B via vLLM) with thinking disabled (`LITELLM_DISABLE_THINKING`, Qwen thinking models otherwise burn the token budget on reasoning and return empty content). 2000-token budget. |
| **Curated hints** | `mcp/servers/mysql/schema_hints.json` (mounted read-only; edit + restart, no rebuild). `investorhub` has 14 hints: returns stored as fractions, `adjClose` for performance, precomputed return tables, integer years, timestamp TZ artifacts, `Index` reserved-word backticks, portfolio value formulas, app-internal tables to ignore. |
| **Read/write** | Strictly read-only: app-level DDL/DML regex **and** `SET SESSION transaction_read_only=1` (server-side write rejection). |
| **Security** | DSN via env; no public exposure (ai-net only) |
| **Notes** | 2026-08-28: fixed three key-casing bugs that made the schema context builder fail silently (NL-to-SQL had been running with **zero** schema context); removed 15-column truncation; samples now cover all tables; EXPLAIN pre-flight (max examined rows, max joins, full-scan block) unchanged. Verified e2e: 3–4 table join queries on `investorhub` (portfolio positions, S&P 500 YTD via latest snapshot, dividend-yield screen, multi-year returns) all translate + execute correctly in 2–3s. |

---

### 7c. `mcp_vision` (added 2026-08-28)

| Field | Value |
|---|---|
| **Purpose** | Image/video analysis via the `matrix-coder` vision model (Qwen3.6-27B) — ported from the owner's `video-analyze` pi skill; server-side batching replaces the skill's per-subagent session-budget pattern |
| **Tools (live)** | `vision_analyze_image`, `vision_analyze_video`, `vision_extract_frames`, `vision_cleanup`, `vision_probe` (5 tools) |
| **Sources** | Local path (allowlisted roots: media/, workspace/, ai-kb/raw — symlink/`../` escape rejected) · any http(s) URL (2 GB cap) · YouTube (yt-dlp, metadata first) |
| **Video modes** | `scene` (scene-change detection; single-pass <5 min, chunked longer; 200-frame cap) · `raw` (full native FPS, precise per-frame timestamps, **frame-budget guarded** — 3000 default, refuses before extracting) |
| **Focus templates** | `general` · `gameplay` · `tutorial` · `commercial` (QA of mcp_media-generated media: PASS/FAIL verdict + fix suggestions; pass the generation brief in `prompt`) |
| **Batching** | ≤5 images per fresh LLM call (provider limit, probed 2026-08-27); unlimited calls; thinking OFF (`chat_template_kwargs.enable_thinking=false` — Qwen3 thinking burns the completion budget) |
| **Artifacts** | `/home/chuck/workspace/vision/<slug>/` — frames, `summary.md`, `chapters.json`, `frame_metadata.jsonl`, `report.md`. **Ephemeral + NON-public** (no Caddy route, never under `media/public/`); cleaned via `vision_cleanup` or `scripts/cleanup-vision.sh` (manual, no cron) |
| **Read/write** | Reads sources (ro mounts); writes only the artifact dir (rw mount nested in ro workspace) |
| **Security** | ffmpeg/ffprobe/yt-dlp as arg lists (no shell); LiteLLM master key in-container; ai-net only |
| **LiteLLM** | `timeout: 7200` (long videos = minutes); per-key MCP access (see Rules — the 2026-08-25 `allow_all_keys` decision is superseded) |
| **Notes** | A1/A2 E2E 2026-08-28: local mp4 (scene + commercial QA), GIF (40 frames), remote URL, YouTube (18 s e2e), raw mode (precise timestamps), budget guard, cleanup. See `mcp/servers/vision/README.md` + `mcp-vision-todo.md`. |

---

### 7d. `mcp_skills` (added 2026-08-29)

| Field | Value |
|---|---|
| **Purpose** | Cross-client skill gateway: lets any MCP client list + run the homelab's skills through LiteLLM, without exposing skill-runner. Low context footprint — 3 meta-tools always-on, not 15 per-skill tools. |
| **Tools (live)** | `list_skills()`, `run_skill(name, prompt?, params?, max_wait?)`, `get_skill_job(job_id)` — **3 tools** |
| **Behavior** | `list_skills` → `GET /skills` (discovery, service key). `run_skill` → `POST /skills/{name}` — **synchronous** (blocks until terminal or approval gate); `prompt` auto-maps to the skill's primary string input (well-known names → required string → first string); `params` wins over `prompt`; `max_wait` defaults to the skill's `max_runtime` (else 180s); httpx timeout = `max_wait + 30`; on timeout → `RuntimeError` with a `job_id` hint. `get_skill_job` → `GET /skills/jobs/{job_id}`. |
| **Identity threading** | `_caller_key(ctx)` reads the caller's LiteLLM key from the `Authorization` header (LiteLLM forwards it via `extra_headers: [Authorization]` — plain non-OAuth server, strip logic returns False). **Execution** (`run_skill`/`get_skill_job`) presents the caller key as `X-API-Key` → skill-runner `resolve_user_id()` attributes the job to the right user (falls back to the service key). **Discovery** (`list_skills`) always uses the service key (`SKILL_RUNNER_API_KEY`) — the caller's key (e.g. the LiteLLM master) is not in skill-runner's allow-list. (Fixed 2026-08-29: discovery used the caller key → 403.) |
| **Backend** | skill-runner `:8091` (`GET /skills`, `POST /skills/{name}`, `GET /skills/jobs/{id}`) |
| **Read/write** | Read (`list_skills`, `get_skill_job`) + write (`run_skill` — executes a skill, may produce artifacts) |
| **Security** | ai-net only (NOT exposed to host). No client ever talks to skill-runner directly. Per-user attribution via the caller key (complete 2026-09-04/06: `MEMORY_USER_KEYS` maps chuck/dylan to personal keys; `AUTH_KEY_THREADING_ENABLED=true` — see `docs/thor_cross_client_skills.md`). |
| **LiteLLM** | `extra_headers: [Authorization]`, `timeout: 7200` (run_skill blocks up to max_runtime; deep_research=900s); per-key MCP access (see Rules) |
| **Deps** | `mcp>=1.10,<2`, `httpx>=0.27`. Transport: SSE, path `/sse`. |
| **Notes** | Verified through LiteLLM 2026-08-29: `mcp_skills-list_skills` (15 skills as of 2026-08-31), `mcp_skills-run_skill` (morning_brief, siri_ask, business_analyst, content_writer, marketing_strategy completed), `mcp_skills-get_skill_job` (job retrieval), identity threading (X-API-Key → `service`). See `mcp/servers/skills/README.md` + `docs/thor_cross_client_skills.md`. |

---

### 8. `mcp_home`

| Field | Value |
|---|---|
| **Purpose** | Home automation status (read-only) |
| **Tools** | `get_device_status(device_id?)`, `get_all_devices()`, `get_scene_status(scene_name?)` |
| **Inputs** | Optional device ID or scene name |
| **Outputs** | Device states, scene states |
| **Read/write** | Read-only (no device control yet) |
| **Allowed paths** | Homebridge on Lego (`192.168.4.x:8581`) |
| **Context impact** | Low — compact status data |
| **Channel exposure** | CLI, Portal (future) |
| **Security** | Read-only. No device control. Future write access requires explicit approval. Homebridge stays on Lego. |

---

### 9. `mcp_office_admin` (added 2026-12-06)

Read-only personal office assistant — Google Calendar for **chuck only**
(LiteLLM access group `chuck-personal`; never in `family-mcp-full`).
Calendar code done + deployed (paste-the-code OAuth, `calendar.readonly`
— writes impossible at the credential level; 200-event hard cap; audit
log; one-time browser consent parked on Google Error 400, no token yet).
Mail **CLOSED 2026-12-10: not happening** — all Yahoo third-party access
paths dead for chuck's account (app passwords not offered server-side,
basic-auth IMAP discontinued, no individual mail OAuth; Gmail forwarding
requires a paid Yahoo plan — rejected); mail tools stay fail-closed
stubs. Rationale: `docs/office-admin-requirements.md` (RETIRED banner).
Streamable HTTP
`POST /mcp`, `extra_headers: [Authorization]`. State dir
`/home/chuck/data/ai-admin` (0700, in the thor.json weekly misc backup).
Docs: `mcp/servers/office_admin/README.md` · plan: `mcp_admin_todo.md`.

### 10. `mcp_roadtrip` (added 2026-12-06)

Family road-trip planner (`family-mcp-full`; per-user behavior via the
`user` param + per-key usage attribution). Day-split routing honoring
per-user mileage/hour limits from `mcp_memory` (prompt overrides win),
hotels/POIs via Places API (New), static map + Apple Maps deep links.
Routes API v2 (legacy Directions/Distance Matrix denied on the project).
MySQL `homelab` DB: `roadtrip_route_cache` (write-through; cache hits are
$0) + `roadtrip_usage` ledger (cost + caller key alias, never the raw
key). **Global budget guard**: $50/mo hard cap / $35 warn (one shared
Google key; Google-side budget cap set to match, email alert $35).
Prometheus textfile metrics → Grafana "Roadtrip — Maps API Usage & Spend".
Orchestration skill: `agents-skills/roadtrip-planner` (Skill Hub
registered). Docs: `mcp/servers/roadtrip/README.md`.

## Channel → MCP Exposure Matrix

| MCP Server | CLI | PI | Open WebUI | Siri | n8n | llm.choukalos.com | Portal |
|---|---|---|---|---|---|---|---|
| `mcp_search` | ✅ | ✅ | ✅ | — | ✅ | — | — |
| `mcp_crawl` | ✅ | ✅ | — | — | ✅ | — | — |
| `mcp_knowledge` | ✅ | ✅ | Read | — | Ingest | — | Read |
| `mcp_filesystem_readonly` | ✅ | ✅ | — | — | ✅ | — | — |
| `mcp_stocks` | ❌ | — | — | — | ❌ | — | — |
| `mcp_homelab_status` | ✅ | — | — | — | ✅ | — | — |
| `mcp_media` | ✅ | — | ✅ | — | ✅ | — | — |
| `mcp_vision` | ✅ | ✅ | ✅ | — | — | — | — |
| `mcp_skills` | ✅ | ✅ | ✅ | — | ✅ | — | — |
| `mcp_home` | ✅ | — | — | — | — | — | Read (future) |

---

## Rules

- **Implemented.** All 17 servers run as containers on `ai-net` (13 on SSE
  transport, path `/sse`, port 8000; `mcp_kanban`, `mcp_filebridge`,
  `mcp_office_admin` + `mcp_roadtrip` are the streamable-HTTP exceptions —
  `POST /mcp`, `transport: http`)
  and are registered in `litellm/config.yml` (`mcp_servers`, `transport: sse`).
  **MCP key access — superseded 2026-11-15 (security Phase 2):** the
  2026-08-25 `allow_all_keys: true` decision (every valid key may call every
  tool) no longer applies — the live `config.yml` (verified 2026-11-20) has
  no `allow_all_keys` entries; access is per-key via LiteLLM key access
  groups (default-deny, managed with `./homelab.sh key ...` — a new MCP
  server is invisible to existing keys until granted). `mcp_skills`
  additionally forwards the caller's `Authorization` header
  (`extra_headers: [Authorization]`) for per-user skill attribution.
- MCP servers run as separate containers on Thor (`compose/compose.mcp.yml`).
- The skill runner composes MCP tools into workflows — MCP servers do not know about skills.
- `mcp_code` is deferred to future exploration.
- Qdrant-backed servers must use scoped keys where possible; the documented
  exception is `mcp_knowledge` (global-`m` key + `kb_` prefix code-gate —
  on-the-fly collection creation requires global access, proven 2026-08-29).
  The Qdrant admin key stays OPS-only.
