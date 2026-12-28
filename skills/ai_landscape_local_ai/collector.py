"""Bounded public-source capture and deterministic normalization."""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .report import _prov
except ImportError:  # pragma: no cover
    from report import _prov


USER_AGENT = "ai-landscape-local-ai/1.0 (+monthly public-source snapshot)"
SUFFIXES = {"K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def _accessibility(status: int | None, error: str = "") -> str:
    if status in (401, 402):
        return "paywalled"
    if status in (403, 429):
        return "blocked"
    if status == 404:
        return "unverifiable"
    if status is not None and 200 <= status < 300:
        return "ok"
    return "error" if not error else "unverifiable"


def _read_bounded(response: Any, limit: int) -> tuple[bytes, bool]:
    body = response.read(limit + 1)
    return body[:limit], len(body) > limit


def fetch_sources(registry: dict[str, Any], raw_dir: Path, snapshot_id: str,
                  timeout_seconds: int | None = None, max_workers: int | None = None,
                  max_bytes: int | None = None,
                  runtime_budget_seconds: float | None = None) -> list[dict[str, Any]]:
    """Fetch enabled sources and return captures with private relative paths.

    The returned dictionaries contain a ``body``/``json`` field for the
    normalizer.  Those fields are never serialized into a snapshot.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    definitions = [s for s in registry.get("sources", []) if s.get("enabled")]
    policy = registry.get("collection_policy", {})
    # Explicit caller controls win; registry values are defaults for runner
    # invocations that do not supply an override.
    if timeout_seconds is None:
        timeout_seconds = int(policy.get("timeout_seconds", 12))
    else:
        timeout_seconds = int(timeout_seconds)
    if max_workers is None:
        max_workers = int(policy.get("max_workers", 4))
    else:
        max_workers = int(max_workers)
    if max_bytes is None:
        max_bytes = int(policy.get("max_bytes_per_capture", 2_000_000))
    else:
        max_bytes = int(max_bytes)
    if runtime_budget_seconds is None:
        runtime_budget_seconds = policy.get("runtime_budget_seconds")
    if timeout_seconds <= 0 or max_workers <= 0 or max_bytes <= 0:
        raise ValueError("collection timeout, worker count, and byte cap must be positive")
    if runtime_budget_seconds is not None and float(runtime_budget_seconds) <= 0:
        raise ValueError("collection runtime budget must be positive")
    results: dict[str, dict[str, Any]] = {}
    started = time.monotonic()

    def one(definition: dict[str, Any]) -> dict[str, Any]:
        sid = definition["source_id"]
        if not str(definition.get("url", "")).startswith("https://"):
            raise ValueError(f"source {sid} must use HTTPS; no request was made")
        observed = utc_now()
        record: dict[str, Any] = {
            "source_id": sid, "url": definition["url"], "kind": definition.get("kind", "web"),
            "observed_at": observed, "publication_date": None,
            "methodology": definition.get("methodology", ""),
            "accessibility": "error", "http_status": None,
        }
        request_timeout = float(timeout_seconds)
        if runtime_budget_seconds is not None:
            remaining = float(runtime_budget_seconds) - (time.monotonic() - started)
            if remaining <= 0:
                record["error"] = "collection runtime budget exhausted before request"
                return {"definition": definition, "record": record, "body": b"", "text": "", "json": None}
            request_timeout = max(0.1, min(request_timeout, remaining))
        request = urllib.request.Request(
            definition["url"],
            headers={"User-Agent": policy.get("user_agent", USER_AGENT), "Accept": "*/*"},
            method="GET",
        )
        body = b""
        truncated = False
        try:
            with urllib.request.urlopen(request, timeout=request_timeout) as response:
                status = getattr(response, "status", 200)
                body, truncated = _read_bounded(response, max_bytes)
                record["http_status"] = status
                record["accessibility"] = _accessibility(status)
                content_type = response.headers.get("Content-Type", "")
                record["content_type"] = content_type
        except urllib.error.HTTPError as exc:
            status = exc.code
            record["http_status"] = status
            record["accessibility"] = _accessibility(status)
            try:
                body, truncated = _read_bounded(exc, max_bytes)
            except Exception:
                body = b""
            record["error"] = f"HTTP {status}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            record["accessibility"] = "error"
            record["error"] = str(exc)
        if truncated:
            record["accessibility"] = "unverifiable"
            record["error"] = (record.get("error", "") + "; capture exceeded byte cap").strip("; ")
        extension = ".json" if "json" in record.get("content_type", "") else ".txt"
        if definition["url"].split("?")[0].endswith(".md"):
            extension = ".md"
        elif definition["url"].split("?")[0].endswith((".html", ".htm")) or "html" in record.get("content_type", ""):
            extension = ".html"
        capture_name = f"{_safe_name(sid)}{extension}"
        relative = Path("raw") / _safe_name(snapshot_id) / capture_name
        destination = raw_dir / _safe_name(snapshot_id) / capture_name
        if destination.parent.is_symlink():
            raise ValueError(f"capture parent symlink is blocked: {capture_name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_symlink():
            raise ValueError(f"capture destination symlink is blocked: {capture_name}")
        destination.write_bytes(body)
        record["capture_file"] = relative.as_posix()
        record["capture_sha256"] = hashlib.sha256(body).hexdigest()
        record["capture_bytes"] = len(body)
        text = body.decode("utf-8", errors="replace")
        parsed: Any = None
        if record["accessibility"] == "ok" and not truncated:
            looks_json = "json" in record.get("content_type", "") or definition["url"].split("?")[0].endswith(".json") or text.lstrip().startswith(("{", "["))
            if looks_json:
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    record["accessibility"] = "unverifiable"
                    record["error"] = f"JSON decode failed: {exc}"
        return {"definition": definition, "record": record, "body": body, "text": text, "json": parsed}

    # Keep result ordering deterministic even though requests run concurrently.
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:
        futures = {executor.submit(one, definition): definition["source_id"] for definition in definitions}
        for future in as_completed(futures):
            sid = futures[future]
            try:
                results[sid] = future.result()
            except Exception as exc:  # a capture failure must not stop other sources
                definition = next(d for d in definitions if d["source_id"] == sid)
                record = {
                    "source_id": sid, "url": definition["url"], "kind": definition.get("kind", "web"),
                    "observed_at": utc_now(), "publication_date": None,
                    "methodology": definition.get("methodology", ""),
                    "accessibility": "error", "http_status": None, "error": str(exc),
                    "capture_file": None, "capture_sha256": None, "capture_bytes": 0,
                }
                results[sid] = {"definition": definition, "record": record, "body": b"", "text": "", "json": None}
    return [results[s["source_id"]] for s in definitions]


def _model_map(watchlist: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["model_id"]: entry for entry in watchlist.get("entries", [])}


def _match_model(model_id: str, name: str, watchlist: dict[str, Any],
                 source_name: str | None = None) -> dict[str, Any] | None:
    entries = _model_map(watchlist)
    if model_id in entries:
        return entries[model_id]
    # Catalog aliases are exact, case-sensitive source identifiers. They map
    # canonical source IDs to the reviewed cross-catalog key without fuzzy
    # matching or silently changing the internal model ID.
    alias_matches = [
        entry for entry in entries.values()
        if (entry.get("catalog_aliases", {}).get(source_name) == model_id
            if source_name is not None
            else model_id in entry.get("catalog_aliases", {}).values())
    ]
    if len(alias_matches) == 1:
        return alias_matches[0]
    if len(alias_matches) > 1:
        return None
    # A non-empty source identifier is authoritative.  Never rescue an unknown
    # or wrong-case ID by matching its display name: that would attribute a
    # different catalog object to a reviewed model.
    if model_id:
        return None
    # Names are only an exact, case-insensitive fallback when a source supplies
    # no identifier (for example, an HTML table with a separately verified
    # source ID).  The reviewed watchlist must have one unambiguous name match.
    if not name:
        return None
    name_matches = [
        entry for entry in entries.values()
        if str(entry.get("name", "")).casefold() == name.casefold()
    ]
    return name_matches[0] if len(name_matches) == 1 else None


def _extract_initial_models(text: str) -> list[dict[str, Any]]:
    """Extract Artificial Analysis' explicit initialModels JSON array.

    Next.js flight payloads escape quotes inside script strings.  The scanner
    is deliberately limited to a balanced JSON array and never evaluates page
    JavaScript.  If the array is not valid JSON, no model score is inferred.
    """
    unescaped = text.replace('\\"', '"')
    needle = '"initialModels":'
    start_at = unescaped.find(needle)
    if start_at < 0:
        return []
    start = unescaped.find('[', start_at + len(needle))
    if start < 0:
        return []
    depth = 0
    in_string = False
    escaped = False
    end = None
    for index in range(start, len(unescaped)):
        char = unescaped[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == '[':
                depth += 1
            elif char == ']':
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
    if end is None:
        return []
    try:
        value = json.loads(unescaped[start:end])
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return None


def _iso_datetime(value: Any, fallback: str) -> str:
    """Normalize date-only source metadata to an explicit UTC date-time."""
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        return value + "T00:00:00Z"
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            pass
    return fallback


def _iso_from_epoch(value: Any, fallback: str) -> str:
    number = _number(value)
    if number is None:
        return fallback
    try:
        return datetime.fromtimestamp(float(number), timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return fallback


def normalize_openrouter_rankings(text: str, snapshot: dict[str, Any], capture: dict[str, Any],
                                  watchlist: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse the clean rankings.md format into exact-ID popularity observations."""
    observations: list[dict[str, Any]] = []
    pattern = re.compile(
        r"^\s*\d+\.\s+\[([^\]]+)\]\((https://openrouter\.ai/[^)]+)\)\s*[—-]\s*([0-9]+(?:\.[0-9]+)?)([KMGT]?)\s*tokens/week",
        re.I | re.M,
    )
    for match in pattern.finditer(text):
        name, url, amount, suffix = match.groups()
        model_id = urllib.parse.unquote(urllib.parse.urlsplit(url).path.lstrip("/")).rstrip("/")
        entry = _match_model(model_id, html_lib.unescape(name), watchlist, "openrouter")
        if not entry:
            continue
        value = float(amount) * SUFFIXES.get(suffix.upper(), 1)
        if value.is_integer():
            value = int(value)
        observed = capture["record"]["observed_at"]
        prov = _prov(snapshot, capture["record"]["source_id"], "openrouter_weekly_tokens", observed,
                     capture["record"]["methodology"], capture["record"].get("publication_date"))
        observations.append({
            "model_id": entry["model_id"], "source_model_id": model_id,
            "metric": "openrouter_weekly_tokens", "value": value,
            "unit": "tokens/week", "as_of": observed, "source_family": "openrouter", "provenance": prov,
        })
    return observations


def normalize_openrouter_rankings_html(text: str, snapshot: dict[str, Any], capture: dict[str, Any],
                                       watchlist: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback parser for explicit OpenRouter HTML usage tables.

    The clean Markdown endpoint remains preferred. HTML table rows are used
    only when a weekly JSON-LD item list supplies exact source IDs and the table
    explicitly labels tokens processed. Anchor fallback requires tokens/week in
    the surrounding text. No rank, catalog metadata, or rounded value is
    invented when those signals are absent.
    """
    observations: list[dict[str, Any]] = []
    record = capture["record"]

    def plain(value: str) -> str:
        return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", value))).strip()

    def add(entry: dict[str, Any], source_model_id: str, value: float | int) -> None:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        observed = record["observed_at"]
        prov = _prov(snapshot, record["source_id"], "openrouter_weekly_tokens", observed,
                     record["methodology"], record.get("publication_date"))
        observations.append({
            "model_id": entry["model_id"], "source_model_id": source_model_id,
            "metric": "openrouter_weekly_tokens", "value": value,
            "unit": "tokens/week", "as_of": observed, "source_family": "openrouter", "provenance": prov,
        })

    # JSON-LD supplies the source-specific model IDs for the weekly list. Do
    # not use IDs from a 24-hour or 30-day list for the weekly table.
    weekly_ids: dict[str, str] = {}
    for script in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', text, re.I | re.S):
        try:
            value = json.loads(html_lib.unescape(script).strip())
        except json.JSONDecodeError:
            continue
        for obj in _walk_json(value):
            if not isinstance(obj, dict) or "weekly" not in str(obj.get("name", "")).casefold():
                continue
            elements = obj.get("itemListElement")
            if not isinstance(elements, list):
                continue
            for element in elements:
                if not isinstance(element, dict):
                    continue
                name = element.get("name")
                item = element.get("item")
                if isinstance(item, dict):
                    item = item.get("@id") or item.get("url")
                if not isinstance(name, str) or not isinstance(item, str) or not item.startswith("https://openrouter.ai/"):
                    continue
                model_id = urllib.parse.unquote(urllib.parse.urlsplit(item).path.lstrip("/")).rstrip("/")
                weekly_ids[name.casefold()] = model_id

    table_amount = re.compile(r"([0-9]+(?:\.[0-9]+)?)([KMGT]?)\s*tokens?(?:\s*(?:/|per)\s*week)?", re.I)
    for table_match in re.finditer(r"<table\b[^>]*>.*?</table>", text, re.I | re.S):
        table = table_match.group(0)
        header = plain(table.split("<tbody", 1)[0])
        if "tokens processed" not in header.casefold():
            continue
        for row in re.findall(r"<tr\b[^>]*>.*?</tr>", table, re.I | re.S):
            cells = [plain(cell) for cell in re.findall(r"<(?:td|th)\b[^>]*>.*?</(?:td|th)>", row, re.I | re.S)]
            if len(cells) < 4 or not cells[0].isdigit():
                continue
            source_model_id = weekly_ids.get(cells[1].casefold())
            # The weekly JSON-LD ID and the reviewed identity must agree.  A
            # matching display name is not enough to rescue a wrong ID.
            entry = _match_model(source_model_id or "", "", watchlist, "openrouter") if source_model_id else None
            if not entry or not source_model_id:
                continue
            amounts = [table_amount.fullmatch(cell) for cell in cells[2:]]
            amounts = [amount for amount in amounts if amount]
            if len(amounts) != 1:
                continue
            amount = amounts[0]
            value = float(amount.group(1)) * SUFFIXES.get(amount.group(2).upper(), 1)
            add(entry, source_model_id, value)
    if observations:
        return observations

    anchor_pattern = re.compile(
        r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>"
        r"(?P<context>.*?)(?=<a\b|$)", re.I | re.S,
    )
    anchor_amount = re.compile(r"([0-9]+(?:\.[0-9]+)?)([KMGT]?)\s*tokens?\s*(?:/|per)\s*week", re.I)
    for match in anchor_pattern.finditer(text):
        href = html_lib.unescape(match.group("href"))
        if href.startswith("https://openrouter.ai/"):
            path = urllib.parse.urlsplit(href).path
        elif href.startswith("/"):
            path = urllib.parse.urlsplit(href).path
        else:
            continue
        model_id = urllib.parse.unquote(path.lstrip("/")).rstrip("/")
        name = plain(match.group("label"))
        entry = _match_model(model_id, name, watchlist, "openrouter")
        if not entry:
            continue
        amount = anchor_amount.search(plain(match.group("context")))
        if not amount:
            continue
        value = float(amount.group(1)) * SUFFIXES.get(amount.group(2).upper(), 1)
        add(entry, model_id, value)
    return observations


def _walk_json(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child)


def _normalize_artificial_analysis(capture: dict[str, Any], snapshot: dict[str, Any],
                                   watchlist: dict[str, Any], warnings: list[str]) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    record = capture["record"]
    if record.get("accessibility") != "ok":
        return observations
    # A small, explicit data-attribute format is supported for deterministic
    # fixtures and for pages that expose labelled metrics in markup.
    tag_pattern = re.compile(r"<([A-Za-z0-9]+)\b([^>]*\bdata-model-id\s*=\s*[\"'][^\"']+[\"'][^>]*)>", re.I | re.S)
    attr_pattern = re.compile(r"([A-Za-z0-9_.-]+)\s*=\s*[\"']([^\"']*)[\"']")
    for tag in tag_pattern.finditer(capture.get("text", "")):
        attrs = {key: html_lib.unescape(value) for key, value in attr_pattern.findall(tag.group(2))}
        entry = _match_model(attrs.get("data-model-id", ""), "", watchlist, "artificial_analysis")
        if not entry or "data-value" not in attrs:
            continue
        value = _number(attrs.get("data-value"))
        version = attrs.get("data-evaluation-version")
        as_of = _iso_datetime(attrs.get("data-as-of") or record["observed_at"], record["observed_at"])
        if value is None or not version:
            warnings.append(f"Artificial Analysis metric for {entry['model_id']} lacks a numeric value or evaluation version")
            continue
        metric = attrs.get("data-metric", "artificial_analysis_intelligence_index")
        methodology = attrs.get("data-methodology") or record["methodology"]
        prov = _prov(snapshot, record["source_id"], metric, as_of, methodology, record.get("publication_date"))
        observations.append({
            "model_id": entry["model_id"], "source_model_id": attrs.get("data-model-id", ""),
            "metric": metric, "value": value,
            "evaluation_version": version, "as_of": as_of, "provenance": prov,
        })
    # Also accept explicitly labelled objects embedded in JSON/Next data.  A
    # numeric score without both version and as-of date is deliberately skipped.
    parsed = capture.get("json")
    if parsed is None and capture.get("text", "").lstrip().startswith("<"):
        for script in re.findall(r'<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>', capture["text"], re.I | re.S):
            try:
                parsed = json.loads(html_lib.unescape(script))
                break
            except json.JSONDecodeError:
                continue
    if parsed is not None:
        for obj in _walk_json(parsed):
            mid = obj.get("model_id") or obj.get("model") or obj.get("id")
            if not isinstance(mid, str):
                continue
            entry = _match_model(mid, "", watchlist, "artificial_analysis")
            if not entry:
                continue
            version = obj.get("evaluation_version") or obj.get("eval_version")
            raw_as_of = obj.get("as_of") or obj.get("evaluation_as_of")
            as_of = _iso_datetime(raw_as_of, "") if raw_as_of else ""
            metric = obj.get("metric") or obj.get("evaluation_metric")
            value = obj.get("value")
            if metric is None:
                metric = next((k for k in obj if "intelligence" in k.lower() or "agentic" in k.lower()), None)
                value = obj.get(metric) if metric else None
            if not metric or not version or not as_of or _number(value) is None:
                if metric and _number(value) is not None:
                    warnings.append(f"Artificial Analysis score for {mid} lacks evaluation version/as-of metadata")
                continue
            metric = str(metric)
            prov = _prov(snapshot, record["source_id"], metric, str(as_of), record["methodology"], record.get("publication_date"))
            observations.append({"model_id": entry["model_id"], "source_model_id": mid, "metric": metric, "value": _number(value),
                                 "evaluation_version": str(version), "as_of": str(as_of), "provenance": prov})
    # Artificial Analysis' public Next.js page exposes an explicit
    # initialModels array.  Use only its intelligenceIndex field and an
    # explicitly stated Intelligence Index version.  The model releaseDate is
    # not an evaluation date; the capture timestamp is the evaluation as-of.
    initial_models = _extract_initial_models(capture.get("text", ""))
    if initial_models:
        unescaped = capture.get("text", "").replace('\\"', '"')
        version_match = re.search(r"Intelligence Index v([0-9]+(?:\.[0-9]+)+)", unescaped)
        if not version_match:
            warnings.append(f"{record['source_id']}: initialModels has no explicit Intelligence Index version; scores remain unknown")
        else:
            version = "v" + version_match.group(1)
            for item in initial_models:
                if not isinstance(item, dict):
                    continue
                slug = item.get("slug")
                entry = _match_model(slug, "", watchlist, "artificial_analysis") if isinstance(slug, str) else None
                if not entry or entry.get("catalog_aliases", {}).get("artificial_analysis") != slug:
                    continue
                value = _number(item.get("intelligenceIndex"))
                if value is None:
                    continue
                metric = "artificial_analysis_intelligence_index"
                as_of = record["observed_at"]
                methodology = record["methodology"] + " initialModels.intelligenceIndex; evaluation as-of is the capture timestamp, not the model releaseDate."
                prov = _prov(snapshot, record["source_id"], metric, as_of, methodology, record.get("publication_date"))
                observations.append({
                    "model_id": entry["model_id"], "source_model_id": slug, "metric": metric,
                    "value": value, "evaluation_version": version, "as_of": as_of, "provenance": prov,
                })
    if not observations:
        warnings.append(f"{record['source_id']}: no versioned evaluation metrics could be decoded; scores remain unknown")
    return observations


def _normalize_hugging_face(capture: dict[str, Any], snapshot: dict[str, Any],
                            watchlist: dict[str, Any]) -> list[dict[str, Any]]:
    if capture["record"].get("accessibility") != "ok":
        return []
    payload = capture.get("json")
    if payload is None:
        return []
    items = payload if isinstance(payload, list) else [payload]
    observations: list[dict[str, Any]] = []
    record = capture["record"]
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = item.get("id") or item.get("modelId")
        entry = _match_model(mid, "", watchlist, "hugging_face") if isinstance(mid, str) else None
        if not entry:
            continue
        downloads = _number(item.get("downloads"))
        observed = record["observed_at"]
        if downloads is not None:
            # Different registered endpoints can legitimately observe the same
            # counter at the same timestamp. Keep those source-specific rows
            # separate; never average, overwrite, or silently deduplicate them.
            metric = "huggingface_downloads"
            prov = _prov(snapshot, record["source_id"], metric, observed, record["methodology"], record.get("publication_date"))
            observations.append({"model_id": entry["model_id"], "source_model_id": mid, "metric": metric, "value": downloads,
                                 "unit": "downloads (catalog counter)", "as_of": observed,
                                 "source_family": "hugging_face", "provenance": prov})
    return observations


def _text_model_requirements(text: str) -> tuple[dict[str, float | int | None], list[str]]:
    """Extract only explicit model-card requirement statements.

    Hardware capacity statements such as "has 32 GB VRAM" do not match: a
    require/minimum/recommended/needed/inference context is mandatory.  If a
    dimension has conflicting statements, it remains unknown instead of choosing
    one silently.
    """
    values: dict[str, set[float]] = {"vram_requirement_gb": set(), "system_memory_gb": set()}
    patterns = {
        "vram_requirement_gb": [
            r"(?:require(?:s|d)?|minimum|recommended|needed|inference)[^.;\n]{0,100}?(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)\s*(?:VRAM|GPU memory)",
            r"(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)\s*(?:VRAM|GPU memory)[^.;\n]{0,60}?(?:require(?:s|d)?|minimum|recommended|needed)",
            r"(?:VRAM|GPU memory)\s*(?:requirement|required)\s*[:=]\s*(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)",
        ],
        "system_memory_gb": [
            r"(?:require(?:s|d)?|minimum|recommended|needed|inference)[^.;\n]{0,100}?(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)\s*(?:system (?:memory|RAM)|CPU RAM)",
            r"(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)\s*(?:system (?:memory|RAM)|CPU RAM)[^.;\n]{0,60}?(?:require(?:s|d)?|minimum|recommended|needed)",
            r"(?:system (?:memory|RAM)|CPU RAM)\s*(?:requirement|required)\s*[:=]\s*(?P<value>\d+(?:\.\d+)?)\s*(?:GB|GiB)",
        ],
    }
    for field, field_patterns in patterns.items():
        for pattern in field_patterns:
            for match in re.finditer(pattern, text, re.I):
                value = float(match.group("value"))
                values[field].add(int(value) if value.is_integer() else value)
    result: dict[str, float | int | None] = {}
    conflicts: list[str] = []
    for field, found in values.items():
        if len(found) == 1:
            result[field] = next(iter(found))
        elif len(found) > 1:
            result[field] = None
            conflicts.append(f"conflicting {field} statements remain unknown")
    return result, conflicts


def _normalize_model_requirements(capture: dict[str, Any], snapshot: dict[str, Any],
                                  watchlist: dict[str, Any], hardware_items: list[dict[str, Any]],
                                  warnings: list[str]) -> list[dict[str, Any]]:
    """Turn explicit model-card requirements into non-inferential hardware rows.

    A captured model requirement is not proof that a particular GPU or desktop
    is compatible.  Resolved rows therefore retain the requirement and mark
    deployment unknown unless the source explicitly states it.  Unresolved
    hardware receives null requirements and is excluded from calculations.
    """
    record = capture["record"]
    if record.get("accessibility") != "ok":
        return []
    payload = capture.get("json")
    definition = capture.get("definition", {})
    if payload is None and capture.get("text"):
        # A model card may be an HTML/text page rather than a JSON API
        # response.  Keep the explicitly registered model identity and parse
        # only requirement/inference statements from that page.
        items = [{"id": definition.get("watchlist_model_id"), "text_capture": True}]
    else:
        items = payload if isinstance(payload, list) else [payload]
    observations: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        explicit_source_mid = item.get("id") or item.get("modelId")
        # HTML/text captures carry the registered identity because the page has
        # no JSON id.  A JSON payload with an explicit id must match exactly;
        # never fall back to the registry definition for a mismatched payload.
        source_mid = explicit_source_mid or definition.get("watchlist_model_id")
        entry = _match_model(source_mid, "", watchlist, "hugging_face") if isinstance(source_mid, str) else None
        registered_mid = definition.get("watchlist_model_id")
        if not entry or (registered_mid and entry.get("model_id") != registered_mid):
            continue
        requirements = item.get("requirements")
        if not isinstance(requirements, dict) and isinstance(item.get("cardData"), dict):
            requirements = item["cardData"].get("requirements")
        parsed: dict[str, float | int | None] = {}
        conflicts: list[str] = []
        if isinstance(requirements, dict):
            vram = _number(requirements.get("vram_gb"))
            memory = _number(requirements.get("system_memory_gb", requirements.get("memory_gb")))
            parsed = {"vram_requirement_gb": vram, "system_memory_gb": memory}
            deployment = requirements.get("deployment")
            if deployment not in {"local", "cloud", "either", "unknown"}:
                deployment = "unknown"
            precision = requirements.get("precision")
            precision = str(precision) if isinstance(precision, str) and precision else None
        else:
            item_text = item.get("text") if isinstance(item.get("text"), str) else capture.get("text", "")
            parsed, conflicts = _text_model_requirements(item_text)
            deployment = "unknown"
            precision = None
            if item_text and not parsed.get("vram_requirement_gb") and not parsed.get("system_memory_gb"):
                conflicts.append("no explicit numeric model requirement decoded")
        if conflicts:
            warnings.extend(f"{record['source_id']}: {message}" for message in conflicts)
        if parsed.get("vram_requirement_gb") is None and parsed.get("system_memory_gb") is None:
            continue
        observed = record["observed_at"]
        metric = "model_card_local_inference_requirements"
        methodology = (record.get("methodology") or "captured public model card") + " Explicit requirements only; hardware capacity and precision do not prove compatibility."
        prov = _prov(snapshot, record["source_id"], metric, observed, methodology, record.get("publication_date"))
        for hardware in hardware_items:
            resolved = hardware.get("identity_status") == "resolved" and not hardware.get("excluded_from_calculations")
            memory = parsed.get("system_memory_gb") if resolved else None
            vram = parsed.get("vram_requirement_gb") if resolved else None
            guidance_parts = [
                f"Captured model requirement: system memory={memory if memory is not None else 'unknown'} GB; VRAM={vram if vram is not None else 'unknown'} GB",
                f"precision={precision or 'unknown'}",
            ]
            if not resolved:
                guidance_parts.append("requested hardware identity is unresolved; compatibility is unknown and excluded from calculations")
            else:
                guidance_parts.append("hardware capacity is not proof of compatibility; local/cloud deployment remains unknown unless explicitly stated by the source")
                if "unified" in str(hardware.get("memory_kind", "")).casefold():
                    guidance_parts.append("unified system memory is not discrete VRAM")
            observations.append({
                "model_id": entry["model_id"], "source_model_id": source_mid,
                "hardware_id": hardware["hardware_id"],
                "deployment": deployment if resolved else "unknown",
                "confidence": "captured" if resolved else "unverifiable",
                "memory_requirement_gb": memory, "vram_requirement_gb": vram,
                "guidance": "; ".join(guidance_parts), "provenance": prov,
            })
    return observations


def _normalize_github(capture: dict[str, Any], snapshot: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if capture["record"].get("accessibility") != "ok" or not isinstance(capture.get("json"), list):
        return [], []
    definition = capture["definition"]
    mid = definition.get("watchlist_model_id")
    if mid not in {model.get("model_id") for model in snapshot.get("models", [])}:
        return [], []
    announcements: list[dict[str, Any]] = []
    signals: list[dict[str, Any]] = []
    record = capture["record"]
    for release in capture["json"]:
        if not isinstance(release, dict) or not release.get("html_url"):
            continue
        published = release.get("published_at") or release.get("created_at")
        announcements.append({"model_id": mid, "title": release.get("name") or release.get("tag_name") or "GitHub release",
                              "url": release["html_url"], "published_at": published, "source_id": record["source_id"]})
        # A release is an announcement, not a usage/popularity score.  Keep a
        # separate activity signal with its own source and date.
        observed = _iso_datetime(published or record["observed_at"], record["observed_at"])
        metric = "github_release_activity"
        prov = _prov(snapshot, record["source_id"], metric, observed, record["methodology"], published)
        signals.append({"source_family": "github", "model_id": mid, "metric": metric, "value": 1,
                        "unit": "release", "as_of": observed, "provenance": prov})
    return announcements, signals


def _normalize_reddit(capture: dict[str, Any], snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    if capture["record"].get("accessibility") != "ok" or not isinstance(capture.get("json"), dict):
        return []
    children = capture["json"].get("data", {}).get("children", [])
    definition = capture["definition"]
    mapping = definition.get("workflow_map") or {}
    record = capture["record"]
    signals: list[dict[str, Any]] = []
    for child in children:
        post = child.get("data", {}) if isinstance(child, dict) else {}
        title = str(post.get("title", ""))
        # Only a single explicitly configured model mapping is attributable.
        # Ambiguous multi-model or unmapped posts remain out of model metrics.
        matches = {mid for keyword, mid in mapping.items() if keyword.casefold() in title.casefold()}
        if len(matches) != 1:
            continue
        mapped = next(iter(matches))
        observed = _iso_from_epoch(post.get("created_utc"), record["observed_at"])
        for metric, value in (("reddit_post_score", _number(post.get("score"))), ("reddit_post_comments", _number(post.get("num_comments")))):
            if value is None:
                continue
            prov = _prov(snapshot, record["source_id"], metric, observed, record["methodology"], record.get("publication_date"))
            signals.append({"source_family": "reddit", "model_id": mapped, "metric": metric, "value": value,
                            "as_of": observed, "provenance": prov})
    return signals


def _json_ld_products(text: str) -> list[dict[str, Any]]:
    products: list[dict[str, Any]] = []
    for script in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', text, re.I | re.S):
        try:
            value = json.loads(html_lib.unescape(script).strip())
        except json.JSONDecodeError:
            continue
        for obj in _walk_json(value):
            if isinstance(obj, dict) and obj.get("@type") == "Product":
                products.append(obj)
    return products


def _product_identity(value: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", html_lib.unescape(value).casefold())
    if tokens and tokens[0] == "nvidia":
        tokens = tokens[1:]
    return " ".join(tokens)


def _hardware_text_identity_matches(hardware: dict[str, Any], text: str) -> bool:
    """Conservative fallback for pages without usable JSON-LD products.

    A page must still identify the requested model. In particular, an RTX
    page for another generation is never evidence for the requested SKU.
    """
    expected = str(hardware.get("model_part_number", ""))
    if not expected:
        return False
    if "dgx spark" in expected.casefold():
        folded = text.casefold()
        return "dgx spark" in folded and ("gb10" in folded or "grace blackwell" in folded)
    expected_gpu = re.search(r"\bRTX\s*(\d+)\b", expected, re.I)
    if expected_gpu:
        actual_gpu = re.search(r"\bRTX\s*(\d+)\b", text, re.I)
        return bool(actual_gpu and actual_gpu.group(1) == expected_gpu.group(1))
    return _product_identity(expected) in _product_identity(text)


def _normalize_hardware(capture: dict[str, Any], snapshot: dict[str, Any],
                        hardware: dict[str, Any], warnings: list[str]) -> None:
    record = capture["record"]
    if record.get("accessibility") != "ok" or hardware.get("identity_status") != "resolved":
        return
    # Offers are accepted only when the product name identifies the same exact
    # hardware family.  No retailer or guessed SKU is substituted.
    products = _json_ld_products(capture.get("text", ""))
    matched_product = False
    for product in products:
        name = str(product.get("name", ""))
        expected = str(hardware.get("model_part_number", ""))
        if not expected or _product_identity(name) != _product_identity(expected):
            # Exact normalized product identity only: a retailer's shorter or
            # different generation/name must not be substituted for the SKU.
            continue
        matched_product = True
        offer = product.get("offers")
        if isinstance(offer, list):
            offer = offer[0] if offer else None
        if not isinstance(offer, dict):
            continue
        price = _number(offer.get("price"))
        currency = offer.get("priceCurrency")
        if price is None or currency != "USD":
            continue
        observed = record["observed_at"]
        observation = {
            "observed_at": observed, "price_usd": price, "currency": "USD",
            "source_id": record["source_id"], "source_url": record["url"],
            "publication_date": record.get("publication_date"), "metric": "manufacturer_list_price_usd",
            "methodology": record["methodology"] + " Captured from schema.org Offer metadata.",
            "snapshot_id": snapshot["snapshot_id"], "status": "captured",
        }
        if not any(o.get("observed_at") == observed and o.get("price_usd") == price
                   and o.get("source_id") == record["source_id"] and o.get("source_url") == record["url"]
                   for o in hardware.get("price_observations", [])):
            hardware.setdefault("price_observations", []).append(observation)
        hardware["price_status"] = "captured"
    if products and not matched_product:
        # A page containing schema.org products for another SKU is not evidence
        # for this exact hardware row, including its memory labels.  This is a
        # fail-closed identity check rather than a nearest-product match.
        warnings.append(f"{record['source_id']}: exact hardware product identity did not match; capture ignored")
        return
    # Memory labels are captured only when they are unambiguous.  In particular,
    # unified memory is never copied into the discrete VRAM field.
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", capture.get("text", "")))
    text = re.sub(r"\s+", " ", text)
    if not products and not _hardware_text_identity_matches(hardware, text):
        warnings.append(f"{record['source_id']}: capture does not identify the requested exact hardware SKU; memory labels ignored")
        return
    spec_update: dict[str, int] = {}
    if hardware.get("memory_kind") and "unified" in hardware["memory_kind"].casefold():
        match = re.search(r"(\d+)\s*GB\s+LPDDR5x\s+unified system memory", text, re.I)
        if match:
            spec_update["memory_gb"] = int(match.group(1))
    else:
        match = re.search(r"GPU Memory\s*(\d+)\s*GB\s+GDDR[6789]", text, re.I)
        if not match:
            match = re.search(r"(\d+)\s*GB\s+GDDR[6789]\s+memory", text, re.I)
        if match:
            spec_update["vram_gb"] = int(match.group(1))
    if spec_update:
        existing_numeric = [field for field in ("memory_gb", "vram_gb") if hardware.get(field) is not None]
        if any(field not in spec_update for field in existing_numeric):
            # One item-level provenance record cannot describe a mixture of
            # old and new capacity observations.  Keep the seed row intact and
            # flag the capture instead of assigning it a misleading date/source.
            warnings.append(f"{record['source_id']}: mixed seed/current capacity observations left unchanged")
        else:
            for field, value in spec_update.items():
                hardware[field] = value
            hardware["snapshot_id"] = snapshot["snapshot_id"]
            hardware["source_id"] = record["source_id"]
            hardware["source_url"] = record["url"]
            hardware["observed_at"] = record["observed_at"]
            hardware["methodology"] = record["methodology"]
    if not _json_ld_products(capture.get("text", "")):
        warnings.append(f"{record['source_id']}: no schema.org offer price decoded; price remains unknown")


def _seed_source(source_id: str, url: str, observed_at: str, methodology: str,
                 snapshot_id: str | None = None) -> dict[str, Any]:
    record = {
        "source_id": source_id, "url": url, "kind": "seed_baseline", "observed_at": observed_at,
        "publication_date": None, "methodology": methodology, "accessibility": "ok",
        "http_status": None, "capture_file": None, "capture_sha256": None, "capture_bytes": 0,
    }
    if snapshot_id:
        record["snapshot_id"] = snapshot_id
    return record


def normalize_snapshot(registry: dict[str, Any], watchlist: dict[str, Any], baseline: dict[str, Any],
                       captures: list[dict[str, Any]], snapshot_id: str, generated_at: str,
                       period: dict[str, str]) -> dict[str, Any]:
    """Merge captures and the reviewed seed into one validated snapshot shape."""
    snapshot: dict[str, Any] = {
        "schema_version": "1.0", "snapshot_id": snapshot_id, "generated_at": generated_at,
        "watchlist_version": watchlist.get("watchlist_version", "unknown"),
        "baseline_snapshot_id": baseline.get("baseline_id"),
        "reporting_period": period, "sources": [], "models": [], "hardware": [],
        "usage_signals": [], "announcements": [],
        "quality": {"qa_passed": False, "checks": [], "errors": [], "warnings": []},
        "collection": {"source_policy": registry.get("collection_policy", {}), "warnings": []},
    }
    capture_by_id = {c["record"]["source_id"]: c for c in captures}
    snapshot["sources"] = [c["record"] for c in captures]
    current_month = period.get("current_month", "")
    for entry in watchlist.get("entries", []):
        # New-entrant status is relative to the snapshot month, not a permanent
        # label. A current first-observation date or a current-month explicit
        # review qualifies; older review flags expire on the next monthly run.
        first_observed = entry.get("first_observed_at")
        reviewed_at = entry.get("reviewed_at")
        date_new = isinstance(first_observed, str) and bool(current_month) and first_observed.startswith(current_month + "-")
        review_new = bool(entry.get("new_entrant")) and (
            not reviewed_at or (isinstance(reviewed_at, str) and reviewed_at.startswith(current_month + "-"))
        )
        snapshot["models"].append({
            "model_id": entry["model_id"], "name": entry["name"], "family": entry["family"],
            "lab": entry.get("lab"), "license": entry.get("license", "unknown"),
            "license_url": entry.get("license_url"), "official_url": entry["official_url"],
            "new_entrant": date_new or review_new, "first_observed_at": first_observed,
            "catalog_aliases": entry.get("catalog_aliases", {}),
            "popularity": [], "evaluations": [], "compatibility": [],
            "observation_status": "no_verified_observation",
        })
    models = {m["model_id"]: m for m in snapshot["models"]}
    hardware = [dict(h) for h in baseline.get("hardware", [])]
    hardware_by_id = {h["hardware_id"]: h for h in hardware}
    warnings: list[str] = []

    def ensure_source(source: dict[str, Any]) -> None:
        if source["source_id"] not in {s["source_id"] for s in snapshot["sources"]}:
            snapshot["sources"].append(source)

    # Seed observations retain their original snapshot ID and get a distinct
    # seed source ID.  A live capture can therefore add a new observation
    # without relabelling the historical seed value as a current observation.
    for item in hardware:
        # Item-level memory/VRAM values are seed observations until a live
        # capture explicitly refreshes them.  Keep their original snapshot and
        # source provenance rather than relabelling them as current observations.
        item["snapshot_id"] = baseline.get("baseline_id") or item.get("snapshot_id") or snapshot_id
        original_source_id = item.get("source_id")
        preserved: list[dict[str, Any]] = []
        for original in item.get("price_observations", []):
            observation = dict(original)
            observation["snapshot_id"] = observation.get("snapshot_id") or baseline.get("baseline_id") or snapshot_id
            seed_observation_source = "seed-" + str(observation.get("source_id") or original_source_id or "hardware")
            observation["source_id"] = seed_observation_source
            ensure_source(_seed_source(
                seed_observation_source, observation.get("source_url") or item.get("source_url"),
                observation.get("observed_at") or item.get("observed_at"),
                observation.get("methodology") or item.get("methodology"),
                baseline.get("baseline_id") or snapshot_id,
            ))
            preserved.append(observation)
        item["price_observations"] = preserved
        if not original_source_id or not item.get("source_url"):
            continue
        seed_item_source = "seed-" + original_source_id
        item["source_id"] = seed_item_source
        ensure_source(_seed_source(
            seed_item_source, item["source_url"], item["observed_at"], item["methodology"],
            baseline.get("baseline_id") or snapshot_id,
        ))
    # Normalize each capture exactly once.
    for capture in captures:
        record = capture["record"]
        kind = capture["definition"].get("kind", "")
        if record.get("accessibility") != "ok":
            warnings.append(f"{record['source_id']}: {record.get('accessibility')} — numeric claims from this capture are unknown")
            continue
        if kind in {"openrouter_rankings", "openrouter_rankings_html"}:
            parser = normalize_openrouter_rankings if kind == "openrouter_rankings" else normalize_openrouter_rankings_html
            for observation in parser(capture.get("text", ""), snapshot, capture, watchlist):
                models[observation.pop("model_id")].setdefault("popularity", []).append(observation)
        elif kind == "openrouter_models":
            payload = capture.get("json")
            for item in payload.get("data", []) if isinstance(payload, dict) else []:
                if not isinstance(item, dict):
                    continue
                entry = _match_model(item.get("id", ""), "", watchlist, "openrouter")
                if entry and entry["model_id"] in models:
                    model = models[entry["model_id"]]
                    # Catalog creation epochs are not release dates and are
                    # intentionally not copied into the snapshot. Keep only
                    # textual catalog metadata; all report claims use the
                    # versioned watchlist and explicit observation provenance.
                    model["catalog_name"] = item.get("name") if isinstance(item.get("name"), str) else None
                    model["catalog_architecture"] = item.get("architecture", {}).get("modality") if isinstance(item.get("architecture"), dict) else None
        elif kind == "artificial_analysis":
            for observation in _normalize_artificial_analysis(capture, snapshot, watchlist, warnings):
                models[observation.pop("model_id")].setdefault("evaluations", []).append(observation)
        elif kind in {"hugging_face", "hugging_face_model"}:
            for observation in _normalize_hugging_face(capture, snapshot, watchlist):
                models[observation.pop("model_id")].setdefault("popularity", []).append(observation)
            if kind == "hugging_face_model":
                for observation in _normalize_model_requirements(capture, snapshot, watchlist, hardware, warnings):
                    model_id = observation.pop("model_id")
                    if model_id in models:
                        models[model_id].setdefault("compatibility", []).append(observation)
        elif kind == "github_releases":
            announcements, signals = _normalize_github(capture, snapshot)
            snapshot["announcements"].extend(announcements)
            snapshot["usage_signals"].extend(signals)
        elif kind == "reddit":
            snapshot["usage_signals"].extend(_normalize_reddit(capture, snapshot))
        elif kind == "hardware":
            hid = capture["definition"].get("hardware_id")
            if hid in hardware_by_id:
                _normalize_hardware(capture, snapshot, hardware_by_id[hid], warnings)
        elif kind == "official_release":
            # Titles/dates are parsed only when explicitly present; no release
            # announcement is invented from an inaccessible or generic page.
            title_match = re.search(r"<title[^>]*>(.*?)</title>", capture.get("text", ""), re.I | re.S)
            date_match = re.search(r"<time[^>]+datetime=[\"']([^\"']+)[\"']", capture.get("text", ""), re.I)
            if title_match and date_match:
                mid = capture["definition"].get("watchlist_model_id")
                if mid not in {model.get("model_id") for model in snapshot.get("models", [])}:
                    warnings.append(f"{record['source_id']}: release skipped because its model mapping is not reviewed")
                    continue
                snapshot["announcements"].append({
                    "model_id": mid, "title": html_lib.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip(),
                    "url": record["url"], "published_at": date_match.group(1), "source_id": record["source_id"],
                })
    # Add explicit unknown compatibility entries; never infer them from VRAM.
    for model in snapshot["models"]:
        if not model.get("popularity") or not model.get("evaluations"):
            model["observation_status"] = "partial_observation" if model.get("popularity") or model.get("evaluations") else "no_verified_observation"
        for item in hardware:
            if item.get("identity_status") != "resolved" or item.get("excluded_from_calculations"):
                continue
            # A compatibility row is useful only when a model-card requirement
            # was actually captured by a caller/normalizer.  Seed data does not
            # invent one, so leave the array empty and let the report say unknown.
        model.setdefault("compatibility", [])
    # Deduplicate only exact duplicates. Distinct posts, sources, or conflicting
    # values remain separate rather than silently choosing one observation.
    snapshot["announcements"] = list({(a.get("model_id"), a.get("url")): a for a in snapshot["announcements"]}.values())
    snapshot["usage_signals"] = list({(
        s.get("source_family"), s.get("model_id"), s.get("metric"), s.get("as_of"),
        s.get("provenance", {}).get("source_id"), s.get("provenance", {}).get("source_url"), s.get("value"),
    ): s for s in snapshot["usage_signals"]}.values())
    for model in snapshot["models"]:
        for dimension in ("popularity", "evaluations", "compatibility"):
            unique: dict[str, dict[str, Any]] = {}
            for observation in model.get(dimension, []):
                identity = json.dumps(observation, sort_keys=True, ensure_ascii=False, default=str)
                unique[identity] = observation
            model[dimension] = list(unique.values())
    # OpenRouter's clean Markdown rankings are authoritative when available.
    # The HTML page is a fallback, not a second rounded version of the same
    # weekly metric; retain HTML only for models absent from the preferred
    # capture rather than blending two values for one model/metric.
    preferred_openrouter = {
        source.get("source_id") for source in snapshot["sources"]
        if source.get("kind") == "openrouter_rankings" and source.get("accessibility") == "ok"
    }
    if preferred_openrouter:
        for model in snapshot["models"]:
            preferred_keys = {
                (item.get("metric"), item.get("unit")) for item in model.get("popularity", [])
                if item.get("source_family") == "openrouter"
                and item.get("provenance", {}).get("source_id") in preferred_openrouter
            }
            model["popularity"] = [
                item for item in model.get("popularity", [])
                if not (
                    item.get("source_family") == "openrouter"
                    and (item.get("metric"), item.get("unit")) in preferred_keys
                    and item.get("provenance", {}).get("source_id") not in preferred_openrouter
                )
            ]
    snapshot["collection"]["warnings"] = warnings
    snapshot["quality"]["warnings"] = warnings
    snapshot["hardware"] = hardware
    return snapshot


def load_json(path: str | Path) -> Any:
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)
