#!/usr/bin/env python3
"""Host-side unit tests for skills/runner/execution_traces.py (P2-1).

Standalone runner (host has no pytest under PEP 668):

    python3 skills/runner/memory/tests/../../execution_traces_tests.py  # or:
    python3 tests/test_execution_traces.py

Covers: dir resolution (env NAMES only), job-trace shaping (terminal
filter, duration math, workflow flag, clipping), append/read round-trip
(newest-first, corrupt-row tolerance), the telemetry payload rule
(text-key stripping, count coercion, identity grammar), the summary
aggregation (per-status/per-skill counts, duration percentiles,
telemetry tool-failure counts), and fail-safe degradation (unwritable
dir -> {ok: False}, never raises).

Hermetic: EXECUTION_TRACES_DIR is a temp dir for every test.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", "skills", "runner"))
sys.path.insert(0, RUNNER_ROOT)

import execution_traces as et  # noqa: E402

ENV_KEYS = (
    "EXECUTION_TRACES_DIR", "MEMORY_PROFILE_DIR",
    "EXECUTION_TRACES_MAX_ROWS", "EXECUTION_TELEMETRY_MAX_ROWS",
    "EXECUTION_TRACE_SUMMARY_ROWS",
)


class FakeJob:
    """Duck-typed Job stand-in (attribute access only)."""

    def __init__(self, **kw):
        self.job_id = kw.get("job_id", "job-1")
        self.skill = kw.get("skill", "media_film")
        self.status = kw.get("status", "completed")
        self.user_id = kw.get("user_id", "chuck")
        self.run_id = kw.get("run_id", "run-1")
        self.channel = kw.get("channel", "chat")
        self.created_at = kw.get("created_at")
        self.completed_at = kw.get("completed_at")
        self.error = kw.get("error")
        self.artifact_path = kw.get("artifact_path")
        self.model_alias = kw.get("model_alias")
        self.tool_bundle = kw.get("tool_bundle")
        self.checkpoint = kw.get("checkpoint")
        self.dry_run = kw.get("dry_run", False)


class TracesTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        self.tmp = tempfile.mkdtemp(prefix="p2-1-traces-")
        os.environ["EXECUTION_TRACES_DIR"] = self.tmp
        for k in ("EXECUTION_TRACES_MAX_ROWS", "EXECUTION_TELEMETRY_MAX_ROWS",
                  "EXECUTION_TRACE_SUMMARY_ROWS"):
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _iso(days_ago: float = 0.0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


class TestDirResolution(TracesTestCase):
    def test_env_dir_wins(self):
        self.assertEqual(str(et.traces_dir()), self.tmp)

    def test_falls_back_to_profile_dir(self):
        os.environ.pop("EXECUTION_TRACES_DIR")
        os.environ["MEMORY_PROFILE_DIR"] = "/tmp/some-profile-dir"
        self.assertEqual(str(et.traces_dir()), "/tmp/some-profile-dir")

    def test_default_is_user_model(self):
        os.environ.pop("EXECUTION_TRACES_DIR")
        os.environ.pop("MEMORY_PROFILE_DIR", None)
        self.assertEqual(str(et.traces_dir()), "/home/chuck/data/user-model")


class TestJobTraceRows(TracesTestCase):
    def test_terminal_filter(self):
        for status in ("pending", "running", "awaiting_approval"):
            self.assertIsNone(et.job_trace_row(FakeJob(status=status)),
                              f"{status} must not trace")
        for status in et.TERMINAL_STATUSES:
            self.assertIsNotNone(et.job_trace_row(FakeJob(status=status)))

    def test_duration_math(self):
        job = FakeJob(created_at=_iso(0), completed_at=datetime.now(
            timezone.utc).isoformat())
        row = et.job_trace_row(job)
        self.assertIsInstance(row["duration_s"], float)
        self.assertGreaterEqual(row["duration_s"], 0.0)

    def test_workflow_flag(self):
        plain = et.job_trace_row(FakeJob())
        self.assertFalse(plain["workflow"])
        with_cp = et.job_trace_row(FakeJob(
            checkpoint={"stage": "assemble", "next_step": "qc"}))
        self.assertTrue(with_cp["workflow"])
        self.assertEqual(with_cp["checkpoint_stage"], "assemble")
        with_model = et.job_trace_row(FakeJob(model_alias="flux-dev"))
        self.assertTrue(with_model["workflow"])

    def test_clipping_and_error(self):
        job = FakeJob(error="x" * 900, artifact_path="/a" * 400)
        row = et.job_trace_row(job)
        self.assertLessEqual(len(row["error"]), 300)
        self.assertLessEqual(len(row["artifact_path"]), 500)

    def test_record_and_load_round_trip(self):
        res = et.record_job_terminal(FakeJob(job_id="job-rt-1"))
        self.assertTrue(res["ok"], str(res))
        et.record_job_terminal(FakeJob(job_id="job-rt-2", status="failed",
                                       error="boom"))
        rows = et.load_traces()
        ids = [r["job_id"] for r in rows]
        self.assertIn("job-rt-1", ids)
        self.assertIn("job-rt-2", ids)
        # Newest-first.
        self.assertEqual(ids[0], "job-rt-2")
        # File permissions: 0600 on the store file.
        mode = os.stat(et.traces_paths()["traces"]).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_corrupt_row_tolerated(self):
        et.record_job_terminal(FakeJob(job_id="job-good"))
        with open(et.traces_paths()["traces"], "a") as fh:
            fh.write("{not json at all\n")
        rows = et.load_traces()
        self.assertEqual([r["job_id"] for r in rows], ["job-good"])


class TestTelemetryPayload(TracesTestCase):
    def test_text_keys_stripped(self):
        res = et.record_telemetry({
            "event": "model_usage", "model": "matrix-coder",
            "identity": "chuck", "ok": True, "latency_ms": 123,
            "prompt_tokens": 100, "completion_tokens": 7,
            "messages": [{"role": "user", "content": "secret chat"}],
            "content": "assistant prose", "prompt": "the prompt",
            "transcript": "whole conversation",
        })
        self.assertTrue(res["ok"], str(res))
        rows = et.load_telemetry()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        for banned in ("messages", "content", "prompt", "transcript",
                       "text", "response", "input", "args"):
            self.assertNotIn(banned, row)
        self.assertEqual(row["latency_ms"], 123)
        self.assertEqual(row["prompt_tokens"], 100)

    def test_event_vocabulary(self):
        for ev in et.TELEMETRY_EVENTS:
            res = et.record_telemetry({"event": ev, "model": "m"})
            self.assertTrue(res["ok"], f"{ev}: {res}")
        # Out-of-vocabulary events are REJECTED at the sink (a client
        # error, never silently coerced).
        res = et.record_telemetry({"event": "not-a-real-event"})
        self.assertFalse(res["ok"], str(res))
        rows = et.load_telemetry()
        self.assertTrue(all(r["event"] in et.TELEMETRY_EVENTS for r in rows))

    def test_bad_counts_coerced(self):
        res = et.record_telemetry({"event": "tool_call", "latency_ms": "abc",
                                   "prompt_tokens": -5, "ok": False})
        self.assertTrue(res["ok"])
        row = et.load_telemetry()[0]
        self.assertNotIn("latency_ms", row)      # non-int dropped
        self.assertEqual(row["prompt_tokens"], 0)  # negative clamped
        self.assertIs(row["ok"], False)

    def test_identity_grammar(self):
        et.record_telemetry({"event": "model_usage", "identity": "chuck"})
        et.record_telemetry({"event": "model_usage",
                             "identity": "sk-live-SECRET-VALUE!!!"})
        rows = et.load_telemetry()
        idents = [r.get("identity") for r in rows]
        self.assertIn("chuck", idents)
        # A secret-shaped value fails the id grammar and is dropped.
        self.assertNotIn("sk-live-SECRET-VALUE!!!", idents)

    def test_empty_event_rejected(self):
        self.assertFalse(et.record_telemetry({})["ok"])
        self.assertFalse(et.record_telemetry(None)["ok"])

    def test_unwritable_dir_degrades(self):
        os.environ["EXECUTION_TRACES_DIR"] = "/proc/definitely-not-writable"
        res = et.record_telemetry({"event": "model_usage"})
        self.assertFalse(res["ok"])
        res2 = et.record_job_terminal(FakeJob())
        self.assertFalse(res2["ok"])


class TestSummary(TracesTestCase):
    def _seed_window(self):
        now = datetime.now(timezone.utc)
        for i, (skill, status) in enumerate([
            ("media_film", "completed"), ("media_film", "failed"),
            ("media_film", "failed"), ("content_writer", "completed"),
            ("deep_research", "interrupted"),
        ]):
            job = FakeJob(
                job_id=f"job-s-{i}", skill=skill, status=status,
                created_at=(now - timedelta(minutes=10)).isoformat(),
                completed_at=now.isoformat())
            et.record_job_terminal(job)
        # An OUT-OF-WINDOW row (recorded long ago) must not count.
        old = et.job_trace_row(FakeJob(job_id="job-old", status="failed"))
        old["recorded_at"] = (now - timedelta(days=30)).isoformat()
        et._append_row(et.traces_paths()["traces"], old)
        et.record_telemetry({"event": "tool_call", "ok": True})
        et.record_telemetry({"event": "tool_call", "ok": False})
        et.record_telemetry({"event": "tool_call", "ok": False})
        et.record_telemetry({"event": "guard_verdict", "ok": False})

    def test_summary_counts(self):
        self._seed_window()
        s = et.trace_summary(days=7)
        self.assertEqual(s["jobs_total"], 5)  # out-of-window row excluded
        self.assertEqual(s["jobs_by_status"]["failed"], 2)
        self.assertEqual(s["jobs_by_status"]["interrupted"], 1)
        self.assertEqual(s["jobs_by_skill"]["media_film"],
                         {"total": 3, "failed": 2})
        self.assertEqual(s["worst_failure_skills"][0], ("media_film", 2))
        self.assertEqual(s["duration_s"]["count"], 5)
        self.assertEqual(s["telemetry"]["tool_calls"], 3)
        self.assertEqual(s["telemetry"]["tool_failures"], 2)
        self.assertEqual(s["telemetry"]["guard_verdicts"], 1)
        # No conversation-text payload keys anywhere in the summary.
        s_no_note = {k: v for k, v in s.items() if k != "first_pass_note"}
        blob = json.dumps(s_no_note).lower()
        for banned in ('"content"', '"messages"', '"transcript"',
                       '"prompt"', '"text"'):
            self.assertNotIn(banned, blob)

    def test_summary_empty(self):
        s = et.trace_summary(days=7)
        self.assertEqual(s["jobs_total"], 0)
        self.assertIsNone(s["duration_s"]["p50"])

    def test_stats(self):
        self._seed_window()
        st = et.trace_stats()
        self.assertEqual(st["job_traces"], 6)
        self.assertEqual(st["telemetry_events"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
