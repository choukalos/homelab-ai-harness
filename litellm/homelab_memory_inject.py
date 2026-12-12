#!/usr/bin/env python3
"""Homelab LiteLLM portal memory injection (harness_todo P2-3 /
memory_todo.md Phase M5).

Loaded by the LiteLLM proxy via `litellm_settings.callbacks`:

    litellm_settings:
      callbacks:
        - homelab_memory_inject.memory_inject

`get_instance_fn` resolves the dotted entry against the config file's
directory (config at /app/config.yaml), so this file must be file-mounted
at /app/homelab_memory_inject.py in the proxy container (compose volume,
same pattern as homelab_guardrails.py). The entry must name an INSTANCE
(`memory_inject`), not the class.

WHAT IT DOES
------------
For chat-class clients, resolves the caller's identity (litellm has
already authenticated the virtual key by the time the callback runs —
server-validated identity ONLY) and injects the caller's layered memory
context — profile (~750 tok always-on) + project summary (M6 content
source) + top scoped memories, budget-capped (Q8) — as a leading
`<long_term_memory>` system message. The fetch is a plain HTTP call to
the skill-runner's `/api/memory/context`, which re-resolves the caller
from the runner API key server-side (the runner key in the identity map,
never a user-supplied id).

SAFEGUARDS (P2-3 checklist — all implemented)
---------------------------------------------
* Identity: explicit env map `MEMORY_INJECT_IDENTITIES` of
  `<litellm user_id or end_user_id>=<runner api key>`. Unknown identity,
  missing map, or empty map → NO injection (fail closed). Service keys
  are simply absent from the map.
* Scope: injection only for models in `MEMORY_INJECT_MODELS` (the
  chat-class allowlist). Empty allowlist → NO injection. Coding-agent
  surfaces (pi/coding models) stay skill-driven — never injected.
* Recursion guard: skips when the request ALREADY carries a
  `<long_term_memory>` marker (retry/streaming dedupe — the block is
  never injected twice), and skips non-chat call types. Dreamer /
  extraction traffic uses service keys or coding models, both excluded
  by the two rules above.
* Temp-chat: `metadata.temp_chat` truthy → skip (no derived-data
  retention for ephemeral sessions).
* Non-blocking: EVERY failure path (fetch error, timeout, malformed
  response, empty block) logs and returns None — a memory outage can
  never break a chat completion. The fetch runs in a worker thread
  (asyncio.to_thread): blocking urllib directly on the event loop
  would stall the whole proxy AND self-deadlock (the runner embeds
  the query via litellm — see the hook comment, 2026-12-12).
* Budget: `MEMORY_INJECT_BUDGET` tokens (default 4000 per Q8) passed to
  the runner as the per-client hint; the runner enforces the layered
  caps (profile 750 / project 1250 / memories remainder).

CONFIG (all env, proxy container — inert until set; safe defaults)
------------------------------------------------------------------
    MEMORY_INJECT_ENABLED=true        default false — module is inert
    MEMORY_INJECT_IDENTITIES=...      "u1=<runner-key-1>,u2=<runner-key-2>"
    MEMORY_INJECT_MODELS=...          chat-class model allowlist
    MEMORY_INJECT_BUDGET=4000         Q8 token budget
    MEMORY_SERVICE_URL=...            default http://skill-runner:8091
    MEMORY_SERVICE_KEY=...            (unused when identities are set —
                                      the runner key lives in the map)

Wiring is a MANUAL Step-B-class change (config + proxy restart) — Chuck
runs it, explicit ask only (memory_todo §4 Phase M5 Manual line).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger("homelab_memory_inject")

# litellm/uvicorn configure handlers only for their own namespaces, so a
# bare module logger falls to logging.lastResort — which emits WARNING+
# only. The INFO-level success receipt was being silently dropped
# (verified live 2026-12-12: injection worked — prompt_tokens 25 -> 1513 —
# but no "injected N chars" line ever reached docker logs, while
# homelab_guardrails, which logs solely at WARNING, showed fine). Attach
# our own handler (StreamHandler flushes per emit; stderr reaches docker
# logs) so the receipt is visible regardless of proxy logging config.
# Takes effect at the next litellm recreate (module is imported at start).
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False

try:  # proxy runtime has litellm; host unit tests run without it
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:  # host-side unit tests: pure functions only
    CustomLogger = object  # type: ignore[assignment, misc]

MARKER = "<long_term_memory>"
DEFAULT_BUDGET = 4000
DEFAULT_SERVICE_URL = "http://skill-runner:8091"
FETCH_TIMEOUT_S = 3.0
# Call types this callback may act on (chat completions only — embeddings,
# images, audio, and internal utility calls are never injected).
CHAT_CALL_TYPES = {"acompletion", "completion"}


def _csv(name: str) -> List[str]:
    return [p.strip() for p in os.environ.get(name, "").split(",") if p.strip()]


def _identity_map() -> Dict[str, str]:
    """`<litellm identity>=<runner api key>` pairs (fail-closed when empty)."""
    out: Dict[str, str] = {}
    for pair in _csv("MEMORY_INJECT_IDENTITIES"):
        if "=" in pair:
            ident, key = pair.split("=", 1)
            ident, key = ident.strip(), key.strip()
            if ident and key:
                out[ident] = key
    return out


def resolve_identity(user_api_key_dict: Any) -> Optional[str]:
    """Server-validated caller identity: end_user_id first, then user_id.

    litellm authenticates the virtual key BEFORE callbacks run, so these
    fields are trustworthy. Returns the identity string or None.
    """
    for attr in ("end_user_id", "user_id"):
        val = getattr(user_api_key_dict, attr, None)
        if val:
            return str(val)
    if isinstance(user_api_key_dict, dict):
        for key in ("end_user_id", "user_id"):
            val = user_api_key_dict.get(key)
            if val:
                return str(val)
    return None


def already_injected(messages: Any) -> bool:
    """Recursion guard: True when ANY message already carries the marker."""
    if not isinstance(messages, list):
        return False
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str) and MARKER in content:
            return True
        if isinstance(content, list):  # multimodal parts
            for part in content:
                if isinstance(part, dict) and MARKER in str(
                        part.get("text", "")):
                    return True
    return False


def should_inject(data: Any, call_type: Any,
                  user_api_key_dict: Any) -> Optional[str]:
    """Decision function: returns the runner API key to fetch with, or
    None to skip. Pure (env-driven) — unit-testable without litellm."""
    if os.environ.get("MEMORY_INJECT_ENABLED", "false").lower() != "true":
        return None
    if call_type not in CHAT_CALL_TYPES:
        return None
    if not isinstance(data, dict):
        return None
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        return None
    # Recursion guard — never inject twice (retries / streaming re-sends).
    if already_injected(messages):
        return None
    # Temp-chat exclusion — ephemeral sessions never accumulate memory.
    metadata = data.get("metadata")
    if isinstance(metadata, dict) and metadata.get("temp_chat"):
        return None
    # Chat-class model allowlist — coding surfaces stay skill-driven.
    model = str(data.get("model") or "")
    models = _csv("MEMORY_INJECT_MODELS")
    if not models or model not in models:
        return None
    # Identity map — unknown/service identities fail closed.
    ident = resolve_identity(user_api_key_dict)
    if not ident:
        return None
    return _identity_map().get(ident)


def fetch_context(runner_key: str, query: str,
                  budget_tokens: int) -> Optional[str]:
    """Blocking HTTP fetch of the caller's layered block from the runner.

    CALLERS MUST RUN THIS OFF THE EVENT LOOP (asyncio.to_thread) — see
    the hook comment: /api/memory/context calls back into litellm to
    embed the query, so a loop-blocking call self-deadlocks.
    """
    url = os.environ.get("MEMORY_SERVICE_URL", DEFAULT_SERVICE_URL).rstrip("/")
    url += "/api/memory/context"
    payload = json.dumps({
        "query": query, "budget_tokens": budget_tokens,
    }).encode()
    req = urllib.request.Request(
        url, data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "X-API-Key": runner_key},
    )
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        body = json.loads(resp.read().decode())
    block = body.get("block") or ""
    return block if block.strip() else None


def _last_user_query(messages: List[Any]) -> str:
    """Best-effort retrieval query: the last user message (text form)."""
    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            texts = [str(p.get("text", "")) for p in content
                     if isinstance(p, dict) and p.get("type") == "text"]
            joined = " ".join(t for t in texts if t.strip())
            if joined.strip():
                return " ".join(joined.split())
    return ""


class MemoryInjectGuard(CustomLogger):
    """Inject the caller's layered memory context into chat requests.

    This callback AUGMENTS requests (it never rejects), so every path
    returns None on skip/failure — memory outages are invisible to chat.
    """

    enforces_request_content = False  # augments; never rejects

    async def async_pre_call_hook(self, user_api_key_dict, cache, data,
                                  call_type):
        try:
            runner_key = should_inject(data, call_type, user_api_key_dict)
            if not runner_key:
                return None
            messages = data["messages"]
            query = _last_user_query(messages)
            budget = int(os.environ.get("MEMORY_INJECT_BUDGET",
                                        DEFAULT_BUDGET))
            # asyncio.to_thread is LOAD-BEARING, not polish: fetch_context
            # is blocking urllib, and /api/memory/context calls BACK into
            # litellm to embed the query — a direct call on the event loop
            # self-deadlocks (every live injection timed out 2026-12-12
            # 17:25/17:29 UTC while out-of-process dry runs succeeded in
            # 0.16 s) and stalls every concurrent proxy request for up to
            # FETCH_TIMEOUT_S. Off-loop, the loop stays free to serve the
            # runner's embedding call.
            block = await asyncio.to_thread(fetch_context, runner_key,
                                            query, budget)
            if not block:
                return None
            data["messages"] = [
                {"role": "system", "content": block},
            ] + list(messages)
            logger.info(
                "memory-inject: injected %d chars for identity=%s model=%s",
                len(block), resolve_identity(user_api_key_dict),
                data.get("model"))
        except Exception as exc:  # noqa: BLE001 - memory NEVER breaks chat
            logger.warning("memory-inject: skipped (error=%s)", exc)
        return None


memory_inject = MemoryInjectGuard()
