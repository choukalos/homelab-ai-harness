#!/usr/bin/env python3
"""Real shared-mcp_media SSE auth + generic-side-door tests (isolated).

Uses loopback fake LiteLLM/Matrix servers and an ephemeral uvicorn listener;
never touches the production Matrix queue or GPU.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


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
        user = users.get(token, "internal-service")
        body = json.dumps({"info": {"user_id": user}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MatrixHandler(BaseHTTPRequestHandler):
    jobs = {
        "job-1": {
            "job_id": "job-1", "flow": "audiobook", "user": "chuck",
            "client": "audiobook/book-1", "status": "done",
            "output": {"m4b": "/home/chuck/data/comfyui/run/media_jobs/job-1/audiobook.m4b"},
        },
        "job-generic": {
            "job_id": "job-generic", "flow": "image", "user": "internal-service",
            "client": "pi/generic", "status": "done", "output": {},
        },
    }
    file_requests = 0
    hide_live = False
    ledger_queries = []

    def log_message(self, *args):
        pass

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/health":
            self.send_json(200, {
                "ok": True, "features": ["audiobook"], "pending": 1,
                "running": [self.jobs["job-1"]], "queued": [],
                "queue": {"counts": {"running": 1, "queued": 0}, "queued_jobs": [], "oldest_queued": None},
            })
            return
        if parsed.path == "/voices":
            self.send_json(200, {"voices": [{"name": "default", "description": "Default"}]})
            return
        if parsed.path == "/media/audiobook/jobs":
            self.send_json(200, {"count": 1, "jobs": [{
                "job_id": "job-1", "flow": "audiobook", "status": "done",
                "client": "audiobook/book-1",
            }]})
            return
        if parsed.path == "/jobs":
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            user = query.get("user", [None])[0]
            flow = query.get("flow", [None])[0]
            type(self).ledger_queries.append((user, flow))
            jobs = [job for job in self.jobs.values()
                    if (not user or job.get("user") == user)
                    and (not flow or job.get("flow") == flow)]
            self.send_json(200, {"count": len(jobs), "jobs": jobs})
            return
        if parsed.path.startswith("/jobs/"):
            jid = urllib.parse.unquote(parsed.path.rsplit("/", 1)[-1])
            if jid in self.jobs and not type(self).hide_live:
                self.send_json(200, self.jobs[jid])
            else:
                self.send_json(404, {"error": "not found"})
            return
        if parsed.path.startswith("/files/"):
            type(self).file_requests += 1
            self.send_json(200, {"should_not_be_reached": True})
            return
        self.send_json(404, {"error": "not found"})


async def main():
    lite = ThreadingHTTPServer(("127.0.0.1", 0), LiteHandler)
    matrix = ThreadingHTTPServer(("127.0.0.1", 0), MatrixHandler)
    for server in (lite, matrix):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ.update({
        "LITELLM_PROXY_URL": f"http://127.0.0.1:{lite.server_port}",
        "MEDIA_PIPELINE_URL": f"http://127.0.0.1:{matrix.server_port}",
        "FILEBRIDGE_URL": f"http://127.0.0.1:{matrix.server_port}",
        "AUDIOBOOK_WORKSPACE": "/tmp/shared-audiobook-test",
        "AUDIOBOOK_WORKSPACE_ROOT": "/tmp",
        "MEDIA_USER": "chuck",
    })
    import uvicorn
    from mcp import ClientSession
    from mcp.client.sse import sse_client
    import server

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    uv = uvicorn.Server(uvicorn.Config(
        server.mcp.sse_app(), host="127.0.0.1", port=port, log_level="error"
    ))
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    for _ in range(100):
        if uv.started:
            break
        time.sleep(0.05)
    assert uv.started

    async def call(token):
        headers = {"Authorization": "Bearer " + token} if token else {}
        async with sse_client(
            f"http://127.0.0.1:{port}/sse", headers=headers,
            timeout=20, sse_read_timeout=20,
        ) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = {tool.name for tool in listed.tools}
                result = await session.call_tool("media_audiobook", {"action": "history"})
                text = " ".join(getattr(item, "text", "") for item in (result.content or []))
                try:
                    value = json.loads(text)
                except json.JSONDecodeError:
                    value = {"raw": text}
                return names, value

    try:
        for token, expected in (("chuck-test", "chuck"), ("dylan-test", "dylan")):
            names, value = await call(token)
            assert len([name for name in names if name.startswith("media_audiobook")]) == 2
            assert not any(name.startswith("audiobook_") for name in names)
            assert value.get("count") == 1, value
        for token, expected_status in ((None, 401), ("internal-test", 403)):
            names, value = await call(token)
            assert not any(name.startswith("media_audiobook") for name in names)
            assert value.get("status") == expected_status, value

        # Generic media cannot fetch or poll an audiobook job, even as Chuck.
        # Hide the live route too: the guard must recover the job from the
        # durable ledger with no user filter rather than failing open.
        MatrixHandler.hide_live = True
        MatrixHandler.ledger_queries.clear()
        async with sse_client(
            f"http://127.0.0.1:{port}/sse",
            headers={"Authorization": "Bearer chuck-test"}, timeout=20, sse_read_timeout=20,
        ) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                fetched = await session.call_tool("media_fetch", {
                    "host_path": "/home/chuck/data/comfyui/run/media_jobs/job-1/audiobook.m4b"
                })
                text = fetched.content[0].text
                value = json.loads(text)
                assert value.get("status") == 403 and value.get("code") == "audiobook_forbidden", value
                polled = await session.call_tool("media_job_result", {"job_id": "job-1"})
                value = json.loads(polled.content[0].text)
                assert value.get("status") == 403, value
                listed = await session.call_tool("media_list_jobs", {"status": "all"})
                value = json.loads(listed.content[0].text)
                ids = {row["job_id"] for row in value["jobs"]}
                assert "job-generic" in ids and "job-1" not in ids, value
                assert MatrixHandler.file_requests == 0
                assert any(
                    user is None and flow in {"audiobook", "tts"}
                    for user, flow in MatrixHandler.ledger_queries
                ), MatrixHandler.ledger_queries
                MatrixHandler.hide_live = False
        print("shared mcp_media SSE auth + generic-side-door tests: PASS")
    finally:
        uv.should_exit = True
        thread.join(timeout=5)
        lite.shutdown()
        matrix.shutdown()
        lite.server_close()
        matrix.server_close()


if __name__ == "__main__":
    asyncio.run(main())
