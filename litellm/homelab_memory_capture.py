"""homelab_memory_capture — LiteLLM callback that captures chat turns for
the personal-memory extraction pipeline (memory_todo Phase M6, G13).

What it does
------------
For chat-class requests from ENROLLED identities on allowlisted models,
capture the (user, assistant) turn and POST it to the skill-runner
capture endpoint (``POST /api/memory/capture``, user-key scoped) which
feeds ``interface.learn_from_turn`` — the same extraction pipeline the
``/api/memory/remember`` path uses. This is the "memory works with zero
client software" write path: a personal key chatting through the proxy
(e.g. the portal, Siri-backed chat) accrues durable memories with no
client-side integration.

Gating (all must pass; any failure = silent skip, never an error):
  1. ``MEMORY_CAPTURE_ENABLED=true`` (default false — inert until Chuck
     flips it; lands with the next litellm recreate).
  2. ``data`` is a dict with a non-empty ``messages`` list, and the
     request is NOT ``metadata.temp_chat``.
  3. Model allowlist: ``MEMORY_INJECT_MODELS`` (shared with injection —
     the chat-class surface list; env-var names are historical, the map
     is the identity→runner-key + chat-class allowlist pair).
  4. Enrollment (Chuck, 2026-12-12: v1 = CHUCK ONLY; dylan/guests are a
     later phase): ``end_user_id`` then ``user_id`` must (a) appear in
     ``MEMORY_CAPTURE_IDENTITIES`` — comma-separated identity NAMES,
     fail-closed when unset/empty — and (b) map to a runner key in
     ``MEMORY_INJECT_IDENTITIES`` (the shared map; keys live there so
     rotation stays a one-line change). Service/extraction keys are
     absent from both → capture traffic can never recurse into itself.
  5. No memory-echo guard: skip when a NON-SYSTEM request message or the
     assistant response contains ``<long_term_memory>`` (never recapture
     injected context or a model's echo of it). System messages are
     skipped on the request side on purpose: the inject hook prepends the
     memory block as a system message, and scanning it self-blocked
     capture on every enrolled turn (2026-12-12 activation incident).
  6. User opt-out: the last user message starting with ``/nosync``
     (case-insensitive) skips that turn — the "don't sync" command.
  7. Turn size: combined user+assistant text within
     ``MEMORY_CAPTURE_MIN_TURN_CHARS``..``MEMORY_CAPTURE_MAX_TURN_CHARS``
     (default 40..4000; oversized turns truncate to the max, matching
     the runner's remember cap).

Hooks
-----
* ``async_post_call_success_hook`` — non-streaming completions.
* ``async_post_call_streaming_iterator_hook`` — streaming completions:
  wraps the chunk iterator, yields every chunk UNCHANGED, accumulates
  delta content, and fires the capture only when the stream completed
  normally (a client disconnect mid-stream captures nothing — a partial
  answer is noise for extraction).

Transport is fire-and-forget on a worker thread (``asyncio.to_thread`` —
the blocking-fetch self-deadlock lesson from the inject module: the
proxy's event loop must stay free, especially because the runner's
extraction calls BACK into litellm). A capture failure logs a WARNING
and never affects the response.

Cost profile: one captured turn = one extraction LLM call on the runner
(matrix-coder per the 2026-12-12 A/B). The identity map + model
allowlist + enrollment allowlist + min-size gate + in-flight cap bound
the volume; the async writeback queue (G11 — bounded worker with
idle-time processing, Chuck's stated direction) remains a later phase.
NOTE (approved 2026-12-12): portal/Siri chats that ALSO offer an
explicit remember button are captured too — both write surfaces coexist
by design.

Unit-tested: ``tests/test_homelab_memory_capture.py`` (host-side,
standalone ``python3`` runner — no litellm import needed).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("homelab_memory_capture")

# Own flushing handler — litellm/uvicorn configure handlers only for
# their own namespaces; a bare module logger falls to lastResort
# (WARNING+ only) and the INFO receipts would be dropped (lesson
# recorded in homelab_memory_inject.py, 2026-12-12). Capture is built
# with the fix from day one.
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False

try:  # proxy runtime has litellm; host unit tests run without it
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:  # host-side unit tests: pure functions only
    CustomLogger = object  # type: ignore[assignment, misc]

DEFAULT_SERVICE_URL = "http://skill-runner:8091"
CAPTURE_PATH = "/api/memory/capture"
CAPTURE_TIMEOUT_S = 20.0          # runner extraction is synchronous
DEFAULT_MIN_TURN_CHARS = 40       # below this a turn is noise
DEFAULT_MAX_TURN_CHARS = 4000     # matches the runner's remember cap
MEMORY_MARKER = "<long_term_memory>"
NOSYNC_PREFIX = "/nosync"

# Live background tasks (fire-and-forget). Kept referenced so they are
# not garbage-collected mid-flight; drained via done-callbacks. Tests
# introspect via ``_pending_tasks()``.
_TASKS: set = set()


def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or "").strip() or default


def _enabled() -> bool:
    return _env("MEMORY_CAPTURE_ENABLED", "false").lower() == "true"


def _service_url() -> str:
    return _env("MEMORY_SERVICE_URL", DEFAULT_SERVICE_URL).rstrip("/")


def _min_chars() -> int:
    try:
        return max(0, int(_env("MEMORY_CAPTURE_MIN_TURN_CHARS", str(DEFAULT_MIN_TURN_CHARS))))
    except ValueError:
        return DEFAULT_MIN_TURN_CHARS


def _max_chars() -> int:
    try:
        return max(1, int(_env("MEMORY_CAPTURE_MAX_TURN_CHARS", str(DEFAULT_MAX_TURN_CHARS))))
    except ValueError:
        return DEFAULT_MAX_TURN_CHARS


DEFAULT_MAX_INFLIGHT = 2


def _max_inflight() -> int:
    try:
        return max(1, int(_env("MEMORY_CAPTURE_MAX_INFLIGHT", str(DEFAULT_MAX_INFLIGHT))))
    except ValueError:
        return DEFAULT_MAX_INFLIGHT


def _allowlist(name: str) -> List[str]:
    raw = _env(name, "")
    return [p.strip() for p in raw.split(",") if p.strip()]


def _identity_map() -> Dict[str, str]:
    """identity → runner key, from MEMORY_INJECT_IDENTITIES (shared map).

    Entries are ``identity=literal-key-value`` pairs (the inject module
    does not deref env-var names; rotate both lines together on key
    rotation). Malformed entries are skipped fail-closed.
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


def _capture_identities() -> set:
    """Enrollment allowlist: MEMORY_CAPTURE_IDENTITIES = comma-separated
    identity NAMES (no key values — keys resolve via the shared inject
    map, one rotation point). FAIL-CLOSED: unset/empty = nobody is
    captured, even with MEMORY_CAPTURE_ENABLED=true.
    """
    raw = _env("MEMORY_CAPTURE_IDENTITIES", "")
    return {p.strip() for p in raw.split(",") if p.strip()}


def resolve_identity(user_api_key_dict: Any) -> str:
    """end_user_id first, then user_id — same resolution as inject."""
    for attr in ("end_user_id", "user_id"):
        val = getattr(user_api_key_dict, attr, None)
        if val:
            return str(val)
    return ""


def _message_text(content: Any) -> str:
    """Text of a message content field (str only for v1; multimodal
    part-lists are skipped — captured as an empty turn)."""
    return content if isinstance(content, str) else ""


def _last_user_message(messages: List[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            return _message_text(msg.get("content"))
    return ""


def _has_memory_echo(messages: List[Any]) -> bool:
    """True when a NON-SYSTEM request message carries the memory marker.

    System messages are skipped on purpose: the inject hook prepends the
    ``<long_term_memory>`` block as a system message, and scanning it
    self-blocked capture on exactly the enrolled+allowlisted traffic it
    exists for (2026-12-12 activation incident: every turn rejected with
    reason=memory-echo). User-pasted markers in user/assistant roles are
    still caught (contamination guard); the hooks additionally check the
    ASSISTANT RESPONSE for echoed memory.
    """
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            continue
        if isinstance(msg, dict) and MEMORY_MARKER in _message_text(msg.get("content")):
            return True
    return False


def _assistant_text(response: Any) -> str:
    """Assistant text from a non-streaming ModelResponse (defensive)."""
    try:
        choices = getattr(response, "choices", None)
        if choices is None and isinstance(response, dict):
            choices = response.get("choices")
        if not choices:
            return ""
        message = getattr(choices[0], "message", None)
        if message is None and isinstance(choices[0], dict):
            message = choices[0].get("message")
        if message is None:
            return ""
        content = getattr(message, "content", None)
        if content is None and isinstance(message, dict):
            content = message.get("content")
        return _message_text(content)
    except Exception:  # noqa: BLE001 - a weird response shape never captures
        return ""


def _gate_check(data: Any, user_api_key_dict: Any) -> tuple[Optional[str], str]:
    """Gate chain → (runner key, rejection reason). reason == "" means allowed.

    Pure function of (request payload, litellm key auth) — unit-tested
    directly. Never raises. The reason string exists for observability:
    the hooks log it for allowlisted models so "why wasn't this turn
    captured?" is answerable from the proxy log alone.
    """
    try:
        if not _enabled():
            return None, "disabled"
        if not isinstance(data, dict):
            return None, "bad-data"
        messages = data.get("messages")
        if not isinstance(messages, list) or not messages:
            return None, "no-messages"
        meta = data.get("metadata")
        if isinstance(meta, dict) and meta.get("temp_chat"):
            return None, "temp-chat"
        model = str(data.get("model") or "")
        if model not in _allowlist("MEMORY_INJECT_MODELS"):
            return None, "model-not-allowlisted"
        ident = resolve_identity(user_api_key_dict)
        if not ident:
            return None, "identity-unresolved"
        if ident not in _capture_identities():
            return None, "identity-not-enrolled"  # enrollment allowlist — fail-closed when unset
        runner_key = _identity_map().get(ident)
        if not runner_key:
            return None, "no-runner-key"
        if _has_memory_echo(messages):
            return None, "memory-echo"
        user_text = _last_user_message(messages)
        if not user_text:
            return None, "no-user-text"
        if user_text.lstrip().lower().startswith(NOSYNC_PREFIX):
            return None, "nosync"  # per-turn opt-out
        return runner_key, ""
    except Exception:  # noqa: BLE001 - capture never breaks the proxy
        logger.warning("memory-capture: gate error (skipping)", exc_info=True)
        return None, "gate-error"


def _capture_target(data: Any, user_api_key_dict: Any) -> Optional[str]:
    """Gate chain → the runner key to capture with, or None (silent skip).

    Thin wrapper over _gate_check for callers that only need the key.
    Never raises.
    """
    return _gate_check(data, user_api_key_dict)[0]


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit]


def _post_capture(runner_key: str, user_text: str, assistant_text: str,
                  model: str, ident: str) -> None:
    """Blocking POST of the captured turn (runs on a worker thread).

    Body: ``{"messages": [{role:user}, {role:assistant}], "source":
    "litellm_capture", "model": ...}`` — the runner endpoint (M6,
    skill-runner side) resolves the caller from X-API-Key, applies the
    consent choke point (medical fail-closed), and feeds
    ``learn_from_turn``. Failures log a WARNING; never raises.
    """
    url = _service_url() + CAPTURE_PATH
    body = json.dumps({
        "messages": [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        ],
        "source": "litellm_capture",
        "model": model,
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-API-Key": runner_key},
    )
    try:
        with urllib.request.urlopen(req, timeout=CAPTURE_TIMEOUT_S) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        logger.info(
            "memory-capture: captured turn identity=%s model=%s stored=%s",
            ident, model, payload.get("stored", payload.get("captured", "?")),
        )
    except Exception as exc:  # noqa: BLE001 - degrade, never block
        logger.warning("memory-capture: capture failed identity=%s model=%s (error=%s)",
                       ident, model, exc)


def _schedule(runner_key: str, user_text: str, assistant_text: str,
              model: str, ident: str) -> None:
    """Fire-and-forget on a worker thread; bounded live-task set."""
    size = len(user_text) + len(assistant_text)
    if size < _min_chars():
        return  # noise turn — no extraction spend
    if len(_TASKS) >= _max_inflight():
        # v1 stopgap for bounded downstream concurrency (Chuck 2026-12-12:
        # "only run so many concurrent connections"). The dropped turn is
        # logged, not buffered — the real queue (G11: bounded worker +
        # idle-time processing) is the planned later phase.
        logger.warning("memory-capture: dropped turn (in-flight cap %d reached) identity=%s",
                       _max_inflight(), ident)
        return
    user_text = _truncate(user_text, _max_chars())
    assistant_text = _truncate(assistant_text, _max_chars())
    task = asyncio.create_task(
        asyncio.to_thread(_post_capture, runner_key, user_text,
                          assistant_text, model, ident)
    )
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _pending_tasks() -> tuple:
    """Live background tasks (tests drain these inside the loop)."""
    return tuple(_TASKS)


class MemoryCaptureGuard(CustomLogger):  # type: ignore[misc, valid-type]
    """CustomLogger capturing enrolled chat turns for memory extraction."""

    def __init__(self) -> None:
        super().__init__()
        self.enforces_request_content = False  # capture never edits the request

    # -- non-streaming ---------------------------------------------------
    async def async_post_call_success_hook(
        self, data: dict, user_api_key_dict: Any, response: Any
    ) -> Any:
        ident = ""
        try:
            model = str(data.get("model") or "") if isinstance(data, dict) else ""
            enrolled_model = bool(model) and model in _allowlist("MEMORY_INJECT_MODELS")
            runner_key, reason = _gate_check(data, user_api_key_dict)
            assistant_text = _assistant_text(response) if runner_key else ""
            if runner_key and MEMORY_MARKER in assistant_text:
                # The model echoed injected memory into its reply —
                # capturing it would bake the memory back into memory.
                runner_key, reason = None, "assistant-memory-echo"
            if enrolled_model:
                # Audit line for allowlisted (portal chat) models only —
                # agent/extraction traffic stays silent. One line per turn.
                logger.info("memory-capture: turn seen model=%s captured=%s%s",
                            model, bool(runner_key),
                            "" if runner_key else f" reason={reason}")
            if not runner_key:
                return response
            messages = data.get("messages") or []
            user_text = _last_user_message(messages)
            # Empty assistant text STILL captures: the user turn alone may
            # carry durable facts, and degenerate/empty model output must
            # not silently discard the turn (2026-12-12: gemma thinking
            # models can burn the whole token budget on the thinking
            # channel, leaving content=''). The runner validates.
            ident = resolve_identity(user_api_key_dict)
            _schedule(runner_key, user_text, assistant_text, model, ident)
        except Exception as exc:  # noqa: BLE001 - capture never breaks the proxy
            logger.warning("memory-capture: post-call hook error (identity=%s): %s",
                           ident, exc)
        return response

    # -- streaming -------------------------------------------------------
    async def async_post_call_streaming_iterator_hook(
        self, user_api_key_dict: Any, response: Any, request_data: dict
    ):
        runner_key = None
        ident = ""
        model = ""
        user_text = ""
        try:
            model = str((request_data or {}).get("model") or "") if isinstance(request_data, dict) else ""
            enrolled_model = bool(model) and model in _allowlist("MEMORY_INJECT_MODELS")
            runner_key, reason = _gate_check(request_data, user_api_key_dict)
            if enrolled_model:
                # Audit line, allowlisted models only (mirrors the
                # non-streaming hook).
                logger.info("memory-capture: stream seen model=%s captured=%s%s",
                            model, bool(runner_key),
                            "" if runner_key else f" reason={reason}")
            if runner_key:
                messages = (request_data or {}).get("messages") or []
                user_text = _last_user_message(messages)
                ident = resolve_identity(user_api_key_dict)
        except Exception:  # noqa: BLE001 - gate errors disable capture, nothing else
            runner_key = None

        chunks: List[str] = []
        completed = False
        try:
            async for item in response:
                # Accumulate delta text; yield the chunk UNCHANGED.
                try:
                    choices = getattr(item, "choices", None)
                    if choices is None and isinstance(item, dict):
                        choices = item.get("choices")
                    if choices:
                        delta = getattr(choices[0], "delta", None)
                        if delta is None and isinstance(choices[0], dict):
                            delta = choices[0].get("delta")
                        piece = getattr(delta, "content", None)
                        if piece is None and isinstance(delta, dict):
                            piece = delta.get("content")
                        if isinstance(piece, str) and piece:
                            chunks.append(piece)
                except Exception:  # noqa: BLE001 - odd chunk shape, keep streaming
                    pass
                yield item
            completed = True
        finally:
            # Only a normally-completed stream captures (a client
            # disconnect mid-stream leaves partial text = extraction
            # noise; GeneratorExit/CancelledError land here too, with
            # completed=False → no capture). Empty accumulated text still
            # captures — the user turn alone may carry durable facts
            # (mirrors the non-streaming hook). An echoed memory marker
            # in the response drops the turn (contamination guard).
            if runner_key and completed:
                text = "".join(chunks)
                if MEMORY_MARKER in text:
                    logger.info("memory-capture: stream dropped "
                                "(assistant-memory-echo) model=%s identity=%s",
                                model, ident)
                else:
                    try:
                        _schedule(runner_key, user_text, text, model, ident)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("memory-capture: streaming schedule error: %s", exc)


memory_capture = MemoryCaptureGuard()