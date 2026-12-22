"""Host-side unit tests for litellm/homelab_telemetry.py (P2-1).

Standalone runner (host has no pytest under PEP 668):

    python3 tests/test_homelab_telemetry.py

Covers: the gate matrix (_telemetry_target), the eval/benchmark +
temp-chat exclusions (the flow-next lesson), identity resolution +
allowlist/skip semantics, the caller-key rule (no shared service key),
both hooks (non-streaming + streaming passthrough/disconnect-no-event),
the failure-hook event (class name only), the payload rule (build_usage_
event / build_error_event never carry text), transport success + failure
degradation, and the in-flight cap. No litellm import needed (module
degrades to CustomLogger = object on host).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "litellm"))

import homelab_telemetry as ht  # noqa: E402

ENV_KEYS = (
    "TELEMETRY_ENABLED", "TELEMETRY_MODELS", "TELEMETRY_EXCLUDE_MODELS",
    "TELEMETRY_IDENTITIES", "TELEMETRY_SKIP_IDENTITIES",
    "TELEMETRY_SERVICE_URL", "TELEMETRY_MAX_INFLIGHT",
    "MEMORY_INJECT_IDENTITIES",
)

BASE_ENV = {
    "TELEMETRY_ENABLED": "true",
    "TELEMETRY_MODELS": "",
    "TELEMETRY_EXCLUDE_MODELS": "eval-model",
    "TELEMETRY_IDENTITIES": "",
    "TELEMETRY_SKIP_IDENTITIES": "service,unknown",
    "TELEMETRY_SERVICE_URL": "http://skill-runner:8091",
    "TELEMETRY_MAX_INFLIGHT": "5",
    # Shared identity map (same one rotation point as inject/capture):
    # the runner key is resolved identity -> key from HERE, never off
    # the auth object (2026-12-13 fix: user_api_key_dict.api_key is not
    # populated post-auth — keyless POSTs 403'd at the runner).
    "MEMORY_INJECT_IDENTITIES": "chuck=" + "sk-test-caller-key",
}

CALLER_KEY = "sk-test-caller-key"


class KeyDict:
    def __init__(self, user_id=None, end_user_id=None):
        self.user_id = user_id
        self.end_user_id = end_user_id


class Usage:
    def __init__(self, pt=10, ct=5):
        self.prompt_tokens = pt
        self.completion_tokens = ct


class Response:
    def __init__(self, usage=None):
        self.usage = usage if usage is not None else Usage()
        self.choices = [mock.Mock(message=mock.Mock(content="secret answer text"))]


def data(model="chat-model-a", **extra):
    d = {"model": model,
         "messages": [{"role": "user", "content": "hello"}]}
    d.update(extra)
    return d


class TelemetryTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        os.environ.update(BASE_ENV)
        ht._TASKS.clear()
        self.posted = []          # recorded _post_telemetry calls
        self._real_post = ht._post_telemetry

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        ht._TASKS.clear()
        ht._post_telemetry = self._real_post

    def record_post(self):
        def fake_post(runner_key, event):
            self.posted.append((runner_key, event))
        ht._post_telemetry = fake_post

    def drain(self):
        async def _drain():
            tasks = ht._pending_tasks()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        asyncio.run(_drain())


class TestGate(TelemetryTestCase):
    def test_enrolled_target_resolves(self):
        target = ht._telemetry_target(data(), KeyDict(user_id="chuck"))
        self.assertEqual(target, (CALLER_KEY, "chat-model-a"))

    def test_end_user_id_wins(self):
        target = ht._telemetry_target(
            data(), KeyDict(user_id="dylan", end_user_id="chuck"))
        self.assertEqual(target[1], "chat-model-a")

    def test_disabled(self):
        os.environ["TELEMETRY_ENABLED"] = "false"
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id="chuck")))

    def test_non_dict_data(self):
        self.assertIsNone(ht._telemetry_target(None, KeyDict()))
        self.assertIsNone(ht._telemetry_target("strings", KeyDict()))

    def test_no_messages(self):
        self.assertIsNone(ht._telemetry_target(data(messages=[]), KeyDict()))

    def test_temp_chat_excluded(self):
        self.assertIsNone(ht._telemetry_target(
            data(metadata={"temp_chat": True}), KeyDict()))

    def test_eval_benchmark_excluded(self):
        # The flow-next lesson: eval/benchmark sessions never pollute
        # the telemetry population.
        self.assertIsNone(ht._telemetry_target(
            data(metadata={"eval": True}), KeyDict()))
        self.assertIsNone(ht._telemetry_target(
            data(metadata={"benchmark": True}), KeyDict()))

    def test_model_exclude_list(self):
        self.assertIsNone(ht._telemetry_target(
            data(model="eval-model"), KeyDict()))

    def test_model_allowlist_when_set(self):
        os.environ["TELEMETRY_MODELS"] = "chat-model-a"
        self.assertIsNotNone(ht._telemetry_target(
            data(), KeyDict(user_id="chuck")))
        self.assertIsNone(ht._telemetry_target(
            data(model="other-model"), KeyDict(user_id="chuck")))

    def test_identity_allowlist_fail_closed(self):
        os.environ["TELEMETRY_IDENTITIES"] = "chuck"
        self.assertIsNotNone(ht._telemetry_target(data(), KeyDict(user_id="chuck")))
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id="dylan")))

    def test_skip_identities(self):
        self.assertIsNone(ht._telemetry_target(
            data(), KeyDict(user_id="service")))
        self.assertIsNone(ht._telemetry_target(
            data(), KeyDict(user_id="unknown")))
        self.assertIsNotNone(ht._telemetry_target(
            data(), KeyDict(user_id="chuck")))

    def test_no_identity(self):
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id=None)))

    def test_no_runner_key(self):
        # The sink is user-scoped: the runner key comes from the shared
        # identity map (MEMORY_INJECT_IDENTITIES); an identity without a
        # mapped key skips (no shared service key is ever used).
        self.assertEqual(
            ht._telemetry_target(data(), KeyDict(user_id="chuck"))[0],
            CALLER_KEY)
        os.environ["MEMORY_INJECT_IDENTITIES"] = "dylan=sk-test-dylan"
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id="chuck")))
        os.environ["MEMORY_INJECT_IDENTITIES"] = ""
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id="chuck")))
        # malformed entries (no '=' separator) are skipped fail-closed
        os.environ["MEMORY_INJECT_IDENTITIES"] = "chuck"
        self.assertIsNone(ht._telemetry_target(data(), KeyDict(user_id="chuck")))

    def test_gate_never_raises(self):
        class Boom:
            @property
            def user_id(self):
                raise RuntimeError("boom")
        self.assertEqual(ht._gate_check(data(), Boom()), (None, "", "gate-error"))


class TestPayloadRule(TelemetryTestCase):
    def test_usage_event_has_no_text(self):
        event = ht.build_usage_event("chat-model-a", "chuck", Response())
        blob = json.dumps(event)
        self.assertNotIn("secret answer text", blob)
        self.assertNotIn("content", event)
        self.assertNotIn("messages", event)
        self.assertEqual(event["event"], "model_usage")
        self.assertEqual(event["prompt_tokens"], 10)
        self.assertEqual(event["completion_tokens"], 5)
        self.assertTrue(event["ok"])

    def test_usage_event_defensive_shapes(self):
        # dict-shaped usage + missing usage: degrade, never raise.
        e1 = ht.build_usage_event("m", "chuck", {"usage": {"prompt_tokens": 3}})
        self.assertEqual(e1["prompt_tokens"], 3)
        e2 = ht.build_usage_event("m", "chuck", object())
        self.assertNotIn("prompt_tokens", e2)

    def test_error_event_class_name_only(self):
        exc = ValueError("the error body carries request text here")
        event = ht.build_error_event("m", "chuck", exc)
        blob = json.dumps(event)
        self.assertNotIn("request text", blob)
        self.assertEqual(event["tool"], "ValueError")
        self.assertFalse(event["ok"])
        self.assertEqual(event["event"], "guard_verdict")


class TestHooks(TelemetryTestCase):
    def test_non_streaming_hook_reports(self):
        self.record_post()

        async def run():
            guard = ht.HomelabTelemetry()
            resp = Response()
            out = await guard.async_post_call_success_hook(
                data(), KeyDict(user_id="chuck"), resp)
            self.assertIs(out, resp)  # response untouched
            await asyncio.gather(*ht._pending_tasks(), return_exceptions=True)

        asyncio.run(run())
        self.assertEqual(len(self.posted), 1)
        key, event = self.posted[0]
        self.assertEqual(key, CALLER_KEY)
        self.assertEqual(event["event"], "model_usage")

    def test_non_streaming_hook_skips_when_gated(self):
        self.record_post()

        async def run():
            os.environ["TELEMETRY_ENABLED"] = "false"
            guard = ht.HomelabTelemetry()
            await guard.async_post_call_success_hook(
                data(), KeyDict(user_id="chuck"), Response())

        asyncio.run(run())
        self.assertEqual(self.posted, [])

    def test_streaming_passthrough_and_event(self):
        self.record_post()

        async def gen():
            for i in range(3):
                yield {"chunk": i}

        async def run():
            guard = ht.HomelabTelemetry()
            chunks = []
            async for item in guard.async_post_call_streaming_iterator_hook(
                    KeyDict(user_id="chuck"), gen(), data()):
                chunks.append(item)
            await asyncio.gather(*ht._pending_tasks(), return_exceptions=True)
            return chunks

        chunks = asyncio.run(run())
        self.assertEqual(chunks, [{"chunk": 0}, {"chunk": 1}, {"chunk": 2}])
        self.assertEqual(len(self.posted), 1)
        self.assertEqual(self.posted[0][1]["event"], "model_usage")

    def test_streaming_disconnect_no_event(self):
        self.record_post()

        async def gen():
            yield {"chunk": 0}
            raise ConnectionResetError("client hung up")

        async def run():
            guard = ht.HomelabTelemetry()
            try:
                async for _ in guard.async_post_call_streaming_iterator_hook(
                        KeyDict(user_id="chuck"), gen(), data()):
                    pass
            except ConnectionResetError:
                pass
            await asyncio.gather(*ht._pending_tasks(), return_exceptions=True)

        asyncio.run(run())
        self.assertEqual(self.posted, [])

    def test_failure_hook_accepts_traceback_and_reports_class_only(self):
        self.record_post()

        async def run():
            guard = ht.HomelabTelemetry()
            await guard.async_post_call_failure_hook(
                request_data=data(),
                original_exception=ValueError("body text with secrets"),
                user_api_key_dict=KeyDict(user_id="chuck"),
                traceback_str="traceback with secrets")
            await asyncio.gather(*ht._pending_tasks(), return_exceptions=True)

        asyncio.run(run())
        self.assertEqual(len(self.posted), 1)
        event = self.posted[0][1]
        self.assertEqual(event["tool"], "ValueError")
        self.assertNotIn("secrets", json.dumps(event))


class TestTransport(TelemetryTestCase):
    def test_post_success_logs(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"ok": True}).encode()

        with mock.patch.object(ht.urllib.request, "urlopen",
                               return_value=FakeResp()) as m:
            ht._post_telemetry(CALLER_KEY, {"event": "model_usage"})
        self.assertEqual(m.call_count, 1)

    def test_post_failure_degrades(self):
        with mock.patch.object(ht.urllib.request, "urlopen",
                               side_effect=OSError("network down")):
            ht._post_telemetry(CALLER_KEY, {"event": "model_usage"})  # never raises

    def test_inflight_cap_drops(self):
        os.environ["TELEMETRY_MAX_INFLIGHT"] = "1"
        # Occupy the task set with a fake task.
        async def run():
            loop = asyncio.get_running_loop()
            task = loop.create_future()
            ht._TASKS.add(task)
            ht._schedule(CALLER_KEY, {"event": "model_usage"})
            self.assertEqual(len(self.posted), 0)  # nothing scheduled/ posted
            task.cancel()
            ht._TASKS.discard(task)

        self.record_post()
        asyncio.run(run())

    def test_schedule_posts_event(self):
        self.record_post()

        async def run():
            ht._schedule(CALLER_KEY, {"event": "model_usage", "model": "m"})
            await asyncio.gather(*ht._pending_tasks(), return_exceptions=True)

        asyncio.run(run())
        self.assertEqual(len(self.posted), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
