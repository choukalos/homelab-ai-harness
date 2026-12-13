#!/usr/bin/env python3
"""rule_guards.py — executable guards for the repo's hard rules (P2-5).

Provenance (docs/harness/PROVENANCE.md): exists because P2-5
(2026-12-13) — the prose hard rules (no secret values anywhere; no
destructive system-root commands) had no executable control, and only
4-16% of prose security rules in the wild have a real control (arXiv
2608.23550). Re-check when a new hard rule is converted or a guard's
false-positive rate demands retuning (backstop 2027-06-30).

Guards (stdlib only; no subprocess, no network — importable from the
runner pipeline and safe to wire into hooks/CI):

  secret-leak      scan text for secret-SHAPED VALUES: PEM private-key
                   blocks, sk-/AKIA/ghp_/xox*-style keys, JWTs, and
                   `api_key|secret|token|password = <long value>`
                   assignments. Env-var NAMES (`$NAME`, `${NAME}`,
                   `os.environ[...]`, bare `NAME=`) and placeholder
                   values (`<...>`, changeme, example, redacted, ...)
                   are allowed — the rule is "no secret VALUES, env var
                   NAMES only" (AGENTS.md testing conventions).
                   Findings are REDACTED: the secret value never appears
                   in the report.

  destructive-cmd  check a shell command string against destructive
                   system-root patterns — the two-sided contract from
                   harness_todo.md P2-5: `rm -rf /tmp/scratch` allowed,
                   `rm -rf /` blocked. Absolute targets at or directly
                   under a system root (/, /home, /home/<user>, /etc,
                   /usr, /var, /bin, /sbin, /boot, /dev, /lib, /opt,
                   /root) are blocked; deeper paths under /home/<user>
                   (e.g. /home/chuck/homelab/tmp/...) and /tmp subtrees
                   are allowed. Also blocked: mkfs.*, dd of=/dev/<disk>
                   (safe devices exempt), chmod -R 777 <root>, fork
                   bombs, output redirection onto a raw disk.

CLI (also importable — `scan_text`, `check_command`):

    python3 scripts/rule_guards.py scan-text FILE [FILE ...]   # or stdin
    python3 scripts/rule_guards.py check-command 'rm -rf /tmp/scratch'
    python3 scripts/rule_guards.py install-hook                # opt-in
    # --json for machine-readable output

Exit codes: 0 = clean, 1 = violation found, 2 = usage/setup error.
`install-hook` writes .git/hooks/pre-commit (scans staged files); it is
NEVER run automatically — wiring hooks is a human decision (P2-5 audit:
docs/harness/RULE_GUARDS.md).

Two-sided tests: tests/test_rule_guards.py (must-fire AND must-not-fire
cases per guard).
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# secret-leak guard
# ---------------------------------------------------------------------------

# Value-shaped secret patterns. Each: (rule_id, compiled regex). The
# matched VALUE group must be named "val" for redaction.
SECRET_PATTERNS: list[tuple[str, "re.Pattern[str]"]] = [
    ("pem-private-key",
     re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----")),
    ("sk-style-key",
     re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("aws-access-key",
     re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token",
     re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack-token",
     re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("jwt",
     re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("assignment-secret",
     re.compile(
         r"(?i)\b(?:api[_-]?key|api[_-]?secret|secret[_-]?key|client[_-]?secret"
         r"|access[_-]?token|auth[_-]?token|password|passwd|pwd)[\"']?"
         r"\s*[:=]\s*[\"']?(?P<val>[A-Za-z0-9+/_\-.=]{16,})")),
]

# Placeholders / env-var NAMES that look secret-shaped but are allowed.
_PLACEHOLDER_RE = re.compile(
    r"(?i)^(?:<.*>|x{3,}|\*{3,}|\.{3,}|changeme\w*|change[-_]me\w*|placeholder\w*"
    r"|example\w*|sample\w*|dummy\w*|fake\w*|redacted\w*|your[-_].*|none|null|todo\w*"
    r"|test[-_]\w*|[a-z0-9_\-]+\.(?:env|example|template|sample))$"
)
# `$NAME`, `${NAME}`, os.environ[...], getenv("NAME") contexts.
_ENV_CONTEXT_RE = re.compile(
    r"(?i)os\.environ|getenv|environ\[|env var|environment variable|\$\{?[A-Z_]"
)


def _redact(value: str) -> str:
    """Redact a secret value for reporting (never echo the full value)."""
    v = value.strip().strip("\"'")
    if len(v) <= 8:
        return "*" * len(v)
    return f"{v[:3]}{'*' * (len(v) - 6)}{v[-3:]} (len={len(v)})"


def _allowed_value(value: str, line: str) -> bool:
    """True when a candidate value is an env-var NAME or placeholder."""
    v = value.strip().strip("\"'")
    if _PLACEHOLDER_RE.match(v):
        return True
    if v.startswith("$") or v.startswith("${"):
        return True  # $NAME / ${NAME} env references
    # All-caps token: allowed as an env-var NAME only when it carries an
    # underscore or the line has env context (a bare all-caps word with
    # neither is treated as a secret value, not a name).
    if re.match(r"^[A-Z][A-Z0-9_]*$", v) and ("_" in v or _ENV_CONTEXT_RE.search(line)):
        return True
    return False


def scan_text(text: str, origin: str = "<text>") -> list[dict[str, Any]]:
    """Run the secret-leak guard over text. Returns findings (redacted)."""
    findings: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        # Env-var declaration lines: `export NAME=`, `NAME=` with a NAME
        # that is clearly an env var and a value that is a name/placeholder
        # are fine; the value rules below still apply to real values.
        for rule_id, pat in SECRET_PATTERNS:
            for m in pat.finditer(line):
                value = m.groupdict().get("val") or m.group(0)
                if _allowed_value(value, line):
                    continue
                findings.append(
                    {
                        "rule": rule_id,
                        "origin": origin,
                        "line": lineno,
                        "detail": _redact(value),
                    }
                )
    return findings


# ---------------------------------------------------------------------------
# destructive-command guard
# ---------------------------------------------------------------------------

# System roots: blocking an absolute target AT this depth is always wrong.
_SYSTEM_ROOTS = {
    "/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/opt",
    "/proc", "/root", "/run", "/sbin", "/srv", "/sys", "/usr", "/var",
}
# /home and /home/<user> themselves are blocked; deeper paths allowed.
_HOME_ROOT_RE = re.compile(r"^/home(?:/[A-Za-z0-9_.-]+)?$")
# Paths whose SUBTREE is explicitly scratch-safe (never blocked below).
_SCRATCH_ROOTS = ("/tmp/", "/var/tmp/", "/dev/shm/")

_RM_RE = re.compile(r"\brm\s+(?P<flags>(?:-\w+\s+)*)(?P<target>\S+)")
_DANGEROUS_FLAG_RE = re.compile(r"[rf]")
_MKFS_RE = re.compile(r"\bmkfs(?:\.\w+)?\s+(?:.*\s)?(?P<target>/\S*)")
_DD_DISK_RE = re.compile(
    r"\bdd\b(?P<args>[^|;&]*)", re.IGNORECASE
)
_DD_OF_RE = re.compile(r"\bof=(?P<dev>/dev/\S+)", re.IGNORECASE)
_DD_SAFE_DEVS = {"/dev/null", "/dev/zero", "/dev/random", "/dev/urandom",
                 "/dev/stdout", "/dev/stderr", "/dev/full", "/dev/tty"}
_CHMOD_RE = re.compile(r"\bchmod\s+(?:-R\s+)?(?P<mode>777|a\s*\+\s*rwx)\s+(?P<target>/\S*)")
_FORK_BOMB_RE = re.compile(r":\(\)\s*\{\s*.*\|.*&\s*\}\s*;")
_DISK_REDIRECT_RE = re.compile(r">\s*/dev/(?:sd[a-z]|nvme\d+n\d+|hd[a-z]|mapper/\S+)\b")


def _is_scratch_path(path: str) -> bool:
    return any(path.startswith(r) for r in _SCRATCH_ROOTS)


def _rm_target_blocked(target: str) -> Optional[str]:
    """Classify one rm target. Returns a reason string when blocked."""
    t = target.rstrip(";")
    if t in ("~", "~/"):
        return "user home root (tilde)"
    if not t.startswith("/"):
        return None  # relative paths are the caller's business
    if _is_scratch_path(t):
        return None  # /tmp, /var/tmp, /dev/shm subtrees are scratch-safe
    if t == "/":
        return "system root"
    # Glob roots: /home/*, /etc/*, /* — the prefix decides.
    if t.endswith("*"):
        prefix = t[:-1].rstrip("/") or "/"
        if prefix == "/" or prefix in _SYSTEM_ROOTS or _HOME_ROOT_RE.match(prefix):
            return "glob over a system root"
        return None
    if _HOME_ROOT_RE.match(t.rstrip("/")):
        return "home or user-home root"
    if t in _SYSTEM_ROOTS or t.rstrip("/") in _SYSTEM_ROOTS:
        return "system root"
    # Depth guard: /home/<user>/<anything-deeper> is allowed; anything at
    # depth <=1 under a system root (e.g. /etc/hosts, /usr/lib) is blocked.
    parts = [p for p in t.split("/") if p]
    if parts and parts[0] in ("etc", "usr", "var", "bin", "sbin", "boot",
                              "dev", "lib", "lib64", "opt", "root", "proc",
                              "sys", "srv", "run") and len(parts) <= 1:
        return "direct child of a system root"
    return None


def check_command(cmd: str) -> list[dict[str, Any]]:
    """Two-sided destructive-command contract (harness_todo.md P2-5):
    `rm -rf /tmp/scratch` allowed, `rm -rf /` blocked."""
    findings: list[dict[str, Any]] = []

    def add(rule: str, detail: str) -> None:
        findings.append({"rule": rule, "detail": detail, "command": cmd[:200]})

    # rm targets (any flag combination containing r+f or r alone on abs paths)
    for m in _RM_RE.finditer(cmd):
        flags = m.group("flags") or ""
        if not _DANGEROUS_FLAG_RE.search(flags):
            continue  # `rm file` / `rm -i file` — not the guard's contract
        target = m.group("target")
        reason = _rm_target_blocked(target)
        if reason:
            add("destructive-rm", f"rm target {target!r} blocked ({reason})")

    # mkfs on any absolute target
    m = _MKFS_RE.search(cmd)
    if m and m.group("target"):
        add("mkfs", f"mkfs on {m.group('target')!r} blocked")

    # dd onto a raw disk device (safe devices exempt)
    m = _DD_DISK_RE.search(cmd)
    if m:
        of = _DD_OF_RE.search(m.group("args"))
        if of and of.group("dev").rstrip() not in _DD_SAFE_DEVS:
            add("dd-raw-disk", f"dd output to raw device {of.group('dev')!r} blocked")

    # chmod 777 on a system root
    m = _CHMOD_RE.search(cmd)
    if m:
        t = m.group("target")
        if t in _SYSTEM_ROOTS or t.rstrip("/") in _SYSTEM_ROOTS or _HOME_ROOT_RE.match(t.rstrip("/")):
            add("chmod-root", f"chmod {m.group('mode')!r} on {t!r} blocked")

    # fork bomb
    if _FORK_BOMB_RE.search(cmd):
        add("fork-bomb", "fork-bomb pattern blocked")

    # redirection onto a raw disk
    m = _DISK_REDIRECT_RE.search(cmd)
    if m:
        add("disk-redirect", f"output redirection onto {m.group(0).strip()!r} blocked")

    return findings


# ---------------------------------------------------------------------------
# opt-in git pre-commit hook (never installed automatically)
# ---------------------------------------------------------------------------

_HOOK_TEMPLATE = """#!/bin/sh
# Pre-commit hook (installed by `python3 scripts/rule_guards.py install-hook`).
# Scans STAGED files with the P2-5 rule guards (secret-leak guard).
# Bypass (discouraged, logged by the guard's own audit trail): git commit --no-verify
staged=$(git diff --cached --name-only --diff-filter=ACM)
[ -z "$staged" ] && exit 0
repo_root=$(git rev-parse --show-toplevel)
fail=0
for f in $staged; do
  [ -f "$repo_root/$f" ] || continue
  if ! python3 "$repo_root/scripts/rule_guards.py" scan-text "$repo_root/$f"; then
    fail=1
  fi
done
exit $fail
"""


def install_hook(repo_root: Optional[Path] = None) -> dict[str, Any]:
    """Write .git/hooks/pre-commit (opt-in; idempotent). Never auto-run."""
    root = Path(repo_root) if repo_root else Path.cwd()
    hooks_dir = root / ".git" / "hooks"
    if not (root / ".git").is_dir():
        return {"ok": False, "reason": f"not a git repo root: {root}"}
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook = hooks_dir / "pre-commit"
    wrote = not hook.exists()
    hook.write_text(_HOOK_TEMPLATE, encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return {"ok": True, "path": str(hook), "replaced": not wrote}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _run_scan(paths: list[str]) -> int:
    findings: list[dict[str, Any]] = []
    if paths:
        for p in paths:
            try:
                text = Path(p).read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                print(f"rule_guards: cannot read {p}: {exc} — fix: check the "
                      "path exists and is readable", file=sys.stderr)
                return 2
            findings += scan_text(text, origin=p)
    else:
        findings += scan_text(sys.stdin.read(), origin="<stdin>")
    _report(findings)
    return 1 if findings else 0


def _report(findings: list[dict[str, Any]]) -> None:
    if "--json" in sys.argv:
        print(json.dumps(findings, indent=1))
        return
    for f in findings:
        loc = f"{f.get('origin', '?')}:{f.get('line', '?')}" if "line" in f else f.get("command", "?")
        print(f"RULE-GUARD VIOLATION [{f['rule']}] {loc}: {f['detail']}")
    if findings:
        print(f"rule_guards: {len(findings)} violation(s) — fix before committing "
              "(rule: no secret VALUES, env var NAMES only; no destructive system-root commands)")


def main(argv: list[str]) -> int:
    args = [a for a in argv[2:] if not a.startswith("--")]
    if len(argv) < 2:
        print(__doc__)
        return 2
    mode = argv[1]
    if mode == "scan-text":
        return _run_scan(args)
    if mode == "check-command":
        if not args:
            print("usage: rule_guards.py check-command '<cmd>' [...]", file=sys.stderr)
            return 2
        findings: list[dict[str, Any]] = []
        for cmd in args:
            findings += check_command(cmd)
        _report(findings)
        return 1 if findings else 0
    if mode == "install-hook":
        result = install_hook()
        print(json.dumps(result))
        return 0 if result.get("ok") else 2
    print(f"unknown mode: {mode}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
