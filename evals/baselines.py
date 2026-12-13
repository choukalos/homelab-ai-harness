#!/usr/bin/env python3
"""Artifact baselines (harness_todo.md P0-1 / P0a) — named, versioned,
diffable quality baselines.

Preserves Chuck's best past outputs (song, comic, infographic, presentation,
research brief, video) as the quality baseline for each creative capability,
with their workflow-config/prompt provenance where applicable. The registry
(`evals/baselines/baselines.json`) is committed; the artifacts themselves
live in the media store (/home/chuck/data/...) and are referenced by path +
SHA-256, so the manifest is diffable in git and drift is detectable.

Subcommands:
    verify   recompute every registered artifact's sha256/size and report
             drift vs the manifest (exit 1 on drift/missing)
    capture  re-stamp the manifest after a DELIBERATE baseline change
             (bumps `baseline_version`, records date + reason; the old
             snapshot is kept as baselines.<ts>.json next to the manifest)
    show     print the manifest

Refresh procedure (documented in docs/harness/EVAL_PROTOCOL.md §Baselines):
    1. Chuck accepts a new best-of-breed artifact for a capability.
    2. `python3 evals/baselines.py capture --id <id> --path <new-artifact>
       --reason "<why>"` (repeat --id/--path/--reason pairs as needed).
    3. Commit the updated manifest (+ the archived snapshot).
    4. Creative-regression runs diff against the new baseline.

No secret values; env not required. Host test: python3 evals/baselines.py verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "baselines.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _stamp_artifact(entry: dict) -> dict:
    p = Path(entry["path"])
    if not p.is_file():
        entry["status"] = "missing"
        return entry
    entry["sha256"] = _sha256(p)
    entry["size_bytes"] = p.stat().st_size
    entry["status"] = "present"
    return entry


def load() -> dict:
    with open(MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)


def save(doc: dict) -> None:
    MANIFEST.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def cmd_verify(_args) -> int:
    doc = load()
    drift, missing, ok = [], [], 0
    for entry in doc["baselines"]:
        p = Path(entry["path"])
        if not p.is_file():
            missing.append(entry["id"])
            continue
        actual = _sha256(p)
        if actual != entry.get("sha256") or p.stat().st_size != entry.get("size_bytes"):
            drift.append(entry["id"])
        else:
            ok += 1
    for eid in missing:
        print(f"MISSING  {eid}")
    for eid in drift:
        print(f"DRIFT    {eid} (artifact changed since the baseline was captured)")
    total = len(doc["baselines"])
    print(f"RESULT: {'PASS' if not drift and not missing else 'FAIL'} "
          f"({ok}/{total} baselines match; {len(drift)} drift, {len(missing)} missing)")
    if drift or missing:
        print("A changed/missing baseline artifact is expected ONLY after a "
              "deliberate `capture` — otherwise investigate before trusting "
              "creative-quality comparisons.")
    return 0 if not drift and not missing else 1


def cmd_capture(args) -> int:
    if not (args.id and args.path and args.reason):
        print("ERROR: capture requires --id --path --reason — fix: "
              "`python3 evals/baselines.py capture --id <id> --path <artifact> "
              "--reason <why>` (see `python3 evals/baselines.py verify` for "
              "known ids)", file=sys.stderr)
        return 2
    doc = load()
    ids = {e["id"] for e in doc["baselines"]}
    if args.id not in ids:
        print(f"ERROR: unknown baseline id {args.id!r} (known: {sorted(ids)})",
              file=sys.stderr)
        return 2
    # Archive the pre-change snapshot next to the manifest.
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    shutil.copy2(MANIFEST, MANIFEST.with_name(f"baselines.{ts}.json"))
    for entry in doc["baselines"]:
        if entry["id"] == args.id:
            entry["previous"] = {"path": entry["path"],
                                 "sha256": entry.get("sha256")}
            entry["path"] = args.path
            entry["reason"] = args.reason
            entry["captured_at"] = ts
            _stamp_artifact(entry)
            if entry["status"] != "present":
                print(f"ERROR: new artifact missing: {args.path} — fix: create "
                      "the artifact at that path (or pass an existing one via "
                      "--path) and re-run capture", file=sys.stderr)
                return 1
    doc["baseline_version"] = doc.get("baseline_version", 1) + 1
    doc["updated_at"] = ts
    doc["updated_reason"] = args.reason
    save(doc)
    print(f"CAPTURED {args.id} -> {args.path} (sha256 {entry['sha256'][:12]}…); "
          f"baseline_version now {doc['baseline_version']}; snapshot archived "
          f"as baselines.{ts}.json")
    return 0


def cmd_show(_args) -> int:
    doc = load()
    print(json.dumps(doc, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Artifact baselines (P0a)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify")
    sub.add_parser("show")
    cp = sub.add_parser("capture")
    cp.add_argument("--id", required=True)
    cp.add_argument("--path", required=True)
    cp.add_argument("--reason", required=True)
    args = ap.parse_args()
    return {"verify": cmd_verify, "capture": cmd_capture,
            "show": cmd_show}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())