#!/usr/bin/env python3
"""Host tests for the P2-4 provenance registry + validator.

Ties the registry (docs/harness/PROVENANCE.md) to its executable
control (evals/provenance.py) so a rotting registry fails CI-style
checks, not just review:

  1. the real registry passes `verify` (well-formed rows, inventory
     coverage, no dangling paths)
  2. the validator's own self-test passes (two-sided: must-fire on
     malformed rows, must-not-fire on a valid one)
  3. every inventoried harness-critical surface appears in the registry
     (the listing proving "a provenance line exists for each
     enumerated guard/skill/hook")

Standalone runner (host has no pytest under PEP 668):
    python3 tests/test_provenance_registry.py
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent

_spec = importlib.util.spec_from_file_location(
    "provenance_evals", REPO_ROOT / "evals" / "provenance.py")
prov = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prov)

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


def main() -> int:
    registry_text = prov.REGISTRY_PATH.read_text(encoding="utf-8")
    rows = prov.parse_registry(registry_text)

    print("real registry:")
    errors = prov.verify(registry_text)
    check("verify passes on the real registry", not errors, "; ".join(errors)[:400])
    check("registry has at least one row per inventoried surface",
          len(rows) >= len(prov.INVENTORY), f"{len(rows)} rows / {len(prov.INVENTORY)} inventory")

    print("inventory listing (provenance line per enumerated guard/skill/hook):")
    covered = {r["path"] for r in rows if len(r["cells"]) == 4}
    for item in prov.INVENTORY:
        check(f"registry covers {item}", item in covered)

    print("validator self-test (two-sided):")
    check("self-test exits 0", prov.self_test() == 0)

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        return 1
    print(f"RESULT: ALL PASS ({PASS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
