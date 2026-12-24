#!/usr/bin/env python3
"""Isolated continuity client/tool tests; no live Matrix or GPU calls."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
JOB_PREFIX = "/home/chuck/data/comfyui/run/media_jobs/"


def _install_mcp_stub() -> str:
    """Provide the small FastMCP surface used by the standalone host test."""
    stub = Path(tempfile.mkdtemp(prefix="continuity_mcpstub_"))
    (stub / "mcp" / "server").mkdir(parents=True)
    (stub / "mcp" / "__init__.py").write_text("")
    (stub / "mcp" / "server" / "__init__.py").write_text(
        "from mcp.server.fastmcp import FastMCP, Context\n")
    (stub / "mcp" / "server" / "fastmcp.py").write_text(
        "class Context:\n"
        "    def __init__(self, request=None):\n"
        "        self.request = request\n\n"
        "class FunctionTool:\n"
        "    def __init__(self, fn, name=None, description=None):\n"
        "        self.fn = fn\n"
        "        self.name = name or fn.__name__\n"
        "        self.description = description\n\n"
        "class FastMCP:\n"
        "    def __init__(self, name=None, instructions=None, **kw):\n"
        "        self.name = name\n"
        "        self.instructions = instructions\n"
        "        self.tools = {}\n\n"
        "    def tool(self, name=None, description=None, **kw):\n"
        "        def deco(fn):\n"
        "            tool = FunctionTool(fn, name, description)\n"
        "            self.tools[tool.name] = tool\n"
        "            return tool\n"
        "        return deco\n\n"
        "    def run(self, *args, **kwargs):\n"
        "        raise NotImplementedError\n")
    return str(stub)


sys.path.insert(0, _install_mcp_stub())
sys.path.insert(0, HERE)
_TEST_ROOT = tempfile.mkdtemp(prefix="continuity_test_")
os.environ.update({
    "MEDIA_USER": "testuser",
    "MEDIA_CLIENT": "continuity-test",
    "MEDIA_STAGING_DIR": os.path.join(_TEST_ROOT, "staging"),
    "MEDIA_PIPELINE_FETCH_DIR": os.path.join(_TEST_ROOT, "fetch"),
    "AUDIOBOOK_WORKSPACE": os.path.join(_TEST_ROOT, "audiobook"),
    "AUDIOBOOK_WORKSPACE_ROOT": _TEST_ROOT,
    "LITELLM_PROXY_URL": "http://127.0.0.1:9",
})
os.makedirs(os.environ["MEDIA_STAGING_DIR"], exist_ok=True)

import server  # noqa: E402
from media_pipeline_client import MediaPipelineClient, PipelineError  # noqa: E402


OUTPUT = {
    "video": JOB_PREFIX + "parent-1/final.mp4",
    "manifest": JOB_PREFIX + "parent-1/continuity_manifest.json",
    "resumed_windows": 0,
    "assembly_reused": False,
    "visual_review": "pending_visual_review",
    "qc": {
        "status": "done",
        "review_status": "pending_visual_review",
        "source_video": JOB_PREFIX + "parent-1/final.mp4",
        "windows": [{
            "window_id": "w1", "source": JOB_PREFIX + "w1/video.mp4",
            "image": JOB_PREFIX + "qc/w1.png",
            "expected_generated_frames": 81,
            "expected_retained_frames": 81,
        }],
        "seams": [{
            "previous_window_id": "w1", "window_id": "w2",
            "previous_last_frame": JOB_PREFIX + "qc/private.png",
            "current_first_generated_frame": JOB_PREFIX + "qc/private2.png",
            "image": JOB_PREFIX + "qc/seam.png", "trim_frames": 1,
            "review_checks": ["identity", "motion_continuity", "private_prompt"],
        }],
        "final": {"source": JOB_PREFIX + "parent-1/final.mp4",
                  "image": JOB_PREFIX + "qc/final.png"},
        "technical": {
            "status": "passed", "visual_review": "pending_visual_review",
            "expected": {"frames": 161, "private_path": "/private/expected"},
            "checks": {"frames": True, "private": "/private/check"},
            "frame_count_verified": True,
            "actual": {"frames": 161, "width": 832, "height": 480,
                       "fps": 16, "duration_s": 10.0625,
                       "private_path": "/private/artifact"},
        },
        "error": "private upstream detail",
    },
}


class _Handler(BaseHTTPRequestHandler):
    payloads = []

    def log_message(self, *args):
        pass

    def _json(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/continuity":
            return self._json({"error": "not found"}, 404)
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).payloads.append(payload)
        self._json({"job_id": "parent-1"})

    def do_GET(self):
        if self.path == "/jobs/parent-1":
            return self._json({"job_id": "parent-1", "flow": "continuity",
                               "status": "done", "output": OUTPUT})
        if self.path == "/jobs/killed-1":
            return self._json({"job_id": "killed-1", "flow": "continuity",
                               "status": "killed", "error": "cancelled"})
        self._json({"error": "not found"}, 404)


class _FakePipeline:
    def __init__(self):
        self.put_calls = []
        self.continuity_calls = []
        self.jobs = {}

    def put(self, path, subdirectory=None):
        self.put_calls.append((path, subdirectory))
        return JOB_PREFIX + "upload/job/keyframe.png"

    def continuity(self, manifest=None, resume_job_id=None, retries=1,
                   run_qc=True, **kwargs):
        self.continuity_calls.append({
            "manifest": manifest, "resume_job_id": resume_job_id,
            "retries": retries, "run_qc": run_qc, **kwargs,
        })
        if kwargs.get("non_blocking"):
            return {"job_id": "parent-1"}
        return {"job_id": "parent-1", **OUTPUT}

    def poll_job(self, job_id, wait_seconds=20):
        job = self.jobs.get(job_id) or {
            "job_id": job_id, "flow": "continuity", "status": "done",
            "output": OUTPUT,
        }
        return {"status": job.get("status", "done"), "job": job}

    def list_jobs(self, **kwargs):
        jobs = list(self.jobs.values()) or [{
            "job_id": "parent-1", "flow": "continuity", "status": "done",
            "client": "qa/continuity", "output": OUTPUT,
        }]
        return {"count": len(jobs), "jobs": jobs}


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.fake = _FakePipeline()
        self.old_pipeline = server.PIPELINE
        server.PIPELINE = self.fake

    def tearDown(self):
        server.PIPELINE = self.old_pipeline

    def test_client_submit_poll_and_resume(self):
        _Handler.payloads.clear()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            client = MediaPipelineClient(
                f"http://127.0.0.1:{httpd.server_port}", poll=0.01)
            submitted = client.continuity(
                {"schema_version": 1}, client="qa", non_blocking=True)
            self.assertEqual(submitted, {"job_id": "parent-1"})
            self.assertEqual(_Handler.payloads[-1]["manifest"],
                             {"schema_version": 1})
            self.assertEqual(_Handler.payloads[-1]["client"], "qa")
            done = client.continuity(resume_job_id="parent-1", retries=2)
            self.assertEqual(done["job_id"], "parent-1")
            self.assertEqual(done["video"], OUTPUT["video"])
            self.assertEqual(_Handler.payloads[-1]["resume_job_id"], "parent-1")
            self.assertNotIn("manifest", _Handler.payloads[-1])
            killed = client.poll_job("killed-1", wait_seconds=1)
            self.assertEqual(killed["status"], "killed")
            with self.assertRaises(PipelineError):
                client.continuity()
            with self.assertRaises(PipelineError):
                client.continuity({"schema_version": 1}, retries=True)
            with self.assertRaises(PipelineError):
                client.continuity(resume_job_id=123)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_client_rejects_unsafe_tags_and_oversized_payloads(self):
        client = MediaPipelineClient("http://127.0.0.1:9", poll=0)
        with self.assertRaises(PipelineError):
            client.continuity({"schema_version": 1}, client="bad\\nlog")
        with self.assertRaises(PipelineError):
            client.continuity({"schema_version": 1, "prompt": "x" * (8 * 1024 * 1024)},
                              non_blocking=True)
        with self.assertRaises(PipelineError):
            client.continuity(resume_job_id="")

    def test_wrapper_stages_keyframe_and_preserves_caller_manifest(self):
        source = Path(server.MEDIA_STAGING_DIR) / "start.png"
        source.write_bytes(b"png")
        manifest = {
            "schema_version": 1,
            "reference_keyframe": str(source),
            "windows": [{"start_keyframe": str(source)}],
        }
        original = json.loads(json.dumps(manifest))
        result = asyncio.run(server.media_continuity.fn(
            manifest=manifest, client="qa/continuity"))
        self.assertEqual(result["status"], "running")
        self.assertEqual(manifest, original)
        self.assertEqual(len(self.fake.put_calls), 2)
        sent = self.fake.continuity_calls[-1]
        self.assertEqual(sent["manifest"]["reference_keyframe"],
                         JOB_PREFIX + "upload/job/keyframe.png")
        self.assertEqual(sent["manifest"]["windows"][0]["start_keyframe"],
                         JOB_PREFIX + "upload/job/keyframe.png")
        self.assertEqual(sent["client"], "qa/continuity")
        self.assertEqual(sent["user"], "testuser")

    def test_response_allowlist_and_continuity_poll(self):
        result = asyncio.run(server.media_continuity.fn(
            manifest={"schema_version": 1}, non_blocking=False))
        self.assertEqual(result["path"], OUTPUT["video"])
        self.assertEqual(result["job_id"], "parent-1")
        self.assertNotIn("manifest", result)
        self.assertNotIn("source_video", str(result))
        self.assertNotIn("private upstream detail", str(result))
        self.assertNotIn("private_path", str(result))
        self.assertNotIn("previous_last_frame", str(result))
        self.assertNotIn("private_prompt", str(result))
        self.assertNotIn("/private/expected", str(result))
        self.assertNotIn("/private/check", str(result))
        self.assertEqual(result["qc"]["seams"][0]["image"],
                         JOB_PREFIX + "qc/seam.png")
        self.assertEqual(result["qc"]["technical"]["actual"]["frames"], 161)
        polled = asyncio.run(server.media_job_result.fn("parent-1", wait_seconds=1))
        self.assertEqual(polled["status"], "done")
        self.assertEqual(polled["path"], OUTPUT["video"])
        self.assertNotIn("manifest", polled)
        self.assertNotIn("private upstream detail", str(polled))

    def test_failed_poll_and_ledger_do_not_relay_upstream_state(self):
        self.fake.jobs = {
            "failed-1": {
                "job_id": "failed-1", "flow": "continuity", "status": "error",
                "client": "qa/continuity", "error": "private upstream detail",
                "output": {"manifest": "/private/manifest.json"},
            },
            "done-1": {
                "job_id": "done-1", "flow": "continuity", "status": "done",
                "client": "qa/continuity", "output": OUTPUT,
            },
        }
        failed = asyncio.run(server.media_job_result.fn("failed-1", wait_seconds=1))
        self.assertEqual(failed["status"], "error")
        self.assertNotIn("private upstream detail", str(failed))
        self.assertNotIn("manifest", str(failed))
        listed = asyncio.run(server.media_list_jobs.fn(
            status="all", flow="continuity"))
        self.assertEqual(listed["count"], 2)
        serialized = str(listed)
        self.assertIn("qa/continuity", serialized)
        self.assertNotIn("private upstream detail", serialized)
        self.assertNotIn("/private/manifest.json", serialized)
        self.assertNotIn("source_video", serialized)
        self.assertNotIn("previous_last_frame", serialized)

    def test_killed_continuity_poll_is_terminal_and_redacted(self):
        self.fake.jobs = {
            "killed-1": {
                "job_id": "killed-1", "flow": "continuity", "status": "killed",
                "client": "qa/continuity", "error": "private upstream detail",
            },
        }
        result = asyncio.run(server.media_job_result.fn("killed-1", wait_seconds=1))
        self.assertEqual(result["status"], "killed")
        self.assertNotIn("private upstream detail", str(result))

    def test_invalid_artifact_and_enum_values_are_suppressed(self):
        output = json.loads(json.dumps(OUTPUT))
        output["video"] = "/etc/passwd"
        output["visual_review"] = {"private": "not a review state"}
        output["qc"]["windows"][0]["image"] = "media_jobs/../private.png"
        output["qc"]["technical"]["status"] = {"private": "status"}
        result = server._continuity_result(output)
        serialized = str(result)
        self.assertNotIn("path", result)
        self.assertNotIn("/etc/passwd", serialized)
        self.assertNotIn("private.png", serialized)
        self.assertNotIn("not a review state", serialized)
        self.assertEqual(result["visual_review"], "pending_visual_review")
        self.assertNotIn("status", result["qc"]["technical"])
        output["visual_review"] = "approved"
        self.assertEqual(server._continuity_result(output)["visual_review"],
                         "pending_visual_review")

    def test_submission_errors_are_generic_and_traversal_is_rejected(self):
        def reject(*args, **kwargs):
            raise PipelineError(
                "POST /continuity rejected (HTTP 400): private upstream detail")
        self.fake.continuity = reject
        result = asyncio.run(server.media_continuity.fn(
            manifest={"schema_version": 1}))
        self.assertEqual(result["code"], "continuity_error")
        self.assertNotIn("private upstream detail", str(result))
        self.assertNotIn("manifest", str(result))
        def queue_full(*args, **kwargs):
            raise PipelineError(
                "POST /continuity rejected (HTTP 503): private upstream detail")
        self.fake.continuity = queue_full
        queued = asyncio.run(server.media_continuity.fn(
            manifest={"schema_version": 1}))
        self.assertIn("queue full", queued["error"])
        self.assertNotIn("private upstream detail", str(queued))
        self.fake.continuity_calls.clear()
        traversal = asyncio.run(server.media_continuity.fn(
            manifest={"reference_keyframe": "media_jobs/../outside.png"}))
        self.assertIn("error", traversal)
        self.assertNotIn("outside.png", str(traversal))
        self.assertEqual(self.fake.continuity_calls, [])

    def test_validation_and_staging_confinement(self):
        cases = [
            (None, None, 1, True),
            ({"schema_version": 1}, "parent-1", 1, True),
            ({"schema_version": 1}, None, True, True),
            ({"schema_version": 1, "polish": {"enabled": True}}, None, 1, True),
        ]
        for manifest, resume, retries, run_qc in cases:
            result = asyncio.run(server.media_continuity.fn(
                manifest=manifest, resume_job_id=resume,
                retries=retries, run_qc=run_qc))
            self.assertIn("error", result)
        bad = asyncio.run(server.media_continuity.fn(resume_job_id="../bad"))
        self.assertIn("error", bad)
        bad_type = asyncio.run(server.media_continuity.fn(resume_job_id=123))
        self.assertIn("error", bad_type)
        outside = Path(_TEST_ROOT) / "outside.png"
        outside.write_bytes(b"png")
        result = asyncio.run(server.media_continuity.fn(
            manifest={"reference_keyframe": str(outside)}))
        self.assertIn("error", result)
        self.assertEqual(self.fake.continuity_calls, [])


if __name__ == "__main__":
    unittest.main()
