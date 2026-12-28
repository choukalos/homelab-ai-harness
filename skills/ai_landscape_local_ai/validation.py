"""Snapshot validation and provenance checks for the AI landscape pipeline.

This module intentionally uses only the Python standard library.  It is both
used by the skill and called directly by the standalone tests.  A snapshot can
contain unknown values, but a numeric value without a usable provenance record
is always an error.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Iterable


_REQUIRED_TOP = (
    "schema_version", "snapshot_id", "generated_at", "watchlist_version",
    "reporting_period", "sources", "models", "hardware", "usage_signals",
    "announcements", "quality",
)
_FORBIDDEN_SCORE_KEYS = {
    "composite_score", "composite_hotness", "hotness_score", "overall_score",
}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_datetime(value: Any) -> bool:
    if not isinstance(value, str) or not value or ("T" not in value and " " not in value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _valid_date(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _valid_month(value: Any) -> bool:
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}$", value):
        return False
    return 1 <= int(value.split("-")[1]) <= 12


def _walk_keys(value: Any, path: str = "snapshot"):
    if isinstance(value, dict):
        for key, child in value.items():
            yield path + "." + str(key), key, child
            yield from _walk_keys(child, path + "." + str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_keys(child, f"{path}[{index}]")


def validate_snapshot(snapshot: Any) -> list[str]:
    """Return a list of deterministic validation errors (empty means valid).

    The checks are deliberately semantic as well as structural: the JSON Schema
    describes the shape, while these checks enforce the pipeline's trust rules
    (exact identities, provenance, accessible numeric sources, and uncertainty).
    """
    errors: list[str] = []
    if not isinstance(snapshot, dict):
        return ["snapshot must be an object"]
    for key in _REQUIRED_TOP:
        if key not in snapshot:
            errors.append(f"missing top-level field: {key}")
    if errors:
        return errors
    if snapshot.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'")
    for key in ("snapshot_id", "generated_at", "watchlist_version"):
        if not isinstance(snapshot.get(key), str) or not snapshot.get(key):
            errors.append(f"{key} must be a non-empty string")
    if not _valid_datetime(snapshot.get("generated_at")):
        errors.append("generated_at must be an ISO date-time")
    period = snapshot.get("reporting_period")
    if not isinstance(period, dict):
        errors.append("reporting_period must be an object")
    else:
        for key in ("previous_month", "current_month"):
            if not _valid_month(period.get(key)):
                errors.append(f"reporting_period.{key} must be YYYY-MM")
        for key in ("start", "end"):
            # start/end are required structural fields, unlike optional source
            # publication dates where null is a meaningful unknown value.
            if not isinstance(period.get(key), str) or not _valid_date(period.get(key)):
                errors.append(f"reporting_period.{key} must be YYYY-MM-DD")

    sources = snapshot.get("sources")
    source_by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(sources, list):
        errors.append("sources must be an array")
        sources = []
    for index, source in enumerate(sources):
        path = f"sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{path} must be an object")
            continue
        sid = source.get("source_id")
        if not isinstance(sid, str) or not sid:
            errors.append(f"{path}.source_id is required")
        elif sid in source_by_id:
            errors.append(f"duplicate source_id: {sid}")
        else:
            source_by_id[sid] = source
        for key in ("url", "observed_at", "methodology", "accessibility"):
            if key not in source:
                errors.append(f"{path}.{key} is required")
        if not isinstance(source.get("url"), str) or not source.get("url", "").startswith("https://"):
            errors.append(f"{path}.url must be an HTTPS URL")
        if not _valid_datetime(source.get("observed_at")):
            errors.append(f"{path}.observed_at must be an ISO date-time")
        if source.get("accessibility") not in {"ok", "paywalled", "blocked", "unverifiable", "error"}:
            errors.append(f"{path}.accessibility is invalid")
        if not _valid_date(source.get("publication_date")):
            errors.append(f"{path}.publication_date must be YYYY-MM-DD or null")

    def check_provenance(prov: Any, path: str, metric: str | None = None,
                         allowed_snapshot_ids: set[str] | None = None) -> None:
        if not isinstance(prov, dict):
            errors.append(f"{path} must be an object")
            return
        required = ("source_id", "source_url", "observed_at", "metric", "methodology", "snapshot_id")
        for key in required:
            if key not in prov:
                errors.append(f"{path}.{key} is required")
        sid = prov.get("source_id")
        source = source_by_id.get(sid)
        if source is None:
            errors.append(f"{path}.source_id does not resolve: {sid}")
        elif source.get("accessibility") != "ok":
            errors.append(f"{path} uses non-accessible source {sid}")
        if source is not None and prov.get("source_url") != source.get("url"):
            errors.append(f"{path}.source_url does not match source registry URL")
        if not _valid_datetime(prov.get("observed_at")):
            errors.append(f"{path}.observed_at must be an ISO date-time")
        if not _valid_date(prov.get("publication_date")):
            errors.append(f"{path}.publication_date must be YYYY-MM-DD or null")
        if not isinstance(prov.get("metric"), str) or not prov.get("metric"):
            errors.append(f"{path}.metric must be non-empty")
        if metric is not None and prov.get("metric") != metric:
            errors.append(f"{path}.provenance.metric does not match observation metric")
        if not isinstance(prov.get("methodology"), str) or not prov.get("methodology"):
            errors.append(f"{path}.methodology must be non-empty")
        allowed = allowed_snapshot_ids or {snapshot.get("snapshot_id")}
        if prov.get("snapshot_id") not in allowed:
            errors.append(f"{path}.snapshot_id must reference this snapshot or a declared seed baseline")

    hardware_identities = {
        item.get("hardware_id"): item.get("identity_status")
        for item in snapshot.get("hardware", []) if isinstance(item, dict)
    } if isinstance(snapshot.get("hardware", []), list) else {}

    models = snapshot.get("models")
    if not isinstance(models, list):
        errors.append("models must be an array")
        models = []
    model_ids: set[str] = set()
    for index, model in enumerate(models):
        path = f"models[{index}]"
        if not isinstance(model, dict):
            errors.append(f"{path} must be an object")
            continue
        mid = model.get("model_id")
        if not isinstance(mid, str) or not mid:
            errors.append(f"{path}.model_id is required")
        elif mid in model_ids:
            errors.append(f"duplicate model_id: {mid}")
        else:
            model_ids.add(mid)
        for key in ("name", "family", "license", "official_url"):
            if not isinstance(model.get(key), str) or not model.get(key):
                errors.append(f"{path}.{key} must be non-empty")
        if not isinstance(model.get("new_entrant"), bool):
            errors.append(f"{path}.new_entrant must be boolean")
        if not _valid_date(model.get("first_observed_at")):
            errors.append(f"{path}.first_observed_at must be YYYY-MM-DD or null")
        for key in ("popularity", "evaluations", "compatibility"):
            if not isinstance(model.get(key), list):
                errors.append(f"{path}.{key} must be an array")
        for p_index, item in enumerate(model.get("popularity", []) if isinstance(model.get("popularity"), list) else []):
            ppath = f"{path}.popularity[{p_index}]"
            if not isinstance(item, dict):
                errors.append(f"{ppath} must be an object")
                continue
            if not _is_number(item.get("value")) and item.get("value") is not None:
                errors.append(f"{ppath}.value must be numeric or null")
            for key in ("metric", "unit", "as_of"):
                if not isinstance(item.get(key), str) or not item.get(key):
                    errors.append(f"{ppath}.{key} must be non-empty")
            if not _valid_datetime(item.get("as_of")):
                errors.append(f"{ppath}.as_of must be an ISO date-time")
            check_provenance(item.get("provenance"), ppath + ".provenance", item.get("metric"))
        for e_index, item in enumerate(model.get("evaluations", []) if isinstance(model.get("evaluations"), list) else []):
            epath = f"{path}.evaluations[{e_index}]"
            if not isinstance(item, dict):
                errors.append(f"{epath} must be an object")
                continue
            if not _is_number(item.get("value")) and item.get("value") is not None:
                errors.append(f"{epath}.value must be numeric or null")
            for key in ("metric", "evaluation_version", "as_of"):
                if not isinstance(item.get(key), str) or not item.get(key):
                    errors.append(f"{epath}.{key} must be non-empty")
            if not _valid_datetime(item.get("as_of")):
                errors.append(f"{epath}.as_of must be an ISO date-time")
            check_provenance(item.get("provenance"), epath + ".provenance", item.get("metric"))
        for c_index, item in enumerate(model.get("compatibility", []) if isinstance(model.get("compatibility"), list) else []):
            cpath = f"{path}.compatibility[{c_index}]"
            if not isinstance(item, dict):
                errors.append(f"{cpath} must be an object")
                continue
            hardware_id = item.get("hardware_id")
            if not isinstance(hardware_id, str) or not hardware_id:
                errors.append(f"{cpath}.hardware_id is required")
            elif hardware_id not in hardware_identities:
                errors.append(f"{cpath}.hardware_id does not resolve to a requested hardware row")
            source_mid = item.get("source_model_id")
            if source_mid is not None and not isinstance(source_mid, str):
                errors.append(f"{cpath}.source_model_id must be a string when present")
            aliases = model.get("catalog_aliases", {})
            alias_values = set(aliases.values()) if isinstance(aliases, dict) else set()
            allowed_source_ids = {mid} | alias_values
            if source_mid is not None and source_mid not in allowed_source_ids:
                errors.append(f"{cpath}.source_model_id must be the reviewed model ID or an exact catalog alias")
            if not isinstance(source_mid, str) or not source_mid:
                errors.append(f"{cpath}.source_model_id is required for sourced compatibility guidance")
            if item.get("deployment") not in {"local", "cloud", "either", "unknown"}:
                errors.append(f"{cpath}.deployment is invalid")
            confidence = item.get("confidence")
            if confidence not in {"captured", "unknown", "unverifiable"}:
                errors.append(f"{cpath}.confidence is invalid")
            for key in ("memory_requirement_gb", "vram_requirement_gb"):
                value = item.get(key)
                if value is not None and not _is_number(value):
                    errors.append(f"{cpath}.{key} must be numeric or null")
                if value is not None and confidence != "captured":
                    errors.append(f"{cpath}.{key} cannot be numeric unless confidence=captured")
                if hardware_identities.get(hardware_id) == "unresolved" and value is not None:
                    errors.append(f"{cpath}.{key} cannot be numeric for unresolved hardware")
            if hardware_identities.get(hardware_id) == "unresolved" and (
                    confidence != "unverifiable" or item.get("deployment") != "unknown"):
                errors.append(f"{cpath}: unresolved hardware must remain unverifiable/unknown")
            check_provenance(item.get("provenance"), cpath + ".provenance")

    hardware = snapshot.get("hardware")
    if not isinstance(hardware, list):
        errors.append("hardware must be an array")
        hardware = []
    hardware_ids: set[str] = set()
    for index, item in enumerate(hardware):
        path = f"hardware[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        hid = item.get("hardware_id")
        if not isinstance(hid, str) or not hid:
            errors.append(f"{path}.hardware_id is required")
        elif hid in hardware_ids:
            errors.append(f"duplicate hardware_id: {hid}")
        else:
            hardware_ids.add(hid)
        for key in ("requested_name", "configuration", "observed_at", "methodology", "snapshot_id"):
            if not isinstance(item.get(key), str) or not item.get(key):
                errors.append(f"{path}.{key} must be non-empty")
        if not _valid_datetime(item.get("observed_at")):
            errors.append(f"{path}.observed_at must be an ISO date-time")
        status = item.get("identity_status")
        if status not in {"resolved", "unresolved"}:
            errors.append(f"{path}.identity_status is invalid")
        excluded = item.get("excluded_from_calculations")
        if not isinstance(excluded, bool):
            errors.append(f"{path}.excluded_from_calculations must be boolean")
        if status == "unresolved":
            if excluded is not True:
                errors.append(f"{path}: unresolved hardware must be excluded_from_calculations=true")
            if item.get("model_part_number") is not None:
                errors.append(f"{path}: unresolved hardware must not have a model/part number")
            for key in ("memory_gb", "vram_gb"):
                if item.get(key) is not None:
                    errors.append(f"{path}: unresolved hardware must not have numeric {key}")
            if item.get("price_observations"):
                errors.append(f"{path}: unresolved hardware must not have price observations")
        elif status == "resolved":
            if not isinstance(item.get("snapshot_id"), str) or not item.get("snapshot_id"):
                errors.append(f"{path}: resolved hardware needs a snapshot reference")
            if excluded is not False:
                errors.append(f"{path}: resolved hardware must be included in calculations")
            if not isinstance(item.get("model_part_number"), str) or not item.get("model_part_number"):
                errors.append(f"{path}: resolved hardware needs an exact model/part number")
            if not isinstance(item.get("source_url"), str) or not item.get("source_url", "").startswith("https://"):
                errors.append(f"{path}: resolved hardware needs an HTTPS source URL")
            source = source_by_id.get(item.get("source_id"))
            if source is None or source.get("accessibility") != "ok":
                errors.append(f"{path}: resolved hardware needs an accessible source")
            for key in ("memory_gb", "vram_gb"):
                value = item.get(key)
                if value is not None and not _is_number(value):
                    errors.append(f"{path}.{key} must be numeric or null")
                if value is not None:
                    # Hardware capacity is a numeric claim too.  Its item-level
                    # source/date/methodology/snapshot fields are the provenance
                    # record; do not let a bare number enter the public report.
                    metric = "hardware_system_memory_gb" if key == "memory_gb" else "hardware_vram_gb"
                    check_provenance({
                        "source_id": item.get("source_id"), "source_url": item.get("source_url"),
                        "observed_at": item.get("observed_at"), "publication_date": item.get("publication_date"),
                        "metric": metric, "methodology": item.get("methodology"), "snapshot_id": item.get("snapshot_id"),
                    }, f"{path}.{key}.provenance", metric,
                    allowed_snapshot_ids={snapshot.get("snapshot_id"), snapshot.get("baseline_snapshot_id")})
        observations = item.get("price_observations")
        if not isinstance(observations, list):
            errors.append(f"{path}.price_observations must be an array")
            observations = []
        for o_index, observation in enumerate(observations):
            opath = f"{path}.price_observations[{o_index}]"
            if not isinstance(observation, dict):
                errors.append(f"{opath} must be an object")
                continue
            if observation.get("price_usd") is not None and not _is_number(observation.get("price_usd")):
                errors.append(f"{opath}.price_usd must be numeric or null")
            for key in ("observed_at", "currency", "source_id", "source_url", "metric", "methodology", "snapshot_id"):
                if key not in observation:
                    errors.append(f"{opath}.{key} is required")
            if not _valid_datetime(observation.get("observed_at")):
                errors.append(f"{opath}.observed_at must be an ISO date-time")
            if observation.get("currency") != "USD":
                errors.append(f"{opath}.currency must be USD")
            if _is_number(observation.get("price_usd")):
                for key in ("source_id", "source_url", "metric", "methodology", "snapshot_id"):
                    if not isinstance(observation.get(key), str) or not observation.get(key):
                        errors.append(f"{opath}: numeric price lacks {key}")
                if not str(observation.get("source_url", "")).startswith("https://"):
                    errors.append(f"{opath}: numeric price needs an HTTPS source_url")
            if not _valid_date(observation.get("publication_date")):
                errors.append(f"{opath}.publication_date must be YYYY-MM-DD or null")
            source = source_by_id.get(observation.get("source_id"))
            if source is None:
                errors.append(f"{opath}.source_id does not resolve")
            else:
                if source.get("accessibility") != "ok" and observation.get("price_usd") is not None:
                    errors.append(f"{opath}: numeric price requires an accessible source")
                if source.get("url") != observation.get("source_url"):
                    errors.append(f"{opath}.source_url does not match source registry URL")
            observation_snapshot = observation.get("snapshot_id")
            allowed_snapshots = {snapshot.get("snapshot_id"), snapshot.get("baseline_snapshot_id")}
            if not isinstance(observation_snapshot, str) or not observation_snapshot:
                errors.append(f"{opath}.snapshot_id is required")
            elif observation_snapshot not in allowed_snapshots:
                errors.append(f"{opath}.snapshot_id must reference this snapshot or the declared seed baseline")
            if observation.get("model_part_number") is not None and observation.get("model_part_number") != item.get("model_part_number"):
                errors.append(f"{opath}: price observation SKU does not match hardware identity")

    # Compatibility is a sourced requirement, not an inference from hardware
    # capacity. Unresolved/excluded rows may document uncertainty, but can
    # never carry captured numeric requirements or a deployment conclusion.
    hardware_by_id = {item.get("hardware_id"): item for item in hardware if isinstance(item, dict)}
    for model in models:
        if not isinstance(model, dict):
            continue
        for item in model.get("compatibility", []) if isinstance(model.get("compatibility"), list) else []:
            if not isinstance(item, dict):
                continue
            hardware_item = hardware_by_id.get(item.get("hardware_id"))
            if hardware_item is None:
                errors.append(f"models[{model.get('model_id', 'unknown')}].compatibility references unknown hardware {item.get('hardware_id')}")
                continue
            if hardware_item.get("identity_status") == "unresolved" or hardware_item.get("excluded_from_calculations"):
                if item.get("confidence") == "captured" or item.get("deployment") != "unknown":
                    errors.append(f"models[{model.get('model_id', 'unknown')}].compatibility: unresolved hardware must remain unknown")
                if any(item.get(key) is not None for key in ("memory_requirement_gb", "vram_requirement_gb")):
                    errors.append(f"models[{model.get('model_id', 'unknown')}].compatibility: unresolved hardware cannot have numeric requirements")

    signals = snapshot.get("usage_signals")
    if not isinstance(signals, list):
        errors.append("usage_signals must be an array")
        signals = []
    for index, signal in enumerate(signals):
        path = f"usage_signals[{index}]"
        if not isinstance(signal, dict):
            errors.append(f"{path} must be an object")
            continue
        if signal.get("source_family") not in {"openrouter", "hugging_face", "github", "reddit", "workflow"}:
            errors.append(f"{path}.source_family is invalid")
        if not _is_number(signal.get("value")) and signal.get("value") is not None:
            errors.append(f"{path}.value must be numeric or null")
        if not _valid_datetime(signal.get("as_of")):
            errors.append(f"{path}.as_of must be an ISO date-time")
        check_provenance(signal.get("provenance"), path + ".provenance", signal.get("metric"))

    announcements = snapshot.get("announcements")
    if not isinstance(announcements, list):
        errors.append("announcements must be an array")
        announcements = []
    for index, announcement in enumerate(announcements):
        path = f"announcements[{index}]"
        if not isinstance(announcement, dict):
            errors.append(f"{path} must be an object")
            continue
        for key in ("model_id", "title", "url", "source_id"):
            if not isinstance(announcement.get(key), str) or not announcement.get(key):
                errors.append(f"{path}.{key} must be non-empty")
        if announcement.get("source_id") not in source_by_id:
            errors.append(f"{path}.source_id does not resolve")

    # Derived numeric deltas must retain the same audit trail as source
    # observations. This check runs after build_report adds deltas to the
    # working snapshot during automated QA.
    deltas = snapshot.get("deltas", [])
    if not isinstance(deltas, list):
        errors.append("deltas must be an array")
        deltas = []
    for index, delta in enumerate(deltas):
        path = f"deltas[{index}]"
        if not isinstance(delta, dict):
            errors.append(f"{path} must be an object")
            continue
        numeric_values = [key for key in ("previous_value", "current_value", "delta") if _is_number(delta.get(key))]
        if not numeric_values:
            continue
        for key in ("source_id", "source_url", "observed_at", "methodology", "snapshot_id", "previous_snapshot_id"):
            if not isinstance(delta.get(key), str) or not delta.get(key):
                errors.append(f"{path}: numeric derived value lacks {key} provenance")
        if not isinstance(delta.get("source_url"), str) or not delta.get("source_url", "").startswith("https://"):
            errors.append(f"{path}: numeric derived value needs an HTTPS source_url")
        if not _valid_datetime(delta.get("observed_at")):
            errors.append(f"{path}: numeric derived value needs an observed_at date-time")
        if _is_number(delta.get("previous_value")) and not _valid_datetime(delta.get("previous_observed_at")):
            errors.append(f"{path}: previous numeric value needs previous_observed_at")
        if _is_number(delta.get("current_value")) and not (
            _valid_datetime(delta.get("current_observed_at")) or _valid_datetime(delta.get("observed_at"))
        ):
            errors.append(f"{path}: current numeric value needs a current observation date")
        if _is_number(delta.get("delta")) and not (
            _is_number(delta.get("previous_value")) and _is_number(delta.get("current_value"))
            and _valid_datetime(delta.get("previous_observed_at"))
            and (_valid_datetime(delta.get("current_observed_at")) or _valid_datetime(delta.get("observed_at")))
        ):
            errors.append(f"{path}: numeric delta needs two sourced, dated values")

    quality = snapshot.get("quality")
    if not isinstance(quality, dict):
        errors.append("quality must be an object")
    else:
        for key in ("qa_passed", "checks", "errors", "warnings"):
            if key not in quality:
                errors.append(f"quality.{key} is required")
        if not isinstance(quality.get("qa_passed"), bool):
            errors.append("quality.qa_passed must be boolean")
        for key in ("checks", "errors", "warnings"):
            if not isinstance(quality.get(key), list):
                errors.append(f"quality.{key} must be an array")

    for path, key, _ in _walk_keys(snapshot):
        if key in _FORBIDDEN_SCORE_KEYS:
            errors.append(f"composite score field is forbidden at {path}")
    return errors


def validate_inputs(registry: Any, watchlist: Any, baseline: Any) -> list[str]:
    """Validate the reviewed inputs before any network collection starts."""
    errors: list[str] = []
    if not isinstance(watchlist, dict) or not isinstance(watchlist.get("entries"), list):
        return ["watchlist.entries must be an array"]
    entries = watchlist["entries"]
    model_ids: set[str] = set()
    alias_owners: dict[tuple[str, str], str] = {}
    for index, entry in enumerate(entries):
        path = f"watchlist.entries[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{path} must be an object")
            continue
        mid = entry.get("model_id")
        if not isinstance(mid, str) or not mid:
            errors.append(f"{path}.model_id is required")
        elif mid in model_ids:
            errors.append(f"duplicate watchlist model_id: {mid}")
        else:
            model_ids.add(mid)
        for key in ("name", "family", "license", "official_url"):
            if not isinstance(entry.get(key), str) or not entry.get(key):
                errors.append(f"{path}.{key} must be non-empty")
        if not isinstance(entry.get("new_entrant"), bool):
            errors.append(f"{path}.new_entrant must be boolean")
        if not _valid_date(entry.get("first_observed_at")):
            errors.append(f"{path}.first_observed_at must be YYYY-MM-DD or null")
        if not isinstance(entry.get("reviewed_at"), str) or not _valid_date(entry.get("reviewed_at")):
            errors.append(f"{path}.reviewed_at must be YYYY-MM-DD")
        aliases = entry.get("catalog_aliases", {})
        if not isinstance(aliases, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in aliases.items()):
            errors.append(f"{path}.catalog_aliases must contain exact string identifiers")
        else:
            for source_name, alias in aliases.items():
                alias_key = (source_name, alias)
                if alias_key in alias_owners and alias_owners[alias_key] != mid:
                    errors.append(f"{path}.catalog_aliases duplicates {alias_owners[alias_key]}: {source_name}={alias}")
                else:
                    alias_owners[alias_key] = mid
    if not isinstance(registry, dict) or not isinstance(registry.get("sources"), list):
        errors.append("sources.sources must be an array")
        registry = {"sources": []}
    source_ids: set[str] = set()
    for index, source in enumerate(registry["sources"]):
        path = f"sources.sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{path} must be an object")
            continue
        sid = source.get("source_id")
        if not isinstance(sid, str) or not sid:
            errors.append(f"{path}.source_id is required")
        elif sid in source_ids:
            errors.append(f"duplicate source_id: {sid}")
        else:
            source_ids.add(sid)
        if not isinstance(source.get("url"), str) or not source.get("url", "").startswith("https://"):
            errors.append(f"{path}.url must be HTTPS")
        if not isinstance(source.get("kind"), str) or not source.get("kind"):
            errors.append(f"{path}.kind is required")
        if not isinstance(source.get("methodology"), str) or not source.get("methodology"):
            errors.append(f"{path}.methodology is required")
        if not isinstance(source.get("enabled"), bool):
            errors.append(f"{path}.enabled must be boolean")
        mapped = source.get("watchlist_model_id")
        if source.get("kind") in {"github_releases", "official_release", "hugging_face_model"} and mapped not in model_ids:
            errors.append(f"{path}.watchlist_model_id must be a reviewed model ID")
        if mapped is not None and (not isinstance(mapped, str) or mapped not in model_ids):
            errors.append(f"{path}.watchlist_model_id is not reviewed: {mapped}")
        workflow_map = source.get("workflow_map", {})
        if not isinstance(workflow_map, dict) or any(
                not isinstance(value, str) or value not in model_ids for value in workflow_map.values()):
            errors.append(f"{path}.workflow_map values must be reviewed model IDs")
    if not isinstance(baseline, dict) or not isinstance(baseline.get("hardware"), list):
        errors.append("baseline.hardware must be an array")
        return errors
    baseline_id = baseline.get("baseline_id")
    if not isinstance(baseline_id, str) or not baseline_id:
        errors.append("baseline.baseline_id is required")
    hardware_ids: set[str] = set()
    for index, item in enumerate(baseline["hardware"]):
        path = f"baseline.hardware[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path} must be an object")
            continue
        hid = item.get("hardware_id")
        if not isinstance(hid, str) or not hid:
            errors.append(f"{path}.hardware_id is required")
        elif hid in hardware_ids:
            errors.append(f"duplicate hardware_id: {hid}")
        else:
            hardware_ids.add(hid)
        for key in ("requested_name", "configuration", "observed_at", "methodology", "snapshot_id"):
            if not isinstance(item.get(key), str) or not item.get(key):
                errors.append(f"{path}.{key} must be non-empty")
        if not _valid_datetime(item.get("observed_at")):
            errors.append(f"{path}.observed_at must be an ISO date-time")
        if item.get("snapshot_id") != baseline_id:
            errors.append(f"{path}.snapshot_id must reference baseline_id")
        status = item.get("identity_status")
        if status not in {"resolved", "unresolved"}:
            errors.append(f"{path}.identity_status is invalid")
        if status == "resolved":
            if not isinstance(item.get("model_part_number"), str) or not item.get("model_part_number"):
                errors.append(f"{path}: resolved hardware needs an exact model/part number")
            if not isinstance(item.get("source_url"), str) or not item.get("source_url", "").startswith("https://"):
                errors.append(f"{path}: resolved hardware needs an HTTPS source URL")
            if item.get("excluded_from_calculations") is not False:
                errors.append(f"{path}: resolved hardware must be included")
        elif status == "unresolved":
            if item.get("excluded_from_calculations") is not True or item.get("model_part_number") is not None:
                errors.append(f"{path}: unresolved hardware must be excluded and have no exact identifier")
            if item.get("price_observations"):
                errors.append(f"{path}: unresolved hardware cannot have price observations")
            if (item.get("memory_gb") is not None or item.get("vram_gb") is not None
                    or item.get("deployment") not in (None, "unknown")
                    or item.get("deployment_requirements") not in (None, "unknown")):
                errors.append(f"{path}: unresolved hardware cannot have inferred requirements")
        if not isinstance(item.get("price_observations", []), list):
            errors.append(f"{path}.price_observations must be an array")
        for observation in item.get("price_observations", []) if isinstance(item.get("price_observations"), list) else []:
            if not isinstance(observation, dict):
                errors.append(f"{path}.price_observations must contain objects")
                continue
            for key in ("observed_at", "source_id", "source_url", "metric", "methodology", "snapshot_id"):
                if not isinstance(observation.get(key), str) or not observation.get(key):
                    errors.append(f"{path}: price observation lacks {key}")
            if not _valid_datetime(observation.get("observed_at")):
                errors.append(f"{path}: price observation observed_at is invalid")
            if observation.get("snapshot_id") != baseline_id:
                errors.append(f"{path}: price observation must reference baseline_id")
    return errors


def require_valid_snapshot(snapshot: Any) -> None:
    errors = validate_snapshot(snapshot)
    if errors:
        raise ValueError("snapshot validation failed: " + "; ".join(errors))


def iter_numeric_provenance(snapshot: dict[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    """Yield provenance objects for numeric claims (useful for QA/reporting)."""
    for model in snapshot.get("models", []):
        for key in ("popularity", "evaluations", "compatibility"):
            for item in model.get(key, []):
                if key == "compatibility":
                    if any(item.get(k) is not None for k in ("memory_requirement_gb", "vram_requirement_gb")):
                        yield f"{model.get('model_id')}.{key}", item.get("provenance", {})
                elif item.get("value") is not None:
                    yield f"{model.get('model_id')}.{key}", item.get("provenance", {})
    for hardware in snapshot.get("hardware", []):
        for field, metric in (("memory_gb", "hardware_system_memory_gb"), ("vram_gb", "hardware_vram_gb")):
            if _is_number(hardware.get(field)):
                yield f"{hardware.get('hardware_id')}.{field}", {
                    "source_id": hardware.get("source_id"), "source_url": hardware.get("source_url"),
                    "observed_at": hardware.get("observed_at"), "publication_date": hardware.get("publication_date"),
                    "metric": metric, "methodology": hardware.get("methodology"), "snapshot_id": hardware.get("snapshot_id"),
                }
        for observation in hardware.get("price_observations", []):
            if observation.get("price_usd") is not None:
                yield f"{hardware.get('hardware_id')}.price", {
                    "source_id": observation.get("source_id"),
                    "source_url": observation.get("source_url"),
                    "observed_at": observation.get("observed_at"),
                    "publication_date": observation.get("publication_date"),
                    "metric": observation.get("metric"),
                    "methodology": observation.get("methodology"),
                    "snapshot_id": observation.get("snapshot_id"),
                }
    for signal in snapshot.get("usage_signals", []):
        if signal.get("value") is not None:
            yield f"usage.{signal.get('metric')}", signal.get("provenance", {})
