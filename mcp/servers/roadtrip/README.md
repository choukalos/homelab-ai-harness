# mcp_roadtrip — family road-trip planner (Phases 1–2 live)

Plan: `mcp_roadtrip_todo.md` · requirements: `mcp_roadtrip_requirements.md`.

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

Remaining UNAVAILABLE stub: `render_map` (Phase 3; legacy Static Maps
verified working on this project). EV tools are parked and NOT registered.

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
- Legacy **Static Maps still works** (image/png verified) — Phase 3 can
  use it as-is.
- **mcp_memory serves MCP over SSE at `/sse`** (POST /mcp is 404) —
  `memory_client.py` speaks MCP-over-SSE with the `mcp` SDK client and
  forwards the caller's Authorization header for per-caller scoping.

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
`{"status": "BUDGET_EXCEEDED"}`; 80–99% embeds a warning in output.
Caller identity: sha256-derived alias of the forwarded Authorization
header (`key-<12 hex>`), never the raw key; `unknown` when absent.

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
| `ROADTRIP_MONTHLY_CAP_USD` | 1+ | default 200 (Google free credit); 80% warn / 100% hard stop |
| `ROADTRIP_METRICS_DIR` | 1+ | default `/data/roadtrip/metrics` (container path of the host drop dir) |
| `ROADTRIP_SECURITY_METRICS_DIR` | 1+ | default `/data/security-metrics` (node-exporter scrape dir copy) |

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