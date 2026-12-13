#!/usr/bin/env python3
"""Self-healing error message scanner (P3-2).

harness_todo.md P3-2: "Sweep scripts/, skills/runner/, custom validators:
error text contains the fix (OpenAI: 'inject remediation instructions into
agent context')." This is the EXECUTABLE CONTROL for that rule — the audit
that produced it lives in docs/harness/SELF_HEALING_ERRORS.md.

What it checks (CONSERVATIVE — only obvious error-emission sites):

  Python:  raise X("...") / logger.error|warning|exception|critical("...")
           / sys.exit("...") / print("...", file=sys.stderr)
  Shell:   echo|printf lines carrying an error word near an exit

An error message "self-heals" when it carries a remediation hint:
  - an explicit marker:  fix: / run: / instead / → / => / remedy
  - a command or path an agent can act on:  `backticks`, python3 , cli/,
    scripts/, evals/, docker , bash , git , ./ , docs/
  - a pointer:  see / check / review / README / manual

Exemptions:
  - `# self-heal-ok` on the same line (for messages that genuinely cannot
    carry a fix, e.g. verbatim third-party passthrough) — the exemption is
    the audit trail; every use is a recorded judgment, not a default.
  - test files (test_*.py, tests/) — their strings are synthetic fixtures.

Modes:
  report (default): print findings, exit 0 — the backlog generator
  --gate:           exit 1 when findings exist (CI-style gate)
  --json:           machine-readable findings on stdout

Usage:
  python3 scripts/self_healing_scan.py                 # default surfaces
  python3 scripts/self_healing_scan.py path/to/file.py --json
  python3 scripts/self_healing_scan.py --gate          # exit 1 on findings
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent

# Default sweep surfaces (harness_todo.md P3-2): scripts/, skills/runner/,
# custom validators (evals/), plus the agent-facing cli/ helpers.
DEFAULT_SURFACES = ["scripts", "cli", "evals", "skills/runner"]
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
SKIP_NAME_PATTERNS = ("test_",)  # test files carry synthetic strings

# --- Python error-emission sites ------------------------------------------
_PY_SITES = [
    # raise SomeError("msg")  (also f-strings). `raise` must be at
    # statement position (line start, after `;`/`:`/`{`) — otherwise the
    # English word "raise" inside a message string false-positives.
    re.compile(r"(?:^|[;:{])\s*raise\s+[A-Za-z_][\w.]*(?:\([^)]*?\))?[\s,(]+(?:f|rf|fr)?([\"'])"),
    re.compile(r"(?:^|[;:{])\s*raise\s+[A-Za-z_][\w.]*\(\s*(?:f|rf|fr)?([\"'])"),
    # logger.error/warning/exception/critical("msg")
    re.compile(r"""logger\s*\.\s*(?:error|warning|warn|exception|critical)\s*\(\s*(?:f|rf|fr)?(["'])"""),
    # sys.exit("msg")
    re.compile(r"""sys\s*\.\s*exit\s*\(\s*(?:f|rf|fr)?(["'])"""),
    # print("msg", file=sys.stderr)
    re.compile(r"""print\s*\(\s*(?:f|rf|fr)?(["'])[^"']*\1\s*,\s*file\s*=\s*sys\.stderr"""),
]

# --- Shell error words (line must also be an echo/printf OR exit context) --
_SH_ERROR_WORD = re.compile(
    r"error|failed|failure|invalid|missing|refus|denied|not found|abort"
    r"|cannot|can't|must |required|unsupported|corrupt|timeout|timed",
    re.I)
_SH_ECHO = re.compile(r"""(?:echo|printf)\s+(?:-[\w]+\s+)?(["'])""")

# --- Remediation hints (a message passes when it carries one) --------------
_HINT_RE = re.compile(
    r"fix:|fix it|run:|instead|→|=>|remedy|remediat"
    r"|`|python3 |cli/|scripts/|evals/|docker |bash |git |sudo|\.sh\b|\.py\b"
    r"|see |check |review |docs/|README|manual|follow the|per docs"
    r"|`cli/|`scripts/|`python3|command:|use \d|use YYYY|\(use "
    r"|Set [A-Z_]+|set [A-Z_]+ in|[Cc]reate ",
    re.IGNORECASE,
)

_EXEMPT_RE = re.compile(r"self-heal-ok|self_heal_ok")

# Shell messages that are status/info, not errors demanding a fix.
_SH_INFO_RE = re.compile(r"nothing to do|captured ->|# HELP |# TYPE ", re.I)
# Report-content lines (markdown tables/headers, Prometheus metrics) carry
# error words as DATA, not as error messages — skip them.
_SH_REPORT_RE = re.compile(r"^(##|\|)|\{source=|\{\"|_total\{|signals_total")
# Exit-proximity: an error echo is real when an exit/return follows within
# a couple of lines (the error path) — status echoes mid-flow are skipped.
_SH_EXIT_NEXT = re.compile(r"^\s*(exit\b|return\s+[1-9])")
_SH_ECHO_NEXT = re.compile(r"^\s*(echo|printf)\b")


def _adjacent_fix(lines: list[str], idx: int) -> bool:
    """True when the next one or two lines are echo/printf lines that
    themselves carry a remediation hint (multi-line output blocks where
    the fix rides on the following line — agents read the full output,
    so the error text as a whole carries the fix)."""
    for k in range(1, 3):
        if idx + k >= len(lines):
            return False
        nxt = lines[idx + k]
        if not _SH_ECHO_NEXT.match(nxt):
            return False
        m = _SH_ECHO.search(nxt)
        if not m:
            return False
        msg = _extract_string(nxt, nxt.index(m.group(1), m.start()))
        if _HINT_RE.search(msg):
            return True
    return False


def _extract_string(line: str, start: int) -> str:
    """Extract the quoted string literal starting at `start` (the quote
    char position). Returns the literal content (single line only)."""
    quote = line[start]
    i = start + 1
    out: list[str] = []
    while i < len(line):
        ch = line[i]
        if ch == "\\":
            out.append(line[i:i + 2])
            i += 2
            continue
        if ch == quote:
            return "".join(out)
        out.append(ch)
        i += 1
    return "".join(out)  # unterminated (multi-line message) — take the line


def _continuation(lines: list[str], idx: int) -> str:
    """Implicit string concatenation: NEXT line(s) starting with a quote
    continue the message (common in raise/logger calls). Returns their
    content (best-effort, multi-line; stops at the first non-quote line).
    Quote positions are computed in the ORIGINAL lines (a stripped index
    would point at leading whitespace)."""
    out: list[str] = []
    j = idx + 1
    while j < len(lines):
        raw = lines[j]
        nxt = raw.strip()
        if nxt[:1] not in ("'", '"'):
            break
        out.append(_extract_string(raw, raw.index(nxt[0])))
        j += 1
    return " ".join(out)


def scan_python_file(path: Path) -> list[dict]:
    findings: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:  # noqa: BLE001
        return [{"file": str(path), "line": 0, "message": f"<unreadable: {exc}>",
                 "hint": False, "lang": "python"}]
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#") or _EXEMPT_RE.search(line):
            continue
        is_stderr_print = False
        for rx in _PY_SITES:
            m = rx.search(line)
            if not m:
                continue
            quote_pos = line.index(m.group(1), m.start())
            msg = _extract_string(line, quote_pos)
            # Multi-line messages: append implicit-concat continuations.
            msg += " " + _continuation(lines, lineno - 1)
            msg = " ".join(msg.split())
            if len(msg.strip()) < 8:
                continue  # not a real message (e.g. `raise X("")`)
            if "sys.stderr" in line and not _SH_ERROR_WORD.search(msg):
                is_stderr_print = True  # info-to-stderr, not an error site
            if is_stderr_print:
                break
            findings.append({
                "file": str(path), "line": lineno, "message": msg[:160],
                "hint": bool(_HINT_RE.search(msg)), "lang": "python",
            })
            break
    return findings


def scan_shell_file(path: Path) -> list[dict]:
    findings: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as exc:  # noqa: BLE001
        return [{"file": str(path), "line": 0, "message": f"<unreadable: {exc}>",
                 "hint": False, "lang": "shell"}]
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#") or _EXEMPT_RE.search(line):
            continue
        if not (stripped.startswith("echo") or stripped.startswith("printf")
                or "echo " in stripped):
            continue
        if not _SH_ERROR_WORD.search(line):
            continue
        m = _SH_ECHO.search(line)
        if not m:
            continue
        quote_pos = line.index(m.group(1), m.start())
        msg = _extract_string(line, quote_pos)
        if len(msg.strip()) < 8:
            continue
        # Status/info messages, report-content lines, and nested-echo
        # fragments are not error sites (the fragment case: `$(` command
        # substitution inside the echoed string — the real text lives in
        # the nested echo).
        if _SH_INFO_RE.search(msg) or "$(" in msg or _SH_REPORT_RE.search(msg):
            continue
        # Exit-proximity: only flag echoes on an error path (exit/return
        # within the next two lines) OR messages that are outright
        # commands-to-the-operator. Uppercase ERROR/FATAL/FAILED/ABORT
        # markers count case-SENSITIVELY (lowercase "failed logins" inside
        # a report heading is data, not an error path).
        near_exit = any(_SH_EXIT_NEXT.match(lines[lineno + k])
                        for k in range(1, 3) if lineno + k < len(lines))
        outright = re.search(
            r"must |cannot|can't|invalid|not found|refus|denied|unsupported"
            r"|corrupt|ERROR|FATAL|FAILED|ABORT", msg)
        if not (near_exit or outright):
            continue
        hint = bool(_HINT_RE.search(msg))
        if not hint:
            hint = _adjacent_fix(lines, lineno - 1)
        if hint:
            continue
        findings.append({
            "file": str(path), "line": lineno, "message": msg[:160],
            "hint": False, "lang": "shell",
        })
    return findings


def scan_file(path: Path) -> list[dict]:
    name = path.name
    if any(name.startswith(p) for p in SKIP_NAME_PATTERNS):
        return []
    if path.suffix == ".py":
        return scan_python_file(path)
    if path.suffix in (".sh", ""):  # extensionless = shell by repo convention
        return scan_shell_file(path)
    return []


def iter_target_files(roots: list[Path]) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
            continue
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            files.append(p)
    return files


def scan(roots: list[Path]) -> list[dict]:
    findings: list[dict] = []
    for f in iter_target_files(roots):
        if f.name == "self_healing_scan.py":
            continue  # the scanner's own patterns are not error messages
        findings.extend(scan_file(f))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", help="files/dirs to scan (default: scripts cli evals skills/runner)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when findings exist")
    ap.add_argument("--json", action="store_true", help="JSON output")
    args = ap.parse_args(argv)

    roots = [Path(p) for p in (args.paths or DEFAULT_SURFACES)]
    roots = [r if r.is_absolute() else REPO_ROOT / r for r in roots]
    findings = scan(roots)
    missing = [str(r) for r in roots if not r.exists()]
    if missing:
        print(f"WARNING: missing scan roots: {missing}", file=sys.stderr)

    unhealed = [f for f in findings if not f["hint"]]
    if args.json:
        print(json.dumps({"scanned_roots": [str(r) for r in roots],
                          "total_error_sites": len(findings),
                          "unhealed": unhealed}, indent=1))
    else:
        print(f"self-healing scan: {len(findings)} error-emission site(s), "
              f"{len(unhealed)} WITHOUT a remediation hint")
        for f in unhealed:
            loc = f"{f['file']}:{f['line']}"
            print(f"  {loc} [{f['lang']}] {f['message']!r}")
        if not unhealed:
            print("  (all error messages carry a remediation hint)")

    if args.gate and unhealed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
