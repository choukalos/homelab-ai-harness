#!/usr/bin/env python3
"""Unit tests for the LiteLLM CF-524 guardrail (homelab_guardrails.py).

Covers the pure counting/rejection logic (no litellm, no network):
  1. _count_image_parts: OpenAI image_url parts (dict + string forms).
  2. _count_image_parts: counts across ALL messages (context poisoning).
  3. _count_image_parts: non-image parts, string content, junk — ignored.
  4. _payload_bytes: data URL base64 → decoded size; http(s) → 0.
  5. _rejection_message: >5 images → message; <=5 → None.
  6. _rejection_message: payload > 15 MB → message even at <=5 images.
  7. CF524Guard.async_pre_call_hook: 6-image request raises (400 path),
     5-image request passes, text-only request passes, non-chat data
     (no messages) passes.
  8. _normalize_reasoning_effort: medium/minimal/off rewritten; supported
     values (none/low/high/xhigh), unknown values, non-strings → None.
  9. ReasoningEffortGuard.async_pre_call_hook: rewrite only on the
     vLLM qwen models (matrix-coder / matrix-coder-fast); other models,
     missing effort, and already-supported values pass through.

Run: python3 -m pytest tests/test_homelab_guardrails.py -v
Or:  python3 tests/test_homelab_guardrails.py
"""

import asyncio
import base64
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "litellm"))

# Keep this legacy-upstream test independent of the production default scope.
# The full matrix-main rollback runbook changes these env values explicitly.
os.environ["HOMELAB_QWEN_VLLM_MODELS"] = "matrix-coder,matrix-coder-fast"
os.environ["HOMELAB_QWEN_THINKING_OFF_MODELS"] = "matrix-coder-fast"

import homelab_guardrails as hg  # noqa: E402


def _img_part(b64: str) -> dict:
    return {"type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{b64}"}}


def _text_part(text: str = "describe") -> dict:
    return {"type": "text", "text": text}


def _b64_of(n_bytes: int) -> str:
    """base64 of n_bytes of zeros — decoded size is exactly n_bytes (padded)."""
    return base64.b64encode(b"\0" * n_bytes).decode()


class TestCountImageParts(unittest.TestCase):

    def test_counts_openai_image_parts(self):
        msgs = [{"role": "user", "content": [_text_part(), _img_part(_b64_of(1000)),
                                            _img_part(_b64_of(2000))]}]
        n, b = hg._count_image_parts(msgs)
        self.assertEqual(n, 2)
        self.assertEqual(b, 3000)

    def test_counts_string_image_url_form(self):
        msgs = [{"role": "user", "content": [
            {"type": "image_url", "image_url": "data:image/png;base64,AAA="}]}]
        n, _ = hg._count_image_parts(msgs)
        self.assertEqual(n, 1)

    def test_counts_across_all_messages(self):
        # The poisoning case: 3 images in turn 1, 3 in turn 2 → turn 3's
        # request carries 6 even though the new turn adds 0.
        t1 = [{"role": "user", "content": [_img_part(_b64_of(10)) for _ in range(3)]}]
        t2 = [{"role": "user", "content": [_img_part(_b64_of(10)) for _ in range(3)]}]
        t3 = [{"role": "user", "content": "what did you see?"}]
        n, _ = hg._count_image_parts(t1 + t2 + t3)
        self.assertEqual(n, 6)

    def test_ignores_non_image_parts_and_string_content(self):
        msgs = [
            {"role": "system", "content": "you are helpful"},
            {"role": "user", "content": [
                _text_part(),
                {"type": "tool_result", "content": "x"},
                {"type": "text"},
                "not-a-dict",
            ]},
            {"role": "assistant", "content": None},
        ]
        n, b = hg._count_image_parts(msgs)
        self.assertEqual((n, b), (0, 0))

    def test_non_list_inputs(self):
        self.assertEqual(hg._count_image_parts(None), (0, 0))
        self.assertEqual(hg._count_image_parts("nope"), (0, 0))
        self.assertEqual(hg._count_image_parts([{"content": "str"}]), (0, 0))

    def test_http_url_counts_image_but_zero_bytes(self):
        msgs = [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "https://x.example/a.png"}}]}]
        n, b = hg._count_image_parts(msgs)
        self.assertEqual((n, b), (1, 0))


class TestPayloadBytes(unittest.TestCase):

    def test_data_url_decoded_size(self):
        self.assertEqual(hg._payload_bytes(
            f"data:image/png;base64,{_b64_of(4000)}"), 4000)

    def test_http_url_zero(self):
        self.assertEqual(hg._payload_bytes("https://x.example/a.png"), 0)

    def test_none_and_garbage(self):
        self.assertEqual(hg._payload_bytes(None), 0)
        self.assertEqual(hg._payload_bytes("not a url"), 0)


class TestRejectionMessage(unittest.TestCase):

    def test_over_image_cap(self):
        self.assertIsNotNone(hg._rejection_message(6, 0))
        self.assertIn("6 images", hg._rejection_message(6, 0))
        self.assertIn("mcp_vision", hg._rejection_message(6, 0))

    def test_at_cap_ok(self):
        self.assertIsNone(hg._rejection_message(5, 0))
        self.assertIsNone(hg._rejection_message(0, 0))

    def test_over_payload_cap(self):
        big = 16 * 1024 * 1024
        msg = hg._rejection_message(3, big)
        self.assertIsNotNone(msg)
        self.assertIn("MB", msg)

    def test_payload_at_cap_ok(self):
        self.assertIsNone(hg._rejection_message(5, 15 * 1024 * 1024))


class TestPreCallHook(unittest.TestCase):
    """Drive the real hook (host fallback: RuntimeError instead of
    BadRequestError — same rejection path, litellm absent on host)."""

    def _run(self, data):
        return asyncio.run(
            hg.cf_guard.async_pre_call_hook(None, None, data, "acompletion"))

    def test_six_images_rejected(self):
        data = {"model": "matrix-coder",
                "messages": [{"role": "user",
                              "content": [_img_part(_b64_of(100)) for _ in range(6)]}]}
        with self.assertRaises(Exception) as ctx:
            self._run(data)
        self.assertIn("6 images", str(ctx.exception))

    def test_five_images_pass(self):
        data = {"model": "matrix-coder",
                "messages": [{"role": "user",
                              "content": [_img_part(_b64_of(100)) for _ in range(5)]}]}
        self.assertIsNone(self._run(data))

    def test_text_only_pass(self):
        data = {"model": "matrix-coder",
                "messages": [{"role": "user", "content": "hello"}]}
        self.assertIsNone(self._run(data))

    def test_non_chat_data_passes(self):
        # embeddings etc.: no messages key → not inspected
        self.assertIsNone(self._run({"input": "embed me"}))
        self.assertIsNone(self._run(None))


class TestNormalizeReasoningEffort(unittest.TestCase):

    def test_known_bad_values_remap(self):
        self.assertEqual(hg._normalize_reasoning_effort("medium"), "high")
        self.assertEqual(hg._normalize_reasoning_effort("minimal"), "low")
        self.assertEqual(hg._normalize_reasoning_effort("off"), "none")

    def test_case_and_whitespace_insensitive(self):
        self.assertEqual(hg._normalize_reasoning_effort(" Medium "), "high")
        self.assertEqual(hg._normalize_reasoning_effort("OFF"), "none")

    def test_supported_values_pass_through(self):
        for v in ("none", "low", "high", "xhigh"):
            self.assertIsNone(hg._normalize_reasoning_effort(v))

    def test_unknown_values_not_silently_altered(self):
        self.assertIsNone(hg._normalize_reasoning_effort("max"))
        self.assertIsNone(hg._normalize_reasoning_effort(""))

    def test_non_strings(self):
        for v in (None, 5, ["medium"], {"a": 1}):
            self.assertIsNone(hg._normalize_reasoning_effort(v))


class TestReasoningEffortGuardHook(unittest.TestCase):
    """The hook rewrites in place and returns the mutated data dict
    (None = untouched)."""

    def _run(self, data):
        return asyncio.run(
            hg.reasoning_guard.async_pre_call_hook(None, None, data, "acompletion"))

    def _req(self, model, effort):
        data = {"model": model, "messages": [{"role": "user", "content": "hi"}]}
        if effort is not None:
            data["reasoning_effort"] = effort
        return data

    def test_medium_rewritten_on_matrix_coder(self):
        data = self._req("matrix-coder", "medium")
        out = self._run(data)
        self.assertIsNotNone(out)
        self.assertEqual(out["reasoning_effort"], "high")

    def test_high_rewritten_on_thinking_off_deployment(self):
        # matrix-coder-fast runs enable_thinking=false: ANY effort conflicts
        # upstream ("conflicting Qwen4 thinking settings") — only none passes.
        for v in ("medium", "high", "low", "xhigh", "minimal", "off"):
            data = self._req("matrix-coder-fast", v)
            out = self._run(data)
            self.assertIsNotNone(out, v)
            self.assertEqual(out["reasoning_effort"], "none", v)

    def test_none_stays_none_on_thinking_off_deployment(self):
        data = self._req("matrix-coder-fast", "none")
        self.assertIsNone(self._run(data))
        self.assertEqual(data["reasoning_effort"], "none")

    def test_off_rewritten_on_matrix_coder_fast(self):
        data = self._req("matrix-coder-fast", "off")
        out = self._run(data)
        self.assertEqual(out["reasoning_effort"], "none")

    def test_minimal_rewritten(self):
        data = self._req("matrix-coder", "minimal")
        out = self._run(data)
        self.assertEqual(out["reasoning_effort"], "low")
    def test_supported_effort_untouched(self):
        for v in ("none", "low", "high", "xhigh"):
            data = self._req("matrix-coder", v)
            self.assertIsNone(self._run(data))
            self.assertEqual(data["reasoning_effort"], v)
    def test_no_effort_untouched(self):
        data = self._req("matrix-coder", None)
        self.assertIsNone(self._run(data))
        self.assertNotIn("reasoning_effort", data)

    def test_other_models_untouched(self):
        # OMLX / Ollama backends keep their own vocabularies
        for model in ("studio-inkling-mini", "matrix-copywriter", "embeddings"):
            data = self._req(model, "medium")
            self.assertIsNone(self._run(data))
            self.assertEqual(data["reasoning_effort"], "medium")

    def test_non_dict_data(self):
        self.assertIsNone(self._run(None))
        self.assertIsNone(self._run("junk"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
