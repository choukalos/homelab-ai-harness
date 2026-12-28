#!/usr/bin/env python3
"""Regression checks for Caddy's least-privilege environment.

Run standalone: python3 tests/test_caddy_env.py
"""

from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "compose" / "compose.core.yml"
CADDYFILE = ROOT / "caddy" / "Caddyfile"
REQUIRED_KEYS = {"LITELLM_KEY_CHUCK", "LITELLM_KEY_DYLAN"}


class CaddyEnvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = yaml.safe_load(COMPOSE.read_text())["services"]["caddy"]
        cls.caddyfile_refs = set(re.findall(r"\{\$([A-Za-z_][A-Za-z0-9_]*)\}", CADDYFILE.read_text()))

    def test_no_whole_env_file_carrier(self):
        self.assertNotIn("env_file", self.service)

    def test_only_required_family_keys_are_explicit(self):
        entries = self.service.get("environment") or []
        names = {str(item).split("=", 1)[0] for item in entries}
        self.assertEqual(names, REQUIRED_KEYS)
        for item in entries:
            name = str(item).split("=", 1)[0]
            self.assertRegex(str(item), rf"^{name}=\$\{{{name}:\?[^}}]+\}}$")

    def test_caddyfile_references_have_required_entries(self):
        self.assertEqual(self.caddyfile_refs, REQUIRED_KEYS)


if __name__ == "__main__":
    unittest.main()
