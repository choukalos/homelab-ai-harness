#!/usr/bin/env python3
"""Regression tests for the D8 artifact parser embedded in the surface scan.

Run directly (host convention, no pytest required):
    python3 tests/test_security_surface_probe_ingest.py

The parser is intentionally kept inline in security-surface-scan.sh so the
scan remains a single operational script. These tests execute that exact
embedded Python rather than a copy of its logic.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = Path(__file__).resolve().parent.parent
SCAN = REPO / "scripts" / "security-surface-scan.sh"


def parser_source() -> str:
    text = SCAN.read_text()
    start = text.index('  out="$(python3 - "$FINDINGS_DIR/probe.zip"')
    marker = "<<'PYEOF'"
    code_start = text.index(marker, start) + len(marker)
    code_end = text.index("\nPYEOF", code_start)
    # The first line contains the shell redirections after the here-doc marker.
    return text[code_start:code_end].split("\n", 1)[1]


def result(run: str, *, failing: bool = False) -> dict:
    checks = [
        {"check": "llm.no-key-401", "expected": "401", "actual": "401", "status": "pass"},
        {"check": "siri.health-200", "expected": "200", "actual": "200", "status": "pass"},
    ]
    if failing:
        checks[0]["status"] = "fail"
        checks[0]["actual"] = "500"
    return {
        "run": run,
        "pass": 1 if failing else 2,
        "fail": 1 if failing else 0,
        "checks": checks,
    }


class PortalGitTests(unittest.TestCase):
    def test_remote_timeout_uses_git_with_scoped_safe_directory(self):
        text = SCAN.read_text()
        self.assertIn(
            'git -c safe.directory="$INTEGRITY_WORKTREE" -C "$INTEGRITY_WORKTREE" "$@"',
            text,
        )
        self.assertIn(
            'timeout 20 git -c safe.directory="$INTEGRITY_WORKTREE"',
            text,
        )
        self.assertNotIn('timeout 20 portal_git', text)


class ProbeIngestTests(unittest.TestCase):
    def run_parser(self, current: dict, previous: dict | None, raw: str | None = None):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "probe.zip"
            snapshot = root / "probe-last.json"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("probe-results.json", raw if raw is not None else json.dumps(current))
            if previous is not None:
                snapshot.write_text(json.dumps(previous))
            proc = subprocess.run(
                [sys.executable, "-", str(archive), str(snapshot), "fixture-run"],
                input=parser_source(), text=True, capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout, json.loads(snapshot.read_text())

    def test_repeat_all_pass_emits_acknowledgement_not_empty_output(self):
        previous = result("2026-12-22T01:00:00Z")
        current = result("2026-12-22T06:00:00Z")
        stdout, snapshot = self.run_parser(current, previous)
        lines = stdout.splitlines()
        self.assertEqual(len(lines), 1, stdout)
        self.assertTrue(lines[0].startswith("status\td8-probes\t"), lines[0])
        self.assertIn("2/2 passing checks", lines[0])
        self.assertEqual(snapshot["run"], current["run"])

    def test_failed_check_still_emits_anomaly_and_acknowledgement(self):
        previous = result("2026-12-22T01:00:00Z")
        current = result("2026-12-22T06:00:00Z", failing=True)
        stdout, _ = self.run_parser(current, previous)
        self.assertIn("anomaly\td8-probes\tNEW external probe FAILED", stdout)
        self.assertIn("status\td8-probes\t", stdout)
        self.assertNotIn("parse produced no output", stdout)

    def test_malformed_artifact_emits_parse_note(self):
        current = result("2026-12-22T06:00:00Z")
        stdout, _ = self.run_parser(current, current, raw="{not json")
        self.assertIn("note\td8-probes\tartifact parse failed", stdout)
        self.assertNotIn("parse produced no output", stdout)

    def test_wrong_json_shape_is_rejected_cleanly(self):
        current = result("2026-12-22T06:00:00Z")
        stdout, _ = self.run_parser(current, current, raw="[]")
        self.assertIn("artifact parse failed", stdout)
        self.assertIn("checks list", stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
