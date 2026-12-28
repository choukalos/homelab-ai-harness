#!/usr/bin/env python3
"""Standalone deterministic tests for the AI landscape pipeline.

Run from the repository root with:
    python3 skills/ai_landscape_local_ai/test_skill.py
No pytest, network, Docker, Thor, or credentials are required.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_DIR = Path(__file__).resolve().parent
REPO_ROOT = SKILL_DIR.parent.parent
sys.path.insert(0, str(SKILL_DIR))

import collector  # noqa: E402
import report  # noqa: E402
import sanitize  # noqa: E402
import skill  # noqa: E402
import validation  # noqa: E402


NOW = "2026-12-01T10:00:00Z"


def fixture(name: str) -> dict:
    return json.loads((SKILL_DIR / "fixtures" / name).read_text(encoding="utf-8"))


class AILandscapeTest(unittest.TestCase):
    def test_reviewed_inputs_validate_and_reject_unmapped_sources(self):
        registry = collector.load_json(SKILL_DIR / "sources.json")
        watchlist = collector.load_json(SKILL_DIR / "watchlist.json")
        baseline = collector.load_json(SKILL_DIR / "baseline.json")
        self.assertEqual(validation.validate_inputs(registry, watchlist, baseline), [])
        invalid = copy.deepcopy(registry)
        invalid["sources"][0]["watchlist_model_id"] = "not-a-reviewed-model"
        errors = validation.validate_inputs(invalid, watchlist, baseline)
        self.assertTrue(any("not reviewed" in error for error in errors))

    def test_seed_fixtures_validate_and_keep_unresolved_hardware_excluded(self):
        for name in ("snapshot_current.json", "snapshot_previous.json"):
            self.assertEqual(validation.validate_snapshot(fixture(name)), [], name)
        baseline = json.loads((SKILL_DIR / "baseline.json").read_text(encoding="utf-8"))
        for item in baseline["hardware"]:
            if item["identity_status"] == "unresolved":
                self.assertTrue(item["excluded_from_calculations"], item["hardware_id"])
                self.assertIsNone(item["model_part_number"], item["hardware_id"])
                self.assertEqual(item["price_observations"], [], item["hardware_id"])
        self.assertEqual(len(baseline["hardware"]), 8)

    def test_dry_run_writes_private_artifacts_and_comparable_deltas(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = skill.run({
                "dry_run": True, "fixture": "current", "previous_fixture": "previous",
                "artifact_dir": str(root / "private"), "public_root": str(root / "public"), "now": NOW,
            })
            self.assertEqual(result.get("status"), "completed", result)
            self.assertFalse(result["published"])
            self.assertTrue(result["qa"]["passed"])
            markdown = Path(result["artifact_path"])
            html_path = Path(result["html_artifact_path"])
            json_path = Path(result["json_artifact_path"])
            history_path = Path(result["snapshot_history_path"])
            for path in (markdown, html_path, json_path, history_path):
                self.assertTrue(path.is_file(), path)
            self.assertIn("20261201T100000Z", markdown.name)
            raw_files = list((root / "private" / "raw").rglob("*"))
            self.assertGreater(len([p for p in raw_files if p.is_file()]), 5)
            html_text = html_path.read_text(encoding="utf-8")
            for token in ("<caption>", 'scope="col"', 'role="img"', "overflow-x:auto", "Source register"):
                self.assertIn(token, html_text)
            self.assertNotIn("<script", html_text.lower())
            self.assertIn("1899", html_text)
            self.assertIn("1999", html_text)
            # Historical chart/delta citations retain their actual source
            # records instead of degrading to an unresolved citation.
            self.assertIn("nvidia-rtx-5090-previous", html_text)
            self.assertIn("fixture-previous-20261101", html_text)
            markdown_text = markdown.read_text(encoding="utf-8")
            self.assertIn("Numeric provenance register", markdown_text)
            self.assertIn("Numeric provenance register", html_text)
            self.assertIn("fixture-current-20261201", markdown_text)
            artifact = json.loads(json_path.read_text(encoding="utf-8"))
            snapshot = artifact["snapshot"]
            self.assertEqual(validation.validate_snapshot(snapshot), [])
            self.assertFalse(any(key in {"composite_score", "composite_hotness", "hotness_score", "overall_score"}
                                 for _, key, _ in validation._walk_keys(snapshot)))
            # Every numeric source observation has a complete provenance record.
            numeric = list(validation.iter_numeric_provenance(snapshot))
            self.assertGreater(len(numeric), 10)
            for label, provenance in numeric:
                for key in ("source_id", "source_url", "observed_at", "metric", "methodology", "snapshot_id"):
                    self.assertTrue(provenance.get(key), (label, key, provenance))
                self.assertEqual(provenance["snapshot_id"], snapshot["snapshot_id"], label)
            deltas = artifact["deltas"]
            gpt_eval = next(d for d in deltas if d.get("model_id") == "openai/gpt-5.1" and d.get("metric") == "artificial_analysis_intelligence_index")
            self.assertEqual(gpt_eval["status"], "comparable")
            self.assertAlmostEqual(gpt_eval["delta"], 0.8)
            claude_eval = next(d for d in deltas if d.get("model_id") == "anthropic/claude-opus-4.6" and d.get("metric") == "artificial_analysis_intelligence_index")
            self.assertEqual(claude_eval["status"], "not_comparable")
            self.assertIsNone(claude_eval["delta"])
            price_delta = next(d for d in deltas if d.get("hardware_id") == "rtx-5090")
            self.assertEqual(price_delta["status"], "comparable")
            self.assertEqual(price_delta["delta"], 100)
            new_entrant = next(d for d in deltas if d.get("model_id") == "google/gemini-3.1-pro-preview")
            self.assertEqual(new_entrant["status"], "new_entrant")
            series = artifact["price_series"]
            rtx_series = next(group for group in series if group["hardware_id"] == "rtx-5090")
            self.assertEqual([point["price_usd"] for point in rtx_series["points"]], [1899.0, 1999.0])
            self.assertFalse((root / "public" / "briefs").exists())

    def test_public_projection_drops_private_fields_and_fails_closed(self):
        current = fixture("snapshot_current.json")
        private = copy.deepcopy(current)
        private.pop("fixture_note", None)
        private["sources"][0]["capture_file"] = "/home/chuck/data/media/ai_landscape_local_ai/raw/private.txt"
        public = sanitize.sanitize_public_snapshot(private)
        with self.assertRaises(sanitize.PublicSanitizationError):
            sanitize.sanitize_public_snapshot(current)
        self.assertNotIn("capture_file", json.dumps(public))
        self.assertNotIn("/home/chuck", json.dumps(public))
        malicious = copy.deepcopy(current)
        malicious["models"][0]["name"] = "private /home/chuck/credentials"
        with self.assertRaises(sanitize.PublicSanitizationError):
            sanitize.sanitize_public_snapshot(malicious)
        for text in ("/home/chuck/data/private", "/etc/passwd", "file:///home/chuck/data/private", "file:///etc/passwd", "raw capture", "raw/private.txt", "capture_file", "snapshot_history", "api_key", "LITELLM_API_KEY=example", "<script>alert(1)</script>", "<meta http-equiv=\"refresh\" content=\"0;url=x\">"):
            self.assertTrue(sanitize.scan_public_text(text), text)
        self.assertFalse(sanitize.scan_public_text("https://huggingface.co/Qwen/Qwen3-32B/raw/main/README.md"))
        records = sanitize.sanitize_public_source_records([{
            "source_id": "public-source", "url": "https://example.com/source",
            "observed_at": NOW, "methodology": "public", "accessibility": "ok",
            "capture_file": "/home/chuck/private/raw.txt",
        }])
        self.assertNotIn("capture_file", json.dumps(records))
        self.assertNotIn("/home/chuck", json.dumps(records))
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(sanitize.PublicSanitizationError):
                skill.publish_html("<html><script>alert(1)</script></html>", Path(temporary), "2026-11")
            self.assertFalse((Path(temporary) / "briefs").exists())

    def test_successful_publish_writes_latest_and_dated_atomically(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            public_root = root / "public"
            html_text = "<!doctype html><html lang=\"en\"><body><table><caption>Brief</caption><tr><th scope=\"col\">Source</th></tr><tr><td>https://example.com</td></tr></table></body></html>"
            first = skill.publish_html(html_text, public_root, "2026-11")
            self.assertFalse(first["duplicate"])
            target = public_root / "briefs" / "ai-landscape-local-ai"
            self.assertEqual((target / "latest.html").read_text(encoding="utf-8"), html_text)
            self.assertEqual((target / "2026-11.html").read_text(encoding="utf-8"), html_text)
            second = skill.publish_html(html_text, public_root, "2026-11")
            self.assertTrue(second["duplicate"])
            with self.assertRaises(ValueError):
                skill.publish_html(html_text, public_root, "../escape")
            with self.assertRaises(ValueError):
                skill.publish_html(html_text, public_root, "2026-13")
            with self.assertRaises(sanitize.PublicSanitizationError):
                skill.publish_html(html_text, public_root / ".." / "escape", "2026-11")
            self.assertFalse((root / "escape").exists())
            outside = root / "outside.html"
            outside.write_text("private", encoding="utf-8")
            (target / "latest.html").unlink()
            (target / "latest.html").symlink_to(outside)
            with self.assertRaises(sanitize.PublicSanitizationError):
                skill.publish_html(html_text, public_root, "2026-11")

    def test_fixture_names_cannot_traverse(self):
        with self.assertRaises(ValueError):
            skill._load_fixture("../baseline.json")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            private = root / "private"
            private.mkdir()
            outside = root / "outside.json"
            outside.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                skill._load_snapshot_path(str(outside), private)
            link = private / "linked.json"
            link.symlink_to(outside)
            with self.assertRaises(ValueError):
                skill._load_snapshot_path(str(link), private)

    def test_failed_qa_or_sanitization_prevents_publication(self):
        for mode in ("validation", "sanitization"):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                bad = fixture("snapshot_current.json")
                bad.pop("fixture_note", None)  # exercise QA/sanitization, not the fixture gate
                if mode == "validation":
                    bad["models"][0]["popularity"][0]["value"] = "not-a-number"
                else:
                    bad["models"][0]["name"] = "private /home/chuck/context"
                result = skill.run({
                    "snapshot": bad, "publish": True, "artifact_dir": str(root / "private"),
                    "public_root": str(root / "public"), "now": NOW,
                })
                self.assertFalse(result["published"], result)
                self.assertTrue(result.get("error"), result)
                self.assertFalse((root / "public" / "briefs" / "ai-landscape-local-ai" / "latest.html").exists())

    def test_explicit_collection_timeouts_override_registry_defaults(self):
        registry = {"collection_policy": {"timeout_seconds": 99, "max_workers": 8, "max_bytes_per_capture": 100},
                    "sources": [{"source_id": "test-source", "url": "https://example.com/data.json", "kind": "web", "enabled": True, "methodology": "test"}]}
        seen = []

        class Response:
            status = 200
            headers = {"Content-Type": "application/json"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self, limit):
                return b"{}"

        def fake_urlopen(request, timeout):
            seen.append(timeout)
            return Response()

        with tempfile.TemporaryDirectory() as temporary, mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            captures = collector.fetch_sources(registry, Path(temporary), "test", timeout_seconds=3, max_workers=1)
        self.assertEqual(seen, [3.0])
        self.assertEqual(captures[0]["record"]["accessibility"], "ok")
        insecure = copy.deepcopy(registry)
        insecure["sources"][0]["url"] = "http://example.com/data.json"
        with tempfile.TemporaryDirectory() as temporary, mock.patch("urllib.request.urlopen") as urlopen:
            blocked = collector.fetch_sources(insecure, Path(temporary), "insecure")
        self.assertEqual(blocked[0]["record"]["accessibility"], "error")
        urlopen.assert_not_called()

    def test_non_stacking_cooldown_and_force(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            params = {
                "fixture": "current", "artifact_dir": str(root / "private"),
                "public_root": str(root / "public"), "now": NOW,
            }
            first = skill.run(params)
            self.assertEqual(first.get("status"), "completed", first)
            second = skill.run(params)
            self.assertEqual(second.get("status"), "skipped", second)
            self.assertIn("cooldown", second.get("reason", ""))
            forced = skill.run({**params, "force": True})
            self.assertEqual(forced.get("status"), "completed", forced)

    def test_openrouter_normalization_uses_exact_ids_and_separate_proxy_metric(self):
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        source = {"source_id": "openrouter-rankings-md", "url": "https://openrouter.ai/rankings.md", "methodology": "weekly API tokens"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        capture = {
            "record": {"source_id": "openrouter-rankings-md", "observed_at": NOW, "methodology": "weekly API tokens", "publication_date": None},
            "text": "1. [Claude Opus 4.6](https://openrouter.ai/anthropic/claude-opus-4.6) — 117.7T tokens/week\n2. [Unknown](https://openrouter.ai/not-in-watchlist) — 1T tokens/week",
        }
        observations = collector.normalize_openrouter_rankings(capture["text"], snapshot, capture, watchlist)
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["model_id"], "anthropic/claude-opus-4.6")
        self.assertEqual(observations[0]["value"], 117.7e12)
        self.assertEqual(observations[0]["metric"], "openrouter_weekly_tokens")
        # A known display name cannot rescue an unknown source identifier.
        capture["text"] = "1. [Claude Opus 4.6](https://openrouter.ai/not-in-watchlist) — 117.7T tokens/week"
        self.assertEqual(collector.normalize_openrouter_rankings(capture["text"], snapshot, capture, watchlist), [])

    def test_openrouter_html_fallback_requires_explicit_token_usage(self):
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        source = {"source_id": "openrouter-html", "url": "https://openrouter.ai/rankings", "methodology": "HTML weekly tokens"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        capture = {"record": {"source_id": source["source_id"], "observed_at": NOW, "methodology": source["methodology"], "publication_date": None}}
        text = '<a href="/anthropic/claude-opus-4.6">Claude Opus 4.6</a><span>117.7T tokens/week</span><a href="/unknown/model">Unknown</a><span>9T tokens/week</span>'
        observations = collector.normalize_openrouter_rankings_html(text, snapshot, capture, watchlist)
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["model_id"], "anthropic/claude-opus-4.6")
        self.assertEqual(observations[0]["value"], 117.7e12)

    def test_artificial_analysis_requires_version_and_hardware_normalization_is_exact(self):
        source = {"source_id": "artificial-analysis-models", "url": "https://artificialanalysis.ai/models", "methodology": "labelled scores"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        capture = {
            "record": {"source_id": "artificial-analysis-models", "observed_at": NOW, "methodology": "labelled scores", "publication_date": None, "accessibility": "ok"},
            "text": '<div data-model-id="openai/gpt-5.1" data-metric="artificial_analysis_intelligence_index" data-value="39.8" data-evaluation-version="AA-2026-12" data-as-of="2026-12-01"></div><div data-model-id="qwen/qwen3-32b" data-value="31.5"></div>',
            "json": None,
        }
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        warnings = []
        observations = collector._normalize_artificial_analysis(capture, snapshot, watchlist, warnings)
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["as_of"], "2026-12-01T00:00:00Z")
        self.assertTrue(warnings)
        baseline = json.loads((SKILL_DIR / "baseline.json").read_text(encoding="utf-8"))
        hardware = copy.deepcopy(next(h for h in baseline["hardware"] if h["hardware_id"] == "rtx-5090"))
        hardware["price_observations"] = []
        hardware_snapshot = {"snapshot_id": "test"}
        nv_source = {"source_id": "nvidia-rtx-5090", "url": "https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5090/", "methodology": "official offer"}
        nv_capture = {
            "record": {"source_id": "nvidia-rtx-5090", "url": nv_source["url"], "observed_at": NOW, "methodology": nv_source["methodology"], "accessibility": "ok", "publication_date": None},
            "text": '<script type="application/ld+json">{"@type":"Product","name":"NVIDIA GeForce RTX 5090","offers":{"price":"1999","priceCurrency":"USD"}}</script><p>GPU Memory 32 GB GDDR7</p>',
        }
        collector._normalize_hardware(nv_capture, hardware_snapshot, hardware, [])
        self.assertEqual(hardware["price_observations"][0]["price_usd"], 1999.0)
        self.assertEqual(hardware["vram_gb"], 32)
        self.assertIsNone(hardware["memory_gb"])
        wrong_sku = copy.deepcopy(hardware)
        wrong_sku["price_observations"] = []
        wrong_capture = copy.deepcopy(nv_capture)
        wrong_capture["text"] = wrong_capture["text"].replace("RTX 5090", "RTX 5080").replace("32 GB", "64 GB")
        collector._normalize_hardware(wrong_capture, hardware_snapshot, wrong_sku, [])
        self.assertEqual(wrong_sku["price_observations"], [])
        self.assertEqual(wrong_sku["vram_gb"], 32)
        no_products = copy.deepcopy(wrong_capture)
        no_products["text"] = "<p>NVIDIA GeForce RTX 5080 GPU Memory 64 GB GDDR7</p>"
        no_product_sku = copy.deepcopy(hardware)
        no_product_sku["price_observations"] = []
        collector._normalize_hardware(no_products, hardware_snapshot, no_product_sku, [])
        self.assertEqual(no_product_sku["price_observations"], [])
        self.assertEqual(no_product_sku["vram_gb"], 32)

    def test_normalize_snapshot_preserves_seed_observations_without_relabeling(self):
        registry = json.loads((SKILL_DIR / "sources.json").read_text(encoding="utf-8"))
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        baseline = json.loads((SKILL_DIR / "baseline.json").read_text(encoding="utf-8"))
        current = fixture("snapshot_current.json")
        definitions = {source["source_id"]: source for source in registry["sources"]}
        captures = []
        for source in current["sources"]:
            capture_name = source.get("fixture_capture")
            raw_path = SKILL_DIR / "fixtures" / "raw" / capture_name if capture_name else None
            if raw_path is None or not raw_path.exists():
                continue
            record = {key: value for key, value in source.items() if key != "fixture_capture"}
            definition = definitions.get(source["source_id"], {"source_id": source["source_id"], "kind": source["kind"]})
            captures.append({
                "definition": definition, "record": record, "body": raw_path.read_bytes(),
                "text": raw_path.read_text(encoding="utf-8", errors="replace"),
                "json": json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.suffix == ".json" else None,
            })
        snapshot = collector.normalize_snapshot(
            registry, watchlist, baseline, captures, "normalized-test", NOW, current["reporting_period"],
        )
        self.assertEqual(validation.validate_snapshot(snapshot), [])
        for hardware_id in ("rtx-5000", "rtx-6000"):
            seeded = next(item for item in snapshot["hardware"] if item["hardware_id"] == hardware_id)
            original = next(item for item in baseline["hardware"] if item["hardware_id"] == hardware_id)
            self.assertEqual(seeded["snapshot_id"], baseline["baseline_id"])
            self.assertEqual(seeded["source_id"], "seed-" + original["source_id"])
            self.assertEqual(seeded["observed_at"], original["observed_at"])
        rtx = next(item for item in snapshot["hardware"] if item["hardware_id"] == "rtx-5090")
        self.assertEqual({point["snapshot_id"] for point in rtx["price_observations"]},
                         {baseline["baseline_id"], "normalized-test"})
        series = report.collect_price_series([snapshot])
        rtx_series = next(group for group in series if group["hardware_id"] == "rtx-5090")
        self.assertEqual(len(rtx_series["points"]), 2)
        self.assertTrue(all(point["price_usd"] is not None for point in rtx_series["points"]))
        # A seed-only row is a historical observation and an explicit current
        # gap, never a newly invented current price delta.
        rtx["price_observations"] = [p for p in rtx["price_observations"] if p["snapshot_id"] == baseline["baseline_id"]]
        rtx_delta = next(d for d in report.build_deltas(snapshot, fixture("snapshot_previous.json")) if d.get("hardware_id") == "rtx-5090")
        self.assertEqual(rtx_delta["status"], "missing_current")
        self.assertIsNone(rtx_delta["delta"])

    def test_new_entrant_flags_expire_after_the_review_month(self):
        registry = json.loads((SKILL_DIR / "sources.json").read_text(encoding="utf-8"))
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        baseline = json.loads((SKILL_DIR / "baseline.json").read_text(encoding="utf-8"))
        december = {"previous_month": "2026-11", "current_month": "2026-12", "start": "2026-11-01", "end": "2026-12-01"}
        january = {"previous_month": "2026-12", "current_month": "2027-01", "start": "2026-12-01", "end": "2027-01-01"}
        dec_snapshot = collector.normalize_snapshot(registry, watchlist, baseline, [], "dec-test", NOW, december)
        jan_snapshot = collector.normalize_snapshot(registry, watchlist, baseline, [], "jan-test", "2027-01-01T10:00:00Z", january)
        self.assertTrue(any(model["new_entrant"] for model in dec_snapshot["models"]))
        self.assertFalse(any(model["new_entrant"] for model in jan_snapshot["models"]))

    def test_reddit_signals_require_one_explicit_workflow_mapping(self):
        source = {"source_id": "reddit-test", "url": "https://www.reddit.com/r/LocalLLaMA/new.json", "methodology": "explicit workflow mapping"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        record = {"source_id": source["source_id"], "observed_at": NOW, "methodology": source["methodology"], "publication_date": None, "accessibility": "ok"}
        capture = {
            "record": record,
            "definition": {"workflow_map": {"flux": "black-forest-labs/FLUX.1-schnell", "stable diffusion": "stabilityai/stable-diffusion-3.5-large"}},
            "json": {"data": {"children": [
                {"data": {"title": "Flux local workflow", "score": 4, "num_comments": 2, "created_utc": 1767225600}},
                {"data": {"title": "Flux and Stable Diffusion", "score": 8, "num_comments": 3, "created_utc": 1767225600}},
                {"data": {"title": "Unrelated", "score": 9, "num_comments": 4, "created_utc": 1767225600}},
            ]}},
        }
        signals = collector._normalize_reddit(capture, snapshot)
        self.assertEqual(len(signals), 2)
        self.assertTrue(all(item["model_id"] == "black-forest-labs/FLUX.1-schnell" for item in signals))
        self.assertEqual({item["metric"] for item in signals}, {"reddit_post_score", "reddit_post_comments"})

    def test_artificial_analysis_initial_models_keep_version_and_as_of_provenance(self):
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        source = {"source_id": "artificial-analysis-models", "url": "https://artificialanalysis.ai/models", "methodology": "public initialModels"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        payload = json.dumps({"initialModels": [
            {"slug": "kimi-k3-1-pro", "name": "Kimi K3.1 Pro (Max)", "releaseDate": "2026-10-23", "intelligenceIndex": 43.25},
            {"slug": "not-in-reviewed-watchlist", "name": "Unknown", "intelligenceIndex": 99},
        ]}, separators=(",", ":"))
        escaped = payload.replace('"', chr(92) + '"')
        capture = {
            "record": {"source_id": source["source_id"], "observed_at": NOW, "methodology": source["methodology"], "publication_date": None, "accessibility": "ok"},
            "text": '<script>self.__next_f.push([1,"' + escaped + '"])</script><p>Intelligence Index v9.8.7</p>',
            "json": None,
        }
        warnings = []
        observations = collector._normalize_artificial_analysis(capture, snapshot, watchlist, warnings)
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["model_id"], "moonshotai/kimi-k3.1-pro")
        self.assertEqual(observations[0]["source_model_id"], "kimi-k3-1-pro")
        self.assertEqual(observations[0]["evaluation_version"], "v9.8.7")
        self.assertEqual(observations[0]["as_of"], NOW)
        self.assertNotEqual(observations[0]["as_of"], "2026-10-23")
        self.assertFalse(warnings)
        # Removing the explicit version must not turn a score into a
        # versionless or fabricated evaluation observation.
        capture["text"] = capture["text"].replace("Intelligence Index v9.8.7", "Intelligence Index")
        warnings = []
        self.assertEqual(collector._normalize_artificial_analysis(capture, snapshot, watchlist, warnings), [])
        self.assertTrue(warnings)

    def test_exact_source_aliases_are_case_sensitive(self):
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        source = {"source_id": "hugging-face-kimi", "url": "https://huggingface.co/api/models/moonshotai/Kimi-K3.1-Pro", "methodology": "catalog downloads"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        record = {"source_id": source["source_id"], "observed_at": NOW, "methodology": source["methodology"], "publication_date": None, "accessibility": "ok"}
        exact = {"record": record, "json": [{"id": "moonshotai/Kimi-K3.1-Pro", "downloads": 1234}]}
        observations = collector._normalize_hugging_face(exact, snapshot, watchlist)
        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0]["source_model_id"], "moonshotai/Kimi-K3.1-Pro")
        wrong_case = {"record": record, "json": [{"id": "MOONSHOTAI/KIMI-K3.1-PRO", "downloads": 1234}]}
        self.assertEqual(collector._normalize_hugging_face(wrong_case, snapshot, watchlist), [])
        ambiguous = copy.deepcopy(watchlist)
        ambiguous["entries"].append({"model_id": "other/model", "name": ambiguous["entries"][0]["name"]})
        self.assertIsNone(collector._match_model("", ambiguous["entries"][0]["name"], ambiguous))
        scoped = copy.deepcopy(watchlist)
        scoped["entries"][0]["catalog_aliases"] = {"hugging_face": "shared-alias"}
        scoped["entries"][1]["catalog_aliases"] = {"artificial_analysis": "shared-alias"}
        self.assertEqual(
            collector._match_model("shared-alias", "", scoped, "artificial_analysis")["model_id"],
            scoped["entries"][1]["model_id"],
        )
        self.assertIsNone(collector._match_model("shared-alias", "", scoped, "openrouter"))

    def test_charts_separate_metrics_and_preserve_price_gaps(self):
        current = fixture("snapshot_current.json")
        popularity_html = report.model_chart_html(current["models"], "popularity")
        evaluation_html = report.model_chart_html(current["models"], "evaluations")
        self.assertGreater(popularity_html.count("<svg"), 1)
        self.assertGreater(evaluation_html.count("<svg"), 1)
        self.assertIn("openrouter_weekly_tokens", popularity_html)
        self.assertIn("huggingface_downloads", popularity_html)
        # A missing current observation is a null gap, never a copied price.
        def snap(snapshot_id, observed_at, prices):
            return {"snapshot_id": snapshot_id, "generated_at": observed_at, "hardware": [{
                "hardware_id": "rtx-test", "model_part_number": "Exact GPU SKU",
                "identity_status": "resolved", "excluded_from_calculations": False,
                "observed_at": observed_at, "source_id": "source", "source_url": "https://example.com/spec",
                "methodology": "test", "price_status": "captured" if prices else "unknown",
                "price_observations": [{"observed_at": observed_at, "price_usd": prices, "currency": "USD",
                    "source_id": "source", "source_url": "https://example.com/spec", "metric": "manufacturer_list_price_usd",
                    "methodology": "test", "snapshot_id": snapshot_id, "status": "captured"}] if prices else [],
            }]}
        series = report.collect_price_series([snap("one", "2026-11-01T00:00:00Z", 100), snap("two", "2026-12-01T00:00:00Z", None)])
        points = series[0]["points"]
        self.assertEqual([point["price_usd"] for point in points], [100, None])
        self.assertEqual(points[-1]["status"], "unknown")

    def test_model_requirements_are_explicit_and_unresolved_stay_unknown(self):
        watchlist = json.loads((SKILL_DIR / "watchlist.json").read_text(encoding="utf-8"))
        baseline = json.loads((SKILL_DIR / "baseline.json").read_text(encoding="utf-8"))
        source = {"source_id": "model-card-test", "url": "https://huggingface.co/qwen/qwen3-32b", "methodology": "captured model card"}
        snapshot = {"snapshot_id": "test", "sources": [source]}
        record = {"source_id": source["source_id"], "observed_at": NOW, "methodology": source["methodology"], "publication_date": None, "accessibility": "ok"}
        capture = {"record": record, "definition": {"watchlist_model_id": "qwen/qwen3-32b"},
                   "json": {"id": "Qwen/Qwen3-32B", "requirements": {"precision": "FP8", "vram_gb": 32}},
                   "text": ""}
        warnings = []
        rows = collector._normalize_model_requirements(capture, snapshot, watchlist, baseline["hardware"], warnings)
        self.assertEqual(len(rows), len(baseline["hardware"]))
        resolved = next(row for row in rows if row["hardware_id"] == "rtx-5090")
        self.assertEqual(resolved["vram_requirement_gb"], 32)
        self.assertEqual(resolved["deployment"], "unknown")
        unresolved = next(row for row in rows if row["hardware_id"] == "halo-strix-128gb")
        self.assertIsNone(unresolved["vram_requirement_gb"])
        self.assertEqual(unresolved["confidence"], "unverifiable")
        # Capacity language is not a requirement; an explicit requirement is.
        text_capture = {"record": record, "definition": {"watchlist_model_id": "qwen/qwen3-32b"},
                        "json": {"id": "Qwen/Qwen3-32B"}, "text": "This GPU has 32 GB VRAM."}
        self.assertEqual(collector._normalize_model_requirements(text_capture, snapshot, watchlist, baseline["hardware"], []), [])
        text_capture["text"] = "Local inference requires 32 GB VRAM and 128 GB system RAM."
        text_rows = collector._normalize_model_requirements(text_capture, snapshot, watchlist, baseline["hardware"], [])
        text_resolved = next(row for row in text_rows if row["hardware_id"] == "rtx-5090")
        self.assertEqual(text_resolved["vram_requirement_gb"], 32)
        self.assertEqual(text_resolved["memory_requirement_gb"], 128)
        html_capture = {"record": record, "definition": {"watchlist_model_id": "qwen/qwen3-32b"},
                        "json": None, "text": "<html><body>Local inference requires 16 GB VRAM and 64 GB system RAM.</body></html>"}
        html_rows = collector._normalize_model_requirements(html_capture, snapshot, watchlist, baseline["hardware"], [])
        self.assertEqual(next(row for row in html_rows if row["hardware_id"] == "rtx-5090")["vram_requirement_gb"], 16)
        wrong_identity = copy.deepcopy(capture)
        wrong_identity["json"]["id"] = "not-the-reviewed-model"
        self.assertEqual(collector._normalize_model_requirements(
            wrong_identity, snapshot, watchlist, baseline["hardware"], []
        ), [])

    def test_price_delta_does_not_blend_different_sources(self):
        current = fixture("snapshot_current.json")
        previous = fixture("snapshot_previous.json")
        previous_rtx = next(item for item in previous["hardware"] if item["hardware_id"] == "rtx-5090")
        previous_rtx["price_observations"][-1]["source_url"] = "https://retailer.example/rtx-5090"
        deltas = report.build_deltas(current, previous)
        rtx_delta = next(item for item in deltas if item.get("hardware_id") == "rtx-5090")
        self.assertEqual(rtx_delta["status"], "not_comparable")
        self.assertIsNone(rtx_delta["delta"])

    def test_fixture_publication_is_blocked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = skill.run({"fixture": "current", "publish": True, "artifact_dir": str(root / "private"),
                                "public_root": str(root / "public"), "now": NOW})
            self.assertFalse(result["published"])
            self.assertIn("fixture publication blocked", result.get("error", ""))
            self.assertFalse((root / "public" / "briefs").exists())
            # A live current run must not borrow synthetic previous-fixture
            # values into a public delta/chart either.
            with mock.patch("skill.fetch_sources", return_value=[]):
                history_result = skill.run({
                    "previous_fixture": "previous", "publish": True,
                    "artifact_dir": str(root / "live-private"), "public_root": str(root / "live-public"),
                    "now": NOW,
                })
            self.assertFalse(history_result["published"])
            self.assertIn("fixture history publication blocked", history_result.get("error", ""))
            self.assertFalse((root / "live-public" / "briefs").exists())

    def test_live_path_validates_inputs_and_snapshot_string_uses_confined_loader(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch("skill.fetch_sources", return_value=[]) as fetch:
                live = skill.run({
                    "artifact_dir": str(root / "live-private"), "public_root": str(root / "live-public"),
                    "now": NOW,
                })
            self.assertEqual(live.get("status"), "completed", live)
            self.assertTrue(fetch.called)

            private = root / "path-private"
            private.mkdir()
            snapshot_path = private / "input.json"
            snapshot_path.write_text(json.dumps(fixture("snapshot_current.json")), encoding="utf-8")
            loaded = skill.run({
                "snapshot": str(snapshot_path), "artifact_dir": str(private),
                "public_root": str(root / "path-public"), "now": NOW,
            })
            self.assertEqual(loaded.get("status"), "completed", loaded)
            outside = root / "outside.json"
            outside.write_text("{}", encoding="utf-8")
            blocked = skill.run({
                "snapshot": str(outside), "artifact_dir": str(private),
                "public_root": str(root / "blocked-public"), "now": NOW, "force": True,
            })
            self.assertTrue(blocked.get("error"), blocked)
            self.assertFalse(blocked["published"])

    def test_public_publish_uses_projection_rendering_not_private_html(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshot = fixture("snapshot_current.json")
            snapshot.pop("fixture_note", None)
            real_render = report.render_html

            def inject_private_marker(value, *args):
                rendered = real_render(value, *args)
                if value.get("quality") is not None:
                    return rendered + "<p>/home/chuck/private-render-marker</p>"
                return rendered

            with mock.patch("report.render_html", side_effect=inject_private_marker):
                result = skill.run({
                    "snapshot": snapshot, "publish": True, "artifact_dir": str(root / "private"),
                    "public_root": str(root / "public"), "now": NOW,
                })
            self.assertTrue(result.get("published"), result)
            published = Path(result["published_path"]).read_text(encoding="utf-8")
            self.assertNotIn("/home/chuck/private-render-marker", published)
            self.assertNotIn("/home/chuck", published)

    def test_scheduler_entry_is_disabled_until_cutover(self):
        schedules = json.loads((REPO_ROOT / "scheduler" / "schedules.json").read_text(encoding="utf-8"))["schedules"]
        entry = next(item for item in schedules if item["id"] == "monthly-ai-landscape-local-ai-brief")
        self.assertEqual(entry["cron"], "0 10 1 * *")
        self.assertEqual(entry["timezone"], "America/Chicago")
        self.assertEqual(entry["params"], {"publish": True})
        self.assertFalse(entry["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
