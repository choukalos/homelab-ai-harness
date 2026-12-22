"""homelab_telemetry — LiteLLM callback for EXECUTION telemetry (P2-1).

What it does
------------
Captures execution EVENTS at the gateway (universal, server-side — the
Chuck 2026-12-12 decision: one callback covers pi + Siri + Dylan + guests
+ chat clients with zero client software) and POSTs them to the skill-
runner telemetry sink (``POST /api/traces/telemetry``, user-key scoped)
which appends to the ``telemetry.jsonl`` store (skills/runner/
execution_traces.py).

Same infra as the M6 memory-capture callback
(``litellm/homelab_memory_capture.py``) — SAME PATTERN, DIFFERENT
PAYLOAD (doc invariant):

  - M6 capture: conversation TEXT (user+assistant turns) →
    /api/memory/capture → memory extraction.
  - P2-1 telemetry: execution events (tool-call success/failure at the
    proxy edge, model-usage telemetry per identity, guard verdicts) →
    /api/traces/telemetry → KPI/observability.
  Different consumer, different sink — the two NEVER merge into the
  memory-extraction path.

PAYLOAD RULE (enforced in code, twice — here and in the runner sink):
counts, latency, model names, identity NAMES, verdicts. NEVER
conversation text, NEVER a prompt, NEVER a secret value. The event
builder below only ever reads metadata fields off the litellm response/
request objects; the runner's ``record_telemetry`` strips text keys
defensively on top.

Gating (all must pass; any failure = silent skip, never an error —
telemetry must never break a chat turn):
  1. ``TELEMETRY_ENABLED=true`` (default false — INERT until Chuck
     flips it; lands with the next litellm recreate).
  2. ``data`` is a dict with a non-empty ``messages`` list, and the
     request is NOT ``metadata.temp_chat``.
  3. Eval/benchmark exclusion (the flow-next lesson): requests tagged
     ``metadata.eval`` / ``metadata.benchmark``, or models matching
     ``TELEMETRY_EXCLUDE_MODELS`` (comma-separated names), are skipped.
  4. Model allowlist: ``TELEMETRY_MODELS`` — when SET, only those models
     report. Unset = all non-excluded models (usage telemetry is useful
     broadly; the exclusion list is the scoping tool).
  5. Identity resolution: ``end_user_id`` then ``user_id`` off
     ``user_api_key_dict``. When ``TELEMETRY_IDENTITIES`` (comma-
     separated NAMES) is set it acts as an allowlist (fail-closed:
     nobody outside it reports); unset = report for every resolved
     identity EXCEPT service-class ones (``TELEMETRY_SKIP_IDENTITIES``,
     default "service,unknown" — extraction/traffic that would recurse).
  6. Runner key: resolved from the SHARED identity map
     (``MEMORY_INJECT_IDENTITIES``, ``identity=key`` pairs — the same
     one rotation point as inject/capture). Identities without a mapped
     key are skipped (no shared service key is ever used — the sink is
     a user-scoped route). 2026-12-13 fix: the original draft read the
     literal key off ``user_api_key_dict.api_key``, but the proxy auth
     object does NOT carry it post-auth — every POST went out keyless
     and the runner 403'd (caught in the first live activation check).
     Mirror the proven capture-callback resolution instead.

Transport: fire-and-forget on ``asyncio.to_thread`` (the
blocking-fetch self-deadlock lesson — keep the proxy event loop free),
bounded live-task set with done-callbacks, in-flight cap.

Hooks:
  * ``async_post_call_success_hook`` — non-streaming completions: one
    ``model_usage`` event per call (tokens + latency when available).
  * ``async_post_call_streaming_iterator_hook`` — wraps the chunk
    iterator, yields every chunk UNCHANGED, fires one ``model_usage``
    event only on a normally-completed stream (a client disconnect
    mid-stream is not a telemetry data point).
  * ``async_post_call_failure_hook`` (when the proxy version provides
    it) — a ``guard_verdict``-class error event with the error CLASS
    name only (never the error body text).

Logging: the module attaches its own flushing StreamHandler (litellm
configures handlers only for its own namespaces — the lesson recorded
in the inject/capture modules, 2026-12-12).

Unit-tested: ``tests/test_homelab_telemetry.py`` (host-side, standalone
``python3`` runner — no litellm import needed).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("homelab_telemetry")

# Own flushing handler (litellm only configures its own namespaces).
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False

try:  # proxy runtime has litellm; host unit tests run without it
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:  # host-side unit tests: pure functions only
    CustomLogger = object  # type: ignore[assignment, misc]

DEFAULT_SERVICE_URL = "http://skill-runner:8091"
TELEMETRY_PATH = "/api/traces/telemetry"
TELEMETRY_TIMEOUT_S = 10.0
DEFAULT_MAX_INFLIGHT = 4

_SKIP_IDENTITIES_DEFAULT = "service,unknown"

# Live background tasks (fire-and-forget). Kept referenced so they are
# not garbage-collected mid-flight; drained via done-callbacks. Tests
# introspect via ``_pending_tasks()``.
_TASKS: set = set()


def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or "").strip() or default


def _enabled() -> bool:
    return _env("TELEMETRY_ENABLED", "false").lower() == "true"


def _service_url() -> str:
    return _env("TELEMETRY_SERVICE_URL", DEFAULT_SERVICE_URL).rstrip("/")


def _max_inflight() -> int:
    try:
        return max(1, int(_env("TELEMETRY_MAX_INFLIGHT", str(DEFAULT_MAX_INFLIGHT))))
    except ValueError:
        return DEFAULT_MAX_INFLIGHT


def _allowlist(name: str) -> List[str]:
    raw = _env(name, "")
    return [p.strip() for p in raw.split(",") if p.strip()]


def _exclude_models() -> List[str]:
    return _allowlist("TELEMETRY_EXCLUDE_MODELS")


def _skip_identities() -> set:
    raw = _env("TELEMETRY_SKIP_IDENTITIES", _SKIP_IDENTITIES_DEFAULT)
    return {p.strip().lower() for p in raw.split(",") if p.strip()}


def resolve_identity(user_api_key_dict: Any) -> str:
    """end_user_id first, then user_id — same resolution as capture."""
    for attr in ("end_user_id", "user_id"):
        val = getattr(user_api_key_dict, attr, None)
        if val:
            return str(val)
    return ""


def _identity_map() -> Dict[str, str]:
    """identity → runner key, from MEMORY_INJECT_IDENTITIES (shared map).

    Same helper + format as the capture callback: entries are
    ``identity=literal-key-value`` pairs (rotate together with
    inject/capture on key rotation). Malformed entries are skipped
    fail-closed. Never log the values.
    """
    out: Dict[str, str] = {}
    for part in _env("MEMORY_INJECT_IDENTITIES", "").split(","):
        part = part.strip()
        if "=" not in part:
            continue
        ident, _, key = part.partition("=")
        ident, key = ident.strip(), key.strip()
        if ident and key:
            out[ident] = key
    return out


def _usage_fields(response: Any) -> Dict[str, Any]:
    """Token/latency metadata off a ModelResponse (defensive; metadata
    only — this function never touches message content)."""
    out: Dict[str, Any] = {}
    try:
        usage = getattr(response, "usage", None)
        if usage is None and isinstance(response, dict):
            usage = response.get("usage")
        if usage is not None:
            pt = getattr(usage, "prompt_tokens", None)
            if pt is None and isinstance(usage, dict):
                pt = usage.get("prompt_tokens")
            ct = getattr(usage, "completion_tokens", None)
            if ct is None and isinstance(usage, dict):
                ct = usage.get("completion_tokens")
            if isinstance(pt, int):
                out["prompt_tokens"] = pt
            if isinstance(ct, int):
                out["completion_tokens"] = ct
    except Exception:  # noqa: BLE001 - odd shapes never break telemetry
        pass
    return out


def _gate_check(data: Any, user_api_key_dict: Any) -> tuple[Optional[str], str, str]:
    """Gate chain → (runner key, model, rejection reason). reason=="" =
    allowed. Pure function — unit-tested directly. Never raises."""
    try:
        if not _enabled():
            return None, "", "disabled"
        if not isinstance(data, dict):
            return None, "", "bad-data"
        messages = data.get("messages")
        if not isinstance(messages, list) or not messages:
            return None, "", "no-messages"
        meta = data.get("metadata")
        if isinstance(meta, dict) and (meta.get("temp_chat")
                                       or meta.get("eval")
                                       or meta.get("benchmark")):
            return None, "", "excluded-metadata"
        model = str(data.get("model") or "")
        if not model:
            return None, "", "no-model"
        if model in _exclude_models():
            return None, "", "model-excluded"
        allow = _allowlist("TELEMETRY_MODELS")
        if allow and model not in allow:
            return None, "", "model-not-allowlisted"
        ident = resolve_identity(user_api_key_dict)
        if not ident:
            return None, model, "identity-unresolved"
        allowlist = _allowlist("TELEMETRY_IDENTITIES")
        if allowlist:
            if ident not in allowlist:
                return None, model, "identity-not-enrolled"
        elif ident.lower() in _skip_identities():
            return None, model, "identity-skipped"
        runner_key = _identity_map().get(ident)
        if not runner_key:
            return None, model, "no-runner-key"
        return runner_key, model, ""
    except Exception:  # noqa: BLE001 - telemetry never breaks the proxy
        logger.warning("telemetry: gate error (skipping)", exc_info=True)
        return None, "", "gate-error"


def _telemetry_target(data: Any, user_api_key_dict: Any) -> Optional[tuple]:
    """(runner key, model) when the event may be reported, else None."""
    key, model, reason = _gate_check(data, user_api_key_dict)
    return (key, model) if key else None


def _post_telemetry(runner_key: str, event: Dict[str, Any]) -> None:
    """Blocking POST of ONE sanitised event (runs on a worker thread).

    Body: the event dict itself (kind/event/model/identity/tool/ok/
    latency_ms/tokens). The runner's record_telemetry strips any text
    key defensively. Failures log a WARNING; never raises.
    """
    url = _service_url() + TELEMETRY_PATH
    body = json.dumps(event).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": runner_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=TELEMETRY_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        logger.info("telemetry: stored event=%s model=%s ok=%s",
                    event.get("event"), event.get("model"),
                    payload.get("ok", "?"))
    except Exception as exc:  # noqa: BLE001 - degrade, never block
        logger.warning("telemetry: post failed event=%s model=%s (error=%s)",
                       event.get("event"), event.get("model"), exc)


def _schedule(runner_key: str, event: Dict[str, Any]) -> None:
    """Fire-and-forget on a worker thread; bounded live-task set."""
    if len(_TASKS) >= _max_inflight():
        logger.warning("telemetry: dropped event (in-flight cap %d reached) event=%s",
                       _max_inflight(), event.get("event"))
        return
    task = asyncio.create_task(asyncio.to_thread(_post_telemetry, runner_key, event))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def build_usage_event(model: str, ident: str, response: Any,
                      started_mono: Optional[float] = None) -> Dict[str, Any]:
    """Build the ``model_usage`` event — METADATA ONLY (payload rule)."""
    event: Dict[str, Any] = {
        "kind": "telemetry",
        "event": "model_usage",
        "model": str(model or "")[:200],
        "identity": str(ident or "")[:120],
        "ok": True,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
    }
    event.update(_usage_fields(response))
    if started_mono is not None:
        try:
            event["latency_ms"] = max(0, int((time.monotonic() - started_mono) * 1000))
        except Exception:  # noqa: BLE001
            pass
    return event


def build_error_event(model: str, ident: str, exc: Any) -> Dict[str, Any]:
    """Build an error event: the exception CLASS NAME only — never the
    error body (which can carry request/response text)."""
    return {
        "kind": "telemetry",
        "event": "guard_verdict",
        "model": str(model or "")[:200],
        "identity": str(ident or "")[:120],
        "ok": False,
        "tool": type(exc).__name__[:120] if exc is not None else "error",
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
    }


def _pending_tasks() -> tuple:
    """Live background tasks (tests drain these inside the loop)."""
    return tuple(_TASKS)


class HomelabTelemetry(CustomLogger):  # type: ignore[misc, valid-type]
    """CustomLogger capturing execution telemetry (P2-1). Never edits
    the request or the response."""

    def __init__(self) -> None:
        super().__init__()
        self.enforces_request_content = False

    # -- non-streaming ---------------------------------------------------
    async def async_post_call_success_hook(
        self, data: dict, user_api_key_dict: Any, response: Any
    ) -> Any:
        ident = ""
        try:
            target = _telemetry_target(data, user_api_key_dict)
            if not target:
                return response
            runner_key, model = target
            ident = resolve_identity(user_api_key_dict)
            event = build_usage_event(model, ident, response,
                                      started_mono=_started_mono(data))
            _schedule(runner_key, event)
        except Exception as exc:  # noqa: BLE001 - telemetry never breaks
            logger.warning("telemetry: post-call hook error (identity=%s): %s",
                           ident, exc)
        return response

    # -- streaming -------------------------------------------------------
    async def async_post_call_streaming_iterator_hook(
        self, user_api_key_dict: Any, response: Any, request_data: dict
    ):
        runner_key = None
        ident = ""
        model = ""
        try:
            target = _telemetry_target(request_data, user_api_key_dict)
            if target:
                runner_key, model = target
                ident = resolve_identity(user_api_key_dict)
        except Exception:  # noqa: BLE001 - gate errors disable telemetry
            runner_key = None

        completed = False
        try:
            async for item in response:
                yield item  # chunks pass through UNCHANGED
            completed = True
        finally:
            # Only a normally-completed stream reports (a client
            # disconnect is not a telemetry data point).
            if runner_key and completed:
                try:
                    usage = _stream_usage(response)
                    event = build_usage_event(model, ident, usage)
                    _schedule(runner_key, event)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("telemetry: streaming schedule error: %s", exc)

    # -- failure hook (optional in the proxy build) ----------------------
    async def async_post_call_failure_hook(
        self, request_data: dict, original_exception: Exception,
        user_api_key_dict: Any, traceback_str: Optional[str] = None
    ) -> None:
        # LiteLLM v1.104 passes traceback_str by keyword. Accept it, but
        # never log or include it: telemetry carries error class names only.
        del traceback_str
        try:
            target = _telemetry_target(request_data, user_api_key_dict)
            if not target:
                return
            runner_key, model = target
            ident = resolve_identity(user_api_key_dict)
            event = build_error_event(model, ident, original_exception)
            _schedule(runner_key, event)
        except Exception as exc:  # noqa: BLE001
            logger.warning("telemetry: failure hook error: %s", exc)


def _started_mono(data: Any) -> Optional[float]:
    """Per-request start timestamp for latency (set by the caller via
    ``async_pre_call_hook`` when available; None otherwise)."""
    meta = data.get("metadata") if isinstance(data, dict) else None
    val = meta.get("_telemetry_start") if isinstance(meta, dict) else None
    return val if isinstance(val, (int, float)) else None


def _stream_usage(response: Any) -> Any:
    """Pull a usage object off the final stream state if present."""
    try:
        return getattr(response, "usage", None) or {}
    except Exception:  # noqa: BLE001
        return {}


telemetry = HomelabTelemetry()
