# Thor Validation Log

> Phase 0 — Read-Only Backup and Discovery
> Date: 2026-07-03

---

## Docker State

### Containers (28 running)

| Container | Image | Ports | Network(s) | Role |
|---|---|---|---|---|
| litellm-proxy | ghcr.io/berriai/litellm:main-latest | 4000→4000 | ai-net | AI model gateway |
| open-webui | ghcr.io/open-webui/open-webui:main | 3000→8080 | ai-net | Chat UI |
| qdrant | qdrant/qdrant:latest | 6333→6333 | ai-net | Vector DB |
| ai-redis | redis:7-alpine | 6379 (internal) | ai-net | Task broker / cache |
| searxng | searxng/searxng:latest | 8088→8080 | ai-net | Search engine |
| searxng-valkey | valkey/valkey:9-alpine | 6379 (internal) | ai-net | SearXNG cache |
| crawl4ai | unclecode/crawl4ai:latest | 11235→11235 | ai-net | Web crawler |
| family-wiki | squidfunk/mkdocs-material:latest | 8011→8000 | ai-net | Family wiki |
| presenton | ghcr.io/presenton/presenton:latest | 5000→80 | ai-net | Presentation tool |
| litellm-db | postgres:16-alpine | 5432 (internal) | ai-net | LiteLLM metadata |
| ai-harness | home-ai-harness:local | 192.168.4.54:8090→8090 | ai-net, public-net | AI orchestrator |
| ai-harness-worker-1 | home-ai-harness:local | (internal) | ai-net | Celery worker |
| ai-harness-worker-2 | home-ai-harness:local | (internal) | ai-net | Celery worker |
| ai-harness-beat | home-ai-harness:local | (internal) | ai-net | Celery beat scheduler |
| ai-kb-watcher | home-ai-harness:local | (internal) | ai-net | KB file watcher |
| caddy | caddy:2 | 80, 443/tcp+udp | edge-net, public-net, ai-net | Reverse proxy |
| cloudflared | cloudflare/cloudflared:latest | (internal) | edge-net | Cloudflare tunnel |
| ghost-blog | ghost:5-alpine | 2368 (internal) | public-net | Blog |
| invest-hub-server | invest-hub-server:latest | 4000 (internal) | public-net | Invest Hub API |
| invest-hub-client | invest-hub-client:latest | 80 (internal) | public-net | Invest Hub UI |
| github-runner | myoung34/github-runner:latest | (internal) | public-net | GitHub Actions runner |
| node-exporter | prom/node-exporter:latest | 9100→9100 | monitoring-net | Host metrics |
| cadvisor | gcr.io/cadvisor/cadvisor:latest | 8081→8080 | monitoring-net | Container metrics |
| victoria-metrics | victoriametrics/victoria-metrics:latest | 9090→8428, 9091→8429 | monitoring-net, public-net | Metrics backend |
| grafana | grafana/grafana:latest | 3001→3000 | monitoring-net | Dashboards |
| plausible | ghcr.io/plausible/community-edition:v3.2.0 | 8082→8000 | monitoring-net, public-net | Analytics |
| plausible-db | postgres:16-alpine | 5432 (internal) | monitoring-net | Plausible DB |
| plausible-events-db | clickhouse/clickhouse-server:24.12-alpine | 8123, 9000, 9009 (internal) | monitoring-net | Plausible events |

### Compose Projects (6 active)

| Project | Config File(s) | Services |
|---|---|---|
| ai-core | compose/compose.ai-core.yml | litellm, open-webui, qdrant, ai-redis, searxng, searxng-valkey, crawl4ai, family-wiki, presenton, litellm-db |
| ai-harness | compose/compose.ai-harness.yml | ai-harness (uvicorn), worker-1, worker-2, beat, kb-watcher |
| homelab | compose/compose.core.yml + compose/compose.edge.yml | caddy, cloudflared |
| homelab-ghost | compose/compose.ghost.yml | ghost-blog |
| homelab-invest | compose/compose.invest-hub.yml | github-runner, invest-hub-server, invest-hub-client |
| monitoring | compose/compose.monitoring.yml | node-exporter, cadvisor, victoria-metrics, grafana, plausible, plausible-db, plausible-events-db |

*Note: compose.n8n.yml exists but n8n is not running.*

### Networks (4 used)

| Network | Driver | Used By |
|---|---|---|
| ai-net | bridge | ai-core, ai-harness, homelab |
| edge-net | bridge | homelab (caddy, cloudflared) |
| public-net | bridge | ai-harness, homelab, homelab-ghost, homelab-invest, monitoring |
| monitoring_monitoring-net | bridge | monitoring |

### Data Volumes (persistent paths)

| Path | Used By |
|---|---|
| /home/chuck/data/litellm-postgres/ | LiteLLM metadata DB |
| /home/chuck/data/litellm/ | LiteLLM data |
| /home/chuck/data/open-webui/ | Open WebUI data |
| /home/chuck/data/qdrant/ | Qdrant vector storage |
| /home/chuck/data/redis/ | Redis data |
| /home/chuck/data/searxng/ | SearXNG cache |
| /home/chuck/data/searxng-valkey/ | SearXNG valkey |
| /home/chuck/data/crawl4ai/ | Crawl4AI data |
| /home/chuck/data/ai-kb/ | Knowledge base (repo, raw, processed, failed) |
| /home/chuck/data/media/ | Skill/creative output |
| /home/chuck/data/presenton/ | Presenton storage |
| /home/chuck/data/caddy/ | Caddy data/config |
| /home/chuck/data/grafana/ | Grafana storage |
| /home/chuck/data/victoria-metrics/ | Victoria Metrics storage |
| /home/chuck/data/ghost/ | Ghost content |
| /home/chuck/data/plausible-db/ | Plausible PostgreSQL |
| /home/chuck/data/plausible-events-db/ | Plausible ClickHouse |
| /home/chuck/data/plausible-events-logs/ | Plausible ClickHouse logs |
| /home/chuck/data/invest-hub-runner/ | GitHub runner data |
| /home/chuck/workspace/ | Workspace (mounted RW in harness) |

---

## Compose Files

### compose.ai-core.yml
- **Networks:** ai-net (external)
- **10 services** — the full AI stack
- LiteLLM: `ghcr.io/berriai/litellm:main-latest`, config from `../litellm/config.yml` (ro), extra_hosts for matrix and macstudio
- Open WebUI: `ghcr.io/open-webui/open-webui:main`, connects to litellm:4000 as OpenAI backend, ComfyUI on matrix:8188, harness at ai-harness:8090
- Qdrant, Redis, SearXNG (+valkey), Crawl4AI, family-wiki, presenton all on ai-net
- Presenton: auth-enabled (user: presenton), LLM via litellm-proxy, searxng for search, image generation disabled

### compose.ai-harness.yml
- **Networks:** ai-net + public-net (external)
- **5 services** — uvicorn main + 2 celery workers + beat scheduler + kb-watcher
- Port binding: `${THOR_IP}:8090` → 192.168.4.54:8090 (LAN-only)
- env_file: `../.env`
- Environment: LITELLM, SEARXNG, CRAWL4AI, QDRANT, REDIS, MATRIX/COMFY, MEDIA_OUTPUT_DIR, INTERNAL/PUBLIC_BASE_URL, HARNESS/SIRI_API_KEY, WORKSPACE, PRESENTON, MYSQL
- Volumes: /data/ai-kb, /data/media, /workspace
- Workers: celery concurrency=4 each; beat: redbeat scheduler max-interval=5
- KB watcher: `python family_kb_watch.py`, embed model BAAI/bge-small-en-v1.5

### compose.core.yml
- **Networks:** defines edge-net, public-net, ai-net
- **1 service:** Caddy with Caddyfile mount (ro), data/config volumes
- Ports: 80, 443 (tcp+udp)

### compose.edge.yml
- **1 service:** cloudflared with `tunnel --no-autoupdate run`, TUNNEL_TOKEN from env
- Depends on caddy

### compose.ghost.yml
- **1 service:** ghost:5-alpine, MySQL on host.docker.internal, env_file from ../.env

### compose.invest-hub.yml
- **3 services:** github-runner, invest-hub-server, invest-hub-client
- All on public-net
- github-runner mounts docker.sock and compose dir for self-management

### compose.monitoring.yml
- **7 services:** node-exporter, cadvisor, victoria-metrics, grafana, plausible, plausible-db, plausible-events-db
- Networks: monitoring_monitoring-net + public-net
- victoria-metrics: prometheus.yml mount, 1y retention, extra_hosts for matrix and athena
- grafana: provisioning + dashboards mounts, sign-up disabled
- plausible: registration disabled, clickhouse for events, postgres for app data
- *mysql-exporter commented out* (config parsing issue with v0.15.1+)

### compose.n8n.yml (NOT RUNNING)
- Exists but not part of any active compose project

---

## LiteLLM Config

**File:** `litellm/config.yml`

### Model Definitions (4)

| model_name | Backend | Model | api_base |
|---|---|---|---|
| studio-gemma4-4b | openai/gemma-4b (LM Studio) | Gemma 4B | http://macstudio:1234/v1 |
| matrix-coder | openai/qwen36-27b (vLLM) | Qwen3.6 27B | http://matrix:8000/v1 |
| matrix-gemma4-moe | ollama/gemma4:26b (Ollama) | Gemma4 26B MoE | http://matrix:11434 |
| embeddings | ollama/nomic-embed-text (Ollama) | Nomic Embed | http://matrix:11434 |

### General Settings

| Setting | Value |
|---|---|
| master_key | os.environ/LITELLM_MASTER_KEY |
| database_url | os.environ/LITELLM_DATABASE_URL |
| set_verbose | true |
| debug_level | WARNING |

### Callbacks
- prometheus (for Victoria Metrics scraping)

### Observations
- **No model aliases defined** — clients must use raw `model_name` values
- **No per-key restrictions** — key-level model allowlists not configured
- **No MCP tool configuration**
- **No team configuration**
- Nominal pricing for budget tracking ($0.000001/token chat, $0.0000001/token embeddings)

---

## AI Harness Structure

**Location:** `ai-harness/`

### Top-level files

| File | Purpose |
|---|---|
| app.py | FastAPI main entry point |
| Dockerfile | Build image home-ai-harness:local |
| requirements.txt | Python dependencies |
| family_kb_watch.py | KB watcher entry point |
| architecture.md | Architecture overview |
| STRATEGY.md | Strategy documentation |
| TOOLING_IDEAS.md | Tooling exploration notes |
| README.md | Project documentation |

### Modules

| Module | Sub-modules | Purpose |
|---|---|---|
| **infra/** | core/, scheduler/, tasks/, workflows/ | Celery, redbeat, task definitions, workflow orchestration |
| **apps/** | demo_workflow/, pm_demo/ | Demo/example workflows |
| **channels/** | openwebui/, siri/ | Channel-specific integrations |
| **research/** | deep_research/, market_research/, web_search/ | Research pipelines |
| **knowledge/** | family_kb/ | Knowledge base operations |
| **creative/** | charts/, layout/, presentation/ | Creative generation tools |
| **media/** | comfy_client.py, filename_util.py, router.py, schemas.py, workflows/ | ComfyUI client, media processing |
| **filetools/** | router.py, schemas.py, service.py, README.md | File operations |

### Public Endpoints (via Caddy → siri.choukalos.com)

| Path | Auth | Purpose |
|---|---|---|
| /health | None | Health check |
| /siri/* | X-API-Key: SIRI_API_KEY | Siri actions |
| /media/files/* | None | Media file retrieval |

---

## Caddy Configuration

**File:** `caddy/Caddyfile`

### Global
- `auto_https off` (Cloudflare handles TLS termination)
- Gzip encoding
- Security headers: X-Content-Type-Options, X-Frame-Options, Referrer-Policy

### Routes

| Host | Path | Backend | Auth |
|---|---|---|---|
| www.choukalos.com | all | → redirect to choukalos.com | — |
| choukalos.com | all | ghost-blog:2368 | None (public) |
| invest.choukalos.com | /api/* | invest-hub-server:4000 | None (public) |
| invest.choukalos.com | /* | invest-hub-client:80 | None (public) |
| api.choukalos.com | all | invest-hub-server:4000 | None (public) |
| siri.choukalos.com | /health | ai-harness:8090 | None |
| siri.choukalos.com | /siri/* | ai-harness:8090 | X-API-Key: $SIRI_API_KEY |
| siri.choukalos.com | /media/files/* | ai-harness:8090 | None |
| llm.choukalos.com | all | litellm-proxy:4000 | X-API-Key: $LITELLM_PUBLIC_API_KEY |
| plausible.choukalos.com | /js/*, /api/event | plausible:8000 | None (public narrow) |
| plausible.choukalos.com | everything else | 404 | Blocked |

### Observations
- Caddy is on all 3 networks (edge-net, public-net, ai-net) — can reach all services
- Auth for siri and llm done in Caddy via `$SIRI_API_KEY` and `$LITELLM_PUBLIC_API_KEY` env vars
- No Open WebUI route (LAN-only on :3000)
- No Grafana route (LAN-only on :3001)
- No Presenton route (LAN-only on :5000)
- No SearXNG route (LAN-only on :8088)
- No family-wiki route (LAN-only on :8011)

---

## Cloudflare Configuration

- **No local config files** — tunnel managed via Cloudflare dashboard
- `cloudflared` container: `tunnel --no-autoupdate run` with `TUNNEL_TOKEN` from .env
- All public HTTPS traffic: Cloudflare → cloudflared → Caddy (port 80) → backend services
- Caddy runs with `auto_https off` since Cloudflare terminates TLS

---

## Other Config Files

| File | Purpose |
|---|---|
| searxng/settings.yml | SearXNG search engine config |
| prometheus/prometheus.yml | Victoria Metrics scrape config |
| grafana/provisioning/ | Grafana datasource/dashboard auto-provisioning |
| grafana/dashboards/ | Grafana dashboard JSON files |
| plausible/clickhouse/ | ClickHouse config overrides (logs, ipv4-only, low-resources) |
| compose/compose.n8n.yml | n8n compose (not running) |

---

## Scripts

| Script | Purpose |
|---|---|
| homelab.sh | Main orchestration script — manages compose projects (up/down/rebuild/etc.) |
| siri-script.sh | iOS Siri shortcut integration helper |

---

## External Dependencies

| Host | IP | Service | Port |
|---|---|---|---|
| matrix | 192.168.4.55 | vLLM | 8000 |
| matrix | 192.168.4.55 | Ollama | 11434 |
| matrix | 192.168.4.55 | ComfyUI | 8188 |
| matrix | 192.168.4.55 | media-pipeline | 8189 |
| macstudio | 192.168.4.56 | LM Studio | 1234 |
| host.docker.internal | — | MySQL (Ghost) | 3306 |

---

## Validation Entry — 2026-09-07: Media Pipeline Gap-Fill (Part 2, T2/T3)

Source plan: `/home/chuck/media_pipeline_gaps.md` (updated from v2 contract).
Matrix side (M1–M9) pre-verified live; thor side implemented + verified:

| Check | Result |
|---|---|
| Matrix `/openapi.json` — all 9 new endpoints present (`/trim /freeze /caption /info /upload_local /download /upload /dl_token /dl/{token}` + extended `/assemble`) | ✅ PASS |
| Client conformance `mcp/servers/media/test_client_t2.py` (18 checks: info/trim×3/freeze/caption/upload 400-gate/download/dl_token+byte-identical LAN pull/assemble M4/put/pull+job-id resolution) | ✅ 18/18 PASS |
| `mcp_media` tools/list — 18 tools, schemas correct (`media_pull`: path/ttl_hours/local_dir; `media_assemble`: vo_start/loudnorm; `media_trim`: source/start/end/duration/fps/width/height) | ✅ PASS |
| E2E `tools/call`: `media_put` staging→matrix, `media_pull` signed URL, GPU-path passthrough, staging-gate error for file outside `/home/chuck/workspace/media` | ✅ PASS |
| Caddy `@siri_pipeline` route (option C, `siri.choukalos.com/media/pipeline/*`): `/dl/<token>` 200 + sha256 byte-identical to direct matrix fetch; `/upload` 401 without key / 200 with chuck key; `/dl_token` + `/health` → 404 (LAN-only); bad token → 404 | ✅ 7/7 PASS (LAN) |
| Same checks through the public URL `https://siri.choukalos.com/media/pipeline/*` (Cloudflare tunnel) | ✅ PASS (200/401/404; sha256 match) |
| Staging cleanup script `scripts/cleanup-media-staging.sh` (dry-run + real; `MEDIA_STAGING_MAX_AGE_DAYS=7` in `.env`) | ✅ PASS |
| Off-LAN device acceptance | ⏳ PENDING — manual step for Chuck (only remaining item; CF rules + T1 done 2026-09-07) |

Caddyfile change: `@siri_pipeline` matcher + `handle` block (public `/dl/*`,
key-auth `/upload`, 404 catch-all) — `caddy validate` + reload clean.
Compose change: `mcp_media` env `MEDIA_STAGING_DIR` + `MEDIA_PUBLIC_URL` +
rw mount `/home/chuck/workspace/media:/home/chuck/workspace/media`.
Surgical rebuild: `docker compose --env-file .env -f compose/compose.mcp.yml
build mcp_media && up -d --force-recreate mcp_media` (avoids rebuilding all
10 MCP servers).

**T1 — portal `/files/` cache fix (implemented 2026-09-07, ordered last per
decision):** `portal/server.py` — `FILES_CACHE_MAX_AGE` 3600→60;
`/files/` now sends `Cache-Control: max-age=60, must-revalidate`;
`_send_file()` sends `Last-Modified` (mtime) and answers
`If-Modified-Since` with `304` (no body; cache headers repeated). Deployed
via surgical rebuild of `portal:local` only.

| Check | Result |
|---|---|
| Origin headers: `Cache-Control: max-age=60, must-revalidate` + `Last-Modified` on `/files/video/peanut_doc_final.mp4` | ✅ PASS |
| `If-Modified-Since` = mtime / future → `304` (0 bytes); old date → `200` full body | ✅ PASS |
| Range regression: `Range: bytes=0-99` → `206`, 100 bytes | ✅ PASS |
| Overwrite public file with different size → new content-length at origin immediately | ✅ PASS (2026-09-07 17:19) — 10MB test copy swapped in; no sudo needed (`video/` dir is chuck-writable, delete+recreate) |
| Public URL serves new size within ~2 min | ✅ PASS — bare public URL served the new content-length within 15s (edge `EXPIRED` → revalidated); original restored sha256-verified and live again within ~75s |

**Pending (manual, outside this session):**
- Off-LAN device acceptance (Chuck, from a network outside the LAN) — the
  only remaining item. CF cache rules + purge were completed 2026-09-07
  (dashboard; see `docs/thor_manual_tasks.md` Phase 15): `/files/*` edge
  revalidates every ~60s; `/media/pipeline/dl/*` serves
  `cf-cache-status: DYNAMIC` (edge does not cache — bypass; downloads via
  origin).

---

## Validation Entry — 2026-10-31: Song Transcription (`/transcribe` → `media_transcribe_song`)

Source plan: `docs/song_transcribe_plan.md`; Matrix spec:
`docs/song_transcribe_matrix_handoff.md`. Matrix flow built by the GPU-host
AI; thor side (mcp_media tool + client) built + verified here.

**Matrix-side verification (live, direct pipeline API):**

| Check | Result |
|---|---|
| Happy path (synthesized 40 s ground-truth file: D major, 120 BPM, D–A–Bm–G ×5) → job done, all 5 outputs present | ✅ PASS |
| Key detection vs ground truth | ✅ PASS (D major) |
| BPM vs ground truth | ✅ PASS (123 vs 120, within ±5%) |
| Note events + tab mapping invariant (`open_string + fret == midi`) | ✅ PASS (196/196 mapped notes) |
| Determinism (2nd run, diff of notes/chords/sections/tab data) | ✅ PASS (byte-identical) |
| Error: `instrument="piano"` → 400 at submit | ✅ PASS |
| Error: 5 s clip → clean job error `"audio too short"` | ✅ PASS |
| Metering: `media_work_units_total{kind="transcribe"}` (80.0 = 40 s × 2), `media_cost_usd_total{stage="transcribe"}` at exactly the $3.1e-5/s placeholder rate, user/client stamped | ✅ PASS |
| **Chord detection** (QA item 5: clean I–V–vi–iv file → progression 100%) | ❌ **FAIL — `chords=[]` on both runs; `chord_progression: n/a`** |
| Real song (Riptide, 204 s): key/BPM/chords vs known ground truth | ❌ **Quality FAIL — key C# major (expected D), BPM 103.4 (expected ~96), 1 chord total (expected D–Bm–G–A loop)** |
| Real song: lyrics | ⚠️ PARTIAL — 4 lines in 204 s (first 2 verbatim-correct; "extremely sparse" per the LLM caveat) |

**Thor-side verification (mock pipeline + live E2E):**

| Check | Result |
|---|---|
| Mock-pipeline suite `mcp/servers/media/test_transcribe.py` (finalize_job transcribe branch + regressions, transcribe() blocking/non-blocking, poll running→done, 4-way source resolution incl. staging guard + YouTube regex, tool results, identity, media_fetch) | ✅ 27/27 PASS |
| MCP schema via `tools/list` (23 tools on `mcp_media`) | ✅ PASS |
| Production container rebuild + restart (`docker compose -f compose/compose.mcp.yml up -d --build mcp_media`); startup health OK | ✅ PASS |
| Tool live via LiteLLM `/mcp-rest/tools/list` (87 tools total; `media_transcribe_song` present) | ✅ PASS |
| E2E via LiteLLM `/mcp-rest/tools/call` (chuck's key): YouTube URL → `media_transcribe_song(non_blocking)` → `job_id` in ~1 s | ✅ PASS |
| `media_job_result` poll → done + 5 artifact paths + `location` | ✅ PASS |
| Identity threading: job payload `user=chuck` (resolved from the LiteLLM key), `client=pi` | ✅ PASS |
| `media_fetch` tab.md + lyrics.txt → local media library | ✅ PASS |
| `media_pull` → signed URL → **HTTP 200 through `siri.choukalos.com`** (off-LAN public route), 15,264 bytes = local copy | ✅ PASS |

**Open quality defects (Matrix side, for the next iteration):**
1. **Chord detection returns empty** on both the clean ground-truth file and a
   real song — the CQT/template stage is effectively dead (QA item 5 fails).
   Likely candidates: template scoring/normalization, beat-grid alignment, or
   a silent stage failure. Chords are the backbone of a guitar tab — this is
   the top fix.
2. **Key/BPM drift on real music**: C# major vs D (a semitone — suggests a
   possible 1-bin pitch-class offset in the chroma stage) and BPM biased fast
   (123 vs 120 synthesized; 103.4 vs ~96 Riptide).
3. **Sparse lyrics** on a vocal-heavy song (4 lines / 204 s) — check VAD
   aggressiveness and whether the LLM polish step drops lines (the polish
   validation checks line fidelity but not line *count* preservation — spec
   hole worth closing).
4. Minor: spurious harmonic notes (MIDI 81–93) from bright sources get
   `role=lead/accompaniment` with `tab=null` — spec-compliant (unmappable)
   but pollutes lead stats; filter them at classification.
5. Minor: `title`/`artist` come back `unknown` — the pipeline only sees the
   audio file; consider an optional `metadata` field on `/transcribe`
   (yt-dlp title/uploader) in a future contract revision.

---

## Validation Entry — 2026-10-31 (part 2): `/transcribe` chord-detection fix re-verification

Matrix shipped the chord-detection fix; re-ran the smoke test (synthetic
ground truth + real songs) plus isolation tests.

| Check | Result |
|---|---|
| Chord detection on synthetic ground truth (40 s, D major, 120 BPM, D–A–Bm–G ×5) | ✅ **FIXED — chords now exact: Dmaj7/Amaj7/Bm7/Gmaj7, 5 each** (was `chords=[]`); key D major, BPM 123 |
| 48 kHz WAV variant of the same ground truth | ✅ PASS — D major, 120.2 BPM, same chords (D7/Amaj7/Bm7/Gmaj7 ×5), clean pitch classes |
| Real song #2 — Sweet Home Alabama (webm/opus, 284 s) | ✅ PASS — key G major, chords Gmaj7×22 / Cmaj7×16 / Dmaj7×12 (the D–C–G loop), clean G-major pitch classes |
| Real song #1 — Riptide (webm/opus **and** AAC m4a, 204 s) | ✅ **Correct — see ground-truth correction below** |
| Determinism / cross-format stability (Riptide opus vs AAC: same key/chords/BPM) | ✅ PASS |
| Metering in VictoriaMetrics: `media_cost_usd_total{stage="transcribe",user="chuck"}` ($0.0428) + `media_work_units_total{kind="transcribe"}` (1380 units) via the existing `media-pipeline-matrix` Prometheus scrape | ✅ PASS — AI Work & Spend dashboard (queries `media_cost_usd_total`/`media_work_units_total`) exposes transcribe automatically; no plumbing needed |
| Lyrics sparseness | ❌ **STILL OPEN** — Riptide 4 lines / ~30 expected (first 2 verbatim-correct, rest garbled); SHA 2 lines. Raw ASR quality on real vocals remains the gap (VAD/whisper stage, Matrix side) |

**Ground-truth correction (important):** the earlier "1-semitone offset"
defect report was **a false alarm caused by a wrong ground-truth assumption**,
not a pipeline bug. Riptide's standard guitar tabs are in D major (D–Bm–G–A),
but the official recording is actually in **C# major** (C#–A#m–G#–F#), ~102
BPM. Verified three independent ways:

1. **Raw-audio Goertzel measurement** (pure-Python, on the pipeline's decoded
   `audio.wav`, verse 24–54 s): C#3 14.7e12 vs D3 2.0e12 (7.3×), A#3 8.8e12
   vs A3 0.6e12 (13.8×), G#3 > G3 — the recording's fundamental content is
   C#-major.
2. **Two independent codec paths** (opus webm + AAC m4a) both yield C# major
   with identical chords/BPM — a decoder bug cannot shift both the same way
   while leaving SHA (opus) and both synthetic WAVs (44.1/48 kHz) correct.
3. **External source** (songbpm.com): "Riptide … tempo of 102 BPM … C♯/D♭ key,
   3:24" — matches the pipeline's C# major @ 103.4 BPM (1.4% off).

The pipeline's absolute pitch calibration is therefore **verified correct**
against four independent ground truths (2 synthetic WAVs @ 44.1/48 kHz,
SHA webm, Riptide recording). Key/BPM "drift" is closed.

**Remaining open item (Matrix side):** the lyrics stage — sparse/garbled ASR
on real vocals (Riptide: 4 lines; the LLM caveat confirms the raw ASR was
bad, so this is pre-polish). Tab data (key/chords/notes/structure) is fully
verified.

---

## Validation Entry — 2026-11-01: `/transcribe` chord/key/fingering surface (`media_transcribe_song` update)

Matrix spec: `transcribe_thor_spec.md` (repo root, delivered by the matrix AI
2026-10-31 — "implemented + verified" on the media-pipeline; deterministic
post-processing, worker stage 5.5 — the LLM never sees or touches any of it).
Thor side (mcp_media client + tool + tests + docs) updated + verified here.
The spec file was consumed and removed with this change.

**Contract (what changed):** `/transcribe` gains `tuning` (v1 `standard`
only), `stems` default flipped **false → true**, `full_notes`,
`transpose_semitones` (int −12..12, bool rejected), `target_key` (tonic
`^[A-G][#b]?m?$`, offset from the **detected** key, shortest direction ±6,
wins over `transpose_semitones`), `chord_style` (`as_detected` | `triads` |
`power`, case-insensitive), `capo` (bool), `shape_hints` (bool, default
true). `analysis.json` echoes the four surface fields + `capo_suggestion`
(non-null only when a capo was applied) + `caveats`; chord events gain
`shape` when hints are on; `tab.md` gains `Transposed ±n` / `Capo: n` /
power / triad header lines + per-chord shape rendering.

**Live pipeline 400 contract (direct API, matrix :8189):**

| Check | Result |
|---|---|
| `chord_style="sevenths"` → 400 `chord_style must be as_detected\|triads\|power` | ✅ PASS |
| `transpose_semitones=13` → 400 (range) | ✅ PASS |
| `transpose_semitones=true` → 400 (bool-as-int rejected) | ✅ PASS |
| `target_key="Eb7"` → 400 (tonic regex) | ✅ PASS |
| `capo=1` / `shape_hints="yes"` → 400 (bool-only) | ✅ PASS |
| `tuning="drop_d"` → 400 (v1 standard only) | ✅ PASS |
| `instrument="piano"` → 400 (v1 guitar only) | ✅ PASS |

**Thor-side verification (mock pipeline):**

| Check | Result |
|---|---|
| Mock-pipeline suite `mcp/servers/media/test_transcribe.py` — extended: mock now mirrors the submit-time 400 contract + echoes the new analysis fields (echoed params, per-chord `shape` only when `shape_hints`, `capo_suggestion` only when capo applied, caveats, tab.md headers) | ✅ **57/57 PASS** (was 27/27) |
| Client `transcribe()`: faithful-to-recording defaults in payload (guitar/standard/lyrics=true/stems=**true**/full_notes=false/transpose=0/as_detected/capo=false/shape_hints=true; `whisper_model`/`target_key` omitted when unset) | ✅ PASS |
| Client `transcribe()`: all 9 new params forwarded (case-sensitive values, negative transpose, target_key, whisper_model) | ✅ PASS |
| Client → mock 400 at submit: 13 bad-payload cases (bad style, non-bool flags, ±13, bool-as-int, float transpose, bad tonics, bad tuning/instrument) | ✅ PASS |
| Tool `media_transcribe_song`: new params accepted + `chord_style="POWER"` normalized to `power` in the payload; `target_key="Bb"` forwarded | ✅ PASS |
| Tool: 10 clean client-side validation errors (no POST, no job) — tuning, chord_style, transpose ±13/bool, target_key ×2, capo/shape_hints/full_notes non-bool | ✅ PASS |
| `finalize_job` transcribe branch + `media_job_result` poll (running → done, 5 paths + location) — regression | ✅ PASS |
| `media_fetch` artifacts: analysis.json echoes the surface (defaults + capo job variants), tab.md shape-hint line + capo header | ✅ PASS |

**Live E2E (via LiteLLM `/mcp-rest/tools/call`, chuck's key — the real agent path):**

| Check | Result |
|---|---|
| Tool schema: 13 params on `media_transcribe_song` with correct types/defaults (MCP `tools/list` in-container **and** LiteLLM `/mcp-rest/tools/list`, 87 tools total) | ✅ PASS |
| Tool client-side validation live (4 bad calls → clean errors, no jobs created) | ✅ PASS |
| Job payload recorded on the pipeline carries the full surface + identity (`user=chuck`, `client=pi`) | ✅ PASS |
| **Riptide e2e #1** — YouTube URL (yt-dlp ingest) + `chord_style=power` + `capo=true` + `shape_hints=true`: detected **C# major** (ground truth per 2026-10-31 entry); `capo_suggestion={capo:1, finger_key:C}`; shapes exactly match the spec's example table — A5 `open A5`, G5 `power @ 3 (E-shape)`, C5 `power @ 3 (A-shape)`, F5 `power @ 1 (E-shape)`; tab.md headers `Capo: 1 — chords shown as C finger shapes (sounding key C# major)` + `Chords shown as power chords (root + 5th)`; caveats (capo + power) present | ✅ PASS |
| **Riptide e2e #2** — `target_key="E"`: `transpose_semitones=3` applied (C# → E, shortest direction), key **E major**, caveat `transposed +3 semitones (detected C# major -> E major)`, tab.md header `Transposed +3 semitones from the source recording`, progression C#m7–Bmaj7–Emaj7–Amaj7 (= the spec's +3 example), shape hints on the transposed chords (C#m7 `A-shape barre @ 4`, Emaj7/Bmaj7 `open`), `capo_suggestion: None` | ✅ PASS |
| `media_job_result` poll path (transcribe job): running → done + 5 artifact paths + `location` | ✅ PASS |
| Identity threading on the new-surface jobs (`user=chuck`, `client=pi` in the pipeline payload) | ✅ PASS |

**Notes:**
- `stems` default flipped false → true in the MCP tool to match the server
  default (spec table); demucs failure falls back to full-mix ASR + caveat,
  so the job is never blocked on stems.
- v1 scope per spec: per-chord *easiest* shape (open if available, else
  lowest-fret barre/power); a global "consistent position" pass is a v2
  refinement.
- Lyrics sparseness on real vocals remains the open Matrix-side item (see
  2026-10-31 entries) — unchanged by this update (the surface is
  deterministic post-processing and never touches lyrics).

## Validation Entry — 2026-11-01 (part 2): Song-tab publishing (`/files/tabs/`)

**Scope:** publish transcribed songs (tab + lyrics) to the public blog's
`/files/tabs/` drop zone. Answer to "does the media MCP tool need expanding?"
— **no**: `media_transcribe_song` + `media_fetch` already produce local
artifacts; the only gap was the `publish_file` skill's subdirectory
allowlist (no `tabs`).

**Changes:**
- `skills/publish_file/skill.py`: `tabs` added to `SUBDIRS` allowlist
  (live bind mount — effective immediately, no rebuild/restart).
- `agents-skills/publish-file/SKILL.md` + `skills/publish_file/README.md`:
  `tabs` documented (README also fixed a stale list that wrongly included
  `files`).
- `agents-skills/song-transcribe/SKILL.md`: new step 6 — publish workflow
  (fetch into per-song `subdirectory=<slug>` to dodge the generic
  `tab.md`/`lyrics.txt` basenames, slug-prefixed `destination_name`,
  pre-publish caveats: draft quality, LLM-guessed title, ASR lyrics).

**Validation:**

| Check | Result |
|---|---|
| `publish_file` accepts `subdirectory=tabs` (skill-runner job, real API path) | ✅ PASS |
| Collision guard: second publish of same name fails cleanly (`overwrite=true` required) — exercised live when a duplicate lyrics publish raced the first | ✅ PASS |
| Riptide e2e publish: `media_fetch` (per-song `subdirectory=riptide`) → `publish_file` ×2 → `https://choukalos.com/files/tabs/riptide-tab.md` + `riptide-lyrics.txt` | ✅ PASS |
| Public verification through Cloudflare → Caddy → portal: `/files/tabs/` browse page lists both; both files serve 200 with correct content (`text/markdown` / `text/plain`) | ✅ PASS |
| Tab header corrected before publish (LLM-guessed "Lady" → "Riptide — Vance Joy", known from the source URL) | ✅ PASS |

**Notes:**
- Per-song local organization: `media_fetch(host_path, subdirectory=<slug>)`
  → `/home/chuck/data/media/generated/pipeline/<slug>/` (an approved
  publish source root). No media MCP tool changes needed.
- The portal serves `.md` as raw `text/markdown` (no rendering) — the ASCII
  fretboard renders in the browser's default font, so alignment can look
  slightly off; content is complete. A rendered HTML song page is a
  possible follow-up.
- Lyrics of commercial recordings are ASR output — publishing them is the
  owner's call (stated in the skill's pre-publish caveat).

## Validation Entry — 2026-11-01 (part 3): PDF song sheets (`/files/tabs/*.pdf`)

**Scope:** publish transcribed songs as visually appealing PDFs (the new
primary published artifact — raw `.md`/`.txt` no longer published by
default). Added the `scripts/tab-pdf/` generator (deterministic HTML→PDF,
WeasyPrint 70, no LLM) and transcribed + published three more songs.

**Changes:**
- `scripts/tab-pdf/` — `tab_pdf.py` (parses the pipeline's `tab.md`
  verbatim: header meta chips from `analysis.json` incl. capo suggestion,
  per-section chords + shape hints, boxed monospace tab blocks, lyrics page
  with timestamp-stripped stanzas) + `Dockerfile` (weasyprint + variable
  TTFs baked in: Playfair Display / Inter / JetBrains Mono) + README.
- `agents-skills/song-transcribe/SKILL.md` — step 6 rewritten: PDF is the
  primary published artifact; raw files only on request.

**Validation:**

| Check | Result |
|---|---|
| Font QA: `pdffonts` shows `Inter` + `Playfair-Display-Bold` + `JetBrains-Mono` embedded (no `DejaVu-*` fallback) on all 4 PDFs | ✅ PASS |
| Layout QA: `pdftotext -layout` — header chips (KEY/BPM/TUNING/CAPO), capo + power-chord notes, section heads with time ranges, monospace tab alignment intact, lyrics stanzas | ✅ PASS |
| Riptide PDF: 21 pp, 11 sections, capo chip "1 (C finger)", 50 lyric lines | ✅ PASS |
| Riptide: old `riptide-tab.md` + `riptide-lyrics.txt` removed from the public drop zone (PDF only) | ✅ PASS |
| **Back in Black** (AC/DC official 4K, `99d8f532c3dc`): duration 4:13.8 = 254 s source ✓, A major / 94.0 BPM, 49 s instrumental intro (matches the song), distortion caveat; 20 pp | ✅ PASS |
| **Old Porch** (Mike Foss & Merkules official, `09c97f3624ae`): duration 4:06.8 = 247 s source ✓, D major / 77.1 BPM; 19 pp | ✅ PASS |
| **Submission** (Sex Pistols official, `213ee1a18c47`): duration 4:13.4 = 254 s source ✓, ASR caught "Submission going down"; 26 pp | ✅ PASS |
| Public verification (Cloudflare → Caddy → portal): all 4 PDFs serve 200 `application/pdf`, sha256 matches the local files, browse page lists them | ✅ PASS |

**Notes:**
- WeasyPrint 70 resolves fonts via Pango/fontconfig; its `@font-face` path
  cannot instantiate the JetBrains Mono variable font (silently falls back
  to DejaVu). Fix: use fontconfig family names in CSS (`'JetBrains Mono'`,
  `'Playfair Display'`, `'Inter'`) — no `@font-face` at all.
- Song identity verified by duration match against the source video + key /
  BPM / structure plausibility (the pipeline payload only retains the
  ingested webm path, not the original URL).
- ASR lyrics remain sparse/garbled on dense rock vocals (Back in Black: 8
  lines, Submission: 6) — the known Matrix-side issue; the DSP tab content
  is unaffected.
- A duplicate publish loop (harness replay after compaction) published the
  three new PDFs ~30 s before the explicit publish call; the collision guard
  (`overwrite=false`) made it a harmless no-op — published files verified by
  sha256.

## Validation Entry — 2026-11-01 (part 4): `media_render_tab_pdf` MCP tool

**Scope:** the tab→PDF generator (previously a hand-typed `docker run` of
the `homelab-tab-pdf` container on thor) is now a first-class `mcp_media`
tool, so any client on any machine can render a transcribe job's tab PDF
with one tool call.

**Changes:**
- `mcp/servers/media/tab_pdf.py` — canonical generator source (moved from
  `scripts/tab-pdf/`); new importable `render(song_dir, out_path, title,
  artist) -> {pdf, pages, title, artist, sections, lyric_lines}`; the CLI
  `main()` now wraps it.
- `mcp/servers/media/server.py` — new `media_render_tab_pdf(job_id,
  title?, artist?, slug?)` tool: fetches the job's `tab.md` (required) /
  `lyrics.txt` / `analysis.json` from the GPU host into a temp dir,
  renders in-process (WeasyPrint), writes
  `MEDIA_PIPELINE_FETCH_DIR/<slug>/<slug>-tab.pdf`, returns
  `{local_path, size_bytes, pages, title, artist, sections}`.
- `mcp/servers/media/Dockerfile` — WeasyPrint 70 + pango/cairo system
  deps + the song-sheet fonts (Playfair Display / Inter / JetBrains Mono
  variable TTFs) + poppler-utils baked in.
- `scripts/tab-pdf/` — now a standalone/QA wrapper: `Dockerfile` builds
  from the repo root (`docker build -f scripts/tab-pdf/Dockerfile .`) and
  COPYs the canonical `mcp/servers/media/tab_pdf.py`.
- Docs: media README (tool row + history), song-transcribe skill (step 6
  uses the MCP tool), main README skill line.

**Validation:**

| Check | Result |
|---|---|
| Container: weasyprint 70.0 importable, `tab_pdf.render` callable, all 4 fonts in `/usr/share/fonts/tabpdf/`, `pdffonts` present | ✅ PASS |
| Agent path (LiteLLM `/mcp-rest/tools/call` → `media_render_tab_pdf`), job `99d8f532c3dc` (Back in Black), `slug=bib-mcp`: 20 pp, 16 sections, 8 lyric lines, 66 KB | ✅ PASS |
| Font QA on the MCP-rendered PDF: `Inter` + `Playfair-Display-Bold` + `JetBrains-Mono` embedded, no `DejaVu-*` | ✅ PASS |
| Layout QA (`pdftotext -layout` p1): "Back in Black" / "AC/DC" / chips (KEY A major, BPM 94.0, TUNING Standard, CAPO —) / "VERSE 0:00.0–0:49.4" | ✅ PASS |
| Error: `job_id="../etc/passwd"` → `invalid job_id` (path traversal rejected) | ✅ PASS |
| Error: nonexistent job `deadbeef0000` → `tab.md missing for job deadbeef0000 (run media_transcribe_song first)` | ✅ PASS |
| Error: `slug="Bad_Slug"` → `invalid slug (lowercase letters, digits, dashes)` | ✅ PASS |
| Schema via LiteLLM `tools/list`: 88 tools, `media_render_tab_pdf` params `[job_id, title, artist, slug]`, required `[job_id]` | ✅ PASS |

**Notes:**
- The fontconfig "No writable cache directories" warnings at runtime are
  harmless — the font cache is built at image build time (`fc-cache` as
  root); family names resolve fine.
- Tool count: mcp_media 24 (was 23), LiteLLM 88 (was 87).

## Validation Entry — 2026-11-01 (part 5): chord-over-lyrics PDF layout

**Scope:** the PDF tabs were hard to play AND sing from (lyrics were a
separate page; the fretboard tab carries no lyric alignment). Restructured
the `tab_pdf` generator into a **CHART** part (chords over the word-timed
lyrics — lead-sheet style, play & sing at once) followed by a **TAB** part
(fretboard reference). Same `media_render_tab_pdf` tool — no client change.

**How placement works (all deterministic, from `analysis.json`):**
- `sections[].lyrics[].words[].start_s` = ASR **word-level** timestamps;
  `sections[].chords[].time_s` = chord event times.
- A chord at time t lands on the last word that started at or before t
  (a word is "active" until the next word starts); chords before the first
  word attach to the first word; multiple changes on one word list
  together; chords between lines attach to the first word of the next line.
- Sections with chords but no lyrics (intros/outros) → timed chord strip.
- Fallbacks: lines lacking word timestamps get words interpolated evenly
  across the line window; sections missing from analysis keep the tab.md
  `Lyrics:` lines as plain chart lines. The standalone lyrics page is gone.

**Changes:** `mcp/servers/media/tab_pdf.py` (`parse_analysis_sections`,
`place_chords`, `build_chart_section_html`, new two-part `build_html`,
chart CSS), `server.py` tool description, docs (media README, skill, main
README).

**Validation:**

| Check | Result |
|---|---|
| Riptide (22 pp, 50 chart lines): chord bbox x-center vs word x-center — A5 at x=49–60 above "If" at x=49–56 (same column, 14 pt above) | ✅ PASS |
| Riptide chorus: A5 above "Taking", C5 above "away" (chords 77.3/79.7 s before first word 89.7 s → both on first word, correct lead-sheet behavior) | ✅ PASS |
| Back in Black (21 pp, 8 chart lines): Amaj7 over "be back. Yes, I'm letting loose"; 49 s intro shows as timed strip | ✅ PASS |
| Old Porch (20 pp, 57 chart lines): Dmaj7 over "The best thing about the future…" | ✅ PASS |
| Submission (27 pp, 6 chart lines): D#maj7 over "I'm on a submarine…"; lyric-less chorus renders as G#6 strip | ✅ PASS |
| Fonts on all 4: Inter / Playfair-Display-Bold / JetBrains-Mono(-Bold) embedded, no DejaVu fallback | ✅ PASS |
| All 4 re-published via `publish_file` (overwrite=true) and verified publicly (sha256 match) | ✅ PASS |

**Notes:**
- Root-owned PDFs left by the earlier standalone-container run blocked the
  non-root mcp_media user from overwriting (`Permission denied`) — removed
  the stale files (chuck-owned dirs) so the tool could re-render in place.
- ASR lyric sparseness (Back in Black 8 lines, Submission 6) is unchanged —
  the chart only places chords where lyrics exist; the tab part is
  unaffected.

## Validation Entry — 2026-11-01 (part 6): chord-fingering grid (CHORDS part)

**Scope:** per the owner's suggestion, the PDF now opens (after the header)
with a CHORDS part — a grid of fixed-size chord fingering diagrams
("sheet of tokens"), one per unique chord, each annotated with the fret
the chord starts on. Denser + more visually appealing than ASCII blocks;
client-agnostic (same `media_render_tab_pdf` tool).

**How it works (all deterministic):**
- Shapes from the pipeline's `shape` field: `power`/`barre` generated
  programmatically (base E/A + `fret`; major/minor from the symbol —
  E-shape 022100/022000, A-shape x02220/x02210 shifted to the fret),
  `open` chords from a ~45-shape standard open-shape library
  (C/Cmaj7/C7/C6/G/G7/D/Dmaj7/A/Am/Am7/Emaj7/F/Fm7/B7/…).
- Each token: chord name, 6-string × 4-fret-space diagram (finger dots,
  X/O markers above the nut for open chords), starting-fret annotation
  ("3rd fret" / "open"). Unknown shapes render name-only.
- Rendered as HTML/CSS (crisp at any size, no images, no pre-built
  sheets needed — generated in-process).

**Validation:**

| Check | Result |
|---|---|
| Dot geometry (HTML): C5 power A@3 → dots at (40%,12.5%)+(60%,62.5%); A5 power E@0 → O on 6th str + dot (20%,37.5%); C open x32010 → dots (20,62.5)(40,37.5)(80,12.5) + X/O markers | ✅ PASS |
| **Bug found + fixed**: `is_minor("C#m7")` was False (ends with "7") → C#m7 barre rendered as MAJOR (s2 at 6th fret). Fix: strip numeric quality suffix before the `m` test. Sweep of 10 symbols (C#m7/D#maj7/Am7/Fm7/Cmaj7/Bbm7/…) all correct; C#m7 dots now (80%,37.5%) | ✅ PASS |
| Riptide grid: A5 (open) / C5 (3rd) / G5 (3rd) / F5 (1st) | ✅ PASS |
| Back in Black grid: 9 tokens incl. C#m7 (4th fret barre) | ✅ PASS |
| Old Porch grid: Fm7 / Dmaj7 / C6 / Cmaj7 (open) | ✅ PASS |
| Submission grid: F7 / D#maj7 (6th) / G#6 (4th) / Fmaj7 / A#maj7 (1st) / Cmaj7 / C7 | ✅ PASS |
| All 4 re-rendered via the MCP tool + re-published (overwrite=true) + verified publicly (sha256 match) | ✅ PASS |

**Notes:**
- Layout order is now: header → CHORDS (fingerings) → CHART (chords over
  lyrics) → TAB (fretboard reference).
- The note-event positions in `analysis.json` (per-chord `tab` string/fret)
  are the raw DSP detections — noisy/incomplete (lead notes mixed in), so
  the clean `shape` field is the right source for diagrams.

## Validation Entry — 2026-11-01 (part 7): measure-aligned SCORE layout + chord-shape correctness

**Goal (user):** the PDF should let chuck and a friend jam — see the lyrics,
the chord **shapes** (not just names) at the exact words being sung, and the
solo tab, all in one place. The chord grid at the top was good ("we need to
work on the rest").

**Changes:**

1. **SCORE section (replaces CHART + TAB)**: one measure-aligned block per
   section (7 measures/row) with three lanes:
   - **VOCALS**: words placed in the measure they start in (ASR word
     timestamps vs `bar_length = 240/bpm`, 4/4 assumed); a **mini chord
     diagram** (compact 6-string grid, 16px) floats above the measure where
     each chord change lands — the shape is visible at the exact word sung.
   - **RHYTHM**: chord diagrams per measure (instrumental sections).
   - **SOLO**: compact 6-string tab of the lead notes (string letter + fret
     digits, ≤12 chars, repeats collapsed to `×n`), measure-aligned — the
     solo's position against the singing/rhythm is visible, so a friend can
     play the SOLO lane while chuck sings.
2. **Chord-shape correctness fixes** (found by a MIDI-based note-set audit):
   - **A-shape power chords** were rendered on strings 4+3 (frets 2,3 of the
     fret array) — wrong; now on strings 5+4 (`f[1]=fret, f[2]=fret+2`).
     E-shape was already correct (strings 6+5).
   - **Open-shape library**: 15 entries spelled wrong chords — fixed:
     `C6` (had a D where the B should be → now x32333), `Gm`/`Gm7` (wrong
     2nd string), `Dsus4`, `Am7` (had a G, not a C), `Emaj7` (had a D, not
     the D#/E natural 7th), `Fmaj7`, `B7` (was actually B major, no D#/A),
     `Bmaj7`, `Bbmaj7`, `F#m`, `F#m7`, `C9`, `F9`, `F#maj7`.
   - `is_minor()` strips numeric quality suffixes (part 6) — kept.

**Validation:**

| Check | Result |
|---|---|
| MIDI note-set audit of all 46 open-shape library entries (root/3rd/7th/9th present, no banned notes) | ✅ PASS (3 remaining "missing 5th" = valid voicings) |
| All chord shapes in the 4 published tabs (power/barre/open, incl. C#m7 barre, D#maj7 barre, A#maj7 1st-fret barre) | ✅ PASS |
| A5 power: strings 5+4 (open A + 2nd-fret E) | ✅ PASS (was 4+3 — fixed) |
| SCORE: every lead-note section has a solo cell; every word present; mini tokens == chord changes (all 4 songs) | ✅ PASS |
| All 4 re-rendered via the live MCP tool (`media_render_tab_pdf`) + re-published (`overwrite=true`) + verified publicly (sha256 match) | ✅ PASS |

**Notes:**
- Layout order is now: header → CHORDS (fingerings) → SCORE (SING & PLAY).
- Measure alignment assumes 4/4 (all four songs are 4/4). Sections with no
  BPM fall back to 1 measure/row.
- The solo lane is the **lead** notes from `analysis.json` (role=lead),
  measure-aligned — it is a positional reference, not a rhythmically exact
  transcription (rhythm lives in the raw tab.md).

## Validation Entry — 2026-11-01 (part 8): word-timing sanitization + Back in Black ASR failure

**Goal (user):** Submission's words were "really cramped up on one of the
counts"; Back in Black had lyrics only in the first section and "a ton of
chorus but no lyrics" (some of which are actually verses).

**Root causes (both in the pipeline's `analysis.json`, not the renderer):**

1. **Submission — broken word timestamps.** Whisper word timestamps + the
   LLM polish step (which merges lyric lines) produced: pile-ups (8–20 words
   on one timestamp, e.g. 16 words at 97.86 s), and words spilling 12–76 s
   past their section's end. The SCORE renderer placed words by timestamp
   and clamped out-of-range words to the last measure → a wall of words in
   one measure.
2. **Back in Black — ASR failure.** The raw whisper output
   (`lyrics_raw.txt`) is 8 hallucinated lines ("Be back. Yes, I'm letting
   loose from the news…") on the distorted intro; nothing else was
   transcribed. The pipeline's own caveats flag it: "Only one section
   contains lyrics" (confidence: low). Re-ran the transcribe job with
   `stems=false` (whisper on the full mix instead of the demucs vocal
   stem, job `2c4ea2812fe8`) → **0 words** (VAD detects no speech in the
   distorted mix). The vocal-stem run (`99d8f532c3dc`) is still the best
   available. The section labels are all "chorus" because the deterministic
   segmenter had no lyric content to distinguish verse from chorus.

**Fix (renderer, deterministic):** `tab_pdf.parse_analysis_sections` now
sanitizes word timing. A line is "broken" if any of: non-monotonic
timestamps (gap < −0.05 s), a pile-up (>4 words in any 0.1 s window), an
impossible rate (<0.10 s/word across the span), or a big spill (a word >3 s
outside the section window). Mild spills (≤3 s) are left alone — they clamp
harmlessly into the last measure. If any line in a section is broken, the
whole section is re-timed: the section window is split across the lines
proportionally to word count, words placed evenly (centered) in each slice.
Order is preserved; words land inside the section; no measure gets a wall.

**Validation:**

| Check | Result |
|---|---|
| Riptide: only sections [3] (12 s spill) + [7] (7-word pile-up) re-timed; mild spills (≤1.2 s) untouched | ✅ PASS |
| Old Porch: only section [4] (10-word pile-up) re-timed | ✅ PASS |
| Submission: all 5 broken sections re-timed — max pile-up now 1 (was 8–20), all words inside section windows (was 12–76 s spills) | ✅ PASS |
| Back in Black: 8 hallucinated lines now spread across the 49 s section (was clumped; last line spilled to 79 s) | ✅ PASS |
| All 4: every word in HTML, solo cells intact, mini tokens == chord changes, all chord shapes correct | ✅ PASS |
| All 4 re-rendered via the live MCP tool + re-published (`overwrite=true`) + verified publicly (sha256 match) | ✅ PASS |

**Notes / open item:**
- Back in Black's lyrics are still the 8 ASR hallucinations — the renderer
  can't invent missing data. Options for the user: (a) re-rip a cleaner
  source and re-transcribe, (b) manually add the real lyrics (the section
  boundaries don't align cleanly with the known verse/chorus structure, so
  that's a bigger data edit), (c) leave as-is (chords + solo are fine).
  **Decision (2026-11-08): (a) re-rip** — a cleaner source file (CD rip /
  FLAC / 320 kbps; the original was a ~128 kbps YouTube webm, staged as
  `20261101T011825_song.webm`) is expected at the thor staging dir
  `/home/chuck/workspace/media/` (or handed to the agent). On arrival:
  `media_put` → `media_transcribe_song` (stems=true) → verify lyrics are
  real (word count, no hallucination patterns, confidence) →
  `media_render_tab_pdf` → `publish_file` (`subdirectory=tabs`,
  `overwrite=true`) → public sha256 check. `99d8f532c3dc` remains the
  canonical Back in Black job until the re-rip job supersedes it.
- The re-run job `2c4ea2812fe8` (stems=false) is garbage (0 words) — do not
  use it; `99d8f532c3dc` remains the canonical Back in Black job.


## Validation Entry — 2026-11-04 (part 9): job recovery + reliability (thor handoff T1–T5)

**Goal:** after the 2026-11-02 incident (mcp_vision permission-denied +
lost job context), make `mcp_media` jobs recoverable and the failure
modes legible, per `thor_media_mcp_handoff.md` (T1–T5).

**Changes (commit cfb9407):**

- **T1 — job log lines.** Every job tool now emits `SUBMIT` and `DONE`
  lines to the container log (`kind/tag/job_id/path`), so
  `docker logs mcp_media` is a job-id recovery path even before the
  ledger exists.
- **T2 — `media_list_jobs` tool + `client` tag.** New tool wrapping the
  pipeline's durable `GET /jobs` ledger (status/client/user/flow/since/
  limit filters; finished jobs survive pipeline restarts, live in-flight
  jobs included). All 14 job tools gained an optional `client` tag
  parameter (default `MEDIA_CLIENT`). Unknown/evicted job ids now return
  a 404 with a recovery hint pointing at `media_list_jobs`.
- **T3 — 60 s gateway timeout guidance.** The MCP gateway cuts calls at
  60 s; a retry note (transient timeout expected, job unaffected, retry;
  503 + `retry_after_seconds` on a full queue = stop submitting, poll)
  is in the server instructions, every job tool's description,
  `media_job_result`, `media_list_jobs`, and the README.
- **T4 — collision-safe `fetch()`.** Same-basename fetches now get
  suffixed names (`mp_..._2.png`); existing files are never overwritten;
  `FETCH` log line carries the local path.
- **T5 — mcp_vision artifact ownership.** Artifact dir was `root:root
  755` (the 2026-11-02 permission-denied root cause) → now `1000:1000`;
  startup writability probe logs at boot; tool description carries a
  workaround note.

**Validation:**

| Check | Result |
|---|---|
| Mock handoff suite (`test_handoff.py`, local stdlib mock with durable `/jobs` ledger) | ✅ 26/26 |
| `test_transcribe.py` regression | ✅ 57/57 |
| Live (2026-11-04, containers rebuilt + restarted): tools on the wire | ✅ 25 |
| Live: `client` param on all 14 job tools; tag recorded + filterable via `media_list_jobs` | ✅ PASS |
| Live: SUBMIT/DONE/FETCH log lines present in container log | ✅ PASS |
| Live: duplicate-basename fetch → suffixed path (`mp_..._2.png`), no overwrite | ✅ PASS |
| Live: `vision_analyze_image` on signed-URL + local-path sources; artifacts written to `/workspace/vision` | ✅ PASS |
| Live: old call signatures (no `client`) unchanged | ✅ PASS |

**Notes:**
- Pipeline-side `/jobs` durable ledger + 404 hints shipped on Matrix
  2026-11-04 (prerequisite for T2); the MCP layer exposes it.
- Pre-2026-11-04 jobs (e.g. Back in Black `99d8f532c3dc`) are not in the
  durable ledger — recover them via the job-dir artifacts
  (`GET /files/<job>/...`) instead.

## Validation Entry — 2026-11-06 (part 10): tab tool Phases 1–3 — chord-shape coverage + solo-lane boards

**Goal:** kill the "NO SHAPE / n/a" chord class and make the SOLO lane
playable (durations + techniques), per `enhance_tab_tool.md` Phases 1–3.
Trigger: the 4 tabs published 2026-11-05 (Sweet Child O' Mine, Hurt,
Californication, One) rendered B6/F6/G6 as "NO SHAPE" and the solo lane
showed no durations or techniques.

**Changes (commits 979238f, 990be8c):**

- **Phase 1 — shape coverage.** `OPEN_CHORDS` gained B6/F6/G6 (confirmed
  missing) + D6/E6/A9/D9/G9/Am9 (same bug class, pre-emptive); 5
  pre-existing entries fixed (Csus4/Gsus4/F#m/F#m7/F#maj7 — all caught by
  the interval checker). Library now 55 entries, every entry
  interval-verified by `test_chord_shapes.py` (root present; no tone
  outside the chord's theoretical tones + allowed extensions; rejected
  candidates regression-guarded).
- **Phase 2 — robustness.** `_synth_barre_frets()` fallback: unknown
  open-position chords synthesize a movable barre diagram (7th/maj7
  qualities handled; flat spellings via `NOTE_IDX`; unparseable symbols
  like `N.C.` still render honest "n/a") — the "n/a" class is dead, not
  just 3 entries patched. `render()` reports `missing_shapes` /
  `synthesized_shapes` (surfaced by `media_render_tab_pdf`); missing
  shapes also print a visible note line under the CHORDS grid.
- **Phase 3 — SOLO lane rework.** Per-measure fretboard boards (inline
  SVG, chord-diagram visual language): dot size + duration tail ∝ hold
  time (`end_s`, previously unused), play-order badges, h/p/slide/
  vibrato technique connectors (vector icons; thresholds named
  constants), fret window + starting-fret label, 4/4 beat ruler, SOLO
  KEY legend panel, dense-measure fallback (>12 notes or >5 on one
  position → legacy text tab for that measure only). `solo_style`
  parameter (`board` default | `text`); result dict gains `solo_style` +
  `solo_fallbacks`.
- **Readability pass.** `MEASURES_PER_ROW` 7 → 4 (~120pt/measure) and
  `SOLO_BOARD_SCALE = 2.0` (SVG emitted at 2× size) — boards were
  illegible at 1× inside 7-measure rows. Net: sections take more pages
  (SCOM 8 → 13).

**Validation:**

| Check | Result |
|---|---|
| `test_chord_shapes.py` (55 entries + rejected candidates) | ✅ 6/6 suites pass |
| All 4 QA songs re-rendered in the real `ai-mcp-mcp_media:latest` image | ✅ zero "NO SHAPE" / "n/a" |
| B6/F6/G6 render as proper OPEN diagrams; `missing_shapes`/`synthesized_shapes` empty for all 4 | ✅ PASS |
| Synthetic song (Badd9 + N.C.): Badd9 → "(SYNTHESIZED)" barre; N.C. → honest n/a + header note | ✅ PASS |
| Board counts reconcile (lead measures + fret-window splits + 1 key panel: SCOM 153→231 · Hurt 87→120 · Cali 135→163 · One 108→150) | ✅ PASS |
| Dense-measure fallback fires exactly once (Hurt's single >12-note measure) | ✅ PASS |
| Technique badges where expected (SCOM intro h=6/p=14; One verse slides); no threshold tuning needed | ✅ PASS |
| Geometry clean (every SVG coord in viewBox; solo rows ≤ 4 cells; board group ≤ 460pt) | ✅ 0 issues |
| `text` style regression (legacy tab, no boards/key panel, `solo_fallbacks=0`; CLI `--solo-style text`) | ✅ PASS |

**Deploy + republish (2026-11-06 13:53 UTC):**

| Check | Result |
|---|---|
| `mcp_media` rebuilt from repo HEAD (container `tab_pdf.py`/`server.py` byte-identical to repo) | ✅ PASS |
| All 4 tabs re-rendered via live `media_render_tab_pdf` + republished (`publish_file`, `subdirectory=tabs`, `overwrite=true`) | ✅ 13:54 UTC |
| Public URLs live + sha256-identical to local files (all 4) | ✅ PASS |
| Published SCOM = 13 pages (new layout), SOLO KEY panel present | ✅ PASS |

**Notes / open items:**
- Phase 4 (pipeline-side pitch-contour note events for bends/vibrato)
  remains a separate GPU-host DSP work item — not started.
- `enhance_tab_tool.md` §C status line was left stale ("deploy/
  republish pending") — corrected 2026-11-08 to reflect the 13:53
  deploy above.
- Back in Black re-rip (part 8 open item): user chose option (a)
  2026-11-08 — awaiting a cleaner source file; `99d8f532c3dc` remains
  canonical until the re-rip job supersedes it.

## Validation Entry — 2026-11-08 (part 11): Back in Black lyrics fix + Phase 4 b/v marks

**Context:** part 8's open item — Back in Black's ASR lyrics came out as 3
garbled/hallucinated lines. The user provided the official AC/DC video
(`youtube.com/watch?v=pAgnJDJN4VA`) for a re-rip.

**Re-rip (job `d924784193df`, 2026-11-08 15:51 UTC):**

| Check | Result |
|---|---|
| New job `done` in 27.4 s (stems=true, `large-v3`) | ✅ |
| Source webm vs old job `99d8f532c3dc` source | ⚠️ **byte-identical** (sha256 `efb435…2ac47`, 4,011,063 B) — yt-dlp picks the same format 251 for both URLs |
| Decoded `audio.wav` vs old job | ⚠️ byte-identical (sha256 `81ed9c…ef6`) |
| New ASR output | ⚠️ still 3 garbled lines (same failure mode) |

**Decision:** re-rip cannot fix the ASR failure (identical input →
identical output). Chose **manual lyrics injection**: canonical lyrics
(Genius, verified against the recording), DSP note/chord data kept
as-is (chords + solo accepted as fine in part 8).

**Rebuilt `analysis.json` (job `d924784193df`):** 16 DSP sections
(mislabeled — 8× "intro") replaced with 10 bar-grid sections at 94 BPM
(intro 1–12, verse 13–20, chorus 21–26, verse 27–36, chorus 37–42,
chorus 43–50, solo 51–61, bridge 62–66, chorus 67–72, outro 73–101);
all 1117 notes + 22 chord events preserved (reassigned by time);
canonical lyrics injected as line windows aligned to the bar grid
(8 lines/verse, 8/chorus, 7/bridge, 1/outro) — the renderer
interpolates words evenly across each line window, so each line lands
in its own measure (sing & play). Title/artist set to `Back In Black` /
`AC/DC`; caveats note the manually-verified lyrics + low-confidence
chords.

**QA (rendered in the real `ai-mcp-mcp_media` image):**

| Check | Result |
|---|---|
| 8 pages; `missing_shapes: []`; no "n/a" / "NO SHAPE" | ✅ |
| Verse 1 word→measure mapping: one line per measure, all 8 lines in the correct measure (parser-level check) | ✅ |
| Floating-point edge: line windows exactly on bar boundaries pushed word 0 into the previous measure (`int()` truncation on float noise) — fixed by insetting each line window 0.05 s | ✅ |
| SOLO lane: fretboard boards + pull-off badges intact | ✅ |

**Phase 4 — pitch-contour b/v marks (Matrix shipped the pipeline side
2026-11-08):** the transcribe pipeline now emits a per-note
`pitch_contour`: pitch deviation from the note's nominal pitch in
semitones, 5 samples across the note's duration (onset→offset).
`tab_pdf.py` renderer side implemented:

- `_contour_mark(pc)`: bend = near-monotonic (≤1 reversal) sustained
  ramp with onset→offset rise ≥ 1.0 semitone (total dev ≥ 0.6) →
  `b+`/`b-`; vibrato = ≥2 reversals with total dev ≥ 0.5 → `v`.
  Conservative thresholds — on dense distorted mixes the contour is
  tracking noise, so only clear sustained patterns are marked.
- SOLO lane: bend = arc through the dot (direction = pitch travel) +
  `b` badge; contour vibrato = wave glyph (same as inferred
  overlap-vibrato). Text-tab fallback appends `b`/`v` to the fret
  digit. SOLO KEY panel gained a bend demo note + legend rows; a note
  line under the CHORDS grid when marks are present.
- `render()` reports `bend_marks` / `vibrato_marks` (surfaced by
  `media_render_tab_pdf`).

| Check | Result |
|---|---|
| `test_solo_marks.py` (classification, text tab, board SVG, full render) | ✅ 5/5 (host + container) |
| `test_chord_shapes.py` regression | ✅ 6/6 |
| `mcp_media` container rebuilt + restarted (new image; container code verified) | ✅ |
| Back in Black: 13 bends + 18 vibrato marks (matches calibration on the 328 lead notes); 15 `b` glyphs in the PDF = 13 marks + key-panel demo + footer note | ✅ |
| Riptide / Old Porch / Submission (no contour data): 0 marks, content identical — only the SOLO KEY panel changed (bend demo + legend) | ✅ |
| All 4 tabs re-rendered + republished (`publish_file`, `tabs`, `overwrite=true`) 16:46 UTC; public sha256 verified | ✅ |

**Open items:**
- Pitch-contour units/thresholds assumed from the data (semitones,
  ⅓-quantized, 5 samples) — confirm against the pipeline spec
  (`docs/transcribe_pipeline_spec.md` on the GPU host) and tune
  `SOLO_BEND_RISE` / `SOLO_VIB_DEV` if the contract differs.
- Back in Black: published tab now has verified lyrics; the ASR
  stage itself still fails on this dense mix (pipeline-side item).

---

## Validation Entry — 2026-11-21 (part 12): mcp_media M1–M5 client layer deployed + accepted

**Context:** Matrix shipped the pipeline side of M1–M5 on 2026-11-19
(`media-pipeline/qa_m1_m5.py` accepted on the GPU host) and pushed the
mcp_media client layer (commit `7f2d0d3`): `media_kill_job` +
`media_queue_status` MCP tools, `MediaPipelineClient.kill_job` /
`queue_status` client methods, updated tool docs (M1 `duration` now
enforced, M5 `progress` surfaced by `media_job_result`,
`media_list_jobs` status filter gains `queued|killed`), and the live
acceptance test `test_m1m5_client.py`.

**Deployment:** `mcp_media` rebuilt + restarted from the repo
(`docker compose -f compose/compose.mcp.yml -p ai-mcp up -d --build
mcp_media`) — the running container pre-dated the push (14 h stale).

| Check | Result |
|---|---|
| Pipeline `/health` advertises all four features (`assemble-duration-hold`, `job-kill`, `queue-summary`, `job-progress`) | ✅ |
| `test_m1m5_client.py` live acceptance (run from thor; keyframe pulled via `/files/` — no SSH to Matrix): idle queue shape, A running + B queued (synchronized), running kill → 409, queued kill → slot freed, re-kill idempotent no-op, tag mismatch → 403, matching tag kills, unknown id → 404, killed rows in durable ledger, A completes with video output | ✅ 24/24 |
| mcp_media container `tools/list` (SSE): 27 tools incl. `media_kill_job` + `media_queue_status` | ✅ |
| Proxy `/mcp-rest/tools/list` (LITELLM_API_KEY): 94 tools (was 92) | ✅ |
| MCP-level E2E through the proxy (`/mcp-rest/tools/call`, the real agent path): `media_generate_shot` non-blocking ×2 (A `02b8912b9861`, B `3788984a3e1a`, tag `m1m5-mcp-test`) → `media_queue_status` shows B queued (FIFO details + `waited_s`) → `media_kill_job` kills B (`killed: true`, `queue_position_freed: 0`) → re-kill idempotent no-op → A `done` with video output (no collateral damage) | ✅ |

**Docs updated:** `docs/thor_mcp_architecture.md` (current state: 13
servers / **94 tools**, `mcp_media` 25 → 27 + M1–M5 note), `README.md`
(94 tools ×2), `docs/thor_ai_inventory.md` (live-count line),
`mcp/README.md` (media row description — was stale "Media asset lookup
(LAN-only)").

---

## Validation Entry — 2026-11-21 (part 13): mcp_kanban proxy registration + E2E (14th MCP server)

**Context:** `mcp_kanban` (LLM task queue + grooming + execution —
stateful self-contained service: Fastify board UI LAN-only at
`thor.local:3000`, streamable-HTTP MCP at `POST /mcp`, in-process Pi
agent sessions, orchestrator, MySQL `ai_kanban` on Thor) was deployed
and board-level verified earlier the same day (commit `8a2f212`).
This entry covers the LiteLLM proxy integration: chuck swapped
`litellm/config.yml` to the proposed config (adds the `mcp_kanban`
entry, `transport: http` — the only non-SSE MCP entry) and restarted
the proxy manually (restart severs active proxy sessions).

**Registration:** the proxy's global tool-registry handshake failed at
first — `401 unauthorized: expected Bearer <access key>` — because the
kanban app required a key on every request, including `tools/list`
(unlike `mcp_sessions`, which allows unauthenticated discovery and
enforces auth at call time). Fixed in the app: discovery methods
(`initialize`, `tools/list`, `ping`, `notifications/*`) now answer
unauthenticated with the full tool set; `tools/call` and every
mutating operation still require a valid Bearer key (unknown key →
401). Rebuilt + redeployed; 192/192 tests green.

**Access group:** per-key MCP access is default-deny and
group-granted — the `family-mcp-full` access group
(`07c1acf8-ffb6-4dbc-918d-9c7199f76fa1`, assigned to the chuck + dylan
keys) had to be extended with `mcp_kanban` (same step as the
`mcp_sessions` addition 2026-11-21; `PUT
/v1/unified_access_group/<id>`; description updated to "all 14 MCP
servers").

| Check | Result |
|---|---|
| Proxy `/mcp-rest/tools/list` (LITELLM_API_KEY): 110 tools (was 94); 16 kanban tools present, bare names (no `mcp_kanban-` prefix — LiteLLM v1.104 exposes native tool names, same as the other 13 servers), no collisions with the existing 94 | ✅ |
| E2E `tools/call` through the proxy (the real agent path): chuck `list_projects` → `[]` (fresh board); dylan `list_projects` → OK (read ⊂ control); dylan `create_project` → refused "tool create_project is not available for this key (MCP_KEY_CAPABILITIES)" (control < admin — correct); chuck `create_project` → project id 1 created, row persisted in MySQL (verified via `list_projects` round-trip; test row removed); unknown key → 401 | ✅ |
| `mcp_kanban` container health: `{"ok":true,"model":"matrix-coder","db":"mysql","concurrentTasks":1}`; board UI HTTP 200 at `thor.local:3000` | ✅ |

**Docs updated:** `docs/thor_mcp_architecture.md` (current state: 14
servers / **110 tools** + kanban note; rules section), `README.md`
(14 deployed / 110 tools ×2 + table row), `docs/thor_ai_inventory.md`
(live-count line), `docs/thor_public_access_model.md` (13 → 14 servers
×4 + group note), `mcp/servers/kanban/deploy/litellm-mcp-snippet.yaml`
(tool-naming + discovery-auth notes), `proposals/2026-11-21-tier2-mcp-kanban.md`
+ `todo_mcp_kanban.md` (action items done, E2E results).

**Open items:** ~~`KANBAN_GITHUB_TOKEN` still empty in `.env` — the board
runs without it; only the kanban deploy stage's git push fails until
it is set.~~ **RESOLVED 2026-11-21 (later):** token set by chuck;
`mcp_kanban` force-recreated to pick it up (env is baked at container
creation — `docker restart` alone would not refresh it); verified:
present in container env (40 chars), no `[config] GITHUB_TOKEN not set`
warning, `git ls-remote https://x-access-token:***@github.com/choukalos/homelab-ai-harness.git` → HEAD `9197689` (token valid, repo access OK).

## Part 14 — GitHub PAT rotation + revocation (2026-11-21)

**Context:** first real run of `scripts/rotate-github-tokens.sh`. The initial
run aborted at the mint step — GitHub had REMOVED the classic-PAT creation API
endpoint (`POST /user/tokens` → 404, verified 2026-11-21) — so the script was
rewritten to a receive-and-verify flow: mint the replacement in the GitHub UI
(classic, `repo` scope, note "homelab GITHUB_ACCESS_TOKEN rotated <date>"),
then the script takes it (`--new-token-file` or hidden paste), verifies it
(`GET /user`) BEFORE any side effect, and applies it deterministically.

**Verified:**
- [x] New classic PAT verified pre-swap (GET /user 200); bad-token path tested
      first (fake token → 401 → clean abort, `.env` untouched)
- [x] `.env`: `GITHUB_ACCESS_TOKEN` + `KANBAN_GITHUB_TOKEN` swapped atomically
      (backup taken first; both vars stay in sync)
- [x] 4 direct consumers recreated + holding the new value: github-runner,
      data-hub-runner, report-hub-runner, mcp_kanban
- [x] All 3 runners `online` on GitHub (API-verified per repo). Transient
      "A session for this runner already exists" conflicts from the pre-
      recreation sessions self-resolved in ~2 min (data-hub 21:38, rest 21:40)
- [x] mcp_kanban deploy path: `git ls-remote` with the new token → HEAD OK
- [x] Old classic PATs revoked in the UI (chuck found 2 old ones) → confirmed
      dead (GET /user 401 with the pre-rotation value)
- [x] Dead fine-grained `GITHUB_RUNNER_TOKEN` (unconsumed leftover) revoked in
      the UI + line removed from `.env`
- [x] Rotation backups (`.env.bak-20261121-*`) deleted after revocation
      confirmed — no stale copies of secrets left behind
- [x] key-sync-check: 9 drifts, ALL carriers (whole-.env injection: caddy,
      cloudflared, hubs, …), zero direct consumers — expected until their next
      recreate; self-heals

**Cadence:** every ~90 days — mint in UI → `scripts/rotate-github-tokens.sh
--dry-run` → `--new-token-file ...` → revoke old in UI → verify runners +
kanban. The runner-token architecture (per-repo fine-grained PATs vs GitHub
App) is tracked in `security_todo.md` Phase 9, item 7.

## Validation Entry — 2026-11-28 (part 15): T4 verification — agent-job key pass-through (5 checks over the restricted SSH transport)

**Context:** Thor key pass-through (T1 transport now live, T4 verification
per `thor_key_passthrough_handoff.md` §T4 + Matrix contract
`docs/matrix_key_passthrough.md`). T1: dedicated restricted ed25519 keypair
on Thor (`~/.ssh/id_ed25519_matrix`, ssh alias `matrix-agent` →
chuck@192.168.4.55), Matrix `authorized_keys` line command-restricted to
`/home/chuck/homelab/scripts/run-with-key.sh` (no shell, no pty,
no-forwarding). Job envelope rides ssh stdin (line 1 = caller key, line 2 =
pi args JSON); `scripts/matrix-agent-launch.sh` is the Thor-side entry
(intake validation + redaction + never-argv key handling). Test key:
`t4-test-20261128` (user_id `t4-test`, hash `eb2ce4b2…`, max_budget $1.0,
24 h expiry) minted via the LiteLLM admin API and **revoked at the end of
the run** (keys by name/prefix only — no key values in this log).

**Admin API note:** the LiteLLM admin endpoints (`/key/list`, `/key/info`,
`/key/generate`, `/key/delete`, `/spend/keys`) answer **401 on the public
route** (`https://llm.choukalos.com`) with the master key and **200 on the
LAN proxy** (`http://192.168.4.54:4000`) — consistent with the Phase-8
master-key-admin-only posture; admin work stays on the LAN, model calls use
the public route.

| # | Check | Result |
|---|---|---|
| 1 | Trivial job with the test key — `MATRIX_CALLER_KEY=<test-key> scripts/matrix-agent-launch.sh -- -p "Reply OK"` | ❌ **BLOCKED (Matrix wrapper)** — exit 127: `run-with-key.sh: line 68: exec: pi: not found` (see below) |
| 2 | Success + spend on the TEST key in LiteLLM, not chuck's | ⚠️ **PARTIAL (proxy-side)** — test key spend **$0.00** (job never reached `pi` → no LLM call); no test-job spend on chuck's key; end-to-end attribution unverified until check 1 passes |
| 3 | Keyless launch fails with no fallback — `ssh matrix-agent </dev/null` | ✅ **PASS** — exit 2, `run-with-key.sh: no key on stdin (keyless launches are rejected)`; Thor-side intake also rejects (exit 2, `no caller key … T3`) |
| 4 | Revoked key fails fast with proxy 401/403, no fallback to chuck's key | ⚠️ **PARTIAL (proxy-side)** — revoked test key → **HTTP 401 in 0.048 s** (`token_not_found_in_db`); session-level launch blocked by the same wrapper issue |
| 5 | Evidence recorded in both validation logs | ✅ **PASS** — this entry + Matrix-side entry in `docs/matrix_validation_log.md` (Run 2026-11-28) |

**Captured evidence (redacted):**

```
# Check 1 (FAIL — blocker)
$ MATRIX_CALLER_KEY=<t4-test-20261128> scripts/matrix-agent-launch.sh -- -p "Reply OK"
matrix-agent-launch: launching agent job on matrix-agent (/home/chuck/homelab/scripts/run-with-key.sh)
matrix-agent-launch: pi args (redacted): -p Reply OK
matrix-agent-launch: key: via stdin only (env/stdin, never argv); not stored; all output redacted
/home/chuck/homelab/scripts/run-with-key.sh: line 68: exec: pi: not found
matrix-agent-launch: job ended with exit code 127 (output above is redacted)   # exit=127 elapsed=0s

# Check 3 (PASS)
$ ssh matrix-agent </dev/null
Pseudo-terminal will not be allocated because stdin is not a terminal.
run-with-key.sh: no key on stdin (keyless launches are rejected)              # exit=2

# Check 4 (proxy-side PASS)
$ POST /key/delete {"keys":["eb2ce4b2…"]} → {"deleted_keys":["eb2ce4b2…"]}
$ GET /v1/models with the revoked key → http=401 time=0.047990s
  "Authentication Error, Invalid proxy server token passed … token_not_found_in_db"
$ GET /key/list → 8 keys (test key absent) · GET /spend/keys → no t4-test row

# Check 2 (proxy-side) — /spend/keys snapshots
baseline: chuck $1310.66 · post-run: chuck $1313.15 (delta = this verification
session's own usage on chuck's key; the test job made no LLM call)
t4-test: $0.00 throughout · all other keys unchanged
```

**Blocker — Matrix-side wrapper fixes required (2 items):**
1. **`pi` not in the forced-command PATH** — in the ssh forced-command
   context `~/.pi/agent/bin` is not on the PATH, so the live wrapper's
   `exec pi` (line 68) exits 127. Fix: `export PATH="$HOME/.pi/agent/bin:$PATH"`
   (or absolute-path exec) before the `exec pi` line. Stdin envelope
   mechanics verified working (key read from stdin line 1; keyless → exit 2).
2. **Base URL must be the LAN proxy** — the committed wrapper pins
   `LITELLM_BASE_URL="https://llm.choukalos.com"`, but the public route is
   Caddy key-gated to chuck's + dylan's keys only (Caddyfile `@llm` handle,
   security Phase 1): verified 2026-11-28 — test key **401 public / 200
   LAN** (`http://192.168.4.54:4000`), chuck's key 200 on both. Caller keys
   can only traverse the LAN; if the live wrapper still pins the public
   URL, switch it to the LAN proxy.

**Notes:**
- T1 transport verified live end-to-end at the envelope level: ssh forced
  command executes, stdin envelope delivered, key intake + keyless
  rejection work, all remote output redacted before it reaches Thor stdout.
- The live stdin-patched wrapper is **ahead of the pushed Matrix repo**
  (as of `ca618d0` the repo still carries the argv-only `run-with-key.sh`)
  — the stdin patch + the two fixes above need to be committed from the
  Matrix working tree.
- **Cleanup:** test key `t4-test-20261128` revoked via the admin API
  (`deleted_keys` confirmed), absent from `/key/list` + `/spend/keys`;
  transient key file shredded; no key values persisted (launch output
  redacted, API responses referenced by name/hash only).
- **Re-run:** once the wrapper fixes are live on Matrix, re-run T4 checks
  1/2/4 with a fresh small-budget test key: expect `Reply OK` session
  success, spend on the test key only, fast 401 on the revoked-key launch
  with no fallback to chuck's key.

## Validation Entry — 2026-11-28 (part 16): T4 verification re-run (attempt 2) — checks 3 + 4 (proxy-side) re-verified; end-to-end blocked on a Matrix-side manual fix

**Context:** follow-up to part 15. The two Matrix-side wrapper fixes
identified in part 15 (PATH for `pi` + LAN base URL) cannot be applied from
Thor: the only Thor→Matrix execution channel is the restricted `matrix-agent`
ssh key, whose forced command is the very wrapper that is broken
(`exec: pi: not found`, exit 127) — chicken-and-egg. A fix job launched over
the transport (with chuck's key as caller key, full fix instructions in the
prompt) also exited 127 at the same line (captured:
`/home/chuck/workspace/tmp/pi-long-task/2026-11-28T03-56-11-368Z-cc40aca4/…` →
`/tmp/t4-evidence/fixjob-run.log`). No other Thor→Matrix execution channel
exists (no shell key; filebridge = file relay only; media-pipeline/ComfyUI
APIs keyless + non-shell). The wrapper patch + step-2 cutover are therefore a
**manual task for chuck on Matrix** — turnkey instructions written to
`/home/chuck/workspace/tmp/pi-long-task/2026-11-28T03-56-11-368Z-cc40aca4/matrix-side-fix-instructions.md`
(same pattern as the T1 install instructions). Step-2 gate is cleared: the
films long task finished and the plan is CLOSED (Matrix repo `ca618d0`).

**Test keys this run:** `t4-test2` (user_id `t4-test2`, hash `3a904dc7…`,
max_budget $1.0, 24 h expiry) — minted, **left live** for the end-to-end
re-run (value only in `/tmp/t4-evidence/t4-test2.key`, chmod 600); and
`t4-test2-revoked` (hash `be4cb2de…`, zero budget, 1 h) — minted, revoked,
confirmed absent. Keys by name/hash only — no key values in this log.

| # | Check | Result (attempt 2) |
|---|---|---|
| 1 | Trivial job with the test key — `MATRIX_CALLER_KEY=<test-key> scripts/matrix-agent-launch.sh -- -p "Reply OK"` | ❌ **BLOCKED (Matrix wrapper)** — unchanged: exit 127 `exec: pi: not found`; the fix cannot be delivered over the transport itself |
| 2 | Success + spend on the TEST key in LiteLLM, not chuck's | ⚠️ **BLOCKED on check 1** — `t4-test2` verified live on the proxy: **200 LAN / 401 public** (Caddy family-key gate); spend $0.00; baseline captured (chuck $1315.85) |
| 3 | Keyless launch fails with no fallback — `ssh matrix-agent </dev/null` | ✅ **PASS (re-verified)** — exit 2, `run-with-key.sh: no key on stdin (keyless launches are rejected)`; Thor intake also rejects (exit 2, `no caller key … T3`) |
| 4 | Revoked/over-budget key fails fast with proxy 401/403, no fallback to chuck's key | ⚠️ **PARTIAL (proxy-side, re-verified)** — zero-budget probe key minted → revoked → **HTTP 401 in 0.028 s** (`token_not_found_in_db`); absent from `/key/list` (9 keys). Session-level launch blocked by the wrapper issue |
| 5 | Evidence recorded in both validation logs | ✅ **PASS** — this entry + Matrix-side entry in `docs/matrix_validation_log.md` (Run 2026-11-28 attempt 2) |

**Captured evidence (redacted; full captures in `/tmp/t4-evidence/`):**

```
# Check 3 (PASS, re-verified)
$ ssh matrix-agent </dev/null
Pseudo-terminal will not be allocated because stdin is not a terminal.
run-with-key.sh: no key on stdin (keyless launches are rejected)              # exit=2
$ MATRIX_CALLER_KEY= scripts/matrix-agent-launch.sh -- -p "Reply OK" </dev/null
matrix-agent-launch: ERROR: no caller key — … (keyless launches are rejected; T3)   # exit=2

# Check 1 blocker (re-confirmed — fix job over the transport also 127s)
$ MATRIX_CALLER_KEY=<chuck key> scripts/matrix-agent-launch.sh -- -p "<fix instructions>"
/home/chuck/homelab/scripts/run-with-key.sh: line 68: exec: pi: not found     # exit=127

# Check 2 (proxy-side) — t4-test2 (hash 3a904dc7…)
$ GET /v1/models, http://192.168.4.54:4000   → http=200 time=0.041530s
$ GET /v1/models, https://llm.choukalos.com  → http=401 time=0.099188s ("Unauthorized" — Caddy @llm gate)
$ GET /spend/keys (baseline) → chuck $1315.85 · t4-test2 $0.00 (max_budget $1.0)

# Check 4 (proxy-side, re-verified) — probe key t4-test2-revoked (hash be4cb2de…)
$ POST /key/generate (max_budget 0.0, 1 h) → token be4cb2de…
$ POST /key/delete {"keys":["be4cb2de…"]} → {"deleted_keys":["be4cb2de…"]}
$ GET /v1/models with the revoked key (LAN) → http=401 time=0.028098s
  "Authentication Error, Invalid proxy server token passed … token_not_found_in_db"
$ GET /key/list → 9 keys; probe token absent; t4-test2 present
```

**Notes:**
- **Chicken-and-egg analysis (why this is a manual task):** the T1
  restricted key can only execute `run-with-key.sh`; that script's only
  function is `exec pi`; `pi` is not in the forced-command PATH; therefore no
  job — including a fix job — can run until chuck patches the wrapper on
  Matrix. The stdin envelope itself is verified healthy (key read from
  stdin line 1; keyless → exit 2; args JSON validated).
- **Manual task for chuck (Matrix):** (a) patch the live wrapper — add
  `export PATH="$HOME/.pi/agent/bin:$PATH"` before `exec pi` and switch
  `LITELLM_BASE_URL` to `http://192.168.4.54:4000` (public route is
  Caddy-gated to family keys; caller keys are LAN-only); (b) run
  `scripts/enable-key-passthrough.sh` (step 2 — gate cleared: films plan
  CLOSED `ca618d0`; no `pi -p` session running). Turnkey copy-paste
  instructions with verification + rollback:
  `/home/chuck/workspace/tmp/pi-long-task/2026-11-28T03-56-11-368Z-cc40aca4/matrix-side-fix-instructions.md`.
  The patched wrapper then needs committing from the Matrix working tree
  (TODO 2 scope).
- **Cleanup:** probe key revoked + confirmed absent. `t4-test2` left live
  (24 h expiry, $1.0 budget, LAN-only usable) for the end-to-end re-run;
  revoke via `POST /key/delete {"keys":["3a904dc7…"]}` (admin API, LAN) if
  the window lapses. No key values persisted in logs/docs (launch output
  redacted, API responses referenced by hash/name only).
- **Re-run:** once the manual task is applied, re-run T4 checks 1/2/4
  end-to-end: expect `Reply OK` session success, spend on `t4-test2` only
  (chuck unchanged vs the $1315.85 baseline), and a fast 401 on the
  revoked-key launch with no fallback to chuck's key.

## Validation Entry — 2026-11-28 (part 17): T4 verification re-run (attempt 3) — check 3 re-verified PASS; checks 1/2/4 end-to-end still blocked — Matrix-side manual fix not yet applied

**Context:** follow-up to part 16. As of 04:20 UTC the manual task
(`/home/chuck/workspace/tmp/pi-long-task/2026-11-28T03-56-11-368Z-cc40aca4/matrix-side-fix-instructions.md`)
had **not yet been applied on Matrix**: the live wrapper is byte-identical
to the pre-patch version — same `line 68: exec: pi: not found` failure
(the PATH export would shift the `exec pi` line to 69). Polling continued
until 04:26 UTC (4 launch probes, all exit 127 —
`/tmp/t4-evidence/check1-poll1..4.txt`); the wrapper remained unpatched.
All Thor-verifiable checks re-verified with fresh captures.

**Test keys this run:** `t4-test3` (prefix `sk-AaFX8Gt42…`, max_budget
$1.0, 24 h expiry) — minted, verified live (200 LAN, 0.021 s), used for
the check-1 attempt, then revoked + confirmed absent; and `t4-test2`
(hash `3a904dc7…`, $1.0 budget, 24 h from attempt 2) — still live,
$0.00 spend, **left live** for the end-to-end re-run (value only in
`/tmp/t4-evidence/t4-test2.key`, chmod 600). Keys by name/prefix/hash
only — no key values in this log.

| # | Check | Result (attempt 3) |
|---|---|---|
| 1 | Trivial job with the test key — `MATRIX_CALLER_KEY=<test-key> scripts/matrix-agent-launch.sh -- -p "Reply OK"` | ❌ **BLOCKED (Matrix wrapper)** — re-run with `t4-test2` and fresh `t4-test3`: both exit 127, `line 68: exec: pi: not found` (wrapper unpatched — line number unchanged) |
| 2 | Success + spend on the TEST key in LiteLLM, not chuck's | ⚠️ **BLOCKED on check 1** — no LLM call made (wrapper exits before `pi` starts ⇒ zero proxy API calls from our launches); spend snapshots: chuck $1316.74 → $1316.96 (unrelated activity), `t4-test2` $0.00 throughout (max_budget $1.0) |
| 3 | Keyless launch fails with no fallback — `ssh matrix-agent </dev/null` | ✅ **PASS (re-verified)** — exit 2, `run-with-key.sh: no key on stdin (keyless launches are rejected)`; Thor intake also rejects (exit 2, `no caller key … T3`) |
| 4 | Revoked/over-budget key fails fast with proxy 401/403, no fallback to chuck's key | ⚠️ **PARTIAL (proxy-side, re-verified)** — fresh probe `t4-test3` minted → 200 LAN 0.021 s → revoked (`deleted_keys`) → **HTTP 401 in 0.045 s** (`token_not_found_in_db`); absent from `/key/list` (9 keys) + `/spend/keys`; launch with the revoked key over the wrapper → 127 (fails before the proxy; no fallback, no API call) |
| 5 | Evidence recorded in both validation logs | ✅ **PASS** — this entry + Matrix-side entry in `docs/matrix_validation_log.md` (Run 2026-11-28 attempt 3) |

**Captured evidence (redacted; full captures in `/tmp/t4-evidence/`):**

```
# Check 3 (PASS, re-verified)
$ ssh matrix-agent </dev/null
Pseudo-terminal will not be allocated because stdin is not a terminal.
run-with-key.sh: no key on stdin (keyless launches are rejected)              # exit=2
$ MATRIX_CALLER_KEY= scripts/matrix-agent-launch.sh -- -p "Reply OK" </dev/null
matrix-agent-launch: ERROR: no caller key — … (keyless launches are rejected; T3)   # exit=2

# Check 1 blocker (re-confirmed, both test keys)
$ MATRIX_CALLER_KEY=<t4-test2> scripts/matrix-agent-launch.sh -- -p "Reply OK"
/home/chuck/homelab/scripts/run-with-key.sh: line 68: exec: pi: not found     # exit=127
$ MATRIX_CALLER_KEY=<t4-test3> scripts/matrix-agent-launch.sh -- -p "Reply OK"
/home/chuck/homelab/scripts/run-with-key.sh: line 68: exec: pi: not found     # exit=127

# Check 2 (proxy-side spend snapshots, /spend/keys, master key)
baseline (04:19 UTC):  chuck $1316.74 · t4-test2 $0.00 (max_budget $1.0)
post-run   (04:24 UTC): chuck $1316.96 (delta = unrelated activity — our launches
                        made no API calls) · t4-test2 $0.00 · t4-test3 ABSENT

# Check 4 (proxy-side, re-verified) — probe key t4-test3 (prefix sk-AaFX8Gt42…)
$ POST /key/generate (max_budget 1.0, 24 h) → token sk-AaFX8Gt42…
$ GET /v1/models, http://192.168.4.54:4000   → http=200 time=0.020910s
$ POST /key/delete {"keys":["sk-AaFX8Gt42…"]} → {"deleted_keys":[…]}
$ GET /v1/models with the revoked key (LAN) → http=401 time=0.045214s
  "Authentication Error, Invalid proxy server token passed … token_not_found_in_db"
$ GET /key/list → 9 keys; t4-test3 ABSENT; t4-test2 (3a904dc7…) present
$ MATRIX_CALLER_KEY=<revoked t4-test3> scripts/matrix-agent-launch.sh -- -p "Reply OK"
/home/chuck/homelab/scripts/run-with-key.sh: line 68: exec: pi: not found     # exit=127 (no proxy call, no fallback)
```

**Notes:**
- **Blocker unchanged:** the wrapper patch + step-2 cutover remain a
  **manual task for chuck on Matrix** — turnkey instructions at
  `/home/chuck/workspace/tmp/pi-long-task/2026-11-28T03-56-11-368Z-cc40aca4/matrix-side-fix-instructions.md`
  (patch: `export PATH="$HOME/.pi/agent/bin:$PATH"` before `exec pi` +
  `LITELLM_BASE_URL` → `http://192.168.4.54:4000`; cutover:
  `scripts/enable-key-passthrough.sh`, gate cleared — films plan CLOSED
  `ca618d0`). No other Thor→Matrix execution channel exists (no shell key;
  filebridge = file relay only; media-pipeline/ComfyUI APIs keyless +
  non-shell), so the fix cannot be delivered over the transport itself.
- **No fallback demonstrated (proxy-side):** with the revoked `t4-test3`
  the proxy answers 401 in 0.045 s and the key is absent from the DB; the
  wrapper launch with that key dies at `exec pi` before any proxy call —
  chuck's key is never substituted (T2 rule 4 holds by construction; the
  wrapper carries only the caller key from stdin).
- **Cleanup:** `t4-test3` revoked + confirmed absent (`/key/list` 9 keys,
  no `t4-test3` row in `/spend/keys`); gen response redacted; key value
  only in `/tmp/t4-evidence/t4-test3.key` (chmod 600). `t4-test2` left
  live for the end-to-end re-run (revoke via `POST /key/delete
  {"keys":["3a904dc7…"]}`, admin API LAN, if the window lapses).
- **Re-run:** once the manual task is applied, re-run T4 checks 1/2/4
  end-to-end with `t4-test2`: expect `Reply OK` session success, spend on
  `t4-test2` only (chuck unchanged vs the $1316.96 baseline), and a fast
  401 on the revoked-key launch with no fallback.

## Validation Entry — 2026-11-28 (part 18): T4 verification FINAL — checks 1–4 end-to-end PASS over the fixed restricted SSH transport

**Context:** follow-up to part 17. The manual task was applied on Matrix
(wrapper patch + step-2 cutover; the Matrix-side `~/.pi/agent/models.json`
fix — `litellm-native` baseUrl → `http://192.168.4.54:4000/v1` + `litellm`
provider entry, stale `models-store.json` cleared — had been applied earlier
the same day via fix jobs over the transport). This run re-ran T4 checks
1/2/4 **end-to-end** over the fixed transport with fresh small-budget keys
(`t4-test2` had already been revoked in a prior run, so fresh keys were
minted per the run plan). The wrapper was deterministically reconstructed on
Thor (shipped @ `ca618d0` + T1 stdin patch + T4 patch) and **sha256-verified
against the live wrapper over the transport** (evidence below).

**Test keys this run:** `t4-test7` (prefix `sk-...CaZA`, max_budget $1.0,
24 h expiry) — check 1; `t4-test8` (prefix `sk-...OT3w`, max_budget $0.50,
24 h) — check 4 throwaway; `t4-verify` (prefix `sk-...JWlA`, $0.50) —
solely for the live-wrapper sha256 verification. All three minted via the
LAN admin API, **revoked + confirmed absent at the end**, key files
shredded. Keys by name/prefix only — no key values in this log.

| # | Check | Result (final) |
|---|---|---|
| 1 | Trivial job with the test key — `MATRIX_CALLER_KEY=<test-key> scripts/matrix-agent-launch.sh -- -p "Reply OK"` | ✅ **PASS** — `t4-test7` → Matrix pi session replied `OK`, job completed exit 0 (05:19:31Z) |
| 2 | Success + spend on the TEST key in LiteLLM, not chuck's | ✅ **PASS** — `t4-test7` spend **$0.0000712** (spend-log row ip **192.168.4.55** = Matrix); chuck $1327.366 → $1327.504 drift is 100% unrelated thor-side activity (18 rows, all ip 172.18.0.8, `qwen38-27b`); **zero** chuck rows from Matrix (192.168.4.55) or thor host (192.168.4.54) — no fallback |
| 3 | Keyless launch fails with no fallback — `ssh matrix-agent </dev/null` | ✅ **PASS (re-verified)** — exit 2, `run-with-key.sh: no key on stdin (keyless launches are rejected)`; Thor intake also rejects (exit 2, `no caller key … T3`) |
| 4 | Revoked key fails fast with proxy 401/403, no fallback to chuck's key | ✅ **PASS (end-to-end)** — `t4-test8` live launch → `OK` exit 0 → revoked (`deleted_keys`) → relaunch → **401 `token_not_found_in_db` in 1.12 s** end-to-end (exit 1); LAN probe 401 in 0.052 s; revoked-relaunch spend rows `status=failure`, $0; all chuck rows in the window 172.18.0.8 — chuck's key never touched |
| 5 | Evidence recorded in both validation logs | ✅ **PASS** — this entry + Matrix-side entry in `docs/matrix_validation_log.md` (Run 2026-11-28 final) |

**Wrapper reconstruction (Thor-side) — sha256 matches live:**
`scripts/run-with-key.sh` reconstructed in the Matrix clone
(`~/repos/homelab-ai-workstation`): base = shipped version @ `ca618d0`
(47 lines) → T1 stdin patch (full content at `/tmp/wrk-patched.sh`, 68
lines) → T4 patch (the exact python logic from
`/mnt/lego/matrix/t4-matrix-fix/t4-matrix-fix.sh`: PATH export before
`exec pi` + `LITELLM_BASE_URL` → LAN) → 69 lines, `bash -n` OK, fix state:

```
 66  export LITELLM_BASE_URL="http://192.168.4.54:4000"
 68  export PATH="$HOME/.pi/agent/bin:$PATH"
 69  exec pi "${pi_args[@]}"
```

**sha256: `684cc3fe97e0b2ce37f362e5b6cdd9db026b928dff1796f8c8d52fc5c648e171`** —
verified against the live wrapper over the transport (ephemeral `t4-verify`
key, one-shot job, revoked + shredded after):

```
$ MATRIX_CALLER_KEY=<t4-verify> scripts/matrix-agent-launch.sh -- -p "Run exactly this bash command: sha256sum /home/chuck/homelab/scripts/run-with-key.sh — then reply with ONLY the 64-character hex hash …"
684cc3fe97e0b2ce37f362e5b6cdd9db026b928dff1796f8c8d52fc5c648e171   # exit 0 — exact match
```

**Cutover state (step 2 — COMPLETE, 2026-11-28):** `auth.json` litellm key
absent; `models.json` env-interpolated (+ LAN baseUrl fix above);
`~/.pi/agent/litellm.key` present, chmod 600.

**Captured evidence (redacted; full captures in `/tmp/t4-evidence/attempt3-*` + `attempt2-todo2-*`):**

```
# Check 1 (PASS) — t4-test7 (sk-...CaZA, $1.0, 24 h; minted 05:19:23Z)
$ MATRIX_CALLER_KEY=<t4-test7> scripts/matrix-agent-launch.sh -- -p "Reply OK"
matrix-agent-launch: launching agent job on matrix-agent (/home/chuck/homelab/scripts/run-with-key.sh)
matrix-agent-launch: pi args (redacted): -p Reply OK
matrix-agent-launch: key: via stdin only (env/stdin, never argv); not stored; all output redacted
OK
matrix-agent-launch: job completed (exit 0)   # exit=0, 05:19:31Z

# Check 3 (PASS, re-verified)
$ ssh matrix-agent </dev/null
Pseudo-terminal will not be allocated because stdin is not a terminal.
run-with-key.sh: no key on stdin (keyless launches are rejected)   # exit=2
$ MATRIX_CALLER_KEY= scripts/matrix-agent-launch.sh -- -p "Reply OK" </dev/null
matrix-agent-launch: ERROR: no caller key — set MATRIX_CALLER_KEY or pipe the key on stdin (keyless launches are rejected; T3)   # exit=2

# Check 4 (PASS end-to-end) — throwaway t4-test8 (sk-...OT3w, $0.50, 24 h)
$ MATRIX_CALLER_KEY=<t4-test8> scripts/matrix-agent-launch.sh -- -p "Reply OK"
OK   # live launch, exit 0 (05:19:41Z)
$ POST /key/delete {"key_aliases":["t4-test8"]}   # master key, admin API
{"deleted_keys":["t4-test8"]}
$ MATRIX_CALLER_KEY=<revoked t4-test8> scripts/matrix-agent-launch.sh -- -p "Reply OK"
401: {"message":"Authentication Error, Invalid proxy server token passed. …","type":"token_not_found_in_db","param":"key","code":"401"}
matrix-agent-launch: job ended with exit code 1 (output above is redacted)   # exit=1, 1.12 s end-to-end
$ curl -w '%{http_code} %{time_total}s' /v1/chat/completions -H "Authorization: Bearer <revoked t4-test8>"
http=401 time=0.052s   (token_not_found_in_db)

# Spend before/after (/spend/keys, master key)
baseline (05:19:23Z):  chuck $1327.366102 · t4-test7 $0.00 · t4-test8 $0.00
post-run (05:21:32Z):  chuck $1327.504167 · t4-test7 $0.0000712 · t4-test8 $0.000398
spend logs window 05:17–05:23Z (per-request, requester IP):
  t4-test7: 1 row $0.0000712 ip 192.168.4.55 (Matrix) · t4-test8: 5 rows $0.000398 ip 192.168.4.55 + 192.168.4.54 (thor probe)
  chuck:    18 rows $0.507410 ALL ip 172.18.0.8 (thor docker, qwen38-27b) — unrelated; ZERO from Matrix/thor host
```

**Notes:**
- **No fallback demonstrated (end-to-end):** with the revoked `t4-test8`
  the proxy answers 401 in 0.052 s (token absent from the DB) and the
  launch exits 1 in 1.12 s with $0 spend; every chuck spend row in the
  window is 172.18.0.8 (thor docker) — chuck's key is never substituted
  (T2 rule 4 holds by construction; the wrapper carries only the caller
  key from stdin).
- **API note:** `POST /key/delete` requires body `{"key_aliases":[…]}` on
  this proxy version (`{"keys":[…]}` → 404 "No keys found").
- **Cleanup:** `t4-test7`, `t4-test8`, `t4-verify` all revoked
  (`deleted_keys` confirmed) and confirmed absent from `/key/list` (8 keys
  remain) + `/spend/keys`; local key files shredded (`shred -u`), no
  `.key` files remain; gen responses redacted; sk- scan of all captures:
  no full key values, no master-key material.
- **T4 CLOSED:** checks 1–4 pass end-to-end over the fixed restricted SSH
  transport; spend attributed to the caller's test key with chuck's key
  unchanged (drift fully attributed to unrelated thor-side activity);
  keyless and revoked paths reject correctly. The reconstructed wrapper
  (sha256 above) is in the clone pending commit; the temp NAS fix dir
  (`/mnt/lego/matrix/t4-matrix-fix/`) is consumed and slated for removal.
