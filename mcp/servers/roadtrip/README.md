# mcp_roadtrip — family road-trip planner (Phases 1–4 shipped)

Docs: this README (usage, env, cost model, budget guard, metrics, future
work). The original requirements doc (`mcp_roadtrip_requirements.md`)
was retired 2026-12-10 — durable content salvaged below (decision log,
prefs schema); the rest is superseded by the shipped-state sections.

Phase 1 (2026-12-06): `get_route` and `distance_matrix` are REAL against
Google Routes API v2 (computeRoutes + computeRouteMatrix), behind the
route cache (`cache.py`), the spend ledger + budget guard (`usage.py`),
and the Prometheus textfile writer (`metrics.py`). `usage_report` is real
(MySQL ledger).

Phase 2 (2026-12-06): `plan_trip_days` (mcp_memory `roadtrip/preferences`
via an MCP-over-SSE client — mcp_memory serves SSE at `/sse`, not
streamable `/mcp`; prompt-provided limits win on conflict; memory-read
failure degrades to 500 mi / 8 h defaults with an in-output note),
`search_hotels` / `search_pois` / `place_details` (Places API New, caps
20/20/1, hotel rating ≥ 4.0 default filter, `min_rating` configurable),
and `apple_maps_links` (pure `maps://` deep-link builder — free, no
ledger row).

Phase 3 (2026-12-06): `render_map` is REAL against Google Static Maps
(legacy endpoint works on this project — unlike legacy Directions/DM):
numbered stop markers 1..n + an optional `path=enc:` polyline overlay
(long polylines are decoded/resampled/re-encoded down to ≤ 8000 chars —
Google 400s on multi-KB request URLs, live finding). The rendered PNG
is written atomically under `/home/chuck/data/roadtrip/maps/` (a subdir
of the ALREADY-mounted roadtrip data volume — no new compose mount) and
the tool returns container + host paths. All Phase 1–3 tools are real;
UNAVAILABLE responses now only occur for genuinely missing config.

EV tools are parked and NOT registered.

## Live-API findings (2026-12-06)

- chuck's Google project **denies the legacy Directions / Distance Matrix
  / Geocoding APIs** ("legacy API not enabled — switch to Routes API").
  Routing therefore uses **Routes API v2** (`routes.googleapis.com`):
  `directions/v2:computeRoutes` and `distanceMatrix/v2:computeRouteMatrix`.
- Routes v2 takes lat/lng, not address strings → addresses are geocoded
  first via **Places API (New)** text search (enabled), each geocode
  logged as its own ledger row (`google_api=places_geocode`, rate-card
  Places price). `X-Goog-FieldMask` is sent on every Places (New) call
  (Details GET uses the unprefixed field names).
- Legacy **Static Maps still works** (image/png verified) — Phase 3 uses
  it. Caveat found live: very long `path=enc:` polylines make Google
  reject the request URL (400) — `google/staticmap.py:shrink_polyline`
  resamples them down before the call.
- **render_map delivery spike (Phase 0/3):** FastMCP *does* support MCP
  image content blocks (tool returning `[TextContent, ImageContent]`
  serializes correctly — verified in-process on mcp 1.30.0), and
  `render_map(include_image_block=True)` exposes that path. But
  image-through-LiteLLM passthrough to chuck's chat client is
  UNVERIFIED (needs a live check; no keys created in this build), so the
  approved fallback ships as the default: PNG to the mounted
  `/home/chuck/data/roadtrip/maps/` dir + path returned (publish-file
  pattern). Documented follow-up: chuck's live image-block check via his
  LiteLLM key.
- **mcp_memory serves MCP over SSE at `/sse`** (POST /mcp is 404) —
  `memory_client.py` speaks MCP-over-SSE with the `mcp` SDK client and
  forwards the caller's Authorization header for per-caller scoping.

## Prefs memory schema (`roadtrip/preferences` in mcp_memory)

Salvaged from the retired requirements doc — the shape both users store
and `plan_trip_days` reads (prompt-provided values win on conflict):

```jsonc
// user: chuck (per-user, via mcp_memory)
{
  "max_miles_per_day": 600,
  "max_driving_hours_per_day": 10,
  "hotel_min_stars": 3,             // proxied as Places rating >= 4.0
  "hotel_max_nightly_usd": null,    // optional cap
  "vehicle": "sedan-ice",           // ref into family_vehicles (mcp-knowledge)
  "kids": [{ "age": 8 }, { "age": 5 }],
  "dietary": [],
  "must_avoid": ["long detours", "gas stations as stops"]
}

// family (mcp-knowledge, shared): family_vehicles
{
  "sedan-ice": { "type": "ice", "notes": "current family sedan" }
  // future EV: { "type": "ev", "battery_kwh": 75, "usable_range_mi": 280, "max_charge_kw": 150 }
}
```

## Prefs & degradation

`plan_trip_days` reads `roadtrip/preferences` from mcp_memory (JSON or
plain-text memories; prompt-provided `max_miles_per_day` /
`max_driving_hours_per_day` win on conflict). ANY memory failure →
defaults (500 mi / 8 h per day) + a `prefs_note` in the output — planning
never crashes on a memory outage.

## Paid-call flow

budget guard check → route-cache lookup → (geocode addresses →) API call
→ ledger row (cost + caller alias) → cache write-through. Cache hits are
served free (`est_cost_usd 0`, `google_api=cache_hit`) **even when the
budget is exceeded**; at ≥100% of the cap paid calls are refused with
`{"status": "BUDGET_EXCEEDED"}`; 70–99% embeds a warning in output. The
guard is **global across callers** (2026-12-06: one shared Google key —
$50/mo hard cap, $35 warn, matching chuck's Google Cloud budget + email
alert).
Caller identity: sha256-derived alias of the forwarded Authorization
header (`key-<12 hex>`), never the raw key; `unknown` when absent.

## Cost model (est_cost_usd per call, `config.py` rate card)

| google_api | est. USD | notes |
|---|---|---|
| `routes` | 0.005 | Routes API v2 computeRoutes |
| `distance_matrix` | 0.007 | computeRouteMatrix |
| `places_geocode` / `places` / `places_nearby` / `places_details` | 0.017 | Places API (New) — incl. address geocoding before Routes v2 |
| `staticmap` | 0.002 | render_map image |
| `cache_hit` | 0.000 | free; still ledgered |

"lat,lng" strings pass through geocoding free (no ledger row); address
strings cost one `places_geocode` row each. Free tools: `apple_maps_links`,
`usage_report`, `ping`.

## Metrics

`metrics.py` aggregates the ledger month-to-date and writes
`roadtrip.prom` atomically (tmp + `os.replace`, mode 0644) into BOTH
`/home/chuck/data/roadtrip/metrics/` (canonical) and the node-exporter
scrape dir `/home/chuck/data/security/metrics/` (mounted as
`/data/security-metrics`). The plan-of-record symlink was tested and does
NOT work: node-exporter runs as `nobody` and only bind-mounts the scrape
dir, so it cannot follow a symlink through `/home/chuck` (mode 0750) —
an identical copy is written instead (compose.monitoring.yml untouched).
Series: `roadtrip_api_calls_total{google_api}`, `roadtrip_est_cost_usd_month{user}` —
verified scraping through node-exporter into VictoriaMetrics.

## Migrations

Checked-in SQL under `migrations/` (no framework — locked decision
2026-12-06). Apply with the `ai` user against the `homelab` DB (values from
the repo `.env`; connect via the MYSQL_DB_HOST IP — `thor.local` is
IPv6-only from containers):

```bash
cd /home/chuck/homelab && set -a && . ./.env && set +a
mysql -h "$MYSQL_DB_HOST" -u "$AI_DB_USER" -p"$AI_DB_PASS" "$AI_DB_NAME" \
  < mcp/servers/roadtrip/migrations/001_roadtrip_tables.sql
```

Backups: the `homelab` schema is already dumped by
`scripts/backup-hosts/thor.json` — new tables are covered automatically.

## Env (homelab `.env`, never committed)

| key | phase | notes |
|---|---|---|
| `GOOGLE_MAPS_API_KEY` | 1–3 | one project/key per person; 4 APIs; billing + budget alert |
| `AI_DB_USER` / `AI_DB_PASS` / `AI_DB_NAME` | 0+ | reuse existing harness DB creds (homelab DB) |
| `ROADTRIP_MONTHLY_CAP_USD` | 1+ | default 50 (shared-key hard budget, chuck 2026-12-06); 70% ($35) warn / 100% hard stop |
| `ROADTRIP_METRICS_DIR` | 1+ | default `/data/roadtrip/metrics` (container path of the host drop dir) |
| `ROADTRIP_SECURITY_METRICS_DIR` | 1+ | default `/data/security-metrics` (node-exporter scrape dir copy) |
| `ROADTRIP_MAPS_DIR` | 3 | default `/data/roadtrip/maps` (render_map PNGs; host `/home/chuck/data/roadtrip/maps/` — existing mount, no new volume) |
| `ROADTRIP_HOST_DATA_DIR` | 3 | default `/home/chuck/data/roadtrip` (host view reported back as `host_path`) |

Missing config → server still starts (phase-0 wiring); planner tools return
a structured `UNAVAILABLE` — never a fallback, never a crash.

## Access

`family-mcp-full` (chuck + dylan + internal-service) — per-user behavior
comes from the `user` param + per-key usage ledger attribution, not the
access gate (locked decision 2026-12-06). Son: own machine/project/key
later.

## Transport

Streamable HTTP at `/mcp` (stateless), DNS-rebinding protection on —
filebridge idiom. LiteLLM-only over `ai-net`; no published ports.

## Budget guard (2026-12-06 final)

One shared Google Cloud key serves the family → the guard is **global
across callers**: $50/mo hard cap (chuck set the Google-side budget cap to
$50 with an email alert at $35), warn at 70% ($35), paid calls refused at
100% with `BUDGET_EXCEEDED` while cache reads + free tools keep serving.
Per-caller rows stay in the ledger for the accounting view. If a second
key/project lands (son), revisit per-key scoping.

## Decision log (salvaged from the retired requirements doc)

- Static map source: **Google Static Maps** (not Mapbox) — legacy endpoint
  verified working on this project.
- Rating→star proxy: **rating ≥ 4.0** = "3-star or better" default
  (configurable per user via `min_rating`); live pricing out of scope
  (Places gives price level only).
- Google billing: requirements originally said one project + one key per
  person; **superseded 2026-12-06 — one shared key**, $50/mo global cap
  (see Budget guard). Per-key scoping revisits when the son's key lands.
- Route cache: **in the MCP server, MySQL `homelab` DB**
  (`roadtrip_route_cache` + `roadtrip_usage`, `roadtrip_` prefix, checked-in
  migration SQL, no framework) — not files on disk.
- DB credentials: reuse the existing harness `ai` MySQL user; single-user
  local setup, least-privilege scoping not applied (accepted).
- Backups: `homelab` schema already covered by `scripts/backup-hosts/thor.json`.
- Son's preferences: **he seeds his own `roadtrip/preferences` on first
  use** — no pre-seeding by chuck.
- ABRP/Iternio: no free tier for the Planning API — **EV phase parked**;
  interim free-tier checkpoint design lives in Future work below.

## Future work (the old `mcp_roadtrip_todo.md`, retired 2026-12-06)

- [ ] **First real family trip through the proxy** — covers the two
      deferred verifications at once: image-through-LiteLLM for
      `render_map` (fallback: PNG path + publish-file pattern, already
      wired) and the LiteLLM E2E with a real family key (per-caller alias
      rows in the ledger + Grafana `user=` labels populate).
- [ ] **Son's increment** — own machine, own Maps project/key (his own
      credit), own `roadtrip/preferences` in mcp_memory (self-seeded per
      decisions log), own LiteLLM key so his usage is separate in the
      ledger. Then revisit per-key budget scoping.
- [ ] **General "MCP tooling & skills usage" Grafana dashboard** — the
      `roadtrip-usage` dashboard is its first instance; keep the
      `roadtrip_*`-style metric naming pattern when adding servers.
- [ ] **EV charging (parked)** — trigger: an EV enters `family_vehicles`
      in mcp_knowledge. Iternio Planning API has no free tier (email
      contact@iternio.com for pricing); interim free design: checkpoint
      `search_chargers` every ~150 mi. `plan_ev_route`/`search_chargers`
      are unregistered — a test asserts their absence.
- [x] Orchestration skill — shipped as `agents-skills/roadtrip-planner`
      (requirements §3.5 flow), registered in the LiteLLM Skill Hub
      2026-12-06.