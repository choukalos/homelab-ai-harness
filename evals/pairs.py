#!/usr/bin/env python3
"""Successful artifact + workflow-config pairs (harness_todo.md P0-2).

Durable, queryable registry of "which config produced which artifact" —
the successful-example store P0-2 asks for, retrievable as few-shot
context per skill. Complements `evals/baselines.json` (P0a: the artifact
IS the baseline); a pair additionally pins the workflow config/prompt/
profile that produced it, so a future run can be steered toward what
already worked.

Every pair is REMOVAL-PROTECTED (Principle 2, HARNESS_PRINCIPLES.md):
deleting a pair — or its registered config/artifact — requires
golden-suite ablation evidence (docs/harness/ABLATION.md) + explicit
human approval. The registry is propose-only territory: add/retire pairs
through the normal review flow, never silently.

Subcommands:
    list                      all pairs (id, capability, skill, artifact)
    query --skill S           pairs for one skill (few-shot lookup)
    query --capability C      pairs for one capability
    show <pair-id>            full pair record
    verify                    every artifact + config path exists; every
                              in-repo config is git-tracked; no pair lost
                              its protected flag (exit 1 on any failure)

Host test: python3 evals/pairs.py verify
No secrets, no network — paths and git metadata only.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
REGISTRY = HERE / "pairs.json"

REMOVAL_POLICY = ("removal-protected (Principle 2): deletion requires "
                  "golden-suite ablation evidence (docs/harness/ABLATION.md) "
                  "+ explicit approval")


def load() -> dict:
    with open(REGISTRY, encoding="utf-8") as fh:
        return json.load(fh)


def _git_tracked(rel: str) -> bool:
    r = subprocess.run(["git", "-C", str(REPO_ROOT), "ls-files", "--error-unmatch", rel],
                       capture_output=True, text=True)
    return r.returncode == 0


def cmd_list(_args) -> int:
    doc = load()
    for p in doc["pairs"]:
        print(f"{p['id']:38s} {p['capability']:22s} skill={p['skill']}")
        print(f"{'':38s} artifact: {p['artifact']['path']}")
    print(f"\n{len(doc['pairs'])} pairs; policy: {REMOVAL_POLICY}")
    return 0


def cmd_query(args) -> int:
    doc = load()
    pairs = doc["pairs"]
    if args.skill:
        pairs = [p for p in pairs if p["skill"] == args.skill]
    if args.capability:
        pairs = [p for p in pairs
                 if args.capability.lower() in p["capability"].lower()]
    if not pairs:
        print("no pairs matched")
        return 1
    for p in pairs:
        print(json.dumps(p, indent=2))
    return 0


def cmd_show(args) -> int:
    doc = load()
    for p in doc["pairs"]:
        if p["id"] == args.pair_id:
            print(json.dumps(p, indent=2))
            return 0
    print(f"ERROR: no pair {args.pair_id!r} — fix: list pair ids with "
          "`python3 evals/pairs.py verify` and re-run show with an existing "
          "id", file=sys.stderr)
    return 1


def cmd_verify(_args) -> int:
    doc = load()
    errors = []
    ids = set()
    for p in doc["pairs"]:
        pid = p.get("id", "?")
        if pid in ids:
            errors.append(f"{pid}: duplicate id")
        ids.add(pid)
        if not p.get("protected"):
            errors.append(f"{pid}: missing protected flag (Principle 2)")
        # artifact exists (+ sha256 cross-check when registered)
        art = Path(p["artifact"]["path"])
        if not art.is_file():
            errors.append(f"{pid}: artifact missing: {art}")
        else:
            import hashlib
            actual = hashlib.sha256(art.read_bytes()).hexdigest()
            want = p["artifact"].get("sha256")
            if want and actual != want:
                errors.append(f"{pid}: artifact sha256 drift (registry {want[:12]}… "
                              f"vs actual {actual[:12]}…) — deliberate replacement "
                              "goes through `baselines.py capture` + a pairs.json "
                              "update, never a silent edit")
            base_id = p["artifact"].get("baseline")
            if base_id:
                try:
                    bl = json.loads((HERE / "baselines.json").read_text())
                    be = next((e for e in bl["baselines"] if e["id"] == base_id), None)
                    if be is None:
                        errors.append(f"{pid}: baseline {base_id!r} not in baselines.json")
                    elif be.get("sha256") and be["sha256"] != actual:
                        errors.append(f"{pid}: baseline {base_id} sha disagrees with "
                                      "the artifact (baselines.json stale)")
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{pid}: baselines.json unreadable: {exc}")
        # configs exist; in-repo ones must be git-tracked
        for cfg in p.get("workflow_config", []):
            path = cfg["path"]
            fp = Path(path)
            if not fp.is_absolute():
                fp = REPO_ROOT / fp
            if not fp.is_file():
                errors.append(f"{pid}: workflow config missing: {path}")
            elif not fp.is_absolute() and not _git_tracked(path):
                errors.append(f"{pid}: workflow config not git-tracked: {path}")
        # provenance present
        if not p.get("provenance"):
            errors.append(f"{pid}: missing provenance block")
    total = len(doc["pairs"])
    print(f"RESULT: {'PASS' if not errors else 'FAIL'} "
          f"({total} pairs verified; {len(errors)} errors)")
    for e in errors:
        print(f"  ERROR: {e}")
    if errors:
        print("A missing artifact/config usually means the media store moved "
              "or a config was renamed — fix the registry entry (propose-only "
              "flow) rather than deleting the pair.")
    return 0 if not errors else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Artifact + workflow-config pairs (P0-2)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    q = sub.add_parser("query")
    q.add_argument("--skill", default=None)
    q.add_argument("--capability", default=None)
    s = sub.add_parser("show")
    s.add_argument("pair_id")
    sub.add_parser("verify")
    args = ap.parse_args()
    return {"list": cmd_list, "query": cmd_query,
            "show": cmd_show, "verify": cmd_verify}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())