"""Deterministic report, delta, chart, and accessibility rendering."""
from __future__ import annotations

import html
import math
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

try:  # Support both package imports and the skill-runner's file loader.
    from .sanitize import scan_public_text
    from .validation import validate_snapshot, _walk_keys, _FORBIDDEN_SCORE_KEYS
except ImportError:  # pragma: no cover - exercised by the standalone CLI
    from sanitize import scan_public_text
    from validation import validate_snapshot, _walk_keys, _FORBIDDEN_SCORE_KEYS


UNKNOWN = "unknown"


def reporting_period(now: datetime | None = None, timezone_name: str = "America/Chicago") -> dict[str, str]:
    """Return the previous calendar month and current observation month."""
    now = now or datetime.now(ZoneInfo("UTC"))
    if now.tzinfo is None:
        now = now.replace(tzinfo=ZoneInfo("UTC"))
    try:
        local = now.astimezone(ZoneInfo(timezone_name))
    except Exception:
        local = now
    year, month = local.year, local.month
    if month == 1:
        previous_year, previous_month = year - 1, 12
    else:
        previous_year, previous_month = year, month - 1
    start = f"{previous_year:04d}-{previous_month:02d}-01"
    end = f"{year:04d}-{month:02d}-01"
    return {
        "previous_month": f"{previous_year:04d}-{previous_month:02d}",
        "current_month": f"{year:04d}-{month:02d}",
        "start": start,
        "end": end,
    }


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _fmt(value: Any, unit: str = "") -> str:
    if value is None:
        return UNKNOWN
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f"{value}{(' ' + unit) if unit else ''}"


def _date(value: Any) -> str:
    return value if isinstance(value, str) and value else UNKNOWN


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _source_map(snapshot: dict[str, Any], source_records: list[dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Index current sources first, then sources used by retained history.

    Price charts and deltas can cite an earlier snapshot.  Its source record is
    report metadata, not a second current observation, so it is kept separate
    from ``snapshot['sources']`` while still making every citation resolvable.
    """
    records = [s for s in snapshot.get("sources", []) if isinstance(s, dict)]
    records.extend(s for s in (source_records or []) if isinstance(s, dict))
    indexed: dict[str, dict[str, Any]] = {}
    for source in records:
        sid = source.get("source_id")
        if sid not in indexed:
            indexed[sid] = source
    return indexed


def _labels(snapshot: dict[str, Any], source_records: list[dict[str, Any]] | None = None) -> dict[str, str]:
    return {sid: f"S{index + 1}" for index, sid in enumerate(_source_map(snapshot, source_records))}


def _cite(source_id: Any, labels: dict[str, str]) -> str:
    return f"[{labels.get(source_id, 'source-unknown')}]" if source_id else "[source-unknown]"


def _prov(snapshot: dict[str, Any], source_id: str, metric: str, observed_at: str,
          methodology: str, publication_date: str | None = None) -> dict[str, Any]:
    source = _source_map(snapshot).get(source_id, {})
    if isinstance(publication_date, str) and len(publication_date) >= 10:
        publication_date = publication_date[:10]
    return {
        "source_id": source_id,
        "source_url": source.get("url", ""),
        "observed_at": observed_at,
        "publication_date": publication_date,
        "metric": metric,
        "methodology": methodology or source.get("methodology", ""),
        "snapshot_id": snapshot.get("snapshot_id", ""),
    }


def _model_index(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m.get("model_id"): m for m in snapshot.get("models", []) if isinstance(m, dict)}


def _hardware_index(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {h.get("hardware_id"): h for h in snapshot.get("hardware", []) if isinstance(h, dict)}


def _latest_price(hardware: dict[str, Any], snapshot_id: str | None = None) -> dict[str, Any] | None:
    """Return the latest observation, optionally only from one snapshot.

    Delta calculations use the snapshot-scoped form: a historical seed price
    must not be relabelled as a new current observation when a live capture
    failed or omitted the SKU.
    """
    observations = [o for o in hardware.get("price_observations", []) if isinstance(o, dict)]
    if snapshot_id is not None:
        observations = [o for o in observations if o.get("snapshot_id") == snapshot_id]
    if not observations:
        return None
    return sorted(observations, key=lambda o: str(o.get("observed_at", "")))[-1]


def build_deltas(current: dict[str, Any], previous: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Calculate only comparable deltas; incompatible/missing data stays explicit."""
    if not previous:
        return []
    deltas: list[dict[str, Any]] = []
    old_models = _model_index(previous)
    for model in current.get("models", []):
        mid = model.get("model_id")
        old = old_models.get(mid)
        if model.get("new_entrant") or not old:
            deltas.append({
                "model_id": mid, "metric": "new_entrant", "status": "new_entrant",
                "reason": "new entrants are reported separately and have no prior comparable observation",
                "previous_snapshot_id": previous.get("snapshot_id"),
                "snapshot_id": current.get("snapshot_id"),
            })
            continue
        for item in model.get("popularity", []):
            metric, unit = item.get("metric"), item.get("unit")
            candidates = [x for x in old.get("popularity", []) if x.get("metric") == metric and x.get("unit") == unit]
            exact = [x for x in candidates if x.get("provenance", {}).get("source_id") == item.get("provenance", {}).get("source_id")
                     and x.get("provenance", {}).get("source_url") == item.get("provenance", {}).get("source_url")]
            base = {
                "model_id": mid, "metric": metric, "unit": unit,
                "previous_snapshot_id": previous.get("snapshot_id"),
                "snapshot_id": current.get("snapshot_id"),
                "source_id": item.get("provenance", {}).get("source_id"),
                "source_url": item.get("provenance", {}).get("source_url"),
                "observed_at": item.get("as_of"),
                "methodology": item.get("provenance", {}).get("methodology"),
            }
            if not candidates:
                deltas.append({**base, "status": "missing_previous", "previous_value": None,
                               "current_value": item.get("value"), "delta": None,
                               "reason": "no prior observation with the same metric and unit"})
            elif not exact:
                deltas.append({**base, "status": "not_comparable", "previous_value": None,
                               "current_value": item.get("value"), "delta": None,
                               "reason": "same metric/unit but a different source; sources are not blended"})
            else:
                prior = sorted(exact, key=lambda x: str(x.get("as_of", "")))[-1]
                if not _number(item.get("value")) or not _number(prior.get("value")):
                    deltas.append({**base, "status": "missing_value", "previous_value": prior.get("value"),
                                   "current_value": item.get("value"), "delta": None,
                                   "previous_observed_at": prior.get("as_of"),
                                   "reason": "one or both observations are unknown"})
                else:
                    deltas.append({**base, "status": "comparable", "previous_value": prior.get("value"),
                                   "current_value": item.get("value"),
                                   "delta": item["value"] - prior["value"],
                                   "previous_observed_at": prior.get("as_of"),
                                   "current_observed_at": item.get("as_of"),
                                   "reason": "same metric, unit, source, and snapshot provenance"})
        for item in model.get("evaluations", []):
            metric, version = item.get("metric"), item.get("evaluation_version")
            candidates = [x for x in old.get("evaluations", [])
                          if x.get("metric") == metric and x.get("unit", "index points") == item.get("unit", "index points")]
            exact = [x for x in candidates if x.get("evaluation_version") == version
                     and x.get("provenance", {}).get("source_id") == item.get("provenance", {}).get("source_id")
                     and x.get("provenance", {}).get("source_url") == item.get("provenance", {}).get("source_url")]
            base = {
                "model_id": mid, "metric": metric, "evaluation_version": version,
                "previous_snapshot_id": previous.get("snapshot_id"),
                "snapshot_id": current.get("snapshot_id"),
                "source_id": item.get("provenance", {}).get("source_id"),
                "source_url": item.get("provenance", {}).get("source_url"),
                "observed_at": item.get("as_of"),
                "methodology": item.get("provenance", {}).get("methodology"),
            }
            if not candidates:
                deltas.append({**base, "status": "missing_previous", "previous_value": None,
                               "current_value": item.get("value"), "delta": None,
                               "reason": "no prior evaluation with the same metric"})
            elif not exact:
                prior_versions = sorted({str(x.get("evaluation_version")) for x in candidates})
                deltas.append({**base, "status": "not_comparable", "previous_value": None,
                               "current_value": item.get("value"), "delta": None,
                               "reason": f"evaluation version is not comparable; prior version(s): {', '.join(prior_versions)}"})
            else:
                prior = sorted(exact, key=lambda x: str(x.get("as_of", "")))[-1]
                if not _number(item.get("value")) or not _number(prior.get("value")):
                    deltas.append({**base, "status": "missing_value", "previous_value": prior.get("value"),
                                   "current_value": item.get("value"), "delta": None,
                                   "previous_observed_at": prior.get("as_of"),
                                   "reason": "one or both evaluation values are unknown"})
                else:
                    deltas.append({**base, "status": "comparable", "previous_value": prior.get("value"),
                                   "current_value": item.get("value"), "delta": item["value"] - prior["value"],
                                   "previous_observed_at": prior.get("as_of"),
                                   "current_observed_at": item.get("as_of"),
                                   "reason": "same evaluation metric, version, source, and snapshot provenance"})

    old_hardware = _hardware_index(previous)
    for hardware in current.get("hardware", []):
        hid = hardware.get("hardware_id")
        old = old_hardware.get(hid)
        now_price = _latest_price(hardware, current.get("snapshot_id"))
        then_price = _latest_price(old, previous.get("snapshot_id")) if old else None
        price_metric = (now_price or then_price or {}).get("metric") or "manufacturer_list_price_usd"
        base = {
            "hardware_id": hid, "model_part_number": hardware.get("model_part_number"),
            "metric": price_metric, "unit": "USD",
            "previous_snapshot_id": previous.get("snapshot_id"),
            "snapshot_id": current.get("snapshot_id"),
        }
        if now_price:
            base.update({
                "source_id": now_price.get("source_id"), "source_url": now_price.get("source_url"),
                "observed_at": now_price.get("observed_at"), "methodology": now_price.get("methodology"),
            })
        elif then_price:
            base.update({
                "source_id": then_price.get("source_id"), "source_url": then_price.get("source_url"),
                "observed_at": then_price.get("observed_at"), "methodology": then_price.get("methodology"),
            })
        if then_price:
            base["previous_observed_at"] = then_price.get("observed_at")
        if now_price:
            base["current_observed_at"] = now_price.get("observed_at")
        if hardware.get("identity_status") == "unresolved" or (old and old.get("identity_status") == "unresolved"):
            deltas.append({**base, "status": "excluded_unresolved", "previous_value": None,
                           "current_value": None, "delta": None,
                           "reason": "unresolved hardware is excluded from price calculations"})
            continue
        if not old:
            deltas.append({**base, "status": "missing_previous", "previous_value": None,
                           "current_value": (now_price or {}).get("price_usd"),
                           "delta": None, "reason": "no prior hardware snapshot"})
            continue
        if not hardware.get("model_part_number") or hardware.get("model_part_number") != old.get("model_part_number"):
            deltas.append({**base, "status": "not_comparable", "previous_value": None,
                           "current_value": None, "delta": None,
                           "reason": "exact model/part number changed or is unresolved"})
            continue
        now_value = now_price.get("price_usd") if now_price else None
        then_value = then_price.get("price_usd") if then_price else None
        if now_price and then_price and (
            now_price.get("metric") != then_price.get("metric")
            or now_price.get("source_url") != then_price.get("source_url")
        ):
            deltas.append({**base, "status": "not_comparable", "previous_value": then_value,
                           "current_value": now_value, "delta": None,
                           "reason": "price metric or exact source URL changed; sources are not blended"})
            continue
        if now_value is None or then_value is None:
            deltas.append({**base, "status": "missing_current" if now_value is None else "missing_previous",
                           "previous_value": then_value, "current_value": now_value, "delta": None,
                           "reason": "missing exact-SKU observations are preserved as gaps; no interpolation"})
        else:
            deltas.append({**base, "status": "comparable", "previous_value": then_value,
                           "current_value": now_value, "delta": now_value - then_value,
                           "previous_observed_at": then_price.get("observed_at"),
                           "current_observed_at": now_price.get("observed_at"),
                           "reason": "same exact SKU, metric, and source URL"})
    # Preserve prior observations that disappeared from the current snapshot.
    # Current rows above handle source/version changes; these rows handle a
    # genuinely missing current observation instead of silently dropping it.
    for model in current.get("models", []):
        mid = model.get("model_id")
        old = old_models.get(mid)
        if not old or model.get("new_entrant"):
            continue
        current_popularity = {(x.get("metric"), x.get("unit")) for x in model.get("popularity", [])}
        for old_item in old.get("popularity", []):
            if (old_item.get("metric"), old_item.get("unit")) in current_popularity:
                continue
            prov = old_item.get("provenance", {})
            deltas.append({
                "model_id": mid, "metric": old_item.get("metric"), "unit": old_item.get("unit"),
                "previous_snapshot_id": previous.get("snapshot_id"), "snapshot_id": current.get("snapshot_id"),
                "source_id": prov.get("source_id"), "source_url": prov.get("source_url"),
                "observed_at": old_item.get("as_of"), "methodology": prov.get("methodology"),
                "status": "missing_current", "previous_value": old_item.get("value"),
                "current_value": None, "delta": None, "previous_observed_at": old_item.get("as_of"),
                "reason": "prior observation has no current observation with the same metric and unit",
            })
        current_evaluations = {(x.get("metric"), x.get("evaluation_version")) for x in model.get("evaluations", [])}
        for old_item in old.get("evaluations", []):
            if (old_item.get("metric"), old_item.get("evaluation_version")) in current_evaluations:
                continue
            prov = old_item.get("provenance", {})
            deltas.append({
                "model_id": mid, "metric": old_item.get("metric"),
                "evaluation_version": old_item.get("evaluation_version"),
                "previous_snapshot_id": previous.get("snapshot_id"), "snapshot_id": current.get("snapshot_id"),
                "source_id": prov.get("source_id"), "source_url": prov.get("source_url"),
                "observed_at": old_item.get("as_of"), "methodology": prov.get("methodology"),
                "status": "missing_current", "previous_value": old_item.get("value"),
                "current_value": None, "delta": None, "previous_observed_at": old_item.get("as_of"),
                "reason": "prior evaluation has no current observation with the same metric and version",
            })
    return deltas


def collect_price_series(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build exact-SKU time series without filling missing observations.

    Every captured observation is retained, including a seed observation whose
    snapshot ID differs from the snapshot currently being rendered.  A snapshot
    that has no observation for an already-seen SKU gets an explicit null gap;
    seed history is never relabelled as a current observation.  Duplicate
    copies of the same observation are collapsed within each exact SKU.
    """
    if not history:
        return []
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for snap in history:
        snapshot_id = snap.get("snapshot_id")
        for hardware in snap.get("hardware", []):
            if hardware.get("identity_status") != "resolved" or hardware.get("excluded_from_calculations"):
                continue
            sku = hardware.get("model_part_number")
            if not sku:
                continue
            key = (hardware.get("hardware_id", ""), sku)
            group = groups.setdefault(key, {
                "hardware_id": key[0], "model_part_number": sku, "points": [],
                "observed_snapshot_ids": set(), "seen_points": set(),
            })
            for observation in hardware.get("price_observations", []):
                point = {
                    "snapshot_id": observation.get("snapshot_id") or snapshot_id,
                    "observed_at": observation.get("observed_at"),
                    "price_usd": observation.get("price_usd"),
                    "source_id": observation.get("source_id"),
                    "source_url": observation.get("source_url"),
                    "publication_date": observation.get("publication_date"),
                    "metric": observation.get("metric") or "manufacturer_list_price_usd",
                    "methodology": observation.get("methodology") or hardware.get("methodology") or "exact-SKU captured price",
                    "status": observation.get("status") or "captured",
                }
                point_key = (point["snapshot_id"], point["observed_at"], point["source_id"], point["source_url"], point["metric"], point["price_usd"])
                if point_key not in group["seen_points"]:
                    group["seen_points"].add(point_key)
                    group["points"].append(point)
                if point["snapshot_id"] == snapshot_id:
                    group["observed_snapshot_ids"].add(snapshot_id)
            # A hardware row with no observations is still an explicit unknown
            # observation for this snapshot, not a zero-priced or filled value.
            if not hardware.get("price_observations") and snapshot_id not in group["observed_snapshot_ids"]:
                point = {
                    "snapshot_id": snapshot_id, "observed_at": snap.get("generated_at") or hardware.get("observed_at"),
                    "price_usd": None, "source_id": hardware.get("source_id"),
                    "source_url": hardware.get("source_url"), "publication_date": None,
                    "metric": "manufacturer_list_price_usd", "methodology": hardware.get("methodology") or "no exact-SKU price observation",
                    "status": hardware.get("price_status") or "unknown",
                }
                point_key = (point["snapshot_id"], point["observed_at"], point["source_id"], point["source_url"], point["metric"], None)
                if point_key not in group["seen_points"]:
                    group["seen_points"].add(point_key)
                    group["points"].append(point)
                group["observed_snapshot_ids"].add(snapshot_id)
    # Add gaps for snapshots that omitted the SKU or only carried seed history.
    for group in groups.values():
        for snap in history:
            snapshot_id = snap.get("snapshot_id")
            if snapshot_id in group["observed_snapshot_ids"]:
                continue
            point = {
                "snapshot_id": snapshot_id, "observed_at": snap.get("generated_at"),
                "price_usd": None, "source_id": None, "source_url": None,
                "publication_date": None, "metric": "manufacturer_list_price_usd",
                "methodology": "snapshot did not contain an exact-SKU price observation; no interpolation",
                "status": "not_observed",
            }
            point_key = (point["snapshot_id"], point["observed_at"], point["source_id"], point["source_url"], point["metric"], None)
            if point_key not in group["seen_points"]:
                group["seen_points"].add(point_key)
                group["points"].append(point)
        group["points"].sort(key=lambda p: (str(p.get("observed_at") or ""), str(p.get("snapshot_id") or "")))
        del group["observed_snapshot_ids"], group["seen_points"]
    return sorted(groups.values(), key=lambda g: (g["hardware_id"], g["model_part_number"]))


def _bar_chart(chart_id: str, title: str, rows: list[dict[str, Any]], value_name: str,
               unit: str = "") -> str:
    """Inline SVG with a text equivalent supplied by the caller's table."""
    if not rows:
        return f'<p class="unknown" id="{ _esc(chart_id) }-empty">No verified observations for this chart; values remain unknown.</p>'
    numeric = [r for r in rows if _number(r.get("value"))]
    if not numeric:
        return f'<p class="unknown" id="{ _esc(chart_id) }-empty">No numeric observations for this chart; missing values are not zero.</p>'
    maximum = max(float(r["value"]) for r in numeric)
    if maximum <= 0:
        maximum = 1.0
    width, row_h, left, right = 760, 30, 220, 70
    height = 70 + row_h * len(rows)
    parts = [
        f'<svg id="{_esc(chart_id)}" class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="{_esc(chart_id)}-title {_esc(chart_id)}-desc">',
        f'<title id="{_esc(chart_id)}-title">{_esc(title)}</title>',
        f'<desc id="{_esc(chart_id)}-desc">Bar chart of { _esc(value_name) }. The adjacent table contains every value and source; missing values are not plotted as zero.</desc>',
        f'<text x="10" y="22" class="chart-title">{_esc(title)}</text>',
    ]
    for index, row in enumerate(rows):
        y = 45 + index * row_h
        value = row.get("value")
        label = _esc(row.get("label", "unknown"))
        parts.append(f'<text x="10" y="{y + 17}" class="chart-label">{label}</text>')
        if _number(value):
            bar_width = max(2, (float(value) / maximum) * (width - left - right))
            parts.append(f'<rect x="{left}" y="{y}" width="{bar_width:.2f}" height="20" rx="3" class="bar"><title>{label}: {_esc(_fmt(value, unit))}</title></rect>')
            parts.append(f'<text x="{left + bar_width + 6:.2f}" y="{y + 15}" class="chart-value">{_esc(_fmt(value, unit))}</text>')
        else:
            parts.append(f'<text x="{left}" y="{y + 15}" class="chart-value unknown">unknown / gap</text>')
    parts.append('</svg>')
    return "".join(parts)


def price_chart_html(series: list[dict[str, Any]]) -> str:
    """Render one exact-SKU chart at a time, retaining unknown points as gaps."""
    if not series:
        return _bar_chart("price-over-time", "Exact-SKU observed price", [], "price_usd", "USD")
    charts: list[str] = []
    for index, group in enumerate(series, start=1):
        rows = [{
            "label": _date(point.get("observed_at"))[:10],
            "value": point.get("price_usd"), "point": point, "group": group,
        } for point in group["points"]]
        title = f"{group['hardware_id']} — {group['model_part_number']} (observed USD; gaps unknown)"
        charts.append(_bar_chart(f"price-over-time-{index}", title, rows, "price_usd", "USD"))
    return "".join(charts)


def model_chart_html(models: list[dict[str, Any]], dimension: str) -> str:
    """Render separate charts for each metric/version/source/as-of group.

    No axis ever mixes OpenRouter tokens, Hugging Face downloads, workflow
    signals, or evaluation versions.  The adjacent tables retain every row,
    including unknown values, as the accessible chart equivalent.
    """
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    if dimension == "popularity":
        for model in models:
            for item in model.get("popularity", []):
                prov = item.get("provenance", {})
                key = (item.get("metric"), item.get("unit"), item.get("source_family"),
                       prov.get("source_id"), item.get("as_of"))
                groups.setdefault(key, []).append({
                    "label": str(model.get("model_id")), "value": item.get("value"),
                    "unit": item.get("unit", ""),
                })
        title, name, chart_id = "Popularity/proxy observations", "popularity value", "popularity-chart"
    elif dimension == "evaluations":
        for model in models:
            for item in model.get("evaluations", []):
                prov = item.get("provenance", {})
                key = (item.get("metric"), item.get("evaluation_version"), item.get("unit", "index points"),
                       prov.get("source_id"), item.get("as_of"))
                groups.setdefault(key, []).append({
                    "label": str(model.get("model_id")), "value": item.get("value"), "unit": "",
                })
        title, name, chart_id = "Evaluation observations", "evaluation value", "evaluation-chart"
    else:
        raise ValueError("dimension must be popularity or evaluations")
    if not groups:
        return _bar_chart(chart_id, title + " (no captured observations)", [], name)
    charts: list[str] = []
    for index, (key, rows) in enumerate(sorted(groups.items(), key=lambda pair: tuple(str(x) for x in pair[0])), start=1):
        if dimension == "popularity":
            metric, unit, source_family, source_id, as_of = key
            detail = f"{metric}; {unit}; {source_family or 'unknown source family'}; {source_id or 'unknown source'}; {as_of}"
        else:
            metric, version, unit, source_id, as_of = key
            detail = f"{metric}; version {version}; {unit}; {source_id or 'unknown source'}; {as_of}"
        charts.append(_bar_chart(f"{chart_id}-{index}", f"{title}: {detail}", rows, name))
    return "".join(charts)


def _model_cells(model: dict[str, Any], labels: dict[str, str]) -> dict[str, str]:
    popularity = []
    for item in model.get("popularity", []):
        source_model = f"; source ID {item['source_model_id']}" if item.get("source_model_id") else ""
        popularity.append(f"{_fmt(item.get('value'), item.get('unit', ''))} — {item.get('metric')} ({_date(item.get('as_of'))}{source_model}; {_cite(item.get('provenance', {}).get('source_id'), labels)})")
    evaluations = []
    for item in model.get("evaluations", []):
        source_model = f"; source ID {item['source_model_id']}" if item.get("source_model_id") else ""
        evaluations.append(f"{_fmt(item.get('value'))} — {item.get('metric')} (version {_date(item.get('evaluation_version'))}; {_date(item.get('as_of'))}{source_model}; {_cite(item.get('provenance', {}).get('source_id'), labels)})")
    compatibility = []
    guidance = []
    for item in model.get("compatibility", []):
        memory = _fmt(item.get("memory_requirement_gb"), "GB") if item.get("memory_requirement_gb") is not None else UNKNOWN
        vram = _fmt(item.get("vram_requirement_gb"), "GB") if item.get("vram_requirement_gb") is not None else UNKNOWN
        compatibility.append(f"{item.get('hardware_id')}: system memory {memory}; VRAM {vram}; {item.get('deployment')}; {item.get('confidence')}; {_cite(item.get('provenance', {}).get('source_id'), labels)}")
        if item.get("guidance"):
            guidance.append(str(item["guidance"]))
    return {
        "popularity": "; ".join(popularity) if popularity else f"{UNKNOWN} — no captured proxy observation",
        "evaluations": "; ".join(evaluations) if evaluations else f"{UNKNOWN} — no captured evaluation",
        "compatibility": "; ".join(compatibility) if compatibility else f"{UNKNOWN} — no captured requirement; do not infer from hardware capacity",
        "guidance": "; ".join(dict.fromkeys(guidance)) if guidance else f"{UNKNOWN} — local/cloud guidance requires captured model requirements",
    }


def _comparison_rows(models: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for model in models:
        cells = _model_cells(model, labels)
        rows.append([model.get("model_id", ""), cells["popularity"], cells["evaluations"], cells["compatibility"], cells["guidance"]])
    return rows


def _popularity_rows(models: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for model in models:
        for item in model.get("popularity", []):
            prov = item.get("provenance", {})
            rows.append([model.get("model_id", ""), item.get("metric", ""), _fmt(item.get("value"), item.get("unit", "")), _date(item.get("as_of")), prov.get("source_url", ""), _cite(prov.get("source_id"), labels)])
    return rows or [["all models", UNKNOWN, UNKNOWN, UNKNOWN, "", "[source-unknown]"]]


def _evaluation_rows(models: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for model in models:
        for item in model.get("evaluations", []):
            prov = item.get("provenance", {})
            rows.append([model.get("model_id", ""), item.get("metric", ""), _fmt(item.get("value")), item.get("evaluation_version", ""), _date(item.get("as_of")), prov.get("source_url", ""), _cite(prov.get("source_id"), labels)])
    return rows or [["all models", UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN, "", "[source-unknown]"]]


def _compatibility_rows(models: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for model in models:
        if not model.get("compatibility"):
            rows.append([model.get("model_id", ""), "all requested hardware", UNKNOWN, UNKNOWN, "unknown", "do not infer compatibility", "[source-unknown]"])
        for item in model.get("compatibility", []):
            prov = item.get("provenance", {})
            memory = _fmt(item.get("memory_requirement_gb"), "GB") if item.get("memory_requirement_gb") is not None else UNKNOWN
            vram = _fmt(item.get("vram_requirement_gb"), "GB") if item.get("vram_requirement_gb") is not None else UNKNOWN
            rows.append([model.get("model_id", ""), item.get("hardware_id", ""), memory, vram, item.get("deployment", "unknown") + " / " + item.get("confidence", "unknown"), item.get("guidance", UNKNOWN), _cite(prov.get("source_id"), labels)])
    return rows


def _hardware_rows(snapshot: dict[str, Any], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for item in snapshot.get("hardware", []):
        memory = _fmt(item.get("memory_gb"), "GB") if item.get("memory_gb") is not None else UNKNOWN
        vram = _fmt(item.get("vram_gb"), "GB") if item.get("vram_gb") is not None else UNKNOWN
        identity = item.get("identity_status", "unresolved")
        exact = item.get("model_part_number") or "unresolved — excluded"
        source = item.get("source_id")
        rows.append([item.get("requested_name", ""), identity, exact, item.get("configuration", ""), f"system memory {memory}; VRAM {vram}", item.get("price_status", "unknown"), _cite(source, labels) if source else "[source-unknown]"])
    return rows


def _price_rows(series: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for group in series:
        for point in group["points"]:
            rows.append([group["hardware_id"], group["model_part_number"], _date(point.get("observed_at")), _fmt(point.get("price_usd"), "USD") if point.get("price_usd") is not None else UNKNOWN, point.get("status", "unknown"), point.get("source_url") or "", _cite(point.get("source_id"), labels) if point.get("source_id") else "[source-unknown]"])
    return rows or [["no resolved exact SKU", "", UNKNOWN, UNKNOWN, "unknown", "", "[source-unknown]"]]


def _delta_rows(deltas: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for delta in deltas:
        identity = delta.get("model_id") or delta.get("hardware_id") or "unknown"
        metric = delta.get("metric", "")
        version = f" (version {delta['evaluation_version']})" if delta.get("evaluation_version") else ""
        value = _fmt(delta.get("delta"), delta.get("unit", "")) if delta.get("delta") is not None else UNKNOWN
        rows.append([identity, metric + version, _fmt(delta.get("previous_value"), delta.get("unit", "")), _fmt(delta.get("current_value"), delta.get("unit", "")), value, delta.get("status", "unknown"), delta.get("reason", ""), _cite(delta.get("source_id"), labels) if delta.get("source_id") else "[source-unknown]"])
    return rows or [["no prior snapshot", "", UNKNOWN, UNKNOWN, UNKNOWN, "not_comparable", "first snapshot establishes the baseline", "[source-unknown]"]]


def _usage_rows(snapshot: dict[str, Any], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for signal in snapshot.get("usage_signals", []):
        prov = signal.get("provenance", {})
        rows.append([signal.get("source_family", ""), signal.get("model_id") or "not model-mapped", signal.get("metric", ""), _fmt(signal.get("value")), _date(signal.get("as_of")), prov.get("source_url", ""), _cite(prov.get("source_id"), labels)])
    return rows or [["no captured usage signals", "", UNKNOWN, UNKNOWN, UNKNOWN, "", "[source-unknown]"]]


def _announcement_rows(snapshot: dict[str, Any], labels: dict[str, str]) -> list[list[str]]:
    rows = []
    for item in snapshot.get("announcements", []):
        rows.append([item.get("model_id", ""), item.get("title", ""), _date(item.get("published_at")), item.get("url", ""), _cite(item.get("source_id"), labels)])
    return rows or [["no parsed announcements", UNKNOWN, UNKNOWN, "", "[source-unknown]"]]


def _source_rows(snapshot: dict[str, Any], source_records: list[dict[str, Any]] | None = None) -> list[list[str]]:
    labels = _labels(snapshot, source_records)
    rows = []
    for source in _source_map(snapshot, source_records).values():
        sid = source.get("source_id")
        snapshot_reference = source.get("snapshot_id") or snapshot.get("snapshot_id", "")
        rows.append([f"{labels.get(sid, 'source-unknown')} {sid}", source.get("url", ""), _date(source.get("observed_at")), _date(source.get("publication_date")), source.get("accessibility", "unverifiable"), source.get("methodology", ""), snapshot_reference])
    return rows


def _flags(snapshot: dict[str, Any]) -> list[str]:
    flags = []
    for source in snapshot.get("sources", []):
        if source.get("accessibility") != "ok":
            flags.append(f"{source.get('source_id')}: {source.get('accessibility')} — {source.get('url', '')}")
    for model in snapshot.get("models", []):
        for item in model.get("compatibility", []):
            if item.get("confidence") != "captured" or item.get("deployment") == "unknown" or (item.get("memory_requirement_gb") is None and item.get("vram_requirement_gb") is None):
                flags.append(f"{model.get('model_id')} / {item.get('hardware_id')}: compatibility requirement unknown or unverifiable")
    for item in snapshot.get("hardware", []):
        if item.get("identity_status") == "unresolved":
            flags.append(f"{item.get('requested_name')}: unresolved exact SKU; excluded from price and compatibility calculations")
    return flags or ["No blocked, paywalled, or unverifiable source flags in this snapshot."]


def _numeric_provenance_rows(snapshot: dict[str, Any], series: list[dict[str, Any]],
                             deltas: list[dict[str, Any]], labels: dict[str, str]) -> list[list[str]]:
    """Expose the complete provenance of every rendered numeric claim.

    The compact comparison tables intentionally stay readable.  This register
    makes the stronger provenance contract explicit: a value is never supported
    by only a bare citation when its observation has a different methodology or
    snapshot ID from the current source record.
    """
    rows: list[list[str]] = []

    def add(item: Any, dimension: str, metric: str, values: str, observed: Any,
            source_url: Any, methodology: Any, snapshot_id: Any, source_id: Any) -> None:
        rows.append([str(item or "unknown"), dimension, str(metric or "unknown"), values,
                     _date(observed) if isinstance(observed, str) else str(observed or "unknown"),
                     str(source_url or ""), str(methodology or "unknown"), str(snapshot_id or "unknown"),
                     _cite(source_id, labels)])

    for model in snapshot.get("models", []):
        mid = model.get("model_id")
        for item in model.get("popularity", []):
            if _number(item.get("value")):
                prov = item.get("provenance", {})
                add(mid, "popularity/proxy", item.get("metric"),
                    _fmt(item.get("value"), item.get("unit", "")), item.get("as_of"),
                    prov.get("source_url"), prov.get("methodology"), prov.get("snapshot_id"), prov.get("source_id"))
        for item in model.get("evaluations", []):
            if _number(item.get("value")):
                prov = item.get("provenance", {})
                add(mid, "evaluation", f"{item.get('metric')} (version {item.get('evaluation_version')})",
                    _fmt(item.get("value"), item.get("unit", "")), item.get("as_of"),
                    prov.get("source_url"), prov.get("methodology"), prov.get("snapshot_id"), prov.get("source_id"))
        for item in model.get("compatibility", []):
            if _number(item.get("memory_requirement_gb")) or _number(item.get("vram_requirement_gb")):
                prov = item.get("provenance", {})
                values = (f"system memory={_fmt(item.get('memory_requirement_gb'), 'GB')}; "
                          f"VRAM={_fmt(item.get('vram_requirement_gb'), 'GB')}")
                add(f"{mid} / {item.get('hardware_id')}", "compatibility",
                    prov.get("metric") or "model_card_local_inference_requirements", values,
                    prov.get("observed_at"), prov.get("source_url"), prov.get("methodology"),
                    prov.get("snapshot_id"), prov.get("source_id"))
    for hardware in snapshot.get("hardware", []):
        hid = hardware.get("hardware_id")
        if _number(hardware.get("memory_gb")) or _number(hardware.get("vram_gb")):
            values = f"system memory={_fmt(hardware.get('memory_gb'), 'GB')}; VRAM={_fmt(hardware.get('vram_gb'), 'GB')}"
            add(hid, "hardware capacity", "hardware_system_memory_gb/hardware_vram_gb", values,
                hardware.get("observed_at"), hardware.get("source_url"), hardware.get("methodology"),
                hardware.get("snapshot_id"), hardware.get("source_id"))
        for point in hardware.get("price_observations", []):
            if _number(point.get("price_usd")):
                add(hid, "price", point.get("metric"), _fmt(point.get("price_usd"), "USD"),
                    point.get("observed_at"), point.get("source_url"), point.get("methodology"),
                    point.get("snapshot_id"), point.get("source_id"))
    for signal in snapshot.get("usage_signals", []):
        if _number(signal.get("value")):
            prov = signal.get("provenance", {})
            add(signal.get("model_id") or signal.get("source_family"), "usage/workflow", signal.get("metric"),
                _fmt(signal.get("value")), signal.get("as_of"), prov.get("source_url"),
                prov.get("methodology"), prov.get("snapshot_id"), prov.get("source_id"))
    for group in series:
        for point in group.get("points", []):
            if _number(point.get("price_usd")):
                add(group.get("hardware_id"), "price time series", point.get("metric"),
                    _fmt(point.get("price_usd"), "USD"), point.get("observed_at"), point.get("source_url"),
                    point.get("methodology"), point.get("snapshot_id"), point.get("source_id"))
    for delta in deltas:
        if any(_number(delta.get(key)) for key in ("previous_value", "current_value", "delta")):
            values = (f"previous={_fmt(delta.get('previous_value'), delta.get('unit', ''))}; "
                      f"current={_fmt(delta.get('current_value'), delta.get('unit', ''))}; "
                      f"delta={_fmt(delta.get('delta'), delta.get('unit', ''))}")
            observed = delta.get("current_observed_at") or delta.get("observed_at")
            if delta.get("previous_observed_at"):
                observed = f"previous={delta.get('previous_observed_at')}; current={observed or 'unknown'}"
            add(delta.get("model_id") or delta.get("hardware_id"), "derived delta",
                f"{delta.get('metric')} (version {delta.get('evaluation_version')})" if delta.get("evaluation_version") else delta.get("metric"),
                values, observed, delta.get("source_url"), delta.get("methodology"),
                delta.get("snapshot_id"), delta.get("source_id"))
    return rows or [["no numeric observations", "unknown", "unknown", "unknown", "unknown", "", "unknown", "unknown", "[source-unknown]"]]


def _section_md(title: str, headers: list[str], rows: list[list[str]]) -> str:
    lines = [f"## {title}", "", "| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    lines.extend("| " + " | ".join(_md(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines)


def render_markdown(snapshot: dict[str, Any], deltas: list[dict[str, Any]], series: list[dict[str, Any]],
                    source_records: list[dict[str, Any]] | None = None) -> str:
    labels = _labels(snapshot, source_records)
    provenance_rows = _numeric_provenance_rows(snapshot, series, deltas, labels)
    models = sorted(snapshot.get("models", []), key=lambda m: (m.get("family", ""), m.get("model_id", "")))
    new_models = [m for m in models if m.get("new_entrant")]
    period = snapshot.get("reporting_period", {})
    lines = [
        f"# AI Landscape & Local-AI Brief — {period.get('previous_month', 'unknown')}",
        "",
        f"Generated: {_date(snapshot.get('generated_at'))}  ",
        f"Snapshot: `{snapshot.get('snapshot_id', 'unknown')}`  ",
        f"Watchlist: `{snapshot.get('watchlist_version', 'unknown')}`  ",
        f"Previous calendar month: {period.get('previous_month', 'unknown')}; current observations: {period.get('current_month', 'unknown')}.",
        "",
        "## Method and reading rules",
        "",
        "Popularity/proxy metrics, intelligence/evaluation scores, and hardware compatibility are separate sourced dimensions. OpenRouter weekly tokens measure API usage only; Hugging Face downloads, GitHub releases, Reddit signals, and workflow evidence are not blended with it. Evaluation deltas require the same metric, source, and evaluation version. Price bars use one exact model/part-number series at a time; missing values are gaps, never zero or interpolated values. Model charts are grouped by metric, unit, source, evaluation version, and as-of date rather than blending incompatible values. New entrants are reported separately.",
        "",
        _section_md("Model comparison — three separately sourced dimensions", ["Model", "Popularity / proxy (source, as-of)", "Intelligence / evaluation (version, as-of)", "Hardware compatibility (captured requirements)", "Local / cloud guidance"], _comparison_rows(models, labels)),
        "",
        _section_md("Popularity / proxy observations", ["Model", "Metric", "Value", "As of", "Source URL", "Citation"], _popularity_rows(models, labels)),
        "",
        _section_md("Intelligence and agentic evaluations", ["Model", "Metric", "Value", "Evaluation version", "As of", "Source URL", "Citation"], _evaluation_rows(models, labels)),
        "",
        _section_md("Hardware compatibility and deployment guidance", ["Model", "Hardware", "System memory requirement", "VRAM requirement", "Deployment / confidence", "Guidance", "Citation"], _compatibility_rows(models, labels)),
        "",
    ]
    if new_models:
        lines.extend([_section_md("New entrants — reported separately", ["Model", "Popularity / proxy", "Evaluation", "Compatibility", "Guidance"], _comparison_rows(new_models, labels)), ""])
    else:
        lines.extend(["## New entrants\n\nNo watchlist-reviewed new entrants in this snapshot.\n", ""])
    lines.extend([
        _section_md("Official lab and repository announcements", ["Model", "Announcement", "Published", "URL", "Citation"], _announcement_rows(snapshot, labels)),
        "",
        _section_md("Separate usage and workflow signals", ["Source family", "Model", "Metric", "Value", "As of", "Source URL", "Citation"], _usage_rows(snapshot, labels)),
        "",
        _section_md("Hardware identity and captured requirements", ["Requested item", "Identity", "Exact model/part number", "Configuration", "Captured memory/VRAM", "Price status", "Citation"], _hardware_rows(snapshot, labels)),
        "",
        _section_md("Exact-SKU price observations and gaps", ["Hardware", "Exact model/part number", "Observed", "Price", "Status", "Source URL", "Citation"], _price_rows(series, labels)),
        "",
        _section_md("Comparable deltas and non-comparable gaps", ["Item", "Metric", "Previous", "Current", "Delta", "Status", "Reason", "Citation"], _delta_rows(deltas, labels)),
        "",
        _section_md("Numeric provenance register", ["Item", "Dimension", "Metric / version", "Value(s)", "Observed / as-of", "Source URL", "Methodology", "Snapshot reference", "Citation"], provenance_rows),
        "",
        "## Methodology notes and flags",
        "",
    ])
    if snapshot.get("fixture_note"):
        lines.insert(2, "> **SYNTHETIC FIXTURE — NOT LIVE DATA.** " + str(snapshot["fixture_note"]))
    lines.extend(f"- {flag}" for flag in _flags(snapshot))
    lines.extend(["", _section_md("Source register", ["Source", "URL", "Observed", "Published", "Accessibility", "Methodology", "Snapshot reference"], _source_rows(snapshot, source_records)), ""])
    lines.append("All numeric observations above carry their source URL, date, metric definition, methodology, and snapshot reference through the cited provenance and source register. Missing, paywalled, blocked, and unverifiable claims are marked unknown rather than estimated.")
    lines.append("")
    return "\n".join(lines)


def _html_table(caption: str, headers: list[str], rows: list[list[str]], label: str) -> str:
    out = [f'<div class="table-wrap" role="region" aria-label="{_esc(label)}" tabindex="0">', f'<table><caption>{_esc(caption)}</caption><thead><tr>']
    out.extend(f'<th scope="col">{_esc(header)}</th>' for header in headers)
    out.append('</tr></thead><tbody>')
    for row in rows:
        out.append('<tr>')
        for index, cell in enumerate(row):
            tag = "th" if index == 0 else "td"
            scope = ' scope="row"' if index == 0 else ""
            out.append(f'<{tag}{scope}>{_esc(cell)}</{tag}>')
        out.append('</tr>')
    out.append('</tbody></table></div>')
    return "".join(out)


def _html_section(title: str, body: str) -> str:
    return f'<section><h2>{_esc(title)}</h2>{body}</section>'


def render_html(snapshot: dict[str, Any], deltas: list[dict[str, Any]], series: list[dict[str, Any]],
                source_records: list[dict[str, Any]] | None = None) -> str:
    labels = _labels(snapshot, source_records)
    provenance_rows = _numeric_provenance_rows(snapshot, series, deltas, labels)
    models = sorted(snapshot.get("models", []), key=lambda m: (m.get("family", ""), m.get("model_id", "")))
    new_models = [m for m in models if m.get("new_entrant")]
    period = snapshot.get("reporting_period", {})
    css = """
    :root{color-scheme:light dark;--bg:#101418;--panel:#182027;--text:#e8edf2;--muted:#b5c0ca;--line:#3b4854;--accent:#8ecaff}
    *{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
    main{max-width:1180px;margin:auto;padding:24px}header,section{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:18px;margin:16px 0}
    h1,h2,h3{line-height:1.2}h1{font-size:1.8rem}h2{font-size:1.25rem}a{color:var(--accent)}.muted,.unknown{color:var(--muted)}
    .table-wrap{overflow-x:auto;margin:12px 0;border:1px solid var(--line);border-radius:6px}table{border-collapse:collapse;width:100%;min-width:650px}caption{text-align:left;padding:10px;font-weight:600}th,td{border-bottom:1px solid var(--line);padding:9px;vertical-align:top;text-align:left}thead th{background:#24303a}tbody th{font-weight:600}tr:last-child th,tr:last-child td{border-bottom:0}
    .chart{display:block;width:100%;height:auto;background:#111a21;border:1px solid var(--line);border-radius:6px;margin:12px 0}.chart-title{fill:var(--text);font-size:16px;font-weight:600}.chart-label,.chart-value{fill:var(--text);font-size:12px}.bar{fill:var(--accent)}.flags li{margin:6px 0}footer{color:var(--muted);padding:12px}
    @media(max-width:600px){main{padding:10px}header,section{padding:12px}h1{font-size:1.45rem}table{min-width:560px}}
    """
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<title>AI Landscape &amp; Local-AI Brief — {_esc(period.get("previous_month", "unknown"))}</title><style>{css}</style></head><body><main>',
        f'<header><h1>AI Landscape &amp; Local-AI Brief — {_esc(period.get("previous_month", "unknown"))}</h1>',
        f'<p class="muted">Generated {_esc(_date(snapshot.get("generated_at")))} · Snapshot <code>{_esc(snapshot.get("snapshot_id", "unknown"))}</code> · Watchlist <code>{_esc(snapshot.get("watchlist_version", "unknown"))}</code></p>',
        f'<p>Previous calendar month: <strong>{_esc(period.get("previous_month", "unknown"))}</strong>; current observations: <strong>{_esc(period.get("current_month", "unknown"))}</strong>.</p></header>',
        _html_section("Method and reading rules", '<p>Popularity/proxy metrics, intelligence/evaluation scores, and hardware compatibility are separate sourced dimensions. OpenRouter weekly tokens measure API usage only; Hugging Face downloads, GitHub releases, Reddit signals, and workflow evidence are not blended with it. Evaluation deltas require the same metric, source, and evaluation version. Price bars use one exact model/part-number series at a time; missing values are gaps, never zero or interpolated values. Model charts are grouped by metric, unit, source, evaluation version, and as-of date rather than blending incompatible values. New entrants are reported separately.</p>'),
    ]
    if snapshot.get("fixture_note"):
        out.insert(2, _html_section("Synthetic fixture warning", f'<p class="unknown"><strong>SYNTHETIC FIXTURE — NOT LIVE DATA.</strong> {_esc(snapshot["fixture_note"])}</p>'))
    out.append(_html_section("Model comparison — three separately sourced dimensions", _html_table("Separate dimensions; citations refer to the source register", ["Model", "Popularity / proxy", "Intelligence / evaluation", "Hardware compatibility", "Local / cloud guidance"], _comparison_rows(models, labels), "model comparison")))
    out.append(_html_section("Popularity / proxy observations", model_chart_html(models, "popularity") + _html_table("Popularity/proxy values and sources", ["Model", "Metric", "Value", "As of", "Source URL", "Citation"], _popularity_rows(models, labels), "popularity table")))
    out.append(_html_section("Intelligence and agentic evaluations", model_chart_html(models, "evaluations") + _html_table("Evaluation values, versions, and sources", ["Model", "Metric", "Value", "Evaluation version", "As of", "Source URL", "Citation"], _evaluation_rows(models, labels), "evaluation table")))
    out.append(_html_section("Hardware compatibility and deployment guidance", _html_table("Captured requirements only; unknown is not inferred", ["Model", "Hardware", "System memory requirement", "VRAM requirement", "Deployment / confidence", "Guidance", "Citation"], _compatibility_rows(models, labels), "compatibility table")))
    if new_models:
        out.append(_html_section("New entrants — reported separately", _html_table("New entrants have no prior comparable observation", ["Model", "Popularity / proxy", "Evaluation", "Compatibility", "Guidance"], _comparison_rows(new_models, labels), "new entrants")))
    else:
        out.append(_html_section("New entrants", "<p class=\"unknown\">No watchlist-reviewed new entrants in this snapshot.</p>"))
    out.append(_html_section("Official lab and repository announcements", _html_table("Parsed official announcements", ["Model", "Announcement", "Published", "URL", "Citation"], _announcement_rows(snapshot, labels), "announcements")))
    out.append(_html_section("Separate usage and workflow signals", _html_table("Source families remain separate", ["Source family", "Model", "Metric", "Value", "As of", "Source URL", "Citation"], _usage_rows(snapshot, labels), "usage signals")))
    out.append(_html_section("Hardware identity and captured requirements", _html_table("Unresolved identities are excluded", ["Requested item", "Identity", "Exact model/part number", "Configuration", "Captured memory/VRAM", "Price status", "Citation"], _hardware_rows(snapshot, labels), "hardware table")))
    out.append(_html_section("Exact-SKU price over time", price_chart_html(series) + _html_table("Chart equivalent: every exact-SKU observation and gap", ["Hardware", "Exact model/part number", "Observed", "Price", "Status", "Source URL", "Citation"], _price_rows(series, labels), "price chart equivalent")))
    out.append(_html_section("Comparable deltas and non-comparable gaps", _html_table("Deltas are calculated only from comparable observations", ["Item", "Metric", "Previous", "Current", "Delta", "Status", "Reason", "Citation"], _delta_rows(deltas, labels), "delta table")))
    out.append(_html_section("Numeric provenance register", _html_table("Every numeric claim with its metric, source, methodology, and snapshot reference", ["Item", "Dimension", "Metric / version", "Value(s)", "Observed / as-of", "Source URL", "Methodology", "Snapshot reference", "Citation"], provenance_rows, "numeric provenance register")))
    flags = "".join(f"<li>{_esc(flag)}</li>" for flag in _flags(snapshot))
    out.append(_html_section("Methodology notes and flags", f'<ul class="flags">{flags}</ul><p>All numeric observations carry source URL, date, metric definition, methodology, and snapshot reference through the cited provenance and source register. Missing, paywalled, blocked, and unverifiable claims are marked unknown rather than estimated.</p>'))
    out.append(_html_section("Source register", _html_table("Sources, dates, accessibility, methodology, and snapshot reference", ["Source", "URL", "Observed", "Published", "Accessibility", "Methodology", "Snapshot reference"], _source_rows(snapshot, source_records), "source register")))
    out.append(f'<footer>Self-contained report · snapshot {_esc(snapshot.get("snapshot_id", "unknown"))} · no external scripts or assets.</footer></main></body></html>')
    return "".join(out)


def build_report(snapshot: dict[str, Any], previous: dict[str, Any] | None = None,
                 history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build Markdown/HTML and the exact data used for charts and deltas."""
    working = deepcopy(snapshot)
    deltas = build_deltas(working, previous)
    working["deltas"] = deltas
    if history is None:
        history = ([previous] if previous else []) + [working]
    series = collect_price_series(history)
    # Keep actual source records used by historical chart/delta points.  The
    # current snapshot remains authoritative for duplicate source IDs.
    source_records: list[dict[str, Any]] = []
    seen_sources: set[str] = set()
    for snap in [working] + list(history or []):
        for source in snap.get("sources", []):
            if not isinstance(source, dict) or not source.get("source_id"):
                continue
            sid = str(source["source_id"])
            if sid in seen_sources:
                continue
            seen_sources.add(sid)
            record = deepcopy(source)
            record.setdefault("snapshot_id", snap.get("snapshot_id"))
            source_records.append(record)
    return {
        "snapshot": working,
        "deltas": deltas,
        "price_series": series,
        "source_records": source_records,
        "markdown": render_markdown(working, deltas, series, source_records),
        "html": render_html(working, deltas, series, source_records),
    }


def quality_checks(snapshot: dict[str, Any], report: dict[str, Any],
                   public_snapshot: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Automated QA gates used before any public write."""
    checks: list[dict[str, Any]] = []
    errors = validate_snapshot(snapshot)
    checks.append({"name": "schema_and_provenance", "passed": not errors, "detail": "; ".join(errors) or "snapshot and provenance valid"})
    composite = [path for path, key, _ in _walk_keys(snapshot) if key in _FORBIDDEN_SCORE_KEYS]
    checks.append({"name": "no_composite_score", "passed": not composite, "detail": "no composite score fields" if not composite else ", ".join(composite)})
    unresolved_ok = all(h.get("excluded_from_calculations") for h in snapshot.get("hardware", []) if h.get("identity_status") == "unresolved")
    checks.append({"name": "unresolved_hardware_excluded", "passed": unresolved_ok, "detail": "unresolved identities excluded" if unresolved_ok else "unresolved identity included in calculations"})
    html_text = report.get("html", "")
    accessible = all(token in html_text for token in ("<caption>", 'scope="col"', 'role="img"', "overflow-x:auto", "Source register"))
    checks.append({"name": "accessible_self_contained_html", "passed": accessible and "<script" not in html_text.lower(), "detail": "captions, table headers, chart labels, responsive tables, and no scripts" if accessible else "required accessibility/render markers missing"})
    if public_snapshot is not None:
        import json
        public_violations = scan_public_text(json.dumps(public_snapshot, ensure_ascii=False)) + scan_public_text(html_text)
        checks.append({"name": "public_sanitization", "passed": not public_violations, "detail": "public projection and HTML are clean" if not public_violations else ", ".join(public_violations)})
    return checks
