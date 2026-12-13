#!/usr/bin/env python3
"""M5 memory eval runner (memory_todo §4 Phase M5 / G10).

Runs the frozen scenario suite (scenarios.py) against the LIVE memory
store for the throwaway eval users, scores every scenario deterministically,
and records a baseline JSON artifact.

Model A/B (G11 adjacent): ``--extraction-model MODEL`` re-runs the suite
with ``MEMORY_EXTRACTION_MODEL`` overridden (set BEFORE the memory package
imports — config is cached per process) and ``--label`` stamps the result;
compare two labeled artifacts to arbitrate extraction-model changes. The
baseline run uses the deployed config (no override).

Usage (inside the throwaway eval container — see scripts/memory-eval.sh):
    python3 /app/memory/eval/run_eval.py [--label NAME]
        [--extraction-model MODEL] [--users u1,u2]
        [--artifact-dir DIR] [--no-write] [--json]

Exit: 0 = all scenarios pass, 1 = any failure, 2 = setup error
(e.g. eval users missing from MEMORY_USER_KEYS).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Runner root on sys.path (the eval package lives under memory/).
_HERE = Path(__file__).resolve().parent
RUNNER_ROOT = _HERE.parent.parent
sys.path.insert(0, str(RUNNER_ROOT))

DEFAULT_ARTIFACT_DIR = "/home/chuck/data/media/homelab_reports/memory_eval"
DEFAULT_USERS = ("memory_eval", "memory_eval2")


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="M5 memory eval runner")
    ap.add_argument("--label", default="baseline",
                    help="run label stamped into the artifact (A/B runs)")
    ap.add_argument("--extraction-model", default=None,
                    help="override MEMORY_EXTRACTION_MODEL for this run "
                         "(A/B harness); default = deployed config")
    ap.add_argument("--users", default=",".join(DEFAULT_USERS),
                    help="comma-separated throwaway eval users "
                         "(must be in MEMORY_USER_KEYS)")
    ap.add_argument("--artifact-dir",
                    default=os.environ.get("MEMORY_EVAL_ARTIFACT_DIR",
                                           DEFAULT_ARTIFACT_DIR),
                    help="baseline JSON artifact directory")
    ap.add_argument("--no-write", action="store_true",
                    help="print results only; do not write artifacts")
    ap.add_argument("--json", action="store_true", dest="json_out",
                    help="emit the result JSON on stdout as well")
    return ap.parse_args()


def main() -> int:
    args = _parse_args()

    # A/B override BEFORE the memory package imports (config caches env).
    if args.extraction_model:
        os.environ["MEMORY_EXTRACTION_MODEL"] = args.extraction_model

    from memory import interface  # noqa: E402  (after the override)
    from memory.eval import scenarios  # noqa: E402

    users = [u.strip().lower() for u in args.users.split(",") if u.strip()]
    if len(users) < 2:
        print("ERROR: need two eval users (primary + isolation peer)",
              file=sys.stderr)
        return 2

    # Identity map check: eval users must be enrolled (writes are gated).
    raw_keys = os.environ.get("MEMORY_USER_KEYS", "")
    known = {p.split("=", 1)[0].strip().lower()
             for p in raw_keys.split(",") if "=" in p}
    missing = [u for u in users if u not in known]
    if missing:
        print(f"ERROR: eval users missing from MEMORY_USER_KEYS: {missing}",
              file=sys.stderr)
        return 2

    user, user2 = users[0], users[1]
    cfg = interface._get_config()

    # Clean start: wipe both users' memories (best-effort; the store is
    # shared with production users — ONLY eval users are touched).
    for u in users:
        try:
            interface.delete_user_memories(u)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN: cleanup {u}: {exc}", file=sys.stderr)

    ctx = scenarios.Ctx(interface, user, user2)
    results = []
    passed = 0
    try:
        for name, desc, fn in scenarios.SCENARIOS:
            t0 = time.time()
            try:
                ok, detail, metrics = fn(ctx)
            except Exception as exc:  # noqa: BLE001 - a crash is a failure
                ok, detail, metrics = False, f"EXCEPTION: {exc}", {}
            ms = int((time.time() - t0) * 1000)
            results.append({"name": name, "description": desc, "pass": bool(ok),
                            "detail": detail, "metrics": metrics,
                            "duration_ms": ms})
            passed += 1 if ok else 0
            print(f"  [{'PASS' if ok else 'FAIL'}] {name} ({ms}ms) — {detail}")
    finally:
        # Clean up AFTER the run too — the store must not accumulate eval
        # facts between runs (the header cleanup covers crash recovery).
        for u in users:
            try:
                n = interface.delete_user_memories(u)
                print(f"CLEANUP: {u}: {n} memories deleted")
            except Exception as exc:  # noqa: BLE001
                print(f"WARN: cleanup {u}: {exc}", file=sys.stderr)

    total = len(results)
    record = {
        "label": args.label,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "extraction_model": os.environ.get("MEMORY_EXTRACTION_MODEL",
                                           "matrix-coder (default)"),
        "score_threshold": cfg.score_threshold,
        "context_budget_tokens": cfg.max_context_tokens,
        "context_profile_tokens": cfg.context_profile_tokens,
        "context_project_tokens": cfg.context_project_tokens,
        "users": users,
        "passed": passed,
        "total": total,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "scenarios": results,
    }

    # Artifact: stamped + latest (best-effort; stdout is the fallback).
    if not args.no_write:
        try:
            adir = Path(args.artifact_dir)
            adir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            safe_label = "".join(
                c if c.isalnum() or c in "-_." else "-" for c in args.label)
            stamped = adir / f"memory_eval_{stamp}_{safe_label}.json"
            text = json.dumps(record, indent=2)
            stamped.write_text(text)
            (adir / "latest.json").write_text(text)
            print(f"ARTIFACT: {stamped}")
        except Exception as exc:  # noqa: BLE001
            print(f"WARN: artifact write failed: {exc} — fix: check the "
                  "artifact dir is writable", file=sys.stderr)

    if args.json_out:
        print(json.dumps(record, indent=2))

    print(f"RESULT: {'PASS' if passed == total else 'FAIL'} "
          f"({passed}/{total}) label={args.label}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
