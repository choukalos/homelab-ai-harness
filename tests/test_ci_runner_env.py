#!/usr/bin/env python3
"""Regression checks for least-privilege self-hosted CI runner configuration.

Run standalone: python3 tests/test_ci_runner_env.py
"""

import os
from pathlib import Path
import re
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "compose" / "compose.invest-hub.yml"
SHIMS = {
    "github-runner": ROOT / "compose" / "ci-env" / "invest-hub.env",
    "data-hub-runner": ROOT / "compose" / "ci-env" / "data-hub.env",
    "report-hub-runner": ROOT / "compose" / "ci-env" / "data-hub.env",
}
RUNNER_IMAGE = "myoung34/github-runner@sha256:dc6dddbb9b7009631bcd9574e1849dc7d16468117adc623cb35c0b146bc689ba"
REQUIRED = {
    "github-runner": {
        "GITHUB_ACCESS_TOKEN", "DATABASE_URL", "INVEST_ADMIN_EMAIL",
        "INVEST_ADMIN_PASSWORD", "INVEST_JWT_SECRET",
    },
    "data-hub-runner": {
        "GITHUB_ACCESS_TOKEN", "DH_APP_USER", "DH_APP_PASS",
        "DH_REPORTS_USER", "DH_REPORTS_PASS", "LITELLM_KEY_INTERNAL",
    },
    "report-hub-runner": {
        "GITHUB_ACCESS_TOKEN", "DH_APP_USER", "DH_APP_PASS",
        "DH_REPORTS_USER", "DH_REPORTS_PASS", "LITELLM_KEY_INTERNAL",
    },
}


class CiRunnerEnvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = yaml.safe_load(COMPOSE.read_text())["services"]

    def test_no_runner_mounts_the_whole_env_file(self):
        for name in SHIMS:
            volumes = self.services[name].get("volumes") or []
            self.assertFalse(
                any(str(v).startswith("/home/chuck/homelab/.env:") for v in volumes),
                name,
            )

    def test_runner_images_are_pinned_to_the_tested_version(self):
        for name in SHIMS:
            self.assertEqual(self.services[name].get("image"), RUNNER_IMAGE, name)

    def test_runner_gets_only_its_shim_read_only(self):
        for name, shim in SHIMS.items():
            volumes = self.services[name].get("volumes") or []
            expected = f"{shim}:/home/github-runner/work/.env:ro"
            self.assertIn(expected, volumes, name)
            self.assertNotIn("LITELLM_MASTER_KEY", str(volumes), name)

    def test_required_values_are_explicit_and_tz_is_optional(self):
        for name, required in REQUIRED.items():
            env = self.services[name].get("environment") or []
            entries = {str(item).split("=", 1)[0]: str(item) for item in env}
            for variable in required:
                self.assertIn(f"{variable}=${{{variable}}}", entries.get(variable, ""), name)
            self.assertIn("TZ", entries, name)
            self.assertNotIn("TZ=", entries["TZ"], name)

    def test_shims_contain_no_credential_assignments(self):
        for shim in set(SHIMS.values()):
            text = shim.read_text()
            self.assertNotRegex(text, r"(?m)^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*\S+")
            for variable in REQUIRED["github-runner" if shim.name == "invest-hub.env" else "data-hub-runner"]:
                self.assertIn(f": \"${{{variable}:?", text)
                self.assertIn(f"export {variable}", text)

    def test_shim_exports_values_and_fails_closed_when_missing(self):
        shim = SHIMS["github-runner"]
        values = {name: f"test-{name}" for name in REQUIRED["github-runner"]}
        command = "set -e; set -a; source \"$1\"; set +a; printf '%s' \"$DATABASE_URL\""
        result = subprocess.run(
            ["bash", "-c", command, "shim-test", str(shim)],
            env={**os.environ, **values}, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, values["DATABASE_URL"])

        missing = dict(values)
        del missing["DATABASE_URL"]
        result = subprocess.run(
            ["bash", "-c", "set -e; source \"$1\"", "shim-test", str(shim)],
            env={**os.environ, **missing}, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DATABASE_URL", result.stderr)


if __name__ == "__main__":
    unittest.main()
