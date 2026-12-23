#!/usr/bin/env python3
"""Standalone isolated tests for the staged audiobook recovery workflow."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

from audiobook_pipeline_client import MEDIA_JOBS_PREFIX, PipelineError
from audiobook_service import ServiceError
from audiobook_workflow import WorkflowService


class FakeMatrix:
    def __init__(self):
        self.jobs = {}
        self.uploads = 0
        self.submissions = 0
        self.previews = 0
        self.resumes = 0
        self.fail_upload_transport = False
        self.fail_upload_http_status = None
        self.fail_submit_transport = False
        self.fail_submit_http_status = None
        self.create_then_fail_submit = False
        self.create_on_submit = True
        self.create_on_resume = True
        self.create_on_preview = True
        self.fail_resume_transport = False
        self.fail_preview_transport = False
        self.last_preview = None

    def stage_upload(self, source_path):
        self.uploads += 1
        if self.fail_upload_transport:
            raise PipelineError("private upstream path and payload")
        if self.fail_upload_http_status is not None:
            raise PipelineError("private upstream HTTP failure", self.fail_upload_http_status)
        return {"path": MEDIA_JOBS_PREFIX + f"uploads/upload-{self.uploads}.epub"}

    def submit_audiobook_source(self, source_path, **kwargs):
        self.submissions += 1
        jid = f"job-sub-{self.submissions}"
        job = {
            "job_id": jid, "flow": "audiobook", "user": kwargs["user"],
            "client": kwargs["client"], "status": "done",
            "output": {"m4b": MEDIA_JOBS_PREFIX + jid + "/book.m4b"},
        }
        if self.create_on_submit:
            self.jobs[jid] = job
        if self.create_then_fail_submit or self.fail_submit_transport:
            raise PipelineError("private upstream failure")
        if self.fail_submit_http_status is not None:
            raise PipelineError("private upstream HTTP failure", self.fail_submit_http_status)
        return {"job_id": jid}

    def submit_preview(self, text, **kwargs):
        self.previews += 1
        self.last_preview = {"text": text, **kwargs}
        jid = f"job-preview-{self.previews}"
        if self.create_on_preview:
            self.jobs[jid] = {
                "job_id": jid, "flow": "tts", "user": kwargs["user"],
                "client": kwargs["client"], "status": "done", "output": {},
            }
        if self.fail_preview_transport:
            raise PipelineError("private preview failure")
        return {"job_id": jid}

    def resume_audiobook(self, resume_job_id, **kwargs):
        self.resumes += 1
        jid = f"job-resume-{self.resumes}"
        if self.create_on_resume:
            self.jobs[jid] = {
                "job_id": jid, "flow": "audiobook", "user": kwargs["user"],
                "client": kwargs["client"], "status": "done", "output": {},
            }
        if self.fail_resume_transport:
            raise PipelineError("private resume failure")
        return {"job_id": jid}

    def job_status(self, job_id):
        if job_id not in self.jobs:
            raise PipelineError("not found", 404)
        return self.jobs[job_id]

    def list_jobs(self, user, flow="audiobook", limit=200, client=None):
        rows = [
            job for job in self.jobs.values()
            if (not user or job.get("user") == user)
            and (not flow or job.get("flow") == flow)
            and (not client or job.get("client") == client)
        ]
        return {"jobs": rows[-limit:]}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.matrix = FakeMatrix()
        self.service = WorkflowService(
            Path(self.temp.name) / "run",
            state_root=Path(self.temp.name) / "state",
            matrix=self.matrix,
            allowed_users={"chuck", "dylan", "agent-one"},
        )

    def tearDown(self):
        self.temp.cleanup()

    def stage(self, user="chuck", upload_id="up-test", data=b"book"):
        return self.service.stage_upload(
            user, upload_id=upload_id, filename="book.epub",
            stream=io.BytesIO(data), content_length=len(data),
        )

    def test_staging_is_owner_scoped_and_public(self):
        first = self.stage()
        self.assertEqual(first["status"], "staged")
        self.assertNotIn("matrix_path", first)
        self.assertNotIn("filename", first)
        again = self.stage()
        self.assertEqual(first["staged_id"], again["staged_id"])
        self.assertEqual(self.matrix.uploads, 1)
        self.assertEqual(self.service.upload_status("chuck", "up-test")["staged_id"], first["staged_id"])
        with self.assertRaises(ServiceError) as caught:
            self.service.upload_status("dylan", "up-test")
        self.assertEqual(caught.exception.status, 404)
        agent = self.stage(user="agent-one", upload_id="up-agent")
        self.assertEqual(agent["status"], "staged")

    def test_submit_retry_and_preview_style_boundary(self):
        staged = self.stage()
        result = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-test",
            style_prompt="private style text",
        )
        self.assertEqual(result["job_id"], "job-sub-1")
        self.assertNotIn("private style text", json.dumps(result))
        self.assertNotIn("matrix_path", json.dumps(result))
        again = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-test"
        )
        self.assertEqual(again["job_id"], result["job_id"])
        self.assertEqual(self.matrix.submissions, 1)
        preview = self.service.preview_new(
            "chuck", text="short narration", submission_id="sub-preview",
            style_prompt="private preview style",
        )
        self.assertEqual(preview["job_id"], "job-preview-1")
        self.assertNotIn("style_prompt", self.matrix.last_preview)
        self.assertNotIn("private preview style", json.dumps(preview))
        self.assertNotIn("short narration", json.dumps(preview))

    def test_lost_upload_is_unknown_then_explicit_retry(self):
        self.matrix.fail_upload_transport = True
        result = self.stage(upload_id="up-lost")
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(result["recovery_required"])
        self.assertNotIn("private upstream", json.dumps(result))
        self.assertEqual(self.service.upload_status("chuck", "up-lost")["status"], "unknown")
        same = self.stage(upload_id="up-lost")
        self.assertEqual(same["status"], "unknown")
        self.assertEqual(self.matrix.uploads, 1)
        self.matrix.fail_upload_transport = False
        retry = self.stage(upload_id="up-lost-retry")
        self.assertEqual(retry["status"], "staged")
        self.assertNotEqual(retry["staged_id"], result["staged_id"])
        self.assertEqual(self.matrix.uploads, 2)
        self.assertEqual(self.service.upload_status("chuck", "up-lost")["status"], "unknown")

    def test_lost_submission_recovers_from_active_and_ledger(self):
        staged = self.stage()
        self.matrix.create_then_fail_submit = True
        result = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-lost"
        )
        self.assertEqual(result["status"], "unknown")
        recovered = self.service.status("chuck", submission_id="sub-lost")
        self.assertEqual(recovered["job_id"], "job-sub-1")
        self.assertEqual(recovered["job"]["status"], "done")
        self.assertNotIn("m4b", json.dumps(recovered))
        with self.assertRaises(ServiceError) as caught:
            self.service.status("dylan", submission_id="sub-lost")
        self.assertEqual(caught.exception.status, 404)

    def test_uncertain_retry_does_not_duplicate_and_new_id_can_retry(self):
        staged = self.stage()
        self.matrix.create_on_submit = False
        self.matrix.fail_submit_transport = True
        first = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-uncertain"
        )
        self.assertEqual(first["status"], "unknown")
        same = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-uncertain"
        )
        self.assertEqual(same["status"], "unknown")
        self.assertEqual(self.matrix.submissions, 1)
        self.matrix.create_on_submit = True
        self.matrix.fail_submit_transport = False
        retry = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-explicit-retry"
        )
        self.assertEqual(retry["job_id"], "job-sub-2")
        self.assertEqual(self.matrix.submissions, 2)

    def test_resume_and_preview_retry_do_not_create_duplicate_records(self):
        staged = self.stage()
        submitted = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-base"
        )
        self.matrix.create_on_resume = False
        self.matrix.fail_resume_transport = True
        resumed = self.service.resume_new(
            "chuck", resume_job_id=submitted["job_id"], submission_id="sub-resume"
        )
        self.assertEqual(resumed["status"], "unknown")
        again = self.service.resume_new(
            "chuck", resume_job_id=submitted["job_id"], submission_id="sub-resume"
        )
        self.assertEqual(again["status"], "unknown")
        self.assertEqual(self.matrix.resumes, 1)
        self.assertEqual(len(self.service._records("chuck")), 2)

        self.matrix.create_on_preview = False
        self.matrix.fail_preview_transport = True
        preview = self.service.preview_new(
            "chuck", text="synthetic preview", submission_id="sub-preview-retry"
        )
        self.assertEqual(preview["status"], "unknown")
        again = self.service.preview_new(
            "chuck", submission_id="sub-preview-retry"
        )
        self.assertEqual(again["status"], "unknown")
        self.assertEqual(self.matrix.previews, 1)
        self.assertEqual(len(self.service._records("chuck")), 3)

    def test_uncertain_http_errors_do_not_authorize_duplicate_posts(self):
        self.matrix.fail_upload_http_status = 503
        upload = self.stage(upload_id="up-http-503")
        self.assertEqual(upload["status"], "unknown")
        self.matrix.fail_upload_http_status = 429
        upload = self.stage(upload_id="up-http-429")
        self.assertEqual(upload["status"], "unknown")

        self.matrix.fail_upload_http_status = None
        staged = self.stage(upload_id="up-http-submit")
        self.matrix.fail_submit_http_status = 500
        first = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-http-500"
        )
        self.assertEqual(first["status"], "unknown")
        again = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-http-500"
        )
        self.assertEqual(again["status"], "unknown")
        self.assertEqual(self.matrix.submissions, 1)
        recovered = self.service.status("chuck", submission_id="sub-http-500")
        self.assertEqual(recovered["job_id"], "job-sub-1")

    def test_staging_symlink_cannot_escape(self):
        outside = Path(self.temp.name) / "outside-upload"
        outside.mkdir()
        (self.service.incoming_root / "chuck").symlink_to(
            outside, target_is_directory=True,
        )
        with self.assertRaises(ServiceError):
            self.stage(upload_id="up-symlink")
        self.assertEqual(self.matrix.uploads, 0)
        self.assertFalse((outside / "book.epub").exists())

    def test_filename_control_characters_are_rejected(self):
        with self.assertRaises(ServiceError):
            self.service.stage_upload(
                "chuck", upload_id="up-control", filename="book\n.epub",
                stream=io.BytesIO(b"book"), content_length=4,
            )
        self.assertEqual(self.matrix.uploads, 0)

    def test_cross_owner_job_and_path_safety(self):
        staged = self.stage()
        result = self.service.submit_staged(
            "chuck", staged_id=staged["staged_id"], submission_id="sub-owner"
        )
        with self.assertRaises(ServiceError) as caught:
            self.service.job_for_user("dylan", result["job_id"])
        self.assertEqual(caught.exception.status, 404)
        history = self.service.history("chuck")
        self.assertNotIn("output", json.dumps(history))
        self.assertNotIn(MEDIA_JOBS_PREFIX, json.dumps(history))
        self.assertEqual(self.service.history("dylan")["count"], 0)


if __name__ == "__main__":
    unittest.main()
