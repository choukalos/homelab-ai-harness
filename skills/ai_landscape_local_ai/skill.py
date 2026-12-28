#!/usr/bin/env python3
"""Monthly AI landscape and local-AI brief skill.

The skill is deliberately deterministic: public HTTP captures are normalized
into a versioned snapshot, validated, and rendered without an LLM factual
synthesis step.  Runtime evidence stays outside git; only the sanitized HTML
brief can be published after automated QA.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    from .collector import fetch_sources, load_json, normalize_snapshot, utc_now
    from .report import build_report, quality_checks, render_html, render_markdown, reporting_period
    from .sanitize import (
        PublicSanitizationError, sanitize_public_price_series, sanitize_public_snapshot,
        sanitize_public_source_records, sanitize_public_output, scan_public_text,
    )
    from .validation import require_valid_snapshot, validate_inputs, validate_snapshot
except ImportError:  # skill-runner loads this file as a top-level module
    from collector import fetch_sources, load_json, normalize_snapshot, utc_now
    from report import build_report, quality_checks, render_html, render_markdown, reporting_period
    from sanitize import (
        PublicSanitizationError, sanitize_public_price_series, sanitize_public_snapshot,
        sanitize_public_source_records, sanitize_public_output, scan_public_text,
    )
    from validation import require_valid_snapshot, validate_inputs, validate_snapshot


SKILL_DIR = Path(__file__).resolve().parent
DEFAULT_ARTIFACT_DIR = Path(os.environ.get(
    "AI_LANDSCAPE_ARTIFACT_DIR", "/home/chuck/data/media/ai_landscape_local_ai"
))
DEFAULT_PUBLIC_ROOT = Path(os.environ.get(
    "AI_LANDSCAPE_PUBLIC_ROOT", "/home/chuck/data/media/public"
))
PUBLIC_BASE = os.environ.get("AI_LANDSCAPE_PUBLIC_BASE", "https://choukalos.com/files")
PUBLIC_SUBDIR = Path("briefs") / "ai-landscape-local-ai"
DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_COOLDOWN_HOURS = 24
DEFAULT_MAX_RUNTIME = 600


class _CLIJob:
    def add_log(self, message: str) -> None:
        print(f"[log] {message}")


def _log(job: Any, message: str) -> None:
    if job is not None and hasattr(job, "add_log"):
        job.add_log(message)


def _parse_now(value: Any) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"now must be an ISO date-time: {value}") from exc


def _period_for(params: dict[str, Any], now: datetime) -> dict[str, str]:
    if isinstance(params.get("period"), dict):
        return {key: str(params["period"][key]) for key in ("previous_month", "current_month", "start", "end")}
    if params.get("report_month"):
        previous = str(params["report_month"])
        if not re.match(r"^\d{4}-\d{2}$", previous):
            raise ValueError("report_month must be YYYY-MM")
        year, month = map(int, previous.split("-"))
        if not 1 <= month <= 12:
            raise ValueError("report_month must be a valid YYYY-MM calendar month")
        if month == 12:
            current = f"{year + 1:04d}-01"
            end = f"{year + 1:04d}-01-01"
        else:
            current = f"{year:04d}-{month + 1:02d}"
            end = f"{year:04d}-{month + 1:02d}-01"
        return {"previous_month": previous, "current_month": current, "start": previous + "-01", "end": end}
    return reporting_period(now)


def _snapshot_id(now: datetime) -> str:
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"ai-landscape-{stamp}"


def _artifact_stamp(value: str) -> str:
    match = re.search(r"(\d{8}T\d{6}Z)", value)
    if match:
        return match.group(1)
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", value)
    if match:
        year, month, day, hour, minute, second = match.groups()
        return f"{year}{month}{day}T{hour}{minute}{second}Z"
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _load_fixture(name: str) -> dict[str, Any]:
    if name in {"current", "previous"}:
        name = f"snapshot_{name}.json"
    # Fixture names are a fixed test-input contract, not filesystem paths.
    # Reject traversal before joining so an API caller cannot read an arbitrary
    # JSON file through --fixture/params.fixture.
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", str(name)) or name in {".", ".."}:
        raise ValueError("fixture name must be a plain fixture filename")
    path = SKILL_DIR / "fixtures" / name
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(f"fixture not found: {path}")
    return load_json(path)


def _load_snapshot_path(value: Any, artifact_dir: Path) -> dict[str, Any]:
    """Load a snapshot only from the fixture directory or the private artifact root."""
    if not isinstance(value, (str, Path)) or not str(value):
        raise ValueError("snapshot path must be a non-empty string")
    text = str(value)
    if ".." in Path(text).parts:
        raise ValueError("snapshot path traversal is blocked")
    candidate = Path(text)
    if not candidate.is_absolute():
        fixture_candidate = SKILL_DIR / "fixtures" / candidate
        candidate = fixture_candidate if fixture_candidate.is_file() else Path.cwd() / candidate
    if candidate.is_symlink():
        raise ValueError("snapshot symlinks are blocked")
    candidate = candidate.resolve()
    roots = [artifact_dir.resolve(), (SKILL_DIR / "fixtures").resolve()]
    if not candidate.is_file() or not any(
            candidate == root or root in candidate.parents for root in roots):
        raise ValueError("snapshot path must remain inside fixtures or artifact_dir")
    value = load_json(candidate)
    if not isinstance(value, dict):
        raise ValueError("snapshot JSON must be an object")
    return value


def _load_previous_from_history(artifact_dir: Path, period: dict[str, str]) -> dict[str, Any] | None:
    directory = artifact_dir / "snapshots"
    if directory.is_symlink() or not directory.is_dir():
        return None
    candidates = []
    for path in directory.glob("*.json"):
        if path.name in {"latest.json"} or path.is_symlink():
            continue
        try:
            snapshot = load_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(snapshot, dict) or snapshot.get("fixture_note"):
            continue
        snapshot_period = snapshot.get("reporting_period", {})
        if snapshot_period.get("current_month") == period.get("previous_month"):
            candidates.append(snapshot)
    if not candidates:
        return None
    return max(candidates, key=lambda s: str(s.get("generated_at", "")))


def _load_report_history(artifact_dir: Path, previous: dict[str, Any] | None,
                         current: dict[str, Any]) -> list[dict[str, Any]]:
    """Load valid retained snapshots for charts, with current data taking precedence."""
    by_id: dict[str, dict[str, Any]] = {}
    directory = artifact_dir / "snapshots"
    if directory.is_dir() and not directory.is_symlink():
        for path in sorted(directory.glob("*.json")):
            if path.name == "latest.json" or path.is_symlink():
                continue
            try:
                value = load_json(path)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(value, dict) or not value.get("snapshot_id") or value.get("fixture_note"):
                continue
            if validate_snapshot(value):
                continue
            by_id[str(value["snapshot_id"])] = value
    if previous is not None and previous.get("snapshot_id"):
        by_id[str(previous["snapshot_id"])] = previous
    if current.get("snapshot_id"):
        by_id[str(current["snapshot_id"])] = current
    return sorted(by_id.values(), key=lambda value: (str(value.get("generated_at", "")), str(value.get("snapshot_id", ""))))


def _materialize_fixture_captures(snapshot: dict[str, Any], artifact_dir: Path) -> None:
    """Copy committed fixture captures into the private runtime directory."""
    raw_fixture = SKILL_DIR / "fixtures" / "raw"
    if not raw_fixture.is_dir():
        return
    snapshot_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(snapshot.get("snapshot_id", "snapshot")))
    destination_dir = artifact_dir / "raw" / snapshot_id
    if destination_dir.is_symlink():
        raise ValueError("fixture capture parent symlink is blocked")
    destination_dir.mkdir(parents=True, exist_ok=True)
    files = {path.name: path for path in raw_fixture.iterdir()
             if path.is_file() and not path.is_symlink()}
    for source in snapshot.get("sources", []):
        capture_name = source.get("capture_file")
        if not capture_name:
            # Fixture source records use the capture basename as a hint.
            capture_name = source.get("fixture_capture")
        if not capture_name:
            continue
        basename = Path(str(capture_name)).name
        source_path = files.get(basename)
        if source_path is None:
            continue
        body = source_path.read_bytes()
        destination = destination_dir / basename
        if destination.is_symlink():
            raise ValueError("fixture capture destination symlink is blocked")
        destination.write_bytes(body)
        source["capture_file"] = (Path("raw") / snapshot_id / basename).as_posix()
        source["capture_sha256"] = hashlib.sha256(body).hexdigest()
        source["capture_bytes"] = len(body)
        source.pop("fixture_capture", None)


def _atomic_private_write(path: Path, writer: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp-", dir=path.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            writer(handle)
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, value: Any) -> None:
    _atomic_private_write(path, lambda handle: handle.write(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ))


def _write_text(path: Path, text: str) -> None:
    _atomic_private_write(path, lambda handle: handle.write(text))


def _acquire_guard(artifact_dir: Path, now: datetime, cooldown_hours: float,
                   force: bool, max_runtime: int) -> dict[str, Any]:
    """Return skip metadata or acquire the cross-process run lock."""
    artifact_dir.mkdir(parents=True, exist_ok=True)
    state_path = artifact_dir / "last_success.json"
    if not force and state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            completed = _parse_now(state.get("completed_at"))
            if now - completed < timedelta(hours=cooldown_hours):
                return {"skipped": True, "reason": f"cooldown: last successful run at {state.get('completed_at')}"}
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    lock_path = artifact_dir / ".run.lock"
    if lock_path.exists():
        try:
            age = time.time() - lock_path.stat().st_mtime
            if age < max_runtime + 60:
                return {"skipped": True, "reason": "run_in_progress"}
            lock_path.unlink()  # stale lock recovery
        except OSError:
            return {"skipped": True, "reason": "run_lock_unavailable"}
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "started_at": now.isoformat()}, handle)
    except FileExistsError:
        return {"skipped": True, "reason": "run_in_progress"}
    return {"skipped": False, "lock_path": lock_path, "state_path": state_path}


def _release_guard(guard: dict[str, Any]) -> None:
    lock_path = guard.get("lock_path")
    if lock_path:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def _mark_success(guard: dict[str, Any], snapshot_id: str, now: datetime) -> None:
    state_path = guard.get("state_path")
    if state_path:
        _write_json(state_path, {"completed_at": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "snapshot_id": snapshot_id})


def _public_urls(target_dir: Path, filenames: list[str]) -> tuple[list[str], list[str]]:
    paths = [str(target_dir / name) for name in filenames]
    urls = [PUBLIC_BASE.rstrip("/") + "/" + PUBLIC_SUBDIR.as_posix() + "/" + name for name in filenames]
    return paths, urls


def publish_html(html_text: str, public_root: Path, month: str) -> dict[str, Any]:
    """Publish both HTML copies with per-file atomic replace and rollback."""
    if not public_root.is_absolute() or ".." in public_root.parts:
        raise PublicSanitizationError("public root must be an absolute path without traversal")
    if not re.fullmatch(r"\d{4}-\d{2}", str(month)) or not 1 <= int(str(month).split("-")[1]) <= 12:
        raise ValueError("publication month must be a valid YYYY-MM calendar month")
    violations = scan_public_text(html_text)
    if violations:
        raise PublicSanitizationError("public HTML contains " + ", ".join(violations))
    target_dir = public_root / PUBLIC_SUBDIR
    if target_dir.is_symlink() or any(parent.is_symlink() for parent in (public_root, public_root / "briefs")):
        raise PublicSanitizationError("public brief target must not contain a symlink")
    target_dir.mkdir(parents=True, exist_ok=True)
    filenames = ["latest.html", f"{month}.html"]
    paths, urls = _public_urls(target_dir, filenames)
    destinations = [target_dir / filename for filename in filenames]
    if any(destination.is_symlink() for destination in destinations):
        raise PublicSanitizationError("public brief destinations must not be symlinks")
    if all(destination.is_file() and destination.read_text(encoding="utf-8") == html_text for destination in destinations):
        return {"paths": paths, "urls": urls, "target_dir": str(target_dir), "duplicate": True}
    # Prepare both files before replacing either destination.  If the second
    # replace fails, restore the first so a pair of public copies is not left
    # half-updated.  mkstemp avoids predictable-temp symlink following.
    temporary: list[tuple[Path, Path]] = []
    replaced: list[Path] = []
    previous: dict[Path, bytes | None] = {}
    try:
        for destination in destinations:
            descriptor, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.tmp-", dir=target_dir)
            temp = Path(temp_name)
            temporary.append((temp, destination))
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(html_text)
            os.chmod(temp, 0o644)
        for temp, destination in temporary:
            previous[destination] = destination.read_bytes() if destination.exists() else None
            os.replace(temp, destination)
            replaced.append(destination)
    except Exception:
        for destination in reversed(replaced):
            try:
                old = previous.get(destination)
                if old is None:
                    destination.unlink(missing_ok=True)
                else:
                    descriptor, restore_name = tempfile.mkstemp(prefix=f".{destination.name}.restore-", dir=target_dir)
                    with os.fdopen(descriptor, "wb") as handle:
                        handle.write(old)
                    os.chmod(restore_name, 0o644)
                    os.replace(restore_name, destination)
            except OSError:
                # Preserve the original exception; the operator can inspect the
                # explicit error and roll back from the cutover backup.
                pass
        raise
    finally:
        for temp, _ in temporary:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
    return {"paths": paths, "urls": urls, "target_dir": str(target_dir), "duplicate": False}


def _fixture_previous(params: dict[str, Any], dry_run: bool, artifact_dir: Path) -> dict[str, Any] | None:
    if params.get("previous_snapshot") is not None:
        value = params["previous_snapshot"]
        return deepcopy(value) if isinstance(value, dict) else _load_snapshot_path(value, artifact_dir)
    if params.get("previous_snapshot_path"):
        return _load_snapshot_path(params["previous_snapshot_path"], artifact_dir)
    if params.get("previous_fixture"):
        return _load_fixture(str(params["previous_fixture"]))
    if dry_run:
        return _load_fixture("previous")
    return None


def run(params: dict[str, Any], job: Any = None, litellm_client: Any = None) -> dict[str, Any]:
    """Skill-runner entry point.  See skill.yml for the public parameter contract."""
    params = dict(params or {})
    started_monotonic = time.monotonic()
    # The runner may pass a client for contract compatibility; no LLM call is
    # made because factual content comes only from validated captures.
    del litellm_client
    dry_run = bool(params.get("dry_run", False))
    publish = bool(params.get("publish", False)) and not dry_run
    now = _parse_now(params.get("now"))
    artifact_dir = Path(params.get("artifact_dir") or DEFAULT_ARTIFACT_DIR)
    public_root = Path(params.get("public_root") or DEFAULT_PUBLIC_ROOT)
    cooldown_hours = float(params.get("cooldown_hours", DEFAULT_COOLDOWN_HOURS))
    max_runtime = int(params.get("max_runtime", DEFAULT_MAX_RUNTIME))
    force = bool(params.get("force", False))
    guard: dict[str, Any] = {"skipped": False}
    if not dry_run:
        guard = _acquire_guard(artifact_dir, now, cooldown_hours, force, max_runtime)
        if guard.get("skipped"):
            return {"status": "skipped", "published": False, "reason": guard.get("reason"), "summary": guard.get("reason")}
    try:
        period = _period_for(params, now)
        fixture_name = params.get("fixture")
        if publish and fixture_name:
            return {"error": "fixture publication blocked; use live collection or an explicitly approved snapshot", "published": False,
                    "qa": {"passed": False, "checks": [{"name": "fixture_publish_blocked", "passed": False, "detail": "synthetic fixtures are private test evidence"}]}}
        if params.get("snapshot") is not None:
            snapshot = deepcopy(params["snapshot"]) if isinstance(params["snapshot"], dict) else _load_snapshot_path(params["snapshot"], artifact_dir)
        elif params.get("snapshot_path"):
            snapshot = _load_snapshot_path(params["snapshot_path"], artifact_dir)
        elif fixture_name or dry_run:
            snapshot = _load_fixture(str(fixture_name or "current"))
        else:
            registry = load_json(SKILL_DIR / "sources.json")
            watchlist = load_json(SKILL_DIR / "watchlist.json")
            baseline = load_json(SKILL_DIR / "baseline.json")
            input_errors = validate_inputs(registry, watchlist, baseline)
            if input_errors:
                return {"error": "reviewed input validation failed", "details": input_errors, "published": False,
                        "qa": {"passed": False, "checks": [{"name": "reviewed_inputs", "passed": False, "detail": "; ".join(input_errors)}]}}
            snapshot_id = str(params.get("snapshot_id") or _snapshot_id(now))
            generated_at = now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            _log(job, f"collecting {len([s for s in registry.get('sources', []) if s.get('enabled')])} bounded public sources")
            captures = fetch_sources(
                registry, artifact_dir / "raw", snapshot_id,
                timeout_seconds=params.get("timeout_seconds"),
                max_workers=params.get("max_workers"),
                runtime_budget_seconds=max_runtime,
            )
            snapshot = normalize_snapshot(registry, watchlist, baseline, captures, snapshot_id, generated_at, period)
        if publish and snapshot.get("fixture_note"):
            return {"error": "synthetic fixture snapshot publication blocked", "published": False,
                    "qa": {"passed": False, "checks": [{"name": "fixture_publish_blocked", "passed": False, "detail": "fixture_note marks private test evidence"}]}}
        if fixture_name or dry_run or params.get("snapshot") is not None or params.get("snapshot_path"):
            _materialize_fixture_captures(snapshot, artifact_dir)
        errors = validate_snapshot(snapshot)
        if errors:
            return {"error": "snapshot validation failed", "details": errors, "published": False,
                    "qa": {"passed": False, "checks": [{"name": "schema_and_provenance", "passed": False, "detail": "; ".join(errors)}]}}
        previous = _fixture_previous(params, dry_run, artifact_dir)
        if previous is None and not dry_run:
            previous = _load_previous_from_history(artifact_dir, period)
        if previous is not None:
            if publish and previous.get("fixture_note"):
                return {"error": "synthetic fixture history publication blocked", "published": False,
                        "qa": {"passed": False, "checks": [{"name": "fixture_publish_blocked", "passed": False, "detail": "previous fixture is private test evidence"}]}}
            previous_errors = validate_snapshot(previous)
            if previous_errors:
                return {"error": "previous snapshot validation failed", "details": previous_errors, "published": False}
        history = _load_report_history(artifact_dir, previous, snapshot)
        report = build_report(snapshot, previous=previous, history=history)
        working = report["snapshot"]
        try:
            # Render the public artifact from the allowlisted projection, not
            # from the private report.  This keeps private fields and private
            # snapshot history out of the public HTML even if a renderer or a
            # caller later adds another private field.
            # Fixture projections are permitted only for a private dry-run;
            # every publish path keeps the default fail-closed behavior.
            public_snapshot = sanitize_public_snapshot(working, allow_fixture=not publish)
            public_series = sanitize_public_price_series(report.get("price_series", []))
            public_source_records = sanitize_public_source_records(report.get("source_records", []))
            public_deltas = public_snapshot.get("deltas", [])
            public_markdown = render_markdown(public_snapshot, public_deltas, public_series, public_source_records)
            public_html = render_html(public_snapshot, public_deltas, public_series, public_source_records)
            for label, text in (("Markdown", public_markdown), ("HTML", public_html)):
                violations = scan_public_text(text)
                if violations:
                    raise PublicSanitizationError(f"public {label} contains " + ", ".join(violations))
            public = {"snapshot": public_snapshot, "markdown": public_markdown, "html": public_html}
        except PublicSanitizationError as exc:
            return {"error": f"public sanitization blocked publication: {exc}", "published": False,
                    "qa": {"passed": False, "checks": [{"name": "public_sanitization", "passed": False, "detail": str(exc)}]}}
        public_snapshot = public["snapshot"]
        # QA the exact artifact that will be published.  Private artifacts are
        # still written from the full report, but public QA must not validate a
        # different, potentially unsafe HTML rendering.
        public_report = dict(report)
        public_report["markdown"] = public["markdown"]
        public_report["html"] = public["html"]
        checks = quality_checks(working, public_report, public_snapshot)
        failed = [check for check in checks if not check["passed"]]
        if failed:
            return {"error": "automated QA failed; publication blocked", "published": False,
                    "qa": {"passed": False, "checks": checks}, "details": failed}
        working["quality"] = {"qa_passed": True, "checks": checks, "errors": [], "warnings": working.get("quality", {}).get("warnings", [])}
        report["snapshot"] = working
        stamp = _artifact_stamp(str(working.get("generated_at") or working.get("snapshot_id", "")))
        base_name = f"ai-landscape-local-ai_{stamp}"
        markdown_path = artifact_dir / f"{base_name}.md"
        html_path = artifact_dir / f"{base_name}.html"
        json_path = artifact_dir / f"{base_name}.json"
        history_path = artifact_dir / "snapshots" / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', working['snapshot_id'])}.json"
        _write_text(markdown_path, report["markdown"])
        _write_text(html_path, report["html"])
        _write_json(json_path, {
            "schema_version": "1.0", "snapshot": working, "deltas": report["deltas"],
            "price_series": report["price_series"], "source_records": report.get("source_records", []),
            "markdown": report["markdown"], "html": report["html"],
        })
        _write_json(history_path, working)
        result: dict[str, Any] = {
            "status": "completed", "summary": f"AI landscape brief {working['reporting_period']['previous_month']} generated and QA passed",
            "snapshot_id": working["snapshot_id"], "artifact_path": str(markdown_path),
            "html_artifact_path": str(html_path), "json_artifact_path": str(json_path),
            "snapshot_history_path": str(history_path), "published": False,
            "qa": {"passed": True, "checks": checks}, "deltas": report["deltas"],
            "report": report["markdown"],
        }
        if publish and time.monotonic() - started_monotonic > max_runtime:
            return {"error": "runtime budget exhausted; publication blocked", "published": False,
                    "qa": {"passed": False, "checks": [{"name": "runtime_budget", "passed": False, "detail": "publication blocked after max_runtime"}]}}
        if publish:
            publication = publish_html(public["html"], public_root, working["reporting_period"]["previous_month"])
            result.update({
                "published": True, "published_path": publication["paths"][0], "published_url": publication["urls"][0],
                "dated_publish_path": publication["paths"][1], "dated_publish_url": publication["urls"][1],
                "published_paths": publication["paths"], "published_urls": publication["urls"],
            })
            _log(job, f"published {publication['urls'][0]} and {publication['urls'][1]}")
        _mark_success(guard, working["snapshot_id"], now)
        _log(job, f"artifacts written under {artifact_dir}; QA passed")
        return result
    except Exception as exc:  # runner contract: return an error, never a stack trace to callers
        _log(job, f"ai_landscape_local_ai failed: {exc}")
        return {"error": str(exc), "published": False, "status": "failed"}
    finally:
        _release_guard(guard)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI landscape and local-AI monthly brief")
    parser.add_argument("--fixture", default="", help="current/previous or a fixture JSON filename")
    parser.add_argument("--previous-fixture", default="", help="previous snapshot fixture")
    parser.add_argument("--snapshot", default="", help="snapshot JSON inside artifact_dir or fixtures")
    parser.add_argument("--previous-snapshot", default="", help="previous snapshot JSON inside artifact_dir or fixtures")
    parser.add_argument("--artifact-dir", default="", help="private runtime artifact directory")
    parser.add_argument("--public-root", default="", help="public drop-zone root (publish only)")
    parser.add_argument("--publish", action="store_true", help="publish after QA (disabled for dry-run)")
    parser.add_argument("--dry-run", action="store_true", help="use fixture capture, write private evidence, never publish")
    parser.add_argument("--force", action="store_true", help="bypass the skill-level cooldown")
    parser.add_argument("--now", default="", help="ISO timestamp for deterministic period/artifact naming")
    parser.add_argument("--report-month", default="", help="explicit previous calendar month, YYYY-MM")
    parser.add_argument("--timeout-seconds", type=int, default=None,
                        help="per-request timeout override; defaults to sources.json policy")
    args = parser.parse_args(argv)
    artifact_dir = args.artifact_dir
    public_root = args.public_root
    if args.dry_run and not artifact_dir:
        artifact_dir = tempfile.mkdtemp(prefix="ai-landscape-dry-run-")
    if args.dry_run and not public_root:
        public_root = tempfile.mkdtemp(prefix="ai-landscape-public-dry-run-")
    params: dict[str, Any] = {
        "dry_run": args.dry_run, "publish": args.publish and not args.dry_run,
        "artifact_dir": artifact_dir, "public_root": public_root, "force": args.force,
        "timeout_seconds": args.timeout_seconds,
    }
    for key, value in (("fixture", args.fixture), ("previous_fixture", args.previous_fixture),
                       ("snapshot_path", args.snapshot), ("previous_snapshot_path", args.previous_snapshot),
                       ("now", args.now), ("report_month", args.report_month)):
        if value:
            params[key] = value
    result = run(params, _CLIJob())
    printable = {key: value for key, value in result.items() if key not in {"report", "deltas"}}
    print(json.dumps(printable, indent=2, sort_keys=True, ensure_ascii=False))
    return 1 if result.get("error") or result.get("status") == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
