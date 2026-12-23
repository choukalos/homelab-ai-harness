#!/usr/bin/env python3
"""Standalone host tests: python3 test_audiobooks.py (no pytest required)."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from audiobook_pipeline_client import MatrixClient, PipelineError
from audiobook_service import AudiobookService, IdentityResolver, ServiceError


class FakeMatrix:
    def __init__(self):
        self.jobs = {}
        self.counter = 0
        self.uploads = []
        self.preview_calls = []
        self.resume_calls = []

    def _new_job(self, flow, user, client, payload, output=None, status="queued"):
        self.counter += 1
        job_id = f"job{self.counter:04d}"
        self.jobs[job_id] = {
            "job_id": job_id,
            "flow": flow,
            "user": user,
            "client": client,
            "payload": payload,
            "status": status,
            "output": output or {},
            "error": None,
            "created": "2026-12-22T00:00:00Z",
            "finished": None,
        }
        return job_id

    def submit_audiobook(self, source_path, *, user, client, **settings):
        raise AssertionError("legacy audiobook submission was attempted")

    def submit_preview(self, text, *, user, client, voice):
        self.preview_calls.append({"text": text, "user": user, "client": client, "voice": voice})
        job_id = self._new_job("tts", user, client, {"text": text, "voice": voice})
        return {"job_id": job_id}

    def resume_audiobook(self, resume_job_id, *, user, client, **overrides):
        self.resume_calls.append({"resume_job_id": resume_job_id, "user": user, "client": client, **overrides})
        old = self.jobs[resume_job_id]
        payload = dict(old.get("payload") or {})
        payload.update({key: value for key, value in overrides.items() if value is not None})
        job_id = self._new_job("audiobook", user, client, payload)
        return {"job_id": job_id}

    def job_status(self, job_id):
        if job_id not in self.jobs:
            raise PipelineError("not found", 404)
        return copy.deepcopy(self.jobs[job_id])

    def poll_job(self, job_id, wait_seconds=0):
        return self.job_status(job_id)

    def list_jobs(self, user, flow="audiobook", limit=200):
        jobs = [
            job for job in self.jobs.values()
            if (not user or job["user"] == user) and job["flow"] == flow
        ]
        return {"count": len(jobs), "jobs": copy.deepcopy(jobs[:limit])}

    def voices(self):
        return [{"name": "default", "description": "Default"}, {"name": "narrator_f", "gender": "female"}]

    def fetch_file(self, host_path, local_dir):
        destination = Path(local_dir)
        destination.mkdir(parents=True, exist_ok=True)
        name = Path(host_path).name
        target = destination / name
        if target.exists():
            target = destination / ("copy-" + name)
        target.write_bytes(("artifact:" + host_path).encode())
        return str(target.resolve())

    def health(self):
        return {"ok": True, "features": ["audiobook"]}


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name) / "workspace"
        self.workspace.mkdir()
        self.matrix = FakeMatrix()
        self.service = AudiobookService(
            root=self.workspace / "audio-book",
            workspace_root=self.workspace,
            matrix=self.matrix,
            identity=object(),
        )
        self.source = self.workspace / "book.txt"
        self.source.write_text("A short synthetic book.", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def _submit_fixture(self, user="chuck", source=None, **settings):
        """Create an owner-scoped synthetic job without using the retired API."""
        source = Path(source or self.source)
        record = self.service.create_book(
            user, filename=source.name, source_path=str(source), settings=settings
        )
        tag = "audiobook/" + record["book_id"]
        job_id = self.matrix._new_job("audiobook", user, tag, settings)
        self.matrix.uploads.append({
            "source_path": str(source), "user": user, "client": tag, **settings
        })
        record.update({"job_id": job_id, "status": "queued", "settings": settings})
        self.service._write_record(user, record)
        return {"book_id": record["book_id"], "job_id": job_id, "status": "queued"}

    def test_submit_status_fetch_and_public_fields(self):
        result = self._submit_fixture("chuck", voice="narrator_f", style_prompt="calm")
        self.assertEqual(result["status"], "queued")
        self.assertNotIn("style_prompt", result)
        self.assertNotIn("calm", json.dumps(result))
        job_id = result["job_id"]
        self.assertEqual(self.matrix.uploads[0]["voice"], "narrator_f")
        self.assertEqual(self.matrix.uploads[0]["style_prompt"], "calm")
        self.assertEqual(len(self.matrix.uploads), 1)

        job = self.matrix.jobs[job_id]
        job["status"] = "done"
        job["output"] = {
            "m4b": f"/home/chuck/data/comfyui/run/media_jobs/{job_id}/audiobook.m4b",
            "manifest": f"/home/chuck/data/comfyui/run/media_jobs/{job_id}/manifest.json",
            "style_application": {"supported": False, "applied": False},
            "chapters": 1,
        }
        status = self.service.status("chuck", job_id=job_id)
        self.assertEqual(status["status"], "done")
        self.assertEqual(status["output"]["chapters"], 1)
        self.assertFalse(status["style_application"]["applied"])
        fetched = self.service.fetch("chuck", job_id, "m4b")
        self.assertTrue(Path(fetched["local_path"]).is_file())
        self.assertIn(str(self.workspace / "audio-book" / "outputs"), fetched["local_path"])

    def test_status_rejects_generic_job_and_hides_payload_text(self):
        generic = self.matrix._new_job(
            "image", "chuck", "pi/generic", {"text": "do-not-expose"}
        )
        with self.assertRaises(ServiceError) as caught:
            self.service.status("chuck", job_id=generic)
        self.assertEqual(caught.exception.status, 404)

        submitted = self._submit_fixture("chuck")
        job = self.matrix.jobs[submitted["job_id"]]
        job["status"] = "done"
        job["payload"] = {"text": "private preview text"}
        job["error"] = "private job error"
        job["progress"] = {"label": "private progress text"}
        job["output"] = {
            "m4b": f"/home/chuck/data/comfyui/run/media_jobs/{job['job_id']}/audiobook.m4b",
            "text": "private book text",
            "source_path": "/home/chuck/workspace/private-book.txt",
            "url": "private-output-url",
            "nested": {"text": "private nested text"},
            "chapters": "private chapter text",
            "manifest": "/home/chuck/workspace/private-manifest",
            "preview": "https://example.invalid/media_jobs/job/audiobook.m4b",
            "cover": "media_jobs/job/%2e%2e/private",
            "provider": "private provider text",
            "style_application": {"supported": False, "applied": False, "style_prompt": "secret style", "reason": "private style reason"},
        }
        result = self.service.status("chuck", job_id=job["job_id"])
        rendered = json.dumps(result)
        self.assertNotIn("private book text", rendered)
        self.assertNotIn("private nested text", rendered)
        self.assertNotIn("private preview text", rendered)
        self.assertNotIn("secret style", rendered)
        self.assertNotIn("private job error", rendered)
        self.assertNotIn("private progress text", rendered)
        self.assertNotIn("private-book.txt", rendered)
        self.assertNotIn("private-output-url", rendered)
        self.assertNotIn("private style reason", rendered)
        self.assertNotIn("private chapter text", rendered)
        self.assertNotIn("private-manifest", rendered)
        self.assertNotIn("example.invalid", rendered)
        self.assertNotIn("%2e%2e", rendered)
        self.assertNotIn("private provider text", rendered)
        self.assertNotIn("chapters", result["output"])
        self.assertNotIn("manifest", result["output"])
        self.assertNotIn("provider", result["output"])
        self.assertNotIn("payload", result["job"])
        self.assertNotIn("error", result["job"])
        self.assertNotIn("progress", result["job"])
        self.assertNotIn("source_path", result["output"])
        self.assertNotIn("url", result["output"])
        self.assertNotIn("source_path", result["record"])

    def test_finished_ledger_fallback_and_cross_job_fetch_guard(self):
        submitted = self._submit_fixture("chuck")
        job_id = submitted["job_id"]
        job = self.matrix.jobs[job_id]
        job["status"] = "done"
        job["output"] = {
            "m4b": f"/home/chuck/data/comfyui/run/media_jobs/{job_id}/audiobook.m4b"
        }
        original = self.matrix.job_status
        def missing(_job_id):
            raise PipelineError("live registry empty", 404)
        self.matrix.job_status = missing
        try:
            self.assertEqual(self.service.status("chuck", job_id=job_id)["status"], "done")
        finally:
            self.matrix.job_status = original

        job["output"]["m4b"] = "/home/chuck/data/comfyui/run/media_jobs/other-job/audiobook.m4b"
        with self.assertRaises(ServiceError) as caught:
            self.service.fetch("chuck", job_id, "m4b")
        self.assertEqual(caught.exception.code, "matrix_contract")

    def test_live_response_must_match_requested_job(self):
        other_id = self.matrix._new_job(
            "audiobook", "chuck", "audiobook/test", {}
        )
        original = self.matrix.job_status
        self.matrix.job_status = lambda _job_id: copy.deepcopy(self.matrix.jobs[other_id])
        try:
            with self.assertRaises(ServiceError) as caught:
                self.service.status("chuck", job_id="requested-job")
            self.assertEqual(caught.exception.status, 404)
        finally:
            self.matrix.job_status = original

    def test_legacy_submit_fails_closed(self):
        with self.assertRaises(ServiceError) as caught:
            self.service.submit_book("chuck", book=str(self.source))
        self.assertEqual(caught.exception.status, 410)
        self.assertEqual(caught.exception.code, "legacy_upload_removed")
        self.assertEqual(self.matrix.jobs, {})
        self.assertEqual(self.matrix.uploads, [])

    def test_user_isolation_and_history(self):
        chuck = self._submit_fixture("chuck")
        other_source = self.workspace / "other.txt"
        other_source.write_text("Dylan book", encoding="utf-8")
        dylan = self._submit_fixture("dylan", source=other_source)
        with self.assertRaises(ServiceError) as caught:
            self.service.status("chuck", job_id=dylan["job_id"])
        self.assertEqual(caught.exception.status, 404)
        history = self.service.history("chuck")
        self.assertEqual(history["count"], 1)
        self.assertEqual(history["jobs"][0]["job_id"], chuck["job_id"])

    def test_resume_preserves_settings_and_overrides(self):
        submitted = self._submit_fixture("chuck", voice="default", style_prompt="warm")
        old = self.matrix.jobs[submitted["job_id"]]
        old["status"] = "done"
        old["output"] = {"m4b": f"/home/chuck/data/comfyui/run/media_jobs/{submitted['job_id']}/audiobook.m4b"}
        resumed = self.service.resume("chuck", submitted["job_id"], voice="narrator_f", style_prompt="slow")
        self.assertNotEqual(resumed["job_id"], submitted["job_id"])
        self.assertEqual(self.matrix.resume_calls[0]["resume_job_id"], submitted["job_id"])
        self.assertEqual(self.matrix.resume_calls[0]["voice"], "narrator_f")
        self.assertEqual(self.matrix.resume_calls[0]["style_prompt"], "slow")

    def test_preview_reports_unsupported_style(self):
        result = self.service.preview("chuck", text="Hello", voice="narrator_f", style_prompt="whisper")
        self.assertFalse(result["style_application"]["applied"])
        self.assertFalse(result["style_application"]["supported"])
        self.assertNotIn("style_prompt", self.matrix.preview_calls[0])
        job = self.matrix.jobs[result["job_id"]]
        job["status"] = "done"
        job["output"] = {"audio": f"/home/chuck/data/comfyui/run/media_jobs/{result['job_id']}/preview.wav"}
        fetched = self.service.fetch("chuck", result["job_id"], "preview")
        self.assertTrue(Path(fetched["local_path"]).is_file())

    def test_async_upload_and_cap(self):
        async def chunks():
            yield b"abc"
            yield b"def"

        record = asyncio.run(self.service.create_upload_async(
            "chuck", filename="remote.txt", stream=chunks(), content_length=6,
            settings={"voice": "default"},
        ))
        self.assertEqual(Path(record["source_path"]).read_bytes(), b"abcdef")
        self.assertEqual(record["source_sha256"], hashlib.sha256(b"abcdef").hexdigest())

        async def too_big():
            yield b"x" * (self.service.max_book_bytes + 1)

        with self.assertRaises(ServiceError) as caught:
            asyncio.run(self.service.create_upload_async(
                "chuck", filename="large.txt", stream=too_big(), content_length=None,
            ))
        self.assertEqual(caught.exception.status, 413)

    def test_local_source_must_stay_in_workspace(self):
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("no", encoding="utf-8")
        with self.assertRaises(ServiceError) as caught:
            self.service.create_book("chuck", filename=outside.name, source_path=str(outside))
        self.assertEqual(caught.exception.code, "source_outside_workspace")

    def test_url_sources_use_egress_guard_and_fail_closed(self):
        with self.assertRaises(ServiceError) as caught:
            self.service.create_book("chuck", filename="book.txt", source_url="http://127.0.0.1/book.txt")
        self.assertEqual(caught.exception.code, "upload_failed")
        self.service.egress = None
        with self.assertRaises(ServiceError) as caught:
            self.service.create_book("chuck", filename="book.txt", source_url="https://example.com/book.txt")
        self.assertEqual(caught.exception.code, "upload_failed")


class IdentityTests(unittest.TestCase):
    class Response:
        def __init__(self, value):
            self.value = value
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, *args):
            return json.dumps(self.value).encode()

    def test_allowlist_and_no_fallback(self):
        resolver = IdentityResolver("http://litellm.invalid")
        with patch("urllib.request.urlopen", return_value=self.Response({"info": {"user_id": "chuck"}})):
            self.assertEqual(resolver.resolve("Bearer chuck-secret"), "chuck")
        for principal in ("internal-service", "guest", "kanban", "other-user"):
            with self.subTest(principal=principal):
                with patch("urllib.request.urlopen", return_value=self.Response({"info": {"user_id": principal}})):
                    with self.assertRaises(ServiceError) as caught:
                        resolver.resolve("Bearer service-secret")
                    self.assertEqual(caught.exception.status, 403)
        with self.assertRaises(ServiceError) as caught:
            resolver.resolve(None)
        self.assertEqual(caught.exception.status, 401)


class MatrixHTTPTests(unittest.TestCase):
    def setUp(self):
        self.received = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                outer.received["path"] = self.path
                outer.received["length"] = length
                outer.received["body"] = body
                if self.path == "/upload":
                    data = b'{"path":"media_jobs/uploads/staged-book.txt"}'
                else:
                    data = b'{"job_id":"matrix-job"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.received["path"] = self.path
                if self.path == "/health":
                    data = b'{"ok":true}'
                elif self.path == "/jobs/matrix-job":
                    data = b'{"id":"matrix-job","job_id":null,"status":"done","user":"chuck"}'
                elif self.path.startswith("/files/"):
                    data = b"downloaded-artifact"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = MatrixClient(f"http://127.0.0.1:{self.server.server_port}")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_single_job_id_is_normalized(self):
        job = self.client.job_status("matrix-job")
        self.assertEqual(job["job_id"], "matrix-job")

    def test_staged_upload_canonical_submission_and_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "book.txt"
            source.write_bytes(b"synthetic book contents")
            staged = self.client.stage_upload(str(source))
            self.assertEqual(self.received["path"], "/upload")
            body = self.received["body"]
            self.assertIn(b"synthetic book contents", body)
            self.assertEqual(self.received["length"], len(body))
            result = self.client.submit_audiobook_source(
                staged["path"], user="chuck", client="audiobook/test",
                voice="default", style_prompt="calm",
            )
            self.assertEqual(result["job_id"], "matrix-job")
            self.assertEqual(self.received["path"], "/audiobook")
            payload = json.loads(self.received["body"])
            self.assertEqual(payload["source"], staged["path"])
            self.assertEqual(payload["style_prompt"], "calm")
            output = self.client.fetch_file(
                "/home/chuck/data/comfyui/run/media_jobs/matrix-job/audiobook.m4b", directory
            )
            self.assertEqual(Path(output).read_bytes(), b"downloaded-artifact")
            self.assertEqual(self.received["path"], "/files/matrix-job%2Faudiobook.m4b")
            second = self.client.fetch_file(
                "/home/chuck/data/comfyui/run/media_jobs/matrix-job/audiobook.m4b", directory
            )
            self.assertNotEqual(output, second)

    def test_legacy_client_submit_is_retired_without_http(self):
        with self.assertRaises(PipelineError) as caught:
            self.client.submit_audiobook(
                "unused", user="chuck", client="audiobook/test"
            )
        self.assertEqual(caught.exception.status, 410)
        self.assertEqual(self.received, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
