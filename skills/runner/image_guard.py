#!/usr/bin/env python3
"""Image-cap guard for LLM chat-completion payloads (client-side twin of
the litellm/homelab_guardrails.py gateway rule).

WHY: llm.choukalos.com sits behind Cloudflare's 120 s origin read timeout
(not configurable). A >5-image turn 524s, and because images persist in
the conversation context EVERY later turn of the session 524s too. The
gateway guardrail rejects such requests with an actionable 400 — but a
rejected request the agent retries unchanged can never succeed. This
module enforces the same cap PROACTIVELY on the skill-runner side: before
any /v1/chat/completions POST, image parts beyond the newest 5 are
replaced in-flight with a text annotation pointing at the mcp_vision
tools, so the request always goes out compliant.

Mirrors the gateway constants (litellm/homelab_guardrails.py):
  - MAX_IMAGES = 5  (conservative min of probed per-model caps; the
    mcp_vision batch size)
  - image part types: "image_url" (OpenAI chat), "input_image" (OpenAI
    Responses API), "image" (Anthropic-style, incl. tool_result blocks)

Hermetic and dependency-free: pure functions over plain dicts, standalone
testable (python3 skills/runner/tests/test_image_guard.py).
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("image_guard")

# Keep in sync with litellm/homelab_guardrails.py MAX_IMAGES.
MAX_IMAGES = 5

_IMAGE_PART_TYPES = frozenset({"image_url", "input_image", "image"})

ANNOTATION = (
    "[image-guard: this image was omitted from the request — the "
    f"conversation carried more than {MAX_IMAGES} images, which the "
    "homelab guardrail rejects and Cloudflare's 120s origin timeout "
    "cannot serve. To analyze it, use the mcp_vision tools "
    "(vision_analyze_image / vision_analyze_video) — they batch at "
    f"<= {MAX_IMAGES} images per model call — or re-attach at most "
    f"{MAX_IMAGES} images per turn.]"
)


def _is_image_part(part: Any) -> bool:
    return isinstance(part, dict) and part.get("type") in _IMAGE_PART_TYPES


def _text_replacement_for(part_type: str) -> dict[str, Any]:
    """Text part in the same wire family as the image part it replaces."""
    if part_type == "input_image":  # OpenAI Responses API input items
        return {"type": "input_text", "text": ANNOTATION}
    # OpenAI chat completions + Anthropic both use {"type": "text", ...}
    return {"type": "text", "text": ANNOTATION}


def _iter_content_parts(message: dict[str, Any]):
    """Yield (content_list, index, part) for each multimodal content part."""
    content = message.get("content")
    if isinstance(content, list):
        for i, part in enumerate(content):
            if isinstance(part, dict):
                yield content, i, part


def count_image_parts(messages: list[dict[str, Any]]) -> int:
    """Count image content parts across a chat-completions message list."""
    n = 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        for _content, _i, part in _iter_content_parts(message):
            if _is_image_part(part):
                n += 1
    return n


def enforce_image_cap(
    messages: list[dict[str, Any]],
    max_images: int = MAX_IMAGES,
) -> tuple[list[dict[str, Any]], int]:
    """Return (messages, n_annotated) with the image cap enforced.

    Keeps the NEWEST ``max_images`` image parts; every older image part is
    replaced in a COPY of the message list with a text annotation pointing
    at the mcp_vision tools. Returns the original list untouched when
    already compliant (no copy, no allocation). Never mutates the input.
    """
    messages = messages or []
    # Locate every image part in order.
    locations: list[tuple[int, int]] = []  # (message index, part index)
    for m, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        for content, i, part in _iter_content_parts(message):
            if _is_image_part(part):
                locations.append((m, i))

    n_images = len(locations)
    if n_images <= max_images:
        return messages, 0

    n_annotate = n_images - max_images
    # Annotate the OLDEST images; keep the newest max_images.
    to_annotate = locations[:n_annotate]

    out = [dict(m) if isinstance(m, dict) else m for m in messages]
    # Copy content lists lazily per message to avoid aliasing.
    copied_contents: dict[int, list[Any]] = {}
    for m, i in to_annotate:
        message = out[m]
        if m not in copied_contents:
            copied_contents[m] = list(message.get("content") or [])
            message["content"] = copied_contents[m]
        content = copied_contents[m]
        part = content[i]
        part_type = part.get("type", "image_url")
        content[i] = _text_replacement_for(part_type)

    logger.warning(
        "image_guard: %d images in payload exceeded the %d-image cap; "
        "annotated the %d oldest with an mcp_vision pointer "
        "(gateway guardrail + Cloudflare 120s origin timeout)",
        n_images,
        max_images,
        n_annotate,
    )
    return out, n_annotate
