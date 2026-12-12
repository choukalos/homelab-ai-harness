#!/usr/bin/env python3
"""Endpoint tests for the G9 user-scoped memory tools (Phase M6):

  POST /api/memory/correct   — memory_correct
  POST /api/memory/project   — memory_get_project
  POST /api/memory/explain   — memory_explain

Covers the runner side of the three new MCP tools: the auth model (same
as /api/memory/search — user keys only, service/unknown rejected), the
locked scoping rule (a model-supplied ``user_id`` field in the body is
IGNORED — the caller's key is the only identity source), status->HTTP
mapping from memory/tools.py, the project endpoint's consent gate
(real consent.check: enrolled chuck vs service vs guest), and the
explain evidence-ref passthrough (refs resolved by the tools layer are
returned verbatim — no placeholders).

The tools-layer logic itself (ownership, secret filter, resolver
degradation) is covered host-side in memory/tests/test_tools.py; here
the store seams (records / mem0 / sidecar) are stubbed so the endpoint
wiring is exercised end-to-end without MySQL/mem0.

Run inside the container (host lacks fastapi under PEP 668):
    docker exec -w /app/skills/runner skill-runner \
        python3 tests/test_memory_tools_endpoint.py
"""
from __future__ import annotations

import os
import sys
import tempfile

# Env MUST be set before importing main (identity resolver + modules read
# it at import / first use). Mirrors test_memory_capture_endpoint.py.
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = (
    "chuck=KEY_CHUCK,service=KEY_SERVICE,guest-gordon=KEY_GUEST")
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["KEY_GUEST"] = "sk-test-guest-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-guest-key,"
    "sk-test-orphan-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="tools-e2e-")
os.environ["MEMORY_ENABLED"] = "false"

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from memory import interface, projects, records, tools  # noqa: E402

# No `with` block -> lifespan does not run -> no real MySQL/mem0 init.
client = TestClient(main.app)

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name + (f" — {detail}" if detail else ""))


# --- store seams (records / mem0 / sidecar) -------------------------------
RECORD_BY_ID = {}
MEM0_BY_ID = {}
UPDATED = []
PROJECT_ROWS = []
SIDECAR = {}


def fake_fetch_record(memory_id):
    return RECORD_BY_ID.get(str(memory_id))


def fake_fetch_records(user_id, status=None, origin=None, rtype=None,
                       limit=500):
    rows = [r for r in PROJECT_ROWS if r.get("user_id") == user_id]
    if rtype:
        rows = [r for r in rows if r.get("type") == rtype]
    return rows[:limit]


def fake_fetch_memory(memory_id):
    row = MEM0_BY_ID.get(str(memory_id))
    return dict(row) if row else None


def fake_update_memory(memory_id, text):
    UPDATED.append((str(memory_id), str(text)))
    return True


records.fetch_record = fake_fetch_record
records.fetch_records = fake_fetch_records
interface.fetch_memory = fake_fetch_memory
interface.update_memory = fake_update_memory
projects.load_sidecar = lambda user_id, cfg=None: dict(SIDECAR.get(user_id) or {})

CHUCK = {"X-API-Key": "sk-test-chuck-key"}
SERVICE = {"X-API-Key": "sk-test-service-key"}
GUEST = {"X-API-Key": "sk-test-guest-key"}
ORPHAN = {"X-API-Key": "sk-test-orphan-key"}


def own_record(mid, uid="chuck", **kw):
    row = {"memory_id": mid, "user_id": uid, "type": "preference",
           "scope_tag": "global", "origin": "stated", "confidence": 0.9,
           "importance": "normal", "status": "active",
           "evidence_refs": [], "first_observed": "2026-12-01 00:00:00",
           "last_confirmed": "2026-12-01 00:00:00"}
    row.update(kw)
    return row


def own_mem(mid, text, uid="chuck"):
    return {"id": mid, "text": text, "user_id": uid,
            "created_at": "2026-12-01T00:00:00",
            "updated_at": "2026-12-01T00:00:00"}


# ---------------------------------------------------------------------------
print("auth model (same as /api/memory/search) — correct/project/explain")
for path, body in (("/api/memory/correct", {"memory_id": "abc12345xyz",
                                            "text": "t"}),
                   ("/api/memory/project", {}),
                   ("/api/memory/explain", {"memory_id": "abc12345xyz"})):
    r = client.post(path, json=body, headers={})
    check(f"{path}: missing key -> 403", r.status_code == 403,
          f"got {r.status_code}")
    r = client.post(path, json=body, headers={"X-API-Key": "sk-wrong"})
    check(f"{path}: invalid key -> 403", r.status_code == 403,
          f"got {r.status_code}")
    r = client.post(path, json=body, headers=ORPHAN)
    check(f"{path}: allowed-but-unmapped key -> 403", r.status_code == 403,
          f"got {r.status_code}")
_saved_key = main.SKILL_RUNNER_API_KEY
main.SKILL_RUNNER_API_KEY = ""
r = client.post("/api/memory/correct", json={"memory_id": "abc12345xyz",
                                             "text": "t"})
check("/api/memory/correct: no keys configured -> 503",
      r.status_code == 503, f"got {r.status_code}")
main.SKILL_RUNNER_API_KEY = _saved_key

# ---------------------------------------------------------------------------
print("locked scoping rule: a model-supplied user_id field is IGNORED")
RECORD_BY_ID.clear()
MEM0_BY_ID.clear()
UPDATED.clear()
RECORD_BY_ID["abc12345xyz"] = own_record("abc12345xyz", uid="chuck")
MEM0_BY_ID["abc12345xyz"] = own_mem("abc12345xyz", "old text")
r = client.post("/api/memory/correct", headers=CHUCK, json={
    "memory_id": "abc12345xyz", "text": "new text", "user_id": "dylan"})
check("body user_id=dylan ignored; caller key (chuck) decides scope",
      r.status_code == 200 and r.json().get("user_id") == "chuck"
      and r.json().get("corrected") is True, str(r.json()))
check("update applied under the resolved caller",
      UPDATED == [("abc12345xyz", "new text")], str(UPDATED))

print("correct: status -> HTTP mapping")
r = client.post("/api/memory/correct", headers=CHUCK,
                json={"memory_id": "zz99999zzz", "text": "x"})
check("unknown memory -> 404", r.status_code == 404, f"got {r.status_code}")
RECORD_BY_ID["abc12345xyz"] = own_record("abc12345xyz", uid="dylan")
r = client.post("/api/memory/correct", headers=CHUCK,
                json={"memory_id": "abc12345xyz", "text": "x"})
check("foreign-owned memory -> 403", r.status_code == 403,
      f"got {r.status_code}")
RECORD_BY_ID["abc12345xyz"] = own_record("abc12345xyz", uid="chuck")
r = client.post("/api/memory/correct", headers=CHUCK,
                json={"memory_id": "abc12345xyz",
                      "text": "api_key=sk-1234567890abcdef"})
check("secret-like text -> 400 (secret filter)", r.status_code == 400,
      f"got {r.status_code}")
r = client.post("/api/memory/correct", headers=CHUCK,
                json={"memory_id": "abc12345xyz", "text": ""})
check("empty text -> 400", r.status_code == 400, f"got {r.status_code}")
_saved_update = interface.update_memory
interface.update_memory = lambda mid, text: False
r = client.post("/api/memory/correct", headers=CHUCK,
                json={"memory_id": "abc12345xyz", "text": "fine text"})
check("backend update failure -> 502", r.status_code == 502,
      f"got {r.status_code}")
interface.update_memory = _saved_update

# ---------------------------------------------------------------------------
print("project endpoint: consent gate (real consent.check)")
SIDECAR.clear()
PROJECT_ROWS.clear()
r = client.post("/api/memory/project", json={}, headers=CHUCK)
check("chuck (enrolled) -> 200, available=false with reason when empty",
      r.status_code == 200 and r.json().get("available") is False
      and r.json().get("reason"), str(r.json()))
r = client.post("/api/memory/project", json={}, headers=SERVICE)
check("service principal -> 200 available=false + consent block",
      r.status_code == 200 and r.json().get("available") is False
      and r.json().get("consent"), str(r.json()))
r = client.post("/api/memory/project", json={}, headers=GUEST)
check("guest principal -> 200 available=false (never a project summary)",
      r.status_code == 200 and r.json().get("available") is False
      and "personal-enrolled" in (r.json().get("reason") or ""),
      str(r.json()))

print("project endpoint: happy path (sidecar + records passthrough)")
from datetime import datetime, timezone  # noqa: E402
_now = datetime.now(timezone.utc)
SIDECAR["chuck"] = {
    "user_id": "chuck", "week": "2026-W50",
    "generated_at": _now.isoformat(),
    "summary": "Weekly project summary (week 2026-W50): 2 card(s) touched.",
    "counts": {"kanban": 2, "sessions": 0, "git": 1},
    "evidence_refs": ["week:2026-W50", "kanban:11", "git:deadbeef"],
    "memory_ids": ["projabc123"],
}
PROJECT_ROWS.append(own_record("projabc123", uid="chuck", type="project",
                               scope_tag="project",
                               evidence_refs=["week:2026-W50"]))
r = client.post("/api/memory/project", json={}, headers=CHUCK)
body = r.json()
check("chuck -> available=true with summary + week + refs",
      r.status_code == 200 and body.get("available") is True
      and body.get("week") == "2026-W50"
      and "git:deadbeef" in body.get("evidence_refs", []), str(body))
check("project record rows returned (text-free)",
      body.get("records_total") == 1
      and body["records"][0]["type"] == "project", str(body.get("records")))
r = client.post("/api/memory/project", json={}, headers=SERVICE)
check("service still gets no summary even when chuck's exists",
      r.json().get("available") is False and not r.json().get("summary"))

# ---------------------------------------------------------------------------
print("explain endpoint: real evidence refs, scoped")
RECORD_BY_ID.clear()
MEM0_BY_ID.clear()
RECORD_BY_ID["expabc1234"] = own_record(
    "expabc1234", uid="chuck", type="lesson", origin="inferred",
    confidence=0.5,
    evidence_refs=["memory:owndef5678", "week:2026-W50", "bogus:1"])
MEM0_BY_ID["expabc1234"] = own_mem("expabc1234", "Lesson: prefer small diffs")
MEM0_BY_ID["owndef5678"] = own_mem("owndef5678", "user said: keep diffs small")
r = client.post("/api/memory/explain", headers=CHUCK,
                json={"memory_id": "expabc1234"})
body = r.json()
check("200 + found + text", r.status_code == 200 and body.get("found") is True
      and body.get("text") == "Lesson: prefer small diffs", str(body))
check("record metadata returned",
      (body.get("record") or {}).get("type") == "lesson"
      and (body.get("record") or {}).get("origin") == "inferred")
check("evidence refs returned verbatim (no placeholders)",
      body.get("evidence_refs") == ["memory:owndef5678", "week:2026-W50",
                                    "bogus:1"], str(body.get("evidence_refs")))
ev = {e.get("ref"): e for e in body.get("evidence", [])}
check("memory ref resolved to the real stored text",
      ev.get("memory:owndef5678", {}).get("resolved") is True
      and ev["memory:owndef5678"].get("text") == "user said: keep diffs small",
      str(ev.get("memory:owndef5678")))
check("week ref validated", ev.get("week:2026-W50", {}).get("resolved") is True)
check("unknown kind reported as unresolved (never fabricated)",
      ev.get("bogus:1", {}).get("resolved") is False
      and "unknown evidence kind" in (ev.get("bogus:1", {}).get("detail") or ""))

r = client.post("/api/memory/explain", headers=CHUCK,
                json={"memory_id": "zz99999zzz"})
check("unknown memory -> 404", r.status_code == 404, f"got {r.status_code}")
RECORD_BY_ID["expabc1234"] = own_record("expabc1234", uid="dylan")
r = client.post("/api/memory/explain", headers=CHUCK,
                json={"memory_id": "expabc1234"})
check("foreign memory -> 403 (no cross-user evidence)",
      r.status_code == 403, f"got {r.status_code}")
RECORD_BY_ID["expabc1234"] = own_record("expabc1234", uid="chuck")
r = client.post("/api/memory/explain", headers=SERVICE,
                json={"memory_id": "expabc1234"})
check("service principal -> 403 (unmapped-key path rejects earlier; "
      "if resolved, scope check still applies)",
      r.status_code in (403,), f"got {r.status_code}")
r = client.post("/api/memory/explain", headers=CHUCK, json={})
check("missing memory_id -> 422 (pydantic)", r.status_code == 422,
      f"got {r.status_code}")

print()
print(f"{PASS} passed, {FAIL} failed")
if FAILURES:
    print("Failures:")
    for f in FAILURES:
        print(f"  - {f}")
    sys.exit(1)
print("RESULT: ALL PASS")