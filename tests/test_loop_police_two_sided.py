#!/usr/bin/env python3
"""Two-sided tests for the loop-police hook (harness_todo.md P2-5).

"Apply to loop-police config and existing validators too": the shipped
pi-loop-police extension (the repo's only in-loop detection hook) gets
MUST-FIRE and MUST-NOT-FIRE cases run against its SHIPPED detection code
and SHIPPED config — not a reimplementation.

Method: the extension is TypeScript with a runtime import of
@earendil-works/pi-tui, which only resolves inside pi's extension
loader. The harness therefore builds a throwaway directory that
  - copies extensions/loop-police.ts BYTE-FOR-BYTE (sha256-verified
    against the original — a mismatch fails the test, never passes),
  - copies the shipped extensions/loop-police.json config into the same
    dir (the extension reads its config from its own directory),
  - stubs @earendil-works/pi-tui with a minimal Text class (the pure
    exported detectors never touch it; only the extension's UI wiring
    does),
and runs the exported detectors through the jiti TS loader that ships
with the pi installation.

Skips (exit 0, with a note) when the extension, node, or jiti are not
present — the test must never block a host run for a missing optional
toolchain.

Standalone runner (host has no pytest under PEP 668):
    python3 tests/test_loop_police_two_sided.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PASS = 0
FAIL = 0
SKIPPED: list[str] = []
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


def _find_loop_police() -> Path | None:
    base = Path.home() / ".pi" / "agent" / "npm" / "node_modules" / "pi-loop-police" / "extensions"
    p = base / "loop-police.ts"
    return p if p.is_file() else None


def _find_jiti_cli() -> Path | None:
    releases = Path.home() / ".pi" / "agent" / "install" / "releases"
    if not releases.is_dir():
        return None
    candidates = sorted(releases.glob("*/node_modules/jiti/lib/jiti-cli.mjs"))
    return candidates[-1] if candidates else None


PROBE_TS = r"""
import { analyzeStream, detectSemanticLoop, detectRepeatingSuffix, LOOP_POLICE_DEFAULTS } from "./loop-police.ts";

// MUST-FIRE 1: semantic loop — the same paragraph repeated >= SEMANTIC_THRESHOLD.
const loopPara = "The quick brown fox jumps over the lazy dog near the riverbank at dawn.\n\n";
const semanticText = loopPara.repeat(5);
const semFire = analyzeStream(semanticText, "thinking");

// MUST-NOT-FIRE 1: distinct content — no fingerprint repeats.
const distinct = Array.from(
  { length: 6 },
  (_, i) => `Distinct paragraph number ${i} discussing something entirely different, `
    + `with unique tail marker content number ${i} appended so no fingerprint repeats: `
    + "abcdefghij".repeat(4) + String(i)
).join("\n\n");
const semNo = analyzeStream(distinct, "thinking");

// MUST-FIRE 2: character-level repeating suffix — one block repeated, with
// the text length aligned to the STRIDE boundary so the replay sees the
// completed double block at a checkpoint (block 100 chars + intro 50 chars
// => the doubled block ends exactly at char 250 = 5 * STRIDE(50)).
const block = Array.from({ length: 100 }, (_, i) => String.fromCharCode(97 + (i % 26))).join("");
const intro = "introductory context that does not repeat at all. "; // exactly 50 chars
const charText = intro + block + block;
const charFire = analyzeStream(charText, "thinking");

// MUST-NOT-FIRE 2: long but non-repeating single block.
const charNo = analyzeStream(intro + block + " a completely different tail segment follows here now.", "thinking");

// Direct detector checks (no stream replay).
const directSem = detectSemanticLoop(semanticText) !== null;
const directSemNo = detectSemanticLoop(distinct) !== null;
const directChar = detectRepeatingSuffix(charText, 80) !== null;
const directCharNo = detectRepeatingSuffix(distinct, 80) !== null;

// Code fences are exempt (repeated code structure is legitimate).
const fenced = "```python\nfor i in range(3):\n    print(i)\n```\n\n```python\nfor i in range(3):\n    print(i)\n```\n\n".repeat(3);
const fencedNo = analyzeStream(fenced, "output").detector === null;

console.log(JSON.stringify({
  semFire: semFire.detector, semNo: semNo.detector,
  charFire: charFire.detector, charNo: charNo.detector,
  directSem, directSemNo, directChar, directCharNo, fencedNo,
  defaults: { SEMANTIC_THRESHOLD: LOOP_POLICE_DEFAULTS.SEMANTIC_THRESHOLD,
              THINKING_WINDOW: LOOP_POLICE_DEFAULTS.THINKING_WINDOW },
  // The MERGED config the detectors actually ran with (shipped
  // loop-police.json wins over defaults where keys are present).
  seenCfg: { SEMANTIC_THRESHOLD: semFire.config ? semFire.config.SEMANTIC_THRESHOLD : null,
             THINKING_WINDOW: semFire.config ? semFire.config.THINKING_WINDOW : null },
}));
"""


def main() -> int:
    ext = _find_loop_police()
    jiti = _find_jiti_cli()
    if ext is None:
        print("SKIP: pi-loop-police extension not found under ~/.pi/agent/npm — "
              "nothing to test (two-sided contract stays documented in "
              "docs/harness/RULE_GUARDS.md).")
        return 0
    if jiti is None or shutil.which("node") is None:
        print("SKIP: node/jiti toolchain not found — loop-police two-sided "
              "detection test cannot run (contract stays documented).")
        return 0

    print(f"loop-police two-sided test: {ext}")
    print(f"  jiti: {jiti}")
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        # Byte-for-byte copy of the shipped detection code + shipped config.
        shutil.copy2(ext, tdir / "loop-police.ts")
        src_hash = hashlib.sha256(ext.read_bytes()).hexdigest()
        copy_hash = hashlib.sha256((tdir / "loop-police.ts").read_bytes()).hexdigest()
        shipped_cfg = ext.parent / "loop-police.json"
        if shipped_cfg.is_file():
            shutil.copy2(shipped_cfg, tdir / "loop-police.json")
        # Stub for the UI-only runtime import (detectors never touch Text).
        stub = tdir / "node_modules" / "@earendil-works" / "pi-tui"
        stub.mkdir(parents=True)
        (stub / "package.json").write_text(json.dumps(
            {"name": "@earendil-works/pi-tui", "version": "0.0.0-stub",
             "type": "module", "main": "index.js"}))
        (stub / "index.js").write_text("export class Text { constructor(s){ this.s = s; } }\n")
        (tdir / "probe.ts").write_text(PROBE_TS)

        proc = subprocess.run(
            ["node", str(jiti), "probe.ts"],
            cwd=str(tdir), capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            print(f"  harness error: {proc.stderr[-800:]}")
            check("probe ran", False, "harness error")
        else:
            try:
                data = json.loads(proc.stdout.strip().splitlines()[-1])
            except (json.JSONDecodeError, IndexError) as exc:
                check("probe output parses", False, f"{exc}: {proc.stdout[:200]}")
                data = {}
            if data:
                check("copy is byte-identical to the shipped extension",
                      src_hash == copy_hash, f"{src_hash[:12]} vs {copy_hash[:12]}")
                print("MUST-FIRE (shipped code + shipped config):")
                check("semantic loop fires (analyzeStream)", data.get("semFire") in ("semantic", "character"),
                      json.dumps(data.get("semFire")))
                check("semantic loop fires (direct detector)", data.get("directSem") is True)
                check("character loop fires (analyzeStream)", data.get("charFire") == "character",
                      json.dumps(data.get("charFire")))
                check("character loop fires (direct detector)", data.get("directChar") is True)
                print("MUST-NOT-FIRE:")
                check("distinct content does not fire (analyzeStream)", data.get("semNo") is None)
                check("distinct content does not fire (direct detector)", data.get("directSemNo") is False)
                check("non-repeating text does not fire (analyzeStream)", data.get("charNo") is None)
                check("non-repeating text does not fire (direct detector)", data.get("directCharNo") is False)
                check("repeated code fences are exempt", data.get("fencedNo") is True)
                # Config-level two-sidedness: the MERGED config the
                # detectors ran with (shipped loop-police.json + defaults)
                # keeps the detectors ENABLED (0 would disable them) — a
                # config that silently disabled a detector must be caught
                # here, and the defaults themselves likewise.
                cfg = data.get("defaults") or {}
                check("compiled defaults keep semantic detector enabled",
                      isinstance(cfg.get("SEMANTIC_THRESHOLD"), int) and cfg["SEMANTIC_THRESHOLD"] > 0,
                      json.dumps(cfg))
                check("compiled defaults keep thinking-window detector enabled",
                      isinstance(cfg.get("THINKING_WINDOW"), int) and cfg["THINKING_WINDOW"] > 0,
                      json.dumps(cfg))
                seen = data.get("seenCfg") or {}
                check("shipped config keeps semantic detector enabled at runtime",
                      isinstance(seen.get("SEMANTIC_THRESHOLD"), int) and seen["SEMANTIC_THRESHOLD"] > 0,
                      json.dumps(seen))
                check("shipped config keeps thinking-window detector enabled at runtime",
                      isinstance(seen.get("THINKING_WINDOW"), int) and seen["THINKING_WINDOW"] > 0,
                      json.dumps(seen))

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        return 1
    if SKIPPED:
        print(f"RESULT: SKIP ({'; '.join(SKIPPED)})")
        return 0
    print(f"RESULT: ALL PASS ({PASS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
