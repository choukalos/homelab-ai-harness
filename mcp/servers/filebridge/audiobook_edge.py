"""Authenticated audiobook HTTP face for the existing Filebridge edge.

The legacy Caddy /media/pipeline/audiobook/* mount is retired except for
owner-checked artifact bytes. Caddy checks its Chuck/Dylan key gate; this module
independently resolves the same key via LiteLLM /key/info and allows only
chuck/dylan on legacy reads. The new internal /media/audiobook/* routes
additionally permit explicitly configured agent principals. It never trusts a
caller-provided user field and never forwards X-Api-Key or Authorization to
Matrix.

The new staged upload is multipart through the Filebridge boundary and uses the
durable owner-scoped workflow journal before canonical Matrix submission. Matrix
remains the only OCR/ingestion/TTS worker; callers poll for job status.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from audiobook_pipeline_client import MatrixClient
from audiobook_service import ServiceError
from audiobook_workflow import WorkflowService


JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
CLIENT_RE = re.compile(r"^[A-Za-z0-9_./-]{1,120}$")
TERMINAL = {"done", "error", "timeout", "killed"}
ARTIFACTS = {"m4b", "manifest", "cover", "preview"}
PASSTHROUGH = (
    "content-type", "content-length", "content-disposition",
    "content-range", "accept-ranges",
)
MEDIA_JOBS_PREFIX = "/home/chuck/data/comfyui/run/media_jobs/"


class EdgeError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "code": code}, status_code=status)


def _is_audiobook_job(job: dict) -> bool:
    return job.get("flow") == "audiobook" or str(
        job.get("client") or ""
    ).startswith(("audiobook/", "preview/"))


def _job_id(job: dict) -> str:
    return str(job.get("job_id") or job.get("id") or "")


_PUBLIC_OUTPUT_FIELDS = frozenset({
    "m4b", "audiobook", "manifest", "cover", "audio", "preview",
    "chapters", "chapter_count", "duration_s", "resumed_chapters",
    "cover_embedded", "provider", "model", "voice", "status",
})
_PUBLIC_JOB_FIELDS = (
    "job_id", "flow", "status", "client", "user", "created", "started",
    "finished", "queue_position",
)
_PUBLIC_STYLE_STATUSES = frozenset({
    "unsupported", "supported", "applied", "not_applied", "pending", "failed",
})
_PUBLIC_JOB_STATUSES = frozenset({
    "queued", "pending", "running", "done", "completed", "error", "failed",
    "timeout", "killed", "cancelled", "staged", "submitting",
})
_PUBLIC_OUTPUT_PATH_FIELDS = frozenset({
    "m4b", "audiobook", "manifest", "cover", "audio", "preview",
})
_PUBLIC_OUTPUT_ID_FIELDS = frozenset({"provider", "model", "voice"})


def _public_status(value) -> str:
    return value if isinstance(value, str) and value in _PUBLIC_JOB_STATUSES else "unknown"


def _public_artifact_path(value) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 4096:
        return None
    decoded = value
    for _ in range(3):
        decoded = urllib.parse.unquote(decoded)
    if "\\" in decoded or "://" in decoded or any(ord(char) < 32 or ord(char) == 127 for char in decoded):
        return None
    if re.search(r"(?:^|/)\.\.(?:/|$)", decoded):
        return None
    if value.startswith(MEDIA_JOBS_PREFIX) or value.startswith("media_jobs/"):
        return value
    if re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", value):
        return value
    return None


def _public_style(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    result = {}
    for key in ("supported", "applied"):
        if isinstance(value.get(key), bool):
            result[key] = value[key]
    status = value.get("status")
    if isinstance(status, str) and status in _PUBLIC_STYLE_STATUSES:
        result["status"] = status
    for key in ("provider", "model"):
        item = value.get(key)
        if isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", item):
            result[key] = item
    return result


def _public_output(value) -> dict:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in _PUBLIC_OUTPUT_FIELDS:
        item = value.get(key)
        if key in _PUBLIC_OUTPUT_PATH_FIELDS:
            # Artifact locations are private to the owner-checked download
            # route; status/history never expose Matrix host paths.
            continue
        elif key in _PUBLIC_OUTPUT_ID_FIELDS:
            if isinstance(item, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", item):
                result[key] = item
        elif key == "status":
            if isinstance(item, str) and item in _PUBLIC_JOB_STATUSES:
                result[key] = item
        elif key in {"chapter_count", "duration_s", "resumed_chapters"}:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                result[key] = item
        elif key == "cover_embedded":
            if isinstance(item, bool):
                result[key] = item
        elif key == "chapters":
            if isinstance(item, int) and not isinstance(item, bool):
                result[key] = item
    style = _public_style(value.get("style_application"))
    if style is not None:
        result["style_application"] = style
    return result


def _job_view(job: dict) -> dict:
    """Owner-visible metadata, excluding payloads, source paths, and text."""
    # Error/progress objects are not public: they can contain paths or text.
    value = {key: job.get(key) for key in _PUBLIC_JOB_FIELDS if key in job}
    value["job_id"] = _job_id(job)
    if not JOB_ID_RE.fullmatch(value["job_id"]):
        value["job_id"] = ""
    if "status" in value:
        value["status"] = _public_status(value["status"])
    if "flow" in value and value["flow"] not in {"audiobook", "tts"}:
        value.pop("flow")
    if "client" in value and not (
        isinstance(value["client"], str) and CLIENT_RE.fullmatch(value["client"])
    ):
        value.pop("client")
    output = _public_output(job.get("output"))
    value["output"] = output
    value["style_application"] = output.get("style_application")
    return value


def _artifact_relative(host_path: str, job_id: str) -> str:
    if not isinstance(host_path, str) or not host_path:
        raise EdgeError(502, "matrix_contract", "Matrix returned an empty artifact path")
    decoded = host_path
    for _ in range(3):
        decoded = urllib.parse.unquote(decoded)
    if "\\" in decoded or "://" in decoded or any(ord(char) < 32 or ord(char) == 127 for char in decoded):
        raise EdgeError(502, "matrix_contract", "unsafe artifact path")
    if re.search(r"(?:^|/)\.\.(?:/|$)", decoded):
        raise EdgeError(502, "matrix_contract", "unsafe artifact path")
    if host_path.startswith(MEDIA_JOBS_PREFIX):
        rel = host_path[len(MEDIA_JOBS_PREFIX):]
    elif host_path.startswith("media_jobs/"):
        rel = host_path[len("media_jobs/"):]
    else:
        raise EdgeError(502, "matrix_contract", "artifact is outside Matrix media_jobs")
    parts = rel.split("/")
    if len(parts) < 2 or any(part in {"", ".", ".."} for part in parts):
        raise EdgeError(502, "matrix_contract", "unsafe artifact path")
    if parts[0] != job_id:
        raise EdgeError(502, "matrix_contract", "artifact job does not match job_id")
    return rel


def register_audiobook_routes(
    app,
    *,
    pipeline_url: str,
    litellm_url: str,
    allowed_users: set[str] | frozenset[str],
    max_bytes: int,
    request_logger: Callable,
    log_end: Callable,
    agent_users=(),
    state_root: str | None = None,
) -> None:
    """Register routes before app.mount('/', MCP), using existing edge logging."""
    pipeline_url = pipeline_url.rstrip("/")
    litellm_url = litellm_url.rstrip("/")
    family_users = frozenset(allowed_users)
    allowed_users = family_users | frozenset(agent_users)
    identity_cache: dict[str, tuple[str, float]] = {}
    workflow_service = None
    workflow_lock = threading.Lock()

    def workflow() -> WorkflowService:
        nonlocal workflow_service
        if workflow_service is None:
            with workflow_lock:
                if workflow_service is None:
                    workflow_service = WorkflowService(
                        Path(tempfile.gettempdir()) / "audiobook-edge",
                        state_root=state_root or "/home/chuck/workspace/audio-book/state",
                        matrix=MatrixClient(pipeline_url),
                        allowed_users=allowed_users,
                    )
        return workflow_service

    def token(request: Request) -> str:
        credential = request.headers.get("x-api-key")
        authorization = request.headers.get("authorization", "")
        if credential:
            return credential.strip()
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
        raise EdgeError(401, "unauthorized", "a verified caller key is required")

    async def identity(request: Request, allow_agents: bool = False) -> str:
        key = token(request)
        digest = hashlib.sha256(key.encode()).hexdigest()
        now = time.monotonic()
        cached = identity_cache.get(digest)
        if (
            cached
            and cached[1] > now
            and cached[0] in allowed_users
            and (allow_agents or cached[0] in family_users)
        ):
            return cached[0]
        try:
            response = await request.app.state.client.get(
                litellm_url + "/key/info",
                headers={"Authorization": "Bearer " + key},
                timeout=15,
            )
        except httpx.HTTPError as exc:
            raise EdgeError(503, "identity_unavailable", "caller identity is unavailable") from exc
        if response.status_code != 200:
            raise EdgeError(403, "forbidden", "caller identity could not be verified")
        try:
            info = response.json().get("info") or {}
        except (ValueError, AttributeError) as exc:
            raise EdgeError(503, "identity_unavailable", "caller identity is invalid") from exc
        user = info.get("user_id") if isinstance(info, dict) else None
        if user not in allowed_users or (not allow_agents and user not in family_users):
            raise EdgeError(403, "forbidden", "caller is not authorized for audiobooks")
        identity_cache[digest] = (user, now + 300)
        if len(identity_cache) > 256:
            oldest = min(identity_cache, key=lambda item: identity_cache[item][1])
            identity_cache.pop(oldest, None)
        return user

    async def json_get(request: Request, path: str) -> tuple[int, dict]:
        try:
            response = await request.app.state.client.get(pipeline_url + path, timeout=60)
        except httpx.HTTPError as exc:
            raise EdgeError(502, "matrix_unavailable", "Matrix is unavailable") from exc
        try:
            value = response.json()
        except ValueError as exc:
            raise EdgeError(502, "matrix_contract", "Matrix returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise EdgeError(502, "matrix_contract", "Matrix returned a non-object response")
        return response.status_code, value

    async def job_for_user(request: Request, job_id: str, user: str) -> dict:
        if not JOB_ID_RE.fullmatch(job_id):
            raise EdgeError(400, "invalid_id", "invalid job id")
        status, job = await json_get(
            request, "/jobs/" + urllib.parse.quote(job_id, safe="")
        )
        if status == 404:
            # Finished jobs are only in the durable ledger after a Matrix
            # restart.  Books use flow=audiobook; previews use flow=tts.
            job = {}
            for flow in ("audiobook", "tts"):
                query = urllib.parse.urlencode({"user": user, "flow": flow, "limit": 200})
                ledger_status, ledger = await json_get(request, "/jobs?" + query)
                if ledger_status != 200:
                    raise EdgeError(502, "matrix_unavailable", "Matrix job ledger is unavailable")
                job = next(
                    (item for item in ledger.get("jobs", [])
                     if _job_id(item) == job_id),
                    {},
                )
                if job:
                    break
            if not job:
                raise EdgeError(404, "not_found", "job not found for this user")
        elif status != 200:
            raise EdgeError(502, "matrix_unavailable", "Matrix job lookup failed")
        if not job or not _is_audiobook_job(job) or job.get("user") != user:
            raise EdgeError(404, "not_found", "job not found for this user")
        job["job_id"] = _job_id(job)
        if job["job_id"] != job_id:
            raise EdgeError(404, "not_found", "job not found for this user")
        return job

    def route_error(rlog, exc: EdgeError):
        log_end(rlog, exc.status, 0, 0)
        return _error(exc.status, exc.code, exc.message)

    def workflow_error(exc: Exception) -> EdgeError:
        if isinstance(exc, ServiceError):
            return EdgeError(exc.status, exc.code, str(exc))
        return EdgeError(502, "workflow_error", "audiobook workflow failed")

    @app.post("/media/audiobook/upload")
    async def edge_audiobook_upload(request: Request):
        rlog = request_logger(request, "Audiobook staged upload")
        upload = None
        try:
            user = await identity(request, allow_agents=True)
            declared = request.headers.get("content-length")
            if declared is not None:
                try:
                    length = int(declared)
                except ValueError as exc:
                    raise EdgeError(400, "invalid_length", "Content-Length must be an integer") from exc
                # Multipart overhead is small; the workflow enforces the exact
                # book-byte cap while streaming the parsed file.
                if length < 0 or length > max_bytes + 1024 * 1024:
                    raise EdgeError(413, "too_large", "book exceeds the upload cap")
            received = 0
            original_receive = request.receive

            async def limited_receive():
                nonlocal received
                message = await original_receive()
                if message.get("type") == "http.request":
                    received += len(message.get("body", b""))
                    if received > max_bytes + 1024 * 1024:
                        raise EdgeError(413, "too_large", "book exceeds the upload cap")
                return message

            # Starlette's multipart parser spools files; wrap its receive
            # channel so chunked bodies are capped before spooling as well.
            request._receive = limited_receive
            try:
                form = await request.form()
            except EdgeError:
                raise
            except Exception as exc:
                raise EdgeError(400, "invalid_multipart", "invalid multipart upload") from exc
            upload = form.get("file")
            if upload is None or not hasattr(upload, "file"):
                raise EdgeError(400, "invalid_multipart", "a book file is required")
            upload_id = form.get("upload_id") or request.headers.get("x-upload-id")
            filename = getattr(upload, "filename", None) or request.headers.get("x-book-filename") or "uploaded-book.epub"
            result = await asyncio.to_thread(
                workflow().stage_upload,
                user,
                upload_id=upload_id,
                filename=filename,
                stream=upload.file,
                content_length=getattr(upload, "size", None),
            )
            rlog.bytes_in = getattr(upload, "size", 0) or 0
            log_end(rlog, 202 if result.get("recovery_required") else 200, rlog.bytes_in, 0)
            return JSONResponse(result, status_code=202 if result.get("recovery_required") else 200)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook upload failed")
        finally:
            if upload is not None:
                try:
                    await upload.close()
                except Exception:
                    pass

    @app.post("/media/audiobook/actions")
    async def edge_audiobook_action(request: Request):
        rlog = request_logger(request, "Audiobook action")
        try:
            user = await identity(request, allow_agents=True)
            body = await request.body()
            if len(body) > 64 * 1024:
                raise EdgeError(413, "too_large", "action payload is too large")
            try:
                payload = json.loads(body)
            except (ValueError, UnicodeDecodeError) as exc:
                raise EdgeError(400, "invalid_json", "invalid JSON action") from exc
            if not isinstance(payload, dict):
                raise EdgeError(400, "invalid_json", "action must be a JSON object")
            action = payload.get("action")
            fields = {
                "submit": {
                    "staged_id", "submission_id", "voice", "style_prompt",
                    "max_chars", "retries", "ocr", "provider",
                },
                "resume": {
                    "resume_job_id", "submission_id", "voice", "style_prompt",
                    "max_chars", "retries", "ocr", "provider",
                },
                "preview": {"text", "voice", "style_prompt", "submission_id"},
            }
            if action not in fields:
                raise EdgeError(400, "invalid_action", "unknown audiobook action")
            if set(payload) - fields[action] - {"action"}:
                raise EdgeError(400, "invalid_payload", "action contains unsupported fields")
            kwargs = {key: value for key, value in payload.items() if key != "action"}
            if action == "submit":
                result = await asyncio.to_thread(workflow().submit_staged, user, **kwargs)
            elif action == "resume":
                result = await asyncio.to_thread(workflow().resume_new, user, **kwargs)
            else:
                result = await asyncio.to_thread(workflow().preview_new, user, **kwargs)
            log_end(rlog, 202 if result.get("recovery_required") else 200, 0, 0)
            return JSONResponse(result, status_code=202 if result.get("recovery_required") else 200)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook action failed")

    @app.get("/media/audiobook/jobs")
    async def edge_audiobook_history(request: Request):
        rlog = request_logger(request, "Audiobook history")
        try:
            user = await identity(request, allow_agents=True)
            try:
                limit = int(request.query_params.get("limit", 50))
            except ValueError as exc:
                raise EdgeError(400, "invalid_limit", "limit must be an integer") from exc
            result = await asyncio.to_thread(workflow().history, user, limit)
            log_end(rlog, 200, 0, 0)
            return JSONResponse(result)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook history failed")

    @app.get("/media/audiobook/jobs/{job_id}")
    async def edge_audiobook_status(request: Request, job_id: str):
        rlog = request_logger(request, "Audiobook status")
        try:
            user = await identity(request, allow_agents=True)
            try:
                wait = float(request.query_params.get("wait_seconds", 0))
            except ValueError as exc:
                raise EdgeError(400, "invalid_wait", "wait_seconds must be a number") from exc
            result = await asyncio.to_thread(
                workflow().status, user, job_id=job_id, wait_seconds=wait
            )
            log_end(rlog, 200, 0, 0)
            return JSONResponse(result)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook status failed")

    @app.get("/media/audiobook/submissions/{submission_id}")
    async def edge_audiobook_submission_status(request: Request, submission_id: str):
        rlog = request_logger(request, "Audiobook submission status")
        try:
            user = await identity(request, allow_agents=True)
            try:
                wait = float(request.query_params.get("wait_seconds", 0))
            except ValueError as exc:
                raise EdgeError(400, "invalid_wait", "wait_seconds must be a number") from exc
            result = await asyncio.to_thread(
                workflow().status, user, submission_id=submission_id, wait_seconds=wait
            )
            log_end(rlog, 200, 0, 0)
            return JSONResponse(result)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook submission status failed")

    @app.get("/media/audiobook/uploads/{upload_id}")
    async def edge_audiobook_upload_status(request: Request, upload_id: str):
        rlog = request_logger(request, "Audiobook upload status")
        try:
            user = await identity(request, allow_agents=True)
            result = await asyncio.to_thread(workflow().upload_status, user, upload_id)
            log_end(rlog, 200, 0, 0)
            return JSONResponse(result)
        except EdgeError as exc:
            return route_error(rlog, exc)
        except ServiceError as exc:
            return route_error(rlog, workflow_error(exc))
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook upload status failed")

    @app.get("/audiobook/history")
    async def audiobook_history(request: Request):
        rlog = request_logger(request, "Matrix audiobook history")
        try:
            user = await identity(request)
            merged = {}
            # Previews use Matrix flow=tts; books use flow=audiobook.  Filter
            # by the server-generated client namespace, never by caller input.
            for flow in ("audiobook", "tts"):
                query = urllib.parse.urlencode({"user": user, "flow": flow, "limit": 200})
                status, ledger = await json_get(request, "/jobs?" + query)
                if status != 200:
                    raise EdgeError(502, "matrix_unavailable", "Matrix history is unavailable")
                for job in ledger.get("jobs", []):
                    if job.get("user") != user or not _is_audiobook_job(job):
                        continue
                    jid = _job_id(job)
                    if jid and JOB_ID_RE.fullmatch(jid):
                        merged[jid] = job
            rows = [_job_view(job) for job in merged.values()]
            rows.sort(key=lambda row: row.get("finished") or row.get("created") or "", reverse=True)
            log_end(rlog, 200, 0, 0)
            return JSONResponse({"user": user, "count": len(rows), "jobs": rows})
        except EdgeError as exc:
            return route_error(rlog, exc)
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook history failed")

    @app.get("/audiobook/status/{job_id}")
    async def audiobook_status(request: Request, job_id: str):
        rlog = request_logger(request, "Matrix audiobook status")
        try:
            user = await identity(request)
            try:
                wait = max(0.0, min(float(request.query_params.get("wait_seconds", 0)), 25.0))
            except ValueError as exc:
                raise EdgeError(400, "invalid_wait", "wait_seconds must be a number") from exc
            deadline = time.monotonic() + wait
            while True:
                job = await job_for_user(request, job_id, user)
                if job.get("status") in TERMINAL or time.monotonic() >= deadline:
                    break
                await asyncio.sleep(min(2.0, max(0.0, deadline - time.monotonic())))
            log_end(rlog, 200, 0, 0)
            return JSONResponse(_job_view(job))
        except EdgeError as exc:
            return route_error(rlog, exc)
        except Exception:
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook status failed")

    @app.get("/media/audiobook/jobs/{job_id}/artifacts/{artifact}")
    async def edge_audiobook_artifact(request: Request, job_id: str, artifact: str):
        rlog = request_logger(request, "Audiobook artifact")
        upstream = None
        try:
            user = await identity(request, allow_agents=True)
            if artifact not in ARTIFACTS and artifact != "audiobook":
                raise EdgeError(400, "invalid_artifact", "unknown artifact")
            job = await asyncio.to_thread(workflow().job_for_user, user, job_id)
            if job.get("status") != "done":
                raise EdgeError(409, "job_not_done", "wait for done before fetching")
            output = job.get("output") if isinstance(job.get("output"), dict) else {}
            if artifact == "m4b":
                host_path = output.get("m4b") or output.get("audiobook")
            elif artifact == "preview":
                host_path = output.get("audio") or output.get("m4b") or output.get("audiobook")
            else:
                host_path = output.get(artifact)
            if not host_path:
                raise EdgeError(404, "artifact_not_found", "job has no requested artifact")
            rel = _artifact_relative(host_path, job_id)
            url = pipeline_url + "/files/" + urllib.parse.quote(rel, safe="")
            headers = {}
            if request.headers.get("range"):
                headers["range"] = request.headers["range"]
            try:
                upstream = await request.app.state.client.send(
                    request.app.state.client.build_request("GET", url, headers=headers),
                    stream=True,
                )
            except httpx.HTTPError as exc:
                raise EdgeError(502, "matrix_unavailable", "Matrix artifact is unavailable") from exc
            if upstream.status_code not in (200, 206):
                await upstream.aclose()
                upstream = None
                raise EdgeError(404, "artifact_not_found", "artifact not found")
            response_headers = {
                key: value for key, value in upstream.headers.items()
                if key.lower() in PASSTHROUGH
            }

            async def body():
                nonlocal upstream
                try:
                    async for chunk in upstream.aiter_bytes(chunk_size=64 * 1024):
                        rlog.bytes_out += len(chunk)
                        yield chunk
                finally:
                    await upstream.aclose()
                    log_end(rlog, upstream.status_code, 0, rlog.bytes_out)

            return StreamingResponse(
                body(), status_code=upstream.status_code, headers=response_headers
            )
        except EdgeError as exc:
            if upstream is not None:
                await upstream.aclose()
            return route_error(rlog, exc)
        except ServiceError as exc:
            if upstream is not None:
                await upstream.aclose()
            return route_error(rlog, workflow_error(exc))
        except Exception:
            if upstream is not None:
                await upstream.aclose()
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook artifact failed")

    @app.get("/audiobook/{job_id}/artifact/{artifact}")
    async def audiobook_artifact(request: Request, job_id: str, artifact: str):
        rlog = request_logger(request, "Matrix audiobook artifact")
        upstream = None
        try:
            user = await identity(request)
            if artifact not in ARTIFACTS:
                raise EdgeError(400, "invalid_artifact", "unknown artifact")
            job = await job_for_user(request, job_id, user)
            if job.get("status") != "done":
                raise EdgeError(409, "job_not_done", "wait for done before fetching")
            output = job.get("output") or {}
            if artifact == "m4b":
                host_path = output.get("m4b") or output.get("audiobook")
            elif artifact == "preview":
                host_path = output.get("audio") or output.get("m4b") or output.get("audiobook")
            else:
                host_path = output.get(artifact)
            if not host_path:
                raise EdgeError(404, "artifact_not_found", "job has no requested artifact")
            rel = _artifact_relative(host_path, job_id)
            url = pipeline_url + "/files/" + urllib.parse.quote(rel, safe="")
            headers = {}
            if request.headers.get("range"):
                headers["range"] = request.headers["range"]
            try:
                upstream = await request.app.state.client.send(
                    request.app.state.client.build_request("GET", url, headers=headers),
                    stream=True,
                )
            except httpx.HTTPError as exc:
                raise EdgeError(502, "matrix_unavailable", "Matrix artifact is unavailable") from exc
            if upstream.status_code != 200 and upstream.status_code != 206:
                await upstream.aclose()
                upstream = None
                raise EdgeError(404, "artifact_not_found", "artifact not found")
            response_headers = {
                key: value for key, value in upstream.headers.items()
                if key.lower() in PASSTHROUGH
            }

            async def body():
                nonlocal upstream
                try:
                    async for chunk in upstream.aiter_bytes(chunk_size=64 * 1024):
                        rlog.bytes_out += len(chunk)
                        yield chunk
                finally:
                    await upstream.aclose()
                    log_end(rlog, upstream.status_code, 0, rlog.bytes_out)

            return StreamingResponse(
                body(), status_code=upstream.status_code, headers=response_headers
            )
        except EdgeError as exc:
            if upstream is not None:
                await upstream.aclose()
            return route_error(rlog, exc)
        except Exception:
            if upstream is not None:
                await upstream.aclose()
            log_end(rlog, 500, 0, 0)
            return _error(500, "internal_error", "audiobook artifact failed")
