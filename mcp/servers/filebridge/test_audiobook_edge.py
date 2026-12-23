#!/usr/bin/env python3
"""Standalone isolated audiobook-edge tests (no production services/jobs).

Run in the filebridge image with the working tree mounted at /src:
  PYTHONPATH=/src python3 /src/test_audiobook_edge.py
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx


class State:
    def __init__(self):
        self.uploads = []
        self.file_requests = []
        self.live = True
        self.jobs = {
            "job-1": self.job("job-1", "chuck", "audiobook/book-1", "audiobook"),
            "job-2": self.job("job-2", "dylan", "audiobook/book-2", "audiobook"),
            "job-preview": self.job("job-preview", "chuck", "preview/p1", "tts"),
            "job-generic": self.job("job-generic", "internal-service", "pi/generic", "image"),
        }
        for jid in ("job-1", "job-2", "job-preview"):
            self.jobs[jid]["status"] = "done"
            self.jobs[jid]["output"] = {
                "m4b": f"/home/chuck/data/comfyui/run/media_jobs/{jid}/audiobook.m4b",
                "audio": f"/home/chuck/data/comfyui/run/media_jobs/{jid}/preview.wav",
                "style_application": {"supported": False, "applied": False},
            }

    @staticmethod
    def job(jid, user, client, flow):
        return {
            "id": jid, "job_id": jid, "user": user, "client": client,
            "flow": flow, "status": "queued", "output": {}, "error": None,
            "created": "2026-12-23T00:00:00Z", "finished": None,
        }


STATE = State()


class LiteHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/key/info":
            self.send_response(404)
            self.end_headers()
            return
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        users = {"chuck-test": "chuck", "dylan-test": "dylan"}
        if token not in users and token != "internal-test":
            self.send_response(401)
            self.end_headers()
            return
        user = users.get(token, "internal-service")
        body = json.dumps({"info": {"user_id": user}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MatrixHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/audiobook/upload":
            self.send_json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        fields = {}
        for name in ("user", "client", "voice", "max_chars", "retries", "ocr", "provider"):
            match = re.search(
                rb"name=\"" + name.encode() + rb"\"\r\n\r\n([^\r]*)", body
            )
            if match:
                fields[name] = match.group(1).decode()
        STATE.uploads.append({"headers": dict(self.headers), "fields": fields})
        jid = "job-upload"
        STATE.jobs[jid] = State.job(jid, fields.get("user"), fields.get("client"), "audiobook")
        self.send_json(200, {"job_id": jid})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/jobs":
            query = urllib.parse.parse_qs(parsed.query)
            user = query.get("user", [None])[0]
            flow = query.get("flow", [None])[0]
            jobs = [job for job in STATE.jobs.values()
                    if (not user or job.get("user") == user)
                    and (not flow or job.get("flow") == flow)]
            self.send_json(200, {"count": len(jobs), "jobs": jobs})
            return
        match = re.fullmatch(r"/jobs/([^/]+)", parsed.path)
        if match:
            jid = urllib.parse.unquote(match.group(1))
            if not STATE.live or jid not in STATE.jobs:
                self.send_json(404, {"error": "not live"})
            else:
                self.send_json(200, STATE.jobs[jid])
            return
        if parsed.path.startswith("/files/"):
            STATE.file_requests.append(dict(self.headers))
            body = b"synthetic-audiobook-artifact"
            self.send_response(200)
            self.send_header("Content-Type", "audio/mp4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_json(404, {"error": "not found"})


async def main():
    lite = ThreadingHTTPServer(("127.0.0.1", 0), LiteHandler)
    matrix = ThreadingHTTPServer(("127.0.0.1", 0), MatrixHandler)
    for server in (lite, matrix):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    temp = tempfile.TemporaryDirectory()
    root = Path(temp.name)
    (root / "generated").mkdir()
    policy = root / "policy.yaml"
    policy.write_text(f"public_file_serving:\n  root: {root}\n  allow: [generated]\n")
    os.environ.update({
        "MEDIA_PIPELINE_URL": f"http://127.0.0.1:{matrix.server_port}",
        "LITELLM_PROXY_URL": f"http://127.0.0.1:{lite.server_port}",
        "AUDIOBOOK_ALLOWED_USERS": "chuck,dylan",
        "MEDIA_ROOT": str(root),
        "FILEBRIDGE_POLICY": str(policy),
        "UPLOAD_MAX_MB": "1",
    })
    import app as appmod
    appmod.app.state.client = httpx.AsyncClient()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=appmod.app), base_url="http://test"
    )

    def headers(token=None, **extra):
        value = dict(extra)
        if token:
            value["X-Api-Key"] = token
        return value

    try:
        # Raw upload returns immediately and never forwards caller credentials.
        response = await client.post(
            "/audiobook/upload", content=b"synthetic book bytes",
            headers=headers("chuck-test", **{
                "X-Book-Filename": "remote.txt", "X-User": "dylan",
            }),
        )
        assert response.status_code == 200, response.text
        submitted = response.json()
        assert submitted["job_id"] == "job-upload"
        assert "synthetic book bytes" not in response.text
        upload = STATE.uploads[-1]
        assert upload["fields"]["user"] == "chuck"
        assert "x-api-key" not in {k.lower() for k in upload["headers"]}
        assert "authorization" not in {k.lower() for k in upload["headers"]}
        job = STATE.jobs["job-upload"]
        job["status"] = "done"
        job["payload"] = {"text": "synthetic private payload"}
        job["error"] = "synthetic private job error"
        job["progress"] = {"label": "synthetic private progress"}
        job["output"] = {
            "m4b": "/home/chuck/data/comfyui/run/media_jobs/job-upload/audiobook.m4b",
            "text": "synthetic private book text",
            "source_path": "/home/chuck/workspace/synthetic-private-book.txt",
            "url": "synthetic-private-url",
            "nested": {"text": "synthetic nested text"},
            "chapters": "synthetic private chapter text",
            "manifest": "/home/chuck/workspace/synthetic-private-manifest",
            "preview": "https://example.invalid/media_jobs/job/audiobook.m4b",
            "cover": "media_jobs/job/%2e%2e/private",
            "provider": "synthetic private provider",
            "style_application": {"supported": False, "applied": False, "style_prompt": "private style", "reason": "private style reason"},
        }

        # Owner status/artifact; other and missing identities fail closed.
        status_response = await client.get("/audiobook/status/job-upload", headers=headers("chuck-test"))
        assert status_response.status_code == 200
        assert "synthetic private" not in status_response.text
        assert "private style" not in status_response.text
        assert "synthetic private chapter text" not in status_response.text
        assert "synthetic-private-manifest" not in status_response.text
        assert "example.invalid" not in status_response.text
        assert "%2e%2e" not in status_response.text
        assert "synthetic private provider" not in status_response.text
        assert "private style reason" not in status_response.text
        assert "synthetic-private-book.txt" not in status_response.text
        assert "synthetic-private-url" not in status_response.text
        public_status = status_response.json()
        assert "error" not in public_status
        assert "progress" not in public_status
        assert "source_path" not in public_status["output"]
        assert "url" not in public_status["output"]
        assert (await client.get("/audiobook/status/job-upload", headers=headers("dylan-test"))).status_code == 404
        assert (await client.get("/audiobook/status/job-upload", headers=headers("internal-test"))).status_code == 403
        assert (await client.get("/audiobook/status/job-upload")).status_code == 401
        artifact = await client.get("/audiobook/job-upload/artifact/m4b", headers=headers("chuck-test"))
        assert artifact.status_code == 200 and artifact.content == b"synthetic-audiobook-artifact"
        assert (await client.get("/audiobook/job-upload/artifact/m4b", headers=headers("dylan-test"))).status_code == 404
        assert all("authorization" not in {k.lower() for k in h} for h in STATE.file_requests)
        original_path = job["output"]["m4b"]
        job["output"]["m4b"] = "/home/chuck/data/comfyui/run/media_jobs/job-2/audiobook.m4b"
        assert (await client.get("/audiobook/job-upload/artifact/m4b", headers=headers("chuck-test"))).status_code == 502
        job["output"]["m4b"] = original_path

        # History is owner-scoped and includes both book and preview namespaces.
        chuck_history = await client.get("/audiobook/history", headers=headers("chuck-test"))
        dylan_history = await client.get("/audiobook/history", headers=headers("dylan-test"))
        assert chuck_history.status_code == dylan_history.status_code == 200
        chuck_ids = {row["job_id"] for row in chuck_history.json()["jobs"]}
        dylan_ids = {row["job_id"] for row in dylan_history.json()["jobs"]}
        assert "job-upload" in chuck_ids and "job-preview" in chuck_ids
        assert "job-2" not in chuck_ids and "job-1" not in dylan_ids
        assert "synthetic private" not in chuck_history.text
        assert "private style reason" not in chuck_history.text

        # Declared over-cap upload is rejected before Matrix sees it.
        before = len(STATE.uploads)
        too_big = await client.post(
            "/audiobook/upload", content=b"x",
            headers=headers("chuck-test", **{
                "X-Book-Filename": "large.txt", "Content-Length": str(1024 * 1024 + 1),
            }),
        )
        assert too_big.status_code == 413 and len(STATE.uploads) == before

        # Finished jobs are recovered from both durable ledger flows.
        STATE.live = False
        assert (await client.get("/audiobook/status/job-upload", headers=headers("chuck-test"))).status_code == 200
        assert (await client.get("/audiobook/status/job-preview", headers=headers("chuck-test"))).status_code == 200
        STATE.live = True
        print("audiobook edge identity/upload/owner/history/cap/ledger tests: PASS")
    finally:
        await client.aclose()
        await appmod.app.state.client.aclose()
        temp.cleanup()
        lite.shutdown()
        matrix.shutdown()
        lite.server_close()
        matrix.server_close()


if __name__ == "__main__":
    asyncio.run(main())
