# MCP Road Trip Planner — Build Plan (mcp_roadtrip_todo.md)

> Source requirements: `mcp_roadtrip_requirements.md` (2026-12-06).
> Status: **SHIPPED 2026-12-06 — Phases 1–4 complete.** Tests green
> (62), container deployed, live-test spend $0.349 (< $1 budget). Phase 4
> orchestration skill `roadtrip-planner` written + Skill Hub-registered.
> Grafana "Roadtrip — Maps API Usage & Spend" dashboard live.
> **Budget (chuck, 2026-12-06): $50/mo hard cap on the Google side** (with
> email alert at $35) — mirrored in the server guard (global across
> callers, warn at 70%). Still open: image-through-LiteLLM live check
> (chuck's first real trip through the proxy covers it) and the
> LiteLLM-apply E2E with a real family key (same event).
> EV phase **skipped** (no EV in family; Iternio has no free tier) —
> interim design parked in requirements §3.2.
> New MCP server (`mcp_roadtrip`) on Thor: trip routing + per-user
> constraints (from `mcp_memory`), hotels/POIs (Google Places), static map +
> Apple Maps deep links, MySQL-backed route cache + usage ledger with a
> hard $200/mo-per-user budget guard. EV phase **skipped** (no EV in family;
> Iternio has no free tier) — interim design parked in requirements §3.2.

## 0. Current-state findings (surveyed 2026-12-06)

- **House MCP pattern:** Python 3.12 servers in `mcp/servers/<name>/`
  (pyproject + Dockerfile + server.py), built by `compose/compose.mcp.yml`
  onto `ai-net`; newest two servers use **streamable HTTP at `/mcp`** —
  follow that idiom.
- **LiteLLM registration:** `litellm/config.yml` `mcp_servers:` (15 today);
  apply via `scripts/litellm-config-apply.sh` (force-recreate; severs
  sessions → approved window). Per-key access via **access groups**
  (`PUT /v1/unified_access_group`); family keys currently share
  `family-mcp-full`.
- **MySQL reality check (requirements §8B named a repo that no longer
  matches reality — resolved by chuck 2026-12-06):**
  - The requirements said migrations go through the
    `choukalos/homelab-ai-harness` repo. That repo is **not cloned anywhere
    on Thor**, and the legacy AI Harness was **decommissioned 2026-08-25**.
  - **Decision (chuck): `roadtrip_*` tables go in the existing `homelab` DB
    (user `ai`) with checked-in SQL migrations** — no harness tooling,
    no new DB. `scripts/backup-hosts/thor.json` already dumps
    `mysql/homelab`, so **backups are automatic** (requirements §8B
    "backups" item resolves itself; verify on the next backup run).
  - Connection: reuse `AI_DB_USER`/`AI_DB_PASS` from the repo `.env`
    (grants: `ai` user on the `homelab` DB — accepted risk, single-user
    setup, per requirements §8B). Note `thor.local` resolves IPv6-only from
    containers — connect via `192.168.4.54` (the `mcp_mysql` idiom).
- **Reuse targets verified live:** `mcp_memory` (user prefs), `mcp_knowledge`
  (family_vehicles KB), `mcp_mysql` (ad-hoc SQL / usage_report) all running.
- **Multi-user:** one server, `user` param on preference-sensitive tools.
  Son's machine/key is a later increment (chuck-only first — Q4).

## 1. Scope (build phases 1–3; EV parked)

| Tool | Backend | Notes |
|---|---|---|
| `get_route` | Google Directions | distance, duration, encoded polyline, per-leg |
| `plan_trip_days` | Directions + memory | daily legs honoring user's `max_miles_per_day` / `max_driving_hours_per_day` from `mcp_memory`; prompt-provided constraints win on conflict; overnight stops auto-fed to hotel search |
| `distance_matrix` | Distance Matrix | compare stop options |
| `search_hotels` | Places (New) | rating ≥ 4.0 default star proxy (configurable per user), price level only — no live pricing |
| `search_pois` | Places (New) | category + radius, family-relevant |
| `place_details` | Places (New) | hours, photos, top reviews |
| `render_map` | Static Maps | numbered-stop image (see Q3 — image return through LiteLLM needs a spike) |
| `apple_maps_links` | — | `maps://` deep links, full route + per-stop |
| `usage_report` | MySQL ledger | month-to-date spend per user |

Never built: `plan_ev_route` / `search_chargers` (phase 4 parked).
Agent-level orchestration (§3.5 of requirements) is a **skill/prompt
template**, not an MCP tool — separate follow-up after Phase 3.

### Data layer (MySQL, `homelab` DB — pending Q1)

- `roadtrip_route_cache` — key (user, origin, destination, waypoints,
  vehicle); full response + polyline.
- `roadtrip_usage` — one row per **paid** call: user, tool, google_api,
  timestamp, est_cost_usd (rate card from requirements §1).
  **Plus (chuck 2026-12-06): caller identity** — the server registers with
  `extra_headers: [Authorization]` in LiteLLM (mcp_sessions/mcp_skills
  idiom), so the ledger also records the **LiteLLM key alias** of the
  caller (never the raw key — alias/token-hash only). This ties usage to
  the existing per-key cost dashboards even when the `user` param and the
  key disagree.
- Migration = checked-in SQL under `mcp/servers/roadtrip/migrations/`
  applied by a small documented script (chuck decision 2026-12-06 — no
  migration framework).
- Budget guard: monthly spend per user vs $200 free-credit cap; 80% →
  warning embedded in tool output; 100% → hard stop on paid calls (cache
  hits + free tools still served).

### Metrics (chuck 2026-12-06 — Grafana visibility is a hard requirement)

Going over the Google Maps quota/cap incurs real cost, and we block at 100%,
so usage must be *observable*, not just guarded:

- **Per-call counters + est. spend** exported via the existing Grafana
  textfile-metrics pattern (Phase 10/11 idiom — `node_textfile_dir` scrape):
  `roadtrip_api_calls_total{google_api,user}` and
  `roadtrip_est_cost_usd_month{user}`. Written by the server (or a tiny
  sidecar sync from the ledger) into the metrics drop dir.
- Grafana panels: call rate per API (Directions / Distance Matrix / Places /
  Static Maps), month-to-date spend vs the $200 cap, cache hit rate
  (paid vs cached), and per-caller-key breakdown.
- Alerts (Phase 10/11 alert path): warn at 80% of cap; the 100% hard stop
  itself logs an anomaly line.
- **Future (separate effort, ticketed not built here): a general
  "MCP tooling & skills usage" Grafana dashboard** across all servers —
  this roadtrip dashboard is its first instance; design it so the panels
  generalize.

## 2. Deployment shape (target)

```
mcp/servers/roadtrip/
  server.py                 # streamable HTTP /mcp; tool registration
  config.py                 # env-driven; fail-fast on missing GOOGLE_MAPS_API_KEY
  google/{directions,places,staticmap}.py
  cache.py                  # roadtrip_route_cache read/write
  usage.py                  # ledger + budget guard + usage_report
  memory_client.py          # mcp_memory access for user prefs (HTTP, ai-net)
  migrations/001_roadtrip_tables.sql
  pyproject.toml, Dockerfile, tests/
compose/compose.mcp.yml     # + mcp_roadtrip service (ai-net, uid 1000)
.env                        # + GOOGLE_MAPS_API_KEY (chuck), AI_DB_* reuse
litellm/config.yml          # + mcp_roadtrip entry (streamable http)
```

## 3. Phases

### Phase 0 — Decisions + scaffold + spike (≈1.5 h) — **DONE except render_map spike**
- [x] Decisions locked 2026-12-06 (chuck): `homelab` DB + checked-in SQL;
      `family-mcp-full` access; per-key usage tracking; Grafana counters;
      render_map spike approved.
- [x] Project scaffold per house pattern (`mcp/servers/roadtrip/`);
      config fail-closed; Dockerfile + compose service; container Up on
      `ai-net` (0.0.0.0 bind fix as office_admin); live smoke: initialize →
      tools/list (10) → tools/call ping + get_route stub.
- [x] **render_map spike (30 min, chuck approved): DONE 2026-12-06** —
      FastMCP (mcp 1.30.0) DOES serialize MCP image content blocks
      (tool returning `[TextContent, ImageContent]` verified in-process);
      `render_map(include_image_block=True)` exposes that path. Image-
      through-LiteLLM passthrough is UNVERIFIED (needs a live check;
      no keys created in this build) → the approved fallback ships as
      the default: PNG written to the mounted
      `/home/chuck/data/roadtrip/maps/` dir + path returned. Follow-up:
      chuck's live image-block check via his LiteLLM key.
- [x] Migration SQL for `roadtrip_route_cache` + `roadtrip_usage` (incl.
      caller-key-alias column) — `migrations/001_roadtrip_tables.sql`,
      **applied to `homelab` 2026-12-06** (both tables verified; `ai` user
      grants fine, no scoping needed for single-user).
- [x] Backup coverage: tables live in the `homelab` schema = already in
      the thor.json `mysql/homelab` dump; nothing to add (office_admin's
      ai-admin dir added to the `misc` tar separately).

**Exit:** ✅ container healthy (stub surface only); tables exist with
expected schema; tests 3/3 green. Proxy registration completes at the
LiteLLM apply (staged 2026-12-06: `family-mcp-full` updated to 16 servers;
`litellm/config.proposed.yml` has both new servers).

### Phase 1 — Routing + memory integration (≈2–3 h)
- [x] `get_route`, `distance_matrix` — REAL 2026-12-06. NOTE: chuck's
      project DENIES the legacy Directions/Distance Matrix APIs ("legacy
      API not enabled") — built on **Routes API v2** instead
      (`directions/v2:computeRoutes`, `distanceMatrix/v2:computeRouteMatrix`);
      Routes v2 needs lat/lng, so addresses are geocoded via Places (New)
      text search first (each geocode = its own ledger row,
      `places_geocode`). Live-verified: Austin→Denver 911 mi / 13h55m;
      1×2 matrix OK; identical re-runs → cache hit $0.
- [x] Route cache: write-through on every paid call, read-before-call;
      cache hits recorded as $0 in the ledger (verified in DB: `cache_hit`
      rows, `est_cost_usd 0`, `cache_hit=1`).
- [x] `plan_trip_days`: REAL 2026-12-06 — mcp_memory prefs client +
      day splitting + prompt-wins + degradation note (see Phase 2 notes).
- [x] Usage ledger (per-user spend + **per-key caller alias** — sha256
      alias of the forwarded Authorization header, never the raw key,
      `unknown` when absent) + budget guard (80% warn / 100% hard stop —
      unit-tested at both thresholds; live-tested with a simulated
      $250 row: paid call refused `BUDGET_EXCEEDED`, cache read +
      `usage_report` still served; row deleted after the test) +
      `usage_report`; textfile metrics export wired (`metrics.py`:
      `roadtrip_api_calls_total{google_api}`, `roadtrip_est_cost_usd_month{user}`;
      atomic writes into `/home/chuck/data/roadtrip/metrics/` + a copy in
      the node-exporter scrape dir — the planned symlink does NOT work:
      node-exporter runs as `nobody`, cannot follow a symlink through
      `/home/chuck` (0750); verified scraping into VictoriaMetrics).
- [x] LiteLLM registration (`extra_headers: [Authorization]`) +
      `family-mcp-full` access-group update — **done at the 2026-12-06
      14:08 UTC apply** (config committed; gate verified: chuck + dylan
      keys see the 10 tools). Per-key rows distinguish callers by design
      (alias from the header). Remaining: E2E with a real family key —
      folds into chuck's first real trip through the proxy.
- [x] Cost check: real spend for the test trip logged and sane (cents);
      Grafana counters show it. **Live-test spend 2026-12-06: $0.199
      Phase 1 + ~$0.107 Phase 2 (3 geocodes + 1 route for the waypoint
      plan_trip_days; hotels/POIs/details $0.017 each) + $0.043 Phase 3
      (2 geocodes + 1 route re-run + 2 static maps) — month-to-date
      $0.349, well under the $1 test budget** (Phase-1 est: 11 geocodes ×
      $0.017 + 1 route $0.005 + 1 matrix $0.007; all rows in
      `roadtrip_usage`, totals match `usage_report`).

**Exit:** "plan my trip" flow works with real Google data, respects memory
limits, cache prevents double-payment on replan, budget guard fires in a
simulated test (fake ledger row near cap), Grafana shows the counters.
→ routing + cache + ledger + guard + counters ✅; `plan_trip_days`/memory
prefs still outstanding (tracked above).

### Phase 2 — Hotels & POIs (≈2 h)
- [x] `search_hotels` (rating ≥ 4.0 proxy, per-user min configurable via
      `min_rating` param; client-side filter — Places (New) text search has
      no server-side rating filter), `search_pois` (searchNearby by type,
      `family` → amusement_park/zoo/museum), `place_details` (GET
      /v1/places/{id}, unprefixed FieldMask; hours/photos/top reviews).
      All budget-guarded, ledgered (`places` / `places_nearby` /
      `places_details` rows verified in DB 2026-12-06), FieldMask on every
      call. Live-verified Amarillo hotels + Denver family POIs.
- [x] Hotels auto-composed from `plan_trip_days` overnight stops + derived
      dates (requirements §3.1): `plan_trip_days` is REAL — reads
      `roadtrip/preferences` from mcp_memory (MCP-over-SSE client;
      mcp_memory serves SSE at /sse, NOT streamable /mcp — the earlier
      /mcp assumption corrected), prompt-provided limits win on conflict
      (live-verified 400 mi override), day splitting honors miles+hours
      limits (exact-fit + zero-buffer unit-tested), overnight stops carry
      check_in/check-out dates ready to feed `search_hotels`. Memory-read
      failure degrades to defaults (500 mi / 8 h) with an in-output
      `prefs_note` — live-verified with a forced bad memory URL, never
      crashes. Live run with chuck's stored prefs (600 mi / 10 h / 4.0
      stars, seeded via memory_remember 2026-12-06) used them.
- [x] **Validation item (requirements §8C):** rating ≥ 4.0 proxy checked
      against real hotel results (Amarillo, TX live run 2026-12-06):
      filter returned 11 hotels, ratings 4.1–4.5, all genuine mid-scale
      chains (Hyatt Place, Drury Inn, Holiday Inn Express, Country Inn,
      Cactus Cove) — the proxy reads sane for road-trip lodging; no
      sub-4.0 leakage. `priceLevel` is frequently absent from live
      results (Google omits when unknown) — price LEVEL best-effort only.
- [x] Caps: hotels 20, POIs 20, details 1 — enforced client-side and
      visible in responses (`cap` field); live POI call hit the 20 cap
      exactly (Google returned more).

**Exit:** ✅ overnight-stop hotel search returns real candidates near the
stop (Amarillo live run); proxy validation documented above; ledger
accurate (Phase-2 places rows + plan_trip_days route/geocodes match
usage_report; month-to-date $0.306 < $1 test budget).

### Phase 3 — Maps output (≈1–2 h)
- [x] `apple_maps_links`: REAL (built with Phase 2) — pure URL-encoded
      `maps://` + https deep links, full route + per-stop; round-trip
      decode unit-tested; free, no ledger row.
- [x] `render_map`: REAL 2026-12-06 — Google Static Maps (legacy endpoint
      works on this project), numbered markers 1..n, `path=enc:` polyline
      overlay with live-discovered caveat: Google 400s on very long
      request URLs (17 KB Austin→Denver polyline) — `shrink_polyline`
      decodes/resamples/re-encodes down to ≤ 8000 chars. Delivery per the
      Phase-0 spike outcome: PNG written atomically to the ALREADY-mounted
      `/home/chuck/data/roadtrip/maps/` dir (no new compose volume), path
      + host path returned; `include_image_block=True` returns an MCP
      image content block (FastMCP-verified; LiteLLM passthrough is the
      documented follow-up). Ledgered `staticmap` $0.002/call, budget-
      guarded; "lat,lng" stops + coords resolve free (no geocode rows).
      Live-verified: Austin→Denver map PNG (1280×1280, valid magic,
      labeled stops 1–2 + route overlay) over JSON-RPC HTTP.
- [x] `apple_maps_links`: deep links for full route + each stop (shipped
      with Phase 2; round-trip tested).
- [x] E2E: full trip → map image + links at the SERVER level (live
      JSON-RPC smoke 2026-12-06: get_route → render_map w/ polyline →
      valid PNG + links). Agent presentation via LiteLLM rides the
      pending apply-window E2E item (Phase 1) + the image-block follow-up.

**Exit:** ✅ map PNG + tappable Apple Maps links generated live; chuck's
phone-side presentation waits on the LiteLLM apply window + his live
image-block check (documented follow-ups, no keys created here).

### Phase 4 — Orchestration skill (≈1 h, after Phase 3)
- [x] Skill written 2026-12-06: `agents-skills/roadtrip-planner/SKILL.md`
      (requirements §3.5 flow — resolve user → plan → hotels/POIs →
      maps+links → present; partial re-runs on edits; cost sense incl.
      the $50/$35 cap; EV branch omitted — parked). Frontmatter guard
      7/7 OK; **registered + enabled in the LiteLLM Skill Hub**
      (`skill-hub-register.sh`: 1 added, 0 failed).

### Parked — EV charging (requirements §3.2 / §8A)
No build. Trigger: an EV enters `family_vehicles` in `mcp_knowledge`.
Then: email contact@iternio.com for pricing; decide Iternio Planning API vs
the interim checkpoint design (charger search every ~150 mi, ~5 mi radius,
30-min default stops). `search_chargers` (free endpoint) is the only piece
worth building early if pricing is bad.

## 4. Integration checklist

- [x] `mcp/servers/roadtrip/` built + tests green (Phase 1: 27 tests;
      Phase 3 closeout: 62 tests, in-container pytest green 2026-12-06)
- [x] MySQL tables migrated (chosen DB) + grants + backup verified
- [x] `.env`: GOOGLE_MAPS_API_KEY (chuck project); AI_DB_* reused
      (2026-12-06: legacy Directions/DM/geocode DENIED on the project —
      server built against Routes API v2 + Places (New) instead; Static
      Maps legacy still works)
- [~] compose service up (2026-12-06, Phase-3 build deployed); LiteLLM
      entry applied in approved window — STILL PENDING (staged; apply
      severs sessions)
- [x] `family-mcp-full` access-group update (2026-12-06: 16 servers);
      usage rows carrying caller key alias — wiring lands in Phase 1
      (stub surface has no ledger writes yet)
- [x] Budget guard tested (simulated near-cap/over-cap): unit tests at both
      thresholds + live refusal test with a fake ledger row
      (2026-12-06, row deleted after). **Cap reset 2026-12-06 (chuck):**
      Google Cloud budget lowered to **$50/mo hard cap** with email alert at
      **$35**; guard is now GLOBAL across callers (one shared key), warn at
      70%. Grafana "Roadtrip — Maps API Usage & Spend" dashboard live
      (grafana/dashboards/roadtrip-usage.json, thresholds $35/$50);
- [x] usage_report returns month-to-date spend (live-verified; totals
      match `roadtrip_usage` rows)
- [ ] Son increment ticketed (own machine, own Maps project/key, own
      `roadtrip/preferences` in mcp_memory — self-seeded per decisions log;
      his own LiteLLM key keeps his usage separate in the ledger)
- [ ] Future ticket: general MCP tooling & skills Grafana dashboard
- [~] Docs: README ✅ finalized 2026-12-06 (usage, env, cost model, budget
      guard, metrics, render_map delivery + maps dir), todo doc ✅; still
      open: requirements status, skill for §3.5 flow, security
      review pass (secrets, compose interpolation)

## 5. Test plan (summary)

- Unit: cache keying + hit path, budget-guard thresholds, plan_trip_days
  leg-splitting math (incl. limit edge cases: exact-fit day, zero-buffer),
  deep-link encoding.
- Integration (real key): get_route/distance_matrix real call → ledger row;
  replan → cache hit, $0; plan_trip_days with chuck prefs; hotels near a
  real overnight stop; usage_report totals match ledger.
- Negative: missing API key → fail-closed; budget 100% → paid calls refused,
  cache reads still served; unknown user in prefs → falls back to prompt
  constraints (prompt wins) without crashing.
- Cost: total test spend measured and logged (expect < $1).

## 6. Out of scope

EV tools (parked), live hotel pricing, flight/transport modes other than
driving, son's onboarding (separate increment), any write-back to
calendar/email.

## 7. Rollback

- `docker compose` down the service; remove litellm `mcp_servers` entry +
  re-apply (`litellm-config-rollback.sh` on failure).
- Drop `roadtrip_*` tables (prefix-isolated — nothing else touches them).
- Revoke the Google Maps key in Cloud Console.
- No public surface changes; no security-registry changes.

## 9. Build order (agreed 2026-12-06)

**Roadtrip builds second — after office admin ships.** Rationale: office
admin (`mcp_admin_todo.md` §9) is smaller and exercises the same
integration spine (new streamable-HTTP server, LiteLLM apply window) with
lower stakes; roadtrip's heavier pieces (MySQL migration, budget guard,
Grafana metrics, render_map spike) start with cleaner mechanics. Chuck's
Maps-key steps (§8A) can happen in parallel whenever convenient — needed
before roadtrip Phase 1's live test.

## 8. Decisions (locked 2026-12-06, chuck)

- **DB: existing `homelab` DB (user `ai`), checked-in SQL migrations** —
  no harness tooling revival, no new DB; backups automatic via
  `scripts/backup-hosts/thor.json`.
- **Maps key: manual prerequisite** — instructions in §8A.
- **render_map: Phase-0 spike approved** (image-through-LiteLLM probe, 30
  min; publish-to-disk fallback if it fails).
- **Access: straight into `family-mcp-full`** (dylan included) — but
  per-user behavior is driven by the `user` param + per-key usage tracking,
  not by the access gate. Expect chuck as the primary user; the design
  doesn't hardcode him.
- **Usage tracking: per LiteLLM key** (caller alias in the ledger, never
  the raw key) so it reconciles with the existing per-key cost dashboards —
  plus the Grafana counters section (§1). Guard = block at the cap; the
  dashboard exists so we understand usage *before* the block matters.

## 8A. Manual prerequisite steps (chuck) — DONE 2026-12-06

**Google Maps Platform (one project + one key) — complete:**
1. Project created with billing attached. **Budget cap set to $50/mo
   (hard) with email alert at $35** (chuck, 2026-12-06) — stricter than
   the $200/mo free credit; the server guard mirrors it ($50 cap, 70%
   warn, global across callers).
2. APIs enabled — note: legacy Directions/Distance Matrix were **denied on
   the project**, so the server uses **Routes API v2** + Places API (New)
   + Static Maps (worker adaptation, documented in the README).
3. API key created → 4. restricted → 5. supplied as `GOOGLE_MAPS_API_KEY`
   in `.env` (never committed).
6. Sanity check happened implicitly: Phase 1 live tests ran on the real
   key (total live spend $0.349).

That's the only dashboard work. (Son, when he arrives, repeats 1–5 in his
own project — his own $200/mo credit; the server takes his key via his own
`.env` on his machine, or his own LiteLLM key against the same Thor server
if he consumes remotely.)