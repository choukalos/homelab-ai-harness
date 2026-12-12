"""Host-side unit tests for litellm/homelab_memory_capture.py (Phase M6).

Standalone runner (host has no pytest under PEP 668):

    python3 tests/test_homelab_memory_capture.py

Covers: the gate matrix (_capture_target), turn-size gating (_schedule),
both hooks (non-streaming + streaming iterator passthrough/accumulation/
disconnect-no-capture), transport success + failure degradation, and the
identity-map parser. No litellm import needed (module degrades to
CustomLogger = object on host).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "litellm"))

import homelab_memory_capture as mc  # noqa: E402

ENV_KEYS = (
    "MEMORY_CAPTURE_ENABLED", "MEMORY_INJECT_MODELS",
    "MEMORY_INJECT_IDENTITIES", "MEMORY_CAPTURE_IDENTITIES",
    "MEMORY_SERVICE_URL", "MEMORY_CAPTURE_MAX_INFLIGHT",
    "MEMORY_CAPTURE_MIN_TURN_CHARS", "MEMORY_CAPTURE_MAX_TURN_CHARS",
)

BASE_ENV = {
    "MEMORY_CAPTURE_ENABLED": "true",
    "MEMORY_INJECT_MODELS": "chat-model-a,chat-model-b",
    "MEMORY_INJECT_IDENTITIES": "user-chuck=key-chuck,user-dylan=key-dylan",
    "MEMORY_CAPTURE_IDENTITIES": "user-chuck",
    "MEMORY_SERVICE_URL": "http://skill-runner:8091",
    "MEMORY_CAPTURE_MAX_INFLIGHT": "5",
}


class KeyDict:
    def __init__(self, user_id=None, end_user_id=None):
        self.user_id = user_id
        self.end_user_id = end_user_id


def data(model="chat-model-a", messages=None, **extra):
    d = {"model": model, "messages": messages if messages is not None
         else [{"role": "user", "content": "hello there this is a long enough turn"}]}
    d.update(extra)
    return d


class CaptureTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ.update(BASE_ENV)
        mc._TASKS.clear()
        self.captured = []          # recorded _post_capture calls
        self._real_post = mc._post_capture

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        mc._TASKS.clear()
        mc._post_capture = self._real_post

    def record_post(self):
        """Replace the transport with a recorder (no HTTP in tests)."""
        def fake_post(runner_key, user_text, assistant_text, model, ident):
            self.captured.append((runner_key, user_text, assistant_text, model, ident))
        mc._post_capture = fake_post

    def drain(self):
        """Run the event loop once more inside a running loop context."""
        async def _drain():
            tasks = mc._pending_tasks()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        asyncio.run(_drain())


class TestGate(CaptureTestCase):
    def test_enrolled_target_resolves(self):
        key = mc._capture_target(data(), KeyDict(user_id="user-chuck"))
        self.assertEqual(key, "key-chuck")

    def test_end_user_id_wins(self):
        key = mc._capture_target(data(), KeyDict(user_id="user-dylan",
                                                 end_user_id="user-chuck"))
        self.assertEqual(key, "key-chuck")

    def test_disabled(self):
        os.environ["MEMORY_CAPTURE_ENABLED"] = "false"
        self.assertIsNone(mc._capture_target(data(), KeyDict(user_id="user-chuck")))

    def test_non_dict_data(self):
        self.assertIsNone(mc._capture_target(None, KeyDict(user_id="user-chuck")))
        self.assertIsNone(mc._capture_target("strings", KeyDict(user_id="user-chuck")))

    def test_no_messages(self):
        self.assertIsNone(mc._capture_target(data(messages=[]), KeyDict(user_id="user-chuck")))

    def test_temp_chat_excluded(self):
        d = data(metadata={"temp_chat": True})
        self.assertIsNone(mc._capture_target(d, KeyDict(user_id="user-chuck")))

    def test_model_allowlist(self):
        self.assertIsNone(mc._capture_target(
            data(model="coding-model"), KeyDict(user_id="user-chuck")))

    def test_unknown_identity(self):
        self.assertIsNone(mc._capture_target(data(), KeyDict(user_id="nobody")))
        self.assertIsNone(mc._capture_target(data(), KeyDict()))

    def test_capture_identities_fail_closed_when_unset(self):
        os.environ.pop("MEMORY_CAPTURE_IDENTITIES", None)
        self.assertIsNone(mc._capture_target(data(), KeyDict(user_id="user-chuck")))

    def test_capture_identities_empty_string_fail_closed(self):
        os.environ["MEMORY_CAPTURE_IDENTITIES"] = ""
        self.assertIsNone(mc._capture_target(data(), KeyDict(user_id="user-chuck")))

    def test_non_enrolled_identity_skipped(self):
        # dylan has a runner key in the shared inject map but is NOT in
        # the capture enrollment allowlist (v1 = chuck only, per Chuck
        # 2026-12-12; dylan/guests are a later phase).
        self.assertIsNone(mc._capture_target(data(), KeyDict(user_id="user-dylan")))

    def test_multi_name_enrollment(self):
        os.environ["MEMORY_CAPTURE_IDENTITIES"] = "user-chuck, user-dylan"
        self.assertEqual(
            mc._capture_target(data(), KeyDict(user_id="user-dylan")), "key-dylan")

    def test_memory_echo_guard(self):
        # User/assistant-role markers are still caught (contamination).
        for role in ("user", "assistant"):
            msgs = [{"role": role, "content": "<long_term_memory>block</long_term_memory>"},
                    {"role": "user", "content": "reply with a long enough sentence here"}]
            self.assertIsNone(mc._capture_target(data(messages=msgs),
                                                 KeyDict(user_id="user-chuck")),
                              f"marker in {role} message not caught")

    def test_injected_system_block_does_not_self_block(self):
        # 2026-12-12 activation fix: the inject hook prepends the memory
        # block as a SYSTEM message; scanning it self-blocked capture on
        # every enrolled turn (live gate: reason=memory-echo). System-role
        # markers must NOT reject the request side.
        msgs = [{"role": "system", "content": "<long_term_memory>block</long_term_memory>"},
                {"role": "user", "content": "reply with a long enough sentence here"}]
        self.assertEqual(mc._capture_target(data(messages=msgs),
                                            KeyDict(user_id="user-chuck")), "key-chuck")

    def test_nosync_opt_out(self):
        for text in ("/nosync remember this long enough turn",
                     "  /NoSync whatever", "/nosync"):
            msgs = [{"role": "user", "content": text}]
            self.assertIsNone(
                mc._capture_target(data(messages=msgs), KeyDict(user_id="user-chuck")),
                f"/nosync variant not honored: {text!r}")

    def test_nosync_only_prefix(self):
        msgs = [{"role": "user", "content": "tell me about /nosync files please"}]
        self.assertIsNotNone(mc._capture_target(data(messages=msgs),
                                                KeyDict(user_id="user-chuck")))

    def test_no_user_message(self):
        msgs = [{"role": "assistant", "content": "hi"}]
        self.assertIsNone(mc._capture_target(data(messages=msgs),
                                             KeyDict(user_id="user-chuck")))

    def test_identity_map_parser_skips_malformed(self):
        os.environ["MEMORY_INJECT_IDENTITIES"] = "user-chuck=key-c,broken,user-x=key-x"
        m = mc._identity_map()
        self.assertEqual(m, {"user-chuck": "key-c", "user-x": "key-x"})


class TestTurnSize(CaptureTestCase):
    def test_tiny_turn_not_scheduled(self):
        self.record_post()

        async def run():
            mc._schedule("key-chuck", "hi", "ok", "chat-model-a", "user-chuck")
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.captured, [])

    def test_normal_turn_scheduled_and_truncated(self):
        self.record_post()
        long_user = "u" * 5000
        long_asst = "a" * 5000

        async def run():
            mc._schedule("key-chuck", long_user, long_asst, "chat-model-a", "user-chuck")
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(len(self.captured), 1)
        _key, user_text, asst_text, model, ident = self.captured[0]
        self.assertEqual((model, ident), ("chat-model-a", "user-chuck"))
        self.assertEqual(len(user_text), 4000)   # truncated to max
        self.assertEqual(len(asst_text), 4000)

    def test_env_overrides_and_bad_ints(self):
        os.environ["MEMORY_CAPTURE_MIN_TURN_CHARS"] = "100"
        os.environ["MEMORY_CAPTURE_MAX_TURN_CHARS"] = "garbage"
        self.assertEqual(mc._min_chars(), 100)
        self.assertEqual(mc._max_chars(), mc.DEFAULT_MAX_TURN_CHARS)

    def test_inflight_cap_drops_excess(self):
        import threading
        os.environ["MEMORY_CAPTURE_MAX_INFLIGHT"] = "1"
        gate = threading.Event()
        seen = []

        def slow_post(runner_key, user_text, assistant_text, model, ident):
            seen.append(ident)
            gate.wait(timeout=3)  # first capture blocks; second must be dropped

        mc._post_capture = slow_post

        async def run():
            mc._schedule("key-chuck", "u" * 50, "a" * 50, "chat-model-a", "user-chuck")
            await asyncio.sleep(0.1)          # let the first task start + block
            mc._schedule("key-chuck", "u" * 50, "a" * 50, "chat-model-a", "user-chuck")
            gate.set()
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(len(seen), 1)        # second dropped at the cap

    def test_inflight_bad_int_falls_back(self):
        os.environ["MEMORY_CAPTURE_MAX_INFLIGHT"] = "nope"
        self.assertEqual(mc._max_inflight(), mc.DEFAULT_MAX_INFLIGHT)


class TestNonStreamingHook(CaptureTestCase):
    def _resp(self, content="assistant reply text"):
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=content))])

    def test_gate_pass_captures(self):
        self.record_post()
        resp = self._resp()

        async def run():
            out = await mc.memory_capture.async_post_call_success_hook(
                data(), KeyDict(user_id="user-chuck"), resp)
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
            return out
        out = asyncio.run(run())
        self.assertIs(out, resp)                      # response untouched
        self.assertEqual(len(self.captured), 1)
        _key, user_text, asst_text, _model, ident = self.captured[0]
        self.assertIn("hello there", user_text)
        self.assertEqual(asst_text, "assistant reply text")
        self.assertEqual(ident, "user-chuck")

    def test_gate_fail_no_capture(self):
        self.record_post()
        os.environ["MEMORY_CAPTURE_ENABLED"] = "false"

        async def run():
            await mc.memory_capture.async_post_call_success_hook(
                data(), KeyDict(user_id="user-chuck"), self._resp())
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.captured, [])

    def test_empty_assistant_still_captured(self):
        # 2026-12-12 fix: degenerate/empty assistant output (e.g. a
        # thinking model burning the token budget) must NOT discard the
        # turn — the user text alone can carry durable facts.
        self.record_post()
        long_turn = data(messages=[{"role": "user", "content":
            "hello there this is a long enough user turn on its own"}])

        async def run():
            await mc.memory_capture.async_post_call_success_hook(
                long_turn, KeyDict(user_id="user-chuck"), self._resp(content=""))
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(len(self.captured), 1)
        self.assertEqual(self.captured[0][2], "")  # assistant text empty

    def test_assistant_response_echo_drops_turn(self):
        # The model echoing injected memory into its reply must not be
        # captured (would bake memory back into memory).
        self.record_post()

        async def run():
            await mc.memory_capture.async_post_call_success_hook(
                data(), KeyDict(user_id="user-chuck"),
                self._resp(content="sure: <long_term_memory>leaked</long_term_memory>"))
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.captured, [])

    def test_hook_never_raises_on_garbage(self):
        async def run():
            for bad in (None, "x", 42):
                out = await mc.memory_capture.async_post_call_success_hook(
                    bad, KeyDict(), SimpleNamespace(choices=[]))
                self.assertIsNotNone(out)
        asyncio.run(run())  # no exception = pass


class _Chunk:
    def __init__(self, delta):
        self.choices = [SimpleNamespace(delta=SimpleNamespace(content=delta))]


class TestStreamingHook(CaptureTestCase):
    async def _stream(self, pieces):
        for p in pieces:
            yield _Chunk(p)

    async def _consume(self, pieces):
        out = []
        async for item in mc.memory_capture.async_post_call_streaming_iterator_hook(
            KeyDict(user_id="user-chuck"), self._stream(pieces), data()):
            out.append(item)
        await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        return out

    def test_passthrough_and_accumulation(self):
        self.record_post()
        out = asyncio.run(self._consume(["Hello", " captured", " world"]))
        self.assertEqual(len(out), 3)                       # all chunks passed
        self.assertEqual(len(self.captured), 1)
        _key, user_text, asst_text, _model, _ident = self.captured[0]
        self.assertEqual(asst_text, "Hello captured world")
        self.assertIn("hello there", user_text)

    def test_dict_chunks_and_empty_deltas(self):
        self.record_post()

        async def stream():
            yield {"choices": [{"delta": {"content": "dict-chunk"}}]}
            yield _Chunk("")                                  # empty delta
            yield _Chunk(None)                                # None content
            yield object()                                    # weird shape
        async def run():
            out = []
            async for item in mc.memory_capture.async_post_call_streaming_iterator_hook(
                KeyDict(user_id="user-chuck"), stream(), data()):
                out.append(item)
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
            return out
        out = asyncio.run(run())
        self.assertEqual(len(out), 4)
        self.assertEqual(self.captured[0][2], "dict-chunk")

    def test_stream_with_no_text_still_captures(self):
        # Mirror of test_empty_assistant_still_captured for streaming:
        # a completed stream with zero text deltas still captures the
        # user turn (assistant text = "").
        self.record_post()
        long_turn = data(messages=[{"role": "user", "content":
            "hello there this is a long enough user turn on its own"}])

        async def stream():
            for p in ("", "", None):
                yield _Chunk(p)

        async def run():
            out = []
            async for item in mc.memory_capture.async_post_call_streaming_iterator_hook(
                KeyDict(user_id="user-chuck"), stream(), long_turn):
                out.append(item)
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
            return out
        out = asyncio.run(run())
        self.assertEqual(len(out), 3)
        self.assertEqual(len(self.captured), 1)
        self.assertEqual(self.captured[0][2], "")

    def test_stream_assistant_echo_drops_turn(self):
        # Response-side contamination guard for streaming: an echoed
        # marker anywhere in the accumulated text drops the turn.
        self.record_post()
        out = asyncio.run(self._consume(["safe text ", "<long_term_memory>x</long_term_memory>"]))
        self.assertEqual(len(out), 2)
        self.assertEqual(self.captured, [])

    def test_midstream_failure_captures_nothing(self):
        self.record_post()

        async def broken():
            yield _Chunk("partial ")
            raise RuntimeError("client disconnect")
        async def run():
            with self.assertRaises(RuntimeError):
                async for _ in mc.memory_capture.async_post_call_streaming_iterator_hook(
                    KeyDict(user_id="user-chuck"), broken(), data()):
                    pass
            await asyncio.gather(*mc._pending_tasks(), return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.captured, [])

    def test_gate_fail_passthrough_only(self):
        self.record_post()
        os.environ["MEMORY_CAPTURE_ENABLED"] = "false"
        out = asyncio.run(self._consume(["a", "b"]))
        self.assertEqual(len(out), 2)
        self.assertEqual(self.captured, [])


class TestTransport(CaptureTestCase):
    def _mock_resp(self, payload=b'{"stored": 2}'):
        m = mock.MagicMock()
        m.read.return_value = payload
        m.__enter__ = mock.MagicMock(return_value=m)
        m.__exit__ = mock.MagicMock(return_value=False)
        return m

    def test_success(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._mock_resp()) as u:
            mc._post_capture("key-chuck", "user text", "asst text",
                             "chat-model-a", "user-chuck")
        self.assertEqual(u.call_count, 1)
        req = u.call_args[0][0]
        self.assertEqual(req.get_header("X-api-key"), "key-chuck")
        body = json.loads(req.data.decode())
        self.assertEqual(body["source"], "litellm_capture")
        self.assertEqual([m["role"] for m in body["messages"]],
                         ["user", "assistant"])

    def test_failure_degrades(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=TimeoutError("slow runner")):
            mc._post_capture("key-chuck", "u", "a", "chat-model-a", "user-chuck")
        # no exception = pass (WARNING logged)

    def test_bad_json_response_degrades(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._mock_resp(payload=b"not-json")):
            mc._post_capture("key-chuck", "u", "a", "chat-model-a", "user-chuck")


if __name__ == "__main__":
    unittest.main(verbosity=2)