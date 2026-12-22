#!/usr/bin/env python3
"""Homelab LiteLLM proxy guardrails — CF-524 budget + request normalization.

Loaded by the LiteLLM proxy (v1.104.0) via `litellm_settings.callbacks`:

    litellm_settings:
      callbacks:
        - prometheus
        - homelab_guardrails.cf_guard
        - homelab_guardrails.reasoning_guard

`get_instance_fn` resolves the dotted entry against the config file's
directory: config is mounted at /app/config.yaml, so this file must be
mounted at /app/homelab_guardrails.py (compose.ai-core.yml volume).
The entry must name an INSTANCE (`cf_guard`), not the class.

Why this exists
---------------
llm.choukalos.com sits behind Cloudflare, whose origin read timeout is
120 s (non-Enterprise zone — not configurable; see
proposals/archive/2026-11-19-tier1-cloudflare-524-read-timeout.md).
The timeout applies to the gap between bytes, so a turn whose first
byte takes >120 s gets a 524 and the connection dies. Two request
shapes blow the budget:

  1. More than 5 images in one chat completion — the vision prefill
     alone takes >120 s. Worse: the images persist in the conversation
     context, so EVERY subsequent turn of that session re-sends them
     and 524s too. The session is poisoned until it is restarted —
     "any command/action" returns 524.
  2. A total image payload large enough that even <=5 images prefill
     >120 s (several multi-MB photos base64'd into the body).

This guardrail rejects both with a clean 400 BEFORE the request reaches
any model. A 400 is actionable (the agent splits into <=5-image batches
or uses the mcp_vision tools, which batch at <=5 per model call and
reach the model on Docker-internal, bypassing Cloudflare) and leaves
the session's connection alive; a 524 does neither.

Model-agnostic by design: the cap is on the REQUEST, not the model —
it holds for every vision model in the harness (matrix-coder,
studio-inkling-mini, matrix-copywriter, any future VLM). 5 is the
conservative minimum of the per-model probed caps (video-analyze
SKILL.md, probed 2026-08-27: "matrix-coder accepts at most 5 images
per request").

The matching half of the 524 fix is the per-deployment `timeout: 110`
in config.yml: any remaining turn that runs >110 s gets a clean proxy
error instead of a CF 524 at 120 s.

Second guardrail — reasoning_effort normalization (2026-12-05,
proposals/2026-12-05-tier1-litellm-reasoning-effort-normalize.md):

The vLLM serving Qwen3.6-27B on matrix ("qwen38-27b", behind the
proxy as matrix-coder / matrix-coder-fast) runs a Qwen4 chat template
whose reasoning-effort vocabulary is none / low / high / xhigh — it
rejects `medium` and `minimal` with a 400 ("unsupported Qwen4
reasoning_effort"), and the literal `off` fails even earlier at vLLM's
request deserializer (probed 2026-12-05, direct against matrix:8000).
Clients that send `medium` (the common default) got a hard 400 — and,
worse, the router fallback silently answered from studio-inkling-mini,
so the session ran on the WRONG model without anyone noticing.

`reasoning_guard` rewrites the known-bad values before the request
leaves the proxy: medium→high, minimal→low, off→none. Everything else
(none/low/high/xhigh, or no reasoning_effort at all) passes through
untouched. The environment scope is a compatibility list, not proof that
another backend speaks the Qwen/vLLM vocabulary. The staged matrix-main /
matrix-main-fast scope requires a Basalt reasoning_effort probe before
apply; legacy aliases can be explicitly scoped during a full rollback.
OMLX/Ollama backends accept other vocabularies and are left alone.

Invariants:
  - mcp_vision's VISION_MAX_IMAGES must stay <= HOMELAB_MAX_IMAGES_PER_REQUEST
    (its internal calls go through this proxy too, on Docker-internal).
  - The counting/normalizing logic lives in pure functions
    (_count_image_parts, _payload_bytes, _rejection_message,
    _normalize_reasoning_effort) with no litellm imports, so it is
    unit-testable on the host (tests/test_homelab_guardrails.py).
"""

from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger("litellm_guardrails")

# -- Policy knobs (env-overridable; compose can pin them explicitly) -------
# 5 images: the conservative min of the per-model probed caps, and the
# batch size mcp_vision already uses. A 5-image turn stays under the
# 120 s CF budget; 6+ does not.
MAX_IMAGES: int = int(os.environ.get("HOMELAB_MAX_IMAGES_PER_REQUEST", "5"))
# 15 MB total base64-decoded image payload in the request body: ~5 x 3 MB
# photos or ~15 x 1 MB 640px frames. Above this, prefill can exceed 120 s
# even within the image-count cap.
MAX_IMAGE_PAYLOAD_BYTES: int = int(
    os.environ.get("HOMELAB_MAX_IMAGE_PAYLOAD_BYTES", str(15 * 1024 * 1024)))
# Model names (as the client knows them — the config model_name, not the
# upstream id) whose deployments run on matrix's vLLM with the Qwen4
# chat template. Only these get reasoning_effort normalization; the
# OMLX (studio-*) and Ollama (matrix-copywriter, *) backends accept
# other vocabularies and are left untouched.
QWEN_VLLM_MODELS: frozenset = frozenset(
    m.strip() for m in os.environ.get(
        "HOMELAB_QWEN_VLLM_MODELS",
        "matrix-main,matrix-main-fast").split(",") if m.strip())
# Reasoning-effort values the Qwen4 template + vLLM deserializer accept
# (probed 2026-12-05: none/low/high/xhigh → 200; medium/minimal → 400
# template error; "off" → 400 deserializer error). Anything the client
# sends that maps onto one of the known-bad values gets rewritten.
QWEN_EFFORT_REMAP: dict = {"medium": "high", "minimal": "low", "off": "none"}
# Deployments whose litellm_params disable thinking via
# extra_body.chat_template_kwargs.enable_thinking=false. Upstream REJECTS
# ANY reasoning_effort there ("conflicting Qwen4 thinking settings", probed
# 2026-12-05 — even high/low); only "none" (or omitting it) is accepted.
# So for these, every effort value normalizes to "none" — which matches
# the deployment's semantics anyway (thinking off).
QWEN_THINKING_OFF_MODELS: frozenset = frozenset(
    m.strip() for m in os.environ.get(
        "HOMELAB_QWEN_THINKING_OFF_MODELS",
        "matrix-main-fast").split(",") if m.strip())

_IMAGE_PART_TYPES = frozenset({"image_url", "input_image", "image"})
_DATA_URL_RE = re.compile(r"^data:[^;]*;base64,(.+)$", re.S)


# ---------------------------------------------------------------------------
# Pure counting logic (no litellm imports — host-testable)
# ---------------------------------------------------------------------------

def _image_url_of(part: dict) -> str | None:
    """Extract the image URL from a content part, any wire format."""
    ptype = part.get("type")
    if ptype == "image_url":  # OpenAI chat completions
        iu = part.get("image_url")
        if isinstance(iu, dict):
            return iu.get("url")
        return iu if isinstance(iu, str) else None
    if ptype == "input_image":  # OpenAI Responses API
        iu = part.get("image_url")
        if isinstance(iu, str):
            return iu
        return iu.get("url") if isinstance(iu, dict) else None
    if ptype == "image":  # Anthropic-style
        src = part.get("source")
        if isinstance(src, dict):
            if src.get("type") == "base64" and isinstance(src.get("data"), str):
                return f"data:image/png;base64,{src['data']}"
            if src.get("type") == "url":
                return src.get("url")
    return None


def _payload_bytes(url: str | None) -> int:
    """Decoded bytes for a data URL — exact for well-formed base64
    (padding '=' stripped before the 3/4 conversion), 0 for http(s)
    URLs (the payload is not in the body; the model host fetches it,
    so such images only count toward the image-count cap)."""
    if not isinstance(url, str):
        return 0
    m = _DATA_URL_RE.match(url)
    if not m:
        return 0
    return (len(m.group(1).rstrip("=")) * 3) // 4


def _count_image_parts(messages) -> tuple[int, int]:
    """Count image content parts + their data-URL payload bytes.

    Counts across ALL messages, not just the newest turn: the model
    re-prefills the whole conversation every turn, so the 120 s budget
    is spent on every image in the context — which is exactly why an
    oversized turn poisons the session.
    """
    n_images = 0
    n_bytes = 0
    if not isinstance(messages, list):
        return n_images, n_bytes
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") not in _IMAGE_PART_TYPES:
                continue
            n_images += 1
            n_bytes += _payload_bytes(_image_url_of(part))
    return n_images, n_bytes


def _normalize_reasoning_effort(value, thinking_off: bool = False) -> str | None:
    """Map a reasoning_effort to what the matrix vLLM (Qwen4 template)
    accepts, or None when no rewrite is needed.

    thinking_off deployments (enable_thinking=false via extra_body):
    ANY effort value conflicts upstream — everything normalizes to
    "none" (which the template accepts and which matches the deployment's
    thinking-off semantics).

    Thinking-on deployments: known-bad values remap per QWEN_EFFORT_REMAP
    (medium→high, minimal→low, off→none); supported values
    (none/low/high/xhigh), unknown values, and non-strings pass through
    untouched so a genuinely new upstream vocabulary is never silently
    altered.
    """
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    if thinking_off:
        return None if v == "none" else "none"
    return QWEN_EFFORT_REMAP.get(v)


def _rejection_message(n_images: int, n_bytes: int) -> str | None:
    """Build the 400 message for an oversized request, else None."""
    if n_images > MAX_IMAGES:
        return (
            f"Request rejected by homelab guardrail: {n_images} images in one "
            f"chat completion exceeds the {MAX_IMAGES}-image limit. "
            f"llm.choukalos.com sits behind Cloudflare's 120 s origin read "
            f"timeout (not configurable); a >{MAX_IMAGES}-image turn 524s, and "
            f"the images stay in the conversation context so EVERY later turn "
            f"of this session 524s too. Fix: analyze in batches of "
            f"<= {MAX_IMAGES} images, or use the mcp_vision tools "
            f"(vision_analyze_image / vision_analyze_video) — they batch at "
            f"<= {MAX_IMAGES} per model call and reach the model directly, "
            f"bypassing Cloudflare."
        )
    if n_bytes > MAX_IMAGE_PAYLOAD_BYTES:
        mb = MAX_IMAGE_PAYLOAD_BYTES // (1024 * 1024)
        return (
            f"Request rejected by homelab guardrail: image payload "
            f"~{n_bytes // (1024 * 1024)} MB exceeds the ~{mb} MB limit "
            f"(Cloudflare 120 s origin timeout — large images prefill too "
            f"slowly even within the {MAX_IMAGES}-image cap). Fix: downscale "
            f"images (<=640 px wide is the mcp_vision frame standard) or use "
            f"the mcp_vision tools, which downscale and batch for you."
        )
    return None


# ---------------------------------------------------------------------------
# LiteLLM callback (imported by the proxy at startup)
# ---------------------------------------------------------------------------

try:
    from litellm.exceptions import BadRequestError
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:  # host-side unit tests: pure functions only
    BadRequestError = None  # type: ignore[assignment]
    CustomLogger = object  # type: ignore[assignment, misc]


class CF524Guard(CustomLogger):
    """Reject chat completions that would blow Cloudflare's 120 s read
    timeout, with a clean actionable 400 instead of a 524 that kills the
    session connection. Model-agnostic: caps the request, not the model."""

    # This callback inspects/enforces request content.
    enforces_request_content = True

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if not isinstance(data, dict):
            return None
        messages = data.get("messages")
        if not isinstance(messages, list):
            return None
        n_images, n_bytes = _count_image_parts(messages)
        msg = _rejection_message(n_images, n_bytes)
        if msg is not None:
            logger.warning(
                "cf524-guard: rejecting request (model=%s, images=%d, "
                "payload_bytes=%d)", data.get("model"), n_images, n_bytes)
            if BadRequestError is None:
                raise RuntimeError(msg)  # host-test fallback path
            raise BadRequestError(
                message=msg,
                model=str(data.get("model") or "unknown"),
                llm_provider="litellm",
            )
        return None


cf_guard = CF524Guard()


class ReasoningEffortGuard(CustomLogger):
    """Rewrite reasoning_effort values the matrix vLLM (Qwen4 template)
    rejects into an accepted value, BEFORE the router turns the resulting
    400 into a silent fallback to a different model (or a hard error when
    the model group has no fallback).

    matrix-coder (qwen38-27b, thinking on) accepts only
    none/low/high/xhigh; `medium` (the common client default), `minimal`
    and `off` all 400. Remap: medium→high, minimal→low, off→none.
    matrix-coder-fast runs the same model with enable_thinking=false, where
    ANY effort conflicts upstream — every value normalizes to none.
    Scoped by model name (QWEN_VLLM_MODELS) — other backends keep their
    own vocabularies.
    """

    # This callback inspects/rewrites request parameters.
    enforces_request_content = True

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if not isinstance(data, dict):
            return None
        model = str(data.get("model") or "")
        if model not in QWEN_VLLM_MODELS:
            return None
        effort = data.get("reasoning_effort")
        if effort is None:
            return None
        thinking_off = model in QWEN_THINKING_OFF_MODELS
        mapped = _normalize_reasoning_effort(effort, thinking_off=thinking_off)
        if mapped is None:
            return None
        logger.warning(
            "reasoning-effort-guard: rewriting reasoning_effort %r -> %r "
            "(model=%s%s)", effort, mapped, model,
            "; thinking-off deployment: any effort conflicts upstream" if thinking_off
            else "; matrix vLLM Qwen4 template accepts none/low/high/xhigh only")
        data["reasoning_effort"] = mapped
        return data


reasoning_guard = ReasoningEffortGuard()
