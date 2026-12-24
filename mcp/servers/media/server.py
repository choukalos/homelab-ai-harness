#!/usr/bin/env python3
"""MCP Media Server — GPU-host media-pipeline flows.

Tools (GPU-host media-pipeline service, MEDIA_PIPELINE_URL, :8189 on Matrix):
  - media_storyboard(brief, n_shots, aspect)       LLM shot list (JSON)
  - media_generate_image(prompt, ...)              Text -> keyframe image
  - media_edit_image(image, prompt, ...)           Image + text -> edited image
  - media_generate_shot(keyframe, prompt, ...)     Keyframe -> I2V clip (model: wan14b quality | wan14b_fast fast-quality | ltxv2b draft)
  - media_continuity(manifest|resume_job_id, ...)  Resumable multi-window continuity + QC
  - media_motion_qc(source, direction, ...)        Deterministic motion QC for an existing video
  - media_text_to_speech(text, voice)              Script -> voice-over wav (voice = library name or ref wav path)
  - media_list_voices()                            TTS voice library (sync)
  - media_add_voice(name, source, ...)             Register voice from reference wav (job)
  - media_delete_voice(name)                       Remove a TTS voice (sync)
  - media_generate_music(prompt, lyrics, ...)      Prompt -> song/instrumental
  - media_transcribe_song(source, instrument, ...)  Song -> guitar tab + lyrics (/transcribe;
                                                    transpose/target_key/chord_style/capo/
                                                    shape_hints surface)
  - media_sfx(video, description, duration)        Video -> synced SFX bed
  - media_upscale_video(video, pipeline, ...)      Video -> upscaled (SeedVR2 / 4xUltrasharp)
  - media_polish(video, fps_in, multiplier, scale, ...)  Video -> RTX finish: frame interpolation + super-res (2026-12-13)
  - media_assemble(shots, vo, music, sfx, ...)     Concat + mix -> final mp4 (lut/.cube grade + grain, Films B2)
  - media_animatic(manifest, audio, ...)           Storyboard keyframes -> preview cut + zoompan moves (Films B2)
  - media_extract_frame(video, frame|time|positions|n)  Frame(s) for chaining/QC (Films B2)
  - media_qc_montage(video, n)                     Clip QC montage: one labeled hstack PNG (Films B3)
  - media_montage(video, n)                        Video -> labeled grid PNG (Films B5)
  - media_montage_image(images, ...)               Stills -> labeled grid PNG (T1 2026-11-29)
  - media_upscale_image(image, pipeline, ...)      Still -> upscaled (SeedVR2 / 4xUltrasharp) (T2)
  - media_separate_stems(audio, model, ...)        Audio -> stems (demucs) (T3)
  - media_lipsync(video, audio, face_box)          MuseTalk lip-sync, lower face only (Films B4)
  - media_project_create(slug, title, kind?)       Creative project store: create (sync) (Films B1 + P0)
  - media_project_list()                           List creative projects (sync) (Films B1 + P0)
  - media_project_get(slug)                        Full project state (sync) (Films B1 + P0)
  - media_project_asset(slug, path, file)          Register an asset into a project (sync) (Films B1 + P0)
  - media_project_shotplan(slug, shotplan?)        Get/save the two-tier shotplan (sync) (Films B1)
  - media_project_storyboard_pages(slug, per_page) Render keyframes -> labeled grid pages (sync) (Films B1)
  - media_project_approve(slug, what, note)        The review/approve gate (per-kind; sync) (Films B1 + P0)
  - media_project_sync(slug)                       Force the NAS push now (sync) (Films B1 + P0)
  - media_job_result(job_id, wait_seconds)          Poll a job to its final result (long-poll, <=25s)
  - media_list_jobs(status, client, user, flow, since, limit)  Durable job listing (recover lost job_ids)
  - media_fetch(host_path, subdirectory)          Download a pipeline result locally
  - media_trim(source, start, end|duration, ...)  Cut a clip to a time range (ffmpeg)
  - media_freeze(source, frame, duration, ...)    Image/frame -> static N-s clip (ffmpeg)
  - media_caption(source, text, ...)              Burn text into a clip (drawtext)
  - media_info(path)                              ffprobe metadata (sync)
  - media_upload(source, subdirectory)            Matrix basedir file -> media_jobs (sync)
  - media_download(url, ...)                      URL -> media_jobs (sync)
  - media_put(local_file, subdirectory)           Local staging file -> media_jobs (sync)
  - media_pull(path|job_id, ttl_hours, local_dir) Signed public URL (+ optional local copy)
  - media_audiobook / media_audiobook_upload
    Owner-scoped audiobook lifecycle, recovery, status, history, and fetch.
    Generic media tools never expose audiobook jobs or artifacts.

All GPU work happens on the pipeline host (ComfyUI + VLLM + TTS/music/SFX
workers); this container only POSTs jobs, polls, and downloads results.
Jobs block until done (per-flow timeouts up to 2h) — OR pass
non_blocking=true to any job tool to get the job_id back in ~1s and poll
media_job_result(job_id, wait_seconds<=25): submit-and-poll keeps every tool
call under the ~30s client tool-call timeout (e.g. pi-provider-litellm).

Path model (Thor has NO shared filesystem with the GPU host):
  - pipeline tools return GPU-HOST paths (required so media_assemble can chain)
  - media_fetch downloads any result to MEDIA_PIPELINE_FETCH_DIR (local)
  - tools taking local-file inputs auto-fetch GPU-host paths before uploading
  - media_put / local sources for trim/freeze/caption read from the staging
    dir MEDIA_STAGING_DIR (thor /home/chuck/workspace/media, rw-mounted)
  - media_pull returns a signed public URL (MEDIA_PUBLIC_URL) usable from
    anywhere — no homelab access, no publishing to the website

Transport: SSE (HTTP, default 0.0.0.0:8000, path /sse)
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, List, Optional, Union

from mcp.server import FastMCP
from mcp.server.fastmcp import Context

from media_pipeline_client import (
    MediaPipelineClient, PipelineError, _JOB_PREFIX, validate_motion_qc_payload,
)
from audiobook_access import (
    AUDIOBOOK_TOOL_PREFIX,
    AudiobookAccessGuard,
    audiobook_error_result,
)
from audiobook_pipeline_client import MatrixClient as AudiobookMatrixClient
from audiobook_service import AudiobookService, ServiceError
from audiobook_tools import register_audiobook_tools
from filebridge_client import FilebridgeClient
import tab_pdf

logger = logging.getLogger("mcp_media")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MCPS_HOST: str = os.environ.get("MCPS_HOST", "0.0.0.0")

# GPU-host media-pipeline (2026-08-28): ComfyUI + VLLM + TTS/music/SFX workers.
# Thin HTTP client — all GPU work happens on the pipeline host.
PIPELINE = MediaPipelineClient()
# Where media_fetch downloads results (local media library).
PIPELINE_FETCH_DIR: str = os.environ.get(
    "MEDIA_PIPELINE_FETCH_DIR", "/home/chuck/data/media/generated/pipeline"
)
# Staging dir for local-file inputs (media_put, trim/freeze/caption local
# sources). rw-mounted from thor /home/chuck/workspace/media — the only
# thor-local input root this container can read. Scratch space: cleaned by
# scripts/cleanup-media-staging.sh (MEDIA_STAGING_MAX_AGE_DAYS, default 7d).
MEDIA_STAGING_DIR: str = os.environ.get(
    "MEDIA_STAGING_DIR", "/home/chuck/workspace/media"
)
# Public base for signed pull URLs (media_pull). Caddy route on thor
# (siri.choukalos.com/media/pipeline/*) proxies to matrix :8189.
MEDIA_PUBLIC_URL: str = os.environ.get(
    "MEDIA_PUBLIC_URL", "https://siri.choukalos.com/media/pipeline"
).rstrip("/")

# ---------------------------------------------------------------------------
# Identity threading (same pattern as mcp_memory)
# ---------------------------------------------------------------------------
# When a call routes through LiteLLM (pi -> /mcp-rest/tools/call -> mcp_media),
# the caller's LiteLLM API key is forwarded in the Authorization header.
# We resolve key -> user via the proxy's /key/info and stamp the job with it,
# so the GPU-host pipeline can attribute work + cost per user.
LITELLM_PROXY_URL: str = os.environ.get(
    "LITELLM_PROXY_URL", "http://litellm-proxy:4000").rstrip("/")
# Fallback identity when no Authorization header is present (e.g. pi connecting
# directly). Single value — this deployment serves Chuck.
MEDIA_USER: str = os.environ.get("MEDIA_USER", "unknown")
# Calling-app label stamped on jobs (pipeline defaults to "mcp" if absent).
MEDIA_CLIENT: str = os.environ.get("MEDIA_CLIENT", "pi")
_USER_CACHE: dict[str, str] = {}

# Audiobook state is lazy so importing the existing media server (including
# its standalone tests) has no filesystem or network side effects.  The
# service deliberately has no MEDIA_USER fallback: only verified family or
# explicitly configured internal agent principals can enter the namespace.
AUDIOBOOK_SERVICE = None
AUDIOBOOK_GUARD = None
FILEBRIDGE_URL = os.environ.get("FILEBRIDGE_URL", "http://mcp_filebridge:8000").rstrip("/")


def _audiobook_agent_users() -> frozenset[str]:
    return frozenset(
        value.strip()
        for value in os.environ.get("AUDIOBOOK_AGENT_USERS", "").split(",")
        if value.strip()
    )


def _audiobook_service() -> AudiobookService:
    global AUDIOBOOK_SERVICE
    if AUDIOBOOK_SERVICE is None:
        AUDIOBOOK_SERVICE = AudiobookService(
            root=os.environ.get(
                "AUDIOBOOK_WORKSPACE", "/home/chuck/workspace/audio-book"
            ),
            workspace_root=os.environ.get(
                "AUDIOBOOK_WORKSPACE_ROOT", "/home/chuck/workspace"
            ),
            matrix=AudiobookMatrixClient(PIPELINE.base),
            litellm_url=LITELLM_PROXY_URL,
            agent_users=_audiobook_agent_users(),
        )
    return AUDIOBOOK_SERVICE


def _audiobook_guard() -> AudiobookAccessGuard:
    global AUDIOBOOK_GUARD
    if AUDIOBOOK_GUARD is None:
        AUDIOBOOK_GUARD = AudiobookAccessGuard(_audiobook_service)
    return AUDIOBOOK_GUARD


def _caller_key(ctx: Optional[Context]) -> Optional[str]:
    """Extract the caller's API key from the forwarded Authorization header."""
    try:
        request = ctx.request_context.request
        auth = request.headers.get("authorization")
        if not auth:
            return None
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return auth.strip()
    except Exception:  # no request context / not an HTTP request
        return None


def _resolve_user(ctx: Optional[Context]) -> str:
    """key -> user via LiteLLM /key/info (cached); fallback MEDIA_USER."""
    key = _caller_key(ctx)
    if not key:
        return MEDIA_USER
    if key in _USER_CACHE:
        return _USER_CACHE[key]
    try:
        req = urllib.request.Request(
            f"{LITELLM_PROXY_URL}/key/info",
            headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            info = json.loads(r.read()).get("info", {})
        user = (info.get("user_id") or "").strip()
        if user:
            _USER_CACHE[key] = user
            return user
        logger.warning("key/info returned no user_id; falling back to %r", MEDIA_USER)
    except Exception as exc:
        logger.warning("key->user resolution failed (%s); falling back to %r",
                       exc, MEDIA_USER)
    return MEDIA_USER


def _authorization_from_ctx(ctx: Optional[Context]) -> Optional[str]:
    """Return the complete forwarded Authorization value, if one exists."""
    try:
        return ctx.request_context.request.headers.get("authorization")
    except Exception:
        return None


def _http_request(ctx: Optional[Context]):
    """Distinguish a real HTTP request from direct in-process test calls."""
    try:
        return ctx.request_context.request
    except Exception:
        return None


class AudiobookMediaFastMCP(FastMCP):
    """Filter audiobook discovery and close generic-media side doors.

    Real HTTP discovery hides audiobook schemas unless the forwarded key is
    verified as an allowed family or explicitly configured internal agent.
    Direct in-process discovery remains available
    to standalone tests.  Generic media calls reject references to audiobook
    jobs; list/queue responses filter those jobs unconditionally.
    """

    async def list_tools(self):
        tools = await super().list_tools()
        ctx = self.get_context()
        request = _http_request(ctx)
        if request is None:
            return tools
        authorization = request.headers.get("authorization")
        if authorization:
            try:
                await asyncio.to_thread(_audiobook_service().authenticate, authorization)
            except Exception:
                # Identity unavailable, revoked, or non-family: hide the
                # schemas rather than failing the whole multi-server listing.
                pass
            else:
                return tools
        return [tool for tool in tools if not tool.name.startswith(AUDIOBOOK_TOOL_PREFIX)]

    async def call_tool(self, name: str, arguments: dict):
        if not name.startswith(AUDIOBOOK_TOOL_PREFIX):
            try:
                await asyncio.to_thread(
                    _audiobook_guard().check_generic_call, name, arguments or {}
                )
            except Exception as exc:
                return audiobook_error_result(exc)
            result = await super().call_tool(name, arguments)
            if name in {"media_list_jobs", "media_queue_status"}:
                return _audiobook_guard().filter_result(name, result)
            return result
        return await super().call_tool(name, arguments)


# ---------------------------------------------------------------------------
# FastMCP instance
# ---------------------------------------------------------------------------

mcp = AudiobookMediaFastMCP(
    name="mcp_media",
    instructions=(
        "Media operations via the GPU-host media-pipeline (blocking; jobs run "
        "serially on the GPU host). Typical flow: media_storyboard -> per-shot "
        "media_generate_image + media_generate_shot -> media_text_to_speech + "
        "media_generate_music -> media_upscale_video (pipeline='b') -> "
        "media_assemble -> media_fetch the final mp4.\n"
        "PATH MODEL: tools return GPU-HOST paths. Pass them straight to "
        "media_assemble or other pipeline tools (inputs are auto-fetched); call "
        f"media_fetch to download a result to the local media library "
        f"({PIPELINE_FETCH_DIR}).\n"
        f"LOCAL INPUTS: media_put (and local sources for media_trim/"
        f"media_freeze/media_caption) read thor-local files from the staging "
        f"dir {MEDIA_STAGING_DIR} (auto-uploaded to the pipeline). "
        "RETRIEVAL: media_pull mints a signed public URL "
        f"({MEDIA_PUBLIC_URL}/dl/<token>) anyone can curl — no homelab access, "
        "no website publishing; optional local_dir copies it to the local "
        "media library instead.\n"
        "VOICES: media_list_voices lists the TTS voice library (trailer, "
        "default, narrator_f, deep_m, ...); pass a voice name to "
        "media_text_to_speech, and register new voices from a 3-15 s "
        "reference wav with media_add_voice (stage external files with "
        "media_put / media_download first).\n"
        "LONG JOBS: most clients abort tool calls at ~30s. For any job likely "
        "to exceed that (image gen, I2V shots, TTS, music, SFX, upscale, "
        "assemble, long trims/captions), pass non_blocking=true: the tool "
        "returns {job_id, status:'running'} in ~1s. Then poll "
        "media_job_result(job_id, wait_seconds=20) — each poll blocks up to "
        "20s (max 25) and returns the final result (same shape as the "
        "blocking tool) when the job is done, or status:'running' to poll "
        "again. Sync tools (media_info, media_list_voices, media_pull, ...) "
        "are instant and need no polling.\n"
        "JOB RECOVERY (2026-11-04): every job tool accepts an optional "
        "`client` tag (convention '<project>/<shot>', e.g. 'peanut-movie/S1') "
        "stamped on the job in the pipeline's durable ledger. media_list_jobs "
        "lists jobs newest-first (finished jobs survive pipeline restarts) — "
        "use it to RECOVER lost job_ids (filters: status, client, user, flow, "
        "since ISO-8601, limit 1..200). TIMEOUTS: the MCP gateway has a 60s "
        "hard timeout — transient 'MCP request timed out' errors are expected "
        "on long orchestrations; retry the call (the job is unaffected). "
        "Submits return 503 + retry_after_seconds when the queue is full "
        "(1 running + 5 queued) — stop submitting and poll. Wrap all calls "
        "in retry logic (>=3 attempts).\n"
        "FILM PROJECTS (2026-11-27, films handoff): the NAS-durable film "
        "project store — media_project_create/list/get/asset/shotplan/"
        "storyboard_pages/approve/sync (sync tools) + production tools "
        "media_animatic (Tier-0 pacing gate), media_extract_frame (frame "
        "chaining), media_qc_montage / media_montage (QC grids), "
        "media_lipsync (MuseTalk). HARD RULE: no I2V/draft spend before "
        "media_project_approve lands. Project files (GPU-host paths under "
        "media_projects/) are accepted directly by media_animatic / "
        "media_extract_frame / media_qc_montage / media_montage / "
        "media_lipsync (no media_jobs round-trip needed).\n"
        "CONTINUITY: media_continuity wraps Matrix's resumable /continuity "
        "parent job. Pass a schema-1 manifest (or resume_job_id after ledger "
        "recovery), non_blocking=true, and a stable client tag. Its result "
        "includes the final path plus allowlisted QC montage, technical, and "
        "motion reports; technical or motion QC never marks visual continuity "
        "approved. Polish is a separate post-pass, not part of this phase.\n"
        "MOTION QC: media_motion_qc analyzes an existing media_jobs video for "
        "right/left/up/down motion. Use it for individual clips and assembled "
        "cuts; continuity manifests can request the same analysis on their "
        "final assembly. Reports are diagnostic, never visual approval.\n"
    ),
    host=MCPS_HOST,
)
register_audiobook_tools(
    mcp,
    service_getter=_audiobook_service,
    authorization_getter=_authorization_from_ctx,
    edge_getter=lambda: FilebridgeClient(FILEBRIDGE_URL),
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HOST_PATH_NOTE = (
    "GPU-HOST path (Matrix). Pass it directly to media_assemble or other "
    "pipeline tools (inputs are auto-fetched), or call media_fetch to "
    "download it to the local media library."
)

_NON_BLOCKING_NOTE = (
    "Job submitted — it runs on the GPU host (serial queue). Poll "
    "media_job_result(job_id, wait_seconds=20) until status is done/error/timeout/killed; "
    "each poll blocks up to wait_seconds (max 25s) and returns the final "
    "result when the job finishes (same shape as the blocking tool)."
)

_MAX_POLL_WAIT_S = 25.0  # keep each poll under the ~30s client tool-call timeout

# 60 s MCP-gateway timeout guidance (2026-11-04, thor_media_mcp_handoff.md T3):
# the litellm-proxy MCP gateway hard-times-out tool calls at 60 s.
_TIMEOUT_NOTE = (
    " TIMEOUT/RETRY: the MCP gateway has a 60s hard timeout — transient "
    "'MCP request timed out' errors are expected on long orchestrations; "
    "retry the call (the job is unaffected). Submits return 503 + "
    "retry_after_seconds when the queue is full (1 running + 5 queued) — "
    "stop submitting and poll. Wrap all calls in retry logic (>=3 attempts)."
)
# Per-job client tag (2026-11-04, thor_media_mcp_handoff.md T2): stamped on
# the job in the pipeline's durable ledger; filterable via media_list_jobs.
_CLIENT_NOTE = (
    " `client`: optional calling-app tag stamped on the job (convention "
    "'<project>/<shot>', e.g. 'peanut-movie/S1') — recorded in the pipeline "
    "job ledger; use media_list_jobs(client=...) to find/recover your jobs."
)


def _non_blocking_result(res: dict) -> dict:
    """Wrap a non-blocking submit result ({job_id}) for the agent."""
    return {"job_id": res["job_id"], "status": "running",
            "note": _NON_BLOCKING_NOTE}


_CONTINUITY_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CONTINUITY_JOB_STATUSES = frozenset(
    {"queued", "running", "done", "error", "timeout", "killed"})
_CONTINUITY_QC_STATUSES = frozenset({"done", "error", "disabled", "running"})
_CONTINUITY_TECH_STATUSES = frozenset({"passed", "failed"})
# Only Matrix's pending/not-run states are trusted here.  A visual approval
# must come from an explicit human/vision review record, not raw job output.
_CONTINUITY_REVIEW_STATES = frozenset({"pending_visual_review", "not_run"})
_CONTINUITY_REVIEW_CHECKS = frozenset({
    "identity", "screen_direction", "motion_continuity", "object_pop",
    "cut_or_fade",
})
_MOTION_STATUSES = frozenset({"passed", "failed", "inconclusive"})
_MOTION_METHODS = frozenset({"template_tracker", "frame_difference"})
_MOTION_DIRECTIONS = frozenset({"right", "left", "up", "down"})
_CONTINUITY_PROBE_FIELDS = (
    "duration_s", "width", "height", "fps", "frames", "video_codec",
    "audio_codecs", "size_bytes", "bitrate_bps",
)
_CONTINUITY_TIMELINE_FIELDS = ("frames", "duration_s", "width", "height", "fps")


def _continuity_artifact_path(value):
    """Return only a confined media_jobs artifact reference, never a raw path."""
    if not isinstance(value, str) or not value or "%" in value or any(
            ord(char) < 32 or ord(char) == 127 for char in value):
        # Generated artifact refs are not URL-encoded. Reject encoded
        # separators/dot-segments instead of relaying an ambiguous path.
        return None
    if value.startswith(_JOB_PREFIX):
        relative = value[len(_JOB_PREFIX):]
    elif value.startswith("media_jobs/"):
        relative = value[len("media_jobs/"):]
    else:
        return None
    parts = relative.split("/")
    if len(parts) < 2 or not _CONTINUITY_JOB_ID_RE.fullmatch(parts[0]):
        return None
    if any(part in ("", ".", "..") for part in parts):
        return None
    return value


def _continuity_enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _continuity_number(value, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if integer and (not isinstance(value, int) or value < 0):
        return None
    return value


def _continuity_probe_map(value, fields, boolean=False):
    """Copy only scalar QC values from an upstream probe/expectation map."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for key in fields:
        item = value.get(key)
        if boolean:
            if isinstance(item, bool):
                out[key] = item
        elif key == "video_codec":
            if isinstance(item, str) and len(item) <= 64:
                out[key] = item
        elif key == "audio_codecs":
            if isinstance(item, list) and all(
                    isinstance(codec, str) and len(codec) <= 64 for codec in item):
                out[key] = item
        else:
            number = _continuity_number(item)
            if number is not None:
                out[key] = number
    return out


def _motion_qc_result(output: dict) -> dict:
    """Allowlist deterministic motion metrics and Matrix's motion_qc.json
    artifact only; never relay a manifest or trust a visual pass."""
    invalid = {
        "error": "Motion QC result did not include a valid motion_qc.json report",
        "visual_review": "pending_visual_review",
    }
    if not isinstance(output, dict):
        return {**invalid, "error": "Motion QC returned an invalid result"}
    report = _continuity_artifact_path(output.get("report"))
    if not report or report.rsplit("/", 1)[-1] != "motion_qc.json":
        return invalid
    out = {"report": report, "visual_review": "pending_visual_review"}
    for key, allowed in (
            ("motion_status", _MOTION_STATUSES),
            ("method", _MOTION_METHODS),
            ("direction", _MOTION_DIRECTIONS)):
        value = _continuity_enum(output.get(key), allowed)
        if value:
            out[key] = value
    frames = _continuity_number(output.get("frames_analyzed"), integer=True)
    if frames is not None and 2 <= frames <= 240:
        out["frames_analyzed"] = frames
    for key, minimum, maximum in (
            ("direction_score", -1.0, 1.0),
            ("reverse_fraction", 0.0, 1.0)):
        value = _continuity_number(output.get(key))
        if value is not None and minimum <= value <= maximum:
            out[key] = value
    return out


def _motion_tool_result(output: dict) -> dict:
    result = _motion_qc_result(output)
    result["location"] = "gpu_host"
    result["note"] = (
        "Diagnostic motion metrics only; not visual approval. Fetch the "
        "GPU-host JSON report and review the complete video separately."
    )
    return result


def _continuity_result(output: dict) -> dict:
    """Shape a continuity result without exposing manifests, state, or errors."""
    if not isinstance(output, dict):
        return {"error": "Continuity returned an invalid result"}
    review = _continuity_enum(
        output.get("visual_review"), _CONTINUITY_REVIEW_STATES) \
        or "pending_visual_review"
    resumed = output.get("resumed_windows")
    if not isinstance(resumed, int) or isinstance(resumed, bool) or resumed < 0:
        resumed = 0
    result = {
        "status": "done",
        "location": "gpu_host",
        "resumed_windows": resumed,
        "assembly_reused": output.get("assembly_reused") is True,
        "visual_review": review,
        "note": _HOST_PATH_NOTE + " Technical QC is not visual approval; "
                "review the seam and final montages.",
    }
    video = _continuity_artifact_path(output.get("video"))
    if video:
        result["path"] = video
    else:
        result["error"] = "Continuity result did not include a valid final video"
    qc = output.get("qc")
    if not isinstance(qc, dict):
        return result
    qc_out = {}
    qc_status = _continuity_enum(qc.get("status"), _CONTINUITY_QC_STATUSES)
    if qc_status:
        qc_out["status"] = qc_status
    review_status = _continuity_enum(
        qc.get("review_status"), _CONTINUITY_REVIEW_STATES)
    if review_status:
        qc_out["review_status"] = review_status
    windows = []
    rows = qc.get("windows") if isinstance(qc.get("windows"), list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = {}
        window_id = row.get("window_id")
        if isinstance(window_id, str) and _CONTINUITY_JOB_ID_RE.fullmatch(window_id):
            item["window_id"] = window_id
        image = _continuity_artifact_path(row.get("image"))
        if image:
            item["image"] = image
        for key in ("expected_generated_frames", "expected_retained_frames"):
            number = _continuity_number(row.get(key), integer=True)
            if number is not None:
                item[key] = number
        if item:
            windows.append(item)
    if windows:
        qc_out["windows"] = windows
    seams = []
    rows = qc.get("seams") if isinstance(qc.get("seams"), list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = {}
        for key in ("previous_window_id", "window_id"):
            window_id = row.get(key)
            if isinstance(window_id, str) and _CONTINUITY_JOB_ID_RE.fullmatch(window_id):
                item[key] = window_id
        trim = _continuity_number(row.get("trim_frames"), integer=True)
        if trim is not None:
            item["trim_frames"] = trim
        image = _continuity_artifact_path(row.get("image"))
        if image:
            item["image"] = image
        checks = row.get("review_checks")
        if isinstance(checks, list):
            safe_checks = [check for check in checks
                           if isinstance(check, str)
                           and check in _CONTINUITY_REVIEW_CHECKS]
            if safe_checks:
                item["review_checks"] = safe_checks
        if item:
            seams.append(item)
    if seams:
        qc_out["seams"] = seams
    final = qc.get("final")
    if isinstance(final, dict):
        image = _continuity_artifact_path(final.get("image"))
        if image:
            qc_out["final"] = {"image": image}
    technical = qc.get("technical")
    if isinstance(technical, dict):
        tech = {}
        tech_status = _continuity_enum(
            technical.get("status"), _CONTINUITY_TECH_STATUSES)
        if tech_status:
            tech["status"] = tech_status
        expected = _continuity_probe_map(
            technical.get("expected"), _CONTINUITY_TIMELINE_FIELDS)
        if expected:
            tech["expected"] = expected
        checks = _continuity_probe_map(
            technical.get("checks"), _CONTINUITY_TIMELINE_FIELDS, boolean=True)
        if checks:
            tech["checks"] = checks
        if isinstance(technical.get("frame_count_verified"), bool):
            tech["frame_count_verified"] = technical["frame_count_verified"]
        tech_review = _continuity_enum(
            technical.get("visual_review"), _CONTINUITY_REVIEW_STATES)
        if tech_review:
            tech["visual_review"] = tech_review
        actual = _continuity_probe_map(
            technical.get("actual"), _CONTINUITY_PROBE_FIELDS)
        if actual:
            tech["actual"] = actual
        if tech:
            qc_out["technical"] = tech
    motion = qc.get("motion")
    if isinstance(motion, dict):
        qc_out["motion"] = _motion_qc_result(motion)
    result["qc"] = qc_out
    return result


def _safe_job_view(job: dict) -> dict:
    """Keep recovery metadata while removing saved payloads and raw errors."""
    flow = job.get("flow")
    label = "Motion QC" if flow == "motion_qc" else "Continuity"
    out = {}
    for key in ("job_id", "flow", "status", "client", "user", "created",
                "done", "model", "duration_s", "cost_usd"):
        value = job.get(key)
        if isinstance(value, str) and len(value) <= 256 and not any(
                ord(char) < 32 or ord(char) == 127 for char in value):
            out[key] = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool) \
                and (not isinstance(value, float) or math.isfinite(value)):
            out[key] = value
    job_id = out.get("job_id")
    if not isinstance(job_id, str) or not _CONTINUITY_JOB_ID_RE.fullmatch(job_id):
        return {"flow": flow, "status": "unknown",
                "error": f"{label} job metadata is invalid"}
    status = _continuity_enum(out.get("status"), _CONTINUITY_JOB_STATUSES)
    if status is None:
        out["status"] = "unknown"
        status = "unknown"
    if status == "done" and isinstance(job.get("output"), dict):
        if flow == "motion_qc":
            out["output"] = _motion_tool_result(job["output"])
        else:
            out["output"] = _continuity_result(job["output"])
    elif status in ("error", "timeout", "killed"):
        out["error"] = f"{label} job {status}; upstream details are not exposed"
    return out


def _safe_job_result(value):
    """Recursively shape continuity/motion job records in list/queue responses."""
    if isinstance(value, dict):
        if value.get("flow") in ("continuity", "motion_qc"):
            return _safe_job_view(value)
        return {key: _safe_job_result(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_safe_job_result(child) for child in value]
    return value


def _continuity_error(exc: Exception, context: dict | None = None) -> dict:
    """Return a generic continuity error without relaying upstream details."""
    out = {}
    resume = (context or {}).get("resume_job_id")
    if isinstance(resume, str) and _CONTINUITY_JOB_ID_RE.fullmatch(resume):
        out["resume_job_id"] = resume
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else None
    if status is None:
        match = re.search(r"HTTP (\d{3})", str(exc))
        status = int(match.group(1)) if match else None
    if status == 503:
        out["error"] = "Continuity queue full; wait and retry the same recovery call"
        out["hint"] = ("Do not submit a fresh manifest; recover by client tag "
                       "or resume_job_id.")
        retry = getattr(exc, "retry_after_seconds", None)
        if isinstance(retry, (int, float)) and not isinstance(retry, bool) \
                and (not isinstance(retry, float) or math.isfinite(retry)) \
                and retry >= 0:
            out["retry_after_seconds"] = retry
    else:
        out["error"] = ("Continuity request failed; upstream details are not "
                        "exposed")
    out["code"] = "continuity_error"
    return out


def _motion_qc_error(exc: Exception) -> dict:
    """Return a safe motion-QC failure without upstream response bodies."""
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else None
    if status is None:
        match = re.search(r"HTTP (\d{3})", str(exc))
        status = int(match.group(1)) if match else None
    out = {"code": "motion_qc_error"}
    if status == 503:
        out["error"] = "Motion QC queue full; recover before retrying"
        out["hint"] = ("Use media_list_jobs(flow='motion_qc') with the same "
                       "client tag; do not blindly submit a duplicate.")
        retry = getattr(exc, "retry_after_seconds", None)
        if isinstance(retry, (int, float)) and not isinstance(retry, bool) \
                and (not isinstance(retry, float) or math.isfinite(retry)) \
                and retry >= 0:
            out["retry_after_seconds"] = retry
    elif status == 400:
        out["error"] = ("Motion QC request was rejected; check the confined "
                        "source and motion options")
    else:
        out["error"] = "Motion QC request failed; upstream details are not exposed"
    return out


async def _prepare_continuity_manifest(manifest: dict) -> dict:
    """Copy a manifest and upload staging-local keyframes to media_jobs.

    Matrix continuity accepts only artifacts below media_jobs.  Existing
    GPU-host/media_jobs references pass through; thor-local files must be in
    the normal staging root and are uploaded with the same /upload contract
    as media_put.  The caller's manifest is never mutated.
    """
    prepared = copy.deepcopy(manifest)

    async def stage(ref, label):
        if not isinstance(ref, str):
            raise PipelineError(f"{label} must be a path string")
        if _continuity_artifact_path(ref):
            return ref
        if ref.startswith(_JOB_PREFIX) or ref.startswith("media_jobs/"):
            raise PipelineError(f"{label} has an invalid media_jobs reference")
        err = _staging_error(ref, label)
        if err:
            raise PipelineError(err["error"])
        return await asyncio.to_thread(PIPELINE.put, ref, "continuity")

    reference = prepared.get("reference_keyframe")
    if reference is not None:
        prepared["reference_keyframe"] = await stage(reference, "reference_keyframe")
    windows = prepared.get("windows")
    if isinstance(windows, list):
        for index, window in enumerate(windows):
            if not isinstance(window, dict):
                continue
            for key in ("start_keyframe", "end_keyframe"):
                ref = window.get(key)
                if ref is not None:
                    window[key] = await stage(
                        ref, f"windows[{index}].{key}")
    return prepared


def _job_logger(kind: str, client_tag: Optional[str]):
    """T1 (2026-11-04): one container-log line per submit and per final
    result, so `docker logs mcp_media` is a job-id recovery path.
    Hook signature (see MediaPipelineClient.on_job): (job_id, status,
    output) with status in {submitted, done, error, timeout, killed}."""
    def _log(job_id: str, status: str, output: Optional[dict]) -> None:
        if status == "submitted":
            logger.info("SUBMIT kind=%s tag=%s job_id=%s",
                        kind, client_tag or "-", job_id)
            return
        path = None
        if kind != "media_continuity" and isinstance(output, dict):
            for k in ("path", "video", "image", "audio", "storyboard"):
                if output.get(k):
                    path = output[k]
                    break
        logger.info("DONE job_id=%s status=%s path=%s",
                    job_id, status, path or "-")
    return _log


def _is_host_path(path: str) -> bool:
    """True if path points into the GPU host's pipeline job dir."""
    return path.startswith(_JOB_PREFIX)


async def _ensure_local(path: str) -> str:
    """Return a locally-readable path: download GPU-host paths to a temp dir."""
    if _is_host_path(path):
        tmpdir = tempfile.mkdtemp(prefix="mcp_media_in_")
        return await asyncio.to_thread(PIPELINE.fetch, path, tmpdir)
    return path


def _pipeline_error(exc: Exception, context: dict) -> dict:
    """Structured error dict for pipeline failures."""
    out = dict(context)
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:
            body = {}
        if exc.code == 503:
            out["error"] = "Pipeline queue full (HTTP 503) — GPU host is busy."
            if body.get("retry_after_seconds") is not None:
                out["retry_after_seconds"] = body["retry_after_seconds"]
            out["hint"] = "Wait retry_after_seconds, then retry the same call."
            return out
        out["error"] = f"Pipeline HTTP {exc.code}: {body or exc.reason}"
        return out
    out["error"] = str(exc)
    return out


def _staging_error(path: str, what: str = "file") -> Optional[dict]:
    """Error dict if `path` is a LOCAL path outside the staging root (or not a
    file). None if the path is a GPU-host path or a readable file under
    MEDIA_STAGING_DIR. Local files outside staging can't be read by this
    container (the staging mount is the only thor-local input root)."""
    if _is_host_path(path):
        return None
    if not os.path.isfile(path):
        return {"error": f"{what} not found (local or on GPU host): {path}"}
    rp = os.path.realpath(path)
    root = os.path.realpath(MEDIA_STAGING_DIR)
    if not rp.startswith(root + os.sep):
        return {
            "error": f"{what} must live under the staging dir {MEDIA_STAGING_DIR}: {path}",
            "hint": ("Stage the file there first (e.g. copy it to "
                     f"{MEDIA_STAGING_DIR}/) — it is the only thor-local input "
                     "root the media pipeline container can read."),
        }
    return None


# ---------------------------------------------------------------------------
# Films B1–B5 input validation (2026-11-28; spec: live matrix pipeline contract — see README "Films B1–B5")
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"^[a-z0-9_]{1,64}$")

# P0 M3 (2026-11-29): the project store's `kind` field (the pipeline 400s
# with the same list as a backstop; a clean client-side error avoids the
# round-trip). film = the legacy default (existing projects untouched).
_PROJECT_KINDS = ("film", "comic", "song", "album", "art", "story",
                  "presentation")


def _validate_slug(slug: str) -> Optional[dict]:
    """Films B1: project slugs are ^[a-z0-9_]{1,64}$ (the pipeline 400s as a
    backstop; a clean client-side error avoids the round-trip)."""
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        return {"error": f"invalid project slug: {slug!r} "
                         "(lowercase letters, digits, underscores; 1..64)"}
    return None


def _validate_kind(kind: Optional[str]) -> Optional[dict]:
    """P0 M3: project kind must be one of _PROJECT_KINDS (None = omit, the
    pipeline defaults to film)."""
    if kind is None:
        return None
    if kind not in _PROJECT_KINDS:
        return {"error": f"invalid project kind: {kind!r} "
                         f"(use one of {list(_PROJECT_KINDS)})"}
    return None


def _films_input_error(ref: str, what: str) -> Optional[dict]:
    """Films B2–B5 input validation: absolute GPU-host paths and run-dir-
    relative paths (media_jobs/…) are valid — the pipeline resolves them on
    the host (project files live under media_projects/, OUTSIDE media_jobs/).
    LOCAL files must be under MEDIA_STAGING_DIR (auto-uploaded). Returns an
    error dict or None."""
    if ref.startswith("/") or ref.startswith("media_jobs/"):
        return None
    return _staging_error(ref, what)


def _motion_source_error(ref: str) -> Optional[dict]:
    """Confine motion-QC inputs to media_jobs or the Thor staging root.

    Unlike the older film-input helper, an arbitrary absolute local path is
    never treated as a GPU-host path: Matrix only receives an approved
    media_jobs reference or an explicitly staged upload.
    """
    if ref.startswith("media_jobs/") or _is_host_path(ref):
        if not _continuity_artifact_path(ref):
            return {"error": "source must be a confined media_jobs video path"}
        return None
    return _staging_error(ref, "source")


# ---------------------------------------------------------------------------
# Song transcription source resolution (2026-10-31)
# ---------------------------------------------------------------------------

# YouTube URL detection (same pattern as mcp_vision).
YOUTUBE_RE = re.compile(
    r"(youtube\.com/(watch\?v=|shorts/|embed/)|youtu\.be/)", re.I)

# yt-dlp budget for a song's audio (metadata + download).
_YTDLP_TIMEOUT_S = 600


def _youtube_audio_download(url: str, tmpdir: str) -> str:
    """yt-dlp: YouTube URL -> local audio file (bestaudio; no ffmpeg needed —
    the pipeline decodes the container). Returns the local file path."""
    cmd = ["yt-dlp", "--no-warnings", "--no-playlist",
           "-f", "bestaudio/best",
           "--output", os.path.join(tmpdir, "song.%(ext)s"), url]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       timeout=_YTDLP_TIMEOUT_S)
    if r.returncode != 0:
        raise PipelineError(
            f"yt-dlp failed (rc={r.returncode}): {r.stderr.strip()[-300:]}")
    for ext in ("m4a", "webm", "mp3", "ogg", "opus", "aac", "wav", "flac"):
        p = os.path.join(tmpdir, f"song.{ext}")
        if os.path.isfile(p):
            return p
    raise PipelineError(f"yt-dlp produced no audio file: {r.stdout[-300:]}")


def _resolve_transcribe_source(source: str) -> str:
    """Resolve a media_transcribe_song `source` to a GPU-host media_jobs path.

    - GPU-host path -> pass through.
    - YouTube URL -> yt-dlp audio (container-local) -> /upload.
    - other http(s) URL -> pipeline /download (sync, on the GPU host).
    - local file -> must be under MEDIA_STAGING_DIR -> /upload.
    Raises PipelineError on anything else."""
    if _is_host_path(source):
        return source
    if source.startswith(("http://", "https://")):
        if YOUTUBE_RE.search(source):
            tmpdir = tempfile.mkdtemp(prefix="mcp_media_yt_")
            try:
                audio = _youtube_audio_download(source, tmpdir)
                return PIPELINE.put(audio, "transcribe")
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
        return PIPELINE.download(source, "transcribe")
    err = _staging_error(source, "source")
    if err:
        raise PipelineError(err["error"])
    return PIPELINE.put(source, "transcribe")


# v1 chord/key/fingering surface (2026-10-31, transcribe_thor_spec.md):
# deterministic post-processing on the pipeline — the LLM never touches it.
_CHORD_STYLES = ("as_detected", "triads", "power")
_TARGET_KEY_RE = re.compile(r"^[A-G][#b]?m?$")


def _validate_transcribe_opts(instrument: str, tuning: str, lyrics: bool,
                              stems: bool, full_notes: bool,
                              transpose_semitones: int, target_key: str,
                              chord_style: str, capo: bool,
                              shape_hints: bool) -> Optional[dict]:
    """Clean client-side validation of the /transcribe v1 surface (the
    pipeline re-validates with a 400 at submit as a backstop). Returns an
    error dict or None. chord_style is accepted case-insensitively and
    normalized to lowercase before the pipeline sees it."""
    if instrument != "guitar":
        return {"error": f"v1 supports instrument='guitar' only (got {instrument!r})"}
    if tuning != "standard":
        return {"error": f"v1 supports tuning='standard' only (got {tuning!r})"}
    for name, val in (("lyrics", lyrics), ("stems", stems),
                      ("full_notes", full_notes), ("capo", capo),
                      ("shape_hints", shape_hints)):
        if not isinstance(val, bool):
            return {"error": f"{name} must be a boolean (got {type(val).__name__}: {val!r})"}
    if isinstance(transpose_semitones, bool) or \
            not isinstance(transpose_semitones, int):
        return {"error": (f"transpose_semitones must be an integer in -12..12 "
                          f"(got {transpose_semitones!r})")}
    if not (-12 <= transpose_semitones <= 12):
        return {"error": (f"transpose_semitones must be in -12..12 "
                          f"(got {transpose_semitones})")}
    style = chord_style.strip().lower()
    if style not in _CHORD_STYLES:
        return {"error": (f"chord_style must be one of {', '.join(_CHORD_STYLES)} "
                          f"(got {chord_style!r})")}
    if target_key is not None and not _TARGET_KEY_RE.match(target_key):
        return {"error": (f"target_key must be a tonic like 'E', 'Bb', 'F#m' "
                          f"(got {target_key!r})")}
    return None


def _transcribe_pipeline(source: str, instrument: str, tuning: str,
                         lyrics: bool, stems: bool, full_notes: bool,
                         whisper_model: Optional[str],
                         transpose_semitones: int, target_key: Optional[str],
                         chord_style: str, capo: bool, shape_hints: bool,
                         user: str, client: str, on_job=None,
                         non_blocking: bool = False) -> dict:
    """Source resolution + POST /transcribe (sync; runs in a worker thread).
    `chord_style` must already be normalized to lowercase (see
    _validate_transcribe_opts)."""
    path = _resolve_transcribe_source(source)
    return PIPELINE.transcribe(
        path, instrument=instrument, tuning=tuning, lyrics=lyrics,
        stems=stems, full_notes=full_notes, whisper_model=whisper_model,
        transpose_semitones=transpose_semitones, target_key=target_key,
        chord_style=chord_style, capo=capo, shape_hints=shape_hints,
        user=user, client=client, on_job=on_job,
        non_blocking=non_blocking)


# ---------------------------------------------------------------------------
# Pipeline tools
# ---------------------------------------------------------------------------


@mcp.tool(
    name="media_storyboard",
    description=(
        "Generate a cinematic shot list (JSON) for a commercial/video from a brief, "
        "via the GPU-host media pipeline. Returns {\"shots\": [{id, visual, vo}, ...]}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_storyboard(brief: str, n_shots: int = 5, aspect: str = "16:9",
                           client: Optional[str] = None,
                           non_blocking: bool = False,
                           ctx: Context = None) -> dict:
    """LLM shot list from a brief (GPU-host VLLM)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(PIPELINE.storyboard, brief, n_shots, aspect,
                                       user=user, client=tag,
                                       on_job=_job_logger("media_storyboard", tag),
                                       non_blocking=non_blocking)
    except Exception as exc:
        return _pipeline_error(exc, {"brief": brief})
    if non_blocking:
        return _non_blocking_result(res)
    return res


@mcp.tool(
    name="media_generate_image",
    description=(
        "Generate an image (keyframe) from a text prompt via the GPU-host media "
        "pipeline (Qwen-Image-2.1 by default; 25 steps, ~30-120 s at 1280x720). "
        "`model`: 'qwen21' (default — the best keyframe model, vision-verified "
        "2026-11-22) | 'legacy' (old Qwen-Image-2512 GGUF + Lightning — Q4_0 "
        "default, Q6_K staged on the host as a marginal upgrade; pass steps=4 "
        "for the fast path). Returns {path, "
        "location='gpu_host'}: the path is ON THE GPU HOST — pass it directly to "
        "media_generate_shot/media_assemble (auto-fetched) or call media_fetch "
        "to download it locally."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_generate_image(
    prompt: str,
    width: int = 1280,
    height: int = 720,
    seed: int = 42,
    steps: int = 25,
    model: Optional[str] = None,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Text -> keyframe image (GPU host)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.generate_image, prompt, width, height, seed, steps, model,
            user=user, client=tag,
            on_job=_job_logger("media_generate_image", tag),
            non_blocking=non_blocking
        )
    except Exception as exc:
        return _pipeline_error(exc, {"prompt": prompt})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_edit_image",
    description=(
        "Edit an image (e.g. compose a consistent keyframe) via the GPU-host media "
        "pipeline (unified Qwen-Image-2.1 editing by default; 25 steps). `image` "
        "may be a local path OR a GPU-host path (auto-fetched); the canvas "
        "follows it. `references` = up to 9 extra identity/consistency images "
        "(a ComfyUI input/ filename or a media_jobs path like "
        "media_jobs/<job_id>/<file>.png) — e.g. pass a previous shot's keyframe "
        "to keep the character/product consistent across shots (qwen21 only). "
        "`model`: 'qwen21' (default) | 'legacy' (old Qwen-Image-Edit-2511; "
        "steps=8). Returns {path, location='gpu_host'}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_edit_image(image: str, prompt: str, seed: int = 42, steps: int = 25,
                           model: Optional[str] = None,
                           references: Optional[List[str]] = None,
                           client: Optional[str] = None,
                           non_blocking: bool = False,
                           ctx: Context = None) -> dict:
    """Image + text -> edited image (GPU host)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        local_image = await _ensure_local(image)
        if not os.path.isfile(local_image):
            return {"error": f"Image not found (local or on GPU host): {image}"}
        res = await asyncio.to_thread(
            PIPELINE.edit_image, local_image, prompt, seed, steps, model, references,
            client=tag,
            user=user, on_job=_job_logger("media_edit_image", tag), non_blocking=non_blocking
        )
    except Exception as exc:
        return _pipeline_error(exc, {"image": image, "prompt": prompt})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_generate_shot",
    description=(
        "Animate a keyframe into a video clip (I2V) via the GPU-host media "
        "pipeline. `model`: 'wan14b' (quality; Wan 2.2 14B — 832x480 ~5s clip "
        "~10-12 min, or 1280x720 ~55 min at 81f (CPU offload)) | 'wan14b_fast' "
        "(2026-12-13 — same Wan 2.2 A14B experts + lightx2v 4-step distilled "
        "LoRAs; ~2 min per 480p clip, ~7x faster than wan14b, equal-or-better "
        "sharpness; same 480p/720p + 4k+1 gates; FLF2V supported) | 'ltxv2b' "
        "(fast draft; LTXV 2B — 768x512 default ~4s clip ~8s, or 1280x720 for "
        "720p-class drafts ~4s clip ~18s, output 1280x704). Omitted = server "
        "default (wan14b as of 2026-10-31). "
        "Omitted width/height/frames/fps -> model-native defaults (ltxv2b: "
        "768x512/97f/25fps; wan14b[_fast]: 832x480/81f/16fps). "
        "wan14b[_fast] frames must be 4k+1: 81f recommended; 129f (~8s clip) "
        "accepted but experimental (fits easily but quality degrades vs 81f — "
        "~115 min per 720p clip). `keyframe` "
        "may be a local image path OR a GPU-host path (auto-fetched). "
        "`end_keyframe` (Films B2, 2026-11-27): optional SECOND keyframe (same "
        "local / GPU-host path semantics as `keyframe`) -> first-last-frame "
        "FLF2V: the clip interpolates from `keyframe` (start pose) to "
        "`end_keyframe` (exact end-pose control; 720p admitted). wan14b/"
        "wan14b_fast ONLY — the pipeline returns a clean 400 when combined "
        "with model='ltxv2b'; metered like a wan14b shot. "
        "`prompt` should describe VISUAL STYLE (not fast motion) to minimize "
        "warble. `strength` = how strongly the keyframe anchors the clip "
        "(ltxv2b only; 0.7 is the tuned default; ignored for wan14b[_fast]). "
        "Returns {path, location='gpu_host'}. non_blocking=true submits "
        "without waiting — returns {job_id} in ~1s; poll "
        "media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_generate_shot(
    keyframe: str,
    prompt: str,
    width: Optional[int] = None,
    height: Optional[int] = None,
    frames: Optional[int] = None,
    fps: Optional[float] = None,
    seed: int = 42,
    strength: float = 0.7,
    model: Optional[str] = None,
    end_keyframe: Optional[str] = None,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Keyframe -> I2V clip (GPU host). model: wan14b (quality) |
    wan14b_fast (fast-quality, 2026-12-13) | ltxv2b (draft).

    end_keyframe (Films B2): optional second keyframe -> FLF2V
    (wan14b/wan14b_fast only)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    if model == "ltxv2b" and end_keyframe is not None:
        return {"error": "end_keyframe (FLF2V) is wan14b-only — the pipeline "
                         "400s on end_keyframe + model='ltxv2b'; drop "
                         "end_keyframe or use the default/wan14b model"}
    try:
        local_kf = await _ensure_local(keyframe)
        if not os.path.isfile(local_kf):
            return {"error": f"Keyframe not found (local or on GPU host): {keyframe}"}
        local_ek = None
        if end_keyframe is not None:
            local_ek = await _ensure_local(end_keyframe)
            if not os.path.isfile(local_ek):
                return {"error": f"end_keyframe not found (local or on GPU host): {end_keyframe}"}
        res = await asyncio.to_thread(
            PIPELINE.generate_shot, local_kf, prompt, width, height, frames, fps,
            seed, strength, model, end_keyframe=local_ek, user=user, client=tag,
            on_job=_job_logger("media_generate_shot", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"keyframe": keyframe, "prompt": prompt})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_continuity",
    description=(
        "Run Matrix's resumable multi-window video-continuity workflow as one "
        "parent job. Pass exactly one of `manifest` (schema_version=1) or "
        "`resume_job_id`; `retries` is 0..4 and `run_qc` defaults true. "
        "The manifest pins model/width/height/frames/fps/seed/overlap_frames "
        "and windows. Use `model='wan14b_fast'`, 832x480, 81 frames at 16 fps "
        "for the fast-quality path; the first window needs a media_jobs "
        "reference/start keyframe. Later windows without start_keyframe use "
        "the previous window's exact last frame; explicit end_keyframe uses "
        "Wan FLF2V. `motion` enables the shared direction/tracking profile "
        "for every window and final-assembly QC when run_qc=true. Local "
        "keyframes must be under the media staging dir and "
        "are uploaded first. `polish.enabled=true` is rejected in this phase; "
        "use media_polish separately after review. "
        "non_blocking defaults true: persist the returned parent job_id "
        "immediately and poll media_job_result. After a lost call, recover "
        "the exact client tag with media_list_jobs(flow='continuity') and "
        "resume by job_id — never blindly submit a fresh manifest. The done "
        "result contains the final path and allowlisted QC montage/probe/"
        "motion fields. List/poll/error responses suppress saved manifests, source "
        "videos, and raw upstream errors. Technical QC is not visual approval: "
        "review seam/final "
        "montages for identity, direction, motion, object pop, and cut/fade."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_continuity(
    manifest: Optional[dict] = None,
    resume_job_id: Optional[str] = None,
    retries: int = 1,
    run_qc: bool = True,
    client: Optional[str] = None,
    non_blocking: bool = True,
    ctx: Context = None,
) -> dict:
    """Submit/resume a continuity manifest; default to submit-and-poll."""
    has_manifest = manifest is not None
    has_resume = resume_job_id is not None
    if has_manifest == has_resume:
        return {"error": "provide exactly one of manifest or resume_job_id"}
    if has_manifest and not isinstance(manifest, dict):
        return {"error": "continuity manifest must be an object"}
    if has_resume and (not isinstance(resume_job_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,64}", resume_job_id)):
        return {"error": "resume_job_id must be a Matrix job id"}
    if isinstance(retries, bool) or not isinstance(retries, int) \
            or not 0 <= retries <= 4:
        return {"error": "retries must be an integer in 0..4"}
    if not isinstance(run_qc, bool):
        return {"error": "run_qc must be boolean"}
    if client is not None and (
            not isinstance(client, str)
            or (client and not re.fullmatch(r"[A-Za-z0-9_./-]{1,128}", client))):
        return {"error": "client must contain only letters, digits, _, ., /, or - (max 128)"}
    if has_manifest:
        polish = manifest.get("polish")
        if isinstance(polish, dict) and polish.get("enabled") is True:
            return {"error": "polish execution is deferred; set polish.enabled=false "
                             "and use media_polish separately after review"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        prepared = await _prepare_continuity_manifest(manifest) \
            if has_manifest else None
        res = await asyncio.to_thread(
            PIPELINE.continuity, prepared, resume_job_id, retries, run_qc,
            user=user, client=tag,
            on_job=_job_logger("media_continuity", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        context = {"resume_job_id": resume_job_id} if has_resume else {}
        return _continuity_error(exc, context)
    if non_blocking:
        return _non_blocking_result(res)
    result = _continuity_result(res)
    if res.get("job_id"):
        result["job_id"] = res["job_id"]
    return result


@mcp.tool(
    name="media_motion_qc",
    description=(
        "Analyze motion in an existing video through Matrix's deterministic "
        "CPU `/motion_qc` job. `source` must be a confined media_jobs video "
        "path or a local file under the Thor staging dir (auto-uploaded). "
        "`direction` is right|left|up|down. Optional `track_region` is "
        "normalized [x, y, width, height] for template tracking; omit it for "
        "frame-difference analysis. `max_frames` is 4..240 (default 120) and "
        "`threshold` is 1..255 (default 18). Returns an allowlisted "
        "motion_qc.json report reference plus motion_status "
        "(passed|failed|inconclusive), method, "
        "direction metrics, and visual_review=pending_visual_review. A done "
        "job means analysis completed, not that motion passed or that the "
        "video is visually approved. Use for individual clips and assembled "
        "cuts; media_continuity can run the same final-assembly analysis when "
        "manifest.motion.enabled=true. non_blocking defaults true and returns "
        "{job_id}; poll media_job_result(job_id). Validation and upstream errors are "
        "returned without raw response bodies."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_motion_qc(
    source: str,
    direction: str,
    track_region: Optional[List[float]] = None,
    max_frames: int = 120,
    threshold: float = 18.0,
    client: Optional[str] = None,
    non_blocking: bool = True,
    ctx: Context = None,
) -> dict:
    """Submit deterministic motion analysis; default to submit-and-poll."""
    try:
        options = validate_motion_qc_payload(
            source, direction, track_region, max_frames, threshold)
    except PipelineError as exc:
        return {"error": str(exc), "code": "motion_qc_validation_error"}
    err = _motion_source_error(source)
    if err:
        return {**err, "code": "motion_qc_validation_error"}
    if client is not None and (
            not isinstance(client, str)
            or (client and not re.fullmatch(r"[A-Za-z0-9_./-]{1,128}", client))):
        return {"error": "client must contain only letters, digits, _, ., /, or - (max 128)",
                "code": "motion_qc_validation_error"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.motion_qc, **options,
            user=user, client=tag,
            on_job=_job_logger("media_motion_qc", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _motion_qc_error(exc)
    if non_blocking:
        job_id = res.get("job_id") if isinstance(res, dict) else None
        if not isinstance(job_id, str) or not _CONTINUITY_JOB_ID_RE.fullmatch(job_id):
            return {"error": "Motion QC returned an invalid job id",
                    "code": "motion_qc_error"}
        return _non_blocking_result(res)
    result = _motion_tool_result(res)
    job_id = res.get("job_id") if isinstance(res, dict) else None
    if isinstance(job_id, str) and _CONTINUITY_JOB_ID_RE.fullmatch(job_id):
        result["job_id"] = job_id
    return result


@mcp.tool(
    name="media_text_to_speech",
    description=(
        "Generate voice-over speech via the GPU-host media pipeline. `voice` = a "
        "library name (see media_list_voices: trailer, default, narrator_f, "
        "deep_m, ...) or a path to a custom reference wav on the GPU host "
        "(3-15 s single-speaker clip). movie-trailer voice by default. "
        "Audition flow: media_list_voices -> this tool with a short line -> "
        "media_pull for a signed URL. Returns {path, location='gpu_host'}: the "
        "path is ON THE GPU HOST — pass it directly to media_assemble or other "
        "pipeline tools (inputs are auto-fetched) or call media_fetch to "
        "download it locally."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_text_to_speech(text: str, voice: str = "trailer",
                               client: Optional[str] = None,
                               non_blocking: bool = False,
                               ctx: Context = None) -> dict:
    """Script -> voice-over wav (GPU host)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(PIPELINE.text_to_speech, text, voice,
                                       client=tag,
                                       user=user, on_job=_job_logger("media_text_to_speech", tag),
                                       non_blocking=non_blocking)
    except Exception as exc:
        return _pipeline_error(exc, {"text": text[:80], "voice": voice})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_list_voices",
    description=(
        "List the TTS voice library (sync, instant): name, description, gender, "
        "style, and the audition sample path for each. Call this before "
        "generating VO to pick a voice (e.g. narrator_f for a female "
        "narrator). Returns {voices: [{name, description, gender, style, "
        "added, protected, ref_exists, sample}]}."
    ),
)
async def media_list_voices(ctx: Context = None) -> dict:
    """TTS voice library (GPU host, sync)."""
    try:
        voices = await asyncio.to_thread(PIPELINE.list_voices)
        return {"voices": voices}
    except Exception as exc:
        return _pipeline_error(exc, {})


@mcp.tool(
    name="media_add_voice",
    description=(
        "Register a new TTS voice from a reference wav on the GPU host (3-15 s "
        "of clean single-speaker speech; QC'd, normalized to 16 kHz mono, "
        "audition sample generated on the GPU). `source` = GPU-host path under "
        "the run/basedir dirs — stage external files with media_download or "
        "media_put first (they land in media_jobs/uploads/). Re-registering a "
        "name replaces it (protected names trailer/default -> 400). Returns "
        "{voice, ref, sample, ref_duration_s}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_add_voice(name: str, source: str, description: str = "",
                          gender: str = "", style: str = "",
                          client: Optional[str] = None,
                          non_blocking: bool = False,
                          ctx: Context = None) -> dict:
    """Register a TTS voice from a reference wav (GPU host, job)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.add_voice, name, source, description, gender, style,
            client=tag,
            user=user, on_job=_job_logger("media_add_voice", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"name": name, "source": source})
    if non_blocking:
        return _non_blocking_result(res)
    return res


@mcp.tool(
    name="media_delete_voice",
    description=(
        "Remove a TTS voice (ref + sample + manifest entry). `trailer` and "
        "`default` are protected (400); unknown names -> 404. Returns "
        "{\"deleted\": name}."
    ),
)
async def media_delete_voice(name: str, ctx: Context = None) -> dict:
    """Remove a TTS voice (GPU host, sync)."""
    try:
        return await asyncio.to_thread(PIPELINE.delete_voice, name)
    except Exception as exc:
        return _pipeline_error(exc, {"name": name})


@mcp.tool(
    name="media_generate_music",
    description=(
        "Generate music or a song (ACE-Step) via the GPU-host media pipeline. "
        "`lyrics` optional. `duration` = seconds (default 30; verified "
        "ACE-Step cap 240 — advertised in /health music_max_duration_s; "
        "above the cap -> clean 400, never silent truncation). Returns "
        "{path, location='gpu_host'}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_generate_music(prompt: str, lyrics: str = "", duration: int = 30, seed: int = 42,
                               client: Optional[str] = None,
                               non_blocking: bool = False,
                               ctx: Context = None) -> dict:
    """Prompt (+lyrics) -> song/instrumental wav (GPU host)."""
    if not isinstance(duration, int) or isinstance(duration, bool) or duration < 1:
        return {"error": f"duration must be an int >= 1 second (got {duration!r})"}
    try:
        cap = (await asyncio.to_thread(PIPELINE.health)).get("music_max_duration_s")
    except Exception:
        cap = None  # health unavailable — the pipeline's own 400 is the guard
    if cap and duration > cap:
        return {"error": f"duration {duration}s exceeds the verified ACE-Step cap of "
                         f"{cap}s (see /health music_max_duration_s)"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(PIPELINE.generate_music, prompt, lyrics, duration, seed,
                                       client=tag,
                                       user=user, on_job=_job_logger("media_generate_music", tag),
                                       non_blocking=non_blocking)
    except Exception as exc:
        return _pipeline_error(exc, {"prompt": prompt})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_transcribe_song",
    description=(
        "Transcribe a song into a GUITAR tab + timestamped lyrics via the "
        "GPU-host media-pipeline /transcribe flow (deterministic DSP + ASR + "
        "LLM polish — a strong DRAFT; verify against the recording). "
        "`source` = a YouTube URL (audio downloaded here via yt-dlp, then "
        "uploaded), a direct http(s) media URL (fetched on the GPU host), a "
        "GPU-host media_jobs path, or a local file under the staging dir "
        f"{MEDIA_STAGING_DIR} (auto-uploaded). v1: instrument='guitar', "
        "tuning='standard' only (6-string). `stems=true` (default) runs "
        "vocal-stem separation first (cleaner lyrics on dense mixes, +1-2 min; "
        "pass false to skip demucs). `full_notes=true` includes the full note "
        "events. `whisper_model` overrides the ASR model (default large-v3). "
        "CHORD/KEY/FINGERING SURFACE (deterministic post-processing — the LLM "
        "never touches it; defaults are faithful to the recording, every "
        "modification is opt-in): `transpose_semitones` (integer -12..12) "
        "shifts note events, chord symbols and the key label (tab + MIDI are "
        "re-rendered in the new key); `target_key` (a tonic like 'E', 'Bb', "
        "'F#m') transposes from the DETECTED key to that key (shortest "
        "direction, ±6; wins over transpose_semitones if both are given); "
        "`chord_style`: 'as_detected' (default; 7ths/9ths/6ths as detected) | "
        "'triads' (7th/9th/6th -> triad) | 'power' (every chord -> root+5th — "
        "idiomatic for metal, where the detected mode is unreliable); "
        "`capo=true` suggests the smallest capo (0-5) when the (transposed) "
        "key has no open shapes — chords are then shown as the finger shapes "
        "(shifted down by the capo, like a capo tab site); `shape_hints=true` "
        "(default) annotates every chord with its easiest fingering (open / "
        "E- or A-shape barre / power) computed on the final finger chord. "
        "Returns the job output paths {analysis, tab, lyrics, midi, audio} "
        "(GPU-host paths — media_fetch / media_pull each one) + the original "
        "source. Expect minutes per song: non_blocking=true returns {job_id} "
        "in ~1s — poll media_job_result(job_id, wait_seconds=20) until done."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_transcribe_song(
    source: str,
    instrument: str = "guitar",
    tuning: str = "standard",
    lyrics: bool = True,
    stems: bool = True,
    full_notes: bool = False,
    whisper_model: Optional[str] = None,
    transpose_semitones: int = 0,
    target_key: Optional[str] = None,
    chord_style: str = "as_detected",
    capo: bool = False,
    shape_hints: bool = True,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """YouTube URL / URL / host path / staging file -> guitar tab + lyrics.

    Chord/key/fingering surface (deterministic on the pipeline): transpose
    (semitones or target key), chord_style (as_detected/triads/power), capo
    suggestion, per-chord shape hints."""
    err = _validate_transcribe_opts(
        instrument, tuning, lyrics, stems, full_notes, transpose_semitones,
        target_key, chord_style, capo, shape_hints)
    if err:
        return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            _transcribe_pipeline, source, instrument, tuning, lyrics, stems,
            full_notes, whisper_model, transpose_semitones, target_key,
            chord_style.strip().lower(), capo, shape_hints, user, tag,
            _job_logger("media_transcribe_song", tag), non_blocking)
    except Exception as exc:
        return _pipeline_error(exc, {"source": source})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["source"] = source
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_render_tab_pdf",
    description=(
        "Render a transcribe job's guitar tab into a styled PDF song sheet "
        "(deterministic — no LLM). Fetches the job's tab.md / lyrics.txt / "
        "analysis.json from the GPU host, renders a print-quality PDF and "
        "saves it to the local media library. LAYOUT: (1) CHORDS — a grid of "
        "fixed-size chord fingering diagrams (name + shape + starting-fret "
        "annotation); (2) SCORE — a measure-aligned score per section so you "
        "can sing & play at once (with a friend): VOCALS lane (word-timed "
        "lyrics with a mini chord diagram above the measure where each change "
        "lands, from ASR word timestamps + chord event times), RHYTHM lane "
        "(chord diagrams, instrumental sections), SOLO lane (per-measure "
        "fretboard boards — same visual language as the CHORDS diagrams: dot "
        "size + duration tail = hold time, number = play order, h/p = "
        "hammer-on/pull-off, arrow = slide, wave = hold/vibrato — decoded by "
        "the SOLO KEY panel at the top of the SCORE part; over-dense measures "
        "fall back to the compact 6-line text tab. Measure-aligned so you can "
        "see where the solo falls against the singing/rhythm — a friend can "
        "play the SOLO lane while you sing). Header: Playfair Display title, "
        "key/BPM/tuning/capo chips. `solo_style` selects the SOLO lane "
        "rendering: 'board' (default) or 'text' (legacy compact 6-line "
        "tab). Use after "
        "media_transcribe_song: pass the job_id from the transcribe result "
        "(or media_job_result). `title`/`artist` override the LLM-guessed "
        "header — pass the real song identity whenever it's known. `slug` "
        "names the output subdirectory (default: job_id). Returns "
        "{local_path, size_bytes, pages, title, artist, sections, "
        "missing_shapes, synthesized_shapes} — missing_shapes = chord "
        "symbols with no known shape (rendered name only; a note line is "
        "added to the PDF), synthesized_shapes = symbols rendered by the "
        "synthesized-barre fallback (triad/barre approximation), "
        "solo_style = SOLO lane rendering used ('board' | 'text'), "
        "solo_fallbacks = measures too dense for a board (rendered as the "
        "compact text tab), bend_marks / vibrato_marks = Phase 4 pitch-"
        "contour b/v marks rendered in the SOLO lane (0 when the job "
        "predates pipeline pitch contours; a note line is added to the "
        "PDF when > 0). The PDF "
        "lands on the media host — publish it with the publish_file skill "
        "(subdirectory 'tabs') for a public URL, or fetch the raw artifacts "
        "with media_fetch."
    ),
)
async def media_render_tab_pdf(
    job_id: str,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    slug: Optional[str] = None,
    solo_style: Optional[str] = None,
) -> dict:
    """Transcribe job_id -> styled PDF song sheet (returns the local path)."""
    if not re.fullmatch(r"[a-z0-9]{8,64}", job_id or ""):
        return {"error": f"invalid job_id: {job_id!r} (expected a transcribe job id)"}
    slug = (slug or job_id).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug):
        return {"error": f"invalid slug: {slug!r} (lowercase letters, digits, dashes)"}
    out_dir = os.path.join(PIPELINE_FETCH_DIR, slug)
    work = tempfile.mkdtemp(prefix="tabpdf_")
    try:
        for art, required in (("tab.md", True), ("lyrics.txt", False),
                              ("analysis.json", False)):
            host_path = f"{_JOB_PREFIX}{job_id}/{art}"
            try:
                await asyncio.to_thread(PIPELINE.fetch, host_path, work)
            except Exception:
                if required:
                    return _pipeline_error(
                        Exception(f"{art} missing for job {job_id} "
                                  "(run media_transcribe_song first)"),
                        {"job_id": job_id})
        res = await asyncio.to_thread(
            tab_pdf.render, work, os.path.join(out_dir, f"{slug}-tab.pdf"),
            title, artist, solo_style)
        out = dict(res)
        out["job_id"] = job_id
        out["local_path"] = res["pdf"]
        out["size_bytes"] = os.path.getsize(res["pdf"])
        out["note"] = ("PDF is on the media host; publish it with the "
                       "publish_file skill (subdirectory 'tabs') for a "
                       "public URL.")
        return out
    except Exception as exc:
        return _pipeline_error(exc, {"job_id": job_id})
    finally:
        shutil.rmtree(work, ignore_errors=True)


@mcp.tool(
    name="media_sfx",
    description=(
        "Generate an SFX bed synced to a video clip (MMAudio) via the GPU-host media "
        "pipeline. `video` may be a local path OR a GPU-host path (auto-fetched). "
        "Returns {path, location='gpu_host'}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_sfx(video: str, description: str = "", duration: float = 8.0,
                    client: Optional[str] = None,
                    non_blocking: bool = False,
                    ctx: Context = None) -> dict:
    """Video -> synced SFX bed (GPU host)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        local_video = await _ensure_local(video)
        if not os.path.isfile(local_video):
            return {"error": f"Video not found (local or on GPU host): {video}"}
        res = await asyncio.to_thread(PIPELINE.sfx, local_video, description, duration,
                                       client=tag,
                                       user=user, on_job=_job_logger("media_sfx", tag),
                                       non_blocking=non_blocking)
    except Exception as exc:
        return _pipeline_error(exc, {"video": video})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_upscale_video",
    description=(
        "Upscale a video to 1080p via the GPU-host media pipeline. `video` may be a "
        "local path OR a GPU-host path (auto-fetched). pipeline: 'b' = SeedVR2 "
        "(quality, ~5 min), 'a2' = 4xUltrasharp (fast, ~1 min). Returns "
        "{path, location='gpu_host'}."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_upscale_video(
    video: str,
    pipeline: str = "b",
    resolution: int = 1080,
    noise_scale: float = 0.0,
    seed: int = 42,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video -> upscaled (GPU host)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        local_video = await _ensure_local(video)
        if not os.path.isfile(local_video):
            return {"error": f"Video not found (local or on GPU host): {video}"}
        res = await asyncio.to_thread(
            PIPELINE.upscale, local_video, pipeline, resolution, noise_scale, seed,
            client=tag,
            user=user, on_job=_job_logger("media_upscale_video", tag), non_blocking=non_blocking
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video, "pipeline": pipeline})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_polish",
    description=(
        "RTX finishing pass on a video via the GPU-host media pipeline "
        "(NVIDIA VFX nodes, 2026-12-13): SDK frame interpolation + Video "
        "Super Resolution in one job — the FAST companion to "
        "media_upscale_video (seconds, not minutes: 81f 832x480@16 -> 161f "
        "1664x960@32 in ~14 s; adds interpolated smoothness the diffusion "
        "upscalers don't). `video` may be a local path OR a GPU-host path "
        "(auto-fetched). `fps_in` = the source clip's rate (wan shots: 16; "
        "ltxv2b: 25). `multiplier` 2-16 -> output fps = fps_in * multiplier. "
        "`scale` 1.0-4.0 = resolution multiplier. `quality` LOW|MEDIUM|HIGH|"
        "ULTRA (default ULTRA). `fg_mode` LOW|MEDIUM|HIGH (default MEDIUM). "
        "Bad ranges are clean 400s at submit. "
        "Returns {path, location='gpu_host', fps_out, scale}. "
        "non_blocking=true submits without waiting — returns {job_id} in ~1s; "
        "poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_polish(
    video: str,
    fps_in: float = 16.0,
    multiplier: int = 2,
    scale: float = 2.0,
    quality: str = "ULTRA",
    fg_mode: str = "MEDIUM",
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video -> RTX-finished clip (GPU host): frame-rate bump + super-res."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        local_video = await _ensure_local(video)
        if not os.path.isfile(local_video):
            return {"error": f"Video not found (local or on GPU host): {video}"}
        res = await asyncio.to_thread(
            PIPELINE.polish, local_video, fps_in, multiplier, scale, quality,
            fg_mode, user=user, client=tag,
            on_job=_job_logger("media_polish", tag), non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video, "multiplier": multiplier,
                                     "scale": scale})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host",
            "fps_out": fps_in * multiplier, "scale": scale,
            "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_assemble",
    description=(
        "Concat video shots and mix VO + music + SFX into a final mp4 via the "
        "GPU-host media pipeline. `shots` MUST be GPU-host paths (as returned by "
        "media_generate_shot / media_upscale_video) — do NOT pass locally downloaded "
        "paths. vo/music/sfx are optional GPU-host paths. `upscale_each=true` runs "
        "SeedVR2 (B) on every shot before concat for 1080p-quality output (~5 "
        "min/shot; tune with upscale_resolution/noise_scale/fps/seed); "
        "`text_overlays` burns crisp titles into shots post-I2V (list of {text, "
        "start?, end?, position?, size?, color?} — LTXV warps baked-in text, so "
        "composite here). M4 extensions (backward compatible): `shots` entries may be "
        "objects {path, in?, out?, duration?} to trim/hold a shot (still image + "
        "duration renders a static clip); `sfx` may be a list [{path, at}] for "
        "timestamped placement. M1 (2026-11-19): `duration` on an object shot is "
        "NOW ENFORCED — the clip is frame-held (last frame) or trimmed to the "
        "requested length (±0.1 s tolerance = no-op), applied after in/out and "
        "before upscale_each; every adjustment is reported in the job's "
        "duration_adjustments (visible via media_list_jobs `output` — check it "
        "after a film assemble instead of assuming the plan total). TIMING: `sfx[].at`, `text_overlays` `start`/`end`, "
        "and `vo_start` are ABSOLUTE timeline seconds in the final cut — compute "
        "each shot's start as the sum of prior shots' durations (`media_info` on "
        "each shot); `vo_start` offsets the VO from t=0; `loudnorm` applies "
        "EBU R128 to the final mix. Grade (Films B2, 2026-11-27): `lut` = a "
        ".cube 3D LUT applied to the final concat in the same re-encode pass — "
        "a bundled name (cinematic_teal_amber / warm_neutral / cool_noir), a "
        "run-dir-relative path, or an absolute path (unresolvable -> clean 400 "
        "at submit); `grain` in 0.0..1.0 = subtle temporal film grain (out of "
        "range -> clean 400). Both absent = today's behavior (no grade). "
        "Returns {path, location='gpu_host'}; call "
        "media_fetch to download the final mp4 or media_pull for a signed public URL."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_assemble(
    shots: List[Union[str, dict]],
    vo: str = "",
    music: str = "",
    sfx: Union[str, List[dict]] = "",
    width: int = 1920,
    height: int = 1080,
    fps: int = 24,
    vo_volume: float = 1.0,
    music_volume: float = 0.35,
    sfx_volume: float = 0.9,
    vo_start: Optional[float] = None,
    loudnorm: bool = False,
    upscale_each: bool = False,
    upscale_resolution: int = 1080,
    upscale_noise_scale: float = 0.0,
    upscale_fps: int = 24,
    upscale_seed: int = 42,
    text_overlays: Optional[List[dict]] = None,
    lut: Optional[str] = None,
    grain: Optional[float] = None,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Concat shots + mix audio -> final mp4 (GPU host). Optional grade (Films
    B2): lut (.cube path or bundled name) + grain (0.0..1.0)."""
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    if grain is not None:
        if not isinstance(grain, (int, float)) or isinstance(grain, bool) \
                or not (0.0 <= float(grain) <= 1.0):
            return {"error": f"grain must be in 0.0..1.0 (got {grain!r})"}
    try:
        res = await asyncio.to_thread(
            PIPELINE.assemble, shots, vo or None, music or None, sfx or None,
            width, height, fps, vo_volume, music_volume, sfx_volume,
            vo_start=vo_start, loudnorm=loudnorm, upscale_each=upscale_each,
            upscale_resolution=upscale_resolution,
            upscale_noise_scale=upscale_noise_scale, upscale_fps=upscale_fps,
            upscale_seed=upscale_seed, text_overlays=text_overlays,
            lut=lut, grain=grain,
            client=tag,
            user=user, on_job=_job_logger("media_assemble", tag), non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"shots": shots})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


# ------------------------------------------------- submit-and-poll (long jobs)
@mcp.tool(
    name="media_job_result",
    description=(
        "Poll a media-pipeline job by job_id (from any tool's non_blocking "
        "submit). Blocks up to wait_seconds (default 20, max 25 — kept under "
        "the ~30s client tool-call timeout) and returns either the FINAL "
        "result — same shape as the blocking tool ({path, location} for media "
        "jobs, {shots} for storyboard, voice output for add_voice) — or "
        "{status: 'running'}: call media_job_result again to keep polling. "
        "While an assemble job is in flight the running response also carries "
        "progress: {stage, completed, total, label} (M5, 2026-11-19). "
        "Lost a job_id? Use media_list_jobs — durable ledger: finished jobs "
        "survive pipeline restarts, live in-flight jobs are included. "
        "Finished files are retained 14d and can be pulled via media_pull "
        "if you know the path. "
        "TIMEOUT/RETRY: the MCP gateway has a 60s hard timeout — transient "
        "'MCP request timed out' errors are expected on long orchestrations; "
        "retry the call (the job is unaffected). Submits return 503 + "
        "retry_after_seconds when the queue is full (1 running + 5 queued) — "
        "stop submitting and poll. Wrap all calls in retry logic (>=3 attempts)."
    ),
)
async def media_job_result(job_id: str, wait_seconds: float = 20.0,
                           ctx: Context = None) -> dict:
    """Long-poll GET /jobs/{job_id} up to wait_seconds (capped at 25s)."""
    wait = max(1.0, min(float(wait_seconds), _MAX_POLL_WAIT_S))
    try:
        r = await asyncio.to_thread(PIPELINE.poll_job, job_id, wait)
    except Exception as exc:
        return _pipeline_error(exc, {"job_id": job_id})
    job = r["job"]
    if r["status"] == "running":
        out = {"job_id": job_id, "flow": job.get("flow"),
               "status": "running", "waited_s": r.get("waited_s"),
               "note": "Still running — call media_job_result again to keep "
                       "polling (the job continues on the GPU host)."}
        if job.get("flow") not in ("continuity", "motion_qc") \
                and job.get("progress"):
            # M5: in-flight assemble progress; continuity/motion progress may
            # contain saved state and is intentionally not exposed.
            out["progress"] = job["progress"]
        return out
    if r["status"] in ("error", "timeout", "killed"):
        logger.info("DONE job_id=%s status=%s path=-", job_id, r["status"])
        if job.get("flow") in ("continuity", "motion_qc"):
            flow = job["flow"]
            label = "Motion QC" if flow == "motion_qc" else "Continuity"
            return {"job_id": job_id, "flow": flow,
                    "status": r["status"],
                    "error": f"{label} job {r['status']}; upstream details are not exposed"}
        return {"job_id": job_id, "flow": job.get("flow"),
                "status": r["status"], "error": job.get("error")}
    try:
        if job.get("flow") == "continuity":
            payload = _continuity_result(job.get("output"))
        elif job.get("flow") == "motion_qc":
            payload = _motion_tool_result(job.get("output"))
        else:
            payload = await asyncio.to_thread(PIPELINE.finalize_job, job)
    except Exception as exc:
        return _pipeline_error(exc, {"job_id": job_id})
    out = {"job_id": job_id, "flow": job.get("flow"), "status": "done"}
    if isinstance(payload, dict):
        out.update(payload)
    else:
        out["result"] = payload
    if "path" in out:
        out["note"] = _HOST_PATH_NOTE
    logger.info("DONE job_id=%s status=done path=%s", job_id,
                "-" if job.get("flow") == "continuity" else out.get("path") or "-")
    return out


@mcp.tool(
    name="media_list_jobs",
    description=(
        "List media-pipeline jobs from the pipeline's durable ledger — "
        "recovers job ids lost to session resets, timeouts, or crashed "
        "clients. Filters: status (queued|running|done|error|timeout|killed — "
        "default running), client (your tag, e.g. 'project/shot'), user, flow, "
        "since (ISO timestamp or '2h'/'30m'), limit (default 50, max 200). "
        "Returns {count, jobs: [{job_id, flow, status, client, user, "
        "created, done, model, duration_s, cost_usd, error, output, "
        "outputs}]} newest-first. Durable: finished jobs survive pipeline "
        "restarts; live in-flight jobs are included. Fetch a finished "
        "job's result with media_job_result(job_id), or "
        "media_fetch(host_path) to pull its artifact. "
        "TIMEOUT/RETRY: the MCP gateway has a 60s hard timeout — transient "
        "'MCP request timed out' errors are expected on long orchestrations; "
        "retry the call (the job is unaffected). Submits return 503 + "
        "retry_after_seconds when the queue is full (1 running + 5 queued) — "
        "stop submitting and poll. Wrap all calls in retry logic (>=3 "
        "attempts)."
    ),
)
async def media_list_jobs(status: str = "running", client: Optional[str] = None,
                          user: Optional[str] = None, flow: Optional[str] = None,
                          since: Optional[str] = None, limit: int = 50) -> dict:
    """GET /jobs with filters (durable ledger + live in-flight jobs)."""
    try:
        res = await asyncio.to_thread(
            PIPELINE.list_jobs, status=status, client=client, user=user,
            flow=flow, since=since, limit=max(1, min(int(limit), 200)))
        res = _audiobook_guard().filter_result("media_list_jobs", res)
        res = _safe_job_result(res)
        logger.info("LIST_JOBS status=%s client=%s user=%s flow=%s since=%s "
                    "limit=%s -> count=%d",
                    status, client, user, flow, since, limit, res.get("count", 0))
        return res
    except Exception as exc:
        if flow == "continuity":
            return _continuity_error(exc)
        if flow == "motion_qc":
            return _motion_qc_error(exc)
        return _pipeline_error(exc, {"status": status, "client": client})


@mcp.tool(
    name="media_kill_job",
    description=(
        "Kill a QUEUED media-pipeline job — frees its queue slot so the next "
        "queued job starts. Use it for superseded/orphaned jobs (a re-shot "
        "that replaced a queued submit, a job you no longer need). Only "
        "queued jobs can be killed: a RUNNING job is refused (GPU work is "
        "never killed mid-flight — wait for it instead); terminal jobs "
        "(done/error/timeout/killed) are an idempotent no-op, not an error. "
        "`client` scopes the kill to your tag — pass the SAME client tag you "
        "submitted the job with (a mismatch is refused); omit it for an "
        "untagged job. Returns {job_id, killed, status} — on a real kill "
        "also queue_position_freed (how far back the queue moved). "
        "Check the queue first with media_queue_status; find a lost job_id "
        "with media_list_jobs. " + _TIMEOUT_NOTE
    ),
)
async def media_kill_job(job_id: str, client: Optional[str] = None,
                         ctx: Context = None) -> dict:
    """DELETE /jobs/{job_id} (queued-only kill; frees the FIFO slot)."""
    try:
        res = await asyncio.to_thread(PIPELINE.kill_job, job_id, client)
        logger.info("KILL job_id=%s client=%s -> killed=%s status=%s "
                    "queue_position_freed=%s",
                    job_id, client or "-", res.get("killed"),
                    res.get("status"), res.get("queue_position_freed", "-"))
        return res
    except Exception as exc:
        return _pipeline_error(exc, {"job_id": job_id, "client": client})


@mcp.tool(
    name="media_queue_status",
    description=(
        "Cheap global view of the media-pipeline job queue: how many jobs "
        "are running/queued, WHO is waiting (job_id, flow, client tag, how "
        "long each has waited — FIFO order), and the pipeline's feature "
        "list. Use it BEFORE submitting (a full queue rejects with 503 + "
        "retry_after_seconds — check here first) and to estimate wait: "
        "oldest_queued.waited_s plus the known per-flow wall-clocks (I2V "
        "wan14b ~10–12 min/clip; upscale SeedVR2 ~12.5 min/shot under "
        "contention; draft assemble ~90 s/36 shots). Returns {ok, pending, "
        "running, queued, max_concurrent, max_queue_depth, queue: {counts, "
        "queued_jobs, oldest_queued}, features}. " + _TIMEOUT_NOTE
    ),
)
async def media_queue_status(ctx: Context = None) -> dict:
    """GET /health -> queue summary (M3)."""
    try:
        res = await asyncio.to_thread(PIPELINE.queue_status)
        res = _audiobook_guard().filter_result("media_queue_status", res)
        res = _safe_job_result(res)
        logger.info("QUEUE_STATUS ok=%s pending=%s running=%d queued=%d",
                    res.get("ok"), res.get("pending"),
                    len(res.get("running") or []),
                    len(res.get("queued") or []))
        return res
    except Exception as exc:
        return _pipeline_error(exc, {})


@mcp.tool(
    name="media_fetch",
    description=(
        "Download a media-pipeline result from the GPU host to the local media "
        "library (MEDIA_PIPELINE_FETCH_DIR, default "
        f"{PIPELINE_FETCH_DIR}) and return the local path. Use this to deliver the "
        "final artifact (or any intermediate) to the user / other local tools. "
        "On a basename collision in the destination dir the file is saved "
        "under a suffixed name (vo.wav -> vo_2.wav) — existing files are "
        "NEVER overwritten."
    ),
)
async def media_fetch(host_path: str, subdirectory: str = "") -> dict:
    """GPU-host path -> local file (basename collisions are suffixed)."""
    if not _is_host_path(host_path):
        return {
            "error": (
                f"Not a GPU-host pipeline path: {host_path}. "
                "media_fetch downloads pipeline results (paths starting with "
                f"{_JOB_PREFIX})."
            )
        }
    dest = PIPELINE_FETCH_DIR if not subdirectory else os.path.join(
        PIPELINE_FETCH_DIR, subdirectory
    )
    try:
        local = await asyncio.to_thread(PIPELINE.fetch, host_path, dest)
        expected = os.path.join(dest, os.path.basename(host_path))
        renamed = os.path.abspath(local) != os.path.abspath(expected)
        logger.info("FETCH host_path=%s local_path=%s%s",
                    host_path, local,
                    " (basename collision — suffixed, nothing overwritten)"
                    if renamed else "")
        out = {
            "local_path": local,
            "host_path": host_path,
            "size_bytes": os.path.getsize(local),
        }
        if renamed:
            out["renamed"] = True
            out["note"] = ("basename collision in the fetch dir — the file "
                           "was saved under a suffixed name (the existing "
                           "file is untouched)")
        return out
    except Exception as exc:
        return _pipeline_error(exc, {"host_path": host_path})


@mcp.tool(
    name="media_trim",
    description=(
        "Cut a clip to a time range via the GPU-host media pipeline (ffmpeg trim; "
        "always re-encodes, libx264 crf 18). `source` may be a GPU-host path OR a "
        f"local file under the staging dir {MEDIA_STAGING_DIR} (auto-uploaded). "
        "Exactly one of `end` or `duration`. Optional fps/width/height. Returns "
        "{path, location='gpu_host'}; verify with media_info."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_trim(
    source: str,
    start: float = 0.0,
    end: Optional[float] = None,
    duration: Optional[float] = None,
    fps: Optional[int] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Cut a clip to a time range (GPU host, ffmpeg)."""
    err = _staging_error(source, "source")
    if err:
        return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.trim, source, start, end, duration, fps, width, height,
            client=tag,
            user=user, on_job=_job_logger("media_trim", tag), non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"source": source})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_freeze",
    description=(
        "Turn a still image or a video frame into a pixel-static N-second clip via "
        "the GPU-host media pipeline (ffmpeg — NO generative model, so faces and "
        "overlaid text don't warp). `source` may be a GPU-host path OR a local file "
        f"under the staging dir {MEDIA_STAGING_DIR} (auto-uploaded). `frame` is a "
        "frame INDEX (0-based) when source is a video. Returns {path, "
        "location='gpu_host'}; accepted by media_assemble."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_freeze(
    source: str,
    frame: int = 0,
    duration: float = 2.0,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Image/frame -> static N-s clip (GPU host, ffmpeg)."""
    err = _staging_error(source, "source")
    if err:
        return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.freeze, source, frame, duration, width, height, fps,
            client=tag,
            user=user, on_job=_job_logger("media_freeze", tag), non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"source": source})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_caption",
    description=(
        "Burn text into a clip via the GPU-host media pipeline (ffmpeg drawtext, "
        "textfile-based — reliable where generative text is not; multiline OK). "
        "`source` may be a GPU-host path OR a local file under the staging dir "
        f"{MEDIA_STAGING_DIR} (auto-uploaded). `end` defaults to clip end. Returns "
        "{path, location='gpu_host'}; verify with media_info + a vision frame read."
" non_blocking=true submits without waiting — returns {job_id} in ~1s; poll media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_caption(
    source: str,
    text: str,
    start: float = 0.0,
    end: Optional[float] = None,
    position: str = "bottom",
    font_size: Optional[int] = None,
    font: str = "DejaVuSans-Bold.ttf",
    color: str = "white",
    outline: int = 3,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Burn text into a clip (GPU host, ffmpeg drawtext)."""
    err = _staging_error(source, "source")
    if err:
        return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.caption, source, text, start, end, position, font_size,
            font, color, outline, user=user, client=tag,
            on_job=_job_logger("media_caption", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"source": source, "text": text[:80]})
    if non_blocking:
        return _non_blocking_result(res)
    return {"path": res, "location": "gpu_host", "note": _HOST_PATH_NOTE}


@mcp.tool(
    name="media_info",
    description=(
        "ffprobe metadata for a media_jobs file on the GPU host (sync, instant): "
        "{duration_s, width, height, fps, video_codec, audio_codecs[], size_bytes, "
        "bitrate_bps}. Use it to measure duration/codec/resolution through the "
        "pipeline (e.g. verify trims, check VO-vs-cut fit)."
    ),
)
async def media_info(path: str, ctx: Context = None) -> dict:
    """ffprobe metadata (GPU host, sync)."""
    try:
        return await asyncio.to_thread(PIPELINE.info, path)
    except Exception as exc:
        return _pipeline_error(exc, {"path": path})


@mcp.tool(
    name="media_upload",
    description=(
        "Copy a file from the MATRIX host into media_jobs (sync): e.g. pull a "
        "ComfyUI output/ artifact into the pipeline. `source` MUST be under the "
        "ComfyUI basedir on matrix (400 otherwise). Returns {path} — the "
        "media_jobs path to use in subsequent tools."
    ),
)
async def media_upload(source: str, subdirectory: str = "",
                       ctx: Context = None) -> dict:
    """Matrix basedir file -> media_jobs (sync)."""
    try:
        p = await asyncio.to_thread(PIPELINE.upload_local, source, subdirectory or None)
        return {"path": p, "location": "gpu_host", "note": _HOST_PATH_NOTE}
    except Exception as exc:
        return _pipeline_error(exc, {"source": source})


@mcp.tool(
    name="media_download",
    description=(
        "Fetch a URL into media_jobs on the GPU host (sync): ingests external or "
        "LAN-hosted media the pipeline can then use. Returns {path} — the "
        "media_jobs path to use in subsequent tools."
    ),
)
async def media_download(url: str, subdirectory: str = "", filename: str = "",
                         ctx: Context = None) -> dict:
    """URL -> media_jobs (sync)."""
    try:
        p = await asyncio.to_thread(
            PIPELINE.download, url, subdirectory or None, filename or None)
        return {"path": p, "location": "gpu_host", "note": _HOST_PATH_NOTE}
    except Exception as exc:
        return _pipeline_error(exc, {"url": url})


@mcp.tool(
    name="media_put",
    description=(
        f"Push a thor-local file to the GPU-host media pipeline (sync, multipart): "
        f"`local_file` must live under the staging dir {MEDIA_STAGING_DIR} (the "
        "only thor-local input root this container can read). 500MB cap. Returns "
        "{path} — the media_jobs path to use in subsequent tools. GPU-host paths "
        "are returned unchanged (already on the pipeline). Off-LAN clients that "
        "can't stage a file here use the raw public route "
        "https://siri.choukalos.com/media/pipeline/upload (X-Api-Key) instead."
    ),
)
async def media_put(local_file: str, subdirectory: str = "",
                   ctx: Context = None) -> dict:
    """Local staging file -> media_jobs (sync)."""
    if _is_host_path(local_file):
        return {"path": local_file, "location": "gpu_host",
                "note": "Already a GPU-host path — no upload needed.",
                "note2": _HOST_PATH_NOTE}
    err = _staging_error(local_file, "local_file")
    if err:
        return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    try:
        p = await asyncio.to_thread(PIPELINE.put, local_file, subdirectory or None)
        return {"path": p, "location": "gpu_host", "note": _HOST_PATH_NOTE}
    except Exception as exc:
        return _pipeline_error(exc, {"local_file": local_file})


@mcp.tool(
    name="media_pull",
    description=(
        "Mint a signed public URL for a media_jobs file (absolute GPU-host path, "
        "relative media_jobs/<job_id>/<file> path, or job_id): returns "
        f"{MEDIA_PUBLIC_URL}/dl/<token> with expiry — anyone anywhere can curl it "
        "(the token IS the credential; no homelab access, no website publishing). "
        "TTL 1–168h (default 24). Optional local_dir also copies the file to the "
        "local media library (LAN fetch, like media_fetch). Use this to get a "
        "finished video back without publishing it."
    ),
)
async def media_pull(path: str, ttl_hours: float = 24, local_dir: str = "",
                    ctx: Context = None) -> dict:
    """media_jobs path/job_id -> signed public URL (+ optional local copy)."""
    try:
        out = await asyncio.to_thread(
            PIPELINE.pull, path, ttl_hours, local_dir or None)
        return out
    except Exception as exc:
        return _pipeline_error(exc, {"path": path})


# ---------------------------------------------------------------------------
# Creative project store (Films B1, 2026-11-28; P0 NAS-canonical flip +
# `kind` schema, 2026-11-29 — see README "Creative project store")
# NAS-canonical creative projects on the workspace share: a SYNC surface
# (no job_id, no queue) — assets, two-tier shotplan, storyboard pages, the
# per-kind approve gates, and the append-only NAS push. The NAS copy is the
# source of truth (nas_root); the GPU-host store is a rebuildable working
# cache (hydrate on load, push after every mutation; a NAS failure never
# fails a mutation — nas_sync.pending + hourly retry).
# ---------------------------------------------------------------------------

@mcp.tool(
    name="media_project_create",
    description=(
        "Create a CREATIVE PROJECT in the NAS-canonical project store "
        "(Films B1 + P0, 2026-11-29 — sync, instant): the durable store for "
        "creative pre-production (assets, shotplan, storyboard pages, "
        "approval state) — the NAS workspace share is the source of truth "
        "(nas_root); the GPU-host copy is a rebuildable working cache. "
        "`slug` = ^[a-z0-9_]{1,64}$ (400 otherwise; 409 if it already "
        "exists); `title` optional; `kind` optional = film | comic | song | "
        "album | art | story | presentation (default film — the legacy "
        "film behavior; 400 on an unknown kind). Start every creative "
        "workflow here — the store is the durable source of truth "
        "(media_project_get) that survives session resets. Returns "
        "{slug, project (abs dir), status: 'draft', nas_sync}."
    ),
)
async def media_project_create(slug: str, title: Optional[str] = None,
                               kind: Optional[str] = None,
                               ctx: Context = None) -> dict:
    """POST /projects (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    err = _validate_kind(kind)
    if err:
        return err
    try:
        return await asyncio.to_thread(PIPELINE.project_create, slug, title,
                                       kind)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug})


@mcp.tool(
    name="media_project_list",
    description=(
        "List CREATIVE PROJECTS in the NAS-canonical project store (Films "
        "B1 + P0 — sync, instant): {projects: [{slug, title, status, "
        "updated, nas_pending}], root (GPU-host working cache), nas_root "
        "(the NAS source of truth)}. Use it to find an existing project's "
        "slug after a session reset (media_project_get / "
        "media_project_approve / ...)."
    ),
)
async def media_project_list(ctx: Context = None) -> dict:
    """GET /projects (GPU host, sync)."""
    try:
        return await asyncio.to_thread(PIPELINE.project_list)
    except Exception as exc:
        return _pipeline_error(exc, {})


@mcp.tool(
    name="media_project_get",
    description=(
        "Get a CREATIVE PROJECT's full state (Films B1 + P0 — sync, instant; "
        "404 for an unknown slug): {slug, title, kind (film|comic|song|"
        "album|art|story|presentation, default film), status ('draft' -> "
        "'storyboard_approved' for film; 'approved' once a per-kind gate "
        "lands), created, updated, approval (film: storyboard timestamp + "
        "by + note; other kinds: gates map {<gate>: {ts, by, note}}), "
        "nas_sync (last/ok/pending/files), assets (path -> {size, added}), "
        "tree (per-section file counts), takes}. Start every creative "
        "workflow here (project-first): it is the durable source of truth, "
        "not the local state file. Check the approval gates before spending "
        "on the next expensive unit (the approve gate) and "
        "nas_sync.pending before publishing."
    ),
)
async def media_project_get(slug: str, ctx: Context = None) -> dict:
    """GET /projects/{slug} (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    try:
        return await asyncio.to_thread(PIPELINE.project_get, slug)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug})


@mcp.tool(
    name="media_project_asset",
    description=(
        "Register an asset into a CREATIVE PROJECT (Films B1 + P0 — sync, "
        "instant): char sheet / env plate / keyframe / voice ref / script / "
        "story bible / panel / master — any project file. `path` = "
        "project-relative destination (e.g. 'bible/characters/hero/"
        "turnaround.png', 'storyboard/script.md', 'story-bible/canon.json', "
        "'panels/page_01/p01_01.png'; 400 on '..' or absolute paths). "
        "`file` = a local file under the staging dir "
        f"{MEDIA_STAGING_DIR} OR a GPU-host path (auto-fetched first) — "
        "generate keyframes with media_generate_image, fetch them with "
        "media_fetch, then register them here. The project is pushed to "
        "the NAS (the source of truth) after the mutation (nas_sync). "
        "Returns {path (abs), size}."
    ),
)
async def media_project_asset(slug: str, path: str, file: str,
                              ctx: Context = None) -> dict:
    """POST /projects/{slug}/assets (GPU host, sync, multipart)."""
    err = _validate_slug(slug)
    if err:
        return err
    if not path or path.startswith("/") or ".." in path.split("/"):
        return {"error": f"invalid project-relative path: {path!r} "
                         "(no '..' or absolute paths)"}
    err = _staging_error(file, "file")
    if err:
        return err
    try:
        local_file = await _ensure_local(file)
        if not os.path.isfile(local_file):
            return {"error": f"file not found (local or on GPU host): {file}"}
        res = await asyncio.to_thread(
            PIPELINE.project_asset, slug, path, local_file)
        res["location"] = "gpu_host"
        return res
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug, "path": path})


@mcp.tool(
    name="media_project_shotplan",
    description=(
        "Get or save the two-tier SHOTPLAN of a film project (Films B1 — "
        "sync, pure pass-through): `shotplan` omitted -> GET the saved plan "
        "(404 when none saved): the scene object (Scene -> Beats -> "
        "Micro-shots) + server-managed `saved` (ISO ts) + `schema_warnings` "
        "(non-fatal, e.g. motion verbs in a keyframe_prompt). `shotplan` "
        "given -> POST/replace it. The pipeline validates server-side "
        "(enums, duration_frames 4k+1, action_impact <=49f, unique "
        "shot_id, end_keyframe_prompt when use_end_frame_anchor) — 400s "
        "carry the exact field errors (detail: 'shotplan validation "
        "failed: <field> ...') and are surfaced verbatim. Returns the save "
        "response {shotplan (abs path), warnings} or the saved document."
    ),
)
async def media_project_shotplan(slug: str, shotplan: Optional[dict] = None,
                                 ctx: Context = None) -> dict:
    """POST/GET /projects/{slug}/shotplan (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    try:
        return await asyncio.to_thread(PIPELINE.project_shotplan, slug,
                                       shotplan)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug,
                                     "saving": shotplan is not None})


@mcp.tool(
    name="media_project_storyboard_pages",
    description=(
        "Render a film project's shotplan keyframes into labeled review "
        "GRID PAGES (Films B1 — SYNC ffmpeg-only pass-through, not a "
        "pipeline job — returns directly): `per_page` 1..24 (default 6), "
        "`page_size` 'WxH' (64..2048 each; default '640x360'). Missing "
        "keyframes render as placeholder cells. 400 on bad params or a "
        "missing shotplan. Returns {pages: [abs page paths], n_shots, "
        "n_pages, page_size, per_page} — media_fetch the pages for human "
        "review (the review loop: present -> accept/revise -> regenerate "
        "only changed keyframes -> re-render)."
        + _TIMEOUT_NOTE
    ),
)
async def media_project_storyboard_pages(slug: str, per_page: int = 6,
                                         page_size: str = "640x360",
                                         ctx: Context = None) -> dict:
    """POST /projects/{slug}/storyboard_pages (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    if not isinstance(per_page, int) or isinstance(per_page, bool) \
            or not (1 <= per_page <= 24):
        return {"error": f"per_page must be an int in 1..24 (got {per_page!r})"}
    m = re.fullmatch(r"(\d{1,4})x(\d{1,4})", (page_size or "").strip())
    if not m or not (64 <= int(m.group(1)) <= 2048
                     and 64 <= int(m.group(2)) <= 2048):
        return {"error": f"page_size must be 'WxH' with 64..2048 each "
                         f"(got {page_size!r})"}
    try:
        return await asyncio.to_thread(
            PIPELINE.project_storyboard_pages, slug, per_page, page_size)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug})


@mcp.tool(
    name="media_project_approve",
    description=(
        "The review/APPROVE GATE for a creative project (Films B1 + P0 — "
        "sync, idempotent): records the approval for `what` (per-kind "
        "targets, 2026-11-29): film: 'storyboard' (legacy — status -> "
        "'storyboard_approved'); story: 'outline'; comic: 'thumbnails' and "
        "'page_<n>' (page-at-a-time); album: 'concept'; art: 'spec'; "
        "presentation: 'outline'. A 400 names the valid gates for the "
        "project's kind. HARD RULE: the next unit of expensive spend does "
        "not start until the previous unit's gate has landed (film: no I2V/"
        "draft spend before the storyboard gate; comic: no panel art before "
        "the thumbnails gate; album: no generation before the concept "
        "gate). Call it after the user explicitly accepts the cheap pass, "
        "then media_project_sync (the NAS copy is permanent). Returns "
        "{slug, status, approval (kind-shaped)}."
    ),
)
async def media_project_approve(slug: str, what: str = "storyboard",
                                note: Optional[str] = None,
                                ctx: Context = None) -> dict:
    """POST /projects/{slug}/approve (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    try:
        return await asyncio.to_thread(PIPELINE.project_approve, slug, what,
                                       note)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug, "what": what})


@mcp.tool(
    name="media_project_sync",
    description=(
        "Force the push of a creative project to the NAS-canonical store "
        "NOW (Films B1 + P0 — sync): the store auto-pushes after every "
        "mutation (append-only; a NAS failure never fails a mutation — it "
        "sets nas_sync.pending and retries hourly). Use it after "
        "media_project_approve (the NAS copy is permanent) and before "
        "publishing to confirm the push is complete. Success: {ok: true, "
        "pending: false, files, local_files, dest} (dest = the NAS path); "
        "failure: {ok: false, pending: true, reason, files: 0} (not an "
        "error — the working copy is intact on the GPU host)."
        + _TIMEOUT_NOTE
    ),
)
async def media_project_sync(slug: str, ctx: Context = None) -> dict:
    """POST /projects/{slug}/sync (GPU host, sync)."""
    err = _validate_slug(slug)
    if err:
        return err
    try:
        return await asyncio.to_thread(PIPELINE.project_sync, slug)
    except Exception as exc:
        return _pipeline_error(exc, {"slug": slug})


# ---------------------------------------------------------------------------
# Film production flows (Films B2–B5, 2026-11-27)
# Job tools (non_blocking + media_job_result polling, user/client identity,
# {path, location} results). Inputs: absolute GPU-host paths and run-dir-
# relative paths pass through (the pipeline resolves them on the host —
# project files live under media_projects/); local files must be under the
# staging dir (auto-uploaded).
# ---------------------------------------------------------------------------

@mcp.tool(
    name="media_animatic",
    description=(
        "Tier-0 PACING GATE (Films B2, 2026-11-27 — job, ffmpeg only, no "
        "GPU): stitch the storyboard keyframes into a preview cut with "
        "simulated camera moves + shot labels + optional audio, so a whole "
        "scene can be watched in ~20 s before burning video-diffusion time. "
        "`manifest` = [{image, duration, move}]: image = absolute GPU-host "
        "path or run-dir-relative path (project keyframes pass through) OR "
        f"a local staging file ({MEDIA_STAGING_DIR}, auto-uploaded); "
        "duration = seconds (default 2.0); move in push_in/pull_out/"
        "pan_left/pan_right/shake/static (default static; unknown -> clean "
        "400 at submit). `audio` optional (same path semantics) — muxed "
        "with -shortest. width/height/fps default 1280x720@24. Returns "
        "{path (video), location, shots, duration_s, width, height, fps}; "
        "media_fetch / media_pull it for the user to watch. non_blocking=true "
        "submits without waiting — returns {job_id} in ~1s; poll "
        "media_job_result(job_id) for the result."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_animatic(
    manifest: List[dict],
    audio: Optional[str] = None,
    width: int = 1280,
    height: int = 720,
    fps: int = 24,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Storyboard keyframes -> preview cut (GPU host, ffmpeg)."""
    if not isinstance(manifest, list) or not manifest:
        return {"error": "manifest must be a non-empty list of "
                         "{image, duration, move}"}
    for i, shot in enumerate(manifest):
        if not isinstance(shot, dict) or not shot.get("image"):
            return {"error": f"manifest[{i}] must be an object with an "
                             f"'image' (got {shot!r})"}
        err = _films_input_error(str(shot["image"]), f"manifest[{i}].image")
        if err:
            return err
    if audio is not None:
        err = _films_input_error(audio, "audio")
        if err:
            return err
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.animatic, manifest, audio, width, height, fps,
            client=tag,
            user=user, on_job=_job_logger("media_animatic", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"shots": len(manifest)})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("video")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_extract_frame",
    description=(
        "Extract frame(s) from a video (Films B2 — job, ffmpeg only): for "
        "frame-chaining (last clean frame -> the next shot's start "
        "keyframe) and QC. `video` = absolute GPU-host path or run-dir-"
        "relative path OR a local staging file ("
        f"{MEDIA_STAGING_DIR}, auto-uploaded). EXACTLY ONE of: `frame` (int "
        "index, 0-based), `time` (seconds), `positions` (list of "
        "'first'/'middle'/'last'), `n` (int -> n frames evenly spaced "
        "across the duration) — anything else is a clean 400 at submit. "
        "The last frame is clamped 100 ms before the end. Returns {frames: "
        "[abs .png paths], count, location} — media_fetch them (a chained "
        "frame is passed to media_generate_shot's keyframe after media_put, "
        "or registered with media_project_asset)."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_extract_frame(
    video: str,
    frame: Optional[int] = None,
    time: Optional[float] = None,
    positions: Optional[List[str]] = None,
    n: Optional[int] = None,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video -> frame(s) (GPU host, ffmpeg)."""
    err = _films_input_error(video, "video")
    if err:
        return err
    if sum(x is not None for x in (frame, time, positions, n)) != 1:
        return {"error": "provide exactly one of: frame (int), time (s), "
                         "positions (list), n (int even-spacing)"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.extract_frame, video, frame, time, positions, n,
            client=tag,
            user=user, on_job=_job_logger("media_extract_frame", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_qc_montage",
    description=(
        "Clip QC montage (Films B3 — job, ffmpeg only): n even-spaced frames "
        "(first/middle/last for n=3) -> a SINGLE hstack PNG with index + "
        "timestamp labels — one image -> one vision call (the QC pattern: "
        "vision-check 2-3 frames per clip post-I2V; spatial/anatomy fail -> "
        "re-seed <=3x then flag to user). `video` = absolute GPU-host path "
        "or run-dir-relative path OR a local staging file "
        f"({MEDIA_STAGING_DIR}, auto-uploaded). `n` 2..12 (default 3); "
        "`label` default true. Returns {path (image), location, frames, "
        "timestamps}; media_fetch it for a vision read."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_qc_montage(
    video: str,
    n: int = 3,
    label: bool = True,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video -> one labeled hstack QC PNG (GPU host, ffmpeg)."""
    err = _films_input_error(video, "video")
    if err:
        return err
    if not isinstance(n, int) or isinstance(n, bool) or not (2 <= n <= 12):
        return {"error": f"n must be an int in 2..12 (got {n!r})"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.qc_montage, video, n, label,
            client=tag,
            user=user, on_job=_job_logger("media_qc_montage", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("image")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_montage",
    description=(
        "Generic video -> montage GRID (Films B5 — job, ffmpeg only): n "
        "even-spaced frames (inclusive ends; last clamped 100 ms before the "
        "end) -> a grid PNG of cols=ceil(sqrt(n)) x rows=ceil(n/cols) cells "
        "(default 9 = 3x3; the last row is padded with black cells), each "
        "cell scaled to width x height with an optional index+timestamp "
        "label. Fun tool + long-render review. `video` = absolute GPU-host "
        "path or run-dir-relative path OR a local staging file "
        f"({MEDIA_STAGING_DIR}, auto-uploaded). `n` 2..36 (default 9); "
        "`label` default true. Returns {path (image), location, frames, "
        "grid ('<cols>x<rows>'), timestamps}; media_fetch it."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_montage(
    video: str,
    n: int = 9,
    label: bool = True,
    width: int = 480,
    height: int = 270,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video -> grid PNG montage (GPU host, ffmpeg)."""
    err = _films_input_error(video, "video")
    if err:
        return err
    if not isinstance(n, int) or isinstance(n, bool) or not (2 <= n <= 36):
        return {"error": f"n must be an int in 2..36 (got {n!r})"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.montage, video, n, label, width, height,
            client=tag,
            user=user, on_job=_job_logger("media_montage", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("image")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_montage_image",
    description=(
        "Stills -> labeled grid PNG (the stills sibling of media_montage, "
        "which is video-only; job, ffmpeg only — no GPU). Use for panel / "
        "contact-sheet QC: comics, any stills batch. `images` = 2..36 paths, "
        "each an absolute GPU-host path or run-dir-relative path OR a local "
        f"staging file ({MEDIA_STAGING_DIR}, auto-uploaded per entry). "
        "`cols`/`rows` optional (default cols=ceil(sqrt(n)); last row padded "
        "black). `width`/`height` = cell px (default 480x270), `label` = "
        "index labels (default true), `gutter` = black pad px (default 4). "
        "~1-2 s. Returns {path, cells, grid, location}."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_montage_image(
    images: List[str],
    cols: Optional[int] = None,
    rows: Optional[int] = None,
    width: int = 480,
    height: int = 270,
    label: bool = True,
    gutter: int = 4,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Stills -> grid PNG (GPU host, ffmpeg)."""
    if not isinstance(images, list) or not (2 <= len(images) <= 36):
        n = len(images) if isinstance(images, list) else type(images).__name__
        return {"error": f"images must be a list of 2..36 paths (got {n!r})"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.montage_image, images, cols, rows, width, height,
            label, gutter,
            client=tag, user=user, on_job=_job_logger("media_montage_image", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"images": images})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("image")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_upscale_image",
    description=(
        "Upscale a STILL image (the stills sibling of media_upscale_video; "
        "job, GPU). Use for print-quality stills — comic panels (300 DPI "
        "pages), cover art, any high-res still. `image` = absolute GPU-host "
        "path or run-dir-relative path OR local staging file "
        f"({MEDIA_STAGING_DIR}, auto-uploaded). `pipeline` 'a2' (4xUltrasharp "
        "fast path ~1 min, default) | 'b' (SeedVR2 quality). `resolution` = "
        "longest-side target px (default 1080, >= 64; aspect preserved). "
        "`noise_scale`/`seed` apply to SeedVR2 (b) only. Returns {path, "
        "width, height, location}."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_upscale_image(
    image: str,
    pipeline: str = "a2",
    resolution: int = 1080,
    noise_scale: float = 0.0,
    seed: int = 42,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Still image -> upscaled (GPU host)."""
    if pipeline not in ("a2", "b"):
        return {"error": "pipeline must be 'a2' (4xUltrasharp) or 'b' (SeedVR2)"}
    if not isinstance(resolution, int) or isinstance(resolution, bool) or resolution < 64:
        return {"error": f"resolution must be an int >= 64 (got {resolution!r})"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.upscale_image, image, pipeline, resolution, noise_scale, seed,
            client=tag, user=user, on_job=_job_logger("media_upscale_image", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"image": image})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("image")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_separate_stems",
    description=(
        "Separate an audio track into stems (demucs — job, GPU). Use for "
        "vocal/instrumental splits: karaoke, remixes, A/B vocal takes, clean "
        "instrumentals from generated or recorded songs. `audio` = absolute "
        "GPU-host path or run-dir-relative path OR local staging file "
        f"({MEDIA_STAGING_DIR}, auto-uploaded); must carry an audio stream. "
        "`model` 'htdemucs' (default) | 'htdemucs_ft' (fine-tuned, higher "
        "quality, slower). `six_stems` false (default) -> {vocals, "
        "accompaniment}; true -> {vocals, drums, bass, other}. ~2-4x source "
        "duration on the GPU queue (a 3-min song ~6-12 min). Returns "
        "{vocals, accompaniment | drums, bass, other, location}."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_separate_stems(
    audio: str,
    model: str = "htdemucs",
    six_stems: bool = False,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Audio -> stems (GPU host, demucs)."""
    if model not in ("htdemucs", "htdemucs_ft"):
        return {"error": "model must be 'htdemucs' or 'htdemucs_ft'"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.separate_stems, audio, model, six_stems,
            client=tag, user=user, on_job=_job_logger("media_separate_stems", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"audio": audio})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


@mcp.tool(
    name="media_lipsync",
    description=(
        "Lip-sync a clip to a dialogue line (Films B4 — job, GPU 1, "
        "MuseTalk v1.5): the LOWER face is re-animated to the audio (upper "
        "face untouched; the source audio is muxed in unchanged). Use it "
        "post-render on lip_sync_required shots (the dialogue motion prompts "
        "keep mouths closed — the video model never talks). `video` and "
        "`audio` = absolute GPU-host paths or run-dir-relative paths OR "
        f"local staging files ({MEDIA_STAGING_DIR}, auto-uploaded); the "
        "audio must carry an audio stream (a TTS wav from "
        "media_text_to_speech). `face_box` optional [x1,y1,x2,y2] pixel "
        "ints (absent = MuseTalk auto-detects the face; malformed -> clean "
        "400 at submit). `save_coord=true` also returns the per-frame face "
        "boxes (a pkl path). Output duration ~= the audio length — keep the "
        "line shorter than the shot (audio longer than the video cycles the "
        "face). ~90 s for an 8 s clip. Returns {path (video), location, "
        "duration_s, width, height, audio_codecs, face_boxes?}."
        + _CLIENT_NOTE + _TIMEOUT_NOTE
    ),
)
async def media_lipsync(
    video: str,
    audio: str,
    face_box: Optional[List[int]] = None,
    save_coord: bool = False,
    client: Optional[str] = None,
    non_blocking: bool = False,
    ctx: Context = None,
) -> dict:
    """Video + wav -> lip-synced clip (GPU host, MuseTalk)."""
    err = _films_input_error(video, "video")
    if err:
        return err
    err = _films_input_error(audio, "audio")
    if err:
        return err
    if face_box is not None:
        try:
            fb = [int(x) for x in face_box]
        except (TypeError, ValueError):
            return {"error": "face_box must be [x1,y1,x2,y2] pixel ints"}
        if len(fb) != 4 or any(x < 0 for x in fb) \
                or fb[2] <= fb[0] or fb[3] <= fb[1]:
            return {"error": "face_box must be [x1,y1,x2,y2] with x2>x1 "
                             "and y2>y1"}
    user = await asyncio.to_thread(_resolve_user, ctx)
    tag = client or MEDIA_CLIENT
    try:
        res = await asyncio.to_thread(
            PIPELINE.lipsync, video, audio, face_box, save_coord,
            client=tag,
            user=user, on_job=_job_logger("media_lipsync", tag),
            non_blocking=non_blocking,
        )
    except Exception as exc:
        return _pipeline_error(exc, {"video": video})
    if non_blocking:
        return _non_blocking_result(res)
    out = dict(res)
    out["path"] = out.pop("video")
    out["location"] = "gpu_host"
    out["note"] = _HOST_PATH_NOTE
    return out


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Run the MCP media server over SSE transport."""
    logging.basicConfig(level=logging.INFO)
    logger.info("Starting mcp_media")
    logger.info("Media pipeline URL: %s", PIPELINE.base)
    logger.info("Pipeline fetch directory: %s", PIPELINE_FETCH_DIR)
    logger.info("Identity: LITELLM_PROXY_URL=%s MEDIA_USER=%s MEDIA_CLIENT=%s",
                LITELLM_PROXY_URL, MEDIA_USER, MEDIA_CLIENT)
    try:
        health = asyncio.run(asyncio.to_thread(PIPELINE.health))
        logger.info("Pipeline health: %s", health)
    except Exception as exc:
        logger.warning("Pipeline not reachable at startup: %s", exc)
    #mcp.run(transport="sse")
    mcp.run(transport="sse")


if __name__ == "__main__":
    main()
