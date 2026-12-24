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


MOTION_OUTPUT = {
    "report": JOB_PREFIX + "motion-1/motion_qc.json",
    "motion_status": "passed",
    "method": "template_tracker",
    "frames_analyzed": 81,
    "direction": "right",
    "direction_score": 0.91,
    "reverse_fraction": 0.05,
    "visual_review": "pending_visual_review",
    "source_video": JOB_PREFIX + "private-source/final.mp4",
    "private_prompt": "private motion prompt",
    "samples": [{"private": "sample"}],
    "error": "private upstream detail",
}
OUTPUT["qc"]["motion"] = {
    **MOTION_OUTPUT,
    "report": JOB_PREFIX + "parent-1/motion_qc.json",
}


class _Handler(BaseHTTPRequestHandler):
    payloads = []
    uploads = []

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
        length = int(self.headers["Content-Length"])
        if self.path == "/upload":
            type(self).uploads.append(self.rfile.read(length))
            return self._json({"path": JOB_PREFIX + "upload-1/final.mp4"})
        if self.path not in ("/continuity", "/motion_qc"):
            return self._json({"error": "not found"}, 404)
        payload = json.loads(self.rfile.read(length))
        type(self).payloads.append(payload)
        self._json({"job_id": "motion-1" if self.path == "/motion_qc" else "parent-1"})

    def do_GET(self):
        if self.path == "/jobs/parent-1":
            return self._json({"job_id": "parent-1", "flow": "continuity",
                               "status": "done", "output": OUTPUT})
        if self.path == "/jobs/motion-1":
            return self._json({"job_id": "motion-1", "flow": "motion_qc",
                               "status": "done", "output": MOTION_OUTPUT})
        if self.path == "/jobs/killed-1":
            return self._json({"job_id": "killed-1", "flow": "continuity",
                               "status": "killed", "error": "cancelled"})
        self._json({"error": "not found"}, 404)


class _FakePipeline:
    def __init__(self):
        self.put_calls = []
        self.continuity_calls = []
        self.motion_calls = []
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

    def motion_qc(self, source, direction, track_region=None, max_frames=120,
                  threshold=18.0, **kwargs):
        self.motion_calls.append({
            "source": source, "direction": direction,
            "track_region": track_region, "max_frames": max_frames,
            "threshold": threshold, **kwargs,
        })
        if kwargs.get("non_blocking"):
            return {"job_id": "motion-1"}
        return {"job_id": "motion-1", **MOTION_OUTPUT}

    def poll_job(self, job_id, wait_seconds=20):
        flow = "motion_qc" if job_id == "motion-1" else "continuity"
        output = MOTION_OUTPUT if flow == "motion_qc" else OUTPUT
        job = self.jobs.get(job_id) or {
            "job_id": job_id, "flow": flow, "status": "done",
            "output": output,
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
        self.assertEqual(result["qc"]["motion"]["report"],
                         JOB_PREFIX + "parent-1/motion_qc.json")
        self.assertEqual(result["qc"]["motion"]["motion_status"], "passed")
        self.assertEqual(result["qc"]["motion"]["visual_review"],
                         "pending_visual_review")
        self.assertNotIn("samples", result["qc"]["motion"])
        polled = asyncio.run(server.media_job_result.fn("parent-1", wait_seconds=1))
        self.assertEqual(polled["status"], "done")
        self.assertEqual(polled["path"], OUTPUT["video"])
        self.assertNotIn("manifest", polled)
        self.assertNotIn("private upstream detail", str(polled))

    def test_motion_client_submit_poll_for_clip_and_assembled_cut(self):
        """Level 1/3 integration: analyze an existing clip or final cut."""
        _Handler.payloads.clear()
        _Handler.uploads.clear()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            client = MediaPipelineClient(
                f"http://127.0.0.1:{httpd.server_port}", poll=0.01)
            submitted = client.motion_qc(
                JOB_PREFIX + "clip/final.mp4", " RIGHT ",
                track_region=(0.1, 0.2, 0.3, 0.4), max_frames=8,
                threshold=20, client="qa/motion", non_blocking=True)
            self.assertEqual(submitted, {"job_id": "motion-1"})
            payload = _Handler.payloads[-1]
            self.assertEqual(payload["source"], JOB_PREFIX + "clip/final.mp4")
            self.assertEqual(payload["direction"], "right")
            self.assertEqual(payload["track_region"], [0.1, 0.2, 0.3, 0.4])
            self.assertEqual(payload["max_frames"], 8)
            self.assertEqual(payload["threshold"], 20.0)
            self.assertEqual(payload["client"], "qa/motion")
            done = client.motion_qc(JOB_PREFIX + "assembled/final.mp4", "left")
            self.assertEqual(done["motion_status"], "passed")
            self.assertEqual(done["job_id"], "motion-1")
            self.assertEqual(_Handler.payloads[-1]["source"],
                             JOB_PREFIX + "assembled/final.mp4")
            self.assertNotIn("track_region", _Handler.payloads[-1])
            staging_file = Path(os.environ["MEDIA_STAGING_DIR"]) / "clip.mp4"
            staging_file.write_bytes(b"video")
            uploaded = client.motion_qc(str(staging_file), "right", non_blocking=True)
            self.assertEqual(uploaded, {"job_id": "motion-1"})
            self.assertEqual(len(_Handler.uploads), 1)
            self.assertEqual(_Handler.payloads[-1]["source"],
                             JOB_PREFIX + "upload-1/final.mp4")
            invalid = [
                {"direction": "diagonal"}, {"direction": None},
                {"direction": "right", "max_frames": True},
                {"direction": "right", "max_frames": 3},
                {"direction": "right", "max_frames": 241},
                {"direction": "right", "max_frames": 4.0},
                {"direction": "right", "threshold": True},
                {"direction": "right", "threshold": 0},
                {"direction": "right", "threshold": 256},
                {"direction": "right", "threshold": float("nan")},
                {"direction": "right", "track_region": [0, 0, 1]},
                {"direction": "right", "track_region": [0, 0, 0, 1]},
                {"direction": "right", "track_region": [0.8, 0, 0.3, 0.1]},
                {"direction": "right", "track_region": [0, 0, True, 1]},
            ]
            for kwargs in invalid:
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(PipelineError):
                        client.motion_qc(JOB_PREFIX + "clip/final.mp4", **kwargs)
            for source in ("", None, "x" * 513):
                with self.subTest(source=source):
                    with self.assertRaises(PipelineError):
                        client.motion_qc(source, "right")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_continuity_motion_profile_and_final_qc_allowlist(self):
        """Level 2/3 integration: motion profile reaches every window and
        the assembled continuity result exposes only safe final QC fields."""
        manifest = {
            "schema_version": 1,
            "overlap_frames": 0,
            "motion": {
                "enabled": True, "direction": "right",
                "track_region": [0.1, 0.2, 0.2, 0.2],
                "constraints": ["Keep the camera fixed"],
            },
            "windows": [
                {"index": 1, "id": "w1", "action": "move right",
                 "steady_hold": "fixed camera", "previous_end": ""},
                {"index": 2, "id": "w2", "action": "continue right",
                 "steady_hold": "fixed camera", "previous_end": "moving right"},
            ],
        }
        original = json.loads(json.dumps(manifest))
        result = asyncio.run(server.media_continuity.fn(
            manifest=manifest, non_blocking=False))
        sent = self.fake.continuity_calls[-1]["manifest"]
        self.assertEqual(sent["motion"], manifest["motion"])
        self.assertEqual(sent["overlap_frames"], 0)
        self.assertEqual(len(sent["windows"]), 2)
        self.assertEqual(manifest, original)
        motion = result["qc"]["motion"]
        self.assertEqual(motion["report"],
                         JOB_PREFIX + "parent-1/motion_qc.json")
        self.assertEqual(motion["motion_status"], "passed")
        self.assertEqual(motion["visual_review"], "pending_visual_review")
        self.assertNotIn("samples", motion)
        self.assertNotIn("private_prompt", str(result))
        self.assertNotIn("private upstream detail", str(result))

    def test_motion_wrapper_allowlist_poll_and_safe_errors(self):
        self.fake.jobs = {
            "motion-1": {
                "job_id": "motion-1", "flow": "motion_qc", "status": "done",
                "client": "qa/motion",
                "output": {**MOTION_OUTPUT, "visual_review": "approved"},
                "payload": {"private": "saved request"},
            },
            "motion-error": {
                "job_id": "motion-error", "flow": "motion_qc", "status": "error",
                "client": "qa/motion", "error": "private upstream detail",
                "output": {"report": "/private/report.json"},
            },
        }
        submitted = asyncio.run(server.media_motion_qc.fn(
            source=JOB_PREFIX + "clip/final.mp4", direction=" RIGHT ",
            track_region=[0.1, 0.2, 0.2, 0.2], client="qa/motion"))
        self.assertEqual(submitted["job_id"], "motion-1")
        self.assertEqual(submitted["status"], "running")
        sent = self.fake.motion_calls[-1]
        self.assertEqual(sent["direction"], "right")
        self.assertEqual(sent["track_region"], [0.1, 0.2, 0.2, 0.2])
        self.assertEqual(sent["user"], "testuser")
        self.assertEqual(sent["client"], "qa/motion")
        blocked = asyncio.run(server.media_motion_qc.fn(
            source="media_jobs/clip/final.mp4", direction="left",
            non_blocking=False))
        self.assertEqual(blocked["motion_status"], "passed")
        self.assertEqual(blocked["job_id"], "motion-1")
        self.assertEqual(blocked["visual_review"], "pending_visual_review")
        self.assertEqual(blocked["location"], "gpu_host")
        self.assertNotIn("private_prompt", str(blocked))
        self.assertNotIn("private upstream detail", str(blocked))
        self.assertNotIn("source_video", str(blocked))
        polled = asyncio.run(server.media_job_result.fn("motion-1", wait_seconds=1))
        self.assertEqual(polled["flow"], "motion_qc")
        self.assertEqual(polled["motion_status"], "passed")
        self.assertEqual(polled["visual_review"], "pending_visual_review")
        self.assertNotIn("saved request", str(polled))
        self.assertNotIn("private_prompt", str(polled))
        failed = asyncio.run(server.media_job_result.fn("motion-error", wait_seconds=1))
        self.assertEqual(failed["status"], "error")
        self.assertNotIn("private upstream detail", str(failed))
        self.assertNotIn("/private/report.json", str(failed))
        listed = asyncio.run(server.media_list_jobs.fn(
            status="all", flow="motion_qc"))
        self.assertNotIn("saved request", str(listed))
        self.assertNotIn("private_prompt", str(listed))
        self.assertNotIn("private upstream detail", str(listed))

        def reject(*args, **kwargs):
            raise PipelineError(
                "POST /motion_qc rejected (HTTP 400): private upstream detail")
        self.fake.motion_qc = reject
        rejected = asyncio.run(server.media_motion_qc.fn(
            source=JOB_PREFIX + "clip/final.mp4", direction="right"))
        self.assertEqual(rejected["code"], "motion_qc_error")
        self.assertNotIn("private upstream detail", str(rejected))

        def queue_full(*args, **kwargs):
            raise PipelineError(
                "POST /motion_qc rejected (HTTP 503): private upstream detail")
        self.fake.motion_qc = queue_full
        queued = asyncio.run(server.media_motion_qc.fn(
            source=JOB_PREFIX + "clip/final.mp4", direction="right"))
        self.assertIn("queue full", queued["error"])
        self.assertNotIn("private upstream detail", str(queued))

    def test_motion_validation_and_source_confinement(self):
        tool = server.mcp.tools.get("media_motion_qc")
        self.assertIsNotNone(tool)
        self.assertIn("media_job_result", tool.description)
        outside = Path(_TEST_ROOT) / "outside.mp4"
        outside.write_bytes(b"video")
        cases = [
            {"source": JOB_PREFIX + "clip/final.mp4", "direction": "diagonal"},
            {"source": JOB_PREFIX + "clip/final.mp4", "direction": "right",
             "max_frames": True},
            {"source": JOB_PREFIX + "clip/final.mp4", "direction": "right",
             "threshold": "18"},
            {"source": JOB_PREFIX + "clip/final.mp4", "direction": "right",
             "track_region": [0.8, 0, 0.3, 0.1]},
            {"source": None, "direction": "right"},
            {"source": JOB_PREFIX + "clip/final.mp4", "direction": "right",
             "client": "bad\\nlog"},
        ]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                result = asyncio.run(server.media_motion_qc.fn(**kwargs))
                self.assertEqual(result["code"], "motion_qc_validation_error")
                self.assertNotIn("private", str(result))
        for source in (str(outside), "/etc/passwd",
                       JOB_PREFIX + "../outside.mp4",
                       JOB_PREFIX + "clip/%2e%2e/outside.mp4",
                       "media_jobs/../outside.mp4"):
            with self.subTest(source=source):
                result = asyncio.run(server.media_motion_qc.fn(
                    source=source, direction="right"))
                self.assertEqual(result["code"], "motion_qc_validation_error")
        self.assertEqual(self.fake.motion_calls, [])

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
        output["qc"]["motion"].update({
            "report": "/etc/passwd", "motion_status": "approved",
            "direction_score": float("nan"),
        })
        result = server._continuity_result(output)
        serialized = str(result)
        self.assertNotIn("path", result)
        self.assertNotIn("/etc/passwd", serialized)
        self.assertNotIn("private.png", serialized)
        output["qc"]["motion"]["report"] = (
            "media_jobs/parent-1/%2e%2e/private.json")
        encoded = server._continuity_result(output)
        self.assertNotIn("%2e%2e", str(encoded))
        self.assertNotIn("private.json", str(encoded["qc"]["motion"]))
        output["qc"]["motion"].update({
            "report": JOB_PREFIX + "parent-1/continuity_manifest.json",
            "motion_status": "passed",
        })
        manifest_report = server._continuity_result(output)["qc"]["motion"]
        self.assertNotIn("continuity_manifest", str(manifest_report))
        self.assertNotIn("motion_status", manifest_report)
        self.assertIn("error", manifest_report)
        invalid_result = server._motion_qc_result(None)
        self.assertEqual(invalid_result["visual_review"], "pending_visual_review")
        self.assertNotIn("motion_status", invalid_result)
        self.assertNotIn("not a review state", serialized)
        self.assertNotIn("private_prompt", serialized)
        self.assertNotIn("samples", result["qc"]["motion"])
        self.assertNotIn("motion_status", result["qc"]["motion"])
        self.assertNotIn("direction_score", result["qc"]["motion"])
        self.assertEqual(result["qc"]["motion"]["visual_review"],
                         "pending_visual_review")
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
