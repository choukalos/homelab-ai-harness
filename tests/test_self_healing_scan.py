#!/usr/bin/env python3
"""Standalone host tests for scripts/self_healing_scan.py (P3-2).

Run:  python3 tests/test_self_healing_scan.py   (no pytest — host convention)

Two-sided per the repo testing rules:
  MUST-FIRE   — error-emission sites whose text carries no remediation hint
                are reported (the backlog generator finds real violations).
  MUST-NOT-FIRE — hinted messages, exemptions, report content, info-level
                stderr, and test fixtures are NOT reported (the scanner does
                not cry wolf).
Plus: CLI modes (--json / --gate / report) and the P3-2 completion claim
itself — the shipped tree (scripts/, cli/, evals/, skills/runner/) scans
clean.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCANNER = REPO / "scripts" / "self_healing_scan.py"

spec = importlib.util.spec_from_file_location("self_healing_scan", SCANNER)
shs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shs)

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL: {name}" + (f" — {detail}" if detail else ""))


def scan_text(text: str, lang: str) -> list[dict]:
    """Scan an in-memory source snippet via a temp file. Returns ALL
    findings (hinted and unhinted)."""
    suffix = ".py" if lang == "python" else ".sh"
    with tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False) as fh:
        fh.write(text)
        path = Path(fh.name)
    try:
        return shs.scan_file(path)
    finally:
        path.unlink(missing_ok=True)


def unhealed(findings: list[dict]) -> list[dict]:
    return [x for x in findings if not x["hint"]]


# --- MUST-FIRE: unhinted error sites are reported --------------------------

f = scan_text('raise ValueError("disk full")\n', "python")
check("py raise unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('logger.error("connection refused")\n', "python")
check("py logger.error unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('logger.warning("job %s failed", job_id)\n', "python")
check("py logger.warning unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('sys.exit("config missing")\n', "python")
check("py sys.exit unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('print("ETIMEDOUT after 30s", file=sys.stderr)\n', "python")
check("py stderr print unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('raise RuntimeError(f"quota exceeded for {user}")\n', "python")
check("py f-string raise unhinted fires", len(unhealed(f)) == 1, str(f))

f = scan_text('echo "ERROR: database is down"\nexit 1\n', "shell")
check("sh echo error near exit fires", len(unhealed(f)) == 1, str(f))

f = scan_text('echo "cannot continue: lock held"\n', "shell")
check("sh echo cannot-continue fires", len(unhealed(f)) == 1, str(f))

# --- MUST-NOT-FIRE: hinted / exempt / non-error sites -----------------------

f = scan_text('raise ValueError("disk full — fix: free space and re-run")\n',
              "python")
check("py raise hinted passes", len(unhealed(f)) == 0, str(f))

f = scan_text('logger.error("no key — fix: set LITELLM_KEY in .env")\n',
              "python")
check("py logger hinted (fix: set env) passes", len(unhealed(f)) == 0, str(f))

f = scan_text('logger.warning("bad input — see docs/harness/README.md")\n',
              "python")
check("py logger hinted (see docs) passes", len(unhealed(f)) == 0, str(f))

f = scan_text('logger.error("db down — fix: check docker logs skill-runner")\n',
              "python")
check("py logger hinted (docker) passes", len(unhealed(f)) == 0, str(f))

f = scan_text('raise ValueError("no users — fix: pass --users chuck")\n',
              "python")
check("py raise hinted (cli flag) passes", len(unhealed(f)) == 0, str(f))

f = scan_text(
    'raise ValueError("bad config — "\n'
    '                "fix: correct the JSON")\n', "python")
check("py implicit-concat hint on continuation passes",
      len(unhealed(f)) == 0, str(f))

f = scan_text(
    'logger.warning("write failed — "\n'
    '               "fix: check the "\n'
    '               "dir is writable")\n', "python")
check("py multi-fragment continuation hint passes",
      len(unhealed(f)) == 0, str(f))

f = scan_text(
    'raise MemoryTimeout("op timed out — "\n'
    '                    "fix: check DB load / raise the "\n'
    '                    "timeout in config")\n', "python")
check("py prose 'raise the' inside string does not false-fire",
      len(unhealed(f)) == 0, str(f))

f = scan_text('print("INFO: starting up", file=sys.stderr)\n', "python")
check("py info-to-stderr passes", len(unhealed(f)) == 0, str(f))

f = scan_text('logger.debug("failed to do thing")\n', "python")
check("py logger.debug is not an error site", len(unhealed(f)) == 0, str(f))

f = scan_text('raise ValueError("")\n', "python")
check("py empty message passes", len(unhealed(f)) == 0, str(f))

f = scan_text(
    'echo "ERROR: snapshot failed:"\n'
    'echo "fix: check Qdrant is up"\n'
    'exit 1\n', "shell")
check("sh adjacent fix line passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "ERROR: internal"\nexit 1\n'
              '# self-heal-ok (verbatim passthrough)\n', "shell")
# the exemption marker must be ON the echoed line to apply
f2 = scan_text('echo "ERROR: internal" # self-heal-ok (passthrough)\nexit 1\n',
               "shell")
check("sh self-heal-ok marker passes", len(unhealed(f2)) == 0, str(f2))
check("sh marker on wrong line still fires", len(unhealed(f)) == 1, str(f))

f = scan_text('echo "# HELP metric description"\necho "# TYPE metric gauge"\n',
              "shell")
check("sh prometheus HELP/TYPE passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "## auth.log trends (failed logins)"\n', "shell")
check("sh markdown report heading passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "| svc | FAIL | handshake failed |"\n', "shell")
check("sh markdown table row passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "$(cmd) failed"\n', "shell")
check("sh nested-echo fragment passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "nothing to do"\n', "shell")
check("sh status message passes", len(unhealed(f)) == 0, str(f))

f = scan_text('echo "all jobs completed"\n', "shell")
check("sh info echo passes", len(unhealed(f)) == 0, str(f))

# test files are exempt (synthetic fixtures)
with tempfile.TemporaryDirectory() as td:
    tf = Path(td) / "test_synthetic.py"
    tf.write_text('raise ValueError("deliberately unhinted")\n')
    check("test_*.py file exempt", len(shs.scan_file(tf)) == 0)

# --- CLI modes ---------------------------------------------------------------

r = subprocess.run([sys.executable, str(SCANNER), "--json"],
                   capture_output=True, text=True, cwd=str(REPO))
check("--json exits 0", r.returncode == 0, r.stderr[:200])
try:
    doc = json.loads(r.stdout)
    check("--json shape", "unhealed" in doc and "total_error_sites" in doc)
except json.JSONDecodeError as exc:
    check("--json parses", False, str(exc))

r = subprocess.run([sys.executable, str(SCANNER), str(REPO / "evals"),
                    "--json"], capture_output=True, text=True, cwd=str(REPO))
check("single-surface --json exits 0", r.returncode == 0, r.stderr[:200])

# --gate on a violating temp tree exits 1; on the clean repo exits 0
with tempfile.TemporaryDirectory() as td:
    bad = Path(td) / "bad.py"
    bad.write_text('raise ValueError("unhinted error")\n')
    r = subprocess.run([sys.executable, str(SCANNER), str(bad), "--gate"],
                       capture_output=True, text=True, cwd=str(REPO))
    check("--gate exits 1 on violation", r.returncode == 1,
          f"rc={r.returncode} {r.stdout[:200]}")

r = subprocess.run([sys.executable, str(SCANNER), "--gate"],
                   capture_output=True, text=True, cwd=str(REPO))
check("--gate exits 0 on the shipped tree (P3-2 sweep holds)",
      r.returncode == 0, r.stdout[-400:])

# --- the sweep itself: default surfaces scan clean --------------------------

r = subprocess.run([sys.executable, str(SCANNER), "--json"],
                   capture_output=True, text=True, cwd=str(REPO))
doc = json.loads(r.stdout)
check("repo-wide unhealed count is 0", len(doc["unhealed"]) == 0,
      f"{len(doc['unhealed'])} findings: "
      + "; ".join(f"{x['file']}:{x['line']}" for x in doc["unhealed"][:5]))
check("repo-wide finding count is plausible (>50 sites swept)",
      doc["total_error_sites"] > 50,
      f"only {doc['total_error_sites']} sites")

print(f"RESULT: {'ALL PASS' if FAIL == 0 else 'FAILURES'} "
      f"({PASS} pass, {FAIL} fail)")
sys.exit(1 if FAIL else 0)
