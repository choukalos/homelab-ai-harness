#!/usr/bin/env python3
"""Provenance registry validator (harness_todo.md P2-4 rot control).

The registry (`docs/harness/PROVENANCE.md`) carries one line per
guard/skill/hook: exists because <incident/origin>, re-check when
<model change/date> (OpenAI's doc-gardener pattern). Prose alone is not
a control (P2-5), so this script is the executable half:

  validate   registry parses + every row is well-formed:
             - 4 columns (surface | path | exists because | re-check when)
             - path is repo-relative (no `..`), `external:` prefix allowed
             - re-check carries a date (YYYY-MM-DD) OR a named condition
               (model / upgrade / version / release / activation / retire)
             - no duplicate paths
  verify     validate + inventory coverage (every inventoried
             guard/skill/hook has an entry) + every repo-relative entry
             path exists on disk (external: paths are exempt)
  self-test  two-sided unit checks on synthetic registries (must-fire on
             malformed/missing rows; must-not-fire on a valid one)

Exit codes: 0 = ok, 1 = validation failure, 2 = usage/setup error.
Stdlib only; never edits the registry (refresh is a human/gardener
proposal decision — P2-4 propose-only).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY_PATH = REPO_ROOT / "docs" / "harness" / "PROVENANCE.md"

# Harness-critical surfaces that MUST have a registry entry (the P2-4
# scope rule: gateway callbacks, deploy gate, runner guard modules,
# harness-side skills, hooks, eval arbiter). Content skills are governed
# by their SKILL.md provenance + evals/preserved.json, not here.
INVENTORY = (
    "litellm/homelab_guardrails.py",
    "litellm/homelab_memory_inject.py",
    "litellm/homelab_memory_capture.py",
    "litellm/homelab_telemetry.py",
    "scripts/litellm-config-apply.sh",
    "scripts/rule_guards.py",
    "skills/runner/quality_gates.py",
    "skills/runner/context_diet.py",
    "skills/runner/execution_traces.py",
    "skills/runner/memory/tierlog.py",
    "skills/runner/memory/lessons.py",
    "skills/runner/memory/steering.py",
    "skills/runner/memory/profile.py",
    "skills/harness_reflection/skill.py",
    "skills/harness_gardener/skill.py",
    "skills/memory_review/skill.py",
    "skills/memory_dreamer/skill.py",
    "pi-extensions/context-budget.ts",
    "evals/golden.py",
    "evals/provenance.py",
    "cli/proposals.sh",
    "external:~/.pi/agent/npm/node_modules/pi-loop-police/extensions/loop-police.ts",
)

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
RECHECK_CONDITION_RE = re.compile(
    r"(?i)\b(model|upgrade|version|release|activation|retire|change|schema|cadence|tier|window)\w*\b"
)
EXTERNAL_PREFIX = "external:"


def parse_registry(text: str) -> list[dict]:
    """Parse the markdown table rows of the registry.

    Returns one dict per data row: {line, surface, path, because,
    recheck}. Header/separator rows are skipped. Rows with a wrong
    column count are returned with the offending cells so the validator
    can report them (parse never raises).
    """
    rows: list[dict] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        # Header row (contains 'surface' + 'path') and separators (---).
        if any(c.startswith("-") and set(c) <= set("-: ") for c in cells if c):
            continue
        if cells and "surface" in cells[0].lower() and any(
            "path" == c.lower() for c in cells
        ):
            continue
        rows.append(
            {
                "line": lineno,
                "cells": cells,
                "surface": cells[0] if len(cells) > 0 else "",
                "path": cells[1].strip("`") if len(cells) > 1 else "",
                "because": cells[2] if len(cells) > 2 else "",
                "recheck": cells[3] if len(cells) > 3 else "",
            }
        )
    return rows


def validate_rows(rows: list[dict]) -> list[str]:
    """Well-formedness checks on parsed rows. Returns error strings."""
    errors: list[str] = []
    seen: dict[str, int] = {}
    for r in rows:
        where = f"line {r['line']}"
        if len(r["cells"]) != 4:
            errors.append(
                f"{where}: expected 4 columns (surface|path|because|re-check), "
                f"got {len(r['cells'])}"
            )
            continue
        if not r["surface"]:
            errors.append(f"{where}: empty surface")
        path = r["path"]
        if not path:
            errors.append(f"{where}: empty path")
            continue
        if path.startswith("/"):
            errors.append(f"{where}: absolute path not allowed: {path}")
            continue
        core = path[len(EXTERNAL_PREFIX):] if path.startswith(EXTERNAL_PREFIX) else path
        if ".." in Path(core).parts:
            errors.append(f"{where}: path contains '..': {path}")
            continue
        if path in seen:
            errors.append(f"{where}: duplicate path (first seen line {seen[path]}): {path}")
            continue
        seen[path] = r["line"]
        if not r["because"].strip():
            errors.append(f"{where}: empty 'exists because' for {path}")
        if not DATE_RE.search(r["recheck"]) and not RECHECK_CONDITION_RE.search(r["recheck"]):
            errors.append(
                f"{where}: 're-check when' for {path} has no date (YYYY-MM-DD) "
                "and no named condition (model/upgrade/version/release/...)"
            )
    return errors


def verify(registry_text: str, root: Path = REPO_ROOT,
           inventory: tuple = INVENTORY) -> list[str]:
    """Full verify: well-formed rows + inventory coverage + disk existence."""
    errors = validate_rows(parse_registry(registry_text))
    rows = parse_registry(registry_text)
    covered = {r["path"] for r in rows if len(r["cells"]) == 4}
    for item in inventory:
        if item not in covered:
            errors.append(f"inventory gap: no registry entry for {item}")
    for r in rows:
        path = r["path"]
        if not path or path.startswith("/") or ".." in Path(
            path[len(EXTERNAL_PREFIX):] if path.startswith(EXTERNAL_PREFIX) else path
        ).parts:
            continue  # already reported by validate_rows
        if path.startswith(EXTERNAL_PREFIX):
            continue  # external surfaces are exempt from the disk check
        if not (root / path).exists():
            errors.append(f"dangling entry: {path} does not exist on disk (line {r['line']})")
    return errors


SELF_TEST_GOOD = """# t

| surface | path | exists because | re-check when |
|---|---|---|---|
| a | `x/y.py` | exists because incident Z | at the next model change (backstop 2027-01-01) |
| b | `external:~/somewhere/tool.ts` | exists because incident Y | at the next version release |
"""

SELF_TEST_BAD = [
    # (registry text, substring expected in errors)
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `x/y.py` | exists because Z |\n", "expected 4 columns"),
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `/etc/passwd` | exists because Z | 2027-01-01 |\n", "absolute path"),
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `../escape.py` | exists because Z | 2027-01-01 |\n", "'..'"),
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `x/y.py` | exists because Z | soon |\n", "no date"),
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `x/y.py` | exists because Z | 2027-01-01 |\n"
     "| b | `x/y.py` | exists because W | 2027-01-01 |\n", "duplicate path"),
    ("| surface | path | exists because | re-check when |\n"
     "|---|---|---|---|\n"
     "| a | `x/y.py` |  | 2027-01-01 |\n", "empty 'exists because'"),
]


def self_test() -> int:
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
        if not cond:
            ok = False

    errs = validate_rows(parse_registry(SELF_TEST_GOOD))
    check("must-not-fire: valid registry has no errors", not errs, "; ".join(errs))
    for i, (text, expected) in enumerate(SELF_TEST_BAD, start=1):
        errs = validate_rows(parse_registry(text))
        check(f"must-fire #{i}: reports {expected!r}",
              any(expected in e for e in errs), "; ".join(errs))
    # verify(): inventory gap + dangling path fire on a minimal registry.
    errs = verify("| surface | path | exists because | re-check when |\n"
                  "|---|---|---|---|\n"
                  "| a | `x/y.py` | exists because Z | 2027-01-01 |\n",
                  root=Path("/nonexistent-root"), inventory=("a/b.py",))
    check("must-fire: verify reports inventory gap",
          any("inventory gap" in e for e in errs), "; ".join(errs))
    check("must-fire: verify reports dangling path for non-external entry",
          any("dangling" in e for e in errs), "; ".join(errs))
    check("must-not-fire: external: entries are exempt from the disk check",
          not any("dangling" in e and "external:" in e for e in errs))
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in ("validate", "verify", "self-test"):
        print(__doc__)
        return 2
    mode = argv[1]
    if mode == "self-test":
        return self_test()
    try:
        text = REGISTRY_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"RESULT: FAIL — cannot read registry {REGISTRY_PATH}: {exc}")
        return 2
    errors = verify(text) if mode == "verify" else validate_rows(parse_registry(text))
    if errors:
        print(f"RESULT: FAIL ({len(errors)} error(s))")
        for e in errors:
            print(f"  - {e}")
        return 1
    n_rows = len(parse_registry(text))
    print(f"RESULT: PASS ({mode}; {n_rows} registry rows, {len(INVENTORY)} inventory items)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
