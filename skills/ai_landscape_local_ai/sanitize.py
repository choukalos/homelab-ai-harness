"""Fail-closed public projection for the monthly brief.

Private snapshots are useful for audit, but they are not a publishing format.
This module copies only explicitly public fields, then scans the resulting JSON,
Markdown, and HTML for host paths, capture/history references, credentials, and
active HTML content.  A suspicious value raises instead of being published.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any


class PublicSanitizationError(ValueError):
    """Raised when a public artifact could expose private or active content."""


# Host-path matching is intentionally anchored to a path-like boundary.  A
# normal public URL containing a /data/ path segment is not a host path.
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?:^|[\s\"'=>(])/(?:home|workspace|data|media-store|publish|etc|var|usr|opt|root|tmp)/", re.I), "host path"),
    (re.compile(r"(?:^|[\s\"'=>(])/(?:home|workspace|data|media-store|publish|etc|var|usr|opt|root|tmp)", re.I), "host path"),
    (re.compile(r"file:///", re.I), "host path"),
    # Match raw capture paths at a token boundary, not the legitimate
    # Hugging Face `/raw/main/README.md` public source URL.
    (re.compile(r"\braw(?:_captures?|\s+captures?)\b|(?:^|[\s\"'=>(])raw/|\braw_response\b|\bcapture_(?:file|sha256|bytes)\b", re.I), "raw capture reference"),
    (re.compile(r"\bsnapshots?/|\bsnapshot_history\b|private[_ -]?(?:snapshot|history|context)|private (?:memory|knowledge)|memory/kb|kb_search|\bunredacted\b", re.I), "private history/reference"),
    (re.compile(r"\bSYNTHETIC FIXTURE\b|\bfixture_note\b", re.I), "synthetic fixture"),
    (re.compile(r"\b(?:api[_ -]?key|access[_ -]?token|auth(?:orization)?|bearer|password|secret|credentials?)\b", re.I), "credential reference"),
    (re.compile(r"\b(?:LITELLM|SKILL_RUNNER|GITHUB|OPENAI|ANTHROPIC|MCP)_[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*\b", re.I), "credential environment reference"),
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}", re.I), "credential value"),
    (re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY", re.I), "private key"),
]
_ACTIVE_HTML = re.compile(
    r"<\s*(?:script|iframe|object|embed|form|input|link|base)\b|\bon[a-z]+\s*=|javascript\s*:|vbscript\s*:|data\s*:\s*text/html|srcdoc\s*=|http-equiv\s*=\s*[\"']?refresh",
    re.I,
)


def scan_public_text(text: str) -> list[str]:
    """Return human-readable violations; an empty list means safe."""
    if not isinstance(text, str):
        return ["public content is not text"]
    violations = [label for pattern, label in _PATTERNS if pattern.search(text)]
    if _ACTIVE_HTML.search(text):
        violations.append("active HTML content")
    # Preserve order while avoiding duplicate findings.
    return list(dict.fromkeys(violations))


def _public_provenance(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "source_id", "source_url", "observed_at", "publication_date", "metric",
        "methodology", "snapshot_id",
    )
    return {key: deepcopy(value[key]) for key in keys if key in value}


def _public_source(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "source_id", "url", "kind", "observed_at", "publication_date",
        "methodology", "accessibility", "http_status", "snapshot_id",
    )
    return {key: deepcopy(value[key]) for key in keys if key in value}


def _public_popularity(value: dict[str, Any]) -> dict[str, Any]:
    keys = ("metric", "value", "unit", "as_of", "source_family", "source_model_id")
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["provenance"] = _public_provenance(value.get("provenance", {}))
    return result


def _public_evaluation(value: dict[str, Any]) -> dict[str, Any]:
    keys = ("metric", "value", "evaluation_version", "as_of", "source_model_id")
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["provenance"] = _public_provenance(value.get("provenance", {}))
    return result


def _public_compatibility(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "hardware_id", "source_model_id", "deployment", "confidence", "memory_requirement_gb",
        "vram_requirement_gb", "guidance",
    )
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["provenance"] = _public_provenance(value.get("provenance", {}))
    return result


def _public_model(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "model_id", "name", "family", "lab", "license", "license_url",
        "official_url", "new_entrant", "first_observed_at", "observation_status", "catalog_aliases",
    )
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["popularity"] = [_public_popularity(x) for x in value.get("popularity", [])]
    result["evaluations"] = [_public_evaluation(x) for x in value.get("evaluations", [])]
    result["compatibility"] = [_public_compatibility(x) for x in value.get("compatibility", [])]
    return result


def _public_price(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "observed_at", "price_usd", "currency", "source_id", "source_url",
        "publication_date", "metric", "methodology", "snapshot_id", "status",
        "model_part_number",
    )
    return {key: deepcopy(value[key]) for key in keys if key in value}


def _public_hardware(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "hardware_id", "requested_name", "identity_status", "manufacturer",
        "model_part_number", "configuration", "memory_gb", "vram_gb",
        "memory_kind", "source_id", "source_url", "related_source_url",
        "observed_at", "methodology", "resolution_reason", "price_status",
        "deployment_requirements", "excluded_from_calculations", "snapshot_id",
    )
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["price_observations"] = [_public_price(x) for x in value.get("price_observations", [])]
    return result


def _public_signal(value: dict[str, Any]) -> dict[str, Any]:
    keys = ("source_family", "model_id", "metric", "value", "as_of")
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    result["provenance"] = _public_provenance(value.get("provenance", {}))
    return result


def _public_announcement(value: dict[str, Any]) -> dict[str, Any]:
    keys = ("model_id", "title", "url", "published_at", "source_id")
    return {key: deepcopy(value[key]) for key in keys if key in value}


def _public_delta(value: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "model_id", "hardware_id", "model_part_number", "metric",
        "evaluation_version", "unit", "status", "reason", "previous_value",
        "current_value", "delta", "previous_observed_at", "current_observed_at",
        "source_id", "source_url", "observed_at", "methodology", "snapshot_id",
        "previous_snapshot_id",
    )
    result = {key: deepcopy(value[key]) for key in keys if key in value}
    if isinstance(value.get("provenance"), dict):
        result["provenance"] = _public_provenance(value["provenance"])
    return result


def sanitize_public_snapshot(snapshot: dict[str, Any], *, allow_fixture: bool = False) -> dict[str, Any]:
    """Project a private snapshot onto public derived-data fields only.

    ``allow_fixture`` is for an explicitly private dry-run only.  The normal
    publisher must leave it false so synthetic test evidence cannot be
    accidentally projected into a public artifact.
    """
    if not isinstance(snapshot, dict):
        raise PublicSanitizationError("snapshot must be an object")
    if snapshot.get("fixture_note") and not allow_fixture:
        raise PublicSanitizationError("synthetic fixture snapshots cannot be projected for publication")
    public: dict[str, Any] = {}
    for key in ("schema_version", "snapshot_id", "generated_at", "watchlist_version", "baseline_snapshot_id", "reporting_period"):
        if key in snapshot:
            public[key] = deepcopy(snapshot[key])
    public["sources"] = [_public_source(x) for x in snapshot.get("sources", [])]
    public["models"] = [_public_model(x) for x in snapshot.get("models", [])]
    public["hardware"] = [_public_hardware(x) for x in snapshot.get("hardware", [])]
    public["usage_signals"] = [_public_signal(x) for x in snapshot.get("usage_signals", [])]
    public["announcements"] = [_public_announcement(x) for x in snapshot.get("announcements", [])]
    public["new_entrants"] = [m["model_id"] for m in public["models"] if m.get("new_entrant")]
    if "deltas" in snapshot:
        public["deltas"] = [_public_delta(x) for x in snapshot.get("deltas", [])]
    violations = scan_public_text(json.dumps(public, ensure_ascii=False, sort_keys=True))
    if violations:
        raise PublicSanitizationError("public snapshot contains " + ", ".join(violations))
    return public


def sanitize_public_source_records(source_records: Any) -> list[dict[str, Any]]:
    """Allowlist source metadata used only to resolve historical citations."""
    if not isinstance(source_records, list):
        raise PublicSanitizationError("public source records must be an array")
    projected = []
    for source in source_records:
        if not isinstance(source, dict):
            raise PublicSanitizationError("public source records must be objects")
        projected.append(_public_source(source))
    violations = scan_public_text(json.dumps(projected, ensure_ascii=False, sort_keys=True))
    if violations:
        raise PublicSanitizationError("public source records contain " + ", ".join(violations))
    return projected


def sanitize_public_price_series(series: Any) -> list[dict[str, Any]]:
    """Project chart history onto the same public derived-data allowlist.

    Historical price points are needed for the public time-series chart, but
    the private history containers and their bookkeeping fields are not.  Each
    retained point still carries its exact-SKU source and snapshot provenance.
    """
    if not isinstance(series, list):
        raise PublicSanitizationError("public price series must be an array")
    public: list[dict[str, Any]] = []
    for group in series:
        if not isinstance(group, dict):
            raise PublicSanitizationError("public price series entries must be objects")
        projected = {
            key: deepcopy(group[key])
            for key in ("hardware_id", "model_part_number")
            if key in group
        }
        points = group.get("points", [])
        if not isinstance(points, list):
            raise PublicSanitizationError("public price-series points must be an array")
        projected_points = []
        for point in points:
            if not isinstance(point, dict):
                raise PublicSanitizationError("public price-series points must be objects")
            projected_points.append(_public_price(point))
        projected["points"] = projected_points
        public.append(projected)
    violations = scan_public_text(json.dumps(public, ensure_ascii=False, sort_keys=True))
    if violations:
        raise PublicSanitizationError("public price series contains " + ", ".join(violations))
    return public


def sanitize_public_output(
    snapshot: dict[str, Any], markdown: str, html: str, *, allow_fixture: bool = False
) -> dict[str, Any]:
    """Return a safe public projection or raise before any file is written."""
    public = sanitize_public_snapshot(snapshot, allow_fixture=allow_fixture)
    for label, text in (("Markdown", markdown), ("HTML", html)):
        violations = scan_public_text(text)
        if violations:
            raise PublicSanitizationError(f"public {label} contains " + ", ".join(violations))
    return {"snapshot": public, "markdown": markdown, "html": html}
