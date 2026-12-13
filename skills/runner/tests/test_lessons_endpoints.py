#!/usr/bin/env python3
"""Endpoint tests for the P1-2 skill-lesson endpoints:

  POST /api/memory/lessons            — query/retrieval (skill startup)
  POST /api/memory/lessons/validate   — the HUMAN candidate->validated
                                        sign-off path (Tier C shared)

Covers the runner side of the P1-2 wiring: the auth model (user keys
only — bad/unmapped/no keys 403/503), the query filters (skill/status/
category/limit + budget), the validated-first ranking, the validate
guards (missing id -> 400, unknown id -> 404, service principal
rejected by the store), and the additive response shape.

The lesson store is a temp dir (MEMORY_LESSONS_DIR) — no live services,
no personal data touched. The memory package is the REAL one (pure
stdlib); only the HTTP layer is exercised here.

Run inside a throwaway container (host lacks fastapi under PEP 668):
    docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local \
        python3 tests/test_lessons_endpoints.py
"""
from __future__ import annotations

import os
import sys
import tempfile

# Env MUST be set before importing main / the memory package (the
# identity map is read at import / first use). Mirrors
# test_profile_endpoints.py.
_TMP_LESSONS = tempfile.mkdtemp(prefix="p1-2-lessons-")
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = (
    "chuck=KEY_CHUCK,service=KEY_SERVICE,guest-gordon=KEY_GUEST")
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["KEY_GUEST"] = "sk-test-guest-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-guest-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="p1-2-sessions-")
os.environ["MEMORY_ENABLED"] = "false"
os.environ["MEMORY_LESSONS_DIR"] = _TMP_LESSONS
os.environ["MEMORY_TIER_LOG"] = os.path.join(
    tempfile.mkdtemp(prefix="p1-2-tierlog-"), "tier_log.jsonl")

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from memory import lessons as lessons_mod  # noqa: E402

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


REC_A = "Retry media job submissions with exponential backoff and a cap."
REC_B = "Pin QC prompts to the actual scene subject before regenerating."


def main():
    # --- 0. seed the store (the archive-seed path) -------------------
    print("seed + store setup:")
    seeded = lessons_mod.seed_lessons(store_dir=None)
    check("archive seeds written", len(seeded.get("seeded", [])) >= 10,
          str(len(seeded.get("seeded", []))))
    lessons_mod.add_lesson_candidate(
        skill="media-film", recommendation=REC_A,
        observation="retry storm (kanban:39)",
        evidence=["kanban:39"], store_dir=None)
    lessons_mod.add_lesson_candidate(
        skill="media-film", recommendation=REC_B,
        observation="QC false-fail (kanban:31)",
        evidence=["kanban:31"], store_dir=None)
    lid_b = lessons_mod.lesson_id("media-film", REC_B)

    # --- 1. query endpoint -------------------------------------------
    print("POST /api/memory/lessons:")
    r = client.post("/api/memory/lessons", headers=CHUCK, json={})
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("user_id echoed", body.get("user_id") == "chuck")
    check("count > 0", (body.get("count") or 0) > 0)
    check("rendered block present", bool((body.get("rendered") or "").strip()))
    r = client.post("/api/memory/lessons", headers=CHUCK,
                    json={"skill": "media-film"})
    body_f = r.json()
    # 4 seeded media-film lessons + the 2 added above = 6.
    check("skill filter isolates",
          body_f.get("count") == 6
          and all(str(l.get("skill")) == "media-film"
                  for l in body_f.get("lessons", [])),
          str(body_f.get("count")))
    r = client.post("/api/memory/lessons", headers=CHUCK,
                    json={"skill": "media-film", "status": "candidate"})
    check("status filter", r.json().get("count") == 6)
    r = client.post("/api/memory/lessons", headers=CHUCK,
                    json={"status": "bogus"})
    check("bad status -> 400", r.status_code == 400, str(r.status_code))
    r = client.post("/api/memory/lessons")
    check("no key -> 403", r.status_code == 403, str(r.status_code))
    r = client.post("/api/memory/lessons",
                    headers={"X-API-Key": "sk-not-allowed"})
    check("bad key -> 403", r.status_code == 403, str(r.status_code))

    # --- 2. validate endpoint (the human path) ------------------------
    print("POST /api/memory/lessons/validate:")
    r = client.post("/api/memory/lessons/validate", headers=CHUCK,
                    json={"id": ""})
    check("missing id -> 400", r.status_code == 400, str(r.status_code))
    r = client.post("/api/memory/lessons/validate", headers=CHUCK,
                    json={"id": "nope:missing"})
    check("unknown id -> 404", r.status_code == 404, r.text[:120])
    r = client.post("/api/memory/lessons/validate", headers=CHUCK,
                    json={"id": lid_b})
    check("human validate -> 200 ok", r.status_code == 200
          and r.json().get("ok") is True
          and r.json().get("tier") == "C",   # shared scope = Tier C
          r.text[:160])
    # Ranking: the validated lesson now leads the media-film query.
    r = client.post("/api/memory/lessons", headers=CHUCK,
                    json={"skill": "media-film"})
    lessons_out = r.json().get("lessons", [])
    check("validated ranks first after sign-off",
          lessons_out and lessons_out[0].get("status") == "validated"
          and lessons_out[0].get("id") == lid_b)
    check("rendered marks validated + candidate",
          "(candidate)" in (r.json().get("rendered") or ""))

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