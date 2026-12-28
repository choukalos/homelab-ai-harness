#!/usr/bin/env python3
"""
Thor Skill Runner — Lightweight skill orchestration API.

Runs on port 8091.  Provides job lifecycle API: launch, status, and artifact
retrieval.  Accepts chat requests via /api/chat and dispatches to skills or
MCP servers.
"""

import asyncio
import base64
import concurrent.futures
import importlib.util
import inspect
import json
import logging
import logging.handlers
import os
import re
import signal
import sys
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, List, Optional

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from httpx import AsyncClient, Timeout
from pydantic import BaseModel, ConfigDict, Field

from memory.identity import (
    RequestContext,
    USER_SERVICE,
    USER_UNKNOWN,
    get_current_context,
    resolve_user_id,
    set_current_context,
)
from memory import interface

import sessions  # Phase 2: session transcript ingest (storage + index)
import proposals  # Phase 3: harness change proposals (MySQL index + gauge)
import jobs_metrics  # Phase 4: skill job metrics (dashboard backing)
import learning_metrics  # Phase 4: harness_reflection learning metrics
import execution_metrics  # P2-1: execution traces + first-pass success KPI
import execution_traces  # P2-1: durable execution-trace capture (traces.jsonl)
import image_guard  # image-cap guard (twin of litellm/homelab_guardrails.py)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_DIR = Path(os.environ.get("SKILL_RUNNER_LOG_DIR", "/home/chuck/homelab/logs/skill_runner"))
LOG_DIR.mkdir(parents=True, exist_ok=True)

# Auto-rotate log at 10MB, keep 3 backups (max 30MB on disk)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.handlers.RotatingFileHandler(
            LOG_DIR / "skill_runner.log", maxBytes=10*1024*1024, backupCount=3
        ),
    ],
)
logger = logging.getLogger("skill_runner")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ARTIFACT_ROOT = Path(os.environ.get("ARTIFACT_ROOT", "/home/chuck/data/media"))
APP_PORT = int(os.environ.get("SKILL_RUNNER_PORT", "8091"))
APP_HOST = os.environ.get("SKILL_RUNNER_HOST", "0.0.0.0")
DRY_RUN_MODE = os.environ.get("SKILL_RUNNER_DRY_RUN", "").lower() in ("true", "1", "yes")

# Public base URL for media assets (served via Caddy reverse proxy)
# All assets live under /media/files/ and are served from ARTIFACT_ROOT:
#   /media/files/generated/sunset.png
#   /media/files/demos/some-demo.html
#   /media/files/images/whatever.jpg
#   /media/files/presentations/export.pptx
PUBLIC_MEDIA_BASE = "https://siri.choukalos.com/media/files"
LAN_MEDIA_BASE = os.environ.get("LAN_MEDIA_BASE", f"http://192.168.4.54:8091/media/files")

# Presentation URLs point to Presenton's dashboard.
# The user needs to log in (cookie-based auth) to view their presentations.
# For LAN: direct access. For public: Caddy proxies with auth.
PUBLIC_PRESENTATIONS_BASE = "https://siri.choukalos.com/presentations"
LAN_PRESENTATIONS_BASE = "http://192.168.4.54:5000"


from urllib.parse import quote as url_quote

def _make_media_url(filepath: str, public: bool = True) -> str:
    """Convert a local media file path to an accessible URL.
    All media is under ARTIFACT_ROOT (/home/chuck/data/media).
    Result: /media/files/{url_encoded_relative_path}
    E.g. /home/chuck/data/media/generated/abc.png -> /media/files/generated/abc.png
         /home/chuck/data/media/demos/demo.html -> /media/files/demos/demo.html
    """
    base = PUBLIC_MEDIA_BASE if public else LAN_MEDIA_BASE
    try:
        rel = os.path.relpath(filepath, str(ARTIFACT_ROOT))
    except ValueError:
        rel = filepath  # fallback
    # URL-encode each path segment to handle spaces/special chars
    encoded = "/".join(url_quote(seg) for seg in rel.split("/"))
    return f"{base}/{encoded}"


def _make_demo_url(demo_path: str, public: bool = True) -> str:
    """Convert a demo relative path to an accessible URL.
    Demos are under ARTIFACT_ROOT/demos/.  Result: /media/files/demos/{path}
    """
    return _make_media_url(str(ARTIFACT_ROOT / "demos" / demo_path), public=public)


def _make_presentation_url(pres_id: str, action: str = "view", public: bool = True) -> str:
    """Convert a presentation ID to Presenton URL.

    Points to Presenton's root since the SPA requires cookie-based auth.
    User opens the URL, logs in, and navigates to their presentation from the dashboard.
    """
    base = PUBLIC_PRESENTATIONS_BASE if public else LAN_PRESENTATIONS_BASE
    # Presenton doesn't support direct URL navigation to specific presentations
    # (SPA routing requires the user to be logged in and navigate from the dashboard)
    return base


def _human_size(nbytes: int) -> str:
    """Convert bytes to human-readable size string."""
    for unit in ("B", "KB", "MB", "GB"):
        if abs(nbytes) < 1024.0:
            return f"{nbytes:.1f}{unit}"
        nbytes /= 1024.0
    return f"{nbytes:.1f}TB"


LITELLM_BASE_URL = os.environ.get(
    "LITELLM_BASE_URL", "http://litellm-proxy:4000"
)
LITELLM_API_KEY = os.environ.get("LITELLM_API_KEY", "")
# Per-LLM-call timeout (seconds) for the client passed to skills. Heavy
# synthesis calls (marketing_strategy GTM, content_writer multi-format)
# with a reasoning model (legacy matrix-coder, or the active reasoning
# alias) can exceed the old 120s default,
# so this is raised to 240s and made env-configurable. Keep below each
# skill's max_runtime so the skill's own SIGALRM is the final backstop.
LLM_CALL_TIMEOUT = float(os.environ.get("SKILL_RUNNER_LLM_TIMEOUT", "240"))
# Key threading (auth_todo.md Phase 2): when enabled, the caller's per-user
# LiteLLM key is used instead of the master key, so LiteLLM metrics show
# per-user attribution. Default off (master key = today's behaviour).
AUTH_KEY_THREADING_ENABLED = os.environ.get("AUTH_KEY_THREADING_ENABLED", "").lower() in ("1", "true", "yes")
SKILL_RUNNER_API_KEY = os.environ.get("SKILL_RUNNER_API_KEY", "")
# Phase 8: admin key(s) for the /api/memory/* management endpoints
# (comma-separated). Distinct from the user keys — the admin key is the
# authorization boundary for inspecting/managing ANY user's memories.
MEMORY_ADMIN_API_KEY = os.environ.get("MEMORY_ADMIN_API_KEY", "")
HARNESS_URL = os.environ.get("HARNESS_URL", "http://skill-runner:8091")

# MCP server base URLs — parsed from env vars, stored for skill dispatch
MCP_SERVER_FILESYSTEM_URL = os.environ.get(
    "MCP_SERVER_FILESYSTEM_URL", "http://mcp_filesystem:8000"
)
MCP_SERVER_MEDIA_URL = os.environ.get(
    "MCP_SERVER_MEDIA_URL", "http://mcp_media:8000"
)

# MCP server base URLs (direct connections retired 2026-09-20 — MCP servers
# migrated to the SSE transport; tool calls now route through LiteLLM's
# /mcp-rest/tools/call, which speaks SSE. Kept for reference / future use.)
MCP_SERVER_URLS: dict[str, str] = {
    "mcp_filesystem": MCP_SERVER_FILESYSTEM_URL,
    "mcp_media": MCP_SERVER_MEDIA_URL,
}

# ---------------------------------------------------------------------------
# Presenton (presentation service) — parsed from env vars
# ---------------------------------------------------------------------------
PRESENTON_URL = os.environ.get("PRESENTON_URL", "http://presenton:80")
PRESENTON_USERNAME = os.environ.get("PRESENTON_AUTH_USERNAME", "presenton")
PRESENTON_PASSWORD = os.environ.get("PRESENTON_AUTH_PASSWORD", "")
# Passwordless (auth_todo.md Phase 5.5): when true, skip the Basic auth header.
PRESENTON_PASSWORDLESS = os.environ.get("PRESENTON_PASSWORDLESS", "").lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# Job Model
# ---------------------------------------------------------------------------


class JobStatus(str, Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"
    awaiting_approval = "awaiting_approval"
    cancelled = "cancelled"
    interrupted = "interrupted"


# Terminal job states (a job in one of these will not change again). Used by
# the durable job index to mark in-flight jobs "interrupted" on restart.
_TERMINAL_JOB_STATUSES = {
    JobStatus.completed,
    JobStatus.failed,
    JobStatus.cancelled,
    JobStatus.interrupted,
}


class Job(BaseModel):
    """Complete job record for a skill invocation."""

    job_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    skill: str
    status: JobStatus = JobStatus.pending
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    completed_at: Optional[str] = None
    summary: Optional[str] = None
    artifact_path: Optional[str] = None
    requester: Optional[str] = None
    channel: Optional[str] = None
    # Memory identity (Phase 3): the memory principal for this job. The
    # default is the safe "service" identity (D10) — jobs that do not inherit
    # a user request context never touch personal memory. run_id correlates
    # the job with the request that triggered it.
    user_id: str = USER_SERVICE
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    # Memory retrieval switch for this job (Phase 4): per-request override
    # from ChatRequest.memory; default on (the memory module's own flags +
    # identity still apply — 'service'/'unknown' never get memory).
    memory_enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    tool_bundle: Optional[str] = None
    model_alias: Optional[str] = None
    error: Optional[str] = None
    logs: list[str] = Field(default_factory=list)
    # Resumable checkpoint (proposal: add-inflight-job-checkpoint): where a
    # long-running job (media/tab pipeline) left off, so work can be resumed
    # after a host reboot instead of redone. Written by the job's driver via
    # POST /skills/jobs/{job_id}/checkpoint; shape: {task_id, stage,
    # next_step, data, updated_at}. Survives restarts via the durable index
    # (the whole job record is stored as JSON in skill_jobs.data).
    checkpoint: Optional[dict[str, Any]] = None
    checkpoint_at: Optional[str] = None

    def add_log(self, message: str) -> None:
        self.logs.append(f"[{datetime.now(timezone.utc).isoformat()}] {message}")
        logger.info("Job %s: %s", self.job_id, message)


# ---------------------------------------------------------------------------
# Job store: in-memory fast path + durable MySQL backing store
# ---------------------------------------------------------------------------
# The in-memory dict is the hot path (zero-latency reads inside a request).
# The MySQL table (skill_jobs in the `homelab` DB) is a write-through durable
# index so that `GET /skills/jobs/{id}` survives a runner restart. The index is
# best-effort: if MySQL is unreachable (e.g. dev, no creds) the runner degrades
# gracefully to in-memory-only (the previous behaviour) and never crashes.
#
# Credentials come from the homelab .env: AI_DB_USER / AI_DB_PASS / AI_DB_NAME
# (=homelab) on MYSQL_DB_HOST (thor.local:3306). The `ai` user has ALL
# PRIVILEGES on homelab.* so the table is auto-created if missing.
jobs: dict[str, Job] = {}

_JOBS_DB_AVAILABLE = False
_JOBS_DB_LOCK = threading.Lock()
_JOBS_TABLE = "skill_jobs"


def _jobs_db_conn():
    """Open a short-lived MySQL connection for the durable job index."""
    import pymysql  # lazy: main.py imports on the host without pymysql

    return pymysql.connect(
        host=os.environ.get("MYSQL_DB_HOST", "thor.local"),
        port=int(os.environ.get("MYSQL_DB_PORT", "3306")),
        user=os.environ.get("AI_DB_USER", ""),
        password=os.environ.get("AI_DB_PASS", ""),
        database=os.environ.get("AI_DB_NAME", "homelab"),
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )


def _init_jobs_db() -> None:
    """Initialise the durable job index (idempotent). Non-fatal on failure."""
    global _JOBS_DB_AVAILABLE
    try:
        with _JOBS_DB_LOCK:
            conn = _jobs_db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {_JOBS_TABLE} (
                            job_id     VARCHAR(64) PRIMARY KEY,
                            skill      VARCHAR(128) NOT NULL,
                            status     VARCHAR(32) NOT NULL,
                            created_at VARCHAR(64) NOT NULL,
                            updated_at VARCHAR(64) NOT NULL,
                            data       LONGTEXT NOT NULL
                        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                        """
                    )
                conn.commit()
            finally:
                conn.close()
        _JOBS_DB_AVAILABLE = True
        logger.info(
            "Durable job index ready (MySQL %s.%s)",
            os.environ.get("AI_DB_NAME", "homelab"),
            _JOBS_TABLE,
        )
    except Exception as exc:  # noqa: BLE001 - job index must never break startup
        _JOBS_DB_AVAILABLE = False
        logger.warning(
            "Durable job index unavailable (MySQL %s: %s); falling back to "
            "in-memory-only job store.",
            os.environ.get("AI_DB_NAME", "homelab"),
            exc,
        )


def _persist_job(job: Job) -> None:
    """Write-through a job record to the durable index (no-op if unavailable)."""
    # Job metrics (Phase 4): record terminal transitions exactly once
    # (independent of DB availability; idempotent per job_id).
    if job.status in _TERMINAL_JOB_STATUSES:
        jobs_metrics.record_terminal(job)
        # P2-1: append the terminal job to the durable execution-trace
        # store (best-effort; never fails the persist path).
        execution_traces.record_job_terminal(job)
    if not _JOBS_DB_AVAILABLE:
        return
    try:
        now = datetime.now(timezone.utc).isoformat()
        with _JOBS_DB_LOCK:
            conn = _jobs_db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        INSERT INTO {_JOBS_TABLE}
                            (job_id, skill, status, created_at, updated_at, data)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            skill      = VALUES(skill),
                            status     = VALUES(status),
                            created_at = VALUES(created_at),
                            updated_at = VALUES(updated_at),
                            data       = VALUES(data);
                        """,
                        (
                            job.job_id,
                            job.skill,
                            job.status.value,
                            job.created_at,
                            now,
                            job.model_dump_json(),
                        ),
                    )
                conn.commit()
            finally:
                conn.close()
    except Exception as exc:  # noqa: BLE001 - persistence must never break a job
        logger.warning("Failed to persist job %s: %s — fix: check the MySQL "
                       "DB is reachable (docker logs skill-runner)",
                       job.job_id, exc)


def _hydrate_jobs() -> None:
    """Load durable job records into the in-memory store on startup.

    Jobs that were in-flight (non-terminal) before a restart are marked
    `interrupted` so they are queryable with an accurate final state.
    """
    if not _JOBS_DB_AVAILABLE:
        return
    try:
        with _JOBS_DB_LOCK:
            conn = _jobs_db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT data FROM {_JOBS_TABLE} ORDER BY created_at ASC;"
                    )
                    rows = cur.fetchall()
            finally:
                conn.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to hydrate jobs from MySQL: %s — fix: check "
                       "the MySQL DB is reachable; jobs fall back to "
                       "in-memory", exc)
        return

    loaded = 0
    interrupted = 0
    for (data,) in rows:
        try:
            job = Job.model_validate_json(data)
        except Exception as exc:  # noqa: BLE001 - skip a corrupt row, keep going
            logger.warning("Skipping corrupt job row: %s — fix: inspect the "
                           "jobs table (the error above names the parse "
                           "failure)", exc)
            continue
        if job.status not in _TERMINAL_JOB_STATUSES:
            job.status = JobStatus.interrupted
            if not job.error:
                job.error = "Interrupted by runner restart"
            if not job.completed_at:
                job.completed_at = datetime.now(timezone.utc).isoformat()
            job.add_log("Marked interrupted on startup (was in-flight before restart)")
            _persist_job(job)
            interrupted += 1
        jobs[job.job_id] = job
        loaded += 1
    logger.info(
        "Hydrated %d job(s) from durable index (%d marked interrupted).",
        loaded,
        interrupted,
    )


# Thread pool for background skill execution
_exec_pool: Optional[concurrent.futures.ThreadPoolExecutor] = None


def _get_exec_pool() -> concurrent.futures.ThreadPoolExecutor:
    """Get (or create) the thread pool for background skill execution."""
    global _exec_pool
    if _exec_pool is None:
        _exec_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="skill-exec")
    return _exec_pool


# Per-skill timeouts (seconds) — enforced in background threads
_SKILL_TIMEOUTS = {
    "list_demos": 30,
    "list_images": 30,
    "list_presentations": 30,
    "deep_research": 180,
    "media_generate": 300,
    "siri_chat": 60,
    "siri_ask": 30,
    "demo_browse": 30,
    "demo_workflow": 300,
    "presentation_build": 120,
    "presentation_update": 120,
    "research_brief": 60,
    "morning_brief": 300,  # 5 min: freshness search + article fetch + LLM + publish
    "homelab_report": 60,
    "investment_brief": 300,  # matches skill.yml max_runtime (SQL + news + LLM synthesis)
    "business_analyst": 330,
    "content_writer": 510,
    "marketing_strategy": 330,
    "memory_review": 120,  # matches skill.yml max_runtime (list_memories, no LLM)
    "ai_landscape_local_ai": 600,  # matches skill.yml max_runtime (bounded monthly captures)
    "code_review": 120,
    "repo_maintenance": 120,
}
_DEFAULT_TIMEOUT = 120  # fallback

# Default chat model for /api/chat when the request omits `model`.
# Single-knob resolution (tier2-harness-default-model-consolidation):
# surface override -> HARNESS_DEFAULT_MODEL -> last-resort literal.
# (Was hardcoded to matrix-gemma4-moe, replaced by matrix-coder in the
# 2026-08-30 config update; env-configurable so renames don't break Siri.)
DEFAULT_CHAT_MODEL = (
    os.environ.get("SKILL_RUNNER_DEFAULT_MODEL")
    or os.environ.get("HARNESS_DEFAULT_MODEL")
    or "matrix-main"
)


def dispatch_job(
    skill: str,
    params: dict[str, Any],
    requester: str = "siri",
    channel: str = "siri",
    context: Optional[RequestContext] = None,
    memory_enabled: bool = True,
) -> Job:
    """
    Create a job for the given skill and dispatch it to a background thread.

    Returns the Job object IMMEDIATELY (execution happens in background).
    The caller should store this in `jobs[]` and return the job_id to the client.
    Timeout is enforced: if the skill exceeds its limit, the job is marked failed.

    Memory identity (Phase 3): the job inherits ``context`` when given,
    otherwise the current request context (if any), otherwise the safe
    "service" identity (D10 — jobs never default to a personal user).
    """
    if context is None:
        context = get_current_context()
    job = Job(
        skill=skill,
        params=params,
        requester=requester,
        channel=channel,
        user_id=context.user_id if context is not None else USER_SERVICE,
        run_id=context.run_id if context is not None else uuid.uuid4().hex,
        memory_enabled=memory_enabled,
    )
    job.add_log(f"Dispatching job '{skill}' to background executor")

    timeout = _SKILL_TIMEOUTS.get(skill, _DEFAULT_TIMEOUT)

    def _run_with_timeout():
        """Run the skill in a sub-future with timeout enforcement."""
        pool = _get_exec_pool()
        future = pool.submit(_execute_skill, job)
        try:
            future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            if job.status in (JobStatus.completed, JobStatus.failed):
                return  # already handled
            job.status = JobStatus.failed
            job.completed_at = datetime.now(timezone.utc).isoformat()
            job.error = f"Skill '{skill}' timed out after {timeout}s"
            job.add_log(f"TIMEOUT after {timeout}s")
            logger.warning("Job %s timed out after %ds — fix: check the "
                           "skill's runtime vs the timeout (skill.yml "
                           "max_runtime)", job.job_id, timeout)
        except Exception as exc:
            if job.status in (JobStatus.completed, JobStatus.failed):
                return
            job.status = JobStatus.failed
            job.completed_at = datetime.now(timezone.utc).isoformat()
            job.error = f"Execution error: {exc}"
            job.add_log(f"Error: {exc}")

    # Run the timeout wrapper in the pool (separate worker from _execute_skill)
    _get_exec_pool().submit(_run_with_timeout)
    return job

# ---------------------------------------------------------------------------
# Scheduler
# ----------------------------------------------------------------------------

from scheduler import SimpleScheduler  # noqa: F401 — imported for type awareness

scheduler = SimpleScheduler(
    config_path=os.environ.get(
        "SCHEDULER_CONFIG_PATH",
        os.path.join(os.path.expanduser("~"), ".thor", "schedules.json"),
    ),
    state_path=os.environ.get("SCHEDULER_STATE_PATH"),
    dispatch_fn=None,  # set in lifespan handler (below)
    check_interval=60.0,
)

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class SkillLaunchRequest(BaseModel):
    """POST /skills/{skill_name} body."""

    params: dict[str, Any] = Field(default_factory=dict)
    requester: Optional[str] = None
    channel: Optional[str] = None
    dry_run: bool = False
    tool_bundle: Optional[str] = None
    model_alias: Optional[str] = None


class SkillJobResponse(BaseModel):
    """GET /skills/jobs/{job_id} response."""

    job_id: str
    skill: str
    status: str
    created_at: str
    completed_at: Optional[str] = None
    summary: Optional[str] = None
    artifact_path: Optional[str] = None
    requester: Optional[str] = None
    channel: Optional[str] = None
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    tool_bundle: Optional[str] = None
    model_alias: Optional[str] = None
    error: Optional[str] = None
    checkpoint: Optional[dict[str, Any]] = None
    checkpoint_at: Optional[str] = None


class JobCheckpointRequest(BaseModel):
    """POST /skills/jobs/{job_id}/checkpoint request body.

    All fields optional; at least one is expected. `data` carries any
    skill-specific resume context (file lists, offsets, partial outputs).
    """

    task_id: Optional[str] = None
    stage: Optional[str] = None
    next_step: Optional[str] = None
    data: dict[str, Any] = Field(default_factory=dict)


class JobListResponse(BaseModel):
    """GET /api/jobs response (durable index, newest first)."""

    count: int
    jobs: list[SkillJobResponse]


class SkillInfo(BaseModel):
    """One skill entry for GET /skills (sourced from skill.yml)."""

    name: str
    description: Optional[str] = None
    version: Optional[str] = None
    model_alias: Optional[str] = None
    max_runtime: Optional[int] = None
    channels: list[str] = Field(default_factory=list)
    inputs: list[dict[str, Any]] = Field(default_factory=list)


class SkillListResponse(BaseModel):
    """GET /skills response."""

    skills: list[SkillInfo]
    count: int


# ---------------------------------------------------------------------------
# Schedule Request/Response Models
# ---------------------------------------------------------------------------


class ScheduleCreateRequest(BaseModel):
    """POST /api/schedule body."""

    name: str = Field(..., description="Human-readable schedule name")
    cron: str = Field(..., description="5-field cron expression (minute hour day month weekday)")
    skill: str = Field(..., description="Skill name to dispatch")
    params: dict[str, Any] = Field(default_factory=dict, description="Parameters to pass to the skill")
    enabled: bool = True
    timezone: str = "UTC"


class ScheduleResponse(BaseModel):
    """Response model for a single schedule entry."""

    id: str
    name: str
    cron: str
    skill: str
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    timezone: str = "UTC"
    last_run_at: Optional[str] = None
    next_run_at: Optional[str] = None


class ScheduleListResponse(BaseModel):
    """GET /api/schedule response."""

    schedules: list[ScheduleResponse] = Field(default_factory=list)
    total: int = 0


# ---------------------------------------------------------------------------
# Skill Registry
# ---------------------------------------------------------------------------

# Known skill names (populated from manifest files in sibling directories).
# For now, any skill_name is accepted; production will validate against manifests.
KNOWN_SKILLS = [
    "siri_ask",
    "deep_research",
    "investment_brief",
    "presentation_build",
    "code_review",
    "repo_maintenance",
    "morning_brief",
    "homelab_report",
    "demo_workflow",
    "presentation_update",
    "demo_browse",
    "research_brief",
]


# ---------------------------------------------------------------------------
# LiteLLM HTTP Client
# ---------------------------------------------------------------------------

class LiteLLMClient:
    """
    HTTP client for LiteLLM proxy.

    Supports both LLM generation via /v1/chat/completions and MCP tool
    calls via /mcp-rest/tools/call.  Skills use this client exclusively —
    they never touch MCP servers directly.

    Key threading (auth_todo.md Phase 2): when ``AUTH_KEY_THREADING_ENABLED``
    is set, the client can be constructed with a per-user ``api_key`` (the
    caller's LiteLLM virtual key) and an optional ``user_id``. The
    ``LiteLLM-User-Id`` header is added for attribution. When the flag is off
    (default), the client always uses the master key (today's behaviour).
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        user_id: Optional[str] = None,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = (base_url or LITELLM_BASE_URL).rstrip("/")
        # Keep the caller credential separate from the master-key fallback.
        # MCP media auth must never turn an internal/no-key call into Chuck.
        self.caller_api_key = api_key
        self.api_key = api_key or LITELLM_API_KEY
        self.user_id = user_id
        self._timeout = Timeout(timeout)
        self._client: Optional[AsyncClient] = None

    async def _get_client(self) -> AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = AsyncClient(
                base_url=self.base_url,
                timeout=self._timeout,
                headers=self._auth_headers(),
            )
        return self._client

    def _auth_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.user_id:
            headers["LiteLLM-User-Id"] = self.user_id
        return headers

    def _mcp_headers(self) -> dict[str, str]:
        """Bind the caller key to mcp_media for MCP fan-out.

        LiteLLM deliberately withholds request-wide Authorization during
        multi-server discovery.  The per-server form
        x-mcp-mcp_media-authorization is the supported way to give that one
        upstream its caller credential without replaying it to other servers.
        It is added only to MCP requests, never to chat completions.
        """
        headers = self._auth_headers()
        if self.caller_api_key:
            headers["x-mcp-mcp_media-authorization"] = f"Bearer {self.caller_api_key}"
        else:
            # LiteLLM prefers this media-only credential over the request-wide
            # master Authorization.  An invalid value hides audiobook tools and
            # makes audiobook calls fail closed, while other MCP servers retain
            # their existing master-key behavior.
            headers["x-mcp-mcp_media-authorization"] = (
                "Bearer __skill_runner_caller_key_required__"
            )
        return headers

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # -----------------------------------------------------------------------
    # LLM generation endpoint
    # -----------------------------------------------------------------------

    async def chat_completion(
        self,
        model: str,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Call /v1/chat/completions for LLM text generation.

        Args:
            model: Model alias (e.g. 'matrix-main').
            messages: List of {role, content} dicts.
            **kwargs: Additional OpenAI-compatible params (temperature, max_tokens, tools, ...).

        Returns:
            Parsed JSON response dict from LiteLLM.

        Image-cap guard (twin of litellm/homelab_guardrails.py): if the
        message list carries more than 5 image parts, the oldest are
        replaced in-flight with an mcp_vision pointer — the gateway would
        400 such a request and the images would poison every later turn.
        """
        messages, _n_annotated = image_guard.enforce_image_cap(messages)
        payload: dict[str, Any] = {"model": model, "messages": messages}
        payload.update(kwargs)

        client = await self._get_client()
        response = await client.post("/v1/chat/completions", json=payload)
        response.raise_for_status()
        return response.json()

    # -----------------------------------------------------------------------
    # MCP tool call endpoint
    # -----------------------------------------------------------------------

    async def mcp_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        server_id: Optional[str] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Call an MCP tool via LiteLLM's /mcp-rest/tools/call endpoint.

        2026-09-20: the direct streamable-http path was retired — the MCP
        servers migrated to the SSE transport (GET /sse), so the old
        POST /mcp handshake now 404s. LiteLLM's MCP client speaks SSE, so
        routing through /mcp-rest/tools/call is the supported path (same
        endpoint ``mcp_list_tools`` already uses).

        Request:  {"name": <tool>, "arguments": {...}, "server_id": <server>}
        Response: MCP CallToolResult — {"content": [...], "isError": bool,
                  "structuredContent": {...} | null}

        Args:
            tool_name: Name of the MCP tool to call (e.g. 'search_web').
            arguments: Dict of tool arguments.
            server_id: MCP server name/ID (e.g. 'mcp_search'). Required.
            **kwargs: Additional params (currently unused; retained for compatibility).

        Returns:
            Dict with ``output`` (list of content dicts), ``is_error`` (bool),
            and ``result`` (structured content, when the tool returns any).
        """
        if not server_id:
            return {
                "output": [{"type": "text", "text": "server_id is required for MCP calls"}],
                "is_error": True,
            }
        client = await self._get_client()
        response = await client.post(
            "/mcp-rest/tools/call",
            json={"name": tool_name, "arguments": arguments, "server_id": server_id},
            headers=self._mcp_headers(),
        )
        response.raise_for_status()
        data = response.json()
        is_error = bool(data.get("isError"))
        content = data.get("content") or []
        structured = data.get("structuredContent")
        result: dict[str, Any] = {"output": content, "is_error": is_error}
        if isinstance(structured, dict):
            # Normalize structured content the way the retired _build_result did:
            # expose a "results" key (from result/matches/data/items) so skill
            # parsers that do result.get("results", ...) keep working.
            sc = structured
            for key in ("result", "matches", "data", "items"):
                if key in sc:
                    sc = dict(sc)
                    sc["results"] = sc[key]
                    break
            if "results" not in sc:
                sc = {"results": sc}
            result["result"] = sc
            logger.info(
                "MCP tool call via LiteLLM: server=%s tool=%s is_error=%s (structured, results_count=%d)",
                server_id, tool_name, is_error, len(sc.get("results", [])),
            )
            return result

        # structuredContent is null (e.g. system_info, container_logs,
        # kb_search, crawl_page): the payload is JSON embedded in the text
        # content item. Parse it so skill code gets a usable `result`.
        for item in content:
            if not (isinstance(item, dict) and item.get("type") == "text"):
                continue
            text = (item.get("text") or "").strip()
            if not text or text[0] not in "[{":
                continue
            try:
                parsed = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                break
            if isinstance(parsed, (dict, list)):
                result["result"] = parsed if isinstance(parsed, dict) else {"results": parsed}
            break

        logger.info(
            "MCP tool call via LiteLLM: server=%s tool=%s is_error=%s",
            server_id, tool_name, is_error,
        )
        return result

    # -----------------------------------------------------------------------
    # Convenience: list available tools
    # -----------------------------------------------------------------------

    async def mcp_list_tools(self) -> dict[str, Any]:
        """Call /mcp-rest/tools/list to discover available MCP tools."""
        client = await self._get_client()
        response = await client.get(
            "/mcp-rest/tools/list", headers=self._mcp_headers()
        )
        response.raise_for_status()
        return response.json()


# ---------------------------------------------------------------------------
# Sync Wrapper for LiteLLMClient (used by synchronous skill code)
# ---------------------------------------------------------------------------


class _SyncLiteLLMWrapper:
    """
    Synchronous wrapper around the async ``LiteLLMClient``.

    Each call creates a fresh LiteLLMClient with its own event loop in a
    dedicated thread. This avoids the "Event loop is closed" error when
    multiple calls happen in sequence (e.g. multi-round tool calling).
    """

    # Shared config from the original client
    _base_url: str = ""
    _api_key: str = ""
    _caller_api_key: Optional[str] = None

    # Reusable thread pool for async execution
    _thread_pool: concurrent.futures.ThreadPoolExecutor = None

    def __init__(self, client: LiteLLMClient) -> None:
        self._base_url = client.base_url
        self._api_key = client.api_key
        self._caller_api_key = client.caller_api_key
        self._user_id = client.user_id

    @property
    def base_url(self) -> str:
        return self._base_url

    def _get_thread_pool(self) -> concurrent.futures.ThreadPoolExecutor:
        if self._thread_pool is None:
            self._thread_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        return self._thread_pool

    def _run_in_thread(self, coro_factory) -> Any:
        """
        Run an async coroutine in a dedicated thread with a fresh event loop.

        coro_factory is a callable that takes a LiteLLMClient and returns
        a coroutine (e.g. lambda c: c.chat_completion(model, messages, **kw)).
        """
        def _run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            # Propagate the configured per-LLM-call timeout (LLM_CALL_TIMEOUT,
            # default 240s) — the LiteLLMClient default of 120s truncates
            # long reasoning-model calls (e.g. morning_brief synthesis).
            local_client = LiteLLMClient(
                base_url=self._base_url,
                api_key=self._api_key,
                user_id=self._user_id,
                timeout=LLM_CALL_TIMEOUT,
            )
            # The effective master key is still used for ordinary LLM calls;
            # only the original caller credential is eligible for media MCP.
            local_client.caller_api_key = self._caller_api_key
            try:
                coro = coro_factory(local_client)
                return loop.run_until_complete(coro)
            finally:
                loop.run_until_complete(local_client.close())
                loop.close()
                asyncio.set_event_loop(None)

        return self._get_thread_pool().submit(_run).result()

    def chat_completion(
        self,
        model: str,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Sync wrapper for ``LiteLLMClient.chat_completion``."""
        return self._run_in_thread(
            lambda c, m=model, msg=messages, kw=kwargs: c.chat_completion(m, msg, **kw)
        )

    def mcp_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        server_id: Optional[str] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Sync wrapper for ``LiteLLMClient.mcp_call``."""
        return self._run_in_thread(
            lambda c, t=tool_name, a=arguments, s=server_id, kw=kwargs:
            c.mcp_call(t, a, server_id=s, **kw)
        )


# ---------------------------------------------------------------------------
# Skill Execution
# ---------------------------------------------------------------------------

def _find_skill_module(skill_name: str) -> Optional[Path]:
    """Locate a skill's __init__.py or run.py in the skills/ directory."""
    # In container: skills mounted at /app/skills/ (baked main.py at /app)
    # In dev on laptop: skills are parent of runner dir. _skills_base_dirs()
    # guards against the container case where parent.parent is "/".
    for base in _skills_base_dirs():
        skill_dir = base / skill_name
        for entry in ("run.py", "skill.py", "__init__.py"):
            p = skill_dir / entry
            try:
                if p.is_file():
                    return p
            except OSError:
                continue
    return None


def _execute_skill(job: Job) -> None:
    """
    Execute a skill job.

    In skeleton form this logs the job details and marks it completed.
    Phase 9 will add real skill execution logic here.
    """
    job.status = JobStatus.running
    job.add_log(f"Executing skill '{job.skill}'")
    # Job metrics (Phase 4): count a re-run when a previous job with the
    # same skill + intent already exists (user-driven retry / scheduled
    # re-run pattern). The current job is not in the store yet at this
    # point on most dispatch paths; record_start only counts strictly
    # earlier jobs either way.
    jobs_metrics.record_start(job, jobs)
    # Memory identity (Phase 3): log the principal + request correlation.
    # user_id only — raw API key values are never logged.
    job.add_log(f"Identity: user_id={job.user_id} run_id={job.run_id}")
    # Persist immediately (status=running) so an in-flight job survives a runner
    # restart: hydrate() will mark it `interrupted` instead of losing it.
    _persist_job(job)

    if job.dry_run:
        job.add_log("DRY RUN — skipping actual execution")
        job.add_log(f"Params: {job.params}")
        job.add_log(f"Tool bundle: {job.tool_bundle or 'none'}")
        job.add_log(f"Model alias: {job.model_alias or 'none'}")
        job.status = JobStatus.completed
        job.completed_at = datetime.now(timezone.utc).isoformat()
        job.summary = "Dry run completed — no action taken."
        logger.info("DRY RUN job %s completed.", job.job_id)
        return

    # Check approval gate
    if job.status == JobStatus.awaiting_approval:
        job.add_log("Approval gate — job paused awaiting manual approval")
        return

    # Find and execute the skill module
    skill_path = _find_skill_module(job.skill)
    if skill_path is None:
        job.status = JobStatus.failed
        job.completed_at = datetime.now(timezone.utc).isoformat()
        job.error = f"Skill '{job.skill}' module not found"
        job.add_log(job.error)
        logger.error("Skill not found: %s — fix: check the skill name "
                     "against /skills (the catalog lists valid names)",
                     job.skill)
        return

    job.add_log(f"Skill module found at: {skill_path}")

    # Build LiteLLM client and sync wrapper for the job.
    # Key threading (auth_todo.md Phase 2.2): when AUTH_KEY_THREADING_ENABLED,
    # use the caller's per-user LiteLLM key (from the request context) so
    # LiteLLM metrics show per-user attribution. Otherwise use the master key.
    _ctx = get_current_context()
    _caller_key: Optional[str] = None
    _caller_user: Optional[str] = None
    if AUTH_KEY_THREADING_ENABLED and _ctx is not None:
        # The caller's key is the X-API-Key that was used to call the runner.
        # It's stored in the request context (set by the /api/chat handler).
        _caller_key = getattr(_ctx, "api_key", None)
        _caller_user = _ctx.user_id
    litellm_client = LiteLLMClient(
        api_key=_caller_key,
        user_id=_caller_user,
        timeout=LLM_CALL_TIMEOUT,
    )
    sync_client = _SyncLiteLLMWrapper(litellm_client)
    job.add_log(
        f"LiteLLM client initialised: base_url={litellm_client.base_url} "
        f"llm_timeout={LLM_CALL_TIMEOUT:.0f}s"
    )

    try:
        # Dynamically import the skill module using importlib.util
        spec = importlib.util.spec_from_file_location(
            f"skill_{job.skill}", skill_path
        )
        if spec is None or spec.loader is None:
            raise ImportError(
                f"Could not load module spec for {skill_path}"
            )
        skill_module = importlib.util.module_from_spec(spec)

        # Add the skill's directory and parent to sys.path so relative imports work
        skill_dir = str(skill_path.parent)
        skills_root = str(skill_path.parent.parent)
        for path_dir in [skill_dir, skills_root]:
            if path_dir not in sys.path:
                sys.path.insert(0, path_dir)

        spec.loader.exec_module(skill_module)
        job.add_log("Skill module imported successfully")

        # Find the run() function
        if not hasattr(skill_module, "run"):
            raise ImportError(
                f"Skill module '{job.skill}' has no 'run()' function"
            )

        # Determine if the run() function accepts a client parameter
        sig = inspect.signature(skill_module.run)
        param_names = list(sig.parameters.keys())
        run_kwargs: dict[str, Any] = {"params": job.params, "job": job}
        # Pass client if the signature accepts it (litellm_client or client)
        for client_param_name in ("litellm_client", "client"):
            if client_param_name in param_names:
                run_kwargs[client_param_name] = sync_client
                job.add_log(f"Passing sync client as '{client_param_name}'")
                break

        # Execute the skill
        job.add_log("Invoking skill.run()...")
        result = skill_module.run(**run_kwargs)

        # Validate result is a dict
        if not isinstance(result, dict):
            raise ValueError(
                f"Skill '{job.skill}' run() returned {type(result).__name__}, expected dict"
            )

        job.add_log(f"Skill.run() returned: {list(result.keys())}")

        # Map skill result dict to job fields
        if "error" in result:
            job.error = result["error"]
            job.add_log(f"Skill reported error: {job.error}")

        if "summary" in result:
            job.summary = result["summary"]
            job.add_log(f"Skill summary: {job.summary[:200]}")
        elif "answer" in result:
            job.summary = result["answer"]
            job.add_log(f"Skill answer (used as summary): {job.summary[:200]}")

        if "artifact_path" in result and result["artifact_path"]:
            job.artifact_path = result["artifact_path"]
            job.add_log(f"Artifact path from skill: {job.artifact_path}")

        # Merge extra result keys (report, brief, sources, etc.) into job params for retrieval
        extra_keys = {"report", "brief", "sources", "answer"}
        for key in extra_keys:
            if key in result and key != "summary":
                job.params[f"_result_{key}"] = result[key]
                job.add_log(f"Merged result key '{key}' into job params")

        # Determine final status
        if job.error:
            job.status = JobStatus.failed
        else:
            job.status = JobStatus.completed

    except ImportError as exc:
        job.status = JobStatus.failed
        job.error = f"Failed to import skill module: {exc}"
        job.add_log(f"ImportError: {exc}")
        logger.error("Skill import error: %s — fix: check the skill module "
                     "imports cleanly (run it with python3 directly)", exc)

    except Exception as exc:
        job.status = JobStatus.failed
        job.error = str(exc)
        job.add_log(f"Execution error: {exc}")
        logger.error("Skill execution error: %s — fix: read the traceback "
                     "above, fix the skill, re-run the job", exc)

    # Finalize completion timestamp
    if job.status in (JobStatus.completed, JobStatus.failed):
        job.completed_at = datetime.now(timezone.utc).isoformat()
        if job.status == JobStatus.completed:
            logger.info("Job %s completed successfully.", job.job_id)
        else:
            logger.info("Job %s failed: %s", job.job_id, job.error)

    # Compute artifact path if not already set by the skill
    if (
        job.status == JobStatus.completed
        and not job.artifact_path
        and job.skill in KNOWN_SKILLS
    ):
        artifact_subdir = _artifact_subdir_for_skill(job.skill)
        if artifact_subdir:
            slug = job.params.get("query", job.params.get("topic", "output"))
            slug = _slugify(slug)
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
            ext = "md" if job.skill != "presentation_build" else "json"
            art_name = f"{job.skill}_{ts}_{slug}.{ext}"
            job.artifact_path = str(ARTIFACT_ROOT / artifact_subdir / art_name)
            job.add_log(f"Artifact path: {job.artifact_path}")

    # Durable job index: write-through the final state (completed/failed/etc.).
    _persist_job(job)


def _artifact_subdir_for_skill(skill: str) -> Optional[str]:
    mapping = {
        "deep_research": "research_reports",
        "investment_brief": "investment_briefs",
        "presentation_build": "presentations",
        "code_review": "code_reviews",
        "repo_maintenance": "code_reviews",
        "morning_brief": "homelab_reports",
        "homelab_report": "homelab_reports",
        "siri_ask": "siri_outputs",
        "demo_workflow": "presentations",
    }
    return mapping.get(skill)


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() or c == "-" else "-" for c in value[:50]).strip("-")


# ---------------------------------------------------------------------------
# FastAPI Application — with lifespan for scheduler lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manage the scheduler background thread lifecycle.

    On startup: load config and start the scheduler thread.
    On shutdown: gracefully stop the scheduler thread.
    """
    # --- Startup ---
    # Durable job index: initialise the SQLite backing store and hydrate the
    # in-memory store so GET /skills/jobs/{id} survives a runner restart.
    # Non-fatal: if the DB is unavailable the runner degrades to in-memory-only.
    _init_jobs_db()
    _hydrate_jobs()

    # Job metrics (Phase 4): seed from the hydrated job history (full
    # terminal history). In-process terminal transitions are recorded
    # exactly once in _persist_job, so no job is double-counted.
    jobs_metrics.seed_from_jobs(jobs)

    # Session ingest index (Phase 2): CREATE TABLE IF NOT EXISTS
    # session_ingests. Non-fatal: ingest degrades to file-only storage if
    # MySQL is unreachable.
    sessions.init_db()

    # Proposals index (Phase 3): CREATE TABLE IF NOT EXISTS proposals +
    # seed the proposals_total{status} gauge. Non-fatal: the reflection
    # skill degrades to file-only mode if MySQL is unreachable.
    proposals.init_db()

    scheduler.dispatch_fn = _schedule_dispatch_fn
    num_loaded = scheduler.load_config()
    logger.info(
        "Scheduler loaded %d schedule(s), starting background thread.",
        num_loaded,
    )
    scheduler.start()

    # Memory warmup (Phase 5): initialize the mem0 client in a background
    # thread so the one-time init cost (lazy import, Qdrant connect) is NOT
    # paid inside the first chat turn's writeback budget. Non-fatal: memory
    # degrades gracefully if this fails; the assistant never blocks on it.
    try:
        _mem_cfg = interface._get_config()
        if _mem_cfg.enabled:
            threading.Thread(
                target=interface.warmup,
                name="memory-warmup",
                daemon=True,
            ).start()
            logger.info("Memory warmup thread started (background).")
    except Exception as e:  # noqa: BLE001 - memory must never break startup
        logger.warning("Memory warmup not started (non-fatal): %s — fix: "
                       "non-fatal; check the memory DB is reachable", e)

    logger.info("Thor Skill Runner startup complete.")

    yield

    # --- Shutdown ---
    logger.info("Thor Skill Runner shutting down — stopping scheduler.")
    scheduler.stop()
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Thor Skill Runner",
    description="Skill orchestration API — runs on dev port 8091.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "port": APP_PORT, "jobs_total": len(jobs)}


# ---------------------------------------------------------------------------
# Memory admin endpoints (Phase 8) — admin-key protected
# ---------------------------------------------------------------------------
# These manage long-term memory. They are authorized by MEMORY_ADMIN_API_KEY
# (distinct from the user keys) and may inspect/manage ANY user (incl.
# service/household). All ops are non-fatal; the memory package degrades
# gracefully on error/timeout.

class MemoryUpdateRequest(BaseModel):
    text: str


def _require_admin(x_api_key: Optional[str]) -> None:
    """Admin-key guard for /api/memory/* (Phase 8).

    Raises 503 when the admin key is unset (admin not configured) and 403 on
    a bad/missing key. Never logs the key itself.
    """
    if not MEMORY_ADMIN_API_KEY:
        raise HTTPException(status_code=503, detail="Memory admin not configured")
    allowed = [k.strip() for k in MEMORY_ADMIN_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid admin key")


@app.get("/api/memory/health")
def memory_health(x_api_key: Optional[str] = Header(None)) -> dict:
    """Memory service health + counters (admin)."""
    _require_admin(x_api_key)
    from memory import admin
    return admin.health()


@app.get("/api/memory/users/{user_id}")
def memory_list_user(
    user_id: str,
    q: Optional[str] = None,
    scope: str = "all",
    limit: int = 50,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """List or search a user's memories (admin).

    ``q`` triggers a semantic search; omit it to list. ``scope`` selects
    private/household/all. ``limit`` caps the results.
    """
    _require_admin(x_api_key)
    from memory import admin
    hits = admin.list_user(user_id, limit=limit, query=q, scope=scope)
    return {"user_id": user_id, "count": len(hits), "memories": hits}


@app.patch("/api/memory/{memory_id}")
def memory_update(
    memory_id: str,
    body: MemoryUpdateRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Update a memory's text (admin)."""
    _require_admin(x_api_key)
    from memory import admin
    ok = admin.update(memory_id, body.text)
    if not ok:
        raise HTTPException(status_code=502, detail="Update failed (timeout/error)")
    return {"memory_id": memory_id, "updated": True}


@app.delete("/api/memory/{memory_id}")
def memory_delete(
    memory_id: str,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Delete a single memory (admin)."""
    _require_admin(x_api_key)
    from memory import admin
    ok = admin.delete(memory_id)
    if not ok:
        raise HTTPException(status_code=502, detail="Delete failed (timeout/error)")
    return {"memory_id": memory_id, "deleted": True}


@app.delete("/api/memory/users/{user_id}")
def memory_delete_user(
    user_id: str,
    export: bool = False,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Delete ALL of a user's private data (admin).

    Clean unwind (M6 guest gate): mem0 memories + records-layer rows
    (tombstoned, incl. episodic summaries) + profile files — each
    best-effort and independent; per-store counts in the response.

    With ``?export=true`` the memories are returned (exported) before
    deletion.
    """
    _require_admin(x_api_key)
    from memory import admin
    exported = None
    if export:
        exported = admin.list_user(user_id, limit=1000, scope="private")
    unwind = admin.unwind_user(user_id)
    return {
        "user_id": user_id,
        "deleted": unwind["mem0"],
        "records_tombstoned": unwind["records_tombstoned"],
        "profile_files_removed": unwind["profile_files"],
        "exported": exported if export else None,
    }


# ── Scoped memory retrieval (Phase 11) ─────────────────────────────────
# User-key auth: the caller retrieves ONLY their own memories (+ household).
# Deliberately NOT admin-key auth — the admin key has no user scope and must
# not be usable for retrieval. Unmapped keys get 403 (no anonymous search).

class MemorySearchRequest(BaseModel):
    query: str
    top_k: Optional[int] = None  # clamped to 1..20


class MemoryListRequest(BaseModel):
    limit: int = 20  # clamped to 1..100


class MemoryRememberRequest(BaseModel):
    text: str
    importance: Optional[str] = None  # "normal" | "high" (default normal)
    household: Optional[bool] = None  # write to the shared family scope
    source: Optional[str] = None  # provenance label (default "pi_chat")


# Fact-extraction prompt for the remember path. The default mem0 prompt is
# tuned for conversational turns and under-extracts from direct statements
# (observed live 2026-10-21: a 3-sentence medical update extracted 0 facts
# with the default prompt, 3 with this one). "Under" is the failure mode we
# care about for explicit remember calls — the caller already decided this
# is worth keeping.
REMEMBER_EXTRACT_PROMPT = (
    "The user message contains personal information the user wants kept in "
    "long-term memory. Extract the durable facts it states: health/medical "
    "details, people and relationships, projects, preferences, family "
    "matters, and key dates. Keep each fact specific and self-contained "
    "(names, dates, places). Do not drop facts because they seem minor — "
    "the user explicitly asked to remember this. Do not invent details "
    "that are not in the message."
)


@app.post("/api/memory/search")
def memory_search_scoped(
    body: MemorySearchRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Semantic search over the CALLER's own memories (Phase 11).

    Auth: caller's own ``X-API-Key`` → ``resolve_user_id()``. Returns the
    caller's private + household hits (same path as chat retrieval). This is
    the endpoint external MCP surfaces (mcp_memory → pi, Open WebUI, …) use
    to answer "what do you know about me" without exposing other users.
    """
    if not SKILL_RUNNER_API_KEY:
        raise HTTPException(status_code=503, detail="API keys not configured")
    allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid API key")
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=403, detail="Key not mapped to a user")
    k = None
    if body.top_k is not None:
        try:
            k = max(1, min(int(body.top_k), 20))
        except (TypeError, ValueError):
            k = None
    hits = interface.search_memory(user_id, body.query, top_k=k)
    # Status side-channel: degraded=true means the retrieval backend
    # partially failed (e.g. cold-start timeout on the first search after
    # a process start) and the empty/partial result is TRANSIENT — clients
    # should retry once when retry=true. A clean response has
    # degraded=false and the fields are always present (non-breaking
    # additions to the response shape).
    st = interface.LAST_SEARCH
    return {
        "user_id": user_id,
        "count": len(hits),
        "memories": hits,
        "degraded": st["degraded"],
        "degraded_reason": st["reason"],
        "retry": st["retry"],
    }


@app.post("/api/memory/list")
def memory_list_scoped(
    body: MemoryListRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """List the CALLER's stored memories (Phase 11). Same auth model as
    ``/api/memory/search`` — per-user, never cross-user."""
    if not SKILL_RUNNER_API_KEY:
        raise HTTPException(status_code=503, detail="API keys not configured")
    allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid API key")
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=403, detail="Key not mapped to a user")
    limit = max(1, min(int(body.limit or 20), 100))
    hits = interface.list_memories(user_id, limit=limit)
    return {"user_id": user_id, "count": len(hits), "memories": hits}


@app.post("/api/memory/remember")
def memory_remember_scoped(
    body: MemoryRememberRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Store a durable fact for the CALLER (Phase 12 write path).

    Same per-user auth model as ``/api/memory/search`` — the caller's own
    ``X-API-Key`` → ``resolve_user_id()``; writes land under THAT user's
    private scope (or the shared household scope when ``household=true``,
    which is merged into every user's reads). This is the write half of
    cross-machine memory: pi (Mac) and any other MCP surface can now store
    what the user says, scoped to the caller's identity. The policy
    pre-filter (secret detection, etc.) still applies inside
    ``learn_from_turn``.
    """
    if not SKILL_RUNNER_API_KEY:
        raise HTTPException(status_code=503, detail="API keys not configured")
    allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid API key")
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=403, detail="Key not mapped to a user")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="text is required")
    if len(text) > 4000:
        raise HTTPException(status_code=400, detail="text too long (max 4000 chars)")
    importance = body.importance if body.importance in ("normal", "high") else "normal"
    source = (body.source or "pi_chat")[:32] or "pi_chat"
    household = bool(body.household)
    ids = interface.learn_from_turn(
        user_id,
        [{"role": "user", "content": text}],
        source=source,
        importance=importance,
        household=household,
        prompt=REMEMBER_EXTRACT_PROMPT,
    )
    return {
        "user_id": user_id,
        "scope": "household" if household else "private",
        "stored": len(ids),
        "memory_ids": ids,
    }


class MemoryCaptureRequest(BaseModel):
    messages: list[dict]
    source: Optional[str] = None   # provenance label (default "litellm_capture")
    model: Optional[str] = None    # chat model that produced the turn (log only)


# Fact-extraction prompt for the CAPTURE path (Phase M6). Contrast with
# REMEMBER_EXTRACT_PROMPT (explicit "the user asked to remember this" →
# extract aggressively): captured turns are IMPLICIT — the conservative
# rule is silence-unless-durable. The assistant reply is context only;
# facts must come from the user's own statements.
CAPTURE_EXTRACT_PROMPT = (
    "The following is one captured chat turn (a user message and the "
    "assistant's reply) from an ongoing conversation with this user. "
    "Extract ONLY durable facts the USER states about themselves: "
    "preferences, people and relationships, projects, family matters, key "
    "dates, places they live or work, health details they share "
    "voluntarily. Rules: the user's own statements are authoritative — use "
    "the assistant reply for context only, never extract the assistant's "
    "claims or suggestions as facts about the user. Skip questions, "
    "hypotheticals, jokes, tentative musings, small talk, and anything the "
    "user is unsure about. Keep each fact specific and self-contained "
    "(names, dates, places). If the turn contains no durable fact about "
    "the user, extract nothing. Do not invent details."
)


@app.post("/api/memory/capture")
def memory_capture_scoped(
    body: MemoryCaptureRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Store durable facts from a CAPTURED chat turn (Phase M6 write path).

    The litellm capture callback (``homelab_memory_capture.py``) forwards
    (user, assistant) turns for enrolled identities on allowlisted chat
    models — the "memory with zero client software" path. Same per-user
    auth as ``/api/memory/remember`` (caller's own ``X-API-Key`` →
    ``resolve_user_id()``); writes land under the caller's private scope.

    Consent: the standing-consent choke point (``consent.check`` personal)
    gates the write; medical content fails CLOSED (never captured).
    Extraction is conservative (``CAPTURE_EXTRACT_PROMPT``) — extracting
    nothing is a normal, successful outcome (``stored: 0``).
    """
    from memory import consent as _consent

    if not SKILL_RUNNER_API_KEY:
        raise HTTPException(status_code=503, detail="API keys not configured")
    allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid API key")
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=403, detail="Key not mapped to a user")

    # --- turn validation: keep well-formed user/assistant text only ------
    msgs: list[dict] = []
    for m in body.messages or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "").strip().lower()
        content = m.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            msgs.append({"role": role, "content": content.strip()})
    if not any(m["role"] == "user" for m in msgs):
        raise HTTPException(status_code=400, detail="at least one user message is required")
    total_chars = sum(len(m["content"]) for m in msgs)
    if total_chars > 8000:
        raise HTTPException(status_code=400, detail="turn too long (max 8000 chars total)")

    user_text = "\n".join(m["content"] for m in msgs if m["role"] == "user")
    all_text = "\n".join(m["content"] for m in msgs)

    # --- consent choke point (personal scope; standing rule) --------------
    decision = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not decision.allowed:
        logger.info("memory-capture: consent denied user=%s reason=%s",
                    user_id, decision.reason)
        return {"user_id": user_id, "scope": "private", "stored": 0,
                "memory_ids": [], "skipped": "consent", "reason": decision.reason}

    # --- medical fail-closed (never captured, text scan) -------------------
    if _consent.is_medical_text(user_text) or _consent.is_medical_text(all_text):
        logger.info("memory-capture: medical content skipped (fail-closed) user=%s",
                    user_id)
        return {"user_id": user_id, "scope": "private", "stored": 0,
                "memory_ids": [], "skipped": "medical",
                "reason": "medical content is never captured"}

    # --- extract + store (conservative prompt; silence is normal) ----------
    source = (body.source or "litellm_capture")[:32] or "litellm_capture"
    ids = interface.learn_from_turn(
        user_id,
        msgs,
        source=source,
        importance="normal",
        prompt=CAPTURE_EXTRACT_PROMPT,
    )
    logger.info("memory-capture: turn processed user=%s stored=%d source=%s model=%s",
                user_id, len(ids), source, (body.model or "")[:64])
    return {"user_id": user_id, "scope": "private", "stored": len(ids),
            "memory_ids": ids, "skipped": None}


# ---------------------------------------------------------------------------
# G9 user-scoped memory tools (memory_todo.md Phase M6): memory_correct,
# memory_get_project, memory_explain. Same per-user auth model as
# /api/memory/search — the caller's X-API-Key resolves to a user_id and
# every operation is scoped TO THAT user (the model may never supply a
# user_id). Logic lives in memory/tools.py (fail-closed ownership
# checks, real evidence-ref resolution); these routes are the HTTP skin.
# ---------------------------------------------------------------------------

_TOOL_STATUS_TO_HTTP = {
    "bad_request": 400,
    "not_found": 404,
    "forbidden": 403,
    "backend_error": 502,
}


class MemoryCorrectRequest(BaseModel):
    memory_id: str
    text: str


class MemoryExplainRequest(BaseModel):
    memory_id: str


class MemoryProjectRequest(BaseModel):
    limit: int = 20  # clamped to 1..100


@app.post("/api/memory/correct")
def memory_correct_scoped(
    body: MemoryCorrectRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Fix the CALLER's own wrong memory in one call (Phase M6 / G9).

    The user-key counterpart of the admin ``PATCH /api/memory/{id}``
    route: ownership is verified fail-closed (records layer, then the
    mem0 payload) before the in-place text refresh; the replacement text
    goes through the same secret filter as every write path. Household/
    shared-space memories stay admin-managed — this surface never
    corrects another principal's memory.
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import tools
    out = tools.correct_memory(user_id, body.memory_id, body.text)
    status = _TOOL_STATUS_TO_HTTP.get(str(out.get("status")))
    if status:
        raise HTTPException(status_code=status, detail=out.get("reason") or "correct failed")
    return out


@app.post("/api/memory/project")
def memory_project_get(
    body: Optional[MemoryProjectRequest] = None,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """The CALLER's weekly project summary + type=project records
    (Phase M6 / G9 read side of the G6 project layer).

    Consent posture matches the profile endpoint and the M5 project
    injection layer: personal-enrolled family keys only —
    unenrolled/guest/service callers get an explicit ``available=false``
    + consent block, never another user's summary. The dreamer writes
    the summary weekly (kanban + sessions + git evidence); this route
    only reads it.
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import consent as _consent, tools
    decision = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not decision.allowed:
        reason = decision.reason
    elif user_id.startswith("guest-") or not _consent.personal_enrolled(user_id):
        # Same posture as the M5 project injection layer: guests and
        # non-enrolled principals never get a project summary.
        reason = ("project summaries are personal-enrolled family keys "
                  "only (guests/service excluded)")
    else:
        reason = ""
    if reason:
        return {
            "user_id": user_id,
            "available": False,
            "consent": decision.as_dict(),
            "reason": reason,
            "summary": None,
            "records": [],
        }
    limit = 20
    if body is not None:
        try:
            limit = max(1, min(int(body.limit or 20), 100))
        except (TypeError, ValueError):
            limit = 20
    return tools.get_project(user_id, limit=limit)


@app.post("/api/memory/explain")
def memory_explain_scoped(
    body: MemoryExplainRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Answer "why do you think this?" — the evidence behind ONE memory
    (Phase M6 / G9).

    Returns the record-layer row (type/scope/origin/confidence/status/
    timeline) + the mem0 text when readable, and EVERY stored evidence
    ref resolved against the real stores (mem0 memories, session index,
    kanban board, git repo) — real refs, no placeholders. Refs owned by
    other principals resolve to "exists, text withheld" (the ref lives
    in the caller's own record; the foreign text never leaks).
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import tools
    out = tools.explain_memory(user_id, body.memory_id)
    status = _TOOL_STATUS_TO_HTTP.get(str(out.get("status")))
    if status:
        raise HTTPException(status_code=status, detail=out.get("reason") or "explain failed")
    return out


# ---------------------------------------------------------------------------
# Profile endpoints (memory_todo.md Phase M3 — pulled forward from M4
# per Q13): the caller's own auto-learned profile. Same per-user auth
# model as /api/memory/search — the caller's X-API-Key resolves to a
# user_id and reads/writes are scoped TO THAT user, never cross-user.
# The profile store lives OUTSIDE the repo (MEMORY_PROFILE_DIR, 0700,
# 0600 files) with an append-only change log; every mutation is
# revertible (see /api/memory/profile/revert).
# ---------------------------------------------------------------------------


class MemoryProfileRevertRequest(BaseModel):
    field: str


def _resolve_caller_user(x_api_key: Optional[str]) -> str:
    """Shared user-key guard for the scoped /api/memory/* routes.

    503 when the key allow-list is unconfigured; 403 on a bad key or a
    key not mapped to a real user (service/unknown never qualify).
    """
    if not SKILL_RUNNER_API_KEY:
        raise HTTPException(status_code=503, detail="API keys not configured")
    allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
    if x_api_key not in allowed:
        raise HTTPException(status_code=403, detail="Invalid API key")
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=403, detail="Key not mapped to a user")
    return user_id


@app.post("/api/memory/profile")
def memory_profile_get(
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """The CALLER's profile (memory_todo.md Phase M3 / Q13).

    Returns the auto-learned bullet set grouped by the M3 section
    vocabulary, the most recent change-log entries, and the rendered
    markdown view. Personal scope only — a profile read is itself a
    personal derivation, so it routes through the standing-consent
    choke point (memory.consent): unenrolled/unknown principals get an
    explicit ``consent`` block, never another user's bullets.
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import consent as _consent, profile as _profile
    decision = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not decision.allowed:
        return {
            "user_id": user_id,
            "available": False,
            "consent": decision.as_dict(),
            "bullets": {},
            "sections": {},
            "history": [],
            "history_total": 0,
            "markdown": None,
        }
    doc = _profile.load_profile(user_id)
    bullets = doc.get("bullets") or {}
    sections: dict = {}
    for key, b in bullets.items():
        sections.setdefault(str(b.get("section") or "general"), {})[key] = b
    history = list(doc.get("history") or [])
    # P1-1 two-layer view: layer 1 = synthesized core sections,
    # layer 2 = itemized bullets; steering rules listed separately.
    steering = {k: b for k, b in bullets.items()
                if isinstance(b, dict) and str(b.get("kind") or "") == "steer"}
    return {
        "user_id": user_id,
        "available": True,
        "consent": decision.as_dict(),
        "updated_at": doc.get("updated_at"),
        "version": doc.get("version"),
        "bullet_count": len(bullets),
        "bullets": bullets,
        "sections": sections,
        "core": doc.get("core") or {},
        "core_rendered": _profile.render_core(doc),
        "steering": steering,
        "history": history[-20:],
        "history_total": len(history),
        "markdown": _profile.render_markdown(doc),
    }


@app.post("/api/memory/profile/revert")
def memory_profile_revert(
    body: MemoryProfileRevertRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """One-command revert of ONE auto-learned bullet (Q13 mitigation).

    Restores the bullet's prior value from the append-only change log
    (a created bullet is removed — "no bullet" was the prior state).
    The revert itself is logged (op=revert). Consent-gated exactly
    like the auto-learn pass. ``field`` names one bullet key; use
    ``/api/memory/profile`` to list them.
    """
    user_id = _resolve_caller_user(x_api_key)
    field = (body.field or "").strip()
    if not field:
        raise HTTPException(status_code=400, detail="field is required")
    from memory import profile as _profile
    result = _profile.revert_field(user_id, field)
    status = 200 if result.get("reverted") else 404
    return JSONResponse(status_code=status, content={
        "user_id": user_id,
        "field": field,
        **result,
    })


class MemoryProfileBulletRequest(BaseModel):
    """Body for POST /api/memory/profile/bullet (P1-1 human add path)."""

    field: str
    text: str
    kind: str = "preference"  # preference | pitfall | steer (Tier C)
    scope: str = "personal"   # personal | household (medical rejected)
    domain: str = "general"   # scope-discipline domain tag
    triggers: Optional[List[str]] = None
    evidence: Optional[List[str]] = None


class MemoryProfileCoreApproveRequest(BaseModel):
    """Body for POST /api/memory/profile/core/approve (P1-1 sign-off)."""

    section: str


@app.post("/api/memory/profile/bullet")
def memory_profile_bullet_add(
    body: MemoryProfileBulletRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Add/update ONE profile bullet — the human path (P1-1 promotion).

    Where Chuck's approval of a harness_reflection candidate bullet
    lands ("Chuck adds them. Same lifecycle as proposals."). Steering
    rules (kind="steer") can ONLY enter the profile through this path —
    the auto-learn pass never produces them (P1-4 Tier C). Consent-
    gated exactly like the auto-learn pass; every mutation is logged
    and revertible via /api/memory/profile/revert.
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import profile as _profile
    result = _profile.add_bullet(
        user_id,
        field=body.field,
        text=body.text,
        kind=body.kind,
        scope=body.scope,
        domain=body.domain,
        triggers=body.triggers,
        evidence=body.evidence,
    )
    if result.get("errors") or result.get("reason"):
        status = 400 if result.get("errors") else 403
        return JSONResponse(status_code=status, content={
            "user_id": user_id, "field": (body.field or "").strip(),
            **result,
        })
    return {"user_id": user_id, **result}


@app.post("/api/memory/profile/core/approve")
def memory_profile_core_approve(
    body: MemoryProfileCoreApproveRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Approve ONE core profile section (P1-1 — machine drafts, Chuck
    approves). An approved section is frozen against automatic machine
    re-drafting until a human changes it. Consent-gated like every
    profile write; the approval is logged (op=core_approve).
    """
    user_id = _resolve_caller_user(x_api_key)
    section = (body.section or "").strip().lower()
    if not section:
        raise HTTPException(status_code=400, detail="section is required")
    from memory import profile as _profile
    result = _profile.approve_core_section(user_id, section)
    if not result.get("approved"):
        reason = str(result.get("reason") or "")
        if reason.startswith("consent denied"):
            # Consent gate — same posture as the bullet add endpoint
            # (403, never a silent 400 for an authorization failure).
            status = 403
        elif reason.startswith("no core"):
            status = 404
        else:
            status = 400
        return JSONResponse(status_code=status, content={
            "user_id": user_id, "section": section, **result,
        })
    return {"user_id": user_id, **result}


class MemoryContextRequest(BaseModel):
    query: str = ""
    budget_tokens: Optional[int] = None


class MemoryLessonsRequest(BaseModel):
    """Body for POST /api/memory/lessons (P1-2 skill-scoped lessons)."""

    skill: Optional[str] = None      # filter by skill key (exact)
    status: Optional[str] = None     # candidate | validated
    category: Optional[str] = None   # execution | quality | ... | general
    limit: Optional[int] = None
    budget_tokens: Optional[int] = None


# ---------------------------------------------------------------------------
# Skill lesson endpoints (harness_todo P1-2 — procedural memory).
# Same per-user auth model as the profile endpoints: the caller's
# X-API-Key resolves to a user_id; reads are scoped to what that caller
# may see (shared lessons + validated rows; a caller's own private
# candidates when the caller IS the writer). The loop never validates:
# POST /api/memory/lessons/validate is the HUMAN sign-off path (Tier C
# for shared scope, logged in the uniform tier log).
# ---------------------------------------------------------------------------


@app.post("/api/memory/lessons")
def memory_lessons_get(
    body: Optional[MemoryLessonsRequest] = None,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Skill-scoped procedural lessons (P1-2) for a skill context.

    Retrieval half of the P1-2 wiring: validated lessons first, then
    candidates (labeled), budget-aware. User-key authenticated like the
    other /api/memory/* scoped routes (bad/unmapped keys 403/503 via
    _resolve_caller_user); the store itself is household-shared
    execution knowledge — no per-user consent gate (it holds no
    personal facts by construction: private-scope taste lessons are
    only ever returned to the authenticated caller, and candidates are
    propose-only drafts).
    """
    user_id = _resolve_caller_user(x_api_key)
    from memory import lessons as _lessons
    skill = (body.skill or "") if body else ""
    status = (body.status or "") if body else ""
    category = (body.category or "") if body else ""
    limit = 10
    budget = _lessons.MAX_QUERY_TOKENS
    if body is not None:
        try:
            limit = max(1, min(int(body.limit or 10), 50))
        except (TypeError, ValueError):
            limit = 10
        try:
            if body.budget_tokens:
                budget = max(0, int(body.budget_tokens))
        except (TypeError, ValueError):
            pass
    if status and status not in _lessons.STATUSES:
        raise HTTPException(status_code=400,
                            detail=f"status must be one of {list(_lessons.STATUSES)}")
    rows = _lessons.query_lessons(skill=skill, status=status, category=category,
                                  limit=limit)
    return {
        "user_id": user_id,
        "skill_filter": skill or None,
        "status_filter": status or None,
        "count": len(rows),
        "lessons": rows,
        "rendered": _lessons.render_lessons(
            skill=skill, status=status, category=category,
            limit=limit, token_budget=budget),
    }


class MemoryLessonValidateRequest(BaseModel):
    """Body for POST /api/memory/lessons/validate (P1-2 human sign-off)."""

    id: str


@app.post("/api/memory/lessons/validate")
def memory_lesson_validate(
    body: MemoryLessonValidateRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Promote ONE lesson candidate to validated — the HUMAN path.

    candidate->validated for a SHARED lesson is Tier C on the P1-4
    ladder (approval); the caller's key IS the sign-off (the same
    identity model as every other user-scoped route here). The store
    never edits a SKILL.md: a validated shared lesson becomes a
    SKILL.md edit only via proposals/ (P0-2).
    """
    user_id = _resolve_caller_user(x_api_key)
    lesson_id = (body.id or "").strip()
    if not lesson_id:
        raise HTTPException(status_code=400, detail="id is required")
    from memory import lessons as _lessons
    result = _lessons.validate_lesson(lesson_id, actor=user_id)
    if not result.get("ok"):
        reason = str(result.get("reason") or "")
        status = 404 if reason.startswith("no such lesson") else 400
        return JSONResponse(status_code=status, content={
            "user_id": user_id, "id": lesson_id, **result,
        })
    return {"user_id": user_id, **result}


# ---------------------------------------------------------------------------
# Quality gate endpoints (harness_todo P2-2 — per-skill quality gates).
# Pure evaluator surface (quality_gates.py): deterministic rubric checks
# first, LLM-judge second and ADVISORY only (never flips a verdict);
# critical failures (facts/privacy/functional) block delivery regardless
# of score; bounded revision loops escalate propose-only at the hard cap.
# The evaluator/approval gates stay OUTSIDE the loop (Principle 5): these
# routes only evaluate — they never write, never transition a proposal,
# and the rubrics are code-reviewed module data (AST-guarded in
# skills/runner/memory/tests/test_propose_only_guard.py). Staged: live at
# Chuck's batched skill-runner rebuild (no rebuild by this task).
# ---------------------------------------------------------------------------


class QualityGateEvaluateRequest(BaseModel):
    """Body for POST /api/quality-gates/evaluate (P2-2)."""

    family: str
    output: str = ""
    judge_result: Optional[str] = None  # advisory; never flips the verdict


class QualityGateCalibrationRequest(BaseModel):
    """Body for POST /api/quality-gates/calibration (P2-1 cross-tab).

    ``history`` rows are {"verdict", "outcome"} pairs — gate verdicts
    cross-tabbed against the REAL P2-1 outcome classes. No scored gate
    history exists yet; the report degrades to zero-with-note.
    """

    history: Optional[List[dict]] = None


@app.post("/api/quality-gates/evaluate")
def quality_gates_evaluate(
    body: QualityGateEvaluateRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Score ONE output against its family rubric (deterministic gate).

    Verdict: pass / fail / blocked (any critical facts/privacy/functional
    failure blocks regardless of score). Same user-key auth model as the
    other scoped routes (bad/unmapped/no key 403/503 via
    _resolve_caller_user); the gate itself holds no data — it only
    scores what the caller supplies.
    """
    user_id = _resolve_caller_user(x_api_key)
    import quality_gates as _qg
    family = (body.family or "").strip()
    if family not in _qg.FAMILIES:
        raise HTTPException(
            status_code=400,
            detail=f"unknown family {family!r}; known: {list(_qg.FAMILIES)}")
    result = _qg.evaluate(family, body.output or "",
                          judge_result=body.judge_result)
    return {"user_id": user_id, **result}


@app.get("/api/quality-gates/rubrics")
def quality_gates_rubrics(
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """The rubric registry at a glance (inspectability surface)."""
    user_id = _resolve_caller_user(x_api_key)
    import quality_gates as _qg
    return {"user_id": user_id, "rubrics": _qg.rubrics_listing()}


@app.post("/api/quality-gates/calibration")
def quality_gates_calibration(
    body: Optional[QualityGateCalibrationRequest] = None,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Calibration against Chuck's real accept/reject history (P2-1).

    Best-effort read of the P2-1 outcome feed + cross-tab of any scored
    gate history supplied. Zero-with-note when no history exists yet.
    """
    user_id = _resolve_caller_user(x_api_key)
    import quality_gates as _qg
    history = body.history if body is not None else None
    return {"user_id": user_id, **_qg.calibration(history=history)}


# ---------------------------------------------------------------------------
# Execution trace endpoints (harness_todo P2-1).
# The trace store (execution_traces.py) holds job lifecycle rows and the
# telemetry sink for the gateway callback (litellm/homelab_telemetry.py,
# staged INERT). Reads are user-key authenticated like the other scoped
# routes; the telemetry sink accepts the CALLER's own key (the callback
# files events under the identity that made the call).
# ---------------------------------------------------------------------------

@app.get("/api/traces")
def traces_list(
    limit: int = 100,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Recent execution traces (job lifecycle rows), newest first.

    Read-only observability surface: statuses, skills, durations, error
    clips — no conversation text (the rows never carry any).
    """
    user_id = _resolve_caller_user(x_api_key)
    try:
        limit = max(1, min(int(limit), 1000))
    except (TypeError, ValueError):
        limit = 100
    rows = execution_traces.load_traces(limit=limit)
    return {"user_id": user_id, "count": len(rows), "traces": rows}


class TelemetryEventRequest(BaseModel):
    """Body for POST /api/traces/telemetry (gateway callback sink).

    Metadata only by construction: event/model/identity/tool/ok/
    latency_ms/token counts. Any text-ish key a caller sends is
    stripped by record_telemetry (payload rule, enforced store-side).
    """

    event: str
    model: Optional[str] = None
    identity: Optional[str] = None
    tool: Optional[str] = None
    ok: Optional[bool] = None
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None


@app.post("/api/traces/telemetry")
def traces_telemetry(
    body: TelemetryEventRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Telemetry sink for the (staged-inert) gateway callback.

    Appends ONE sanitised event to telemetry.jsonl. The payload rule
    (no conversation text, ever) is enforced twice: the callback only
    builds metadata events, and execution_traces.record_telemetry
    strips any text-ish key defensively.
    """
    user_id = _resolve_caller_user(x_api_key)
    event = {k: v for k, v in body.model_dump().items() if v is not None}
    result = execution_traces.record_telemetry(event)
    if not result.get("ok"):
        raise HTTPException(status_code=400,
                            detail=str(result.get("reason") or "rejected"))
    return {"user_id": user_id, "ok": True, "event": event.get("event")}


@app.get("/api/traces/summary")
def traces_summary_endpoint(
    days: int = 7,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Aggregate trace summary (the reflection-input view of P2-1).

    Population stats over the trace store: per-status/per-skill counts,
    duration percentiles, telemetry tool-failure counts. No text.
    """
    user_id = _resolve_caller_user(x_api_key)
    try:
        days = max(1, min(int(days), 90))
    except (TypeError, ValueError):
        days = 7
    return {"user_id": user_id, **execution_traces.trace_summary(days=days)}


@app.post("/api/memory/context")
def memory_context_render(
    body: MemoryContextRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """The CALLER's layered memory context (memory_todo.md Phase M5).

    Renders the same layered block the chat path injects — profile
    (always-on, consent-gated) + project summary (content source M6) +
    retrieved memories — under an optional budget hint (Q8). Used by the
    portal gateway injection callback (litellm/homelab_memory_inject.py)
    and for budget verification. Personal scope only: the caller's
    X-API-Key resolves to a user_id; no cross-user reads.
    """
    user_id = _resolve_caller_user(x_api_key)
    query = (body.query or "").strip()
    block = interface.render_context(user_id, query,
                                     budget_tokens=body.budget_tokens)
    return {
        "user_id": user_id,
        "block": block,
        "budget_tokens": body.budget_tokens,
        "has_content": bool(block.strip()),
    }


@app.get("/metrics")
def memory_metrics() -> Response:
    """Prometheus metrics for the memory module (Phase 8).

    Unauthenticated (Prometheus scrapes it internally); exposes counters /
    latencies / per-user counts only — never secrets or memory text.
    """
    from memory import metrics
    return Response(
        content=metrics.exposition()
        + sessions.exposition()
        + proposals.exposition()
        + jobs_metrics.exposition()
        + learning_metrics.exposition()
        + execution_metrics.exposition(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


# ---------------------------------------------------------------------------
# Session ingest (Phase 2) — user-key auth, private to the caller
# ---------------------------------------------------------------------------
# pi session transcripts (esp. from the Mac) are shipped here by the
# session-sync skill so the reflection pipeline sees them. The caller's
# LiteLLM key resolves to a user_id (same IdentityResolver as the
# /api/memory/* user routes); the transcript is stored on the sessions
# volume under {user_id}/ and indexed in the session_ingests table. Always
# private to the caller — there is no household flag for transcripts.

class SessionIngestRequest(BaseModel):
    host: str
    session_id: str
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    transcript: str
    tags: Optional[list[str]] = None  # accepted for forward-compat; not indexed in v1


def _resolve_ingest_user(x_api_key: Optional[str]) -> str:
    """Caller auth for /api/sessions/ingest (Phase 2).

    Same IdentityResolver as the /api/memory/* user routes (caller's
    LiteLLM key -> user_id). The admin key is NOT accepted — this is a
    user-scoped capture path. Unknown/missing keys -> 401 (per the
    session-ingest contract; the memory retrieval routes use 403).
    """
    if x_api_key:
        admin_keys = [k.strip() for k in MEMORY_ADMIN_API_KEY.split(",") if k.strip()]
        if x_api_key in admin_keys:
            raise HTTPException(
                status_code=401,
                detail="Admin key not accepted — use your own LiteLLM key",
            )
    user_id = resolve_user_id(x_api_key)
    if user_id == USER_UNKNOWN:
        raise HTTPException(status_code=401, detail="Unknown or missing API key")
    return user_id


@app.post("/api/sessions/ingest")
def sessions_ingest(
    body: SessionIngestRequest,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Store a pi session transcript, private to the CALLER (Phase 2).

    Auth: caller's LiteLLM key -> user_id (same IdentityResolver as the
    /api/memory/* user routes); unknown key -> 401; the admin key is NOT
    accepted (user-scoped capture path). The transcript is written to the
    sessions volume under {user_id}/{YYYY-MM-DD}/{session_id}.jsonl (0600)
    and indexed in the session_ingests table. Re-syncing the same
    user_id + session_id + sha256 is idempotent -> {status: "duplicate"}.
    """
    user_id = _resolve_ingest_user(x_api_key)
    host = (body.host or "").strip()
    if not host or len(host) > 128:
        raise HTTPException(status_code=400, detail="host is required (max 128 chars)")
    session_id = (body.session_id or "").strip()
    if not sessions.validate_session_id(session_id):
        raise HTTPException(
            status_code=400,
            detail="session_id must match [A-Za-z0-9][A-Za-z0-9._-]{0,127}",
        )
    transcript = body.transcript or ""
    if not transcript.strip():
        raise HTTPException(status_code=400, detail="transcript is required")
    data = transcript.encode("utf-8")
    if len(data) > sessions.SESSION_TRANSCRIPT_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"transcript too large (max {sessions.SESSION_TRANSCRIPT_MAX_BYTES} bytes)",
        )
    sha = sessions.sha256_hex(data)
    if sessions.ingest_exists(user_id, session_id, sha):
        sessions.record_ingest(user_id, "duplicate")
        return {
            "status": "duplicate",
            "user_id": user_id,
            "session_id": session_id,
            "sha256": sha,
        }
    dest, written = sessions.write_transcript(user_id, session_id, transcript)
    ingested_at = datetime.now(timezone.utc).isoformat()
    sessions.insert_ingest(
        user_id,
        host,
        session_id,
        (body.started_at or "").strip()[:64] or None,
        (body.ended_at or "").strip()[:64] or None,
        sha,
        written,
        ingested_at,
    )
    sessions.record_ingest(user_id, "stored")
    logger.info(
        "Session ingested: user_id=%s session_id=%s host=%s bytes=%d sha256=%s",
        user_id,
        session_id,
        host,
        written,
        sha,
    )
    return {
        "status": "stored",
        "user_id": user_id,
        "session_id": session_id,
        "sha256": sha,
        "bytes": written,
        "ingested_at": ingested_at,
    }


@app.get("/api/sessions/{user_id}/ingests")
def sessions_list_ingests(
    user_id: str,
    since: Optional[str] = None,
    limit: int = 100,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """List a user's ingested sessions (admin; metadata only — no transcript
    bodies). Admin-key guarded like /api/memory/*. ``since`` filters on
    ``ingested_at >= since`` (ISO-8601 UTC). Used by the reflection job +
    debugging.
    """
    _require_admin(x_api_key)
    try:
        rows = sessions.list_ingests(user_id, since=since, limit=limit)
    except sessions.SessionIndexUnavailable:
        raise HTTPException(status_code=503, detail="Session index unavailable (MySQL)")
    except Exception as exc:  # noqa: BLE001 - surface the failure, don't leak internals
        raise HTTPException(status_code=502, detail=f"Session index query failed: {exc}")
    return {"user_id": user_id, "count": len(rows), "ingests": rows}


@app.get("/api/sessions/ingests")
def sessions_ingests_mine(
    since: Optional[str] = None,
    limit: int = 100,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """List the CALLER's own ingested sessions (user-scoped; metadata only —
    no transcript bodies). Same auth as ``/api/sessions/ingest``: the
    caller's LiteLLM key -> user_id; the admin key is NOT accepted (this is
    a user-scoped path). ``since`` filters on ``ingested_at >= since``
    (ISO-8601 UTC). Declared BEFORE ``/api/sessions/{session_id}`` so the
    literal path wins route matching.
    """
    user_id = _resolve_ingest_user(x_api_key)
    try:
        rows = sessions.list_ingests(user_id, since=since, limit=limit)
    except sessions.SessionIndexUnavailable:
        raise HTTPException(status_code=503, detail="Session index unavailable (MySQL)")
    except Exception as exc:  # noqa: BLE001 - surface the failure, don't leak internals
        raise HTTPException(status_code=502, detail=f"Session index query failed: {exc}")
    return {"user_id": user_id, "count": len(rows), "ingests": rows}


@app.get("/api/sessions/{session_id}")
def sessions_get(
    session_id: str,
    line_start: Optional[int] = None,
    line_end: Optional[int] = None,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """Read back the CALLER's own ingested transcript (mcp_sessions Phase 1).

    Auth: same IdentityResolver as ``/api/sessions/ingest`` — the caller's
    LiteLLM key -> user_id; unknown key -> 401; the admin key is NOT
    accepted (user-scoped path). OWNER-ONLY: the stored transcript must
    belong to the caller's user_id; a mismatch is a plain 404 (existence of
    another user's session is never revealed).

    ``line_start``/``line_end`` select a 1-based inclusive line slice of the
    concatenated transcript (split sessions: parts concatenated in part
    order); ``line_end`` beyond the end is clamped. The response carries a
    citation header for downstream verification:

      citation        session:{user_id}/{session_id}#L{start}-L{end}
                      (single file) or #p{N}L{start}-L{end} (split — N is
                      the part holding the first returned line; line numbers
                      are over the concatenated stream)
      sha256_prefix   first 16 hex chars of the sha256 of that part file
                      (matches the session_ingests row for session_id /
                      session_id.partN)

    Read-only: the 0600 files never leave the volume except through this
    owner-scoped route.
    """
    user_id = _resolve_ingest_user(x_api_key)
    if not sessions.validate_session_id(session_id):
        raise HTTPException(
            status_code=400,
            detail="session_id must match [A-Za-z0-9][A-Za-z0-9._-]{0,127}",
        )
    try:
        result = sessions.read_transcript(session_id, line_start, line_end)
    except ValueError as exc:
        msg = str(exc)
        if "past the end" in msg:
            raise HTTPException(status_code=404, detail="Session not found")
        raise HTTPException(status_code=400, detail=msg)
    if result is None or result["user_id"] != user_id:
        # Not stored, or stored under another user: identical 404 (no leak).
        raise HTTPException(status_code=404, detail="Session not found")
    start, end = result["line_range"]
    content_bytes = len(result["content"].encode("utf-8"))
    if content_bytes > sessions.SESSIONS_READ_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                f"slice too large ({content_bytes} bytes > "
                f"{sessions.SESSIONS_READ_MAX_BYTES}-byte read cap); narrow "
                f"line_start/line_end and page (total_lines="
                f"{result['total_lines']})"
            ),
        )
    anchor = f"#L{start}-L{end}" if result["part"] == 0 else f"#p{result['part']}L{start}-L{end}"
    return {
        "user_id": user_id,
        "session_id": session_id,
        "citation": f"session:{user_id}/{session_id}{anchor}",
        "part": result["part"],
        "line_range": result["line_range"],
        "total_lines": result["total_lines"],
        "sha256_prefix": result["sha256_prefix"],
        "bytes": content_bytes,
        "content": result["content"],
    }


# ---------------------------------------------------------------------------
# Harness change proposals — role-aware MCP/LAN API
# ---------------------------------------------------------------------------
# The weekly harness_reflection and dreamer bridges remain propose-only. The
# remote mcp_harness surface uses the caller's key; the existing admin key is
# still accepted for CLI/LAN callers. Lifecycle user IDs are explicit config,
# never raw key values.

def _proposal_ids(env_name: str, default: str) -> set[str]:
    raw = os.environ.get(env_name, default)
    return {part.strip() for part in raw.split(",") if part.strip()}


def _proposal_role(x_api_key: Optional[str]) -> str:
    """Return admin/lifecycle/family, or reject without logging the key."""
    if not x_api_key:
        raise HTTPException(status_code=403, detail="Invalid or unauthorized API key")
    admin_keys = {
        part.strip() for part in MEMORY_ADMIN_API_KEY.split(",") if part.strip()
    }
    if x_api_key in admin_keys:
        return "admin"
    user_id = resolve_user_id(x_api_key)
    guest_ids = _proposal_ids("MEMORY_GUEST_USER_IDS", "")
    if user_id in (USER_UNKNOWN, USER_SERVICE) or user_id in guest_ids:
        raise HTTPException(status_code=403, detail="Invalid or unauthorized API key")
    if user_id in _proposal_ids("PROPOSALS_LIFECYCLE_USER_IDS", "chuck"):
        return "lifecycle"
    if user_id in _proposal_ids("PROPOSALS_FAMILY_USER_IDS", "chuck,dylan"):
        return "family"
    raise HTTPException(status_code=403, detail="Invalid or unauthorized API key")


def _require_proposal_read_create(x_api_key: Optional[str]) -> str:
    return _proposal_role(x_api_key)


def _require_proposal_lifecycle(x_api_key: Optional[str]) -> str:
    role = _proposal_role(x_api_key)
    if role == "family":
        raise HTTPException(
            status_code=403,
            detail="Proposal lifecycle requires the Chuck/lifecycle role",
        )
    return role


class ProposalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    what: str
    why: str
    risk: str
    eval: str
    prediction: str
    evidence: List[str] = Field(default_factory=list)
    target_files: List[str] = Field(default_factory=list)
    tier: int = Field(default=2, ge=1, le=3)


@app.get("/api/proposals")
def proposals_list(
    status: Optional[str] = None,
    limit: int = 50,
    x_api_key: Optional[str] = Header(None),
) -> dict:
    """List harness change proposals, newest first (family read or lifecycle)."""
    _require_proposal_read_create(x_api_key)
    if status is not None and status not in proposals.STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status {status!r} (one of {list(proposals.STATUSES)})",
        )
    try:
        rows = proposals.list_proposals(status=status, limit=limit)
    except proposals.ProposalsUnavailable:
        raise HTTPException(status_code=503, detail="Proposals index unavailable (MySQL)")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Proposals query failed: {exc}")
    return {"count": len(rows), "proposals": rows}


@app.get("/api/proposals/{slug}")
def proposals_show(slug: str, x_api_key: Optional[str] = Header(None)) -> dict:
    """Show one proposal by slug (family read or lifecycle)."""
    _require_proposal_read_create(x_api_key)
    try:
        row = proposals.get(slug)
    except proposals.ProposalsUnavailable:
        raise HTTPException(status_code=503, detail="Proposals index unavailable (MySQL)")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Proposals query failed: {exc}")
    if row is None:
        raise HTTPException(status_code=404, detail=f"Proposal {slug!r} not found")
    return row


@app.post("/api/proposals")
def proposals_create(
    body: ProposalCreateRequest, x_api_key: Optional[str] = Header(None)
) -> dict:
    """Create an open proposal; callers cannot choose a lifecycle status."""
    _require_proposal_read_create(x_api_key)
    try:
        return proposals.create_remote(
            slug=body.slug,
            title=body.title,
            what=body.what,
            why=body.why,
            risk=body.risk,
            evaluation=body.eval,
            prediction=body.prediction,
            evidence=body.evidence,
            target_files=body.target_files,
            tier=body.tier,
        )
    except proposals.ProposalValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except proposals.ProposalStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except proposals.ProposalsUnavailable:
        raise HTTPException(status_code=503, detail="Proposals index unavailable (MySQL)")
    except Exception:  # noqa: BLE001 - do not expose internal/upstream details
        logger.exception("Proposal create failed")
        raise HTTPException(status_code=502, detail="Proposals create failed")


@app.post("/api/proposals/{slug}/{new_status}")
def proposals_transition(
    slug: str, new_status: str, x_api_key: Optional[str] = Header(None)
) -> dict:
    """Transition a proposal's status (lifecycle/admin, human-driven).

    Allowed: open -> accepted | dismissed; accepted -> applied. Family
    propose-only callers receive 403; invalid transitions remain 409.
    """
    _require_proposal_lifecycle(x_api_key)
    if new_status not in proposals.STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status {new_status!r} (one of {list(proposals.STATUSES)})",
        )
    try:
        row = proposals.transition_synced(slug, new_status)
    except proposals.ProposalsUnavailable:
        raise HTTPException(status_code=503, detail="Proposals index unavailable (MySQL)")
    except proposals.ProposalStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:  # noqa: BLE001 - do not expose internal/upstream details
        logger.exception("Proposal update failed")
        raise HTTPException(status_code=502, detail="Proposals update failed")
    if row is None:
        raise HTTPException(
            status_code=409,
            detail=f"Transition {slug!r} -> {new_status!r} not allowed "
                   "(unknown slug or invalid transition)",
        )
    return row


# ---------------------------------------------------------------------------
# Static file serving (for Caddy reverse proxy)
# All assets live under ARTIFACT_ROOT (/home/chuck/data/media)
# so /media/files/{filepath:path} serves the whole tree:
#   /media/files/generated/gen_sunset.png
#   /media/files/demos/some-demo.html
#   /media/files/presentations/whatever.pptx
#   /media/files/images/something.jpg
# etc.
# ---------------------------------------------------------------------------

from fastapi.responses import FileResponse
import mimetypes
from urllib.parse import unquote as url_unquote


@app.get("/media/files/{filepath:path}")
def serve_media_file(filepath: str):
    """Serve any file under ARTIFACT_ROOT. Path is relative to /home/chuck/data/media."""
    # FastAPI doesn't auto-decode path params for :path type
    filepath = url_unquote(filepath)
    full_path = ARTIFACT_ROOT / filepath
    if not full_path.is_file():
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"File not found: {filepath}")
    content_type = mimetypes.guess_type(str(full_path))[0] or "application/octet-stream"
    return FileResponse(str(full_path), media_type=content_type)


# NOTE: Presenton SPA uses cookie-based auth (login form), so we can't proxy it.
# Presentation URLs point to Presenton directly. Users log in to view their decks.



# ---------------------------------------------------------------------------
# Chat Gateway Models
# ---------------------------------------------------------------------------


class ChatRequest(BaseModel):
    text: str = Field(..., description="User query or command")
    intent: Optional[str] = Field(None, description="Override intent detection")
    model: Optional[str] = Field(None, description="Model alias override (default: $SKILL_RUNNER_DEFAULT_MODEL, fallback matrix-main).")
    memory: Optional[dict] = Field(
        None,
        description=(
            "Optional per-request memory controls, e.g. "
            "{'enabled': false} disables retrieval/writeback for this "
            "request (debugging/privacy); {'budget_tokens': 4000} scales "
            "the layered injection budget (M5/Q8 — chat clients may ask "
            "for more than the lean 1500 default; pi/coding sessions stay "
            "lean; clamped server-side 200..8000)."
        ),
    )


class ChatResponse(BaseModel):
    speak: str = ""
    display: str = ""
    job_id: Optional[str] = None
    links: list[str] = []
    media: Optional[str] = None
    data: dict = {}


# ---------------------------------------------------------------------------
# Chat Gateway Helpers
# ---------------------------------------------------------------------------


_INTENT_SKILL_MAP = {
    "deep-research": "deep_research",
    "build-presentation": "presentation_build",
    "ask-siri": "siri_ask",
    "siri-chat": "siri_chat",
    "update-presentation": "presentation_update",
    "create-demo": "demo_workflow",
    "find-demos": "demo_browse",
    "research-brief": "research_brief",
    "investment-brief": "investment_brief",
    "morning-brief": "morning_brief",
    "business-analyst": "business_analyst",
    "content-writer": "content_writer",
    "marketing-strategy": "marketing_strategy",
    "media-generate": "mcp_media",
    "list-images": "list_images",
}

# Skills whose primary required input is 'prompt' (vs 'query'). The Siri chat
# dispatch maps the user text to the right param name for each skill.
_PROMPT_INPUT_SKILLS = {
    "demo_workflow",
    "business_analyst",
    "content_writer",
    "marketing_strategy",
}


def _detect_intent(text: str, override: Optional[str]) -> str:
    """Detect intent from user text."""
    if override:
        return override
    text_lower = text.lower()
    # --- explicit memory commands (Phase 5 item 5) ---
    # Imperative only (sentence start or 'please ...') to avoid matching
    # questions like "do you remember when we ...".
    if re.search(r"(?:^|please\s+)remember\b", text_lower) or \
       re.search(r"(?:^|please\s+)(?:note|keep in mind)\b", text_lower):
        return "remember"
    if re.search(r"(?:^|please\s+)forget\b", text_lower):
        return "forget"
    # --- update-presentation: match 'update' + 'presentation' anywhere (not just adjacent) ---
    if "update" in text_lower and any(k in text_lower for k in ("presentation", "deck", "slides")):
        return "update-presentation"
    # --- list-demos: explicit list intent (must match BEFORE find-demos / generic demo) ---
    if any(k in text_lower for k in ("list demo", "list demos", "list my demos")):
        return "list-demos"
    # --- find-demos ---
    if any(k in text_lower for k in ("find demo", "find demos", "browse demos", "search demo", "search demos", "look for demo")):
        return "find-demos"
    # --- list-presentations ---
    if any(k in text_lower for k in ("list presentation", "list presentations", "list my presentations", "list my deck")):
        return "list-presentations"
    # --- list-images ---
    if any(k in text_lower for k in ("list image", "list images", "list my images", "list my photos", "list my pics", "show my images", "show my photos", "what images", "list generated image")):
        return "list-images"
    # --- investment-brief: must match before morning-brief and research-brief ---
    if any(k in text_lower for k in ("investment brief", "investment-brief", "stock brief", "stock-brief", "market brief", "market-brief")):
        return "investment-brief"
    # --- morning-brief: must match before research-brief ---
    if any(k in text_lower for k in ("morning brief", "morning-brief", "daily brief", "daily-brief", "daily summary", "morning briefing")):
        return "morning-brief"
    if any(k in text_lower for k in ("research brief", "research summary", "brief research")):
        return "research-brief"
    # --- business-analyst: data/SQL analysis over the family MySQL (before the broad 'research' catch-all) ---
    if any(k in text_lower for k in ("business analyst", "business analysis", "product analysis", "data analysis", "analyze my data", "run a business analysis", "analyze my stocks", "analyze the portfolio", "run a data analysis")):
        return "business-analyst"
    # --- marketing-strategy: GTM / go-to-market planning ---
    if any(k in text_lower for k in ("marketing strategy", "marketing plan", "market strategy", "gtm strategy", "gtm plan", "go-to-market", "go to market", "gtm")):
        return "marketing-strategy"
    # --- content-writer: social / blog / video content generation ---
    if any(k in text_lower for k in ("content writer", "write content", "content pack", "write a blog", "write a post", "write social", "write social media", "social media post", "video script", "draft content", "write me a")):
        return "content-writer"
    if any(k in text_lower for k in ("generate image", "create image", "image generate", "media generate", "generate media", "make image", "create media", "draw image", "render image")):
        return "media-generate"
    if re.search(r"(?:generate|create|make|draw|render)\s+(?:an\s+)?image", text_lower) or \
       re.search(r"(?:create|generate)\s+(?:an\s+)?media", text_lower):
        return "media-generate"
    if any(k in text_lower for k in ("deep", "research", "deep research")):
        return "deep-research"
    if any(k in text_lower for k in ("present", "slide", "deck")):
        return "build-presentation"
    if any(k in text_lower for k in ("siri ask", "siri-chat", "siri chat")):
        return "siri-chat"
    if any(k in text_lower for k in ("create demo", "create-demo", "new demo")):
        return "create-demo"
    return "chat"


def _truncate_for_speak(text: str, max_chars: int = 250) -> str:
    """Truncate text for voice playback."""
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    sentences = text.split(". ")
    result_parts = []
    result_len = 0
    for s in sentences:
        if result_len + len(s) + 2 > max_chars:
            break
        result_parts.append(s)
        result_len += len(s) + 2
    return ". ".join(result_parts) + ("." if result_parts else "")


def _handle_update_presentation(text: str) -> ChatResponse:
    """
    Handler for 'update-presentation' intent.
    Dispatches to the presentation_update skill in a background thread.
    """
    job = dispatch_job(
        "presentation_update",
        params={"query": text, "instructions": text},
    )
    jobs[job.job_id] = job
    logger.info("Job %s dispatched (async) for skill 'presentation_update'.", job.job_id)
    return ChatResponse(
        speak="I've started updating your presentation. This typically takes a few minutes.",
        display=f"Job {job.job_id} started for presentation update.",
        job_id=job.job_id,
        data={"skill": "presentation_update", "intent": "update-presentation"},
    )


def _handle_find_demos(text: str) -> ChatResponse:
    """
    Handler for 'find-demos' / 'list-demos' intent.
    Dispatches to the demo_browse skill in a background thread.
    """
    job = dispatch_job(
        "demo_browse",
        params={"query": text},
    )
    jobs[job.job_id] = job
    logger.info("Job %s dispatched (async) for skill 'demo_browse'.", job.job_id)
    return ChatResponse(
        speak="I'm searching for demos matching your query. Results will be ready shortly.",
        display=f"Job {job.job_id} started for demo search.",
        job_id=job.job_id,
        data={"skill": "demo_browse", "intent": "find-demos"},
    )


def _handle_list_demos(text: str) -> ChatResponse:
    """
    Handler for 'list-demos' intent — list ALL demos (no keyword filter).
    Dispatches to the demo_browse skill in a background thread with a wildcard query.
    """
    job = dispatch_job(
        "demo_browse",
        params={"query": "*"},  # wildcard = return all
    )
    jobs[job.job_id] = job
    logger.info("Job %s dispatched (async) for skill 'demo_browse' (list all).", job.job_id)
    return ChatResponse(
        speak="I'm listing your demos. Results will be ready shortly.",
        display=f"Job {job.job_id} started for demo listing.",
        job_id=job.job_id,
        data={"skill": "demo_browse", "intent": "list-demos"},
    )


def _handle_research_brief(text: str) -> ChatResponse:
    """
    Handler for 'research-brief' intent.
    Dispatches to the research_brief skill in a background thread.
    """
    job = dispatch_job(
        "research_brief",
        params={"topic": text},
    )
    jobs[job.job_id] = job
    logger.info("Job %s dispatched (async) for skill 'research_brief'.", job.job_id)
    return ChatResponse(
        speak="I'm running a research brief on that topic. This may take a minute or two.",
        display=f"Job {job.job_id} started for research brief.",
        job_id=job.job_id,
        data={"skill": "research_brief", "intent": "research-brief"},
    )


def _parse_tool_json(result: dict) -> dict:
    """Extract the JSON payload from an MCP tool-call result.

    Handles both the structured ``result`` shape and the text-content shape
    (the MCP library may stringify the tool result dict).
    """
    if result.get("result"):
        structured = result["result"]
        tool_result = structured.get("results", structured)
        if isinstance(tool_result, dict) and not isinstance(tool_result, list):
            if any(k in tool_result for k in ("path", "local_path", "error")):
                return tool_result
    for item in result.get("output", []):
        if not isinstance(item, dict) or item.get("type") != "text":
            continue
        val = item.get("text", "")
        if isinstance(val, str) and val.strip().startswith("{"):
            try:
                parsed = json.loads(val)
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, TypeError):
                pass
    return {}


async def _handle_media_generate(text: str) -> ChatResponse:
    """
    Handler for 'media-generate' intent.
    Calls mcp_media.media_generate_image (GPU-host media-pipeline), then
    media_fetch to download the result locally, and returns a structured
    response containing the image URL.
    """
    client = LiteLLMClient()

    try:
        # 1) Generate on the GPU host (blocks until the job finishes)
        result = await client.mcp_call(
            tool_name="media_generate_image",
            arguments={"prompt": text},
            server_id="mcp_media",
        )
        if result.get("is_error"):
            msg = "Image generation failed."
            for item in result.get("output", []):
                if isinstance(item, dict) and item.get("type") == "text":
                    msg = item.get("text", msg)
                    break
            logger.error("media-generate error: %s — fix: check the media "
                         "service/tool result above", msg)
            return ChatResponse(
                speak="I couldn't generate an image. Please try again.",
                display=f"Error: {msg}",
                data={"skill": "mcp_media", "intent": "media-generate", "error": msg},
            )

        gen = _parse_tool_json(result)
        if gen.get("error"):
            logger.error("media-generate pipeline error: %s — fix: check "
                         "the media pipeline stages above", gen)
            return ChatResponse(
                speak="I couldn't generate an image. Please try again.",
                display=f"Error: {gen['error']}",
                data={"skill": "mcp_media", "intent": "media-generate", "error": gen["error"]},
            )
        host_path = gen.get("path")
        if not host_path:
            logger.error("media-generate: no path in tool result: %s — fix: "
                         "check the media tool returned a path (tool "
                         "contract changed?)", result)
            return ChatResponse(
                speak="I couldn't generate an image. Please try again.",
                display="Error: pipeline returned no image path.",
                data={"skill": "mcp_media", "intent": "media-generate", "error": "no path"},
            )

        # 2) Download the result to the local media library
        fetched = await client.mcp_call(
            tool_name="media_fetch",
            arguments={"host_path": host_path},
            server_id="mcp_media",
        )
        local_path = None
        if not fetched.get("is_error"):
            f = _parse_tool_json(fetched)
            local_path = f.get("local_path")
        if not local_path:
            logger.error("media_fetch failed: %s — fix: check the media "
                         "server URL is reachable from the runner", fetched)
            return ChatResponse(
                speak="The image was generated but I couldn't download it. Please try again.",
                display=f"Error: media_fetch failed: {fetched.get('output')}",
                data={"skill": "mcp_media", "intent": "media-generate", "error": "fetch failed"},
            )

        _ctx = get_current_context()
        job = Job(
            skill="mcp_media",
            params={"query": text, "prompt": text},
            requester="siri",
            channel="siri",
            user_id=_ctx.user_id if _ctx else USER_SERVICE,
            run_id=_ctx.run_id if _ctx else uuid.uuid4().hex,
        )
        job.add_log("Intent 'media-generate' dispatched to MCP server 'mcp_media' (pipeline)")
        job.add_log(f"Generated on GPU host: {host_path}")
        job.add_log(f"Fetched locally: {local_path}")
        job.artifact_path = local_path
        job.status = JobStatus.completed
        job.completed_at = datetime.now(timezone.utc).isoformat()
        job.summary = f"Image generated from prompt: {text}"
        jobs[job.job_id] = job
        logger.info("Job %s completed for media generation. local=%s", job.job_id, local_path)

        # Convert local file path to accessible URL (public by default)
        try:
            media_url = _make_media_url(local_path, public=True)
        except Exception:
            media_url = local_path

        speak = f"I've generated an image for you. You can view it here: {media_url}"
        return ChatResponse(
            speak=speak,
            display=f"Image generated from prompt: {text}",
            job_id=job.job_id,
            media=media_url,
            data={"skill": "mcp_media", "intent": "media-generate", "image_url": media_url},
        )
    except Exception as exc:
        logger.error("media-generate exception: %s — fix: read the traceback "
                     "above; check the media service is up", exc)
        return ChatResponse(
            speak="I encountered an error generating the image. Please try again.",
            display=f"Error: {exc}",
            data={"skill": "mcp_media", "intent": "media-generate", "error": str(exc)},
        )
    finally:
        await client.close()


def _scan_presentations(query: str) -> ChatResponse:
    """
    List presentations via the Presenton API.

    Calls GET /api/v1/ppt/presentations with HTTP Basic auth,
    optionally filtering by title if a query is provided.

    Uses httpx.AsyncClient internally so it can run in a background thread
    without blocking the FastAPI event loop.
    """
    import base64

    if PRESENTON_PASSWORDLESS:
        auth_header = {"Accept": "application/json"}
    else:
        credentials = f"{PRESENTON_USERNAME}:{PRESENTON_PASSWORD}"
        encoded = base64.b64encode(credentials.encode("utf-8")).decode("utf-8")
        auth_header = {"Authorization": f"Basic {encoded}", "Accept": "application/json"}

    url = f"{PRESENTON_URL}/api/v1/ppt/presentation/all"

    # Use a short timeout (5s) — Presenton should respond quickly
    import httpx
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(url, headers=auth_header)
            resp.raise_for_status()
            body = resp.json()
    except httpx.HTTPStatusError as exc:
        body = {}
        try:
            body = exc.response.json()
        except Exception:
            pass
        return ChatResponse(
            speak=f"Presenton returned an error: HTTP {exc.response.status_code}.",
            display=f"Presenton error HTTP {exc.response.status_code}: {json.dumps(body)}",
            data={"query": query, "error": str(exc)},
        )
    except httpx.ConnectError as exc:
        return ChatResponse(
            speak="I couldn't reach Presenton to list presentations.",
            display=f"Cannot reach Presenton at {PRESENTON_URL}: {exc}",
            data={"query": query, "error": str(exc)},
        )
    except Exception as exc:
        return ChatResponse(
            speak="I encountered an error listing presentations.",
            display=f"Error: {exc}",
            data={"query": query, "error": str(exc)},
        )

    # Presenton returns a list of PresentationWithSlides objects
    presentations: list[dict] = []
    if isinstance(body, list):
        presentations = body
    elif isinstance(body, dict):
        presentations = body.get("presentations", body.get("items", []))

    # Optional: filter by query keywords (title or content match)
    _PRESENTATION_LIST_ALL = [
        "list my presentations", "list presentations", "list all presentations",
        "show my presentations", "show presentations", "show all presentations",
        "my presentations", "all presentations",
    ]
    q_lower = query.lower().strip() if query else ""
    # Filter only if the query doesn't match a list-all pattern
    has_filter = bool(q_lower and q_lower not in _PRESENTATION_LIST_ALL)
    if has_filter:
        matched = [
            p for p in presentations
            if q_lower in (p.get("title", "").lower())
            or q_lower in (p.get("content", "").lower())
        ]
        if matched:
            presentations = matched

    # Build a human-readable summary
    if not presentations:
        return ChatResponse(
            speak="No presentations found."
            if not has_filter
            else f"No presentations matching '{query}'.",
            display="No presentations found." if not has_filter else f"No presentations matching '{query}'.",
            data={"query": query, "count": 0, "presentations": []},
        )

    # Presenton returns fields: id (UUID), title, content, n_slides, language,
    # created_at, updated_at, tone, verbosity, slides, theme, fonts
    lines = []
    for p in presentations:
        title = p.get("title") or f"Presentation {str(p.get('id', ''))[:8]}"
        slides = p.get("n_slides", "?")
        tone = p.get("tone") or "default"
        language = p.get("language") or "en"
        created = str(p.get("created_at", ""))[:10]  # date only
        pres_id = str(p.get("id", ""))
        lines.append(f"- {title} ({slides} slides, {tone}, {language}, {created})")

    display = f"Found {len(presentations)} presentation(s):\n" + "\n".join(lines[:30])
    if len(presentations) > 30:
        display += f"\n... and {len(presentations) - 30} more."

    speak = (
        f"I found {len(presentations)} presentation(s)."
        if not has_filter
        else f"I found {len(presentations)} presentation(s) matching '{query}'."
    )

    # Include presentation metadata in data (with accessible URLs)
    short_presentations = []
    for p in presentations[:30]:
        pres_id = str(p.get("id", ""))
        short_presentations.append({
            "id": pres_id,
            "title": p.get("title"),
            "n_slides": p.get("n_slides"),
            "tone": p.get("tone"),
            "language": p.get("language"),
            "created_at": p.get("created_at"),
            "updated_at": p.get("updated_at"),
            "view_url": _make_presentation_url(pres_id, "view", public=True),
            "edit_url": _make_presentation_url(pres_id, "edit", public=True),
            "view_url_lan": _make_presentation_url(pres_id, "view", public=False),
        })

    return ChatResponse(
        speak=speak,
        display=display,
        data={"query": query, "count": len(presentations), "presentations": short_presentations},
    )


def _handle_list_presentations(text: str) -> ChatResponse:
    """
    Handler for 'list-presentations' intent.
    Dispatches _scan_presentations in a background thread and returns job_id for polling.
    """
    _ctx = get_current_context()
    job = Job(
        skill="list_presentations",
        params={"query": text},
        requester="siri",
        channel="siri",
        user_id=_ctx.user_id if _ctx else USER_SERVICE,
        run_id=_ctx.run_id if _ctx else uuid.uuid4().hex,
    )

    def _run_scan():
        job.add_log("Scanning Presenton for presentations...")
        try:
            result = _scan_presentations(text)
            if result:
                job.summary = result.speak
                job.params["_result_data"] = result.data
                job.params["_result_display"] = result.display
                job.status = JobStatus.completed
                job.completed_at = datetime.now(timezone.utc).isoformat()
                job.add_log(f"Presentation scan completed: {result.speak[:100]}")
            else:
                job.error = "Presentation scan returned no result"
                job.status = JobStatus.failed
                job.completed_at = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            job.error = str(exc)
            job.status = JobStatus.failed
            job.completed_at = datetime.now(timezone.utc).isoformat()
            job.add_log(f"Presentation scan error: {exc}")

    _get_exec_pool().submit(_run_scan)
    jobs[job.job_id] = job

    logger.info("Job %s dispatched (async) for presentation listing.", job.job_id)
    return ChatResponse(
        speak="I'm listing your presentations. Results will be ready shortly.",
        display=f"Job {job.job_id} started for presentation listing.",
        job_id=job.job_id,
        data={"skill": "list_presentations", "intent": "list-presentations"},
    )


def _scan_images(query: str) -> ChatResponse:
    """List generated images from /home/chuck/data/media/generated/ and /images/."""
    generated_dir = ARTIFACT_ROOT / "generated"
    images_dir = ARTIFACT_ROOT / "images"
    exts = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
    image_files = []

    for directory in [generated_dir, images_dir]:
        if not directory.is_dir():
            continue
        for f in directory.iterdir():
            if not f.is_file() or f.suffix.lower() not in exts:
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            if st.st_size > 50 * 1024 * 1024:
                continue
            name = (f.stem.replace("gen_", "") or f.stem).strip()
            image_files.append({
                "filename": f.name,
                "name": name,
                "directory": directory.name,
                "size_bytes": st.st_size,
                "size_human": _human_size(st.st_size),
                "modified": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                "view_url": _make_media_url(str(f), public=True),
                "view_url_lan": _make_media_url(str(f), public=False),
            })

    # Normalize query: strip common "list all" phrases that shouldn't act as filters
    _LIST_ALL_PATTERNS = [
        "list my images", "list images", "list all images", "show my images",
        "show images", "show all images", "my images", "all images",
    ]
    q_lower = query.lower().strip() if query else ""
    # Filter only if the query doesn't match a list-all pattern
    if q_lower and q_lower not in _LIST_ALL_PATTERNS:
        image_files = [i for i in image_files if q_lower in i["name"].lower() or q_lower in i["filename"].lower()]
    has_filter = bool(q_lower and q_lower not in _LIST_ALL_PATTERNS)

    # Sort by most recent first
    image_files.sort(key=lambda i: i["modified"], reverse=True)

    if not image_files:
        msg = "No images found." if not has_filter else f"No images matching '{query}'."
        return ChatResponse(speak=msg, display=msg, data={"query": query, "count": 0, "images": []})

    lines = [f"- {i['name']} ({i['size_human']}, {i['directory']}, {i['modified'][:19]})" for i in image_files]
    display = f"Found {len(image_files)} image(s):\n" + "\n".join(lines[:50])
    if len(image_files) > 50:
        display += f"\n... and {len(image_files) - 50} more."

    speak = f"I found {len(image_files)} image(s) matching '{query}'." if has_filter else f"I found {len(image_files)} image(s)."
    return ChatResponse(speak=speak, display=display, data={"query": query, "count": len(image_files), "images": image_files[:50]})


def _handle_list_images(text: str) -> ChatResponse:
    """
    Handler for 'list-images' intent.
    Dispatches _scan_images in a background thread and returns job_id for polling.
    """
    _ctx = get_current_context()
    job = Job(
        skill="list_images",
        params={"query": text},
        requester="siri",
        channel="siri",
        user_id=_ctx.user_id if _ctx else USER_SERVICE,
        run_id=_ctx.run_id if _ctx else uuid.uuid4().hex,
    )

    def _run_scan():
        job.add_log("Scanning for generated images...")
        try:
            result = _scan_images(text)
            if result:
                job.summary = result.speak
                job.params["_result_data"] = result.data
                job.params["_result_display"] = result.display
                job.status = JobStatus.completed
                job.completed_at = datetime.now(timezone.utc).isoformat()
                job.add_log(f"Image scan completed: {result.speak[:100]}")
            else:
                job.error = "Image scan returned no result"
                job.status = JobStatus.failed
                job.completed_at = datetime.now(timezone.utc).isoformat()
        except Exception as exc:
            job.error = str(exc)
            job.status = JobStatus.failed
            job.completed_at = datetime.now(timezone.utc).isoformat()
            job.add_log(f"Image scan error: {exc}")

    _get_exec_pool().submit(_run_scan)
    jobs[job.job_id] = job

    logger.info("Job %s dispatched (async) for image listing.", job.job_id)
    return ChatResponse(
        speak="I'm listing your images. Results will be ready shortly.",
        display=f"Job {job.job_id} started for image listing.",
        job_id=job.job_id,
        data={"skill": "list_images", "intent": "list-images"},
    )


# ---------------------------------------------------------------------------
# Chat Gateway Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/chat")
async def api_chat(
    body: ChatRequest,
    x_api_key: Optional[str] = Header(None),
) -> ChatResponse:
    """
    Unified chat gateway endpoint.

    - **chat**: Direct model chat (no tools)
    - **siri-chat**: Chat with MCP tool calling (via siri_chat skill)
    - **deep-research**: Async deep research job
    - **build-presentation**: Async presentation builder job
    - **ask-siri**: Siri ask skill
    - **list-demos**: Scan demos page
    - **list-presentations**: Scan presentations
    """
    if SKILL_RUNNER_API_KEY:
        allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
        if allowed and x_api_key not in allowed:
            raise HTTPException(status_code=403, detail="Invalid API key")

    # Memory identity (Phase 3): resolve X-API-Key -> user_id. Unmapped or
    # missing keys resolve to "unknown" (no retrieval, no writeback). The
    # contextvar is task-scoped: visible to inline handlers and _chat_direct;
    # Job objects carry the identity into background execution.
    user_id = resolve_user_id(x_api_key)
    # Key threading (auth_todo.md Phase 2.2): store the caller's X-API-Key in
    # the request context so the LiteLLMClient can thread it through skill
    # execution (when AUTH_KEY_THREADING_ENABLED).
    set_current_context(RequestContext(user_id=user_id, source="web", api_key=x_api_key))

    intent = _detect_intent(body.text, body.intent)
    model = body.model or DEFAULT_CHAT_MODEL

    # Per-request memory switch (Phase 4): {"memory": {"enabled": false}}
    # disables retrieval for this request only.
    mem_on = not (
        isinstance(body.memory, dict) and body.memory.get("enabled") is False
    )
    # Per-request layered-injection budget hint (M5/Q8): chat clients may
    # scale 1500 → ~4000; absent/invalid → the lean default. Clamped in
    # interface.render_context (200..8000); pi/coding send no hint.
    mem_budget = None
    if isinstance(body.memory, dict):
        try:
            _b = body.memory.get("budget_tokens")
            if _b is not None:
                mem_budget = int(_b)
        except (TypeError, ValueError):
            mem_budget = None

    logger.info(
        "Chat request: intent=%s user_id=%s text=%s model=%s",
        intent, user_id, body.text[:100], model,
    )

    # --- Explicit memory commands (Phase 5 item 5) ---
    # "remember this" → learn_from_turn(source=direct_user, importance=high)
    # "forget that"   → targeted delete of matching memories
    if intent == "remember":
        return await _handle_remember(user_id, body.text, mem_on)
    if intent == "forget":
        return await _handle_forget(user_id, body.text, mem_on)

    # --- Direct chat (no tools) ---
    if intent == "chat":
        return await _chat_direct(body.text, model, memory_enabled=mem_on,
                                  memory_budget=mem_budget)

    # --- Siri chat with tool calling (async skill dispatch) ---
    if intent in ("siri-chat", "ask-siri"):
        intent = "siri-chat"

    # --- Listing intents (dispatch async — return job_id for polling) ---
    if intent == "list-demos":
        return _handle_list_demos(body.text)
    if intent == "list-presentations":
        return _handle_list_presentations(body.text)
    if intent == "list-images":
        return _handle_list_images(body.text)

    # --- New intent handlers (dispatch to skills/MCP) ---
    if intent == "update-presentation":
        return _handle_update_presentation(body.text)
    if intent == "find-demos":
        return _handle_find_demos(body.text)
    if intent == "research-brief":
        return _handle_research_brief(body.text)
    if intent == "media-generate":
        return await _handle_media_generate(body.text)

    # --- Async dispatch to skills (background thread — return job_id for polling) ---
    skill_name = _INTENT_SKILL_MAP.get(intent)
    if not skill_name:
        # Unknown intent — fall back to direct chat
        return await _chat_direct(body.text, model, memory_enabled=mem_on,
                                  memory_budget=mem_budget)

    # demo_workflow + the Phase 2 skills (business_analyst, content_writer,
    # marketing_strategy) expect 'prompt'; the others expect 'query'
    params = {"prompt": body.text} if skill_name in _PROMPT_INPUT_SKILLS else {"query": body.text}

    job = dispatch_job(
        skill_name,
        params=params,
        memory_enabled=mem_on,
    )
    jobs[job.job_id] = job

    logger.info("Job %s dispatched (async) for skill '%s'.", job.job_id, skill_name)

    return ChatResponse(
        speak=f"I've started processing your {intent.replace('-', ' ')} request. Please wait a moment.",
        display=f"Job {job.job_id} started for skill '{skill_name}'.",
        job_id=job.job_id,
        data={"model_alias": model, "skill": skill_name, "intent": intent},
    )


# ── Explicit memory commands (Phase 5 item 5) ─────────────────────────

async def _handle_remember(user_id: str, text: str, mem_on: bool) -> ChatResponse:
    """'remember this' → learn_from_turn(source=direct_user, importance=high).

    Non-fatal: writeback failures still return a ChatResponse.
    """
    if not mem_on:
        return ChatResponse(
            speak="Memory is disabled for this request, so I can't save that.",
            display="Memory is disabled for this request (memory.enabled=false).",
            data={"memory_command": "remember", "stored": False},
        )
    try:
        ids = await asyncio.to_thread(interface.remember_direct, user_id, text)
    except Exception as exc:  # noqa: BLE001 - non-fatal
        logger.warning("memory remember failed: %s — fix: check the memory "
                       "DB is reachable (docker logs skill-runner)", exc)
        ids = []
    if ids:
        logger.info("memory remember: user_id=%s stored=%s", user_id, ids)
        return ChatResponse(
            speak="Got it — I'll remember that.",
            display=f"Remembered: {text}",
            data={"memory_command": "remember", "stored": True, "memory_ids": ids},
        )
    return ChatResponse(
        speak="I couldn't save that right now.",
        display=(
            "Nothing was stored — memory writeback is unavailable, the user "
            "identity is unmapped, or no durable fact was found in that text."
        ),
        data={"memory_command": "remember", "stored": False},
    )


async def _handle_forget(user_id: str, text: str, mem_on: bool) -> ChatResponse:
    """'forget that' → targeted delete of matching memories (non-fatal)."""
    if not mem_on:
        return ChatResponse(
            speak="Memory is disabled for this request, so I can't forget that.",
            display="Memory is disabled for this request (memory.enabled=false).",
            data={"memory_command": "forget", "deleted": []},
        )
    # Strip the command phrasing to get the target description
    # ("forget that oat milk thing" → "oat milk thing").
    target = re.sub(
        r"^(?:please\s+)?forget\s+(?:that|this|it|everything|all)\b", "", text,
        flags=re.IGNORECASE,
    ).strip(" .,!?:")
    if not target:
        target = text.strip()
    try:
        deleted = await asyncio.to_thread(interface.forget_matching, user_id, target)
    except Exception as exc:  # noqa: BLE001 - non-fatal
        logger.warning("memory forget failed: %s — fix: check the memory DB "
                       "is reachable (docker logs skill-runner)", exc)
        deleted = []
    if deleted:
        texts = "; ".join(d["text"][:80] for d in deleted if d.get("text"))
        logger.info(
            "memory forget: user_id=%s deleted=%s",
            user_id, [d["id"] for d in deleted],
        )
        return ChatResponse(
            speak="Done — I've forgotten that.",
            display=f"Forgotten: {texts or '(matched memories)'}",
            data={"memory_command": "forget", "deleted": [d["id"] for d in deleted]},
        )
    return ChatResponse(
        speak="I didn't find a matching memory to forget.",
        display="No memory matched that description.",
        data={"memory_command": "forget", "deleted": []},
    )


async def _chat_direct(text: str, model: str, memory_enabled: bool = True,
                       memory_budget: Optional[int] = None) -> ChatResponse:
    """Simple direct chat via LiteLLM (no tool calling).

    Phase 4: long-term memory block is injected between the system prompt
    and the user message (ONE render path: ``interface.render_context``).
    M5: ``memory_budget`` is the per-request layered-injection hint
    (ChatRequest.memory.budget_tokens); None → the lean default (1500).
    Non-fatal: on error/timeout/flag-off/unknown user the block is empty and
    the chat proceeds normally (graceful degradation).
    """
    # Memory retrieval (Phase 4) — non-fatal, budgeted, instrumented.
    mem_block = ""
    mem_hits = 0
    mem_ms = 0
    user_id = "unknown"
    if memory_enabled:
        _ctx = get_current_context()
        user_id = _ctx.user_id if _ctx else USER_UNKNOWN
        t0 = time.time()
        try:
            mem_block = interface.render_context(
                user_id, text, budget_tokens=memory_budget
            )
            mem_hits = mem_block.count("- ") if mem_block else 0
        except Exception as exc:  # noqa: BLE001 — never take chat down
            logger.warning("memory context build failed: %s — fix: check "
                           "the memory DB is reachable; chat continues "
                           "without context", exc)
            mem_block = ""
        mem_ms = int((time.time() - t0) * 1000)
        logger.info(
            "memory: user_id=%s hits=%d chars=%d latency_ms=%d",
            user_id, mem_hits, len(mem_block), mem_ms,
        )

    client = LiteLLMClient()
    try:
        system_prompt = (
            "You are a helpful AI assistant optimised for voice and mobile delivery. "
            "Give SHORT, DIRECT answers. Use plain language suitable for spoken playback."
        )
        if mem_block:
            system_prompt = system_prompt + "\n\n" + mem_block
        # P1-3a C1 (chat side): per-request pre-user token estimate — the
        # total context weight a chat request carries BEFORE the user
        # message (system prompt + injected memory block). Metadata only
        # (counts; never text). Extends the memory-block instrumentation
        # above; feeds docs/harness/CONTEXT_BUDGET.md (C1 gate: measure →
        # scope, never guess).
        _pre_user_est = max(1, (len(system_prompt) + 3) // 4)
        logger.info(
            "context-budget: est_pre_user_tokens=%d system_chars=%d "
            "memory_chars=%d (est ceil(chars/4))",
            _pre_user_est, len(system_prompt) - len(mem_block),
            len(mem_block),
        )
        resp = await client.chat_completion(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            temperature=0.3,
            max_tokens=1024,
        )
        choice = resp.get("choices", [{}])[0]
        msg = choice.get("message", {})
        answer = (msg.get("content") or "").strip() or "I don't have enough information to answer that."

        # Phase 5 writeback — after a SUCCESSFUL response, extract + store
        # durable facts from this turn. Non-fatal (write failures never
        # break chat), budgeted (MEMORY_WRITEBACK_TIMEOUT_MS), policy-
        # filtered (secrets rejected, system/tool content stripped, mem0
        # extraction prompt enforces durable-facts-only). Gated by the
        # request-level memory switch (privacy: enabled=false means no
        # retrieval AND no writeback). Synchronous for v1 (plan §Phase 5.1).
        if memory_enabled:
            try:
                await asyncio.to_thread(
                    interface.learn_from_turn,
                    user_id,
                    [
                        {"role": "user", "content": text},
                        {"role": "assistant", "content": answer},
                    ],
                    source="chat",
                    run_id=_ctx.run_id if _ctx else None,
                )
            except Exception as exc:  # noqa: BLE001 — writeback must never break chat
                logger.warning("memory writeback failed: %s — fix: check "
                               "the memory DB is reachable; the turn is not "
                               "lost", exc)

        return ChatResponse(
            speak=_truncate_for_speak(answer),
            display=answer,
            data={"model_alias": model},
        )
    except Exception as exc:
        logger.error("Chat error: %s — fix: read the traceback above; check "
                     "the LLM gateway + memory DB", exc)
        return ChatResponse(
            speak="I encountered an error processing your request.",
            display=f"Error: {exc}",
            data={"error": str(exc)},
        )
    finally:
        await client.close()


# ---------------------------------------------------------------------------
# Skill discovery (GET /skills)
# ---------------------------------------------------------------------------
# Reads each skill's skill.yml manifest and returns name/description/inputs/
# channels/model_alias/max_runtime. This is the discovery surface for the
# mcp_skills gateway (list_skills) and any client that wants to enumerate
# available skills without importing 15 tool schemas.


def _skills_base_dirs() -> list[Path]:
    """Directories scanned for skill subfolders (container + dev).

    Container: main.py is baked at /app/main.py and skills are bind-mounted
    at /app/skills. Dev: main.py lives at <repo>/skills/runner/main.py, so
    the skills dir is the parent of the runner dir. Guard: in the container
    that parent.parent resolves to the filesystem root "/" — never scan it
    (GET /skills 500'd with PermissionError on /root/skill.yml: /root is
    700 root:root and the container runs as uid 1000, so os.stat raises
    EACCES — 2026-09-28 skill-runner discovery fix).
    """
    bases = [Path("/app/skills")]
    dev_base = Path(__file__).resolve().parent.parent
    if dev_base != Path("/") and dev_base not in bases:
        bases.append(dev_base)
    return bases


def _parse_skill_yml(path: Path) -> dict:
    """Parse a skill.yml manifest ({} on any failure)."""
    try:
        import yaml  # lazy: keeps module import fast; pyyaml is a direct dep

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001 - a bad manifest must not 500 the list
        logger.warning("Failed to parse %s: %s — fix: check the file's "
                       "format (the error above names the parse failure)",
                       path, exc)
        return {}


def _list_skills() -> list[SkillInfo]:
    """Enumerate available skills from their skill.yml manifests."""
    seen: set[str] = set()
    out: list[SkillInfo] = []
    for base in _skills_base_dirs():
        if not base.is_dir():
            continue
        try:
            entries = sorted(base.iterdir())
        except OSError:
            continue
        for skill_dir in entries:
            try:
                if not skill_dir.is_dir():
                    continue
                name = skill_dir.name
                if name in seen:
                    continue
                yml = skill_dir / "skill.yml"
                if not yml.is_file():
                    continue
            except OSError:
                # Unreadable dir (EACCES, e.g. /root as non-root): skip it —
                # a permission quirk must not 500 the whole discovery call.
                continue
            seen.add(name)
            data = _parse_skill_yml(yml)
            max_runtime = data.get("max_runtime")
            channels = data.get("channels")
            inputs = data.get("inputs")
            out.append(
                SkillInfo(
                    name=name,
                    description=data.get("description"),
                    version=(
                        str(data.get("version"))
                        if data.get("version") is not None
                        else None
                    ),
                    model_alias=data.get("model_alias") or None,
                    max_runtime=max_runtime if isinstance(max_runtime, int) else None,
                    channels=channels if isinstance(channels, list) else [],
                    inputs=inputs if isinstance(inputs, list) else [],
                )
            )
    return out


@app.get("/skills", response_model=SkillListResponse)
async def list_skills(x_api_key: Optional[str] = Header(None)) -> SkillListResponse:
    """
    List available skills (name, description, inputs, channels, model_alias).

    Auth: same inbound allow-list as /api/chat — enforced when
    SKILL_RUNNER_API_KEY is set (comma-separated keys); open when unset.
    This is the discovery endpoint backing the mcp_skills `list_skills` tool.
    """
    if SKILL_RUNNER_API_KEY:
        allowed = [k.strip() for k in SKILL_RUNNER_API_KEY.split(",") if k.strip()]
        if allowed and x_api_key not in allowed:
            raise HTTPException(status_code=403, detail="Invalid API key")
    skills = _list_skills()
    return SkillListResponse(skills=skills, count=len(skills))


# ---------------------------------------------------------------------------
# Duplicate-window guard (F1; see skills/harness_reflection/README.md)
# ---------------------------------------------------------------------------
# The 2026-11-08 deploy ran harness_reflection 9 times in one evening (8
# run-now test jobs + the scheduled run). For the skills listed below, a
# launch with identical params while a non-failed job from within the window
# is on record returns the EXISTING job instead of starting a duplicate.
# Failed/cancelled/interrupted jobs never block a retry.
_JOB_WINDOW_GUARDS: dict[str, float] = {
    "harness_reflection": 24.0,  # hours
}

_GUARD_BLOCKING_STATUSES = {
    JobStatus.pending,
    JobStatus.running,
    JobStatus.completed,
    JobStatus.awaiting_approval,
}


def _find_duplicate_job(skill: str, params: dict[str, Any]) -> Optional[Job]:
    """Return the most recent in-window, non-failed job for (skill, params).

    Checks the in-memory store, then the durable index (covers jobs created
    while this process was down). Best-effort: any DB error yields the
    in-memory result — the guard must never block job creation.
    """
    window_hours = _JOB_WINDOW_GUARDS.get(skill)
    if window_hours is None:
        return None
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
    best: Optional[Job] = None
    for job in jobs.values():
        if (
            job.skill == skill
            and job.params == params
            and job.created_at >= cutoff
            and job.status in _GUARD_BLOCKING_STATUSES
        ):
            if best is None or job.created_at > best.created_at:
                best = job
    if not _JOBS_DB_AVAILABLE:
        return best
    try:
        with _JOBS_DB_LOCK:
            conn = _jobs_db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT data FROM {_JOBS_TABLE} "
                        "WHERE skill = %s AND created_at >= %s "
                        "ORDER BY created_at DESC LIMIT 20",
                        (skill, cutoff),
                    )
                    rows = cur.fetchall()
            finally:
                conn.close()
        for (data,) in rows:
            try:
                cand = Job.model_validate_json(data)
            except Exception:  # noqa: BLE001 - skip corrupt rows
                continue
            if (
                cand.params == params
                and cand.status in _GUARD_BLOCKING_STATUSES
                and (best is None or cand.created_at > best.created_at)
            ):
                best = cand
    except Exception as exc:  # noqa: BLE001 - guard must never break launches
        logger.warning("Window-guard DB check failed (%s); allowing launch.", exc)
    return best


# ---------------------------------------------------------------------------
# Scheduled-run cooldown guard (proposal scheduled-job-cooldown-guard,
# 2026-12-06, applied 2026-12-10)
# ---------------------------------------------------------------------------
# Repeated identical scheduled runs stack up in the job log and bury
# genuine failures (evidence: litellm_health_check fired 22x between
# 16:30-18:15 on 2026-11-30 — ~1/3 of all job rows that week). Before
# the scheduler enqueueing a run, look up the most recent COMPLETED run
# of the same skill+params: if it finished within the per-skill cooldown
# window, the enqueue is skipped and a 'skipped-cooldown' job row is
# recorded with the id of the run it deferred to.
#
# Window resolution: per-skill override (env SCHEDULER_COOLDOWN_OVERRIDES,
# "skill=hours,skill2=hours") else the skill's own schedule interval
# (min gap between cron triggers, sampled) else no guard.
#
# Safety valves (all per the proposal):
#   - failed/cancelled/interrupted previous runs NEVER block (only
#     completed runs count toward the cooldown);
#   - a still-running previous run bypasses the cooldown (the duplicate
#     window guard above is what handles in-flight duplicates);
#   - manual invocations (run-now, trigger=manual) always bypass;
#   - ships OBSERVE-ONLY by default (SCHEDULER_COOLDOWN_MODE=observe):
#     a would-be skip is logged and annotated on the new job, but the
#     run still happens. Flip to "enforce" after a clean observation
#     week; "off" disables the guard entirely.

_COOLDOWN_MODE = os.environ.get("SCHEDULER_COOLDOWN_MODE", "observe").strip().lower()
_COOLDOWN_MODE_OBSERVE = _COOLDOWN_MODE not in ("enforce", "off")


def _cooldown_overrides() -> dict[str, float]:
    """Parse SCHEDULER_COOLDOWN_OVERRIDES ("skill=hours,skill2=hours")."""
    out: dict[str, float] = {}
    for part in os.environ.get("SCHEDULER_COOLDOWN_OVERRIDES", "").split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, _, v = part.partition("=")
        try:
            out[k.strip()] = float(v.strip())
        except ValueError:
            logger.warning("Ignoring malformed cooldown override %r — fix: "
                           "use the documented override format "
                           "(skill:hours)", part)
    # harness_reflection: 24h (mirrors its _JOB_WINDOW_GUARDS entry).
    out.setdefault("harness_reflection", 24.0)
    return out


def _cron_min_interval_hours(expression: Any) -> Optional[float]:
    """Smallest gap between consecutive cron triggers, in hours.

    Samples the next 40 triggers from now and takes the minimum delta —
    handles daily/weekly/monthly crons and DST-free UTC sampling well
    enough for a cooldown default.
    """
    try:
        now = datetime.now(timezone.utc)
        prev = expression.next_trigger(now)
        if prev is None:
            return None
        min_gap: Optional[float] = None
        for _ in range(40):
            nxt = expression.next_trigger(prev)
            if nxt is None:
                break
            gap_h = (nxt - prev).total_seconds() / 3600.0
            if min_gap is None or gap_h < min_gap:
                min_gap = gap_h
            prev = nxt
        return min_gap
    except Exception:  # noqa: BLE001 - guard must never break dispatch
        return None


def _cooldown_window_hours(skill: str, schedule_id: str) -> Optional[float]:
    """Cooldown window (hours) for a scheduled skill; None = no guard."""
    overrides = _cooldown_overrides()
    if skill in overrides:
        return overrides[skill]
    sched = scheduler._schedules.get(schedule_id)
    if sched is None or sched.expression is None:
        return None
    return _cron_min_interval_hours(sched.expression)


def _find_cooldown_done_job(
    skill: str, params: dict[str, Any], window_hours: float
) -> Optional[Job]:
    """Most recent COMPLETED job for (skill, params) within the window.

    Completed runs only — failed/cancelled/interrupted never block, and
    in-flight runs are the duplicate window guard's job, not this one.
    Best-effort: any DB error yields the in-memory result.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
    best: Optional[Job] = None
    for job in jobs.values():
        if (
            job.skill == skill
            and job.params == params
            and job.created_at >= cutoff
            and job.status == JobStatus.completed
        ):
            if best is None or job.created_at > best.created_at:
                best = job
    if not _JOBS_DB_AVAILABLE:
        return best
    try:
        with _JOBS_DB_LOCK:
            conn = _jobs_db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT data FROM {_JOBS_TABLE} "
                        "WHERE skill = %s AND created_at >= %s "
                        "ORDER BY created_at DESC LIMIT 20",
                        (skill, cutoff),
                    )
                    rows = cur.fetchall()
            finally:
                conn.close()
        for (data,) in rows:
            try:
                cand = Job.model_validate_json(data)
            except Exception:  # noqa: BLE001 - skip corrupt rows
                continue
            if (
                cand.params == params
                and cand.status == JobStatus.completed
                and (best is None or cand.created_at > best.created_at)
            ):
                best = cand
    except Exception as exc:  # noqa: BLE001 - guard must never block a run
        logger.warning("Cooldown-guard DB check failed (%s); allowing run.", exc)
    return best


def _record_cooldown_skip(
    skill: str,
    params: dict[str, Any],
    schedule_id: str,
    deferred_to: Job,
    window_hours: float,
    enforced: bool,
) -> None:
    """Record a cooldown skip as a 'skipped-cooldown' job row.

    In observe mode the row records what WOULD have been skipped (the
    run still happens); in enforce mode it replaces the run.
    """
    verb = "would-skip" if not enforced else "skipped-cooldown"
    job = Job(
        skill=skill,
        params=params,
        requester="scheduler",
        channel="scheduler",
        status=JobStatus.completed,
        completed_at=datetime.now(timezone.utc).isoformat(),
        summary=f"{verb}: deferred to job {deferred_to.job_id}",
    )
    job.add_log(
        f"Cooldown guard ({verb}): schedule '{schedule_id}' — most recent "
        f"completed run of '{skill}' is job {deferred_to.job_id} "
        f"(within the {window_hours:g}h cooldown window); "
        + ("run skipped, deferred to that job." if enforced
           else "OBSERVE mode — the run proceeds anyway.")
    )
    jobs[job.job_id] = job
    _persist_job(job)
    logger.info(
        "Cooldown guard %s for skill '%s' (schedule %s): deferred to job %s "
        "(window %.1fh, mode=%s).",
        verb, skill, schedule_id, deferred_to.job_id, window_hours,
        "enforce" if enforced else "observe",
    )


@app.post("/skills/{skill_name}")
async def launch_skill(skill_name: str, body: SkillLaunchRequest) -> SkillJobResponse:
    """
    Launch a skill job.

    - **skill_name**: The skill to execute (e.g. `deep_research`, `siri_ask`).
    - **body**: JSON with `params`, `requester`, `channel`, `dry_run`, `tool_bundle`, `model_alias`.
    """
    # Duplicate-window guard: return the existing job instead of a duplicate.
    _dup = _find_duplicate_job(skill_name, body.params)
    if _dup is not None:
        _dup.add_log(
            f"Duplicate launch suppressed by window guard; returning job {_dup.job_id}"
        )
        _persist_job(_dup)
        logger.info(
            "Job launch for skill '%s' suppressed by window guard (existing job %s).",
            skill_name,
            _dup.job_id,
        )
        return _job_to_response(_dup)

    # Memory identity (Phase 3): inherit the request context, else service.
    _ctx = get_current_context()
    job = Job(
        skill=skill_name,
        params=body.params,
        requester=body.requester,
        channel=body.channel,
        user_id=_ctx.user_id if _ctx else USER_SERVICE,
        run_id=_ctx.run_id if _ctx else uuid.uuid4().hex,
        dry_run=body.dry_run,
        tool_bundle=body.tool_bundle,
        model_alias=body.model_alias,
    )

    job.add_log(f"Job created for skill '{skill_name}'")
    if body.dry_run:
        job.add_log("Dry run mode enabled")

    # Approval gate: if the skill requires approval, pause here
    # In skeleton form, no skills require approval by default.
    # Phase 9 will add per-skill approval gate configuration.
    if skill_name in ("repo_maintenance",):
        job.status = JobStatus.awaiting_approval
        job.add_log("Awaiting approval gate")
        jobs[job.job_id] = job
        _persist_job(job)
        logger.info("Job %s awaiting approval.", job.job_id)
        return _job_to_response(job)

    # Execute (synchronously in skeleton; Phase 9 will add async background tasks)
    _execute_skill(job)
    jobs[job.job_id] = job

    logger.info("Job %s launched for skill '%s'.", job.job_id, skill_name)
    return _job_to_response(job)


@app.get("/skills/jobs/{job_id}")
@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str) -> SkillJobResponse:
    """Get the status of a skill job (also available at /api/jobs/{job_id})."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return _job_to_response(job)


@app.get("/skills/jobs/{job_id}/artifact")
async def get_job_artifact(job_id: str):
    """
    Retrieve the output artifact file for a completed skill job.

    Returns the file content with appropriate media type.
    """
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if not job.artifact_path:
        raise HTTPException(
            status_code=404, detail=f"Job {job_id} has no artifact"
        )

    artifact_file = Path(job.artifact_path)
    if not artifact_file.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"Artifact file not found: {artifact_file}",
        )

    content = artifact_file.read_bytes()

    # Determine media type
    ext = artifact_file.suffix.lower()
    media_types = {
        ".md": "text/markdown",
        ".txt": "text/plain",
        ".json": "application/json",
        ".html": "text/html",
        ".csv": "text/csv",
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }
    media_type = media_types.get(ext, "application/octet-stream")

    return Response(content=content, media_type=media_type)


@app.post("/skills/jobs/{job_id}/approve")
async def approve_job(job_id: str) -> SkillJobResponse:
    """Approve a job waiting at an approval gate and resume execution."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if job.status != JobStatus.awaiting_approval:
        raise HTTPException(
            status_code=400,
            detail=f"Job {job_id} is not awaiting approval (status: {job.status})",
        )

    job.add_log("Approval granted — resuming execution")
    _execute_skill(job)
    logger.info("Job %s approved and resumed.", job.job_id)
    return _job_to_response(job)


@app.post("/skills/jobs/{job_id}/cancel")
async def cancel_job(job_id: str) -> SkillJobResponse:
    """Cancel a pending or running job."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    terminal_states = {
        JobStatus.completed,
        JobStatus.failed,
        JobStatus.cancelled,
        JobStatus.interrupted,
    }
    if job.status in terminal_states:
        raise HTTPException(
            status_code=400,
            detail=f"Job {job_id} is already {job.status}",
        )

    job.status = JobStatus.cancelled
    job.completed_at = datetime.now(timezone.utc).isoformat()
    job.add_log("Job cancelled by requester")
    _persist_job(job)
    logger.info("Job %s cancelled.", job.job_id)
    return _job_to_response(job)


@app.post("/skills/jobs/{job_id}/checkpoint")
@app.post("/api/jobs/{job_id}/checkpoint")
async def record_job_checkpoint(
    job_id: str, body: JobCheckpointRequest
) -> SkillJobResponse:
    """Record a resumable checkpoint on a job (add-inflight-job-checkpoint).

    Long-running jobs (media/tab pipeline) write {task_id, stage, next_step,
    data} at each stage boundary. The checkpoint is stored on the job record
    and persisted to the durable index, so after a host reboot the job
    hydrates as `interrupted` with its checkpoint intact and the driver can
    resume from `checkpoint.next_step` instead of redoing the work.
    """
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    set_job_checkpoint(job, body.model_dump(), source="api")
    logger.info(
        "Job %s checkpoint recorded (stage=%s next_step=%s).",
        job_id,
        body.stage,
        body.next_step,
    )
    return _job_to_response(job)


@app.get("/api/jobs", response_model=JobListResponse)
async def list_jobs(
    status: Optional[str] = None, limit: int = 50
) -> JobListResponse:
    """List jobs from the durable index, newest first (in-memory fallback).

    The recovery path after a host reboot:
    `GET /api/jobs?status=interrupted` → each job carries its last
    `checkpoint` (task_id / stage / next_step) → resume from next_step.

    - `status`: optional filter (pending|running|completed|failed|
      awaiting_approval|cancelled|interrupted); 400 on an invalid value.
    - `limit`: clamped to 1..200 (default 50).
    """
    if status is not None and status not in JobStatus:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status filter: {status!r} (valid: {', '.join(JobStatus)})",
        )
    limit = max(1, min(int(limit), 200))

    # Durable index first (survives restarts); in-memory fallback keeps the
    # endpoint useful in dev / degraded mode (best-effort, never 500).
    if _JOBS_DB_AVAILABLE:
        try:
            with _JOBS_DB_LOCK:
                conn = _jobs_db_conn()
                try:
                    with conn.cursor() as cur:
                        if status is not None:
                            cur.execute(
                                f"SELECT data FROM {_JOBS_TABLE} "
                                f"WHERE status = %s ORDER BY updated_at DESC LIMIT %s;",
                                (status, limit),
                            )
                        else:
                            cur.execute(
                                f"SELECT data FROM {_JOBS_TABLE} "
                                f"ORDER BY updated_at DESC LIMIT %s;",
                                (limit,),
                            )
                        rows = cur.fetchall()
                finally:
                    conn.close()
            out: list[SkillJobResponse] = []
            for (data,) in rows:
                try:
                    out.append(_job_to_response(Job.model_validate_json(data)))
                except Exception:  # noqa: BLE001 - skip a corrupt row
                    continue
            return JobListResponse(count=len(out), jobs=out)
        except Exception as exc:  # noqa: BLE001 - degrade to in-memory
            logger.warning("Job list from MySQL failed, using in-memory: %s "
                           "— fix: check the MySQL DB is reachable; results "
                           "are in-memory only", exc)

    all_jobs = list(jobs.values())
    if status is not None:
        all_jobs = [j for j in all_jobs if j.status.value == status]
    all_jobs.sort(key=lambda j: j.created_at, reverse=True)
    return JobListResponse(
        count=len(all_jobs[:limit]), jobs=[_job_to_response(j) for j in all_jobs[:limit]]
    )


# ---------------------------------------------------------------------------
# Schedule dispatch helper
# ---------------------------------------------------------------------------


def _schedule_dispatch_fn(skill: str, params: dict[str, Any], meta: dict[str, Any]) -> None:
    """Callback used by SimpleScheduler to dispatch a scheduled job."""
    schedule_id = meta.get("schedule_id", "unknown")
    # Duplicate-window guard (same as launch_skill).
    _dup = _find_duplicate_job(skill, params)
    if _dup is not None:
        _dup.add_log(f"Scheduled dispatch suppressed by window guard; job {_dup.job_id} exists")
        _persist_job(_dup)
        logger.info(
            "Scheduled dispatch for skill '%s' (schedule %s) suppressed by window "
            "guard (existing job %s).",
            skill,
            schedule_id,
            _dup.job_id,
        )
        return

    # Cooldown guard (proposal scheduled-job-cooldown-guard, 2026-12-10):
    # a completed run of the same skill+params within the cooldown window
    # means this scheduled run is a restack, not new work. Manual runs
    # (run-now) always bypass; observe mode (default) records the
    # would-be skip and lets the run proceed.
    _manual = meta.get("trigger") == "manual" or bool(meta.get("run_now"))
    if not _manual and _COOLDOWN_MODE != "off":
        _window = _cooldown_window_hours(skill, schedule_id)
        if _window is not None and _window > 0:
            _done = _find_cooldown_done_job(skill, params, _window)
            if _done is not None:
                _enforced = _COOLDOWN_MODE == "enforce"
                _record_cooldown_skip(
                    skill, params, schedule_id, _done, _window, _enforced
                )
                if _enforced:
                    return
    job = Job(
        skill=skill,
        params=params,
        requester="scheduler",
        channel="scheduler",
    )
    job.add_log(f"Scheduled job from schedule '{schedule_id}'")
    _execute_skill(job)
    jobs[job.job_id] = job
    logger.info("Scheduled job %s launched for skill '%s' (schedule %s).", job.job_id, skill, schedule_id)


# ---------------------------------------------------------------------------
# Schedule Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/schedule", response_model=ScheduleListResponse)
def get_schedules() -> ScheduleListResponse:
    """
    List all scheduled jobs.

    Returns every schedule entry currently loaded in the scheduler.
    """
    entries = []
    for sched in scheduler._schedules.values():
        d = sched.to_dict()
        entries.append(ScheduleResponse(**d))
    return ScheduleListResponse(schedules=entries, total=len(entries))


@app.post("/api/schedule", status_code=201, response_model=ScheduleResponse)
def create_schedule(body: ScheduleCreateRequest) -> ScheduleResponse:
    """
    Create a new scheduled job.

    Body fields:
    - **name**: Human-readable name for the schedule.
    - **cron**: 5-field cron expression (minute hour day_of_month month day_of_week).
    - **skill**: Skill name to dispatch on schedule.
    - **params**: Dict of parameters to pass to the skill.
    - **enabled**: Whether the schedule is active (default True).
    - **timezone**: Timezone string (default "UTC").
    """
    sid = scheduler.add_schedule(
        name=body.name,
        cron=body.cron,
        skill=body.skill,
        params=body.params,
        enabled=body.enabled,
        tz=body.timezone,
    )
    sched = scheduler._schedules.get(sid)
    if sched is None:
        raise HTTPException(status_code=500, detail="Schedule was not created")
    d = sched.to_dict()
    return ScheduleResponse(**d)


@app.delete("/api/schedule/{schedule_id}", status_code=200)
def delete_schedule(schedule_id: str) -> dict[str, Any]:
    """
    Remove a scheduled job by ID.

    Returns ``{"deleted": true}`` on success, or 404 if the ID was not found.
    """
    found = scheduler.remove_schedule(schedule_id)
    if not found:
        raise HTTPException(
            status_code=404, detail=f"Schedule '{schedule_id}' not found"
        )
    return {"deleted": True, "schedule_id": schedule_id}


@app.post("/api/schedule/{schedule_id}/run-now", status_code=200)
def run_schedule_now(schedule_id: str) -> dict[str, Any]:
    """
    Trigger a scheduled job immediately, regardless of its cron schedule.

    Returns the job_id of the dispatched job.
    """
    sched = scheduler._schedules.get(schedule_id)
    if sched is None:
        raise HTTPException(
            status_code=404, detail=f"Schedule '{schedule_id}' not found"
        )
    if not sched.enabled:
        raise HTTPException(
            status_code=400, detail=f"Schedule '{schedule_id}' is disabled"
        )

    # Duplicate-window guard (same as launch_skill).
    _dup = _find_duplicate_job(sched.skill, sched.params)
    if _dup is not None:
        _dup.add_log(
            f"Run-now suppressed by window guard; returning job {_dup.job_id}"
        )
        _persist_job(_dup)
        logger.info(
            "Run-now for schedule '%s' suppressed by window guard (existing job %s).",
            schedule_id,
            _dup.job_id,
        )
        return {"job_id": _dup.job_id, "schedule_id": schedule_id, "duplicate": True}

    # Memory identity (Phase 3): run-now is a scheduler-style trigger —
    # the safe "service" principal (D10), not the calling user's.
    job = Job(
        skill=sched.skill,
        params=sched.params,
        requester="scheduler",
        channel="scheduler",
        user_id=USER_SERVICE,
    )
    job.add_log(f"Run-now trigger for schedule '{schedule_id}' ({sched.name})")
    # Record the manual run in scheduler state (last_run_at only —
    # next_run_at stays on the cron grid).
    scheduler.record_manual_run(schedule_id)
    _execute_skill(job)
    jobs[job.job_id] = job
    logger.info("Run-now job %s launched for schedule '%s'.", job.job_id, schedule_id)
    return {"job_id": job.job_id, "schedule_id": schedule_id}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _job_to_response(job: Job) -> SkillJobResponse:
    return SkillJobResponse(
        job_id=job.job_id,
        skill=job.skill,
        status=job.status.value,
        created_at=job.created_at,
        completed_at=job.completed_at,
        summary=job.summary,
        artifact_path=job.artifact_path,
        requester=job.requester,
        channel=job.channel,
        params=job.params,
        dry_run=job.dry_run,
        tool_bundle=job.tool_bundle,
        model_alias=job.model_alias,
        error=job.error,
        checkpoint=job.checkpoint,
        checkpoint_at=job.checkpoint_at,
    )


def set_job_checkpoint(
    job: Job, checkpoint: dict[str, Any], source: str = "api"
) -> Job:
    """Record a resumable checkpoint on a job and persist it write-through.

    The checkpoint is the job's "where I left off" marker (task ID, current
    stage, next resumable step, plus free-form `data`). It is stored on the
    job record itself, so it survives a host reboot via the durable index —
    on restart the job is hydrated as `interrupted` with its checkpoint
    intact, and the driver resumes from `checkpoint.next_step`.

    Lenient by design: allowed on any job status (a late checkpoint is
    harmless; the meaningful case is pending/running).
    """
    now = datetime.now(timezone.utc).isoformat()
    job.checkpoint = {
        "task_id": checkpoint.get("task_id"),
        "stage": checkpoint.get("stage"),
        "next_step": checkpoint.get("next_step"),
        "data": checkpoint.get("data") or {},
        "updated_at": now,
    }
    job.checkpoint_at = now
    job.add_log(
        f"Checkpoint ({source}): task_id={checkpoint.get('task_id')} "
        f"stage={checkpoint.get('stage')} next_step={checkpoint.get('next_step')}"
    )
    _persist_job(job)
    return job


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def main():
    import uvicorn

    logger.info("Starting Thor Skill Runner on %s:%d", APP_HOST, APP_PORT)
    logger.info("Artifact root: %s", ARTIFACT_ROOT)
    logger.info("Dry-run global mode: %s", DRY_RUN_MODE)
    logger.info("Log directory: %s", LOG_DIR)
    logger.info("MCP filesystem server: %s", MCP_SERVER_FILESYSTEM_URL)
    logger.info("MCP media server: %s", MCP_SERVER_MEDIA_URL)

    # Scheduler is managed by the FastAPI lifespan handler (see _startup / _shutdown).
    # uvicorn will invoke the lifespan on startup/shutdown automatically.

    uvicorn.run(
        "main:app",
        host=APP_HOST,
        port=APP_PORT,
        log_level="info",
    )


if __name__ == "__main__":
    main()
