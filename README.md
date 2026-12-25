# Homelab Setup

Personal homelab focused on:

- Local AI / LLM experimentation
- AI agent harnesses & workflows
- Family knowledge base
- Public web applications
- CI/CD driven self-hosted services
- Privacy-first architecture

## Current state (2026-12-23)

- Documentation cleanup archived the completed fast-video path plan at
  `docs/operations/fast-video-path-plan-archive.md`; the genuinely active
  `mcp_admin_todo.md` and `security_todo.md` plans remain open.
- Media continuity MCP uses the response-safety boundary; the targeted
  `mcp_media` deployment and live read-only gateway validation passed. The
  transcribe mock suite passed 57 checks after correcting its stale HTTP-error
  assertion. Synthetic continuity QA passed technical checks only; visual
  review remains not approved. `fast-video-continuity` is registered and
  enabled in the Skill Hub with its marketplace entry verified; no wholesale
  skill registration was run.
- Security baseline refreshed as root at `2026-12-22T20:56:26Z`; a read-only
  comparison found no current container, timer, or listener drift.
- Security monitoring repairs are implemented and locally verified; see the
  [2026-12-22 closeout record](docs/operations/security-closeout-2026-12-22.md).
  Commit/push and any further production operation remain subject to Chuck's
  authorization.
- Cloudflared and tunnel/ingress work is deferred, tracked by the open
  [quiet-window proposal](proposals/2026-12-22-tier2-cloudflared-quiet-window-update.md);
  no Cloudflare changes were applied.
- Proposal file↔DB drift is `0` with the existing admin-key environment.

## Previous current state (2026-12-15)

- **Harness improvement plan P0–P3 complete** — per-phase dated log in
  `docs/harness/IMPROVEMENT_STATE.md` (authoritative state file; golden suite
  `evals/golden.py`, durable execution traces, reflection upgrades). Remainders
  sit on a trigger-based wait list (e.g. context-diet scoping ~2027-01-12).
- **Gateway callbacks:** CF-524 image guardrail + reasoning-effort guard
  (`homelab_guardrails.cf_guard` / `.reasoning_guard`) and long-term memory
  inject/capture (`homelab_memory_inject.memory_inject`,
  `homelab_memory_capture.memory_capture`) are LIVE in `litellm/config.yml`
  `litellm_settings.callbacks`; the P2-1 telemetry callback
  (`homelab_telemetry.telemetry`) is staged inert — `TELEMETRY_ENABLED`
  defaults false in `compose/compose.ai-core.yml`, lands at the batched
  recreate.
- **LiteLLM context windows synced AND applied** — commit `e566531`
  (2026-12-15, context-sync at apply): studio-inkling-mini 13616 → 105616
  (`max_input_tokens` in `litellm/config.yml`); applied via
  `scripts/litellm-config-apply.sh`.
- **Security monitoring deployed** — Phases 6/10/11 of `security_todo.md`:
  4 active systemd timers (host daily scan, public-surface daily, two weekly
  digests — verified via `systemctl list-timers 'security-*'`); latest daily
  verdict (2026-12-15): 0 anomalies / 1 benign note
  (`/home/chuck/data/security/reports/`).
- **Proposal lifecycle current (drift 0)** — `proposals/README.md` Current
  state (2026-12-13): file↔DB state agrees (45 rows); lifecycle via
  `cli/proposals.sh`.
- **Pi Long Task tool-output convention** — `tmp/pi-long-task/` is excluded
  from the repo-hygiene guard as durable tool output
  (`REPO_HYGIENE_TOOL_OUTPUT` in `scripts/security-scan.conf`, 2026-12-15,
  follow-up to proposal `2026-12-13-repo-tmp-artifact-guard`); `tmp/` is
  gitignored.
- **Stale todos triaged 2026-12-15** — `mcp_admin_todo.md` +
  `security_todo.md` checked against shipped reality; completed items carry
  dated evidence, genuine remainders are listed as kanban-idea candidates in
  each file's "Remaining work (2026-12-15 triage)" section.
  `todo_homebridge.md` retired same day — the Homebridge activity-history
  idea was dropped by chuck (not building; recon/design preserved in git
  history only).

---

# Goals

This setup is designed around a few principles:

1. Keep infrastructure simple and debuggable
2. Separate config from persistent data
3. Keep AI workloads modular
4. Support rapid iteration on AI tooling/apps
5. Keep sensitive/private data local
6. Use Docker Compose instead of Kubernetes
7. Use Cloudflare Tunnel instead of router port forwarding

---

# Machines

## Thor (Ryzen Mini PC)

Primary homelab orchestration/server box.

Runs:
- Docker
- LiteLLM
- Open Web UI
- AI Harness APIs
- Hugo Portal (blog)
- Invest Hub
- Qdrant
- Redis
- Caddy
- Cloudflare Tunnel
- Crawl4AI
- SearXNG
- Presenton (presentation generation)
- Victoria Metrics (Prometheus-compatible metrics collection)
- Grafana (dashboards)
- Plausible (web analytics)

Also runs:
- Bare metal MySQL
- Node Exporter + cAdvisor (host/container metrics)

---

## AI Workstation

Dedicated GPU AI box.

Runs:
- Ollama
- ComfyUI
- CUDA workloads
- Large local models
- Image/video generation

Current GPUs (2026-11-14 — 2nd card added for the media pipeline):
- GPU 0: RTX PRO 5000 72GB — daily LLM (vLLM qwen38)
- GPU 1: RTX PRO 4000 24GB — media pipeline XOR Ollama copywriter (`device_ids: ['1']`)

---

## NAS

Used for:
- Backups
- Media
- Archived source documents
- Long-term storage

Mounted via SMB/CIFS.

---

# Directory Structure

## Config / Source Controlled

```text
/home/chuck/homelab/
```

Contains:
- compose files
- configs
- scripts
- Dockerfiles
- AI harness code
- Caddy config

Safe to commit to GitHub.

---

## Persistent Data

```text
/home/chuck/data/
```

Contains:
- databases
- uploads
- embeddings
- vector stores
- knowledge base data
- application state

NOT committed to GitHub.

---

# Homelab Layout

```text
/home/chuck/homelab/
  compose/
    compose.core.yml
    compose.edge.yml
    compose.portal.yml   # Hugo portal (git-sync + static server), choukalos.com
    compose.ai-core.yml
    compose.mcp.yml          # MCP server containers (10 active)
    compose.skill-runner.yml # Skill orchestration API (port 8091)
    compose.invest-hub.yml
    compose.monitoring.yml
    compose.n8n.yml

  caddy/
    Caddyfile

  cloudflared/

  litellm/
    config.yml

  mkdocs/
    mkdocs.yml

  plausible/
    clickhouse/

  prometheus/
    prometheus.yml          # Victoria Metrics scrape config (Prometheus-compatible)

  mysql-exporter/
    .my.cnf

  skills/                   # Skill runner + skill implementations
    runner/                 # FastAPI orchestration API + chat gateway + scheduler
    siri_ask/               # Quick mobile Q&A
    deep_research/          # Multi-source cited research
    presentation_build/     # Presenton-powered presentations
    demo_workflow/          # Full demo pipeline
    investment_brief/       # Portfolio + market analysis
    morning_brief/          # Daily news summary
    homelab_report/         # Infrastructure health report
    code_review/            # Code quality review
    repo_maintenance/       # Repo hygiene (approval gate)
    siri_chat/              # Enhanced chat with MCP tool access
    presentation_update/    # Update existing presentations
    demo_browse/            # Search/browse demos by keyword
    research_brief/         # Lightweight web research + summarization
    business_analyst/       # NL→SQL data analysis over the family MySQL (mcp_mysql)
    content_writer/         # Multi-format content generation (social/blog/video)
    marketing_strategy/     # Go-To-Market (GTM) strategy generation

  mcp/                      # MCP server implementations
    servers/                # Individual MCP server dirs
    shared/                 # Shared utilities

  scripts/

  homelab.sh

  .env
  .gitignore
  README.md
```

---

# Data Layout

```text
/home/chuck/data/
  ai-kb/
    repo/
    raw/
    processed/
    reports/
    embeddings/

  caddy/
    config/
    data/

  crawl4ai/

  portal/

  grafana/

  litellm/
  litellm-postgres/

  n8n/

  open-webui/

  postgres/

  plausible-db/
  plausible-events-db/

  presenton/

  qdrant/

  redis/

  searxng/

  searxng-valkey/

  victoria-metrics/
```

---

# Knowledge Base Design

The family knowledge base is intentionally LOCAL ONLY.

**v2 (2026-08-29):** the KB is a set of Qdrant `kb_*` collections
(one per domain — `kb_gaming`, `kb_house`, `kb_guitar`, ...), created
on the fly by `mcp_knowledge`. There is no watcher or pipeline: the
LLM is the operator and ingests via `kb_ingest_file` / `kb_add_fact`.

- Source files: `/home/chuck/data/ai-kb/raw/` (canonical drop point);
  `/home/chuck/data/media` and `/home/chuck/workspace` are also
  readable as sources
- Embeddings: 768-dim (nomic via LiteLLM), Cosine distance
- Vision fallback: image/table pages transcribed via `matrix-main`
- Backups: `/home/chuck/data/backups/kb/` (Qdrant snapshots + source
  tarball) via `scripts/backup-kb.sh` — run at phase gates / before KB
  storage changes
- Retired 2026-08-29: legacy `family_kb` collection (384-dim,
  snapshotted + dropped) and the MkDocs family-wiki container

**Digests (document comprehension):** beyond factual retrieval, the KB now
supports **digests** — a structured *model* of a document (rules, formulas,
tables, beats) with source refs, so a downstream task (generate a character,
implement an algorithm, compute scales, analyze a film) runs *from the digest*
and is independently verified. `mcp_knowledge` adds 5 tools (`kb_digest`,
`kb_get_pages`, `kb_digest_store`, `kb_digest_get`, `kb_digest_list`); digests
are stored at `/home/chuck/data/ai-kb/digests/<type>/<slug>.md` + as
`kind=digest` facts in the source doc's KB (semantically searchable via
`kb_search`). The LLM builds them via the `digest` pi skill; applier skills
(`ttrpg`, `digest-book`, `digest-algo`, `digest-music`, `digest-media`) run
tasks from them. Types: `game_system`, `story`, `whitepaper`, `music_theory`,
`media`.

**Status:** all five types are stress-tested end-to-end (harness:
`/home/chuck/workspace/tm_test/run_all.sh`, 5/5 PASS) and one exemplar digest
per type is stored in the KB (`attention_transformer`, `gurps_basic_4e`,
`music_theory_core`, `time_machine`, `peanut_doc`). Every digest carries a
`## Verification` section — the stress test proved a digest can be
confident-but-wrong (the music test caught a real sign error), so verification
of load-bearing claims is mandatory, not optional.

**Extending the digest layer** (add a new type, e.g. `recipe`):
1. Add a template at `agents-skills/digest/references/templates/<type>.md`
   (copy an existing one; keep `Downstream Task` + `Verification` sections).
2. Add an applier skill `digest-<name>` under `agents-skills/` (pi-native,
   no `skill.yml`; frontmatter `name` = dir name, lowercase/hyphens).
3. Write the per-type verification pattern (a script or a grounded re-read)
   and wire it into the tm_test harness.
4. Update the type tables here + in `agents-skills/README.md`, and the
   `digest` skill's type list.

---

# Networking Model

## Networks

Four Docker networks are used:

| Network | Purpose |
|---|---|
| edge-net | Public ingress |
| public-net | Public apps |
| ai-net | AI/private services |
| monitoring-net | Monitoring infra (bridges to public-net for scraping) |

---

# Public Exposure Model

Internet exposure uses:

```text
Internet
  -> Cloudflare
  -> Cloudflare Tunnel
  -> Caddy
  -> Internal services
```

No direct router port forwarding required.

Use API Keys for publically exposing API services along with appropriate request headers.

Generate strong keys via:
openssl rand -hex 32

Request headers via:
X-API-Key: your-secret-key


---

# Reverse Proxy

## Caddy

Caddy acts as:
- internal reverse proxy
- hostname router
- future auth integration point
- internal TLS layer

Config:

```
/home/chuck/homelab/caddy/Caddyfile
```

### Routed Hostnames

| Hostname | Service | Auth |
|---|---|---|
| `choukalos.com` | Hugo Portal (blog) | None |
| `invest.choukalos.com` | Invest Hub (client + API) | None |
| `api.choukalos.com` | Invest Hub backend API | None |
| `siri.choukalos.com` | AI Harness Siri API | `X-API-Key` |
| `llm.choukalos.com` | LiteLLM proxy | `X-API-Key` |
| `plausible.choukalos.com` | Plausible script + API only (admin blocked from internet) | None (script/API); admin via LAN only at `192.168.4.54:8082` |

Grafana is LAN-only (port 3001, SSH tunnel only). Anonymous read-only
(Viewer) access is enabled, and `/` lands on the Homelab Overview dashboard
(`GF_USERS_HOME_PAGE`); see `grafana/dashboards/README.md` for details.

---

# Cloudflare Tunnel Setup

## 1. Create Tunnel

In Cloudflare Dashboard:

```text
Zero Trust
  -> Networks
  -> Tunnels
```

Create a tunnel.

---

## 2. Configure Public Hostnames

Point hostnames to:

```text
Service Type: HTTP
URL: caddy:80
```

Examples:

```text
blog.yourdomain.com
invest.yourdomain.com
ai.yourdomain.com
siri.yourdomain.com
```

---

## 3. Update `.env`

Add:

```bash
CF_TUNNEL_TOKEN=
DOMAIN_NAME=
```

---

## 4. Secure Sensitive Apps

Use:

```text
Cloudflare Zero Trust
  -> Access
  -> Applications
```

Add:
- Google login
- GitHub login
- One-time PIN
- service token auth

Recommended for:
- Open Web UI
- AI APIs
- admin dashboards

---

# AI Architecture

## LiteLLM

LiteLLM acts as:
- model gateway
- OpenAI-compatible endpoint
- model router
- MCP gateway (routes tool calls to standalone MCP server containers)

Clients talk to LiteLLM instead of directly to Ollama.

**Guardrail (2026-12-05):** chat completions with >5 images (or >15 MB
image payload) are rejected with a 400 before any model — Cloudflare's
120 s origin read timeout 524s >5-image turns and poisons the session
(images persist in context, so every later turn 524s too).

**Config changes:** never edit `litellm/config.yml` in place — the proxy
does not hot-reload safely. Use `scripts/litellm-config-apply.sh`
(snapshot → pre-validate → atomic swap → compose force-recreate → verify)
and `scripts/litellm-config-rollback.sh` to restore a backup.
(See `proposals/archive/2026-12-05-tier1-cf524-image-guardrail-live.md`.)

---

## MCP Servers

MCP (Model Context Protocol) servers are **standalone containers**, each with its own isolated Python environment. They run on the `ai-net` Docker network and communicate with the Skill Runner (and LiteLLM) over **SSE** transport (`GET /sse`) — with four streamable-HTTP exceptions (`mcp_kanban`, `mcp_filebridge`, `mcp_office_admin`, `mcp_roadtrip`: `POST /mcp`).

**Seventeen MCP servers are currently deployed** via `compose.mcp.yml` (**161 tools total**, verified 2026-12-06 via LiteLLM `/mcp-rest/tools/list` — `mcp_office_admin` +7 and `mcp_roadtrip` +10 added 2026-12-06; `mcp_media` has since grown to 43 and `mcp_kanban` to 29). `mcp_harness` is additionally staged on the remote-proposals task branch; it is not counted or deployed.

| Server | Backend | Status | Deployed |
|---|---|---|---|
| `mcp_search` | SearXNG | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_knowledge` | Qdrant (kb_* collections) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_crawl` | Crawl4AI | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_filesystem_readonly` | Local filesystem | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_mysql` | MySQL (InvestorHub) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_homelab_status` | Docker API + Victoria Metrics | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_filesystem` | Read/write `/home/chuck/workspace` | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_media` | Media generation via GPU-host media-pipeline + post-gen edit/file movement (trim, freeze, caption, info, upload, download, put, pull) + song transcription (YouTube URL → guitar tab + timestamped lyrics) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_vision` | Image/video analysis via the configured matrix-main vision model (ffmpeg + yt-dlp) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_skills` | Skill-runner gateway (list/run/get skill jobs) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_memory` | Long-term memory (mem0/Qdrant, hybrid BM25+dense search since 2026-11-14) — memory_search, memory_list, memory_remember, memory_get_profile, memory_correct, memory_get_project, memory_explain (M6 G9, 2026-12-12) | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_datahub` | Data-Hub ingest/ETL API (health, ingest_file, load_log, category review loop, dataset registry) — 10 tools | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_sessions` | Skill-runner scoped session endpoints — `sessions_ingest` (verbatim transcript, server-side ≤2 MiB split), `sessions_list`, `sessions_get` (owner-only read-back + citation) — 3 tools | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_harness` | General internal harness namespace; initially four role-scoped proposal tools (`harness_proposals_list/get/create/transition`) | 🧪 Implemented on task branch; not deployed | 🔲 Not yet |
| `mcp_kanban` | LLM task queue + grooming + execution (stateful; Fastify board UI LAN-only at `thor.local:3000`; streamable-HTTP MCP at `POST /mcp`; MySQL `ai_kanban` on Thor; per-key tool scoping chuck=admin / dylan=control) — 29 tools | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_filebridge` | Homelab's single public file edge (pull/push/publish, work-area registry, TTL'd download tokens) — streamable HTTP `POST /mcp` — 5 tools | ✅ Implemented | ✅ Container on `ai-net` |
| `mcp_office_admin` | Read-only personal office assistant — Google Calendar (code done; OAuth consent parked) + mail **CLOSED 2026-12-10: not happening** — all Yahoo third-party access paths dead for chuck's account (no app passwords, basic-auth IMAP discontinued, no individual mail OAuth; forwarding needs paid Yahoo plan — rejected); mail tools stay fail-closed stubs; **chuck-personal access group only — never in family-mcp-full**; state + OAuth token in `/home/chuck/data/ai-admin` (0700, backed up); docs: `mcp/servers/office_admin/README.md` — 7 tools | 🚧 Phase 1 (calendar code done; OAuth consent parked; mail closed) | ✅ Container on `ai-net` (fail-closed stubs) |
| `mcp_roadtrip` | Family road-trip planner — day-split routing honoring per-user mileage/hour limits (mcp_memory), hotels/POIs (Places API New), static map + Apple Maps links; route cache + spend ledger + $50/mo shared-key budget guard (warn $35); MySQL `homelab` DB; Grafana "Roadtrip — Maps API Usage & Spend" dashboard; skill: `agents-skills/roadtrip-planner`; docs: `mcp/servers/roadtrip/README.md` — 10 tools | ✅ Implemented (Phases 1–4) | ✅ Container on `ai-net` |
| `mcp_stocks` | External APIs | 📋 Planned (README stub) | 🔲 Not yet |
| `mcp_home` | Homebridge (Lego) | 📋 Planned (README stub) | 🔲 Not yet |

**`mcp_skills`** (added 2026-08-29) is the cross-client skill gateway: 3 meta-tools
(`list_skills`, `run_skill`, `get_skill_job`) that wrap the skill-runner. It lets any
MCP client list and run the homelab's skills through LiteLLM without exposing
skill-runner. See [Cross-Client Skills](docs/thor_cross_client_skills.md).

**Architecture:**
```
Skill Runner (:8091)  →  LiteLLM /mcp-rest/tools/call  →  mcp_search container
                                                          mcp_knowledge container
                                                          mcp_crawl container
                                                          mcp_filesystem_readonly container
                                                          mcp_mysql container
                                                          mcp_homelab_status container
                                                          mcp_filesystem container
                                                          mcp_media container
                                                          mcp_vision container
                                                          mcp_memory container

LiteLLM (:4000)       →  SSE (GET /sse)  →  same MCP servers (for tool routing)
```

The Skill Runner routes MCP tool calls through LiteLLM's `/mcp-rest/tools/call`
endpoint (since the 2026-09-20 SSE migration — the old direct streamable-http
path was retired; LiteLLM's MCP client speaks SSE). Any MCP client can also
call tools through LiteLLM directly.

Each server has its own directory under `mcp/servers/<name>/` with:
- `server.py` — FastMCP server implementation
- `Dockerfile` — Self-contained Python environment
- `pyproject.toml` — Dependencies
- `README.md` — Tool documentation
- `tests/` — Unit tests

**Why standalone containers:**
- Isolated dependencies — no Franken-venv in LiteLLM
- Independent lifecycle — add/remove/restart without touching LiteLLM
- Portable — deploy to any client's infra
- Scalable — can run on Thor, Matrix, or external hosts

---

## Skill Runner

Custom FastAPI-based AI orchestration layer. Runs on port 8091 via `compose.skill-runner.yml`.

Provides the **chat gateway** (unified Siri/API interface) and the **job lifecycle API**:
```
POST /api/chat                        — Unified chat with intent detection
GET  /api/jobs/{job_id}               — Poll async job status
POST /api/schedule                    — Create a recurring schedule
GET  /api/schedule                    — List all schedules
DELETE /api/schedule/{id}             — Remove a schedule
POST /api/schedule/{id}/run-now       — Trigger a schedule immediately
```

**Job lifecycle API** (direct skill invocation):
```
GET  /skills                          — List skills (name, description, inputs, max_runtime, channels)
POST /skills/{skill_name}             — Launch a skill job (synchronous: blocks until terminal or approval gate)
GET  /skills/jobs/{job_id}            — Get job status (durable: survives restarts)
GET  /skills/jobs/{job_id}/artifact   — Retrieve artifact file
POST /skills/jobs/{job_id}/approve    — Approve a job at an approval gate
POST /skills/jobs/{job_id}/cancel     — Cancel a job
```

**Durable job index (MySQL, 2026-08-29):** job state is backed by MySQL
`homelab.skill_jobs` (not in-memory-only) — jobs survive skill-runner restarts;
a job still `running`/`pending` at restart is marked `interrupted`. Best-effort:
degrades to in-memory-only if MySQL is unreachable. See
[Cross-Client Skills](docs/thor_cross_client_skills.md).

Skills compose MCP tools into controlled agentic workflows. The skill runner calls MCP tools via LiteLLM's `/mcp-rest/tools/call` endpoint (SSE-capable; the old direct streamable-http path was retired with the 2026-09-20 SSE migration).

**Cross-client access:** the `mcp_skills` MCP server (3 meta-tools) wraps this API so
any MCP client can list + run skills through LiteLLM. See
[Cross-Client Skills](docs/thor_cross_client_skills.md).

**Agentic capabilities (Phase 2, 2026-08-31):** three new agent skills turn the
homelab into a self-serve analytics + content + marketing backend — ask a
natural-language data question and get a Markdown report back
(`business_analyst`, NL→SQL over the family MySQL), generate publish-ready
social/blog/video content from live research (`content_writer`), or produce a
full Go-To-Market launch plan (`marketing_strategy`). All three are reachable
from every client (Siri, pi, Claude Code, n8n, CLI) and write Markdown
artifacts to `/home/chuck/data/media/`.

**Built-in scheduler:** A background thread (`scheduler.py`) checks a JSON config file every 60 seconds and dispatches matching scheduled jobs.

### Skills Inventory

| Skill | Tools Used | Approval Gate | Channels | Description |
|---|---|---|---|---|
| `siri_ask` | model_chat | No | Siri | Quick mobile Q&A, safe status lookups (30s timeout) |
| `deep_research` | mcp_search, mcp_knowledge, mcp_crawl | No | Siri, CLI, Pi | Multi-source cited markdown reports |
| `presentation_build` | model_chat + Presenton API | No | Siri, CLI, Pi | Slide deck generation via Presenton |
| `demo_workflow` | model_chat | No | CLI, Pi, n8n | Full 8-phase demo pipeline (research→build→verify) |
| `investment_brief` | mcp_mysql, mcp_search | No | CLI, Pi, n8n | Portfolio status, dividend highlights, market news |
| `morning_brief` | mcp_search | No | CLI, Pi, n8n | Daily news summary across interest topics |
| `homelab_report` | mcp_homelab_status | No | CLI, Pi, n8n | Infrastructure health report (containers, system) |
| `code_review` | — | No | CLI, Pi, n8n | Code quality review |
| `repo_maintenance` | — | **Yes** | CLI, Pi, n8n | Repository health, cleanup |
| `siri_chat` | mcp_search, mcp_knowledge, mcp_homelab_status | No | Siri | Enhanced chat with MCP tool access |
| `presentation_update` | model_chat + Presenton API | No | Siri | Update existing presentations (tone, content, etc.) |
| `demo_browse` | Local filesystem | No | Siri | Search/browse demos by keyword in `/home/chuck/data/media/demos/` |
| `research_brief` | mcp_search | No | Siri | Lightweight web research with summarization (faster than deep_research) |
| `list-demos` | Local filesystem | No | Siri, CLI | List all demos with accessible URLs |
| `list-presentations` | Presenton API | No | Siri, CLI | List presentations with view/edit URLs |
| `list-images` | Local filesystem | No | Siri, CLI | List generated images with accessible URLs |
| `business_analyst` | mcp_mysql | No | CLI, Pi, n8n, Siri | NL→SQL data analysis + Markdown report + Grafana suggestions (Phase 2, 2026-08-31) |
| `content_writer` | mcp_search | No | CLI, Pi, n8n, Siri | Multi-format content (social/blog/video) from research (Phase 2, 2026-08-31) |
| `marketing_strategy` | mcp_search | No | CLI, Pi, n8n, Siri | GTM strategy generation — TAM/SAM/SOM, 30/60/90 plan (Phase 2, 2026-08-31) |

Skills with **approval gates** (`repo_maintenance`) pause at `awaiting_approval` until explicitly approved via the API.

---

## Open Web UI

Primary family/local AI chat interface.

Connected to LiteLLM.

---

## AI Services

| Service | Purpose | Status |
|---|---|---|
| LiteLLM | Model gateway + MCP gateway | ✅ Running |
| MCP servers | Reusable tool providers (standalone containers) | ✅ 17 deployed (161 tools) |
| Skill runner | Agentic workflow orchestration + chat gateway + scheduler | ✅ Running (:8091) |
| AI Harness (legacy) | Siri/CarPlay gateway, Celery workers | ✅ Decommissioned 2026-08-25 (replaced by skill runner) |
| Open Web UI | Family/local AI chat interface | ✅ Removed 2026-11-15 (unused; data backed up) |
| Qdrant | Vector DB for knowledge base | ✅ Running |
| SearXNG | Privacy-first web search | ✅ Running |
| Crawl4AI | Web page extraction | ✅ Running |
| Redis | Queues/cache (Celery broker) | ✅ Running |
| Presenton | Presentation generation | ✅ Running |
| Victoria Metrics | Prometheus-compatible metrics | ✅ Running |
| Grafana | Dashboard visualization | ✅ Running (LAN) |
| Plausible | Privacy-first web analytics | ✅ Running |

---

# Siri / Mobile Access

Two pathways coexist:

**1. Skill Runner (current public path):**
```
iPhone Shortcut  →  Cloudflare Tunnel  →  Caddy  →  Skill Runner (:8091)  →  MCP servers / LiteLLM
```
Endpoint: `POST https://siri.choukalos.com/api/chat`
Auth: `X-API-Key` header (`LITELLM_KEY_CHUCK` or `LITELLM_KEY_DYLAN` from `.env`)

Intent routing in `_detect_intent()` auto-detects from the user's `text`:
- **chat** — General Q&A via `siri_chat` skill
- **deep-research** — Multi-source deep research (~180s)
- **research-brief** — Lightweight web research (~30-60s)
- **build-presentation** — Create a new presentation deck
- **update-presentation** — Update an existing presentation (tone, content)
- **find-demos** / **list-demos** — Browse/search demos
- **list-presentations** — List existing presentations
- **list-images** — List generated images with accessible URLs
- **media-generate** — Generate an image via `mcp_media.media_generate_image` (GPU-host media-pipeline) + `media_fetch`
- **song-transcribe** — Transcribe a song (YouTube URL / media URL / local file) into a guitar tab + timestamped lyrics via `mcp_media.media_transcribe_song` (GPU-host `/transcribe`: DSP note events + chords + key/BPM, whisper lyrics, LLM polish) + `media_fetch`/`media_pull`; chord/key/fingering options: transpose (`transpose_semitones` / `target_key`), `chord_style` (as_detected/triads/power), `capo` suggestion, per-chord `shape_hints`; `media_render_tab_pdf` renders the job into a styled PDF song sheet (deterministic, in the MCP server — no local docker needed; **chord fingering grid + a measure-aligned SCORE (vocals + rhythm + solo lanes)** so you can sing & play at once with a friend — the solo lane shows where the solo falls against the singing); publishable to the blog (`publish_file` → `https://choukalos.com/files/tabs/`)
- **business-analyst** — NL→SQL data analysis over the family MySQL (~300s; returns a Markdown report + Grafana suggestions)
- **content-writer** — Multi-format content generation (social/blog/video, ~480s)
- **marketing-strategy** — Go-To-Market (GTM) strategy generation (~300s)

### Media Generation (Image)

The `media-generate` intent dispatches directly to the `mcp_media` MCP server
(GPU-host media-pipeline on Matrix) without spawning a background skill job.
It calls `media_generate_image` (blocks until the GPU job finishes, ~30–60 sec
plus any queue wait), then `media_fetch` to download the result to
`/home/chuck/data/media/generated/pipeline/` and serves it via the media URL.

**Keywords that trigger it:** `generate image`, `create image`, `make image`,
`create media`, `media generate`, `generate media`, `image generate`

**Example:**
```bash
curl -s -X POST https://siri.choukalos.com/api/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $LITELLM_KEY_CHUCK" \
  -d '{"text": "generate image of a geometric abstract logo"}'
```

**Response:**
```json
{
  "speak": "I've generated an image. View it at https://siri.choukalos.com/media/files/generated/pipeline/mp_a1b2c3d4e5f6_00001_.png",
  "display": "Image generated from prompt: generate image of a geometric abstract logo",
  "job_id": "abc123",
  "media": "/home/chuck/data/media/generated/pipeline/mp_a1b2c3d4e5f6_00001_.png",
  "data": {
    "skill": "mcp_media",
    "intent": "media-generate",
    "image_url": "https://siri.choukalos.com/media/files/generated/pipeline/mp_a1b2c3d4e5f6_00001_.png"
  }
}
```

**Generated images** are saved to `/home/chuck/data/media/generated/pipeline/` as PNG files (named `mp_{job_id}_{seq}.png`).
The response includes accessible URLs — `image_url` is a public URL that can be
viewed directly in a browser or embedded in markdown.

Requires the `mcp_media` container to be running on `ai-net`.
Prerequisite: the media-pipeline must be running on the AI Workstation (Matrix, port 8189).

### Media URL Structure

All generated assets are served through a single route proxied by Caddy:

| Path | Local directory | Accessible URL (public) | Accessible URL (LAN) |
|---|---|---|---|
| `/media/files/*` | `/home/chuck/data/media/*` | `https://siri.choukalos.com/media/files/generated/img.png` | `http://192.168.4.54:8091/media/files/generated/img.png` |

Subdirectories:
- **`generated/`** — images from `media-generate` (GPU-host media-pipeline; under `generated/pipeline/`)
- **`demos/`** — demo HTML files from `demo_workflow` / `demo_browse`
- **`images/`** — static images
- **`presentations/`** — PPTX exports (downloadable, not the Presenton web portal)

### Listing Intents

Three listing intents scan local files/Presenton and return accessible URLs:

| Intent | Source | What it lists |
|---|---|---|
| `list-images` | `/media/generated/`, `/media/images/` | Generated images with view URLs |
| `list-demos` | `/media/demos/` | Demo HTML files with view URLs |
| `list-presentations` | Presenton API (`/api/v1/ppt/presentation/all`) | Presentations with view/edit URLs |

All listing intents dispatch asynchronously. The CLI polls for results.

**CLI usage:**
```bash
# List all generated images
./cli/run-skill.sh list-images

# Filter by keyword
./cli/run-skill.sh list-images sunset

# List demos (all or by keyword)
./cli/run-skill.sh list-demos
./cli/run-skill.sh list-demos taskflow

# List presentations
./cli/run-skill.sh list-presentations

# Use public endpoint (--public proxies through siri.choukalos.com)
./cli/run-skill.sh --public list-images
```

Presentations use a separate web portal: `https://siri.choukalos.com/presentations/{id}` → Presenton

### Listing Images

The `list-images` intent scans `/media/generated/` and `/media/images/` and
returns each image with accessible URLs:

```bash
./cli/run-skill.sh list-images                    # list all images
./cli/run-skill.sh list-images "sunset"           # filter by keyword
./cli/run-skill.sh --public list-images "rose"    # public endpoint
```

**Response** includes per-image `view_url` (public) and `view_url_lan` (LAN):
```json
{
  "speak": "I found 15 images.",
  "display": "Found 15 images:\n- a sunset (2.0MB, generated, 2026-07-08T10:30:00+00:00)\n...",
  "data": {
    "count": 15,
    "images": [
      {
        "name": "a sunset",
        "filename": "gen_a sunset.png",
        "directory": "generated",
        "size_human": "2.0MB",
        "view_url": "https://siri.choukalos.com/media/files/generated/gen_a sunset.png",
        "view_url_lan": "http://192.168.4.54:8091/media/files/generated/gen_a sunset.png"
      }
    ]
  }
}
```

**2. Siri/Mobile Access (Skill Runner):**
```
iPhone Shortcut  →  Cloudflare Tunnel  →  Caddy  →  Skill Runner (:8091)  →  LiteLLM / MCP
```

The legacy AI Harness (`ai-harness/`) has been **decommissioned** (replaced by Skill Runner).
Source code archived as `ai-harness-decommissioned/`.

See [README_SIRI.md](README_SIRI.md) for full Siri API reference and Shortcut configuration.

---

# Compose File Structure

## compose.core.yml

Shared infrastructure:
- Caddy
- Docker networks

---

## compose.edge.yml

Public ingress:
- Cloudflare Tunnel

---

## compose.portal.yml

Public Hugo portal (blog): git-sync pulls the `deploy` branch of the
homelab-blog repo into /home/chuck/data/portal/git (atomic `current`
symlink); the portal container (stdlib-only static server) serves the
site, the /files/ public drop zone, and /status/ runtime artifacts.
Replaced the Ghost stack 2026-08-28 (see blog-todo.md).

Rarely changes.

---

## compose.ai-core.yml

AI infrastructure (separate Docker Compose project `ai-core`):
- LiteLLM
- Open Web UI
- Qdrant
- Redis
- SearXNG
- Crawl4AI

Rarely changes. Services communicate via the shared `ai-net` network.

---

## compose.mcp.yml

MCP server containers (separate Docker Compose project `ai-mcp`):
- `mcp_search` — Web search via SearXNG
- `mcp_knowledge` — Family KB (Qdrant kb_* collections): ingest, search, correct, forget, backup
- `mcp_crawl` — Web page extraction via Crawl4AI
- `mcp_filesystem_readonly` — Read-only filesystem access
- `mcp_mysql` — Database queries via MySQL (InvestorHub): read-only SELECTs, NL-to-SQL with full schema intelligence (join graph, curated domain hints, data samples)
- `mcp_homelab_status` — Infrastructure health (Docker API + Victoria Metrics)
- `mcp_filesystem` — Read/write filesystem access (scoped to `/home/chuck/workspace`)
- `mcp_media` — Media generation via the GPU-host media-pipeline on Matrix (storyboard, image gen/edit, I2V shots, TTS, music, SFX, upscale, assemble, fetch) + song transcription (`media_transcribe_song`: YouTube URL → guitar tab + timestamped lyrics, with transpose / target key / chord style / capo / shape-hint options)
- `mcp_vision` — Image/video analysis via the configured matrix-main vision model (ffmpeg + yt-dlp)
- `mcp_skills` — Cross-client skill gateway: 3 meta-tools (list_skills, run_skill, get_skill_job) wrapping the skill-runner; forwards the caller's LiteLLM key for per-user attribution
- `mcp_harness` — Staged internal harness namespace; initially four caller-scoped proposal tools. Not deployed; see `docs/harness/MCP_HARNESS_PROPOSALS.md`.

All run on `ai-net`. Accessed by the skill runner (via LiteLLM `/mcp-rest`) and any MCP client over SSE.

---

## compose.skill-runner.yml

Skill orchestration API (separate Docker Compose project `ai-skill-runner`):
- FastAPI server on port 8091
- Skills directory mounted read-only (live edits without rebuild)
- Artifacts written to `/home/chuck/data/media/`
- Logs written to `/home/chuck/homelab/logs/skill_runner/`

Talks to LiteLLM for LLM generation and MCP servers directly for tool calls.

---

## compose.invest-hub.yml

Investment tooling stack.

### Architecture

```
Browser (invest.choukalos.com)
  -> Caddy (route /api/* -> invest-hub-server:4000)
  -> Caddy (route /*    -> invest-hub-client:80)
```

All requests stay same-origin on `invest.choukalos.com` — no CORS issues.
Caddy proxies `/api/*` directly to the backend; everything else goes to the
React client.

### Key notes

- **Server** (`invest-hub-server`): Node/Express + Prisma + MySQL on Thor
- **Client** (`invest-hub-client`): React/Vite served via nginx, `VITE_API_BASE_URL=/api` (relative)
- **MySQL** accessed via `extra_hosts: "thor.local:192.168.4.54"` (see MySQL section)
- **Prisma client** is regenerated in the entrypoint (`npx prisma generate`) before DB operations
- **Cron job**: runs `updateAllActiveSymbols()` at 1 AM Mon–Sat
- **Docker image** pins Prisma to v6 (not v7) to avoid `url` config deprecation

CI/CD driven.  
Frequently iterated.

---

## compose.monitoring.yml

Monitoring infrastructure:
- Node Exporter (host-level metrics)
- cAdvisor (container-level metrics)
- Victoria Metrics (Prometheus-compatible metrics collection, scrapes local + remote hosts)
- Grafana (dashboard visualization, LAN-only via port 3001)
- Plausible + Postgres + ClickHouse (web analytics)
- MySQL Exporter (bare-metal MySQL monitoring)

Shares `public-net` with apps so Victoria Metrics can scrape `/metrics` endpoints.

**Scraped remote targets (Matrix, 192.168.4.55):** node-exporter :9100,
dcgm-exporter :9400 (GPU power/util/VRAM — live since the 2026-09-09 DCGM
fix), vLLM :8000 (LLM engine tokens/latency, operational), media-pipeline
:8189 (per-user media work meter: jobs, work units, cost $, real storyboard
tokens). Scrape config: `prometheus/prometheus.yml` (hot-reloads in 30 s).

**Key dashboards (Grafana, file-provisioned from `grafana/dashboards/`):**
- **AI Work & Spend** (`/d/ai-work-spend`) — per-user AI cost: LLM spend
  (LiteLLM), media pipeline cost (work-unit pricing), total work $ = LLM +
  media (no double count — storyboard LLM is inside the LiteLLM figure),
  GPU $ & payback (measured DCGM power), pipeline operational. Generator:
  `grafana/dashboards/gen_ai_work_spend.py`. Full metric reference:
  `METRICS.md` ("Media Work Metering (v2)").
- LLM/GPU Monitor, DCGM, Homelab Overview (incl. "GPU Investment ROI"),
  Key Usage (per-user LiteLLM spend).

Admin UI for Plausible is LAN-only at `192.168.4.54:8082`.

---

## compose.n8n.yml

Optional workflow experimentation.

Kept separate intentionally.

---

# Running Services

Primary control script:

```bash
/home/chuck/homelab/homelab.sh
```

Examples:

```bash
# Bring up the full AI stack (core + MCP servers + skill runner) or take it down
./homelab.sh up ai
./homelab.sh down ai

# Rebuild only core AI services
./homelab.sh rebuild ai-only

# Manage MCP servers independently
./homelab.sh up mcp-only
./homelab.sh rebuild mcp-only

# Manage skill runner independently
./homelab.sh up skill-only
./homelab.sh rebuild skill-only

# Manage monitoring stack
./homelab.sh up monitoring
./homelab.sh restart monitoring

# Manage other stacks
./homelab.sh restart invest
./homelab.sh up public
./homelab.sh logs ai -f
./homelab.sh ps all

# Manage all stacks at once
./homelab.sh up all         # everything except n8n
./homelab.sh up all-n8n     # everything including n8n

# LiteLLM key management
./homelab.sh key list
./homelab.sh key info <user>
./homelab.sh key add <user> [--budget 10]
```

**Important:** The `ai` stack comprises **three** separate Docker Compose projects:
`ai-core` (litellm, open-webui, qdrant, redis, searxng, etc.), `ai-mcp` (MCP servers),
and `ai-skill-runner` (skill runner). Rebuilding `mcp-only` or `skill-only` will **not**
restart litellm or other ai-core services — your LLM connection stays alive.

---

# CI/CD Philosophy

## Stable Infrastructure

Manually managed:
- Caddy
- Cloudflare Tunnel
- Hugo Portal (blog)
- databases
- Redis
- Qdrant

---

## Fast-Changing Apps

GitHub Actions:
- build images
- push to GHCR
- deploy via Docker Compose pull/restart

Examples:
- Invest Hub
- AI Harness

---

# MySQL

MySQL runs bare metal on Thor.

Containers access MySQL via:

```text
thor.local:3306
```

Compose files that need MySQL add both host entries:

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
  - "thor.local:192.168.4.54"
```

Using `thor.local` (resolved via `extra_hosts`) is preferred over
`host.docker.internal` because it gives a stable hostname that works
consistently across Alpine-based containers (e.g. invest-hub-server).

The `DATABASE_URL` is set in `.env` with the resolved host:

```bash
DATABASE_URL=mysql://investor:***@thor.local:3306/investorhub
```

---

# Security Philosophy

## Public Exposure

Only expose:
- Hugo Portal (blog)
- Siri endpoint
- Invest Hub
- specific AI APIs if needed

Never expose:
- Redis
- Qdrant
- internal dashboards
- admin APIs
- raw Ollama endpoints

---

## Secrets

Secrets stored in:

```text
/home/chuck/homelab/.env
```

Never committed to GitHub.

---

# Backups

Backups run automatically to the **Lego** NAS (`//lego.local/backup`, mounted at
`/mnt/lego`) and are organized per-host under `backup/<hostname>/` (this host:
`backup/thor/`). Retention is capped at **2 weeks** (14 daily + 2 weekly runs).
The full design, data classification, and recovery runbook live in
[`docs/backup-audit-2026-09-26.md`](docs/backup-audit-2026-09-26.md).

## What's backed up

| Scope | Cadence | Items |
|---|---|---|
| **Daily** | 03:00 | Qdrant (15 collections), `.env`, ai-kb mirror |
| **Weekly** | Sun 04:00 | MySQL (`homelab`, `investorhub`), LiteLLM Postgres, Plausible DB, ClickHouse, Open Web UI DB, Grafana `grafana.db`, mem0, n8n, Presenton, misc (portal/blog/git), dotfiles, homelab git bundle, + mirrors (ai-kb, media, documents, Victoria Metrics) |

Critical items covered: MySQL, ai-kb, homelab-blog (via git bundle + mirror),
Open Web UI, Qdrant, LiteLLM Postgres, Plausible + ClickHouse, Victoria Metrics,
Grafana, and the homelab repo itself.

## When it runs

Two systemd timers (installed by `scripts/backup-install-timers.sh`):

```text
backup-nas-daily.timer    *-*-* 03:00:00     (daily scope)
backup-nas-weekly.timer   Sun *-*-* 04:00:00 (weekly scope)
```

Both are `Persistent=true` — if the host is off at the scheduled time, the run
fires on next boot instead of skipping. Check them with:

```bash
systemctl list-timers 'backup-nas-*' --all
```

## Manual runs

```bash
# Run a scope now (dry-run first to preview)
scripts/backup-nas.sh daily --dry-run
scripts/backup-nas.sh daily
scripts/backup-nas.sh weekly

# A labeled one-off snapshot (never auto-pruned)
scripts/backup-nas.sh one-off "pre-upgrade"

# Or trigger via systemd instead of the script directly
sudo systemctl start backup-nas-daily.service
journalctl -u backup-nas-daily.service -n 50
```

## Restore

`scripts/backup-restore.sh` is **dry-run by default** — add `--yes` to apply.

```bash
# List available runs + items
scripts/backup-restore.sh --list
scripts/backup-restore.sh --list --items

# Restore one item (e.g. .env, a Qdrant collection, a MySQL dump)
scripts/backup-restore.sh --item env
scripts/backup-restore.sh --item qdrant/kb_homelab --yes
scripts/backup-restore.sh --item mysql/homelab --test   # load into a throwaway MySQL

# Full recovery: stage every item into a target dir + a RUNBOOK.md
scripts/backup-restore.sh --full --target /tmp/restore --yes
```

Every restored artifact is sha256-verified against the run's manifest before use.
Restore activity is logged to `backup/<host>/restore-log/` on the NAS.

## Scripts

| Script | Purpose |
|---|---|
| `scripts/backup-setup.sh` | one-time root setup (mount, fstab, sudoers) |
| `scripts/backup-install-timers.sh` | install + enable the systemd timers |
| `scripts/backup-nas.sh` | the backup engine (daily/weekly/one-off) |
| `scripts/backup-restore.sh` | partial + full recovery |
| `scripts/backup-verify.sh` | disposable restore tests |
| `scripts/backup-lib.sh` | shared helpers |
| `scripts/backup-hosts/<host>.json` | per-host config (items, retention, mount) |

Backups are **not encrypted** (the NAS is a private, same-trust-domain copy).
The chain continues downstream: **Thor/Matrix → Lego → Athena → USB drives** +
a fire-safe for critical files.

---

# Future Expansion

Potential future additions:
- Home automation MCP server (`mcp_home`, Homebridge/Lego — read-only)
- Code MCP server (repo listing, git operations)
- `mcp_stocks` MCP server (external market-data APIs)
- Google Analytics / Amplitude integration for `business_analyst`
- More skill implementations (`code_review`, `repo_maintenance` — currently TODO placeholders)
- Consider a faster model (e.g. `studio-inkling-mini`) for the slower
  content/GTM skills — historical 2026-08 note: `matrix-coder` was slow
  (~110s/call) and intermittently returned `content: None`; re-measure the
  current `matrix-main` path before acting
- CI/CD for MCP servers and skills
- Remote client deployment patterns

---

# Philosophy

This homelab intentionally avoids:
- Kubernetes
- over-engineering
- excessive cloud dependencies

Goals:
- understandable
- reproducible
- hackable
- privacy-first
- AI-native
- easy to debug


