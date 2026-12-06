---
name: roadtrip-planner
description: Plan a family road trip end-to-end with the mcp_roadtrip tools — day-by-day driving plan honoring stored mileage/hour limits, hotels near overnight stops, points of interest along the way, a static map image, and Apple Maps deep links. Use whenever the user asks to plan a road trip, drive, road trip, weekend getaway, or multi-stop driving itinerary — even casual asks like "how long is the drive to X" or "plan Denver to Amarillo for the weekend". Also use for editing an existing trip plan (re-plan one day, swap a stop).
---

# Roadtrip Planner

Drive the `mcp_roadtrip` MCP server's tools into one coherent trip plan.
The server does all the math (day splitting, caching, budget) — your job
is orchestration, synthesis, and presentation.

## Flow

### 1. Resolve the user

Every preference-sensitive tool takes a `user` param. Use the caller's
name from context (chuck, dylan, …). If unknown, ask once — don't guess.
The server loads that user's stored prefs (`max_miles_per_day`,
`max_driving_hours_per_day`, hotel rating floor) from memory automatically;
anything the user states in the prompt **overrides** stored prefs — pass
those explicitly as params.

### 2. Plan the days

Call `plan_trip_days(origin, destination, waypoints=[], user=...)`.
Optional: `max_miles_per_day`, `max_driving_hours_per_day` (prompt
overrides), `start_date` (ISO date to derive day boundaries).

The result has daily legs with distance/duration and overnight stops.
If the drive fits one day, skip straight to step 4 (no hotels).

### 3. Hotels + POIs per overnight stop

For each overnight stop:
- `search_hotels(location=<stop city or "lat,lng">, check_in=...,
  check_out=..., user=...)` — dates derived from the plan's day
  boundaries when available. Present 3–5 candidates: name, rating,
  review count, price level, address. There is **no live pricing** —
  price level (1–4) only; say so when presenting.
- `search_pois(lat, lng, category=..., radius_km=10, user=...)` for the
  stop's area — categories like `restaurant`, `attraction`, `park`,
  `museum`. Pick 3–5 that fit the family; call `place_details(place_id)`
  only for places worth a closer look (hours, reviews).

Skip POI spam: one `search_pois` call per stop maximum unless the user
asks for more of a specific kind.

### 4. Map + links

- `apple_maps_links(origin, destination, waypoints)` — free, no cost.
  These are the tappable links for the phone; always include them.
- `render_map(stops=[...], polyline=...)` — paid (~$0.002). Only call it
  when the user wants a map (multi-day trips almost always do). Pass the
  overnight stops in order; include the route polyline when you have it
  from `plan_trip_days`. Default delivery returns an image block if the
  client supports it (`include_image_block=True` — try it; if the client
  errors or shows nothing, retry with the default path-to-file mode and
  surface the PNG path so it can be published/viewed).

### 5. Present

One message: day-by-day table (leg, miles, hours, overnight city), hotel
shortlist per night, POI highlights, map, Apple Maps links. Keep the
prose short — the structure carries it. If the budget warning appears in
any tool output (≥70% of the shared $50/mo cap), pass it on to the user.

## Editing an existing plan

On edits ("make day 2 shorter", "skip Dallas", "hotel closer to the
interstate"), **re-run only the affected steps**:
- Route/day changes → re-`plan_trip_days` with adjusted waypoints/limits
  (cached legs come back free — replanning is cheap by design).
- Hotel swap → one `search_hotels` call.
- Don't re-render the map or re-fetch links unless stops actually moved.

## Cost sense (the server enforces; you should respect)

- One shared Google key: **$50/mo hard cap**, warn at $35. Paid calls are
  routing/Places/static-map only; cache hits, `apple_maps_links`, and
  `usage_report` are free and keep working when the cap is hit.
- `BUDGET_EXCEEDED` from a tool → tell the user plainly; don't retry in a
  loop. `usage_report(user=...)` answers "how much have we spent".
- Geocoding costs money too (server-side, automatic) — prefer
  `"lat,lng"` inputs when you already have coordinates.

## Gotchas

- **EV tools don't exist** (`plan_ev_route`/`search_chargers` are parked —
  no family EV). If asked about charging, say it's a future phase.
- `plan_trip_days` may return a `prefs_note` when memory was unreachable —
  surface it; limits fell back to defaults/prompt values.
- Hotel results are Places data: name/rating/address/price-level, **not**
  availability or rates. Never invent prices or availability.
- `search_pois` needs `lat`/`lng` (get them from the overnight stop or
  `place_details`), not a city string.
- Long tool results are capped (hotels/POIs 20) — that's the server being
  context-friendly; don't apologize for it.