#!/usr/bin/env python3
"""P1-1 promotion dry-run over ARCHIVED harness_reflection digests.

Reads the archived weekly reflection artifacts (the real ones under
``HARNESS_REFLECTION_ARTIFACT_DIR``, default
/home/chuck/data/media/homelab_reports/harness_reflection/), extracts
every ``correction (high)`` line the reflection runs actually stored
(the same repeated-correction signal the P1-1 promotion pipeline
proposes from), and runs the candidate pipeline over them in DRY-RUN
mode:

  - candidates are computed with the REAL deterministic guardrails
    (occurrence floor, evidence grammar, dedupe against the LIVE
    profile, cap);
  - steer candidates would be filed as Tier C proposals — in dry-run
    they are only previewed (no file writes, no DB rows);
  - the profile store is NEVER written (preference/pitfall candidates
    are propose-only by design; adding them is a human decision via
    ``cli/memory-profile.sh add``).

Usage (host, no services needed):
    python3 skills/harness_reflection/dryrun_promote.py [--user chuck]
        [--dir /home/chuck/data/media/homelab_reports/harness_reflection]

Exit 0 = dry-run completed (candidates may legitimately be zero).
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER_ROOT = HERE.parent / "runner"  # skills/runner (memory package)
sys.path.insert(0, str(RUNNER_ROOT))

SKILL_PATH = HERE / "skill.py"

# The digest line the reflection run writes for a stored correction:
#   - correction (high): <text> (preference; corrected the assistant
#     3x — session:sess-x, 2026-11-15)
CORRECTION_RE = re.compile(
    r"^- correction \(high\): (?P<text>.+?) \(preference; corrected the "
    r"assistant (?P<count>\d+)x — (?P<ref>(?:session|memory|job|git|kanban):"
    r"[^\s,]+), (?P<date>\d{4}-\d{2}-\d{2})\)\s*$",
    re.MULTILINE,
)


def load_skill():
    spec = importlib.util.spec_from_file_location("skill_harness_reflection",
                                                  SKILL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def collect_corrections(artifact_dir: Path) -> tuple[list[dict], list[str]]:
    """Extract correction lines from every archived digest."""
    items: list[dict] = []
    files = sorted(artifact_dir.glob("harness_reflection_*.md"))
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"  ! cannot read {f.name}: {exc}")
            continue
        for m in CORRECTION_RE.finditer(text):
            items.append({
                "text": m.group("text").strip(),
                "count": int(m.group("count")),
                "ref": m.group("ref").strip(),
                "date": m.group("date"),
                "source_digest": f.name,
            })
    return items, [f.name for f in files]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--user", default="chuck")
    ap.add_argument("--dir",
                    default="/home/chuck/data/media/homelab_reports/"
                            "harness_reflection")
    args = ap.parse_args()

    artifact_dir = Path(args.dir)
    if not artifact_dir.is_dir():
        print(f"ERROR: no such artifact dir: {artifact_dir}")
        return 1

    mod = load_skill()
    corrections, digest_files = collect_corrections(artifact_dir)
    print(f"dry-run over {len(digest_files)} archived digest(s) in {artifact_dir}")
    print(f"extracted {len(corrections)} stored correction line(s)")
    if not corrections:
        print("nothing to promote — done (no corrections archived).")
        return 0

    # Rebuild the minimal inputs the guardrails validate against: every
    # ref cited by an archived correction is, by construction, a ref the
    # reflection run validated at the time; we re-declare them here so
    # the dry-run exercises the SAME grammar checks (and would drop a
    # ref that no longer matches the grammar).
    session_ids = sorted({c["ref"].split(":", 1)[1] for c in corrections
                          if c["ref"].startswith("session:")})
    inputs = {
        "date_str": max(c["date"] for c in corrections),
        "memories": [],
        "sessions": [{"session_id": s} for s in session_ids],
        "jobs": [],
        "git": [],
        "kanban": None,
        "open_proposals": [],
        "signals": {"failed": [], "retried": [], "cancelled": [],
                    "awaiting_approval": []},
    }
    analysis = {"profile_bullets": [
        {
            "text": c["text"],
            "kind": "preference",  # archived corrections are preferences
            "field": mod._slugify(c["text"])[:48] or "profile-bullet",
            "count": c["count"],
            "evidence": [c["ref"]],
        }
        for c in corrections
    ]}

    result = mod._apply_profile_bullets(
        args.user, analysis, inputs, inputs["date_str"], job=None,
        dry_run=True,
    )

    print()
    print(f"DRY-RUN RESULT (user={args.user}, window end "
          f"{inputs['date_str']}):")
    cands = result["candidates"]
    print(f"  candidate bullets (propose-only): {len(cands)}")
    for c in cands:
        print(f"    - [{c['kind']}] {c['field']} (x{c['count']}; "
              f"{', '.join(c['evidence'])})")
        print(f"      {c['text'][:110]}")
        print(f"      add: cli/memory-profile.sh add {c['field']} "
              f"\"{c['text'][:80]}\" --kind {c['kind']} --domain <domain>")
    steers = result["steer_proposals"]["new"]
    print(f"  steer-rule candidates (Tier C preview, NOT filed): {len(steers)}")
    for s in steers:
        print(f"    - {s['field']} (x{s['count']}): {s['text'][:100]}")
    skipped = result["skipped"]
    print(f"  skipped by guardrails: {len(skipped)}")
    for s in skipped:
        print(f"    - {s}")
    print()
    print("dry-run wrote NOTHING: no proposal files, no DB rows, no "
          "profile-store writes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
