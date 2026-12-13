#!/usr/bin/env python3
"""Unit tests for the P1-2 skill-scoped lesson store (memory/lessons.py).

Covers the P1-2 checklist items that live in the store module:
  - the schema (skill / category / observation / recommendation /
    scope shared|private / status candidate|validated / evidence with
    success+failure run refs) per harness_todo P1-2;
  - candidate writes are Tier A (uniform tier log, evidence-carrying);
    the store NEVER auto-validates — validate_lesson is the human path
    (shared scope = Tier C, private = Tier B);
  - delta-only restatement (same skill+recommendation refreshes the
    row, evidence merges, no variant rows);
  - deterministic guardrails (skill required, recommendation length,
    evidence-ref grammar);
  - retrieval: query_lessons ranking (validated first) + budget-aware
    render_lessons (the skill-startup surface);
  - archive seeding (P1-2 third box): idempotent, provenance-carrying,
    per-skill counts;
  - propose-only posture: no SKILL.md editing, no proposal transitions,
    no forbidden imports (paired with test_propose_only_guard.py).

Run with plain python3 (no pytest, no live services):
    python3 skills/runner/memory/tests/test_lessons_p1_2.py
"""
from __future__ import annotations

import json
import os
import sys
# P1-4 hermeticity: keep the uniform tier log out of the production sink.
import tempfile as _tierlog_tmp  # noqa: E402
_TIERLOG_PATH = os.path.join(_tierlog_tmp.mkdtemp(prefix="tierlog-lessons-"),
                             "tier_log.jsonl")
os.environ.setdefault("MEMORY_TIER_LOG", _TIERLOG_PATH)

import tempfile  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import lessons  # noqa: E402
from memory import tierlog  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    print(f"  {'PASS' if cond else 'FAIL'}: {name}"
          + (f" — {detail}" if detail else ""))
    if cond:
        PASS += 1
    else:
        FAIL += 1
        FAILURES.append(name)


class _Env:
    """Set env vars for a test block, restore afterwards."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.saved = {}

    def __enter__(self):
        for k, v in self.kwargs.items():
            self.saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


def _tier_entries():
    out = []
    p = tierlog.log_path()  # the real sink (env-redirected above)
    if p.is_file():
        for ln in p.read_text().splitlines():
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    return out


# ── 1. Candidate writes + schema + tier log ─────────────────────────
def test_candidate_write():
    print("lessons P1-2: candidate write (schema + Tier A log):")
    before = len(_tier_entries())
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        res = lessons.add_lesson_candidate(
            skill="media_film",
            recommendation="Probe clip duration before assembling; never "
                           "trust silent acceptance.",
            observation="A 226s plan produced a 181.5s cut (kanban:31).",
            category="execution",
            evidence=["job:j1", "kanban:31"],
            actor="harness_reflection",
            now=now, store_dir=store, tier_log_user="chuck",
        )
        check("write ok", res.get("ok") is True, str(res))
        check("id is skill:recommendation fingerprint",
              str(res.get("id", "")).startswith("media-film:"))
        check("status is candidate", res.get("status") == "candidate")
        rows = lessons.load_lessons(store)
        check("one row stored", len(rows) == 1, str(len(rows)))
        r = rows[0] if rows else {}
        # P1-2 schema keys, all present:
        for key in ("skill", "category", "observation", "recommendation",
                    "scope", "status", "evidence"):
            check(f"schema key present: {key}", key in r)
        check("skill normalized (underscore -> dash)", r.get("skill") == "media-film")
        check("category kept", r.get("category") == "execution")
        check("scope defaults shared", r.get("scope") == "shared")
        check("evidence refs kept", r.get("evidence") == ["job:j1", "kanban:31"])
        # Tier A log entry (uniform sink, P1-4).
        entries = _tier_entries()[before:]
        cand = [e for e in entries if e.get("operation") == "lesson_candidate"]
        check("tier log: lesson_candidate entry", len(cand) == 1, str(entries))
        if cand:
            e = cand[0]
            check("tier log: Tier A", e.get("tier") == "A")
            check("tier log: surface memory", e.get("surface") == "memory")
            check("tier log: evidence refs", e.get("evidence") == ["job:j1", "kanban:31"])
            check("tier log: revert path present", bool(e.get("revert")))
        # Markdown view materialized.
        md = store / "lessons.md"
        check("markdown view written", md.is_file())
        if md.is_file():
            check("markdown names the skill + candidate",
                  "media-film" in md.read_text() and "candidate" in md.read_text())
        # File modes (0600 jsonl per the store posture).
        jpath = store / "lessons.jsonl"
        if jpath.is_file():
            mode = oct(jpath.stat().st_mode & 0o777)
            check("jsonl mode 0600", mode == "0o600", mode)


def test_guardrails():
    print("lessons P1-2: deterministic guardrails:")
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        r1 = lessons.add_lesson_candidate(
            skill="media-film", recommendation="short",
            evidence=["job:x1"], store_dir=store)
        check("short recommendation rejected", not r1.get("ok")
              and "10 characters" in str(r1.get("reason")))
        r2 = lessons.add_lesson_candidate(
            skill="", recommendation="a recommendation long enough",
            evidence=["job:x1"], store_dir=store)
        check("missing skill rejected", not r2.get("ok"), str(r2))
        check("nothing stored yet", lessons.load_lessons(store) == [])
        r3 = lessons.add_lesson_candidate(
            skill="media-film",
            recommendation="a recommendation long enough",
            evidence=["invented-ref-no-grammar"], store_dir=store)
        check("bad evidence ref rejected", not r3.get("ok")
              and "evidence" in str(r3.get("reason")))
        r4 = lessons.add_lesson_candidate(
            skill="media-film",
            recommendation="a recommendation long enough",
            evidence=["not a ref"], store_dir=store)
        check("non-grammar evidence rejected", not r4.get("ok"))
        check("nothing stored after rejections", lessons.load_lessons(store) == [])


def test_delta_only_restatement():
    print("lessons P1-2: delta-only restatement (write-time dedupe):")
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        rec = "Verify every requested field in the job result before " \
              "declaring a cut done."
        lessons.add_lesson_candidate(
            skill="media-pipeline", recommendation=rec,
            observation="duration silently ignored (first run)",
            evidence=["job:j1"], store_dir=store)
        res2 = lessons.add_lesson_candidate(
            skill="media-pipeline", recommendation=rec,
            observation="duration silently ignored — second occurrence",
            evidence=["job:j1", "job:j2"], store_dir=store)
        rows = lessons.load_lessons(store)
        check("no variant row (one logical lesson)", len(rows) == 1, str(len(rows)))
        check("same id", res2.get("id") == lessons.lesson_id("media-pipeline", rec))
        r = rows[0]
        check("newest observation wins",
              "second occurrence" in str(r.get("observation")))
        check("evidence merged (prior refs retained)",
              "job:j1" in r.get("evidence")
              and "job:j2" in r.get("evidence"), str(r.get("evidence")))


# ── 2. Validation is the HUMAN path only ────────────────────────────
def test_validate_human_path():
    print("lessons P1-2: validate = human path (Tier C shared / B private):")
    before = len(_tier_entries())
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        rec = "QC keyframes before assembling downstream shots."
        lessons.add_lesson_candidate(
            skill="media-film", recommendation=rec,
            evidence=["job:j3"], store_dir=store)
        lid = lessons.lesson_id("media-film", rec)
        # service/unknown never validate.
        r = lessons.validate_lesson(lid, actor="service", store_dir=store)
        check("service cannot validate", not r.get("ok"), str(r))
        r = lessons.validate_lesson(lid, actor="unknown", store_dir=store)
        check("unknown cannot validate", not r.get("ok"))
        # Human validation (shared scope) -> validated, Tier C logged.
        r = lessons.validate_lesson(lid, actor="chuck", store_dir=store)
        check("human validation ok", r.get("ok") is True, str(r))
        check("shared-scope validation is Tier C", r.get("tier") == "C")
        rows = lessons.load_lessons(store)
        check("status now validated",
              rows and rows[0].get("status") == "validated")
        check("validated_by recorded",
              rows and rows[0].get("validated_by") == "chuck")
        entries = _tier_entries()[before:]
        val = [e for e in entries if e.get("operation") == "lesson_validated"]
        check("tier log: lesson_validated (Tier C)",
              len(val) == 1 and val[0].get("tier") == "C", str(entries))
        # Private scope validation -> Tier B.
        rec2 = "My aesthetic: prefer grainy 90s texture in portraits."
        lessons.add_lesson_candidate(
            skill="portrait-style", recommendation=rec2,
            evidence=["session:s1"], scope="private", store_dir=store)
        lid2 = lessons.lesson_id("portrait-style", rec2)
        r2 = lessons.validate_lesson(lid2, actor="chuck", store_dir=store)
        check("private validation is Tier B", r2.get("tier") == "B", str(r2))
        # Missing lesson -> not found.
        r3 = lessons.validate_lesson("nope:missing", actor="chuck",
                                     store_dir=store)
        check("unknown id rejected", not r3.get("ok")
              and "no such lesson" in str(r3.get("reason")))


# ── 3. Retrieval (skill-startup wiring) ─────────────────────────────
def test_retrieval():
    print("lessons P1-2: retrieval (query + budget-aware render):")
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        rec_a = "Retry media job submissions with exponential backoff."
        rec_b = "Pin QC prompts to the actual scene subject."
        lessons.add_lesson_candidate(
            skill="media-film", recommendation=rec_a,
            evidence=["job:j1"], store_dir=store)
        lessons.add_lesson_candidate(
            skill="media-film", recommendation=rec_b,
            evidence=["job:j2"], store_dir=store)
        # Validate only rec_b -> it must rank first.
        lessons.validate_lesson(lessons.lesson_id("media-film", rec_b),
                                actor="chuck", store_dir=store)
        q = lessons.query_lessons(skill="media-film", store_dir=store)
        check("query returns both", len(q) == 2, str(len(q)))
        check("validated ranks first",
              q and q[0].get("recommendation") == rec_b)
        q2 = lessons.query_lessons(skill="media-film", status="validated",
                                   store_dir=store)
        check("status filter", len(q2) == 1 and q2[0].get("status") == "validated")
        q3 = lessons.query_lessons(skill="other-skill", store_dir=store)
        check("skill filter isolates", q3 == [])
        rendered = lessons.render_lessons(skill="media-film",
                                          token_budget=400, store_dir=store)
        check("render non-empty", bool(rendered))
        check("render carries the header", rendered.startswith("[lessons:media-film]"))
        check("candidate labeled", "(candidate)" in rendered)
        # The validated line is the one WITHOUT the (candidate) marker.
        val_line = next((ln for ln in rendered.splitlines()
                         if rec_b[:30] in ln), "")
        check("validated unlabeled", bool(val_line) and "(candidate)" not in val_line,
              val_line)
        tight = lessons.render_lessons(skill="media-film", token_budget=8,
                                       store_dir=store)
        check("tiny budget drops everything", tight == "", repr(tight[:40]))


# ── 4. Archive seeding (P1-2 third box) ─────────────────────────────
def test_seeding():
    print("lessons P1-2: archive seeding (idempotent + provenance):")
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp):
        store = Path(tmp)
        r1 = lessons.seed_lessons(store_dir=store)
        check("seeded >= 10 lessons", len(r1.get("seeded", [])) >= 10,
              str(len(r1.get("seeded", []))))
        check("no seed errors", not r1.get("errors"), str(r1.get("errors")))
        # Idempotent: second run skips everything.
        r2 = lessons.seed_lessons(store_dir=store)
        check("re-run skips all (idempotent)",
              not r2.get("seeded") and len(r2.get("skipped", [])) == len(r1["seeded"]),
              str(r2))
        rows = lessons.load_lessons(store)
        check("row count == seeded count", len(rows) == len(r1["seeded"]))
        # Every seeded row: candidate status + provenance evidence.
        all_candidate = all(str(r.get("status")) == "candidate" for r in rows)
        check("seeded rows are candidates (human validates)", all_candidate)
        prov = all(any(str(e).startswith(("archive:", "fixture:"))
                       for e in (r.get("evidence") or [])) for r in rows)
        check("every seed carries provenance (archive:/fixture: ref)", prov)
        # Per-skill counts (the Verify line of the original TODO 5).
        stats = lessons.lesson_stats(store)
        check("per-skill counts reported",
              stats["by_skill"].get("media-film", 0) >= 4
              and stats["by_skill"].get("media-pipeline", 0) >= 2,
              str(stats["by_skill"]))
        # Force re-run refreshes, never duplicates.
        r3 = lessons.seed_lessons(force=True, store_dir=store)
        check("force re-run does not duplicate",
              len(lessons.load_lessons(store)) == len(rows))


def test_env_dir_default():
    print("lessons P1-2: store dir resolution (env NAME only):")
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=tmp,
                                                    MEMORY_PROFILE_DIR=None):
        check("MEMORY_LESSONS_DIR wins", str(lessons.lessons_dir()) == tmp)
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_LESSONS_DIR=None,
                                                    MEMORY_PROFILE_DIR=tmp):
        check("falls back to MEMORY_PROFILE_DIR",
              str(lessons.lessons_dir()) == tmp)


def main():
    tests = [
        test_candidate_write,
        test_guardrails,
        test_delta_only_restatement,
        test_validate_human_path,
        test_retrieval,
        test_seeding,
        test_env_dir_default,
    ]
    for fn in tests:
        fn()
    print()
    print("=" * 60)
    print(f"PASS: {PASS}  FAIL: {FAIL}")
    if FAILURES:
        print("Failures:")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)


if __name__ == "__main__":
    main()