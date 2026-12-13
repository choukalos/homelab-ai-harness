#!/usr/bin/env python3
"""Host-side unit tests for skills/runner/image_guard.py.

Standalone runner (host has no pytest under PEP 668):

    python3 skills/runner/tests/test_image_guard.py

Covers: image-part counting across wire formats (image_url / input_image /
anthropic image), cap enforcement (newest-5 kept, oldest annotated),
input immutability, compliant-passthrough identity, custom caps, and
mixed content shapes (string content, tool-result blocks, junk entries).
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from image_guard import ANNOTATION, MAX_IMAGES, count_image_parts, enforce_image_cap  # noqa: E402


def img(kind: str = "image_url") -> dict:
    if kind == "image_url":
        return {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}
    if kind == "input_image":
        return {"type": "input_image", "image_url": "data:image/png;base64,AAA"}
    return {"type": "image", "source": {"type": "base64", "data": "AAA"}}


def user_msg(*parts) -> dict:
    return {"role": "user", "content": list(parts)}


def n_images_in(msgs) -> int:
    return sum(
        1
        for m in msgs
        for p in (m.get("content") if isinstance(m.get("content"), list) else [])
        if isinstance(p, dict) and p.get("type") in ("image_url", "input_image", "image")
    )


class TestCount(unittest.TestCase):
    def test_counts_all_wire_formats(self):
        msgs = [
            user_msg(img("image_url"), img("input_image"), img("image")),
            {"role": "assistant", "content": "text only"},
            {"role": "tool", "content": [{"type": "image", "source": {}}]},
        ]
        self.assertEqual(count_image_parts(msgs), 4)

    def test_text_and_string_content_ignore(self):
        msgs = [
            {"role": "user", "content": "hello"},
            user_msg({"type": "text", "text": "hi"}, {"type": "tool_result", "tool_use_id": "x"}),
        ]
        self.assertEqual(count_image_parts(msgs), 0)

    def test_empty_and_junk(self):
        self.assertEqual(count_image_parts([]), 0)
        self.assertEqual(count_image_parts(None), 0)
        self.assertEqual(count_image_parts(["junk", 42, {}]), 0)


class TestEnforceCap(unittest.TestCase):
    def test_compliant_passthrough_is_same_object(self):
        msgs = [user_msg(img(), img())]
        out, n = enforce_image_cap(msgs)
        self.assertEqual(n, 0)
        self.assertIs(out, msgs)  # no copy when compliant

    def test_over_cap_keeps_newest_annotates_oldest(self):
        msgs = [
            user_msg(img(), img(), img()),  # images 1-3 (oldest)
            {"role": "assistant", "content": "ok"},
            user_msg(img(), img()),  # images 4-5 (newest)
            user_msg(img()),  # image 6
        ]
        out, n = enforce_image_cap(msgs)
        self.assertEqual(n, 1)  # 6 images -> 1 annotated
        self.assertEqual(n_images_in(out), MAX_IMAGES)
        # The oldest image became an annotation pointing at mcp_vision.
        first_part = out[0]["content"][0]
        self.assertEqual(first_part["type"], "text")
        self.assertIn("mcp_vision", first_part["text"])
        self.assertEqual(first_part["text"], ANNOTATION)
        # Newer images survive untouched.
        self.assertEqual(out[-1]["content"][0]["type"], "image_url")
        self.assertEqual(out[0]["content"][1]["type"], "image_url")

    def test_does_not_mutate_input(self):
        msgs = [user_msg(*([img()] * 7))]
        out, n = enforce_image_cap(msgs)
        self.assertEqual(n, 2)
        # Original still has 7 images.
        self.assertEqual(count_image_parts(msgs), 7)
        # Output has 5.
        self.assertEqual(count_image_parts(out), 5)

    def test_responses_api_family_uses_input_text(self):
        msgs = [{"role": "user", "content": [img("input_image")] * 6}]
        out, n = enforce_image_cap(msgs)
        self.assertEqual(n, 1)
        replaced = [p for p in out[0]["content"] if p.get("type") == "input_text"]
        self.assertEqual(len(replaced), 1)

    def test_custom_cap(self):
        msgs = [user_msg(*([img()] * 4))]
        out, n = enforce_image_cap(msgs, max_images=2)
        self.assertEqual(n, 2)
        self.assertEqual(count_image_parts(out), 2)

    def test_mixed_shapes_survive(self):
        msgs = [
            {"role": "user", "content": "look at these"},
            user_msg(img(), {"type": "text", "text": "and this"}),
            {"role": "assistant", "content": None},
            user_msg(img("image"), img(), img(), img(), img()),
        ]
        out, n = enforce_image_cap(msgs)
        self.assertEqual(n, 1)  # 1 + 5 = 6 images -> 1 annotated
        self.assertEqual(count_image_parts(out), 5)
        # Non-image parts and shapes preserved.
        self.assertEqual(out[0]["content"], "look at these")
        self.assertIsNone(out[2]["content"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
