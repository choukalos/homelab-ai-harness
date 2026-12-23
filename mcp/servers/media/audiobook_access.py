"""Audiobook isolation for the shared mcp_media server.

The audiobook tools have their own caller/owner checks in audiobook_service.
This module closes the other side of the boundary: generic media tools must
not become a second path to audiobook jobs, inputs, manifests, or artifacts.
Generic media jobs keep their existing behavior; audiobook-flow jobs are
rejected by reference checks and hidden from generic job/queue listings.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Callable, Iterable

from audiobook_pipeline_client import PipelineError
from audiobook_service import ServiceError


AUDIOBOOK_TOOL_PREFIX = "media_audiobook"
AUDIOBOOK_CLIENT_PREFIXES = ("audiobook/", "preview/")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
# Matches both media_jobs/<id>/... and an absolute path containing that root.
JOB_PATH_RE = re.compile(r"(?:^|/)media_jobs/([A-Za-z0-9_-]{1,80})(?:/|$)")
# Bare job ids are accepted by media_job_result/media_kill_job/media_pull and
# by several path-oriented tools.  Only these fields are treated as bare ids;
# arbitrary prompts and prose are never looked up as jobs.
BARE_JOB_FIELDS = {
    "job_id", "resume_job_id", "path", "host_path", "source", "local_file",
    "video", "audio", "image", "keyframe", "end_keyframe", "file",
}


def is_audiobook_job(job: dict | None) -> bool:
    """Whether Matrix metadata belongs to the audiobook/preview namespace."""
    if not isinstance(job, dict):
        return False
    if job.get("flow") == "audiobook":
        return True
    return str(job.get("client") or "").startswith(AUDIOBOOK_CLIENT_PREFIXES)


def _walk_refs(value: Any, key: str | None = None) -> Iterable[str]:
    if isinstance(value, dict):
        for child_key, child in value.items():
            yield from _walk_refs(child, str(child_key))
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            yield from _walk_refs(child, key)
        return
    if not isinstance(value, str):
        return
    # Explicit path references are unambiguous, wherever they occur in a
    # nested shot/manifest structure.
    for match in JOB_PATH_RE.finditer(value):
        yield match.group(1)
    if key in BARE_JOB_FIELDS and JOB_ID_RE.fullmatch(value):
        yield value


def _without_nested_audiobook(value: Any) -> Any:
    """Recursively remove audiobook job records from a generic result."""
    if is_audiobook_job(value):
        return None
    if isinstance(value, dict):
        filtered = {}
        for key, child in value.items():
            child = _without_nested_audiobook(child)
            if child is not None:
                filtered[key] = child
        return filtered
    if isinstance(value, list):
        return [
            filtered for child in value
            if (filtered := _without_nested_audiobook(child)) is not None
        ]
    return value


def generic_references(name: str, arguments: dict) -> list[str]:
    """Return job references which could reach an audiobook artifact.

    media_list_jobs/media_queue_status are handled by result filtering, not
    reference lookup.  All other generic tools are scanned recursively so
    nested assemble/shot references cannot bypass the boundary.
    """
    if name in {"media_list_jobs", "media_queue_status"}:
        return []
    return list(dict.fromkeys(_walk_refs(arguments or {})))


class AudiobookAccessGuard:
    """Reject generic-media access to audiobook jobs and filter job views.

    ``service_factory`` is lazy: ordinary media calls do not create the
    audiobook state directory or contact LiteLLM unless a job reference needs
    to be classified.
    """

    def __init__(self, service_factory: Callable[[], Any]):
        self._service_factory = service_factory

    def _job(self, job_id: str) -> dict | None:
        service = self._service_factory()
        matrix = service.matrix
        try:
            job = matrix.job_status(job_id)
        except PipelineError as exc:
            if exc.status != 404:
                raise ServiceError(
                    "Matrix job metadata is unavailable; refusing generic media access",
                    503, "matrix_unavailable",
                ) from exc
            job = None
        if job is None:
            # Matrix's single-job route only knows the live registry.  Finished
            # jobs are in the durable ledger, so check that before allowing a
            # path through the generic media surface.
            try:
                for flow in ("audiobook", "tts"):
                    ledger = matrix.list_jobs(user="", flow=flow, limit=200)
                    job = next(
                        (item for item in ledger.get("jobs", [])
                         if str(item.get("job_id") or item.get("id")) == job_id),
                        None,
                    )
                    if job is not None:
                        break
            except PipelineError as exc:
                raise ServiceError(
                    "Matrix audiobook ledger is unavailable; refusing generic media access",
                    503, "matrix_unavailable",
                ) from exc
        if job is not None:
            actual_id = str(job.get("job_id") or job.get("id") or "")
            if not actual_id or actual_id != job_id:
                raise ServiceError(
                    "Matrix returned mismatched job metadata; refusing generic media access",
                    502, "matrix_contract",
                )
            job["job_id"] = actual_id
        return job

    def check_generic_call(self, name: str, arguments: dict) -> None:
        """Raise ServiceError if a generic call names an audiobook job."""
        if name == "media_list_jobs":
            flow = str((arguments or {}).get("flow") or "")
            client = str((arguments or {}).get("client") or "")
            if flow == "audiobook" or client.startswith(AUDIOBOOK_CLIENT_PREFIXES):
                raise ServiceError(
                    "audiobook history is only available through media_audiobook",
                    403, "audiobook_forbidden",
                )
            return
        if name == "media_queue_status":
            return
        for job_id in generic_references(name, arguments or {}):
            job = self._job(job_id)
            if is_audiobook_job(job):
                raise ServiceError(
                    "audiobook jobs and artifacts are only available through media_audiobook tools",
                    403, "audiobook_forbidden",
                )

    def filter_result(self, name: str, result: Any) -> Any:
        """Hide audiobook records from generic list/queue responses.

        This is deliberately unconditional: even Chuck/Dylan use the dedicated
        audiobook history/status/fetch tools, so a generic client cannot be a
        cross-user or public-link side door.
        """
        if not isinstance(result, dict):
            return result
        value = _without_nested_audiobook(copy.deepcopy(result))
        if value is None:
            return {}
        if name == "media_list_jobs":
            jobs = value.get("jobs")
            if isinstance(jobs, list):
                jobs[:] = [
                    _without_nested_audiobook(job)
                    for job in jobs
                    if not is_audiobook_job(job)
                ]
                value["count"] = len(jobs)
            return value
        if name == "media_queue_status":
            for key in ("running", "queued"):
                rows = value.get(key)
                if isinstance(rows, list):
                    rows[:] = [
                        _without_nested_audiobook(row)
                        for row in rows
                        if not is_audiobook_job(row)
                    ]
            queue = value.get("queue")
            if isinstance(queue, dict):
                rows = queue.get("queued_jobs")
                if isinstance(rows, list):
                    rows[:] = [
                        _without_nested_audiobook(row)
                        for row in rows
                        if not is_audiobook_job(row)
                    ]
                oldest = queue.get("oldest_queued")
                if is_audiobook_job(oldest):
                    queue["oldest_queued"] = None
                counts = queue.get("counts")
                if isinstance(counts, dict):
                    running = value.get("running")
                    queued = value.get("queued")
                    if isinstance(running, list) and isinstance(queued, list):
                        counts["running"] = len(running)
                        counts["queued"] = len(queued)
            if isinstance(value.get("running"), list) and isinstance(value.get("queued"), list):
                value["pending"] = len(value["running"]) + len(value["queued"])
            return value
        return result


def audiobook_error_result(exc: Exception) -> dict:
    """Safe structured error for MCP tool calls (never includes credentials)."""
    if isinstance(exc, ServiceError):
        return {"error": str(exc), "code": exc.code, "status": exc.status}
    if isinstance(exc, PipelineError):
        # Matrix error bodies can contain payloads or paths; never relay them.
        return {"error": "Matrix request failed", "code": "matrix_error", "status": exc.status or 502}
    return {"error": "internal audiobook bridge error", "code": "internal_error", "status": 500}
