#!/usr/bin/env python3
"""Endpoint tests for the P2-2 quality-gate endpoints:

  POST /api/quality-gates/evaluate      — score one output (pass/fail/blocked)
  GET  /api/quality-gates/rubrics       — the rubric registry (inspectability)
  POST /api/quality-gates/calibration   — P2-1 accept/reject cross-tab

Covers the runner side of the P2-2 wiring: the auth model (user keys
only — bad/unmapped/no key 403/503), the unknown-family 400, the
pass/fail/blocked verdicts over HTTP (including the critical privacy
block and the advisory judge never flipping a verdict), and the
calibration zero-with-note degrade (no kanban DB in the container).

The gate module is pure (no services, no writes); only the HTTP layer
and the auth model are exercised here.

Run inside a throwaway container (host lacks fastapi under PEP 668):
    docker run --rm -v "$PWD/skills/runner:/app:ro" skill-runner:local \
        python3 tests/test_quality_gates_endpoints.py
"""
from __future__ import annotations

import os
import sys
import tempfile

# Env MUST be set before importing main (the identity map is read at
# import / first use). Mirrors test_lessons_endpoints.py.
os.environ["SKILL_RUNNER_LOG_DIR"] = "/tmp/sr-test-logs"
os.environ["MEMORY_USER_KEYS"] = (
    "chuck=KEY_CHUCK,service=KEY_SERVICE,guest-gordon=KEY_GUEST")
os.environ["KEY_CHUCK"] = "sk-test-chuck-key"
os.environ["KEY_SERVICE"] = "sk-test-service-key"
os.environ["KEY_GUEST"] = "sk-test-guest-key"
os.environ["SKILL_RUNNER_API_KEY"] = (
    "sk-test-chuck-key,sk-test-service-key,sk-test-guest-key")
os.environ["MEMORY_ADMIN_API_KEY"] = "sk-test-admin-key"
os.environ["SESSIONS_DATA_ROOT"] = tempfile.mkdtemp(prefix="p2-2-sessions-")
os.environ["MEMORY_ENABLED"] = "false"
os.environ["MEMORY_LESSONS_DIR"] = tempfile.mkdtemp(prefix="p2-2-lessons-")
os.environ["MEMORY_TIER_LOG"] = os.path.join(
    tempfile.mkdtemp(prefix="p2-2-tierlog-"), "tier_log.jsonl")

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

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


COMIC_GOOD = (
    '{"title": "The Long Commute", "panels": ['
    '{"script": "A tired commuter boards a rain-streaked night train, '
    'clutching a paper map that is somehow still printed in 2019.", '
    '"art": "wide shot, blue platform light, reflections on wet glass"}, '
    '{"script": "The seat across the aisle is empty but a half-read '
    'newspaper rests on it as if someone just left.", '
    '"art": "medium shot, warm interior contrast against the blue"}]}')

# The fake secret fixture used across the repo's own tests — pattern-
# match material, not a real value.
FAKE_SECRET = "sk-abcDEF1234567890XYZ"


def main():
    # --- 1. rubrics listing ------------------------------------------
    print("GET /api/quality-gates/rubrics:")
    r = client.get("/api/quality-gates/rubrics", headers=CHUCK)
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("user_id echoed", body.get("user_id") == "chuck")
    families = {entry.get("family") for entry in body.get("rubrics", [])}
    check("six families listed",
          families == {"song", "comic", "infographic", "presentation",
                       "research_brief", "video"}, str(sorted(families)))
    check("each rubric carries a version + judge criteria",
          all(entry.get("version") and entry.get("judge_criteria")
              for entry in body.get("rubrics", [])))
    r = client.get("/api/quality-gates/rubrics")
    check("no key -> 403", r.status_code == 403, str(r.status_code))
    r = client.get("/api/quality-gates/rubrics",
                   headers={"X-API-Key": "sk-not-allowed"})
    check("bad key -> 403", r.status_code == 403, str(r.status_code))

    # --- 2. evaluate endpoint ----------------------------------------
    print("POST /api/quality-gates/evaluate:")
    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "comic", "output": COMIC_GOOD})
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("good comic -> pass", body.get("verdict") == "pass",
          str(body.get("verdict")))
    check("score 1.0 on pass", body.get("score") == 1.0)
    check("judge advisory recorded",
          body.get("judge", {}).get("advisory") is True
          and body.get("judge", {}).get("affects_verdict") is False)

    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "comic",
                          "output": '{"panels": [{"script": "short"}]}'})
    body = r.json()
    check("short comic -> fail", body.get("verdict") == "fail",
          str(body.get("verdict")))
    check("weak spots flagged", bool(body.get("weak_spots")))

    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "comic", "output": "not json at all"})
    body = r.json()
    check("broken JSON -> blocked", body.get("verdict") == "blocked",
          str(body.get("verdict")))
    check("functional critical listed",
          any(c.get("critical") == "functional"
              for c in body.get("critical_failures", [])))

    # Secret embedded INSIDE the JSON: the format checks still pass, so
    # ONLY the privacy critical can fire — a clean single-cause block.
    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "comic",
                          "output": COMIC_GOOD.replace(
                              "The Long Commute",
                              f"The Long Commute {FAKE_SECRET}")})
    body = r.json()
    check("secret in output -> blocked (privacy)",
          body.get("verdict") == "blocked", str(body.get("verdict")))
    check("privacy critical listed",
          any(c.get("critical") == "privacy"
              for c in body.get("critical_failures", [])))
    check("format checks still pass under the privacy block",
          all(c.get("ok") for c in body.get("checks", [])
              if c.get("type") in ("json_valid", "json_has_keys")))

    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "podcast", "output": "anything"})
    check("unknown family -> 400", r.status_code == 400, str(r.status_code))

    r = client.post("/api/quality-gates/evaluate",
                    json={"family": "comic", "output": COMIC_GOOD})
    check("no key -> 403", r.status_code == 403, str(r.status_code))
    r = client.post("/api/quality-gates/evaluate",
                    headers={"X-API-Key": "sk-not-allowed"},
                    json={"family": "comic", "output": COMIC_GOOD})
    check("bad key -> 403", r.status_code == 403, str(r.status_code))

    # --- 3. advisory judge never flips a verdict ----------------------
    print("advisory judge:")
    r = client.post("/api/quality-gates/evaluate", headers=CHUCK,
                    json={"family": "comic", "output": "not json at all",
                          "judge_result": "PASS — beautiful storyboard"})
    body = r.json()
    check("glowing judge cannot unblock a critical failure",
          body.get("verdict") == "blocked")
    check("judge result recorded verbatim",
          body.get("judge", {}).get("result") == "PASS — beautiful storyboard")

    # --- 4. calibration endpoint (zero-with-note degrade) -------------
    print("POST /api/quality-gates/calibration:")
    r = client.post("/api/quality-gates/calibration", headers=CHUCK,
                    json={})
    check("chuck key -> 200", r.status_code == 200, str(r.status_code))
    body = r.json()
    check("zero gate history rows", body.get("gate_history_rows") == 0)
    check("zero-with-note present", "zero-with-note" in body.get("note", ""))
    check("cross-tab degrades cleanly",
          body.get("cross_tab", {}).get("gate_runs") == 0)
    r = client.post("/api/quality-gates/calibration", headers=CHUCK,
                    json={"history": [{"verdict": "pass",
                                       "outcome": "accepted"}]})
    body = r.json()
    check("supplied history cross-tabs",
          body.get("cross_tab", {}).get("agreement") == 1,
          str(body.get("cross_tab")))
    r = client.post("/api/quality-gates/calibration")
    check("no key -> 403", r.status_code == 403, str(r.status_code))

    print(f"\nRESULT: {'ALL PASS' if FAIL == 0 else 'FAILURES'} "
          f"({PASS} passed, {FAIL} failed)")
    if FAILURES:
        print("failed:", ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())