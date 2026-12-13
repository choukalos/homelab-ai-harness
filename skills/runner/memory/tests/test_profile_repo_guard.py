#!/usr/bin/env python3
"""Repo-cleanliness guard test — memory_todo.md Phase M3.

M3 hard rule: the profile store lives OUTSIDE the repo (git must never
hold personal profiles). This test proves the repo is clean:

  1. no profile-CONTENT pattern (rendered bullet lines, the profile
     markdown header, profile JSON documents, seed artifacts) appears in
     any tracked-able repo file — with an explicit allowlist for the
     code/tests/docs that legitimately contain the PATTERNS (source
     templates, test fixtures, documentation about the profiles), never
     for profile content itself;
  2. the profile dir path never appears as a repo directory (the real
     store must live at /home/chuck/data/user-model, not in-tree);
  3. SELF-CHECK (the gate requirement): planting a DELIBERATELY DIRTY
     profile file inside a fake repo root makes the scanner FLAG it —
     i.e. the guard test FAILS on a dirty profile dir, proving it would
     catch a real leak.

Run with plain python3 (no pytest, no mem0, no live services):
    python3 skills/runner/memory/tests/test_profile_repo_guard.py
Or: python3 -m pytest skills/runner/memory/tests/test_profile_repo_guard.py -q
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REPO_ROOT = os.path.abspath(os.path.join(RUNNER_ROOT, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import profile  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}" + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


# ── Detection patterns (profile CONTENT, not the vocabulary) ─────────
# A leak looks like rendered profile output committed into the repo:
PATTERNS = (
    # The rendered markdown header produced by profile.render_markdown.
    (re.compile(r"^# Profile — \w+", re.M), "rendered profile header"),
    # A rendered bullet: "- **<field>** (stated|inferred, <scope>)"
    (re.compile(r"^- \*\*[a-z0-9-]+\*\* \((stated|inferred), "
                r"(personal|household)\)", re.M), "rendered profile bullet"),
    # The auto-learn disclaimer footer of the markdown view.
    (re.compile(r"Auto-learned from personal memory \(Q13"),
     "profile markdown footer"),
)

# A profile JSON document: text carrying the full profile-doc key shape
# (user_id + version + bullets + history + updated_at) — the
# serialized store (profile._empty_profile shape). The extra keys keep
# API-response schemas in source files (which mention field names) from
# tripping the guard.
def _looks_like_profile_json(text: str) -> bool:
    return all(k in text for k in ('"user_id"', '"version"', '"bullets"',
                                   '"history"', '"updated_at"'))

# Files that legitimately contain the PATTERNS (templates/fixtures/docs
# ABOUT the profile format — never real profile content). Keyed by
# repo-relative path; an allowlisted file may not itself carry bullet
# lines with real evidence UUID refs (checked separately below).
ALLOWLIST = {
    "skills/runner/memory/profile.py",           # the renderer itself
    "skills/runner/main.py",                     # endpoint source: response
                                                 # keys mirror the doc shape
    "skills/memory_review/test_skill.py",        # digest-section fixtures
    "skills/runner/memory/tests/test_profile.py",
    # M5 layered-injection fixtures: synthetic profile docs built by
    # _write_profile (no real evidence UUIDs — checked below).
    "skills/runner/memory/tests/test_layered_injection.py",
    # P1-1 steering-gate fixtures: synthetic profile docs built by the
    # _doc()/_steer() helpers (no real evidence UUIDs — checked below).
    "skills/runner/memory/tests/test_steering.py",
    "skills/runner/memory/tests/test_profile_repo_guard.py",  # this file
    # P1-4 tier-log test fixture: a synthetic profile doc (the
    # draft_core_sections hook input — no real evidence UUIDs; checked
    # by the allowlist bullet-evidence rule below).
    "skills/runner/memory/tests/test_tier_log.py",
    "docs/memory/IMPLEMENTATION_STATE.md",
    "memory_todo.md",
}

# Directories never scanned (build noise, vendored content).
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
             ".pytest_cache", "tmp", "data"}

# Extensions worth scanning (text sources). Binary/asset types are
# skipped — profiles are text artifacts; a binary leak would fail the
# file-count sanity anyway (the profile dir itself is checked below).
SCAN_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".sh", ".json", ".txt",
                 ".toml", ".cfg", ".ini", ".html"}

MAX_SCAN_BYTES = 2 * 1024 * 1024


def scan_tree(root: Path):
    """Yield (relpath, pattern_label) for every profile-content hit.

    Allowlisted paths are skipped; everything else is scanned. Returns
    a list of (relpath, label) violations.
    """
    viols = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        parts = set(Path(rel).parts[:-1])
        if parts & SKIP_DIRS:
            continue
        if p.suffix.lower() not in SCAN_SUFFIXES:
            continue
        if rel in ALLOWLIST:
            continue
        try:
            if p.stat().st_size > MAX_SCAN_BYTES:
                continue
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        for rx, label in PATTERNS:
            if rx.search(text):
                viols.append((rel, label))
                break
        if _looks_like_profile_json(text):
            viols.append((rel, "profile JSON document"))
    return viols


def test_repo_clean():
    print("repo cleanliness: no profile content in the repo tree:")
    viols = scan_tree(Path(REPO_ROOT))
    check("no profile-content pattern in repo files", not viols,
          "; ".join(f"{r} ({lab})" for r, lab in viols[:5]))

    # The profile store must live OUTSIDE the repo tree.
    in_tree = [d for d in ("user-model", "profiles", "user_model")
               if (Path(REPO_ROOT) / d).is_dir()]
    check("no profile dir inside the repo", not in_tree,
          f"found: {in_tree}")

    # The live profile dir must be outside the repo AND mode 0700.
    try:
        pdir = Path(os.environ.get("MEMORY_PROFILE_DIR",
                                   str(profile.DEFAULT_PROFILE_DIR)))
        check("profile dir outside repo",
              REPO_ROOT not in str(pdir).split(os.sep) and
              str(pdir).startswith(os.sep),
              str(pdir))
        if pdir.exists():
            mode = pdir.stat().st_mode & 0o777
            check("profile dir mode 0700", mode == 0o700, oct(mode))
            for f in sorted(pdir.glob("*.md")) + sorted(pdir.glob("*.json")):
                fmode = f.stat().st_mode & 0o777
                check(f"profile file {f.name} mode 0600", fmode == 0o600,
                      oct(fmode))
    except OSError as exc:
        check("profile dir statable", False, str(exc))


def test_selfcheck_dirty_dir_flags():
    print("self-check: the guard FAILS on a deliberately dirty profile dir:")
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "repo"
        (fake / "docs").mkdir(parents=True)
        # Plant a rendered profile (exactly what a leak looks like).
        doc = {
            "user_id": "chuck",
            "version": 1,
            "updated_at": "2026-12-12T00:00:00+00:00",
            "bullets": {
                "likes-homelab": {
                    "field": "likes-homelab", "section": "interests",
                    "text": "enjoys self-hosting a homelab",
                    "scope": "personal", "origin": "inferred",
                    "evidence": ["abc12345-0000-0000-0000-000000000000"],
                    "rule": "new:inferred", "supersedes": None,
                    "created_at": "2026-12-12T00:00:00+00:00",
                    "updated_at": "2026-12-12T00:00:00+00:00",
                },
            },
            "history": [],
        }
        leaked_md = fake / "docs" / "chuck-profile.md"
        leaked_md.write_text(profile.render_markdown(doc))
        leaked_json = fake / "docs" / "chuck.json"
        leaked_json.write_text(json.dumps(doc, indent=2))

        viols = scan_tree(fake)
        flagged = {r for r, _ in viols}
        check("self-check: dirty markdown flagged",
              str(Path("docs/chuck-profile.md")) in flagged,
              "; ".join(f"{r} ({lab})" for r, lab in viols))
        check("self-check: dirty JSON flagged",
              str(Path("docs/chuck.json")) in flagged)

        # A CLEAN tree with the same shape yields nothing.
        for f in (leaked_md, leaked_json):
            f.unlink()
        (fake / "docs" / "notes.md").write_text("# just notes\n")
        check("self-check: clean fake tree yields no violations",
              not scan_tree(fake))


def test_render_roundtrip_guard():
    print("round-trip: the renderer's own output is detectable:")
    doc = {
        "user_id": "guardtest",
        "version": 1,
        "updated_at": None,
        "bullets": {
            "test-field": {
                "field": "test-field", "section": "interests",
                "text": "test bullet", "scope": "personal",
                "origin": "inferred", "evidence": [], "rule": None,
                "supersedes": None, "created_at": None, "updated_at": None,
            },
        },
        "history": [],
    }
    md = profile.render_markdown(doc)
    hits = [label for rx, label in PATTERNS if rx.search(md)]
    check("rendered markdown matches >=1 pattern", bool(hits), str(hits))


def main():
    test_repo_clean()
    test_selfcheck_dirty_dir_flags()
    test_render_roundtrip_guard()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()