#!/usr/bin/env python3
"""Endpoint tests for POST /api/memory/capture (Phase M6 write path).

The litellm capture callback (litellm/homelab_memory_capture.py) forwards
(user, assistant) turns here for enrolled identities; this suite covers
the runner side: auth model (same as /api/memory/remember), turn
validation, the consent choke point (service principal denied for real),
medical fail-closed (real is_medical_text), and the extraction handoff
(stubbed learn_from_turn — asserts prompt/source/importance/messages
normalization).

Run inside the container (host lacks fastapi under PEP 668):
    docker exec -w /app/skills/runner skill-runner \
        python3 tests/test_memory_capture_endpoint.py
(or on a host with a venv: pip install fastapi httpx)
"""
from __future__ import annotations

import os
import sys
import tempfile

# Env MUST be set before importing main (identity resolver + modules read
# it at import / first use). Mirrors test_jobs_endpoint.py.
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = "chuck=KEY_CHUCK,service=KEY_SERVICE"
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-orphan-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="capture-e2e-")
os.environ["MEMORY_ENABLED"] = "false"

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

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


# --- learn_from_turn stub (records calls; preset return) -------------------
CALLS = []
RETURNS = [["mem-1", "mem-2"]]
_real_lft = main.interface.learn_from_turn


def fake_lft(user_id, messages, **kwargs):
    CALLS.append({"user_id": user_id, "messages": messages, **kwargs})
    return list(RETURNS[0]) if RETURNS else []


main.interface.learn_from_turn = fake_lft

CHUCK = {"X-API-Key": "sk-test-chuck-key"}
SERVICE = {"X-API-Key": "sk-test-service-key"}
ORPHAN = {"X-API-Key": "sk-test-orphan-key"}

TURN = {"messages": [
    {"role": "system", "content": "you are a helpful assistant"},
    {"role": "user", "content": "  I just adopted a second dog, a corgi named Biscuit  "},
    {"role": "assistant", "content": "Biscuit sounds lovely!"},
], "model": "matrix-copywriter"}


def post(body, headers=CHUCK):
    return client.post("/api/memory/capture", json=body, headers=headers)


# ---------------------------------------------------------------------------
print("auth model (same as /api/memory/remember)")
r = post(TURN, headers={})
check("missing key -> 403", r.status_code == 403, f"got {r.status_code}")
r = post(TURN, headers={"X-API-Key": "sk-wrong"})
check("invalid key -> 403", r.status_code == 403, f"got {r.status_code}")
r = post(TURN, headers=ORPHAN)
check("allowed-but-unmapped key -> 403", r.status_code == 403, f"got {r.status_code}")
_saved_key = main.SKILL_RUNNER_API_KEY
main.SKILL_RUNNER_API_KEY = ""
r = post(TURN)
check("no keys configured -> 503", r.status_code == 503, f"got {r.status_code}")
main.SKILL_RUNNER_API_KEY = _saved_key

# ---------------------------------------------------------------------------
print("turn validation")
r = post({"messages": [{"role": "assistant", "content": "hi"}]})
check("assistant-only -> 400", r.status_code == 400, f"got {r.status_code}")
r = post({"messages": [{"role": "user", "content": "   "}]})
check("blank user content -> 400", r.status_code == 400, f"got {r.status_code}")
r = post({"messages": [{"role": "user", "content": 123}]})
check("non-str content -> 400", r.status_code == 400, f"got {r.status_code}")
r = post({"messages": {"role": "user"}})
check("messages not a list -> 422", r.status_code == 422, f"got {r.status_code}")
r = post({"messages": [{"role": "user", "content": "u" * 8001}]})
check("oversized turn (>8000) -> 400", r.status_code == 400, f"got {r.status_code}")

# ---------------------------------------------------------------------------
print("happy path (enrolled chuck, durable fact)")
CALLS.clear()
RETURNS[0] = ["mem-1", "mem-2"]
r = post(TURN)
check("200", r.status_code == 200, f"got {r.status_code}")
body = r.json()
check("stored=2 + ids", body.get("stored") == 2 and body.get("memory_ids") == ["mem-1", "mem-2"],
      str(body))
check("scope=private, skipped=None",
      body.get("scope") == "private" and body.get("skipped") is None, str(body))
check("learn_from_turn called once", len(CALLS) == 1, f"{len(CALLS)} calls")
if CALLS:
    c = CALLS[0]
    check("user_id=chuck", c["user_id"] == "chuck", str(c["user_id"]))
    check("system message filtered, text stripped",
          c["messages"] == [
              {"role": "user", "content": "I just adopted a second dog, a corgi named Biscuit"},
              {"role": "assistant", "content": "Biscuit sounds lovely!"}],
          str(c["messages"]))
    check("source default litellm_capture", c.get("source") == "litellm_capture",
          str(c.get("source")))
    check("importance normal", c.get("importance") == "normal", str(c.get("importance")))
    check("capture prompt used (not the remember prompt)",
          c.get("prompt") == main.CAPTURE_EXTRACT_PROMPT
          and c.get("prompt") != main.REMEMBER_EXTRACT_PROMPT)

print("source override + silence-is-success")
CALLS.clear()
RETURNS[0] = []
r = post({**TURN, "source": "pi_chat"})
check("200 with stored=0, skipped=None (extraction silence is normal)",
      r.status_code == 200 and r.json().get("stored") == 0
      and r.json().get("skipped") is None, str(r.json()))
check("source override honored", CALLS and CALLS[0].get("source") == "pi_chat",
      str(CALLS[0].get("source") if CALLS else None))

# ---------------------------------------------------------------------------
print("consent choke point (real consent.check)")
CALLS.clear()
r = post(TURN, headers=SERVICE)
check("service principal -> 200 skipped=consent",
      r.status_code == 200 and r.json().get("skipped") == "consent", str(r.json()))
check("service principal: no extraction attempted", len(CALLS) == 0, f"{len(CALLS)} calls")
check("denial reason recorded",
      "non-personal" in (r.json().get("reason") or ""), str(r.json().get("reason")))

print("medical fail-closed (real is_medical_text)")
CALLS.clear()
r = post({"messages": [
    {"role": "user", "content": "the doctor wrote me a new prescription after my blood work"},
    {"role": "assistant", "content": "hope you feel better"}]})
check("user-side medical -> skipped=medical",
      r.status_code == 200 and r.json().get("skipped") == "medical", str(r.json()))
check("user-side medical: no extraction attempted", len(CALLS) == 0)
r = post({"messages": [
    {"role": "user", "content": "how was the lake trip last weekend"},
    {"role": "assistant", "content": "great — glad the diagnosis worry lifted"}]})
check("assistant-side medical -> skipped=medical",
      r.status_code == 200 and r.json().get("skipped") == "medical", str(r.json()))
check("assistant-side medical: no extraction attempted", len(CALLS) == 0)

# ---------------------------------------------------------------------------
main.interface.learn_from_turn = _real_lft
print(f"\n{PASS} passed, {FAIL} failed")
if FAILURES:
    print("Failures:")
    for f in FAILURES:
        print(f"  - {f}")
    sys.exit(1)
print("RESULT: ALL PASS")