#!/usr/bin/env python3
"""Host-side unit tests for skills/runner/context_diet.py (P1-3/P1-3a C1).

Standalone runner (host has no pytest under PEP 668):

    python3 skills/runner/tests/test_context_diet.py

Covers: the token-estimate heuristic, skill firing stats over the P2-1
trace store (window filter, per-skill buckets, empty-store degrade), MCP
tool-usage stats (tool_call counting + the inert-telemetry note), the
injected-description inventory (skill.yml + SKILL.md frontmatter parsing,
totals, overlap-pair detection), never_fired (proposal-trigger semantics),
first-turn components (AGENTS.md measurement, chat constant), report
rendering, and the CLI. Hermetic: temp trace store + temp repo root —
the production trace store and real catalogs are never touched except
where explicitly noted.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
REPO_ROOT = os.path.abspath(os.path.join(RUNNER_ROOT, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

import execution_traces as et  # noqa: E402
import context_diet as cd  # noqa: E402

ENV_KEYS = (
    "EXECUTION_TRACES_DIR", "MEMORY_PROFILE_DIR",
    "EXECUTION_TRACES_MAX_ROWS", "EXECUTION_TELEMETRY_MAX_ROWS",
)


class FakeJob:
    """Duck-typed Job stand-in (attribute access only)."""

    def __init__(self, **kw):
        self.job_id = kw.get("job_id", "job-1")
        self.skill = kw.get("skill", "media_film")
        self.status = kw.get("status", "completed")
        self.user_id = kw.get("user_id", "chuck")
        self.run_id = kw.get("run_id", "run-1")
        self.channel = kw.get("channel", "chat")
        self.created_at = kw.get("created_at")
        self.completed_at = kw.get("completed_at")
        self.error = kw.get("error")
        self.artifact_path = kw.get("artifact_path")
        self.model_alias = kw.get("model_alias")
        self.tool_bundle = kw.get("tool_bundle")
        self.checkpoint = kw.get("checkpoint")
        self.dry_run = False


def _mk_repo(tmp: Path) -> Path:
    """A fake repo root with two skills (yml) + two agent skills (md)."""
    root = tmp / "repo"
    (root / "skills" / "alpha_skill").mkdir(parents=True)
    (root / "skills" / "alpha_skill" / "skill.yml").write_text(
        "name: alpha_skill\n"
        "description: Produce alpha artifacts from prompts and configs\n",
        encoding="utf-8")
    (root / "skills" / "beta_skill").mkdir(parents=True)
    (root / "skills" / "beta_skill" / "skill.yml").write_text(
        "name: beta_skill\n"
        "description: Render beta reports from raw data sources\n",
        encoding="utf-8")
    (root / "agents-skills" / "digest-news").mkdir(parents=True)
    (root / "agents-skills" / "digest-news" / "SKILL.md").write_text(
        "---\nname: digest-news\n"
        "description: Daily news digest across interest areas\n---\n\nbody\n",
        encoding="utf-8")
    # Near-duplicate pair for the overlap detector (shared vocabulary).
    (root / "agents-skills" / "digest-media").mkdir(parents=True)
    (root / "agents-skills" / "digest-media" / "SKILL.md").write_text(
        "---\nname: digest-media\n"
        "description: Daily news digest across interest areas\n---\n\nbody\n",
        encoding="utf-8")
    # Cross-catalog duplicate: same skill (dash vs underscore) in both.
    (root / "skills" / "digest_news").mkdir(parents=True)
    (root / "skills" / "digest_news" / "skill.yml").write_text(
        "name: digest_news\n"
        "description: Daily news digest across interest areas\n",
        encoding="utf-8")
    (root / "AGENTS.md").write_text("# TOC\n" + "line\n" * 100,
                                    encoding="utf-8")
    return root


class DietTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        self.tmp = Path(tempfile.mkdtemp(prefix="p1-3-diet-"))
        os.environ["EXECUTION_TRACES_DIR"] = str(self.tmp / "traces")
        for k in ENV_KEYS:
            if k != "EXECUTION_TRACES_DIR":
                os.environ.pop(k, None)
        self.store = self.tmp / "store"
        self.store.mkdir()
        self.repo = _mk_repo(self.tmp)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class TestEstTokens(DietTestCase):
    def test_basic(self):
        self.assertEqual(cd.est_tokens(""), 0)
        self.assertEqual(cd.est_tokens(None), 0)
        self.assertEqual(cd.est_tokens("abcd"), 1)
        self.assertEqual(cd.est_tokens("abcde"), 2)
        self.assertEqual(cd.est_tokens("x" * 400), 100)

    def test_garbage_never_raises(self):
        class Weird:
            def __str__(self):
                raise RuntimeError("boom")
        # __str__ raising inside est_tokens must degrade, not explode.
        try:
            cd.est_tokens(Weird())
        except Exception:
            self.fail("est_tokens must never raise")


class TestSkillFiringStats(DietTestCase):
    def test_empty_store(self):
        stats = cd.skill_firing_stats(30, store_dir=self.store)
        self.assertEqual(stats["jobs_total"], 0)
        self.assertEqual(stats["by_skill"], {})
        self.assertEqual(stats["fired_skills"], [])

    def test_window_and_buckets(self):
        now = datetime.now(timezone.utc)
        et.record_job_terminal(
            FakeJob(job_id="j1", skill="media_film", status="completed",
                    created_at=(now - timedelta(hours=2)).isoformat(),
                    completed_at=now.isoformat()),
            store_dir=self.store)
        et.record_job_terminal(
            FakeJob(job_id="j2", skill="media_film", status="failed",
                    created_at=(now - timedelta(hours=1)).isoformat(),
                    completed_at=now.isoformat(), error="boom"),
            store_dir=self.store)
        et.record_job_terminal(
            FakeJob(job_id="j3", skill="song_create", status="cancelled",
                    created_at=(now - timedelta(minutes=5)).isoformat(),
                    completed_at=now.isoformat()),
            store_dir=self.store)
        stats = cd.skill_firing_stats(30, store_dir=self.store)
        self.assertEqual(stats["jobs_total"], 3)
        self.assertEqual(stats["by_skill"]["media_film"]["total"], 2)
        self.assertEqual(stats["by_skill"]["media_film"]["completed"], 1)
        self.assertEqual(stats["by_skill"]["media_film"]["failed"], 1)
        self.assertEqual(stats["by_skill"]["song_create"]["other"], 1)
        self.assertEqual(stats["fired_skills"],
                         ["media_film", "song_create"])

    def test_out_of_window_excluded(self):
        old = (datetime.now(timezone.utc)
               - timedelta(days=45)).isoformat()
        # A row recorded 45 days ago must fall outside a 30-day window.
        path = self.store / et.TRACE_FILENAME
        path.write_text(json.dumps({
            "kind": "job", "job_id": "old", "skill": "ghost_skill",
            "status": "completed", "recorded_at": old,
        }) + "\n", encoding="utf-8")
        stats = cd.skill_firing_stats(30, store_dir=self.store)
        self.assertEqual(stats["jobs_total"], 0)
        self.assertNotIn("ghost_skill", stats["by_skill"])


class TestMcpUsageStats(DietTestCase):
    def test_empty_with_note(self):
        stats = cd.mcp_usage_stats(30, store_dir=self.store)
        self.assertEqual(stats["tool_calls"], 0)
        self.assertIn("inert", stats["note"])

    def test_tool_call_counts(self):
        et.record_telemetry({"event": "tool_call", "tool": "memory_search",
                             "ok": True}, store_dir=self.store)
        et.record_telemetry({"event": "tool_call", "tool": "memory_search",
                             "ok": False}, store_dir=self.store)
        et.record_telemetry({"event": "model_usage", "model": "m1"},
                            store_dir=self.store)
        stats = cd.mcp_usage_stats(30, store_dir=self.store)
        self.assertEqual(stats["events_total"], 3)
        self.assertEqual(stats["tool_calls"], 2)
        self.assertEqual(stats["by_tool"]["memory_search"], 2)


class TestDescriptionInventory(DietTestCase):
    def test_parses_both_catalogs(self):
        inv = cd.description_inventory(self.repo)
        names = {e["name"] for e in inv["runner_catalog"]}
        self.assertEqual(names, {"alpha_skill", "beta_skill", "digest_news"})
        pi_names = {e["name"] for e in inv["pi_catalog"]}
        self.assertIn("digest-news", pi_names)
        self.assertGreater(inv["runner_total_tokens"], 0)
        self.assertGreater(inv["pi_total_tokens"], 0)

    def test_catalog_duplicates(self):
        inv = cd.description_inventory(self.repo)
        # digest_news (runner) vs digest-news (pi) = same skill.
        self.assertIn("digest_news", inv["catalog_duplicates"])
        # And it must NOT pollute the overlap pairs.
        pairs = {tuple(sorted((o["a"], o["b"]))) for o in inv["overlaps"]}
        for a, b in pairs:
            self.assertNotEqual(cd._norm_name(a), cd._norm_name(b))

    def test_overlap_detection(self):
        inv = cd.description_inventory(self.repo)
        pairs = {tuple(sorted((o["a"], o["b"]))) for o in inv["overlaps"]}
        # The two identical digest descriptions must pair.
        self.assertIn(("digest-media", "digest-news"), pairs)

    def test_bad_manifest_skipped(self):
        (self.repo / "skills" / "broken").mkdir(parents=True)
        (self.repo / "skills" / "broken" / "skill.yml").write_text(
            "\t: not: [valid", encoding="utf-8")
        inv = cd.description_inventory(self.repo)
        self.assertNotIn("broken",
                         {e["name"] for e in inv["runner_catalog"]})

    def test_missing_dirs_degrade(self):
        empty = self.tmp / "empty-repo"
        empty.mkdir()
        inv = cd.description_inventory(empty)
        self.assertEqual(inv["runner_catalog"], [])
        self.assertEqual(inv["pi_catalog"], [])


class TestNeverFired(DietTestCase):
    def test_semantics(self):
        self.assertEqual(cd.never_fired(["a", "b", "c"], ["b"]), ["a", "c"])
        self.assertEqual(cd.never_fired([], ["b"]), [])


class TestReport(DietTestCase):
    def test_components_measure_agents_md(self):
        comp = cd.first_turn_components(30, store_dir=self.store,
                                        repo_root=self.repo)
        self.assertGreater(
            comp["pi"]["root_context_file_agents_md_tokens"], 0)
        self.assertEqual(comp["pi"]["skill_catalog_count"], 2)
        self.assertEqual(comp["chat"]["system_prompt_tokens"] > 0, True)
        self.assertEqual(comp["chat"]["memory_block_default_budget_tokens"],
                         1500)

    def test_render_contains_sections(self):
        report = cd.build_report(30, store_dir=self.store,
                                 repo_root=self.repo)
        md = cd.render_report_md(report["components"], report["firing"],
                                 report["mcp"])
        for needle in ("# Context Budget Report", "First-turn composition",
                       "Skill firing", "MCP / tool usage",
                       "Injected-description inventory", "C1 gate status",
                       "PROPOSAL TRIGGER"):
            self.assertIn(needle, md)

    def test_cli_writes_file(self):
        out = self.tmp / "report.md"
        rc = cd.main(["report", "--days", "7", "--out", str(out)])
        self.assertEqual(rc, 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("# Context Budget Report", text)

    def test_cli_json(self):
        rc = cd.main(["report", "--days", "7", "--json"])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main(verbosity=0)