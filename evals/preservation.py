#!/usr/bin/env python3
"""Preservation verifier (harness_todo.md P0-2, Principle 2).

`evals/preserved.json` is the removal-protection registry: production
harness surfaces that are preserved + versioned in git. This tool checks
the registry's health:

    verify   every preserved path exists; every git-tracked surface still
             has tracked content (a directory must contain >=1 tracked
             file); intentional exclusions are listed for the record.
             Exit 1 on any violation — a preserved path losing its content
             means a deletion happened WITHOUT the Principle-2 evidence
             (golden-suite ablation + explicit approval).

    show     print the registry.

Deliberately minimal: it detects deletion, it does not prevent it (git
history + review do that). The registry is propose-only territory.

Host test: python3 evals/preservation.py verify
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
REGISTRY = HERE / "preserved.json"


def load() -> dict:
    with open(REGISTRY, encoding="utf-8") as fh:
        return json.load(fh)


def _tracked_count(rel: str) -> int:
    r = subprocess.run(["git", "-C", str(REPO_ROOT), "ls-files", "--", rel],
                       capture_output=True, text=True)
    return len([l for l in r.stdout.splitlines() if l.strip()])


def _has_history(rel: str) -> bool:
    """True when git has ever tracked this path (i.e. it WAS versioned)."""
    r = subprocess.run(["git", "-C", str(REPO_ROOT), "log", "--oneline", "-1", "--", rel],
                       capture_output=True, text=True)
    return bool(r.stdout.strip())


def cmd_verify(args) -> int:
    global REGISTRY
    if args.registry:
        REGISTRY = Path(args.registry)
    doc = load()
    errors = []
    warns = []
    checked = 0
    for entry in doc["preserved"]:
        rel = entry["path"]
        checked += 1
        full = REPO_ROOT / rel
        if not full.exists():
            errors.append(f"{rel}: PATH GONE — preserved surface deleted "
                          f"without Principle-2 evidence (ablation + approval). "
                          f"Restore or file the ablation record.")
            continue
        n = _tracked_count(rel)
        if entry["kind"] == "file" and n == 0:
            if _has_history(rel):
                errors.append(f"{rel}: WAS git-tracked but is no longer — "
                              f"untracked/deleted from the index")
            else:
                warns.append(f"{rel}: new file, commit pending (expected while "
                             f"the tree is uncommitted — not a deletion)")
        elif entry["kind"] == "dir" and n == 0:
            if _has_history(rel):
                errors.append(f"{rel}: directory WAS tracked but has ZERO "
                              f"git-tracked files now — contents deleted")
            else:
                warns.append(f"{rel}: new directory, commit pending (expected "
                             f"while the tree is uncommitted)")
    total = len(doc["preserved"])
    excl = len(doc.get("intentional_exclusions", []))
    status = "PASS" if not errors else "FAIL"
    print(f"RESULT: {status} ({checked} preserved paths checked, "
          f"{excl} intentional exclusions on record; {len(errors)} errors, "
          f"{len(warns)} warnings)")
    for w in warns:
        print(f"  WARN: {w}")
    for e in errors:
        print(f"  ERROR: {e}")
    return 0 if not errors else 1


def cmd_show(_args) -> int:
    print(json.dumps(load(), indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Preservation registry verifier (P0-2)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify").add_argument(
        "--registry", default=None,
        help="alternate registry file (two-sided testing)")
    sub.add_parser("show")
    args = ap.parse_args()
    return {"verify": cmd_verify, "show": cmd_show}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())