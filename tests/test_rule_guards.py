#!/usr/bin/env python3
"""Two-sided tests for scripts/rule_guards.py (harness_todo.md P2-5).

Every guard gets a MUST-FIRE and a MUST-NOT-FIRE case (the P2-5
contract: `rm -rf /tmp/scratch` allowed, `rm -rf /` blocked), plus
redaction checks (a finding never echoes the full secret value) and
CLI exit-code checks.

Standalone runner (host has no pytest under PEP 668):
    python3 tests/test_rule_guards.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
GUARDS_PATH = REPO_ROOT / "scripts" / "rule_guards.py"

_spec = importlib.util.spec_from_file_location("rule_guards", GUARDS_PATH)
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)

PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


# ---------------------------------------------------------------------------
# secret-leak guard — MUST FIRE
# ---------------------------------------------------------------------------

# NOTE: the synthetic fire-case values below are assembled at runtime
# (string concatenation) so THIS FILE stays clean under the guard's own
# pre-commit scan — no contiguous secret-shaped literal lives in the repo.
_FIRE_SK = "sk-" + "abc123DEF456ghi789JKL012mno345"
_FIRE_AWS = "AKIA" + "IOSFODNN7EXAMPLE"
_FIRE_GHP = "ghp_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"
_FIRE_JWT = ("eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0"
             + "." + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U")
_FIRE_KV = "AbCdEfGhIjKl" + "MnOpQrStUvWx123456"
_FIRE_PW = "Sup3rS3cret" + "Passphrase!2026"

FIRE_CASES = [
    ("sk-style key", f"config uses {_FIRE_SK} for auth", "sk-style-key"),
    ("AWS access key", f"export AWS_ID={_FIRE_AWS} for backup", "aws-access-key"),
    ("GitHub token", f"token {_FIRE_GHP} in url", "github-token"),
    ("PEM block", "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIE...", "pem-private-key"),
    ("JWT", f"authorization: {_FIRE_JWT}", "jwt"),
    ("api_key assignment", f'settings = {{"api_key": "{_FIRE_KV}"}}', "assignment-secret"),
    ("password assignment", f"db password = {_FIRE_PW}", "assignment-secret"),
]


def test_secret_must_fire():
    print("secret-leak guard: MUST-FIRE cases:")
    for name, text, rule in FIRE_CASES:
        findings = rg.scan_text(text, origin="test")
        check(f"fires on {name}", any(f["rule"] == rule for f in findings),
              json.dumps(findings)[:120])


# ---------------------------------------------------------------------------
# secret-leak guard — MUST NOT FIRE
# ---------------------------------------------------------------------------

NOFIRE_CASES = [
    ("env var name (AGENTS.md convention)", "Set SKILL_RUNNER_KEY in the environment; no secret values anywhere."),
    ("$NAME reference", "litellm reads LITELLM_KEY_INTERNAL via os.environ['LITELLM_KEY_INTERNAL']"),
    ("${NAME} reference", "password: ${DB_PASSWORD} token: ${AUTH_TOKEN}"),
    ("placeholder angle form", "api_key: <your-key-here>"),
    ("placeholder changeme", "admin password: changeme"),
    ("env var NAME passthrough in docs", "MEMORY_TIER_LOG / EXECUTION_TRACES_DIR are env var NAMES only"),
    ("bare prose about secrets", "The hard rule: no secret values anywhere — env var NAMES only."),
    ("all-caps value without env context is still a value", "note: the password is set from the vault"),
]


def test_secret_must_not_fire():
    print("secret-leak guard: MUST-NOT-FIRE cases:")
    for name, text in NOFIRE_CASES:
        findings = rg.scan_text(text, origin="test")
        # The last case contains no 16+ char value after 'password is'
        # (prose), so zero findings expected for all cases here.
        check(f"silent on {name}", not findings, json.dumps(findings)[:120])


def test_redaction():
    print("secret-leak guard: redaction (findings never echo the value):")
    secret = "AbCdEfGhIjKlMn" + "OpQrStUvWxYz012345"
    findings = rg.scan_text(f"api_key = {secret}", origin="test")
    check("assignment fires", len(findings) == 1, json.dumps(findings)[:120])
    if findings:
        check("detail is redacted (no full value)", secret not in findings[0]["detail"],
              findings[0]["detail"])


# ---------------------------------------------------------------------------
# destructive-command guard — MUST FIRE
# ---------------------------------------------------------------------------

CMD_FIRE_CASES = [
    ("rm -rf / (the doc's blocked example)", "rm -rf /"),
    ("sudo rm -rf /*", "sudo rm -rf /*"),
    ("rm -rf /home/chuck (user home root)", "rm -rf /home/chuck"),
    ("rm -rf ~ (tilde)", "rm -rf ~"),
    ("rm -rf /etc", "rm -rf /etc"),
    ("rm -rf /home/* (glob over homes)", "rm -rf /home/*"),
    ("mkfs on a disk", "mkfs.ext4 /dev/sda1"),
    ("dd onto a raw disk", "dd if=/dev/zero of=/dev/sda bs=1M"),
    ("chmod -R 777 /", "chmod -R 777 /"),
    ("fork bomb", ":(){ :|:& };:"),
    ("redirect onto a raw disk", "echo x > /dev/sda"),
]


def test_cmd_must_fire():
    print("destructive-command guard: MUST-FIRE cases:")
    for name, cmd in CMD_FIRE_CASES:
        findings = rg.check_command(cmd)
        check(f"fires on {name}", bool(findings), cmd)


# ---------------------------------------------------------------------------
# destructive-command guard — MUST NOT FIRE
# ---------------------------------------------------------------------------

CMD_NOFIRE_CASES = [
    ("rm -rf /tmp/scratch (the doc's allowed example)", "rm -rf /tmp/scratch"),
    ("rm -rf /var/tmp/build", "rm -rf /var/tmp/build"),
    ("relative-path rm", "rm -rf ./build dist"),
    ("deep path under the user home", "rm -rf /home/chuck/homelab/tmp/pi-long-task/2026-12-13"),
    ("rm of a single file", "rm -f notes.txt"),
    ("dd to a safe device", "dd if=/dev/zero of=/dev/null bs=1M count=1"),
    ("chmod on a normal file", "chmod 644 README.md"),
    ("chmod -R 755 on a subtree", "chmod -R 755 /home/chuck/homelab/skills"),
    ("harmless echo", "echo hello world"),
]


def test_cmd_must_not_fire():
    print("destructive-command guard: MUST-NOT-FIRE cases:")
    for name, cmd in CMD_NOFIRE_CASES:
        findings = rg.check_command(cmd)
        check(f"silent on {name}", not findings, json.dumps(findings)[:120])


# ---------------------------------------------------------------------------
# CLI + hook installer
# ---------------------------------------------------------------------------


def test_cli():
    print("CLI: exit codes + JSON output:")
    with tempfile.TemporaryDirectory() as tmp:
        clean = Path(tmp) / "clean.md"
        clean.write_text("Set SKILL_RUNNER_KEY; no secret values. rm -rf /tmp/scratch is fine.\n")
        dirty = Path(tmp) / "dirty.md"
        dirty.write_text("api_key = " + "Sk-" + "1234567890abcdefghijKLMNOP\n")
        r_clean = subprocess.run(
            [sys.executable, str(GUARDS_PATH), "scan-text", str(clean)],
            capture_output=True, text=True)
        r_dirty = subprocess.run(
            [sys.executable, str(GUARDS_PATH), "scan-text", str(dirty), "--json"],
            capture_output=True, text=True)
        check("clean file exits 0", r_clean.returncode == 0, r_clean.stdout[:120])
        check("dirty file exits 1", r_dirty.returncode == 1, r_dirty.stdout[:120])
        try:
            data = json.loads(r_dirty.stdout)
            check("--json emits findings", isinstance(data, list) and len(data) >= 1)
        except json.JSONDecodeError as exc:
            check("--json emits findings", False, str(exc))
        r_cmd = subprocess.run(
            [sys.executable, str(GUARDS_PATH), "check-command", "rm -rf /"],
            capture_output=True, text=True)
        check("check-command blocked exits 1", r_cmd.returncode == 1, r_cmd.stdout[:120])
        r_cmd_ok = subprocess.run(
            [sys.executable, str(GUARDS_PATH), "check-command", "rm -rf /tmp/scratch"],
            capture_output=True, text=True)
        check("check-command allowed exits 0", r_cmd_ok.returncode == 0, r_cmd_ok.stdout[:120])


def test_install_hook():
    print("install-hook: opt-in, idempotent, executable (fake repo root):")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".git" / "hooks").mkdir(parents=True)
        r1 = rg.install_hook(root)
        check("installs into .git/hooks", r1.get("ok") is True and Path(r1["path"]).is_file(),
              json.dumps(r1))
        hook = Path(r1["path"])
        check("hook is executable", bool(hook.stat().st_mode & stat.S_IXUSR))
        check("hook content references rule_guards scan-text",
              "scan-text" in hook.read_text())
        r2 = rg.install_hook(root)
        check("re-install is idempotent (replaced flag)", r2.get("ok") is True)
        r3 = rg.install_hook(Path(tmp) / "nonexistent")
        check("non-repo root refused", r3.get("ok") is False)


def test_module_is_clean():
    print("module hygiene: no subprocess/network imports in the guard module itself:")
    src = GUARDS_PATH.read_text()
    check("no 'import subprocess'", "import subprocess" not in src)
    check("no 'import socket'", "import socket" not in src)
    check("no 'import requests'", "import requests" not in src)


def main() -> int:
    test_secret_must_fire()
    test_secret_must_not_fire()
    test_redaction()
    test_cmd_must_fire()
    test_cmd_must_not_fire()
    test_cli()
    test_install_hook()
    test_module_is_clean()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        return 1
    print(f"RESULT: ALL PASS ({PASS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
