#!/usr/bin/env python3
"""Endpoint tests for the P1-1 profile endpoints:

  POST /api/memory/profile               — two-layer view (core + steering)
  POST /api/memory/profile/bullet        — the human add path (add_bullet)
  POST /api/memory/profile/core/approve  — core-section sign-off

Covers the runner side of the P1-1 wiring: the auth model (user keys
only — reads soft-deny to available=false + a consent block per the
shipped M3/project contract; writes hard-deny with 403; bad/unmapped/
no keys 403), the add path validation
(kind/scope/text/field guards, consent gate), the steer rule entering
ONLY through the human path, the core approve guard (no section -> 404),
and the additive response shape of the profile read (core/core_rendered/
steering present; bullets unchanged).

The profile store is a temp dir (MEMORY_PROFILE_DIR) — no live services,
no personal data touched. The memory package is the REAL one (pure
stdlib); only the HTTP layer is exercised here.

Run inside a throwaway container (host lacks fastapi under PEP 668):
    docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local \
        python3 tests/test_profile_endpoints.py
"""
from __future__ import annotations

import os
import sys
import tempfile

# Env MUST be set before importing main / the memory package (the
# profile dir + identity map are read at import / first use). Mirrors
# test_memory_tools_endpoint.py.
_TMP_PROFILE = tempfile.mkdtemp(prefix="p1-1-profile-")
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = (
    "chuck=KEY_CHUCK,service=KEY_SERVICE,guest-gordon=KEY_GUEST")
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["KEY_GUEST"] = "sk-test-guest-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-guest-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="p1-1-sessions-")
os.environ["MEMORY_ENABLED"] = "false"
os.environ["MEMORY_PROFILE_ENABLED"] = "true"
os.environ["MEMORY_PROFILE_DIR"] = _TMP_PROFILE
os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "true"

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from memory import profile as profile_mod  # noqa: E402

# No `with` block -> lifespan does not run -> no real MySQL/mem0 init.
client = TestClient(main.app)

CHUCK = {"X-API-Key": "sk-test-chuck-key"}
SERVICE = {"X-API-Key": "sk-test-service-key"}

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


def main():
    # --- 1. profile read: two-layer response shape -----------------
    print("POST /api/memory/profile (two-layer view):")
    r = client.post("/api/memory/profile", headers=CHUCK)
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("available", body.get("available") is True)
    check("core key present (additive)", "core" in body)
    check("core_rendered key present (additive)", "core_rendered" in body)
    check("steering key present (additive)", "steering" in body)
    check("bullets still present", "bullets" in body and "sections" in body)
    # Service principal on a READ: the shipped M3 contract (same
    # posture as /api/memory/project — see test_memory_tools_endpoint.py)
    # is a SOFT denial: 200 + available=false + consent block, never
    # another user's bullets. Hard 403 is for bad/unmapped/no keys and
    # for the WRITE paths (bullet add / core approve below).
    r = client.post("/api/memory/profile", headers=SERVICE)
    body_s = r.json()
    check("service key -> 200 available=false + consent block (never a profile)",
          r.status_code == 200 and body_s.get("available") is False
          and bool(body_s.get("consent")) and not (body_s.get("bullets") or {}),
          f"{r.status_code} {str(body_s)[:120]}")
    r = client.post("/api/memory/profile")
    check("no key -> 403", r.status_code == 403, str(r.status_code))

    # --- 2. human add path: preference bullet -----------------------
    print("POST /api/memory/profile/bullet (human add path):")
    r = client.post("/api/memory/profile/bullet", headers=CHUCK, json={
        "field": "pref-brief-replies",
        "text": "prefers brief, direct answers in chat",
        "kind": "preference",
    })
    check("valid add -> 200 + added", r.status_code == 200
          and r.json().get("added") is True, r.text[:200])
    r = client.post("/api/memory/profile/bullet", headers=CHUCK, json={
        "field": "steer-goal-conflict",
        "text": "if a request contradicts docs/org/goals.md, surface a "
                "one-paragraph heads-up with a better path, then defer",
        "kind": "steer",
        "domain": "goal-conflicts",
        "triggers": ["big-bang rewrite"],
    })
    check("steer add (Tier C human path) -> 200", r.status_code == 200
          and r.json().get("added") is True, r.text[:200])
    doc = profile_mod.load_profile("chuck")
    check("steer rule persisted with kind/domain",
          (doc["bullets"].get("steer-goal-conflict") or {}).get("kind")
          == "steer"
          and (doc["bullets"].get("steer-goal-conflict") or {}).get("domain")
          == "goal-conflicts")
    r = client.post("/api/memory/profile", headers=CHUCK)
    check("steering block in the read response",
          "steer-goal-conflict" in (r.json().get("steering") or {}))

    # --- 3. validation guards ---------------------------------------
    print("validation guards:")
    r = client.post("/api/memory/profile/bullet", headers=CHUCK, json={
        "field": "x", "text": "too short"})
    check("short text -> 400", r.status_code == 400, r.text[:120])
    r = client.post("/api/memory/profile/bullet", headers=CHUCK, json={
        "field": "y", "text": "z" * 30, "kind": "whatever"})
    check("bad kind -> 400", r.status_code == 400, r.text[:120])
    r = client.post("/api/memory/profile/bullet", headers=CHUCK, json={
        "field": "z", "text": "z" * 30, "scope": "medical"})
    check("medical scope -> 400 (fail-closed)", r.status_code == 400,
          r.text[:120])
    r = client.post("/api/memory/profile/bullet", headers=SERVICE, json={
        "field": "w", "text": "w" * 30})
    check("service key -> 403", r.status_code == 403, str(r.status_code))

    # --- 4. core approve guard --------------------------------------
    print("POST /api/memory/profile/core/approve:")
    r = client.post("/api/memory/profile/core/approve", headers=CHUCK,
                    json={"section": "identity"})
    check("no core section yet -> 404", r.status_code == 404, r.text[:120])
    # Draft a core section in-process (what the weekly pass does), then
    # approve it through the endpoint.
    doc = profile_mod.load_profile("chuck")
    profile_mod.draft_core_sections(doc)
    profile_mod.save_profile(doc)
    r = client.post("/api/memory/profile", headers=CHUCK)
    check("core drafted -> core_rendered non-empty",
          bool((r.json().get("core_rendered") or "").strip()),
          str(r.json().get("core"))[:120])
    r = client.post("/api/memory/profile/core/approve", headers=CHUCK,
                    json={"section": "identity"})
    check("unknown-to-core section -> 400/404 (no silent approve)",
          r.status_code in (400, 404), r.text[:120])
    drafted = sorted((doc.get("core") or {}).keys())
    if drafted:
        r = client.post("/api/memory/profile/core/approve", headers=CHUCK,
                        json={"section": drafted[0]})
        check("approve drafted section -> 200", r.status_code == 200
              and r.json().get("approved") is True, r.text[:160])
        doc2 = profile_mod.load_profile("chuck")
        check("approved status persisted",
              (doc2["core"].get(drafted[0]) or {}).get("status") == "approved")
        r = client.post("/api/memory/profile/core/approve", headers=SERVICE,
                        json={"section": drafted[0]})
        check("service key -> 403 on approve", r.status_code == 403,
              str(r.status_code))

    # --- 5. revert still works on human-added bullets ---------------
    print("revert of a human-added bullet:")
    r = client.post("/api/memory/profile/revert", headers=CHUCK,
                    json={"field": "pref-brief-replies"})
    check("revert -> 200 reverted", r.status_code == 200
          and r.json().get("reverted") is True, r.text[:160])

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
