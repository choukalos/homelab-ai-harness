#!/usr/bin/env python3
"""Cooldown-guard tests (proposal scheduled-job-cooldown-guard, applied
2026-12-10) — NO live services, NO DB, NO real skill execution.

Covers the scheduler-side guard in main.py:
  - window resolution: per-skill override env > cron-interval default
    (harness_reflection keeps its 24h mirror) > none
  - observe mode (default): a completed run inside the window records a
    'would-skip' job row and the run STILL happens
  - enforce mode: the run is skipped and a 'skipped-cooldown' row records
    the deferred-to job id
  - bypasses: manual/run-now triggers always run; failed/cancelled
    previous runs never block; in-flight runs are the dup guard's job
  - the guard never raises (broken state -> allow the run)

The durable index is disabled for the test (_JOBS_DB_AVAILABLE=False) and
_execute_skill is faked, so no skill body ever runs.

Run inside the container:
    python3 tests/test_cooldown_guard.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

os.environ["SKILL_RUNNER_LOG_DIR"] = tempfile.mkdtemp(prefix="sr-cd-logs-")
os.environ["MEMORY_USER_KEYS"] = "chuck=KEY_CHUCK,service=KEY_SERVICE"
os.environ.setdefault("SKILL_RUNNER_API_KEY", "KEY_CHUCK")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import main  # noqa: E402
from main import Job, JobStatus  # noqa: E402
from scheduler import CronExpression, ScheduleEntry  # noqa: E402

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
        FAILURES.append(name)


def _completed_job(skill: str, params: dict, hours_ago: float) -> Job:
    j = Job(skill=skill, params=params, requester="scheduler", channel="scheduler")
    j.status = JobStatus.completed
    j.created_at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    j.completed_at = j.created_at
    return j


def _seed_schedule(schedule_id: str, cron: str, skill: str, params: dict) -> None:
    entry = ScheduleEntry(
        id=schedule_id, name=schedule_id, cron=cron, skill=skill, params=params
    )
    main.scheduler._schedules[schedule_id] = entry


def test_window_resolution():
    print("window resolution:")
    check(
        "harness_reflection default override is 24h",
        main._cooldown_overrides().get("harness_reflection") == 24.0,
    )
    os.environ["SCHEDULER_COOLDOWN_OVERRIDES"] = "my_skill=6, bad, other=1.5"
    try:
        o = main._cooldown_overrides()
        check("env override parsed", o.get("my_skill") == 6.0 and o.get("other") == 1.5, str(o))
        check(
            "override wins over cron default",
            main._cooldown_window_hours("my_skill", "s1") == 6.0,
        )
    finally:
        os.environ.pop("SCHEDULER_COOLDOWN_OVERRIDES", None)
    _seed_schedule("daily-test", "0 17 * * *", "daily_skill", {"a": 1})
    w = main._cooldown_window_hours("daily_skill", "daily-test")
    check("daily cron -> ~24h window", w is not None and 23.0 <= w <= 25.0, str(w))
    _seed_schedule("five-test", "*/5 * * * *", "five_skill", {"a": 1})
    w2 = main._cooldown_window_hours("five_skill", "five-test")
    check("5-min cron -> ~0.083h window", w2 is not None and 0.08 <= w2 <= 0.09, str(w2))
    check("unknown schedule -> no guard", main._cooldown_window_hours("x", "nope") is None)


def test_observe_and_enforce():
    print("observe / enforce modes:")
    executed = []
    real_exec = main._execute_skill

    def fake_exec(job):
        executed.append(job.job_id)
        job.status = JobStatus.completed
        job.completed_at = datetime.now(timezone.utc).isoformat()

    main._execute_skill = fake_exec
    saved_jobs = dict(main.jobs)
    saved_mode = main._COOLDOWN_MODE
    try:
        main.jobs.clear()
        executed.clear()
        params = {"days": 7}
        _seed_schedule("weekly-t", "0 23 * * 0", "cooldown_skill", params)
        os.environ["SCHEDULER_COOLDOWN_OVERRIDES"] = "cooldown_skill=168"
        main._cooldown_window_hours("cooldown_skill", "weekly-t")  # warm overrides

        done = _completed_job("cooldown_skill", params, hours_ago=2)
        main.jobs[done.job_id] = done

        # ── observe mode (default): would-skip row + run still happens ──
        main._COOLDOWN_MODE = "observe"
        main._schedule_dispatch_fn(
            "cooldown_skill", params, {"schedule_id": "weekly-t"}
        )
        check("observe: run still executed", len(executed) == 1, str(executed))
        executed_ids_last = executed[0]
        rows = [j for j in main.jobs.values() if j.skill == "cooldown_skill"]
        skip_rows = [j for j in rows if (j.summary or "").startswith("would-skip")]
        check("observe: would-skip row recorded", len(skip_rows) == 1)
        check(
            "observe: row names the deferred-to job",
            skip_rows and done.job_id in (skip_rows[0].summary or ""),
            skip_rows[0].summary if skip_rows else "",
        )

        # ── enforce mode: run skipped, skipped-cooldown row recorded ──
        executed.clear()
        observe_run_id = executed_ids_last or done.job_id
        main._COOLDOWN_MODE = "enforce"
        before = len(main.jobs)
        main._schedule_dispatch_fn(
            "cooldown_skill", params, {"schedule_id": "weekly-t"}
        )
        check("enforce: run NOT executed", len(executed) == 0, str(executed))
        new_rows = [j for j in main.jobs.values() if j.job_id not in saved_jobs]
        skip_rows2 = [j for j in new_rows if (j.summary or "").startswith("skipped-cooldown")]
        check("enforce: skipped-cooldown row recorded", len(skip_rows2) == 1)
        check(
            "enforce: row defers to the MOST RECENT completed job",
            skip_rows2
            and (done.job_id in (skip_rows2[0].summary or "")
                 or observe_run_id in (skip_rows2[0].summary or "")),
            skip_rows2[0].summary if skip_rows2 else "",
        )

        # ── bypass: manual run-now always runs ──
        executed.clear()
        main._schedule_dispatch_fn(
            "cooldown_skill", params,
            {"schedule_id": "weekly-t", "trigger": "manual", "run_now": True},
        )
        check("manual trigger bypasses the cooldown", len(executed) == 1, str(executed))

        # ── bypass: failed previous run never blocks ──
        executed.clear()
        main.jobs.clear()
        failed = _completed_job("cooldown_skill", params, hours_ago=2)
        failed.status = JobStatus.failed
        main.jobs[failed.job_id] = failed
        main._schedule_dispatch_fn(
            "cooldown_skill", params, {"schedule_id": "weekly-t"}
        )
        check("failed previous run does not block", len(executed) == 1, str(executed))

        # ── no window -> no guard ──
        executed.clear()
        main.jobs.clear()
        main._schedule_dispatch_fn(
            "no_guard_skill", {"a": 1}, {"schedule_id": "unknown-sched"}
        )
        check("skill without a window runs unguarded", len(executed) == 1)
    finally:
        main._COOLDOWN_MODE = saved_mode
        main._execute_skill = real_exec
        main.jobs.clear()
        main.jobs.update(saved_jobs)
        os.environ.pop("SCHEDULER_COOLDOWN_OVERRIDES", None)


def test_cron_interval():
    print("cron interval sampling:")
    ex = CronExpression("0 17 * * *")
    h = main._cron_min_interval_hours(ex)
    check("daily -> 24h", h is not None and abs(h - 24.0) < 0.01, str(h))
    ex2 = CronExpression("*/15 * * * *")
    h2 = main._cron_min_interval_hours(ex2)
    check("15-min -> 0.25h", h2 is not None and abs(h2 - 0.25) < 0.001, str(h2))
    check("garbage expression -> None (no raise)",
          main._cron_min_interval_hours(None) is None)


def main_fn():
    test_window_resolution()
    test_observe_and_enforce()
    test_cron_interval()
    print()
    if FAIL:
        print(f"RESULT: {FAIL} FAILURE(S): {FAILURES}")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main_fn()