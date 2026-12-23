"""The seven Chuck/Dylan audiobook MCP tools on the shared media server.

No tool accepts a user identity from the model.  Every call resolves the
forwarded LiteLLM key through AudiobookService, which has no default-user
fallback.  Matrix remains the OCR/ingestion/TTS worker.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Optional

from mcp.server.fastmcp import Context

from audiobook_access import audiobook_error_result
from audiobook_pipeline_client import PipelineError
from audiobook_service import ServiceError


logger = logging.getLogger("mcp_media.audiobooks")


def register_audiobook_tools(
    mcp,
    *,
    service_getter: Callable,
    authorization_getter: Callable[[Optional[Context]], Optional[str]],
) -> None:
    """Register audiobook tools on an existing FastMCP instance."""

    async def call(ctx: Optional[Context], method: str, **kwargs) -> dict:
        try:
            service = service_getter()
            user = await asyncio.to_thread(
                service.authenticate, authorization_getter(ctx)
            )
            return await asyncio.to_thread(getattr(service, method), user, **kwargs)
        except Exception as exc:
            if not isinstance(exc, (ServiceError, PipelineError)):
                logger.error("audiobook tool failed (%s)", type(exc).__name__)
            return audiobook_error_result(exc)

    @mcp.tool(
        name="audiobook_submit",
        description=(
            "Stage and submit a book for Matrix audiobook narration. book is "
            "a local file under /home/chuck/workspace or an http(s) URL; alternatively "
            "pass the book_id returned by the authenticated HTTP intake or stage one "
            "with the audiobook service. Returns job_id immediately. voice is a name "
            "from audiobook_voices; style_prompt is forwarded to Matrix, but XTTS-v2 "
            "reports it as unsupported metadata. Poll audiobook_status(job_id), then "
            "fetch m4b/manifest. Only chuck and dylan keys are accepted."
        ),
    )
    async def audiobook_submit(
        book: Optional[str] = None,
        book_id: Optional[str] = None,
        voice: Optional[str] = None,
        style_prompt: Optional[str] = None,
        max_chars: Optional[int] = None,
        retries: Optional[int] = None,
        ocr: Optional[bool] = None,
        provider: Optional[str] = None,
        client: Optional[str] = None,
        force: bool = False,
        ctx: Context = None,
    ) -> dict:
        return await call(
            ctx, "submit_book", book=book, book_id=book_id, voice=voice,
            style_prompt=style_prompt, max_chars=max_chars, retries=retries,
            ocr=ocr, provider=provider, client=client, force=force,
        )

    @mcp.tool(
        name="audiobook_status",
        description=(
            "Poll an audiobook or preview job owned by the caller. Provide job_id "
            "or the original book_id; wait_seconds is bounded to 25. Returns the "
            "Matrix job/output and client-local artifact metadata. Ownership is "
            "checked on every response."
        ),
    )
    async def audiobook_status(
        job_id: Optional[str] = None,
        book_id: Optional[str] = None,
        wait_seconds: float = 0,
        ctx: Context = None,
    ) -> dict:
        return await call(ctx, "status", job_id=job_id, book_id=book_id,
                          wait_seconds=wait_seconds)

    @mcp.tool(
        name="audiobook_history",
        description=(
            "List only the resolved caller's audiobook/preview records and Matrix "
            "ledger entries. Other users and service identities are never returned."
        ),
    )
    async def audiobook_history(limit: int = 50, ctx: Context = None) -> dict:
        return await call(ctx, "history", limit=limit)

    @mcp.tool(
        name="audiobook_resume",
        description=(
            "Resume a completed/failed audiobook job using Matrix resume_job_id. "
            "Returns a new job_id immediately; inspect style_application before "
            "claiming style narration."
        ),
    )
    async def audiobook_resume(
        job_id: str,
        voice: Optional[str] = None,
        style_prompt: Optional[str] = None,
        max_chars: Optional[int] = None,
        retries: Optional[int] = None,
        ocr: Optional[bool] = None,
        provider: Optional[str] = None,
        client: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        return await call(
            ctx, "resume", job_id=job_id, voice=voice, style_prompt=style_prompt,
            max_chars=max_chars, retries=retries, ocr=ocr, provider=provider,
            client=client,
        )

    @mcp.tool(
        name="audiobook_preview",
        description=(
            "Submit a short Matrix TTS audition (up to 4000 chars) with a catalog "
            "voice. Returns a non-blocking job_id. The /tts endpoint has no "
            "style_prompt parameter, so requested style is reported unsupported."
        ),
    )
    async def audiobook_preview(
        text: str,
        voice: str = "default",
        style_prompt: str = "",
        client: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        return await call(ctx, "preview", text=text, voice=voice,
                          style_prompt=style_prompt, client=client)

    @mcp.tool(
        name="audiobook_fetch",
        description=(
            "Download a completed job artifact into the caller's owner-scoped local "
            "outputs directory. artifact=m4b (or manifest/cover/preview) returns "
            "local_path, size_bytes, and style_application. Matrix host paths are "
            "never treated as client-local paths."
        ),
    )
    async def audiobook_fetch(
        job_id: str,
        artifact: str = "m4b",
        ctx: Context = None,
    ) -> dict:
        return await call(ctx, "fetch", job_id=job_id, artifact=artifact)

    @mcp.tool(
        name="audiobook_voices",
        description=(
            "List Matrix's predefined TTS voice catalog for the resolved caller. "
            "Style metadata is informational and does not imply XTTS-v2 applies a "
            "style prompt."
        ),
    )
    async def audiobook_voices(ctx: Context = None) -> dict:
        return await call(ctx, "voices")
