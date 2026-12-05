#!/usr/bin/env python3
"""Homelab LiteLLM proxy guardrails — Cloudflare 524 budget enforcement.

Loaded by the LiteLLM proxy (v1.104.0) via `litellm_settings.callbacks`:

    litellm_settings:
      callbacks:
        - prometheus
        - homelab_guardrails.cf_guard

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

Invariants:
  - mcp_vision's VISION_MAX_IMAGES must stay <= HOMELAB_MAX_IMAGES_PER_REQUEST
    (its internal calls go through this proxy too, on Docker-internal).
  - The counting logic lives in pure functions (_count_image_parts,
    _payload_bytes, _rejection_message) with no litellm imports, so it
    is unit-testable on the host (tests/test_homelab_guardrails.py).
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
