"""Owner-scoped audiobook MCP tools on the shared media server.

The public tool surface is deliberately small: one versioned lifecycle/read
tool and one upload/recovery tool.  Matrix remains the OCR/ingestion/TTS worker;
Filebridge owns owner checks, staging journals, and artifact streaming.
"""
from __future__ import annotations

import asyncio
from functools import wraps
import logging
from pathlib import Path
import re
import tempfile
import urllib.parse
import uuid
from typing import Callable, Optional

from mcp.server.fastmcp import Context

from audiobook_access import audiobook_error_result
from audiobook_pipeline_client import PipelineError
from audiobook_service import ServiceError, _safe_filename
from audiobook_workflow import _public_job, _public_record
from filebridge_client import FilebridgeClient


logger = logging.getLogger("mcp_media.audiobooks")


def _clean_edge(value):
    """Apply a second response allowlist at the MCP serialization boundary."""
    if not isinstance(value, dict):
        return {}
    if "local_path" in value:
        return {
            key: value[key]
            for key in ("job_id", "artifact", "local_path", "size_bytes")
            if key in value
        }
    if "jobs" in value:
        rows = []
        for item in value.get("jobs", []) if isinstance(value.get("jobs"), list) else []:
            if not isinstance(item, dict):
                continue
            if any(key in item for key in ("record_id", "staged_id", "upload_id", "submission_id", "kind")):
                rows.append(_public_record(item))
            else:
                rows.append(_public_job(item))
        result = {"count": value.get("count", len(rows)), "jobs": rows}
        if isinstance(value.get("warning"), str):
            result["warning"] = value["warning"][:160]
        return result
    if "job" in value:
        result = _public_record(value)
        if isinstance(value.get("job"), dict):
            result["job"] = _public_job(value["job"])
        return result
    if any(key in value for key in ("record_id", "staged_id", "upload_id", "submission_id", "kind")):
        return _public_record(value)
    return _public_job(value)


def _edge_error(exc: PipelineError) -> dict:
    # PipelineError can contain an upstream path/body.  Never propagate it.
    return {
        "error": "Audiobook edge request failed",
        "code": "edge_error",
        "status": exc.status if isinstance(exc.status, int) else 502,
    }


def _safe_tool(function):
    """Keep validation and unexpected edge failures inside the safe envelope."""
    @wraps(function)
    async def wrapped(*args, **kwargs):
        try:
            return await function(*args, **kwargs)
        except PipelineError as exc:
            logger.error("audiobook edge failed (%s)", type(exc).__name__)
            return _edge_error(exc)
        except Exception as exc:
            if not isinstance(exc, ServiceError):
                logger.error("audiobook tool failed (%s)", type(exc).__name__)
            return audiobook_error_result(exc)
    return wrapped


def register_audiobook_tools(
    mcp,
    *,
    service_getter: Callable,
    authorization_getter: Callable[[Optional[Context]], Optional[str]],
    edge_getter: Callable | None = None,
) -> None:
    """Register the two owner-scoped tools on an existing FastMCP instance."""
    if edge_getter is None:
        edge_getter = FilebridgeClient

    async def caller(ctx: Optional[Context]):
        authorization = authorization_getter(ctx)
        service = service_getter()
        user = await asyncio.to_thread(service.authenticate, authorization)
        return service, user, authorization

    async def call(ctx: Optional[Context], operation, *args, **kwargs) -> dict:
        try:
            service, user, authorization = await caller(ctx)
            edge = edge_getter()
            result = await asyncio.to_thread(operation, edge, service, user, authorization, *args, **kwargs)
            return _clean_edge(result)
        except PipelineError as exc:
            logger.error("audiobook edge failed (%s)", type(exc).__name__)
            return _edge_error(exc)
        except Exception as exc:
            if not isinstance(exc, ServiceError):
                logger.error("audiobook tool failed (%s)", type(exc).__name__)
            return audiobook_error_result(exc)

    def action_payload(**kwargs) -> dict:
        return {key: value for key, value in kwargs.items() if value is not None}

    def lifecycle(edge, service, user, authorization, action, payload):
        return edge.action(action, payload, authorization)

    @mcp.tool(
        name="media_audiobook",
        description=(
            "Owner-scoped audiobook actions: submit a staged book, resume an "
            "audiobook, submit a short TTS preview, fetch an artifact, or read "
            "status/history. Provide submission_id/upload_id for crash recovery. "
            "Submissions return immediately; poll with the same owner key. "
            "Preview style_prompt is metadata only; Matrix /tts does not apply it."
        ),
    )
    @_safe_tool
    async def media_audiobook(
        action: str,
        staged_id: Optional[str] = None,
        upload_id: Optional[str] = None,
        submission_id: Optional[str] = None,
        job_id: Optional[str] = None,
        resume_job_id: Optional[str] = None,
        artifact: str = "m4b",
        text: Optional[str] = None,
        voice: Optional[str] = None,
        style_prompt: Optional[str] = None,
        max_chars: Optional[int] = None,
        retries: Optional[int] = None,
        ocr: Optional[bool] = None,
        provider: Optional[str] = None,
        limit: int = 50,
        wait_seconds: float = 0,
        ctx: Context = None,
    ) -> dict:
        if action in {"submit", "resume", "preview"}:
            if action == "submit":
                payload = action_payload(
                    staged_id=staged_id, submission_id=submission_id, voice=voice,
                    style_prompt=style_prompt, max_chars=max_chars, retries=retries,
                    ocr=ocr, provider=provider,
                )
            elif action == "resume":
                payload = action_payload(
                    resume_job_id=resume_job_id, submission_id=submission_id, voice=voice,
                    style_prompt=style_prompt, max_chars=max_chars, retries=retries,
                    ocr=ocr, provider=provider,
                )
            else:
                payload = action_payload(
                    text=text, submission_id=submission_id, voice=voice or "default",
                    style_prompt=style_prompt or "",
                )

            def operation(edge, service, user, authorization, *args, **kwargs):
                return lifecycle(edge, service, user, authorization, action, payload)

            return await call(ctx, operation)
        if action == "fetch":
            if not job_id:
                raise ServiceError("job_id is required for fetch")

            def operation(edge, service, user, authorization, *args, **kwargs):
                outputs_root = Path(service.outputs_root).resolve()
                service_root = Path(
                    getattr(service, "root", outputs_root.parent)
                ).resolve()
                try:
                    outputs_root.relative_to(service_root)
                except ValueError as exc:
                    raise ServiceError("unsafe artifact output root", 502, "edge_contract") from exc
                local_dir = (outputs_root / user).resolve()
                try:
                    local_dir.relative_to(outputs_root)
                except ValueError as exc:
                    raise ServiceError("unsafe artifact output directory", 502, "edge_contract") from exc
                result = edge.fetch_artifact(job_id, artifact, str(local_dir), authorization)
                if not isinstance(result, dict) or result.get("job_id") != job_id or result.get("artifact") != artifact:
                    raise ServiceError("artifact response did not match the requested job", 502, "edge_contract")
                try:
                    local_path = Path(result.get("local_path", "")).resolve()
                    local_path.relative_to(local_dir)
                except (OSError, ValueError) as exc:
                    raise ServiceError("artifact response has an unsafe local path", 502, "edge_contract") from exc
                result = dict(result)
                result["local_path"] = str(local_path)
                return result

            return await call(ctx, operation)
        if action == "status":
            identifiers = [value is not None for value in (job_id, upload_id, submission_id)]
            if sum(identifiers) != 1:
                raise ServiceError("provide exactly one job_id, upload_id, or submission_id")
            if job_id is not None:
                path = "/media/audiobook/jobs/" + urllib.parse.quote(job_id, safe="")
            elif upload_id is not None:
                path = "/media/audiobook/uploads/" + urllib.parse.quote(upload_id, safe="")
            else:
                path = "/media/audiobook/submissions/" + urllib.parse.quote(submission_id, safe="")
            path += "?" + urllib.parse.urlencode({"wait_seconds": wait_seconds})

            def operation(edge, service, user, authorization, *args, **kwargs):
                return edge.get_json(path, authorization)

            return await call(ctx, operation)
        if action == "history":
            def operation(edge, service, user, authorization, *args, **kwargs):
                return edge.get_json(
                    "/media/audiobook/jobs?" + urllib.parse.urlencode({"limit": limit}),
                    authorization,
                )

            return await call(ctx, operation)
        raise ServiceError("unknown audiobook action")

    @mcp.tool(
        name="media_audiobook_upload",
        description=(
            "Stage one EPUB/MOBI/PDF/TXT/MD book through the authenticated "
            "Filebridge boundary and return an opaque staged_id. Local sources "
            "must be under the media workspace; http(s) sources use the guarded "
            "egress path. status_only=true retrieves owner-scoped upload recovery "
            "status by upload_id. Raw Matrix paths are never returned."
        ),
    )
    @_safe_tool
    async def media_audiobook_upload(
        source: Optional[str] = None,
        filename: Optional[str] = None,
        upload_id: Optional[str] = None,
        status_only: bool = False,
        ctx: Context = None,
    ) -> dict:
        if status_only:
            if not upload_id or source:
                raise ServiceError("status_only requires upload_id and no source")

            def operation(edge, service, user, authorization, *args, **kwargs):
                return edge.get_json(
                    "/media/audiobook/uploads/" + urllib.parse.quote(upload_id, safe=""),
                    authorization,
                )

            return await call(ctx, operation)
        if not source:
            raise ServiceError("source is required")
        upload_id = upload_id or "up_" + uuid.uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", upload_id):
            raise ServiceError("invalid upload id", 400, "invalid_id")

        def operation(edge, service, user, authorization, *args, **kwargs):
            parsed = urllib.parse.urlsplit(source)
            if parsed.scheme in {"http", "https"}:
                # Reuse the existing redirect/DNS/egress guarded downloader.
                with tempfile.TemporaryDirectory(
                    prefix="audiobook-edge-", dir=service.incoming_root
                ) as temporary:
                    name = _safe_filename(filename or Path(parsed.path).name or "uploaded-book.epub")
                    destination = Path(temporary) / name
                    service._download_url(source, destination)
                    return edge.upload_file(
                        str(destination), upload_id=upload_id, filename=name,
                        authorization=authorization,
                    )
            # Local paths are validated and size-checked without reading content.
            try:
                resolved = Path(source).resolve(strict=True)
                resolved.relative_to(service.workspace_root)
            except ValueError as exc:
                raise ServiceError(
                    "local book source must be under /home/chuck/workspace",
                    400, "source_outside_workspace",
                ) from exc
            except OSError as exc:
                raise ServiceError("local book source does not exist", 400, "source_not_found") from exc
            try:
                valid_file = resolved.is_file() and resolved.stat().st_size <= service.max_book_bytes
            except OSError as exc:
                raise ServiceError("local book source does not exist", 400, "source_not_found") from exc
            if not valid_file:
                raise ServiceError("local book source is invalid or too large", 400, "source_not_found")
            name = _safe_filename(filename or resolved.name)
            return edge.upload_file(
                str(resolved), upload_id=upload_id, filename=name,
                authorization=authorization,
            )

        return await call(ctx, operation)
