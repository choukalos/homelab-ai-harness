"""Google Calendar read path — events.list only (calendar.readonly scope
makes writes impossible at the credential level).

NOTE on `calendar.search`: the Calendar API has no free-text search
endpoint (the requirements doc's `events.query` does not exist in the real
API). Search = fetch the window, then client-side substring filter over
title/description/location. Documented deviation, same tool contract.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

# Hard cap the LLM cannot override (requirements §3)
HARD_MAX_EVENTS = 200


def parse_window(start: str = "", end: str = "",
                 default_days: int = 7) -> tuple[str, str]:
    """ISO datetimes -> RFC3339 (timeMin/timeMax). Defaults: now -> now+Nd."""
    now = datetime.now(timezone.utc)
    t_min = _parse_dt(start) or now
    t_max = _parse_dt(end) or (t_min + timedelta(days=default_days))
    if t_max < t_min:
        t_min, t_max = t_max, t_min
    fmt = lambda d: d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return fmt(t_min), fmt(t_max)


def _parse_dt(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _event_fields(ev: dict) -> dict:
    """Trim an API event to the contract shape (requirements summarize shape)."""
    out = {
        "start": (ev.get("start") or {}).get("dateTime")
                 or (ev.get("start") or {}).get("date", ""),
        "end": (ev.get("end") or {}).get("dateTime")
               or (ev.get("end") or {}).get("date", ""),
        "title": ev.get("summary", "(no title)"),
    }
    if ev.get("location"):
        out["location"] = ev["location"]
    if ev.get("description"):
        out["description"] = ev["description"]
    attendees = ev.get("attendees") or []
    if attendees:
        out["attendees"] = [a.get("email", "") for a in attendees]
    return out


def filter_events(events: list[dict], query: str) -> list[dict]:
    """Case-insensitive substring match over title/description/location."""
    q = query.lower()
    hits = []
    for ev in events:
        hay = " ".join([
            ev.get("summary", ""), ev.get("description", ""),
            ev.get("location", ""),
        ]).lower()
        if q in hay:
            hits.append(ev)
    return hits


def list_events(creds, start: str = "", end: str = "",
                max_results: int = 50) -> dict:
    """Events in a window (primary calendar). Hard cap 200."""
    from googleapiclient.discovery import build

    max_results = max(1, min(int(max_results or 50), HARD_MAX_EVENTS))
    time_min, time_max = parse_window(start, end)
    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)

    events, token = [], None
    while len(events) < max_results:
        page = svc.events().list(
            calendarId="primary", timeMin=time_min, timeMax=time_max,
            singleEvents=True, orderBy="startTime",
            maxResults=min(250, max_results - len(events) + 1),
            pageToken=token,
        ).execute()
        events.extend(page.get("items", []))
        token = page.get("nextPageToken")
        if not token:
            break

    return {
        "status": "ok",
        "count": len(events),
        "capped": len(events) >= max_results,
        "window": {"start": time_min, "end": time_max},
        "events": [_event_fields(ev) for ev in events[:max_results]],
    }


def search_events(creds, query: str, start: str = "", end: str = "",
                  max_results: int = 50, search_days: int = 30) -> dict:
    """Free-text search = windowed fetch + client-side filter. The wider
    default window (30d vs 7d) compensates for the lack of a server-side
    search endpoint."""
    if not query or not query.strip():
        return {"status": "ERROR", "detail": "query is required"}
    max_results = max(1, min(int(max_results or 50), HARD_MAX_EVENTS))
    time_min, time_max = parse_window(start, end, default_days=search_days)
    from googleapiclient.discovery import build

    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    scanned, token = 0, None
    hits = []
    while scanned < HARD_MAX_EVENTS and len(hits) < max_results:
        page = svc.events().list(
            calendarId="primary", timeMin=time_min, timeMax=time_max,
            singleEvents=True, orderBy="startTime",
            maxResults=250, pageToken=token,
        ).execute()
        items = page.get("items", [])
        scanned += len(items)
        hits.extend(filter_events(items, query.strip()))
        token = page.get("nextPageToken")
        if not token or not items:
            break

    return {
        "status": "ok",
        "query": query,
        "count": len(hits[:max_results]),
        "scanned": scanned,
        "window": {"start": time_min, "end": time_max},
        "events": [_event_fields(ev) for ev in hits[:max_results]],
    }