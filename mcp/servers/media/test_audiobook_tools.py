#!/usr/bin/env python3
"""Isolated tests for the two media_audiobook MCP tool envelopes."""
from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from audiobook_pipeline_client import PipelineError
from audiobook_service import ServiceError
from audiobook_tools import register_audiobook_tools
from filebridge_client import FilebridgeClient


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self, *, name, description):
        def decorate(function):
            self.tools[name] = function
            return function
        return decorate


class FakeService:
    def __init__(self, root):
        self.outputs_root = root / "outputs"
        self.incoming_root = root / "incoming"
        self.workspace_root = root / "workspace"
        self.max_book_bytes = 100
        for path in (self.outputs_root, self.incoming_root, self.workspace_root):
            path.mkdir(parents=True, exist_ok=True)

    def authenticate(self, authorization):
        if not authorization:
            raise ServiceError("Authorization Bearer key required", 401, "unauthorized")
        if authorization == "Bearer missing":
            raise ServiceError("Authorization Bearer key required", 401, "unauthorized")
        if authorization == "Bearer internal":
            raise ServiceError("caller is not authorized for audiobooks", 403, "forbidden")
        return "chuck"


class FakeEdge:
    def __init__(self):
        self.calls = []

    def action(self, action, payload, authorization):
        self.calls.append(("action", action, payload, authorization))
        return {
            "record_id": "st_test", "staged_id": "st_test", "status": "done",
            "job_id": "job-1", "matrix_path": "/private/source.epub",
            "style_prompt": "private style", "output": {"m4b": "/private/book.m4b"},
            "job": {
                "job_id": "job-1", "flow": "audiobook", "status": "done",
                "output": {"m4b": "/private/book.m4b", "text": "private book"},
            },
        }

    def get_json(self, path, authorization):
        self.calls.append(("get", path, authorization))
        if "jobs?" in path:
            return {"count": 1, "jobs": [{
                "job_id": "job-1", "flow": "audiobook", "status": "done",
                "output": {"m4b": "/private/book.m4b"},
            }]}
        return {"record_id": "st_test", "upload_id": "up-test", "status": "staged"}

    def upload_file(self, source_path, **kwargs):
        self.calls.append(("upload", source_path, kwargs))
        return {
            "record_id": "st_test", "staged_id": "st_test", "status": "staged",
            "matrix_path": "/private/staged.epub",
        }

    def fetch_artifact(self, job_id, artifact, local_dir, authorization):
        self.calls.append(("fetch", job_id, artifact, local_dir, authorization))
        return {"job_id": job_id, "artifact": artifact, "local_path": str(Path(local_dir) / "book.m4b"), "size_bytes": 4}


class _ArtifactResponse:
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _size):
        return b"book"


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = FakeService(Path(self.temp.name))
        self.edge = FakeEdge()
        self.mcp = FakeMCP()
        register_audiobook_tools(
            self.mcp,
            service_getter=lambda: self.service,
            authorization_getter=lambda ctx: "Bearer test",
            edge_getter=lambda: self.edge,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_surface_and_response_allowlists(self):
        self.assertEqual(set(self.mcp.tools), {"media_audiobook", "media_audiobook_upload"})
        result = asyncio.run(self.mcp.tools["media_audiobook"](
            action="submit", staged_id="st_test", submission_id="sub-test",
            style_prompt="private style",
        ))
        self.assertEqual(result["job_id"], "job-1")
        self.assertNotIn("matrix_path", result)
        self.assertNotIn("style_prompt", result)
        self.assertNotIn("private book", str(result))
        self.assertNotIn("/private/book.m4b", str(result))
        self.assertEqual(self.edge.calls[0][2]["staged_id"], "st_test")
        self.assertNotIn("user", self.edge.calls[0][2])
        self.assertNotIn("client", self.edge.calls[0][2])

    def test_validation_and_edge_errors_are_structured(self):
        invalid = asyncio.run(self.mcp.tools["media_audiobook"](action="not-an-action"))
        self.assertEqual(invalid["code"], "invalid_request")
        ambiguous = asyncio.run(self.mcp.tools["media_audiobook"](
            action="status", job_id="job-1", upload_id="up-test"
        ))
        self.assertEqual(ambiguous["code"], "invalid_request")
        missing = asyncio.run(self.mcp.tools["media_audiobook_upload"]())
        self.assertEqual(missing["code"], "invalid_request")

        class BrokenEdge(FakeEdge):
            def get_json(self, path, authorization):
                raise PipelineError("GET /private -> secret upstream body", 502)

        self.edge = BrokenEdge()
        # edge_getter closes over the original fake; use a fresh registration.
        mcp = FakeMCP()
        register_audiobook_tools(
            mcp, service_getter=lambda: self.service,
            authorization_getter=lambda ctx: "Bearer test", edge_getter=lambda: self.edge,
        )
        result = asyncio.run(mcp.tools["media_audiobook"](action="history"))
        self.assertEqual(result["code"], "edge_error")
        self.assertNotIn("secret upstream", str(result))

    def test_artifact_destination_symlink_is_rejected(self):
        base = self.service.outputs_root
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        (base / "job-1").symlink_to(outside, target_is_directory=True)
        client = FilebridgeClient("http://127.0.0.1:1")
        with patch("urllib.request.urlopen", return_value=_ArtifactResponse()):
            with self.assertRaises(PipelineError):
                client.fetch_artifact("job-1", "m4b", str(base), "Bearer test")
        self.assertFalse((outside / "job-1.m4b").exists())

    def test_fetch_owner_symlink_is_rejected_before_edge(self):
        outside = Path(self.temp.name) / "outside-output"
        outside.mkdir()
        (self.service.outputs_root / "chuck").symlink_to(
            outside, target_is_directory=True,
        )
        result = asyncio.run(self.mcp.tools["media_audiobook"](
            action="fetch", job_id="job-1", artifact="m4b",
        ))
        self.assertEqual(result["code"], "edge_contract")
        self.assertFalse(any(call[0] == "fetch" for call in self.edge.calls))

    def test_upload_and_fetch_use_edge(self):
        source = self.service.workspace_root / "book.txt"
        source.write_bytes(b"book")
        uploaded = asyncio.run(self.mcp.tools["media_audiobook_upload"](
            source=str(source), upload_id="up-test", filename="book.txt"
        ))
        self.assertEqual(uploaded["staged_id"], "st_test")
        self.assertNotIn("matrix_path", uploaded)
        fetched = asyncio.run(self.mcp.tools["media_audiobook"](
            action="fetch", job_id="job-1", artifact="m4b"
        ))
        self.assertEqual(fetched["artifact"], "m4b")
        self.assertIn("local_path", fetched)
        self.assertTrue(any(call[0] == "fetch" for call in self.edge.calls))


if __name__ == "__main__":
    unittest.main()
