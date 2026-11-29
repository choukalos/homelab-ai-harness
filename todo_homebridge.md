# Todo — Homebridge activity history → data-hub (household pattern analysis)

- date: 2026-11-29
- status: **DRAFT / ON HOLD** — chuck is not yet convinced this is worth
  building; recon + design are done (below), nothing built. Pick up here.
- work host: **THOR** (tap service + data-hub ingest); source host: **LEGO**
  (Homebridge, no SSH key access yet)
- related: `mcp/servers/home/` (planned `mcp_home` stub),
  `docs/data-hub-ingest.md` (generic-datasets recipe), `README.md`
  (mcp table row for `mcp_home`)

## The one-paragraph version

Homebridge on lego is the one common HAP layer for the whole house
(bridged platforms + HomeKit-native devices). A small **headless HAP
controller** service on thor pairs with Homebridge once, **subscribes** to
characteristic changes (Homebridge *pushes* real state changes — no
polling), and appends events to a local SQLite. Once a day it ships
"everything since last checkpoint" as a CSV into the data-hub inbox
(same pattern as the daily Plausible feed) → `hub.ds_homebridge_events`.
Analysis layer: Grafana dashboards, business-analyst NL queries, and a
weekly household-patterns report (wake/bedtime inference, door/lock
cadence, camera-motion heatmaps, anomaly flags vs per-hour-of-week
baselines).

## Why / what we'd get

- Household activity history: sensor/device/camera-motion events with
  timestamps, queryable in MySQL.
- Pattern recognition: daily/weekly activity profiles (first motion/light
  = wake, last motion = bedtime, inferred away windows), door/lock/garage
  event frequency by hour/day-of-week, camera-motion heatmaps, simple
  z-score anomaly detection (motion during asleep/away windows, unusual
  counts). No ML needed to start.
- Privacy posture: household sensor data — LAN-only, read-only DB user,
  never published.

## What's VERIFIED (recon 2026-11-29, from thor)

1. **Homebridge UI API** live at `lego:8581` (token-gated; `/api/accessories`
   → 401 without token). Portal already probes `lego:8581/login`
   (`portal/statusd.py`); `HOME_BRIDGE_ID=f6d7ff27c27` in `.env`.
2. **HAP discovery works across subnets** (mDNS reflection). Main bridge:
   `Homebridge-08E9-FD50.local`, **dynamic port 52682** (8080 on lego is
   QNAP's own web UI — don't confuse them). TXT shows `c#: 26` (26
   controllers already paired). Setup code (`c`) is NOT in the TXT record.
3. **Off-the-shelf headless HAP controller client exists**: Python
   `aiohomekit` — `Controller` (mDNS discovery, one-time pairing with setup
   code, persistent pairing store `save_data`/`load_data`) and
   `Pairing.list_accessories_and_characteristics()`,
   `get/put_characteristics`, **`subscribe([(aid, cid), ...])` /
   `unsubscribe`** — HAP characteristic-change push. Verified installed +
   API-inspected in `/tmp/hapcheck` (ephemeral — reinstall:
   `pip install aiohomekit`; mDNS browse script used `bonjour-hap` from
   hap-nodejs deps, `b.find(cb).start()`).
4. **data-hub side is ready**: generic-datasets framework live (register
   dataset → drop CSV in `/home/chuck/data/finance/inbox/` → idempotent
   upsert into `hub.ds_<name>`; see `docs/data-hub-ingest.md`). Daily-feed
   precedent: Plausible (02:00 UTC timer, checkpointed re-export).
5. **No `homebridge-history` plugin** on lego (chuck confirmed) — so the
   HAP-subscription route is the way (it's also the only route that
   covers direct-HomeKit devices bridged through Homebridge).

## Device visibility (from mDNS scan, 2026-11-29)

| Device / accessory | Advertises HAP | Visible to tap? |
|---|---|---|
| Main Homebridge bridge (lego:52682) | yes | **yes — primary target** |
| `HomebridgeAlexaSmartHome 1358` (:54968) | yes | via main bridge — this is the **Alexa↔Homebridge bridge**, strong evidence the Alexa light switches are Homebridge accessories (so: yes, visible) |
| `homebridge-nest-cam 4424` (:47764) | yes | via main bridge |
| eufy HomeBase2-1094 (:33999), IndoorCam 2K ×3 (T8400/T8410) | yes, **directly** | only if we pair with them directly (phase 2) |
| Meross MSS620 smart switch (:52432) | yes, **directly** | only if paired directly (phase 2) |
| Alexa-only Wi-Fi devices (if any) | no | **no** — invisible unless added to Homebridge |

Open: chuck unsure which devices are actually in Homebridge vs direct vs
Alexa-only. **30-second check**: accessory list in the Homebridge UI
(lego:8581). Definitive check: Phase 0 browse after pairing.

## Architecture (target)

```
Homebridge (lego:52682, port may change on restart — re-discover via mDNS)
  │  HAP characteristic-change push (only real state changes)
  ▼
homebridge-tap  (small Python service, container on thor)
  • one-time pairing with setup code; pairing persisted to disk
  • subscribes to interesting characteristics:
    motion, contact, occupancy, presence, lock, door, switch, light,
    thermostat, (camera-motion binary sensors if present)
  • appends events to local SQLite (durable; backfillable)
  ▼
Daily ship ~02:00 UTC: rows since last checkpoint → CSV → data-hub inbox
  ▼
hub.ds_homebridge_events  (+ hub.ds_homebridge_accessories registry)
  ▼
Grafana (MySQL datasource) · business-analyst NL queries · weekly report
```

### Data model (draft)

- `hub.ds_homebridge_events`:
  `ts DATETIME, accessory_id INT, accessory_name VARCHAR(255),
   service_type VARCHAR(64), characteristic VARCHAR(64), value VARCHAR(255),
   prev_value VARCHAR(255), event_type VARCHAR(32)`
  (change / motion_start / motion_stop / door_opened / …)
  `key_columns: (accessory_id, characteristic, ts)` → idempotent upserts.
- `hub.ds_homebridge_accessories` (registry, re-exported on browse):
  `accessory_id, name, category, services` — for joins/labeling.
- Local SQLite in the tap service mirrors events before shipping
  (checkpoint = max ts shipped).

### Load & privacy notes

- HAP subscription traffic = actual state changes only (est. hundreds of
  tiny messages/day). Daily ship = one small CSV (~KB).
- Keep LAN-only; `dh_reports`-style read-only DB user; never publish.
- Adding a 27th paired controller: HomeKit allows many (26 exist); low
  risk, but the pairing record persists in Homebridge's pairing data.
- Tap must handle: Homebridge restart (re-pair auth from stored pairing),
  HAP port change (re-discover via mDNS on connect failure), missed days
  (checkpointed backfill — nothing lost).

## Open questions

1. **Go / no-go** — is this worth it? (chuck, undecided)
2. Which light switches are Homebridge accessories vs Alexa-only?
   (Homebridge UI accessory list, or Phase 0 browse)
3. Camera motion: are the eufy cameras bridged into Homebridge with a
   motion accessory, or direct-only? If direct-only, phase-2 option:
   pair the tap with the eufy HAP accessories directly (they advertise
   motion) — extra pairings + setup codes.
4. Homebridge UI API token (lego:8581) — useful for cross-checking the
   accessory list and later `mcp_home`; not strictly required for the tap.
5. SSH key access to lego — nice-to-have (config inspection, log tailing
   as supplement, port 52682 stability). Not required.
6. Which characteristics to subscribe to (all vs curated list)? Curated
   list keeps the dataset small; "all" is more future-proof. Leaning:
   all, filter in analysis.

## Phased plan

- **Phase 0 — spike (half day, throwaway)**: script that pairs with the
  setup code, browses `list_accessories_and_characteristics()` (→ answers
  open Q2/Q3 definitively), subscribes to all characteristics, logs events
  to a file for ~1 day. Success = we see real sensor events (trigger a
  door/motion sensor by hand).
- **Phase 1 — service + daily ship**: containerize the tap on thor
  (restart policy, persisted pairing + SQLite under
  `/home/chuck/data/…`), daily 02:00 UTC timer shipping CSV to the
  inbox, register `homebridge` dataset with explicit `column_map` +
  `key_columns`, verify upsert idempotency (re-run = `new=0, upd=N`).
- **Phase 2 — analysis**: Grafana "household activity" dashboard
  (activity heatmap, event counts by hour/day-of-week), weekly
  household-patterns report (report-hub), business-analyst NL queries
  against `hub.ds_homebridge_events`.
- **Phase 3 (optional)**: direct eufy/Meross pairings for camera motion;
  `mcp_home` MCP server (read-only current state + recent events) —
  fills the planned `mcp/servers/home/` stub.

## To start (when chuck says go)

1. **Homebridge setup code** — shown in the Homebridge UI (lego:8581).
   One-time use for pairing. (Not in mDNS TXT; not readable without SSH.)
2. **OK to add one paired controller** to the HomeKit setup (pairing
   record only; won't appear as a device in the Home app).
3. 30-second device inventory from the Homebridge UI accessory list
   (optional but cheap — answers most of the open questions).

## Scratch / provenance

- Recon + library verification done 2026-11-29 from thor in
  `/tmp/hapcheck` (aiohomekit via `pip install --target`, bonjour-hap via
  hap-nodejs node_modules, `browse.js` mDNS script). /tmp is ephemeral —
  re-derive with the commands in "What's VERIFIED" above.
- mDNS scan also surfaced (not needed for this project): eufy HomeBase2,
  3× IndoorCam 2K, Meross MSS620, HomePod w/ sensor, RainMachine, Sonos,
  multiple Apple TVs/HomePods — the household is a mixed ecosystem;
  Homebridge is the common layer, HAP-direct devices are the exception.
