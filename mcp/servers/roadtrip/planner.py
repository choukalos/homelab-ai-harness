"""plan_trip_days leg-splitting math — pure functions, no I/O.

Contract (requirements §3.1 / todo doc §5): split a route into daily legs
honoring max_miles_per_day / max_driving_hours_per_day; candidate stops
are the waypoint cities; pick an overnight stop per day (the city where
the day ends — midpoint-of-day when the day spans a long leg is approximated
by the leg that crosses the daily budget); derive dates.

Edge cases covered by tests:
- exact-fit day: a leg whose distance EQUALS the daily limit fits the day
  (<= comparison, not <)
- zero-buffer edge: exceeding the limit by any amount starts a new day
- a single leg longer than the daily limit becomes its own flagged day
  (over_limit=True — can't be split without sub-routing; surfaced, not
  silently truncated)
- the hour limit can force MORE days than the mile limit
"""

from __future__ import annotations

from datetime import date, timedelta


def _parse_start_date(start_date: str | None) -> date:
    if start_date:
        try:
            return date.fromisoformat(start_date)
        except ValueError:
            pass
    return date.today()


def split_trip(stops: list[dict], leg_miles: list[float],
               leg_minutes: list[float], max_miles_per_day: float,
               max_hours_per_day: float, start_date: str | None = None) -> dict:
    """Greedily assign consecutive legs to days.

    `stops`: [{"name", "latitude", "longitude"}, ...] — origin first,
    destination last; len(stops) == len(leg_miles) + 1.
    Returns {"days": [...], "overnight_stops": [...], "totals": {...}}.
    """
    if not (len(leg_miles) == len(leg_minutes) == len(stops) - 1):
        raise ValueError("stops/legs length mismatch")
    max_minutes = max_hours_per_day * 60.0
    start = _parse_start_date(start_date)

    days: list[dict] = []
    cur = {"leg_indices": [], "miles": 0.0, "minutes": 0.0}

    def close_day():
        if cur["leg_indices"]:
            days.append(cur)

    for i, (miles, minutes) in enumerate(zip(leg_miles, leg_minutes)):
        would_miles = cur["miles"] + miles
        would_minutes = cur["minutes"] + minutes
        if cur["leg_indices"] and (would_miles > max_miles_per_day
                                   or would_minutes > max_minutes):
            close_day()
            cur = {"leg_indices": [], "miles": 0.0, "minutes": 0.0}
        cur["leg_indices"].append(i)
        cur["miles"] += miles
        cur["minutes"] += minutes

    close_day()

    day_entries = []
    overnight_stops = []
    for idx, day in enumerate(days):
        day_date = start + timedelta(days=idx)
        first, last = day["leg_indices"][0], day["leg_indices"][-1]
        over = (day["miles"] > max_miles_per_day
                or day["minutes"] > max_minutes)
        day_entries.append({
            "date": day_date.isoformat(),
            "start_location": stops[first]["name"],
            "end_location": stops[last + 1]["name"],
            "miles": round(day["miles"], 1),
            "drive_min": round(day["minutes"]),
            "drive_hours": round(day["minutes"] / 60.0, 1),
            "via": [stops[j + 1]["name"] for j in day["leg_indices"][1:]],
            "over_limit": over,
        })
        # overnight stop = where this day ends (all but the final day)
        if idx < len(days) - 1:
            stop = stops[last + 1]
            overnight_stops.append({
                "city": stop["name"],
                "latitude": stop.get("latitude"),
                "longitude": stop.get("longitude"),
                "check_in": day_date.isoformat(),
                "check_out": (day_date + timedelta(days=1)).isoformat(),
            })

    return {
        "days": day_entries,
        "overnight_stops": overnight_stops,
        "totals": {
            "miles": round(sum(leg_miles), 1),
            "drive_min": round(sum(leg_minutes)),
            "days": len(days),
        },
    }