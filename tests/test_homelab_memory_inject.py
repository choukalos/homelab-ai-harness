#!/usr/bin/env python3
"""Unit tests for the LiteLLM portal memory-injection callback
(homelab_memory_inject.py — P2-3 / memory_todo M5).

Covers the pure decision logic (no litellm, no network — the fetch is
monkeypatched):
  1. Disabled by default (MEMORY_INJECT_ENABLED unset -> skip).
  2. Identity resolution: end_user_id preferred, then user_id, dict
     form, missing -> None.
  3. Identity map parsing: k=v pairs, malformed entries dropped.
  4. should_inject: model allowlist, recursion guard (marker already
     present), temp-chat exclusion, non-chat call types, non-dict data,
     empty messages, unknown identity, service identity (absent from
     the map) -> skip.
  5. should_inject happy path -> returns the mapped runner key.
  6. _last_user_query: last user message wins; multimodal text parts;
     no user message -> "".
  7. already_injected: string content, multimodal parts, non-list.
  8. async_pre_call_hook: injects the leading system message; fetch
     failure/empty block -> unchanged messages, no raise.

Run: python3 tests/test_homelab_memory_inject.py
"""

import asyncio
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "litellm"))

import homelab_memory_inject as mi  # noqa: E402


def _clear_env():
    for k in list(os.environ):
        if k.startswith("MEMORY_INJECT") or k == "MEMORY_SERVICE_URL":
            del os.environ[k]


def _enable(**over):
    _clear_env()
    os.environ["MEMORY_INJECT_ENABLED"] = "true"
    os.environ["MEMORY_INJECT_MODELS"] = "chat-model-a,chat-model-b"
    os.environ["MEMORY_INJECT_IDENTITIES"] = (
        "user-chuck=RUNNER_KEY_CHUCK,user-dylan=RUNNER_KEY_DYLAN")
    for k, v in over.items():
        os.environ[k] = v


class _KeyDict:
    def __init__(self, user_id=None, end_user_id=None):
        self.user_id = user_id
        self.end_user_id = end_user_id


def _data(model="chat-model-a", messages=None, metadata=None):
    d = {"model": model,
         "messages": messages if messages is not None
         else [{"role": "user", "content": "hello"}]}
    if metadata is not None:
        d["metadata"] = metadata
    return d


class TestDecision(unittest.TestCase):
    def setUp(self):
        _enable()

    def tearDown(self):
        _clear_env()

    def test_disabled_by_default(self):
        _clear_env()  # no MEMORY_INJECT_ENABLED at all
        key = mi.should_inject(_data(), "acompletion",
                               _KeyDict(user_id="user-chuck"))
        self.assertIsNone(key)

    def test_identity_resolution(self):
        self.assertEqual(mi.resolve_identity(
            _KeyDict(user_id="u1", end_user_id="e1")), "e1")
        self.assertEqual(mi.resolve_identity(
            _KeyDict(user_id="u1")), "u1")
        self.assertEqual(mi.resolve_identity(
            {"end_user_id": "e2"}), "e2")
        self.assertIsNone(mi.resolve_identity(_KeyDict()))
        self.assertIsNone(mi.resolve_identity(None))

    def test_identity_map_parsing(self):
        os.environ["MEMORY_INJECT_IDENTITIES"] = (
            "user-chuck=KEY1, malformed, =NOKEY, user-dylan=KEY2")
        m = mi._identity_map()
        self.assertEqual(m, {"user-chuck": "KEY1", "user-dylan": "KEY2"})

    def test_happy_path(self):
        key = mi.should_inject(_data(), "acompletion",
                               _KeyDict(user_id="user-chuck"))
        self.assertEqual(key, "RUNNER_KEY_CHUCK")

    def test_model_not_in_allowlist(self):
        key = mi.should_inject(_data(model="pi-coder"), "acompletion",
                               _KeyDict(user_id="user-chuck"))
        self.assertIsNone(key)

    def test_empty_allowlist_never_injects(self):
        os.environ["MEMORY_INJECT_MODELS"] = ""
        key = mi.should_inject(_data(), "acompletion",
                               _KeyDict(user_id="user-chuck"))
        self.assertIsNone(key)

    def test_recursion_guard(self):
        msgs = [{"role": "system",
                 "content": "<long_term_memory>old block</long_term_memory>"},
                {"role": "user", "content": "hello"}]
        key = mi.should_inject(_data(messages=msgs), "acompletion",
                               _KeyDict(user_id="user-chuck"))
        self.assertIsNone(key)

    def test_temp_chat_exclusion(self):
        key = mi.should_inject(_data(metadata={"temp_chat": True}),
                               "acompletion", _KeyDict(user_id="user-chuck"))
        self.assertIsNone(key)

    def test_non_chat_call_type(self):
        for ct in ("atext_completion", "aimage_generation", "aembedding"):
            key = mi.should_inject(_data(), ct, _KeyDict(user_id="user-chuck"))
            self.assertIsNone(key, ct)

    def test_non_dict_data(self):
        self.assertIsNone(mi.should_inject(None, "acompletion",
                                           _KeyDict(user_id="user-chuck")))
        self.assertIsNone(mi.should_inject("junk", "acompletion",
                                           _KeyDict(user_id="user-chuck")))

    def test_empty_messages(self):
        self.assertIsNone(mi.should_inject(_data(messages=[]),
                                           "acompletion",
                                           _KeyDict(user_id="user-chuck")))

    def test_unknown_identity_fails_closed(self):
        key = mi.should_inject(_data(), "acompletion",
                               _KeyDict(user_id="stranger"))
        self.assertIsNone(key)

    def test_service_identity_absent_from_map(self):
        key = mi.should_inject(_data(), "acompletion",
                               _KeyDict(user_id="dreamer-service"))
        self.assertIsNone(key)

    def test_no_identity_fails_closed(self):
        key = mi.should_inject(_data(), "acompletion", _KeyDict())
        self.assertIsNone(key)


class TestHelpers(unittest.TestCase):
    def test_last_user_query(self):
        msgs = [{"role": "system", "content": "s"},
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "a"},
                {"role": "user", "content": "second"}]
        self.assertEqual(mi._last_user_query(msgs), "second")

    def test_last_user_query_multimodal(self):
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": "what is "},
            {"type": "image_url", "image_url": {"url": "x"}},
            {"type": "text", "text": "this"}]}]
        self.assertEqual(mi._last_user_query(msgs), "what is this")

    def test_last_user_query_none(self):
        self.assertEqual(mi._last_user_query(
            [{"role": "assistant", "content": "hi"}]), "")

    def test_already_injected_forms(self):
        self.assertTrue(mi.already_injected(
            [{"role": "system", "content": "<long_term_memory>x"}]))
        self.assertTrue(mi.already_injected(
            [{"role": "user", "content": [
                {"type": "text", "text": "<long_term_memory>y"}]}]))
        self.assertFalse(mi.already_injected(
            [{"role": "user", "content": "clean"}]))
        self.assertFalse(mi.already_injected("not-a-list"))
        self.assertFalse(mi.already_injected(None))


class TestHook(unittest.TestCase):
    def setUp(self):
        _enable()
        self.guard = mi.MemoryInjectGuard()
        self._real_fetch = mi.fetch_context
        self.calls = []

    def tearDown(self):
        _clear_env()
        mi.fetch_context = self._real_fetch

    def _fake_fetch(self, runner_key, query, budget):
        self.calls.append((runner_key, query, budget))
        return "<long_term_memory>profile + memories</long_term_memory>"

    def test_hook_injects_leading_system(self):
        mi.fetch_context = self._fake_fetch
        data = _data(messages=[{"role": "user", "content": "hi there"}])
        out = asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertIsNone(out)
        self.assertEqual(self.calls, [("RUNNER_KEY_CHUCK", "hi there", 4000)])
        self.assertEqual(data["messages"][0]["role"], "system")
        self.assertIn("<long_term_memory>", data["messages"][0]["content"])
        self.assertEqual(len(data["messages"]), 2)

    def test_hook_fetch_runs_off_event_loop_thread(self):
        # Regression (2026-12-12 self-deadlock): calling the blocking
        # fetch_context directly on the event loop stalls the whole proxy
        # AND deadlocks — /api/memory/context calls BACK into litellm to
        # embed the query, so the fetch can never complete (every live
        # injection timed out 17:25/17:29 UTC while out-of-process dry
        # runs succeeded in 0.16 s). The hook must run the fetch on a
        # worker thread (asyncio.to_thread), keeping the loop free to
        # serve the runner's embedding call.
        threads = []

        def probe_fetch(runner_key, query, budget):
            threads.append(threading.current_thread())
            return "<long_term_memory>block</long_term_memory>"

        mi.fetch_context = probe_fetch
        data = _data(messages=[{"role": "user", "content": "hi"}])
        main = threading.current_thread()
        asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertEqual(len(threads), 1)
        self.assertIsNot(threads[0], main,
                         "fetch must not run on the event-loop thread")
        self.assertIn("<long_term_memory>", data["messages"][0]["content"])

    def test_hook_budget_env(self):
        os.environ["MEMORY_INJECT_BUDGET"] = "1500"
        mi.fetch_context = self._fake_fetch
        data = _data()
        asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertEqual(self.calls[0][2], 1500)

    def test_hook_fetch_failure_non_blocking(self):
        def boom(*a, **k):
            raise OSError("connection refused")
        mi.fetch_context = boom
        data = _data(messages=[{"role": "user", "content": "hi"}])
        before = list(data["messages"])
        out = asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertIsNone(out)
        self.assertEqual(data["messages"], before)  # untouched

    def test_hook_empty_block_non_blocking(self):
        mi.fetch_context = lambda *a, **k: None
        data = _data(messages=[{"role": "user", "content": "hi"}])
        before = list(data["messages"])
        asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertEqual(data["messages"], before)

    def test_hook_skip_when_disabled(self):
        _clear_env()
        mi.fetch_context = self._fake_fetch
        data = _data()
        before = list(data["messages"])
        asyncio.run(self.guard.async_pre_call_hook(
            _KeyDict(user_id="user-chuck"), None, data, "acompletion"))
        self.assertEqual(self.calls, [])
        self.assertEqual(data["messages"], before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
