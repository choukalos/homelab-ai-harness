#!/usr/bin/env python3
"""Isolated tests for the Matrix continuity client contract."""
from __future__ import annotations

import asyncio
import json
import unittest
from unittest.mock import patch

from media_pipeline_client import MediaPipelineClient, PipelineError

try:
    import server as media_server
except ModuleNotFoundError as exc:  # optional MCP dependency in minimal venvs
    if exc.name != "mcp":
        raise
    media_server = None


class _Response:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._body


class ContinuityClientTests(unittest.TestCase):
    def setUp(self):
        self.client = MediaPipelineClient("http://matrix.test", poll=0)
        self.manifest = {
            "schema_version": 1,
            "scene_id": "synthetic",
            "subject": "synthetic subject",
            "model": "wan14b_fast",
            "width": 832,
            "height": 480,
            "frames": 81,
            "fps": 16,
            "seed": 42,
            "overlap_frames": 1,
            "reference_keyframe": "media_jobs/upload/input/start.png",
            "windows": [
                {"index": 1, "id": "w1", "action": "establish", "steady_hold": "hold"},
                {"index": 2, "id": "w2", "action": "continue", "steady_hold": "continue",
                 "previous_end": "the subject turns"},
            ],
        }

    def test_submit_non_blocking_uses_continuity_endpoint(self):
        calls = []

        def open_url(request, **_kwargs):
            calls.append(request)
            return _Response({"job_id": "abcdef123456"})

        with patch("urllib.request.urlopen", side_effect=open_url):
            result = self.client.continuity(
                manifest=self.manifest, user="chuck", client="qa/continuity",
                non_blocking=True,
            )
        self.assertEqual(result, {"job_id": "abcdef123456"})
        self.assertEqual(len(calls), 1)
        request = calls[0]
        self.assertEqual(request.full_url, "http://matrix.test/continuity")
        payload = json.loads(request.data)
        self.assertEqual(payload["manifest"], self.manifest)
        self.assertEqual(payload["user"], "chuck")
        self.assertEqual(payload["client"], "qa/continuity")
        self.assertNotIn("resume_job_id", payload)

    def test_resume_omits_replacement_manifest(self):
        calls = []

        def open_url(request, **_kwargs):
            calls.append(request)
            return _Response({"job_id": "abcdef123456"})

        with patch("urllib.request.urlopen", side_effect=open_url):
            result = self.client.continuity(
                resume_job_id="abcdef123456", retries=2, run_qc=False,
                non_blocking=True,
            )
        self.assertEqual(result["job_id"], "abcdef123456")
        payload = json.loads(calls[0].data)
        self.assertEqual(payload["resume_job_id"], "abcdef123456")
        self.assertEqual(payload["retries"], 2)
        self.assertFalse(payload["run_qc"])
        self.assertNotIn("manifest", payload)

    def test_submit_and_resume_are_mutually_exclusive_and_validated(self):
        with patch("urllib.request.urlopen") as open_url:
            with self.assertRaises(PipelineError):
                self.client.continuity()
            with self.assertRaises(PipelineError):
                self.client.continuity(manifest=self.manifest,
                                       resume_job_id="abcdef123456")
            with self.assertRaises(PipelineError):
                self.client.continuity(resume_job_id="not-a-job")
            with self.assertRaises(PipelineError):
                self.client.continuity(manifest=self.manifest, retries=True)
            with self.assertRaises(PipelineError):
                self.client.continuity(manifest=self.manifest, run_qc="yes")
            with self.assertRaises(PipelineError):
                self.client.continuity(manifest=self.manifest,
                                       client="bad\\nlog-injection")
            open_url.assert_not_called()

    def test_blocking_result_and_poll_preserve_all_continuity_fields(self):
        output = {
            "video": "media_jobs/abcdef123456/final.mp4",
            "assembly": {"job_id": "assembly1"},
            "qc": {"review_status": "pending_visual_review"},
            "manifest": "media_jobs/abcdef123456/continuity_manifest.json",
            "visual_review": "pending_visual_review",
        }
        responses = [
            _Response({"job_id": "abcdef123456"}),
            _Response({"status": "done", "output": output}),
        ]
        with patch("urllib.request.urlopen", side_effect=responses):
            result = self.client.continuity(manifest=self.manifest)
        self.assertEqual(result, output)
        finalized = self.client.finalize_job({"output": output})
        self.assertEqual(finalized, output)
        self.assertIn("assembly", finalized)
        self.assertIn("qc", finalized)

    def test_request_cap_is_enforced_before_network(self):
        with patch("urllib.request.urlopen") as open_url:
            with self.assertRaises(PipelineError):
                self.client.continuity(manifest={"text": "x" * (8 * 1024 * 1024)},
                                       non_blocking=True)
            open_url.assert_not_called()

    def test_killed_job_is_terminal_for_polling(self):
        response = _Response({"status": "killed", "error": "cancelled"})
        with patch("urllib.request.urlopen", return_value=response):
            result = self.client.poll_job("abcdef123456", wait_seconds=1)
        self.assertEqual(result["status"], "killed")
        self.assertEqual(result["job"]["error"], "cancelled")


class _FakeContinuityPipeline:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.kwargs = None

    def continuity(self, **kwargs):
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.result


@unittest.skipIf(media_server is None, "mcp package is not installed")
class ContinuityMcpTests(unittest.TestCase):
    def test_tool_schema_exposes_submit_and_resume(self):
        tools = asyncio.run(media_server.mcp.list_tools())
        tool = next(tool for tool in tools if tool.name == "media_continuity")
        self.assertEqual(
            set(tool.inputSchema["properties"]),
            {"manifest", "resume_job_id", "retries", "run_qc", "client",
             "non_blocking"},
        )

    def test_non_blocking_envelope_and_safe_upstream_error(self):
        fake = _FakeContinuityPipeline({"job_id": "abcdef123456"})
        with patch.object(media_server, "PIPELINE", fake):
            result = asyncio.run(media_server.media_continuity(
                manifest={"schema_version": 1}, non_blocking=True,
                client="qa/continuity",
            ))
        self.assertEqual(result["job_id"], "abcdef123456")
        self.assertEqual(fake.kwargs["client"], "qa/continuity")

        secret = "private manifest prompt"
        fake = _FakeContinuityPipeline(error=PipelineError(
            f"POST /continuity rejected (HTTP 400): {secret}"))
        with patch.object(media_server, "PIPELINE", fake):
            result = asyncio.run(media_server.media_continuity(
                manifest={"prompt": secret}, non_blocking=True,
            ))
        self.assertIn("error", result)
        self.assertNotIn(secret, json.dumps(result))


if __name__ == "__main__":
    unittest.main()
