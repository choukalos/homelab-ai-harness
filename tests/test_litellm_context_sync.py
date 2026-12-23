#!/usr/bin/env python3
"""Unit tests for scripts/litellm-context-sync.py (offline — no network).

Run: python3 -m unittest tests.test_litellm_context_sync -v
  (or: python3 tests/test_litellm_context_sync.py)
"""

import importlib.util
import json
import os
import socket
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MOD_PATH = os.path.join(HERE, "..", "scripts", "litellm-context-sync.py")
spec = importlib.util.spec_from_file_location("litellm_context_sync", MOD_PATH)
sync_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_mod)

SAMPLE = """\
# comment header (must survive --fix byte-for-byte)
model_list:
  # -- Inkling via OMLX ----------------
  - model_name: studio-inkling-mini
    model_info:
      mode: chat
      max_input_tokens: 128000
      max_output_tokens: 16384
    litellm_params:
      model: openai/Inkling-2-Mini-oQ4e-mtp
      api_base: http://macstudio:8000/v1
      api_key: "os.environ/OMLX_API_KEY"

  # ── Qwen via vLLM ─────────────────────────────
  - model_name: matrix-coder
    model_info:
      mode: chat
      max_input_tokens: 196608
      max_output_tokens: 32768
    litellm_params:
      model: openai/qwen38-27b
      api_base: http://matrix:8000/v1
      api_key: "unused"

  # ollama — no max_input declared, not OpenAI-compatible
  - model_name: matrix-copywriter
    model_info:
      mode: chat
    litellm_params:
      model: ollama/gemma4:31b
      api_base: http://matrix:11434

  # ollama embeddings — declares max_input but is not OpenAI-compatible
  - model_name: embeddings
    model_info:
      mode: embedding
      max_input_tokens: 8192
    litellm_params:
      model: ollama/nomic-embed-text
      api_base: http://matrix:11434

general_settings:
  master_key: "os.environ/LITELLM_MASTER_KEY"
"""

FAKE_UPSTREAM = {
    "http://macstudio:8000/v1": {"Inkling-2-Mini-oQ4e-mtp": 30000},
    "http://matrix:8000/v1": {"qwen38-27b": 262144},
}


def fake_fetch(base, key_raw, host_map, env, timeout=10):
    return dict(FAKE_UPSTREAM.get(base, {})), []


class ComputeTests(unittest.TestCase):
    def test_honest_budget(self):
        self.assertEqual(sync_mod.compute_new_max_input(30000, 16384), (13616, False))
        self.assertEqual(sync_mod.compute_new_max_input(262144, 32768), (229376, False))

    def test_no_output_reservation(self):
        self.assertEqual(sync_mod.compute_new_max_input(30000, None), (30000, False))

    def test_floor_clamp(self):
        val, clamped = sync_mod.compute_new_max_input(10000, 8000)
        self.assertEqual((val, clamped), (4096, True))
        val, clamped = sync_mod.compute_new_max_input(5000, 4999)
        self.assertEqual((val, clamped), (4096, True))


class ScanTests(unittest.TestCase):
    def test_scan_extracts_models(self):
        models = sync_mod.scan_models(SAMPLE)
        self.assertEqual([m["name"] for m in models],
                         ["studio-inkling-mini", "matrix-coder", "matrix-copywriter", "embeddings"])
        ink = models[0]
        self.assertEqual(ink["max_input"], 128000)
        self.assertEqual(ink["max_output"], 16384)
        self.assertEqual(ink["model"], "openai/Inkling-2-Mini-oQ4e-mtp")
        self.assertEqual(ink["api_base"], "http://macstudio:8000/v1")
        self.assertEqual(ink["api_key"], "os.environ/OMLX_API_KEY")
        self.assertIsNotNone(ink["max_input_line"])
        # the line index really points at the max_input_tokens line
        line = SAMPLE.splitlines()[ink["max_input_line"]]
        self.assertIn("max_input_tokens: 128000", line)

    def test_validate_shape_ok(self):
        models = sync_mod.scan_models(SAMPLE)
        sync_mod.validate_shape(SAMPLE, models)  # must not raise

    def test_validate_shape_mismatch_raises(self):
        models = sync_mod.scan_models(SAMPLE)
        models[0]["max_input"] = 999  # corrupt a scanned value
        with self.assertRaises(ValueError):
            sync_mod.validate_shape(SAMPLE, models)


class ResolutionTests(unittest.TestCase):
    def test_build_host_map(self):
        env = {"MAC_STUDIO_IP": "192.168.4.56", "MATRIX_IP": "192.168.4.55",
               "THOR_IP": "192.168.4.54", "OTHER": "x", "NO_IP": ""}
        self.assertEqual(sync_mod.build_host_map(env),
                         {"macstudio": "192.168.4.56", "matrix": "192.168.4.55",
                          "thor": "192.168.4.54"})

    def test_resolve_host_fallback(self):
        orig = socket.gethostbyname
        try:
            socket.gethostbyname = lambda h: (_ for _ in ()).throw(socket.gaierror(h))
            self.assertIsNone(sync_mod.resolve_host("macstudio", {}))
            self.assertEqual(sync_mod.resolve_host("macstudio", {"macstudio": "10.0.0.1"}), "10.0.0.1")
        finally:
            socket.gethostbyname = orig

    def test_resolve_api_key(self):
        env = {"OMLX_API_KEY": "sekrit"}
        self.assertEqual(sync_mod.resolve_api_key("os.environ/OMLX_API_KEY", env), "sekrit")
        self.assertEqual(sync_mod.resolve_api_key("os.environ/MISSING", env), "unused")
        self.assertEqual(sync_mod.resolve_api_key("unused", env), "unused")
        self.assertEqual(sync_mod.resolve_api_key(None, env), "unused")

    def test_fetch_url_construction(self):
        captured = {}

        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps({"data": [
                {"id": "m1", "max_model_len": 30000},
                {"id": "basalt-model", "context_length": 262144},
                {"id": "nested-model", "meta": {"n_ctx": 131072}},
            ]}).encode()

        orig_dns, orig_urlopen = socket.gethostbyname, sync_mod.urllib.request.urlopen
        try:
            socket.gethostbyname = lambda h: (_ for _ in ()).throw(socket.gaierror(h))

            def fake_urlopen(req, timeout=None):
                captured["url"] = req.full_url
                captured["auth"] = req.get_header("Authorization")
                return FakeResp()

            sync_mod.urllib.request.urlopen = fake_urlopen
            up, errs = sync_mod.fetch_upstream_models(
                "http://macstudio:8000/v1", "os.environ/OMLX_API_KEY",
                {"macstudio": "192.168.4.56"}, {"OMLX_API_KEY": "sekrit"})
            self.assertEqual(captured["url"], "http://192.168.4.56:8000/v1/models")
            self.assertEqual(captured["auth"], "Bearer sekrit")
            self.assertEqual(up, {
                "m1": 30000, "basalt-model": 262144, "nested-model": 131072,
            })
            self.assertEqual(errs, [])
        finally:
            socket.gethostbyname = orig_dns
            sync_mod.urllib.request.urlopen = orig_urlopen


class SyncEndToEndTests(unittest.TestCase):
    def _write_sample(self, text=SAMPLE):
        fh = tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False)
        fh.write(text)
        fh.close()
        self.addCleanup(os.unlink, fh.name)
        return fh.name

    def test_check_reports_drift(self):
        path = self._write_sample()
        orig = sync_mod.fetch_upstream_models
        try:
            sync_mod.fetch_upstream_models = fake_fetch
            report = sync_mod.sync(path, env_file=None, fix=False)
        finally:
            sync_mod.fetch_upstream_models = orig
        self.assertEqual(report["summary"]["checked"], 2)
        self.assertEqual(report["summary"]["drifted"], 2)
        by_name = {m["name"]: m for m in report["models"]}
        self.assertEqual(by_name["studio-inkling-mini"]["new"], 13616)
        self.assertEqual(by_name["matrix-coder"]["new"], 229376)
        self.assertTrue(by_name["studio-inkling-mini"]["drift"])
        # copywriter (no max_input) and embeddings (ollama) are not synced;
        # embeddings gets an explicit skip-warning
        self.assertNotIn("matrix-copywriter", by_name)
        self.assertNotIn("embeddings", by_name)
        self.assertTrue(any("embeddings" in w for w in report["warnings"]))

    def test_fix_rewrites_preserving_comments_and_is_idempotent(self):
        path = self._write_sample()
        orig = sync_mod.fetch_upstream_models
        try:
            sync_mod.fetch_upstream_models = fake_fetch
            first = sync_mod.sync(path, env_file=None, fix=True)
            self.assertEqual(first["summary"]["rewritten"], 2)
            self.assertEqual(first["errors"], [])
            text = open(path).read()
            # values updated
            self.assertIn("max_input_tokens: 13616", text)
            self.assertIn("max_input_tokens: 229376", text)
            # comments + formatting preserved byte-for-byte elsewhere
            self.assertIn("# comment header (must survive --fix byte-for-byte)", text)
            self.assertIn("# -- Inkling via OMLX ----------------", text)
            self.assertIn('api_key: "os.environ/OMLX_API_KEY"', text)
            self.assertIn("general_settings:", text)
            # second run: clean, nothing rewritten
            second = sync_mod.sync(path, env_file=None, fix=True)
            self.assertEqual(second["summary"]["drifted"], 0)
            self.assertEqual(second["summary"]["rewritten"], 0)
            self.assertEqual(second["errors"], [])
        finally:
            sync_mod.fetch_upstream_models = orig

    def test_blocked_models_are_skipped(self):
        blocked_sample = SAMPLE.replace(
            "      mode: chat" + chr(10) + "      max_input_tokens: 196608",
            "      mode: chat" + chr(10) + "      blocked: true" + chr(10) + "      max_input_tokens: 196608",
        )
        path = self._write_sample(blocked_sample)
        orig = sync_mod.fetch_upstream_models
        try:
            sync_mod.fetch_upstream_models = fake_fetch
            report = sync_mod.sync(path, env_file=None, fix=False)
        finally:
            sync_mod.fetch_upstream_models = orig
        self.assertEqual(report["skipped_blocked"], ["matrix-coder"])
        self.assertEqual(report["summary"]["checked"], 1)
        by_name = {m["name"]: m for m in report["models"]}
        self.assertNotIn("matrix-coder", by_name)
        self.assertFalse(any("qwen38-27b" in e for e in report["errors"]))

    def test_upstream_error_leaves_values_untouched(self):
        path = self._write_sample()
        orig = sync_mod.fetch_upstream_models

        def failing_fetch(base, key_raw, host_map, env, timeout=10):
            return {}, [base + ": fetch failed: simulated outage"]

        try:
            sync_mod.fetch_upstream_models = failing_fetch
            report = sync_mod.sync(path, env_file=None, fix=True)
        finally:
            sync_mod.fetch_upstream_models = orig
        self.assertTrue(report["errors"])
        self.assertEqual(report["summary"]["rewritten"], 0)
        text = open(path).read()
        self.assertIn("max_input_tokens: 128000", text)  # declared value intact
        self.assertIn("max_input_tokens: 196608", text)

    def test_upstream_model_missing_flagged(self):
        path = self._write_sample()
        orig = sync_mod.fetch_upstream_models
        try:
            sync_mod.fetch_upstream_models = lambda *a, **k: ({"some-other-model": 8192}, [])
            report = sync_mod.sync(path, env_file=None, fix=False)
        finally:
            sync_mod.fetch_upstream_models = orig
        statuses = {m["name"]: m["status"] for m in report["models"]}
        self.assertEqual(statuses.get("studio-inkling-mini"), "upstream-model-missing")
        self.assertEqual(statuses.get("matrix-coder"), "upstream-model-missing")
        self.assertGreaterEqual(report["summary"]["upstream_errors"], 2)

    def test_partial_outage_fixes_reachable_leaves_down_untouched(self):
        # Spec: "an outage must not corrupt config or block an unrelated
        # apply" — one upstream down must NOT abort the reachable model's fix.
        # Regression 2026-12-13: the broad `if report["errors"]` abort let a
        # down macstudio block the matrix-coder sync entirely.
        path = self._write_sample()
        orig = sync_mod.fetch_upstream_models

        def partial_fetch(base, key_raw, host_map, env, timeout=10):
            if "macstudio" in base:
                return {}, [base + ": fetch failed: simulated outage"]
            return fake_fetch(base, key_raw, host_map, env, timeout=timeout)

        try:
            sync_mod.fetch_upstream_models = partial_fetch
            report = sync_mod.sync(path, env_file=None, fix=True)
        finally:
            sync_mod.fetch_upstream_models = orig
        self.assertEqual(report["summary"]["rewritten"], 1)
        self.assertFalse(any("fix aborted" in e for e in report["errors"]))
        self.assertTrue(any("simulated outage" in e for e in report["errors"]))
        by_name = {m["name"]: m for m in report["models"]}
        self.assertEqual(by_name["studio-inkling-mini"]["status"], "upstream-unavailable")
        self.assertEqual(len([e for e in report["errors"] if "simulated outage" in e]), 1)
        self.assertFalse(any("Inkling-2-Mini-oQ4e-mtp' not found" in e for e in report["errors"]))
        text = open(path).read()
        self.assertIn("max_input_tokens: 229376", text)  # matrix-coder fixed
        self.assertIn("max_input_tokens: 128000", text)  # down model untouched


if __name__ == "__main__":
    unittest.main(verbosity=2)