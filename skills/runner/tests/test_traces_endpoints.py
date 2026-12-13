#!/usr/bin/env python3
"""Endpoint tests for the P2-1 execution-trace endpoints:

  GET  /api/traces              — recent job lifecycle traces
  POST /api/traces/telemetry    — the gateway callback's sink
  GET  /api/traces/summary      — the reflection-input aggregate view

Covers the runner side of the P2-1 wiring: the auth model (user keys
only — no/bad keys 403), the telemetry sink (valid event stored; bad
event -> 400; text-ish keys never land in the store — payload rule),
the summary aggregate over seeded traces, and the trace list shape.

The trace store is a temp dir (EXECUTION_TRACES_DIR) — no live services,
no personal data touched. Run inside a throwaway container (host lacks
fastapi under PEP 668):

    docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local \
        python3 tests/test_traces_endpoints.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

# Env MUST be set before importing main (identity map read at import /
# first use). Mirrors test_lessons_endpoints.py.
_TMP_TRACES = tempfile.mkdtemp(prefix="p2-1-traces-")
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = (
    "chuck=KEY_CHUCK,service=KEY_SERVICE,guest-gordon=KEY_GUEST")
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["KEY_GUEST"] = "sk-test-guest-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-guest-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="p2-1-sessions-")
os.environ["MEMORY_ENABLED"] = "false"
os.environ["EXECUTION_TRACES_DIR"] = _TMP_TRACES
os.environ["MEMORY_TIER_LOG"] = os.path.join(
    tempfile.mkdtemp(prefix="p2-1-tierlog-"), "tier_log.jsonl")

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import execution_traces as et  # noqa: E402

# No `with` block -> lifespan does not run -> no real MySQL/mem0 init.
client = TestClient(main.app)

CHUCK = {"X-API-Key": "sk-test-chuck-key"}
PASS = 0
FAIL = 0
FAILURES = []


def check(name, cond, detail=""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}"
          + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


class FakeJob:
    def __init__(self, **kw):
        self.job_id = kw.get("job_id", "job-x")
        self.skill = kw.get("skill", "media_film")
        self.status = kw.get("status", "completed")
        self.user_id = kw.get("user_id", "chuck")
        self.run_id = kw.get("run_id", "run-x")
        self.channel = kw.get("channel", "chat")
        self.created_at = kw.get("created_at")
        self.completed_at = kw.get("completed_at")
        self.error = kw.get("error")
        self.artifact_path = kw.get("artifact_path")
        self.model_alias = kw.get("model_alias")
        self.tool_bundle = kw.get("tool_bundle")
        self.checkpoint = kw.get("checkpoint")
        self.dry_run = False


def main():
    now = time.strftime("%Y-%m-%dT%H:%M:%S")

    # --- 0. seed traces via the store (terminal-job path) --------------
    print("seed traces:")
    et.record_job_terminal(FakeJob(job_id="job-a", status="completed",
                                   created_at=now, completed_at=now))
    et.record_job_terminal(FakeJob(job_id="job-b", status="failed",
                                   error="boom", created_at=now,
                                   completed_at=now))
    check("store seeded", et.trace_stats()["job_traces"] == 2,
          str(et.trace_stats()))

    # --- 1. trace list endpoint ----------------------------------------
    print("GET /api/traces:")
    r = client.get("/api/traces", headers=CHUCK)
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("user_id echoed", body.get("user_id") == "chuck")
    check("count == 2", body.get("count") == 2, str(body.get("count")))
    ids = [t.get("job_id") for t in body.get("traces", [])]
    check("newest first", ids[:2] == ["job-b", "job-a"], str(ids))
    check("no conversation-text keys in rows",
          all("content" not in t and "messages" not in t
              for t in body.get("traces", [])))
    r = client.get("/api/traces")
    check("no key -> 403", r.status_code == 403, str(r.status_code))
    r = client.get("/api/traces", headers={"X-API-Key": "sk-nope"})
    check("bad key -> 403", r.status_code == 403, str(r.status_code))

    # --- 2. telemetry sink ---------------------------------------------
    print("POST /api/traces/telemetry:")
    r = client.post("/api/traces/telemetry", headers=CHUCK, json={
        "event": "model_usage", "model": "matrix-coder",
        "identity": "chuck", "ok": True, "latency_ms": 250,
        "prompt_tokens": 120, "completion_tokens": 30,
    })
    check("valid event -> 200 ok", r.status_code == 200
          and r.json().get("ok") is True, r.text[:160])
    r = client.post("/api/traces/telemetry", headers=CHUCK, json={
        "event": "tool_call", "ok": False, "tool": "media_generate",
    })
    check("tool_call event -> 200", r.status_code == 200, r.text[:160])
    r = client.post("/api/traces/telemetry", headers=CHUCK, json={
        "event": "",
    })
    check("empty event -> 400", r.status_code == 400, str(r.status_code))
    r = client.post("/api/traces/telemetry", json={"event": "model_usage"})
    check("no key -> 403", r.status_code == 403, str(r.status_code))
    # Payload rule: even if a client smuggles text via an extra field,
    # the stored row must not carry it (pydantic drops unknown keys;
    # the store strips text keys on top — assert the store side).
    smuggled = et.record_telemetry({
        "event": "model_usage", "model": "m", "identity": "chuck",
        "messages": [{"role": "user", "content": "SECRET chat text"}],
        "content": "SECRET prose",
    })
    check("store strips smuggled text", smuggled["ok"] is True)
    rows = et.load_telemetry()
    check("no text keys in stored telemetry",
          all("messages" not in r2 and "content" not in r2 for r2 in rows),
          str(rows))

    # --- 3. summary endpoint -------------------------------------------
    print("GET /api/traces/summary:")
    r = client.get("/api/traces/summary?days=7", headers=CHUCK)
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    s = r.json()
    check("jobs_total == 2", s.get("jobs_total") == 2, str(s.get("jobs_total")))
    check("failed counted", (s.get("jobs_by_status") or {}).get("failed") == 1)
    check("telemetry events counted",
          (s.get("telemetry") or {}).get("events_total", 0) >= 2,
          str(s.get("telemetry")))
    r = client.get("/api/traces/summary")
    check("no key -> 403", r.status_code == 403, str(r.status_code))

    print()
    print(f"PASS: {PASS}  FAIL: {FAIL}")
    if FAILURES:
        print("Failures:")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    print("RESULT: ALL PASS")


if __name__ == "__main__":
    main()
