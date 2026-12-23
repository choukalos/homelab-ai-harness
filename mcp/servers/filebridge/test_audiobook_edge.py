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
        self.post_paths = []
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
        users = {"chuck-test": "chuck", "dylan-test": "dylan", "agent-test": "agent-one"}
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
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        STATE.post_paths.append(self.path)
        if self.path == "/upload":
            # Synthetic staging response; never echo the uploaded bytes.
            self.send_json(200, {"path": "/home/chuck/data/comfyui/run/media_jobs/uploads/synthetic.epub"})
            return
        if self.path == "/audiobook":
            payload = json.loads(body)
            jid = "job-new-" + str(len(STATE.jobs))
            STATE.jobs[jid] = State.job(
                jid, payload.get("user"), payload.get("client"), "audiobook"
            )
            STATE.jobs[jid]["status"] = "done"
            STATE.jobs[jid]["output"] = {
                "m4b": f"/home/chuck/data/comfyui/run/media_jobs/{jid}/audiobook.m4b"
            }
            # Exercise the Matrix id/job_id-null compatibility shape.
            self.send_json(200, {"id": jid, "job_id": None})
            return
        if self.path == "/tts":
            payload = json.loads(body)
            jid = "job-new-preview-" + str(len(STATE.jobs))
            STATE.jobs[jid] = State.job(jid, payload.get("user"), payload.get("client"), "tts")
            STATE.jobs[jid]["status"] = "done"
            self.send_json(200, {"id": jid, "job_id": None})
            return
        self.send_json(404, {"error": "not found"})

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
        "AUDIOBOOK_AGENT_USERS": "agent-one",
        "AUDIOBOOK_STATE_ROOT": str(root / "recovery-state"),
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
        # The retired raw intake returns 404 and never reaches Matrix.
        legacy = await client.post(
            "/audiobook/upload", content=b"synthetic book bytes",
            headers=headers("chuck-test", **{
                "X-Book-Filename": "remote.txt", "X-User": "dylan",
            }),
        )
        assert legacy.status_code == 404, legacy.text
        assert "/audiobook/upload" not in STATE.post_paths
        # Seed a synthetic job for the retained owner-scoped read/artifact routes.
        job_id = "job-upload"
        STATE.jobs[job_id] = State.job(job_id, "chuck", "audiobook/book-upload", "audiobook")
        job = STATE.jobs[job_id]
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

        # Retired intake stays 404 even with an oversized declared body; the
        # generic relay's cap tests remain separate and unchanged.
        before = len(STATE.post_paths)
        too_big = await client.post(
            "/audiobook/upload", content=b"x",
            headers=headers("chuck-test", **{
                "X-Book-Filename": "large.txt", "Content-Length": str(1024 * 1024 + 1),
            }),
        )
        assert too_big.status_code == 404 and len(STATE.post_paths) == before

        # Finished jobs are recovered from both durable ledger flows.
        STATE.live = False
        assert (await client.get("/audiobook/status/job-upload", headers=headers("chuck-test"))).status_code == 200
        assert (await client.get("/audiobook/status/job-preview", headers=headers("chuck-test"))).status_code == 200
        STATE.live = True
        # New staged/action/read routes use the same owner boundary.
        staged_response = await client.post(
            "/media/audiobook/upload",
            data={"upload_id": "up-new"},
            files={"file": ("synthetic.txt", b"synthetic staged book", "text/plain")},
            headers=headers("chuck-test"),
        )
        assert staged_response.status_code == 200, staged_response.text
        staged = staged_response.json()
        assert staged["status"] == "staged" and "matrix_path" not in staged
        action_response = await client.post(
            "/media/audiobook/actions",
            json={
                "action": "submit", "staged_id": staged["staged_id"],
                "submission_id": "sub-new", "style_prompt": "private-style-text",
            },
            headers=headers("chuck-test"),
        )
        assert action_response.status_code == 200, action_response.text
        submitted_new = action_response.json()
        new_job_id = submitted_new["job_id"]
        assert new_job_id and "private-style-text" not in action_response.text
        assert "matrix_path" not in action_response.text and "output" not in action_response.text
        recovered = await client.get(
            "/media/audiobook/submissions/sub-new", headers=headers("chuck-test")
        )
        assert recovered.status_code == 200 and recovered.json()["job_id"] == new_job_id
        assert "private-style-text" not in recovered.text
        artifact = await client.get(
            f"/media/audiobook/jobs/{new_job_id}/artifacts/m4b",
            headers=headers("chuck-test"),
        )
        assert artifact.status_code == 200 and artifact.content == b"synthetic-audiobook-artifact"
        assert (await client.get(
            f"/media/audiobook/jobs/{new_job_id}/artifacts/m4b", headers=headers("dylan-test")
        )).status_code == 404
        new_history = await client.get("/media/audiobook/jobs", headers=headers("chuck-test"))
        assert new_history.status_code == 200
        assert new_job_id in {row["job_id"] for row in new_history.json()["jobs"]}
        assert "output" not in new_history.text and "private-style-text" not in new_history.text

        # Internal agent keys are opt-in for the new routes only; legacy family
        # routes and all missing/unknown identities remain fail-closed.
        agent_upload = await client.post(
            "/media/audiobook/upload",
            data={"upload_id": "up-agent"},
            files={"file": ("agent.txt", b"synthetic agent book", "text/plain")},
            headers=headers("agent-test"),
        )
        assert agent_upload.status_code == 200, agent_upload.text
        assert (await client.get(
            "/audiobook/status/job-1", headers=headers("agent-test")
        )).status_code == 403
        assert (await client.post(
            "/media/audiobook/upload",
            data={"upload_id": "up-missing"},
            files={"file": ("missing.txt", b"x", "text/plain")},
        )).status_code == 401
        assert (await client.post(
            "/media/audiobook/upload",
            data={"upload_id": "up-internal"},
            files={"file": ("internal.txt", b"x", "text/plain")},
            headers=headers("internal-test"),
        )).status_code == 403
        print("audiobook edge legacy-retirement/identity/upload/owner/history/ledger tests: PASS")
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
