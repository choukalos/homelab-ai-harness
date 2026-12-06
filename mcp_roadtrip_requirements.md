# Road Trip Planner — MCP Requirements

MCP server(s) to plan family road trips: start + destination + per-user constraints
(drive limits, hotel quality, vehicles, kid preferences), with EV-aware routing,
hotel/POI discovery, and map output (static image + Apple Maps deep links).

**Build location: Thor.**

---

## 1. API Keys & Cost Model

| # | Provider | What it's for | How to get it | Cost |
|---|----------|---------------|---------------|------|
| 1 | **Google Maps Platform** — **one project + one key per person** (chuck, son) | Routing, distances, hotels, POIs, static maps | 1. Go to https://console.cloud.google.com → create/select a project<br>2. **APIs & Services → Enable APIs**: Directions API, Distance Matrix API, Places API (New), Static Maps API<br>3. **Credentials → Create API key**<br>4. Restrict the key: Application restrictions (as needed) + API restrictions (only the 4 APIs above) | Billing required. Directions ~$5/1k, Distance Matrix ~$7/1k, Places (New) ~$17/1k (text search; hotel category), Static Maps ~$2/1k. **$200/month free credit per project** (not a one-time credit) — a typical planning session costs cents; usage is tracked against this cap (see §7). |
| 2 | **ABRP / Iternio** (abetterrouteplanner.com) | EV-aware route planning (charging stops, SOC, stop durations) + charger search | 1. Contact contact@iternio.com (or abetterrouteplanner.com/resources/api) to obtain an API key<br>2. API base: `api.iternio.com`, docs: https://api.iternio.com/swagger-ui/#/ + Postman collections (Planning v1/v2, Telemetry) | **No published free tier** (verified 2025-11): Planning API = small setup cost + per-successful-plan fee; all other endpoints (e.g. charger search) are free with a key. Telemetry-only keys are free. **Decision: defer EV phase until we have an EV** — then contact Iternio for a key and confirm personal-use pricing. Fallback if pricing is unacceptable: self-hosted OSRM + manual charger stops via Places. |

**Key handling:** env vars only (`GOOGLE_MAPS_API_KEY`, `ITERNIO_API_KEY`), loaded from a
`.env` on Thor that is never committed. No keys in code or prompts. Each person's
machine has their own `.env` with their own keys.

---

## 2. Reuse Existing Capabilities (do NOT build)

| Capability | Existing tool | Notes |
|------------|---------------|-------|
| **User preferences / memory** | `mcp-memory` (`memory_remember`, `memory_search`, `memory_list`) | Per-user preferences (chuck, son) live here. **No new preferences store.** |
| **Shared family knowledge** | `mcp-knowledge` (`kb_search`, `kb_add_fact`, `kb_get_document`, `kb_overview`) | Family vehicles, must-visit/must-avoid lists, trip history. |
| General web research | `web_search` / `web_fetch` (SearXNG) | "Things to do near X" research, fallbacks. |

### Memory schema (what gets stored, per user)

Stored via `mcp-memory` with a stable tag/namespace so the planner can query it,
e.g. `roadtrip/preferences`:

```jsonc
// user: chuck
{
  "max_miles_per_day": 600,
  "max_driving_hours_per_day": 10,
  "hotel_min_stars": 3,
  "hotel_max_nightly_usd": null,        // optional cap
  "vehicle": "sedan-ice",               // ref into family_vehicles
  "kids": [{ "age": 8 }, { "age": 5 }],
  "dietary": [],
  "must_avoid": ["long detours", "gas stations as stops"]
}

// family (mcp-knowledge, shared): family_vehicles
{
  "sedan-ice": { "type": "ice", "notes": "current family sedan" },
  // future: "ev-xxx": { "type": "ev", "battery_kwh": 75, "usable_range_mi": 280, "max_charge_kw": 150 }
}
```

**No EV in the family yet** — vehicle list is forward-looking. When a vehicle is
ICE-only, the EV planner is skipped and plain routing is used.

---

## 3. Tools to Build

### 3.1 Routing (Google Directions + Distance Matrix)

| Tool | Inputs | Outputs |
|------|--------|---------|
| `get_route` | origin, destination, waypoints?, avoid_tolls? | distance, duration, polyline (encoded), per-leg summary |
| `plan_trip_days` | origin, destination, waypoints[], **user** | daily legs: date, start/end, miles, drive time, overnight stop suggestion — respecting that user's `max_miles_per_day` / `max_driving_hours_per_day` from memory |
| `distance_matrix` | origins[], destinations[] | compare route/stop options |

- `plan_trip_days` reads the user's limits from `mcp-memory` (fall back to prompt-provided constraints; prompt wins on conflict).
- Overnight stop cities are chosen by the planner (midpoint of each day's leg) and passed automatically to hotel search with the derived dates.

### 3.2 EV Charging (A Better Routeplanner / Iternio)

| Tool | Inputs | Outputs |
|------|--------|---------|
| `plan_ev_route` | origin, destination, vehicle (from memory), user | route with charging stops: location, connector, power, stop duration, SOC at arrival/departure |
| `search_chargers` | lat, lng, radius_km, min_power_kw? | charger list (name, power, connector, price, hours) |

- Skipped automatically when the user's vehicle is ICE (current default).
- Vehicle specs come from `family_vehicles` in `mcp-knowledge`.
- **Phase 4 is SKIPPED for now** — no EV in the family and no free tier for the
  Iternio Planning API (setup cost + per-plan fee).

**Future phase (when an EV arrives) — interim design if Iternio pricing is unacceptable:**

- Skip `plan_ev_route` (Iternio Planning API); keep `search_chargers` (free with
  an Iternio key) and drive charging-stop logic from plain routing:
  - Insert a charger-search stop every **~150 miles** of accumulated driving
    (tunable per vehicle: default = 60–70% of usable range from `family_vehicles`).
  - At each checkpoint, `search_chargers` within a **~5-mile** radius of the
    route point; prefer fastest connector / highest power; merge the chosen
    charger into the day's legs as a timed stop (default 30 min).
  - If no charger in radius, extend the search radius (5 → 10 → 15 mi) and flag
    the stop as a detour in the plan.
  - This gives "good enough" EV planning with free-tier-only APIs; revisit the
    Iternio Planning API when battery/SOC accuracy actually matters.

### 3.3 Hotels & POIs (Google Places)

| Tool | Inputs | Outputs |
|------|--------|---------|
| `search_hotels` | point/area (from that night's stop), dates (auto from plan_trip_days), min_stars (from user memory), max_price_usd? | name, rating, price level, distance from stop, place_id |
| `search_pois` | lat, lng, category (attraction/restaurant/park/family), radius_km | family-relevant stops |
| `place_details` | place_id | hours, photos, top reviews |

- Hotels: 3★+ enforced via min rating filter (Places has no star count; use rating
  ≥ 4.0 as the default proxy for "3-star or better" — configurable per user).
- Live pricing is out of scope (Places gives price level $–$$$$ only).

### 3.4 Maps Output

| Tool | Inputs | Outputs |
|------|--------|---------|
| `render_map` | stops, polyline | static map **image** (Google Static Maps) with numbered stops — returned as an image the agent can display |
| `apple_maps_links` | origin, destination, waypoints | `maps://` deep links: full route + per-stop, so the phone opens Apple Maps turn-by-turn |

- Apple Maps has no public API — deep links + static image is the integration.

### 3.5 Planner orchestration (agent-level, not an MCP tool)

A prompt template / skill that drives the flow:

1. Resolve user → load preferences (`mcp-memory`) + vehicles (`mcp-knowledge`)
2. `plan_trip_days` → daily legs
3. Per overnight stop → `search_hotels` (dates auto), `search_pois` for the day
4. If vehicle is EV → `plan_ev_route` per leg, merge charging stops into legs
5. `render_map` + `apple_maps_links`
6. Present plan; on user edits, re-run only affected steps

---

## 4. Multi-User

- **chuck** (this machine) and **son** (own machine, own API key) each get the
  same server; preferences are per-user in `mcp-memory`, family data (vehicles,
  must-visits) is shared in `mcp-knowledge`.
- Server takes a `user` parameter on all preference-sensitive tools; never
  hardcodes a user.

## 5. Build Phases

1. **Routing** — `get_route`, `plan_trip_days`, `distance_matrix` + memory integration (usable "plan my trip" flow)
2. **Hotels & POIs** — `search_hotels`, `search_pois`, `place_details`
3. **Maps** — `render_map`, `apple_maps_links`
4. **EV charging — SKIPPED for now** (no EV in family; Iternio Planning API has no free tier). Interim free-tier design in §3.2 (checkpoint `search_chargers` every ~150 mi, ~5 mi radius). Revisit when an EV enters `family_vehicles`.

## 6. Decisions Log

- [x] Static map source: **Google Static Maps** (not Mapbox).
- [x] Rating→star proxy: **rating ≥ 4.0** confirmed as the "3-star or better" default.
- [x] Google billing: **one project + one API key per person** (chuck, son); each gets their own $200/month free credit.
- [x] Route caching: **in the MCP server**, stored in the **AI-Harness MySQL DB** (backed up) — not files on disk. Cache keyed by (user, origin, destination, waypoints, vehicle).
- [x] Son's preferences: **son seeds his own `mcp-memory` preferences on first use** — no pre-seeding by chuck.
- [x] ABRP/Iternio: **no free tier for the Planning API** (setup cost + per-plan fee). **EV phase skipped for now**; interim free-tier design: checkpoint `search_chargers` (free endpoint) every ~150 mi, ~5 mi radius — see §3.2.

## 7. Usage Tracking & Budget Guard

- Every paid Google API call is logged to the AI-Harness MySQL DB: `user`, `tool`,
  `google_api`, `timestamp`, estimated cost (from the rate card above).
- The MCP server tracks monthly spend per user/project against the **$200/month
  free-credit cap**; at 80% it warns in tool output, at 100% it hard-stops paid
  calls (free-tier-safe tools like cached lookups still work).
- A small `usage_report` tool (or ad-hoc SQL) shows month-to-date spend per user.
- This makes "stay on free tier" an enforced property, not a hope.

## 8. Open Items

### A. Iternio (EV phase — parked)

- [ ] When an EV is bought: email contact@iternio.com for a personal-use key; ask about setup-fee waiver and per-plan rate. Decide then between Iternio Planning API vs the interim checkpoint design (§3.2).

### B. AI-Harness MySQL DB — RESOLVED (2025-11-26)

The MCP server needs two kinds of tables in the AI-Harness MySQL DB (backed up):

1. **Route cache** (`roadtrip_route_cache`) — keyed by (user, origin, destination, waypoints, vehicle); stores
   the full route response + polyline so repeated/replanned trips don't re-pay Google.
2. **Usage ledger** (`roadtrip_usage`) — one row per paid Google API call: `user`, `tool`,
   `google_api`, `timestamp`, `est_cost_usd`; powers the §7 budget guard and `usage_report`.

Decisions:

- [x] **Schema**: share the existing AI-Harness schema; all tables use a `roadtrip_` prefix.
- [x] **Credentials**: reuse the existing harness MySQL user (single-user setup — chuck). No new MySQL user.
- [x] **Location**: MySQL is bare-metal on Thor; the MCP server runs on Thor and connects locally (same as other harness/MCP MySQL access).
- [x] **Security**: follow the same security pattern as other MCP/harness MySQL access —
      credentials via env vars / `.env` (never in code, prompts, or committed files);
      least-privilege grants on the tables if the harness user can be scoped (otherwise
      document the reuse as an accepted risk for a single-user local setup).
- [x] **Migrations**: follow the AI-Harness migration tooling as best practice (repo:
      https://github.com/choukalos/homelab-ai-harness) — add the `roadtrip_` tables via the
      harness's existing migration mechanism, not ad-hoc SQL.
- [ ] **Backups**: double-check the DB backup script on Thor explicitly includes the
      `roadtrip_` tables (or the whole schema) — verify after migrations land.

Implementation note: this is a **harness improvement/tooling** task — hand off to Thor
(homelab-ai-harness repo) for: migration(s) creating `roadtrip_route_cache` +
`roadtrip_usage`, backup-script verification, and any connection-credential plumbing the
MCP server needs.

### C. Phase 2 validation

- [ ] Validate rating ≥ 4.0 proxy against real hotel results during Phase 2 (first live `search_hotels` run).
