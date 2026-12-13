"""Execution trace capture (harness_todo P2-1) — the durable, on-disk
execution-outcome record that the first-pass-success KPI lacked.

The P2-1 gap: the harness captured conversations (sessions) and aggregate
metrics (execution_metrics.py from kanban, jobs_metrics.py from the job
store) but not per-job execution OUTCOMES in one queryable place — "we know
*that* Chuck was unhappy, not *why*". This module is the trace store the
P2-1 plan calls for.

Storage (same posture as memory/lessons.py):
  - ``EXECUTION_TRACES_DIR`` (env NAME), default the shared
    ``MEMORY_PROFILE_DIR`` (default ``/home/chuck/data/user-model`` —
    OUTSIDE the repo, dir 0700 / file 0600; the compose mount already
    covers it — no compose change).
  - Append-only JSONL (``traces.jsonl``, source of truth) + a small
    rotating event log (``telemetry.jsonl``) for the gateway telemetry
    callback's sink (POST /api/traces/telemetry).
  - Retention: only the newest ``EXECUTION_TRACES_MAX_ROWS`` (default
    5000) rows per file are ever read back; the files are append-only
    (no rewriting — compaction is a future ops task, not a runtime one).

Two record kinds, ONE file family, deliberately separate sinks:

  1. job lifecycle traces (``kind=job``) — written from ``_persist_job``
     when a job reaches a terminal state:
     ``{kind, job_id, skill, status, user_id, run_id, channel, created_at,
     completed_at, duration_s, error, artifact_path, model_alias,
     tool_bundle, workflow (bool — has checkpoint), recorded_at}``.
     This is the workflow-config persistence half of P2-1 for skill-runner
     jobs: params, prompts, model/checkpoint ids, seeds, and reference
     images ride the durable job record (skill_jobs) AND the checkpoint
     API; the trace row links them. The media pipeline keeps its own
     jobs.jsonl ledger (mcp media server) — that one stays where it is.

  2. gateway telemetry events (``kind=telemetry``) — the SINK for the
     (staged-inert) ``litellm/homelab_telemetry.py`` callback:
     ``{kind, event, model, identity, tool, ok, latency_ms, prompt_tokens,
     completion_tokens, ts}``. TELEMETRY PAYLOAD RULE (doc invariant):
     counts, latency, model names, identities, verdicts — NO conversation
     text, ever. ``_sanitise_telemetry`` strips any message/content-ish
     field defensively; a bare ``record_telemetry(...)`` call cannot
     smuggle chat text in.

FAIL-SAFE: every public function degrades to a no-op / empty result on
any error — trace capture must never take a job (or a chat turn) down.

Pure stdlib, host-unit-testable (same pattern as memory/lessons.py).
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("skill_runner.execution_traces")

TRACE_FILENAME = "traces.jsonl"
TELEMETRY_FILENAME = "telemetry.jsonl"

DEFAULT_MAX_ROWS = 5000
DEFAULT_TELEMETRY_MAX = 20000      # higher volume than job traces

KIND_JOB = "job"
KIND_TELEMETRY = "telemetry"

TERMINAL_STATUSES = ("completed", "failed", "cancelled", "interrupted")

# Telemetry event vocabulary (the doc's deltas: tool-call success/failure
# at the proxy edge, model-usage telemetry, guard verdicts).
TELEMETRY_EVENTS = ("tool_call", "model_usage", "guard_verdict")

# Hard per-event size cap (a telemetry row is metadata, never prose).
MAX_FIELD_CHARS = 200

# Defensive strip list for the telemetry payload: ANY of these keys is
# removed no matter who calls record_telemetry (the module docstring's
# payload rule, enforced in code).
_TEXT_KEYS = frozenset({
    "messages", "message", "content", "text", "prompt", "completion",
    "response", "request", "body", "transcript", "conversation",
    "user_text", "assistant_text", "args", "arguments", "input",
})

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def traces_dir() -> Path:
    """Resolve the store dir (env NAME only — never a secret value)."""
    raw = (os.environ.get("EXECUTION_TRACES_DIR") or "").strip()
    if not raw:
        raw = (os.environ.get("MEMORY_PROFILE_DIR") or "").strip()
    if not raw:
        raw = "/home/chuck/data/user-model"
    return Path(raw)


def traces_paths(store_dir: Optional[Path] = None) -> Dict[str, Path]:
    base = Path(store_dir) if store_dir else traces_dir()
    return {
        "dir": base,
        "traces": base / TRACE_FILENAME,
        "telemetry": base / TELEMETRY_FILENAME,
    }


def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def _max_rows(name: str, default: int) -> int:
    try:
        return max(1, int((os.environ.get(name) or "").strip() or default))
    except ValueError:
        return default


def _append_row(path: Path, row: Dict[str, Any]) -> bool:
    """Append one JSON line (0600 file; best-effort mkdir)."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        line = json.dumps(row, default=str, separators=(",", ":")) + "\n"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except Exception as exc:  # noqa: BLE001 - tracing never fails a caller
        logger.warning("execution_traces: append failed (%s) — fix: check "
                       "the traces file/table is writable (docker logs "
                       "skill-runner)", exc)
        return False


def _parse_ts(value: Any) -> Optional[datetime]:
    try:
        if isinstance(value, datetime):
            return value
        s = str(value or "").strip()
        if not s:
            return None
        return datetime.fromisoformat(s)
    except Exception:  # noqa: BLE001
        return None


def _duration_s(created: Any, completed: Any) -> Optional[float]:
    a, b = _parse_ts(created), _parse_ts(completed)
    if not a or not b:
        return None
    try:
        return round((b - a).total_seconds(), 3)
    except Exception:  # noqa: BLE001
        return None


def _clip(value: Any, limit: int = MAX_FIELD_CHARS) -> Optional[str]:
    s = str(value or "").strip()
    if not s:
        return None
    return s[:limit]


# ── Job lifecycle traces ────────────────────────────────────────────
def job_trace_row(job: Any, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Shape a terminal Job into a trace row (None when not terminal).

    Accepts anything with the Job record's attributes (duck-typed so the
    host tests can pass fakes). Workflow-config persistence: the row
    flags whether the job carried workflow config (``workflow``) — the
    config/prompts/model/seeds/reference-images themselves live on the
    durable job record (skill_jobs) + checkpoint API; the trace links
    them without duplicating free-form text beyond the clipped fields.
    """
    try:
        status = getattr(job, "status", None)
        status = str(getattr(status, "value", status) or "")
        if status not in TERMINAL_STATUSES:
            return None
        created = getattr(job, "created_at", None)
        completed = getattr(job, "completed_at", None)
        checkpoint = getattr(job, "checkpoint", None)
        has_workflow = bool(checkpoint) or bool(
            getattr(job, "tool_bundle", None)
        ) or bool(getattr(job, "model_alias", None))
        return {
            "kind": KIND_JOB,
            "job_id": _clip(getattr(job, "job_id", ""), 64),
            "skill": _clip(getattr(job, "skill", ""), 120),
            "status": status,
            "user_id": _clip(getattr(job, "user_id", ""), 64),
            "run_id": _clip(getattr(job, "run_id", ""), 64),
            "channel": _clip(getattr(job, "channel", ""), 32),
            "created_at": str(created)[:40] if created else None,
            "completed_at": str(completed)[:40] if completed else None,
            "duration_s": _duration_s(created, completed),
            "error": _clip(getattr(job, "error", ""), 300),
            "artifact_path": _clip(getattr(job, "artifact_path", ""), 500),
            "model_alias": _clip(getattr(job, "model_alias", ""), 120),
            "tool_bundle": _clip(getattr(job, "tool_bundle", ""), 120),
            "workflow": has_workflow,
            "checkpoint_stage": _clip(
                (checkpoint or {}).get("stage"), 120
            ) if isinstance(checkpoint, dict) else None,
            "dry_run": bool(getattr(job, "dry_run", False)),
            "recorded_at": _now_iso(now),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_traces: job_trace_row failed: %s — fix: "
                       "check the traces store is reachable", exc)
        return None


def record_job_terminal(job: Any,
                        store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Append a terminal-job trace (best-effort; idempotence is the
    caller's job — _persist_job may be called more than once per job,
    but the store tolerates duplicate rows: readers dedupe by job_id).
    """
    row = job_trace_row(job)
    if row is None:
        return {"ok": False, "reason": "not terminal", "kind": KIND_JOB}
    ok = _append_row(traces_paths(store_dir)["traces"], row)
    return {"ok": ok, "kind": KIND_JOB, "job_id": row.get("job_id")}


# ── Gateway telemetry events (staged-inert sink) ────────────────────
def _sanitise_telemetry(event: Dict[str, Any]) -> Dict[str, Any]:
    """Enforce the telemetry payload rule: metadata only, no text.

    Strips the conversation-text keys defensively (a caller mistake
    cannot smuggle chat content into the store), coerces counts/latency,
    and clips every string field. Never raises.
    """
    out: Dict[str, Any] = {}
    for key, value in (event or {}).items():
        k = str(key)
        if k in _TEXT_KEYS:
            continue
        if k in ("prompt_tokens", "completion_tokens", "latency_ms"):
            try:
                out[k] = max(0, int(value))
            except (TypeError, ValueError):
                continue
            continue
        if k == "ok":
            out[k] = bool(value)
            continue
        if k == "event":
            ev = str(value or "").strip().lower()
            # Out-of-vocabulary events are rejected upstream
            # (record_telemetry validates first); this is a defensive
            # fallback for direct _sanitise_telemetry callers.
            out[k] = ev if ev in TELEMETRY_EVENTS else "model_usage"
            continue
        if value is None:
            continue
        clipped = _clip(value, MAX_FIELD_CHARS)
        if clipped is not None:
            out[k] = clipped
    # Identity is always an identity NAME/alias — never a key value. The
    # callback resolves it; this is the belt-and-braces second gate.
    ident = out.get("identity")
    if isinstance(ident, str) and not _ID_RE.match(ident):
        out.pop("identity", None)
    out.setdefault("kind", KIND_TELEMETRY)
    out.setdefault("ts", _now_iso())
    return out


def record_telemetry(event: Dict[str, Any],
                     store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Append one sanitised telemetry event (the gateway callback's sink).

    Returns {ok, reason?}. Any failure degrades to {ok: False} — the
    callback logs and moves on; telemetry never breaks a chat turn.
    """
    try:
        if not isinstance(event, dict) or not event:
            return {"ok": False, "reason": "event required"}
        raw_event = str(event.get("event") or "").strip().lower()
        if raw_event not in TELEMETRY_EVENTS:
            # The endpoint/callback path validates BEFORE sanitising:
            # an out-of-vocabulary event is a client error, not something
            # to silently coerce into model_usage.
            return {"ok": False,
                    "reason": f"event must be one of {TELEMETRY_EVENTS}"}
        row = _sanitise_telemetry(event)
        if row.get("event") not in TELEMETRY_EVENTS:
            return {"ok": False, "reason": f"event must be one of {TELEMETRY_EVENTS}"}
        ok = _append_row(traces_paths(store_dir)["telemetry"], row)
        return {"ok": ok, "kind": KIND_TELEMETRY}
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_traces: record_telemetry failed: %s — "
                       "fix: check the telemetry sink is reachable", exc)
        return {"ok": False, "reason": "internal"}


# ── Read paths (reflection input + endpoint) ────────────────────────
def _read_rows(path: Path, limit: int) -> List[Dict[str, Any]]:
    try:
        if not path.is_file():
            return []
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_traces: read failed (%s) — fix: check "
                       "the traces file/table is readable", exc)
        return []
    rows: List[Dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception:  # noqa: BLE001 - skip a corrupt row, keep going
            continue
        if isinstance(row, dict):
            rows.append(row)
    # Newest-first, capped (the files are append-only; retention is a
    # read-side window until an ops compaction task exists).
    rows.reverse()
    return rows[:limit]


def load_traces(store_dir: Optional[Path] = None,
                limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Job lifecycle traces, newest first."""
    cap = limit or _max_rows("EXECUTION_TRACES_MAX_ROWS", DEFAULT_MAX_ROWS)
    return [r for r in _read_rows(traces_paths(store_dir)["traces"], cap)
            if r.get("kind") == KIND_JOB]


def load_telemetry(store_dir: Optional[Path] = None,
                   limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Telemetry events, newest first."""
    cap = limit or _max_rows("EXECUTION_TELEMETRY_MAX_ROWS", DEFAULT_TELEMETRY_MAX)
    return [r for r in _read_rows(traces_paths(store_dir)["telemetry"], cap)
            if r.get("kind") == KIND_TELEMETRY]


def trace_summary(store_dir: Optional[Path] = None,
                  days: int = 7,
                  job_limit: Optional[int] = None) -> Dict[str, Any]:
    """Aggregate the window for harness_reflection ("population stats",
    P2-1: upgrades weakness mining from 'read 4 transcripts' to counts).

    Pure function of the stored rows; degrades to zeroed counts on any
    read failure. No conversation text is read or returned — statuses,
    skills, durations, and telemetry counts only.
    """
    job_cap = job_limit or _max_rows("EXECUTION_TRACE_SUMMARY_ROWS", 2000)
    try:
        rows = load_traces(store_dir, limit=job_cap)
        cutoff = _parse_or_none_days(days).isoformat()
        window = [r for r in rows if str(r.get("recorded_at") or "") >= cutoff]
        by_status: Dict[str, int] = {}
        by_skill: Dict[str, Dict[str, int]] = {}
        durations: List[float] = []
        failed_skills: Dict[str, int] = {}
        for r in window:
            status = str(r.get("status") or "?")
            by_status[status] = by_status.get(status, 0) + 1
            skill = str(r.get("skill") or "?")
            bucket = by_skill.setdefault(skill, {"total": 0, "failed": 0})
            bucket["total"] += 1
            if status in ("failed", "interrupted"):
                bucket["failed"] += 1
                failed_skills[skill] = failed_skills.get(skill, 0) + 1
            dur = r.get("duration_s")
            if isinstance(dur, (int, float)) and dur >= 0:
                durations.append(float(dur))
        durations.sort()
        telemetry = load_telemetry(store_dir, limit=2000)
        tel_window = [r for r in telemetry
                      if str(r.get("ts") or "") >= cutoff]
        tool_fail = sum(1 for r in tel_window
                        if r.get("event") == "tool_call" and r.get("ok") is False)
        tool_total = sum(1 for r in tel_window if r.get("event") == "tool_call")
        return {
            "days": days,
            "window_start": cutoff,
            "jobs_total": len(window),
            "jobs_by_status": by_status,
            "jobs_by_skill": by_skill,
            "worst_failure_skills": sorted(failed_skills.items(),
                                           key=lambda kv: -kv[1])[:5],
            "duration_s": {
                "count": len(durations),
                "p50": _percentile(durations, 0.50),
                "p95": _percentile(durations, 0.95),
                "max": durations[-1] if durations else None,
            },
            "telemetry": {
                "events_total": len(tel_window),
                "tool_calls": tool_total,
                "tool_failures": tool_fail,
                "model_usage_events": sum(1 for r in tel_window
                                          if r.get("event") == "model_usage"),
                "guard_verdicts": sum(1 for r in tel_window
                                      if r.get("event") == "guard_verdict"),
            },
            "first_pass_note": (
                "first-pass success KPI lives in execution_metrics.py "
                "(kanban DB) — traces supply the per-job detail behind it"
            ),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_traces: summary failed: %s — fix: check "
                       "the traces store is reachable", exc)
        return {"days": days, "jobs_total": 0, "error": str(exc)[:200]}


def _parse_or_none_days(days: Any) -> datetime:
    """Window-start timestamp: now minus `days` (ISO string, directly
    comparable against the rows' recorded_at strings)."""
    try:
        d = float(days)
    except (TypeError, ValueError):
        d = 7.0
    return datetime.now(timezone.utc) - timedelta(days=d)


def _percentile(sorted_values: List[float], q: float) -> Optional[float]:
    if not sorted_values:
        return None
    idx = min(len(sorted_values) - 1, max(0, int(q * len(sorted_values))))
    return sorted_values[idx]


def trace_stats(store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Row counts for both files (health/digest use)."""
    paths = traces_paths(store_dir)
    def _count(p: Path) -> int:
        try:
            if not p.is_file():
                return 0
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                return sum(1 for line in fh if line.strip())
        except Exception:  # noqa: BLE001
            return -1
    return {
        "dir": str(paths["dir"]),
        "job_traces": _count(paths["traces"]),
        "telemetry_events": _count(paths["telemetry"]),
    }


def reset_for_tests() -> None:  # pragma: no cover - parity with metrics modules
    """No in-process state to reset (the store is the file); kept for
    symmetry with execution_metrics/jobs_metrics test conventions."""
    return None
