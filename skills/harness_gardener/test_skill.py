#!/usr/bin/env python3
"""Unit tests for the harness_gardener skill (harness_todo.md P2-4).

NO live services, NO model calls, NO writes outside a temp repo.
Hermetic: every path (registry, proposals dir, artifact dir, eval
results, ablation doc, tier log) points into a temp dir BEFORE the
skill module is imported (the module reads env at import time).

Covers the two-sided contract:
  MUST-FIRE  — a lapsed registry re-check date produces a fix-up
               proposal (file written, tier-logged, canary untouched);
               a trace failure cluster / tool-fail ratio produces one.
  MUST-NOT-FIRE — a fresh registry + empty traces produces ZERO
               proposals; condition-based (dateless) re-checks never
               lapse; duplicate slugs are skipped; prune proposals
               without P0-1 evidence are DROPPED in code; forbidden
               targets and invented evidence refs are dropped; LLM
               failure degrades gracefully.

Run with plain python3 (no pytest, no pymysql, no mem0):
    python3 skills/harness_gardener/test_skill.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER_ROOT = HERE.parent / "runner"
SKILL_PATH = HERE / "skill.py"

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


# ---------------------------------------------------------------------------
# Hermetic environment (set BEFORE the module import — env is read there)
# ---------------------------------------------------------------------------

_TMP = tempfile.mkdtemp(prefix="gardener_test_")
REPO = Path(_TMP) / "repo"
(REPO / "docs" / "harness").mkdir(parents=True)
(REPO / "evals" / "results").mkdir(parents=True)
(REPO / "proposals").mkdir(parents=True)
(REPO / "canary_dir").mkdir(parents=True)
CANARY = REPO / "canary_dir" / "canary.txt"
CANARY.write_text("MUST NEVER CHANGE\n")
CANARY_BEFORE = CANARY.read_bytes()

FUTURE = "2099-01-01"
PAST = "2020-01-01"

REGISTRY_TEXT = f"""# Provenance registry (test fixture)

| surface | path | exists because | re-check when |
|---|---|---|---|
| stale guard | `docs/harness/ABLATION.md` | exists because test incident A | at the next upgrade (backstop {PAST}) |
| fresh guard | `docs/harness/EVAL_PROTOCOL.md` | exists because test incident B | at the next model change (backstop {FUTURE}) |
| condition guard | `docs/harness/PRESERVATION.md` | exists because test incident C | when the schema changes |
"""

FRESH_REGISTRY_TEXT = f"""# Provenance registry (test fixture — fresh)

| surface | path | exists because | re-check when |
|---|---|---|---|
| fresh guard | `docs/harness/EVAL_PROTOCOL.md` | exists because test incident B | at the next model change (backstop {FUTURE}) |
| condition guard | `docs/harness/PRESERVATION.md` | exists because test incident C | when the schema changes |
"""

(os.environ["HARNESS_GARDENER_REPO"]) = str(REPO)
os.environ["HARNESS_GARDENER_REGISTRY"] = str(REPO / "docs" / "harness" / "PROVENANCE.md")
os.environ["HARNESS_GARDENER_PROPOSALS_DIR"] = str(REPO / "proposals")
os.environ["HARNESS_GARDENER_ARTIFACT_DIR"] = str(Path(_TMP) / "artifacts")
os.environ["HARNESS_GARDENER_EVAL_RESULTS"] = str(REPO / "evals" / "results")
os.environ["HARNESS_GARDENER_ABLATION_DOC"] = str(REPO / "docs" / "harness" / "ABLATION.md")
os.environ["MEMORY_TIER_LOG"] = str(Path(_TMP) / "tier_log.jsonl")
os.environ["HARNESS_GARDENER_TRACE_DAYS"] = "30"

# Write the registry fixture to the hermetic path.
Path(os.environ["HARNESS_GARDENER_REGISTRY"]).write_text(REGISTRY_TEXT)

sys.path.insert(0, str(RUNNER_ROOT))
_spec = importlib.util.spec_from_file_location("skill_harness_gardener", SKILL_PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


class FakeJob:
    def __init__(self):
        self.logs: list[str] = []
        self.artifact = None

    def add_log(self, msg: str):
        self.logs.append(msg)

    def set_artifact(self, path: str):
        self.artifact = path


class FakeClient:
    """chat_completion returning a preset JSON payload (or raising)."""

    def __init__(self, payload=None, raise_error: bool = False):
        self.payload = payload
        self.raise_error = raise_error
        self.calls = 0

    def chat_completion(self, alias, messages, temperature=0.2):
        self.calls += 1
        if self.raise_error:
            raise RuntimeError("gateway down")
        return {"choices": [{"message": {"content": json.dumps(self.payload or {})}}]}


def _reset_dirs():
    """Clear proposals + artifacts + tier log between tests (keep the
    registry + canary)."""
    for p in (REPO / "proposals").glob("*.md"):
        p.unlink()
    art = Path(os.environ["HARNESS_GARDENER_ARTIFACT_DIR"])
    if art.exists():
        for p in art.glob("*"):
            p.unlink()
    tlog = Path(os.environ["MEMORY_TIER_LOG"])
    if tlog.exists():
        tlog.unlink()


def _run(client=None, params=None, job=None):
    return mod.run(params or {}, job, client)


class _fresh_registry:
    """Swap in the fresh-only registry for the duration of the block
    (the mixed fixture contains a deliberately stale entry)."""

    def __enter__(self):
        self.reg = Path(os.environ["HARNESS_GARDENER_REGISTRY"])
        self.original = self.reg.read_text()
        self.reg.write_text(FRESH_REGISTRY_TEXT)
        return self

    def __exit__(self, *exc):
        self.reg.write_text(self.original)
        return False


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_fresh_registry_no_signals_must_not_fire():
    print("MUST-NOT-FIRE: fresh registry + no traces + no client -> zero proposals:")
    _reset_dirs()
    reg = Path(os.environ["HARNESS_GARDENER_REGISTRY"])
    original = reg.read_text()
    reg.write_text(FRESH_REGISTRY_TEXT)
    try:
        r = _run()
    finally:
        reg.write_text(original)
    check("run completes", "summary" in r, r.get("summary", ""))
    check("zero findings", len(r["findings"]) == 0, json.dumps(r["findings"])[:200])
    check("zero proposals", not r["proposals_new"], json.dumps(r["proposals_new"])[:200])
    check("no proposal files written", not list((REPO / "proposals").glob("*.md")))
    check("digest artifact written", r["artifact_path"] and Path(r["artifact_path"]).is_file())


def test_registry_stale_must_fire():
    print("MUST-FIRE: lapsed registry re-check date -> fix-up proposal:")
    _reset_dirs()
    r = _run(job=FakeJob())
    check("one finding (the PAST entry)",
          any(f["kind"] == "registry_stale" and f["path"] == "docs/harness/ABLATION.md"
              for f in r["findings"]), json.dumps(r["findings"])[:300])
    check("future-dated entry does NOT lapse",
          not any(f.get("path") == "docs/harness/EVAL_PROTOCOL.md" for f in r["findings"]))
    check("condition-based (dateless) entry does NOT lapse",
          not any(f.get("path") == "docs/harness/PRESERVATION.md" for f in r["findings"]))
    check("one proposal filed", len(r["proposals_new"]) == 1, json.dumps(r["proposals_new"])[:300])
    files = list((REPO / "proposals").glob("*-gardener-provenance-*.md"))
    check("proposal file written in proposals dir", len(files) == 1, str(files))
    if files:
        text = files[0].read_text()
        check("proposal names the lapsed date", PAST in text)
        check("proposal targets the registry doc only",
              "docs/harness/PROVENANCE.md" in text and "ABLATION.md" not in text.split("## Files touched")[1])
    check("canary untouched", CANARY.read_bytes() == CANARY_BEFORE)
    check("tier log records proposal_filed",
          Path(os.environ["MEMORY_TIER_LOG"]).exists()
          and "proposal_filed" in Path(os.environ["MEMORY_TIER_LOG"]).read_text())


def test_dedupe_rerun():
    print("MUST-NOT-FIRE: same-day re-run does not duplicate a proposal:")
    _reset_dirs()
    _run()
    r2 = _run()
    check("second run files nothing new", not r2["proposals_new"], json.dumps(r2["proposals_new"])[:200])
    check("skip reason recorded", any("already open" in s for s in r2["proposals_skipped"]),
          json.dumps(r2["proposals_skipped"])[:200])


def test_trace_cluster_must_fire():
    print("MUST-FIRE: trace failure cluster -> investigate proposal:")
    _reset_dirs()
    original = mod._collect_trace_summary
    mod._collect_trace_summary = lambda days: {
        "jobs_total": 10,
        "jobs_by_status": {"failed": 4, "completed": 6},
        "worst_failure_skills": [("media_film", 4)],
        "telemetry": {"tool_calls": 5, "tool_failures": 0},
    }
    try:
        with _fresh_registry():
            r = _run(job=FakeJob())
    finally:
        mod._collect_trace_summary = original
    check("cluster finding present",
          any(f["kind"] == "trace_failure_cluster" and f["skill"] == "media_film"
              for f in r["findings"]), json.dumps(r["findings"])[:300])
    check("exactly one proposal filed", len(r["proposals_new"]) == 1,
          json.dumps(r["proposals_new"])[:300])
    check("proposal carries the trace evidence",
          r["proposals_new"] and r["proposals_new"][0]["evidence"] == ["trace:media_film"],
          json.dumps(r["proposals_new"])[:300])


def test_tool_fail_ratio_must_fire():
    print("MUST-FIRE: gateway tool-failure ratio over threshold -> proposal:")
    _reset_dirs()
    original = mod._collect_trace_summary
    mod._collect_trace_summary = lambda days: {
        "jobs_total": 2,
        "jobs_by_status": {"completed": 2},
        "worst_failure_skills": [],
        "telemetry": {"tool_calls": 20, "tool_failures": 15},
    }
    try:
        with _fresh_registry():
            r = _run()
    finally:
        mod._collect_trace_summary = original
    check("ratio finding present",
          any(f["kind"] == "tool_fail_ratio" for f in r["findings"]))
    check("proposal filed", len(r["proposals_new"]) == 1, json.dumps(r["proposals_new"])[:200])


def test_below_threshold_must_not_fire():
    print("MUST-NOT-FIRE: failure counts below thresholds stay silent:")
    _reset_dirs()
    original = mod._collect_trace_summary
    mod._collect_trace_summary = lambda days: {
        "jobs_total": 8,
        "jobs_by_status": {"failed": 2, "completed": 6},
        "worst_failure_skills": [("content_writer", 2)],  # < MIN_TRACE_FAILURES (3)
        "telemetry": {"tool_calls": 20, "tool_failures": 4},  # 20% < 50%
    }
    try:
        with _fresh_registry():
            r = _run()
    finally:
        mod._collect_trace_summary = original
    check("no findings", not r["findings"], json.dumps(r["findings"])[:200])
    check("no proposals", not r["proposals_new"])


def test_prune_gate_must_fire_and_not_fire():
    print("prune-before-plant: prune needs P0-1 evidence (enforced in code):")
    _reset_dirs()
    rows = mod.parse_registry(REGISTRY_TEXT)
    trace_skills = {"media_film"}
    # WITHOUT golden evidence (no evals/results/latest.json):
    p_no = {"slug": "gardener-prune-thing", "title": "prune", "action": "prune",
            "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]}
    ok, reason = mod._proposal_allowed(p_no, rows, trace_skills)
    check("prune WITHOUT golden/ablation evidence is dropped", not ok, reason)
    check("drop reason names the gate", "P0-1" in reason, reason)
    # WITH a golden ref but no golden-run artifact on disk: still dropped.
    p_golden_no_artifact = {"slug": "gardener-prune-thing", "title": "prune", "action": "prune",
                            "evidence": ["golden:latest"]}
    ok2, reason2 = mod._proposal_allowed(p_golden_no_artifact, rows, trace_skills)
    check("golden ref without a golden-run artifact is dropped", not ok2, reason2)
    # WITH the artifact present: accepted.
    (REPO / "evals" / "results" / "latest.json").write_text("{}\n")
    try:
        ok3, reason3 = mod._proposal_allowed(p_golden_no_artifact, rows, trace_skills)
        check("prune WITH P0-1 evidence is accepted", ok3, reason3)
    finally:
        (REPO / "evals" / "results" / "latest.json").unlink()


def test_forbidden_and_invented_refs():
    print("guardrails: forbidden targets + invented evidence refs are dropped:")
    _reset_dirs()
    rows = mod.parse_registry(REGISTRY_TEXT)
    bad_file = {"slug": "gardener-x", "title": "x", "action": "fix",
                "files": ["compose/compose.ai-core.yml"],
                "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]}
    ok, reason = mod._proposal_allowed(bad_file, rows, set())
    check("forbidden target dropped", not ok and "forbidden" in reason, reason)
    invented = {"slug": "gardener-y", "title": "y", "action": "fix",
                "evidence": ["registry:docs/harness/NOPE.md#recheck=2020-01-01"]}
    ok2, reason2 = mod._proposal_allowed(invented, rows, set())
    check("invented registry ref dropped", not ok2, reason2)
    invented_trace = {"slug": "gardener-z", "title": "z", "action": "fix",
                      "evidence": ["trace:not_a_real_skill"]}
    ok3, _ = mod._proposal_allowed(invented_trace, rows, {"media_film"})
    check("invented trace ref dropped", not ok3)


def test_llm_failure_degrades():
    print("LLM pass: failure degrades gracefully; deterministic findings still file:")
    _reset_dirs()
    client = FakeClient(raise_error=True)
    r = _run(client=client)
    check("run completes despite gateway failure", "summary" in r, r.get("summary", ""))
    check("deterministic proposal still filed", len(r["proposals_new"]) == 1,
          json.dumps(r["proposals_new"])[:200])
    check("client was called once", client.calls == 1)


def test_llm_cap_and_guardrails():
    print("LLM pass: cap + slug guard applied to LLM output:")
    _reset_dirs()
    client = FakeClient(payload={"proposals": [
        {"slug": "gardener-llm-one", "title": "one", "action": "fix",
         "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]},
        {"slug": "gardener-llm-two", "title": "two", "action": "fix",
         "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]},
        {"slug": "gardener-llm-three", "title": "three", "action": "fix",
         "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]},
        {"slug": "not-a-gardener-slug", "title": "four", "action": "fix",
         "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]},
    ]})
    r = _run(client=client)
    llm_filed = [p for p in r["proposals_new"] if p["slug"].startswith("gardener-llm-")]
    check("at most MAX_LLM_PROPOSALS (2) LLM proposals", len(llm_filed) <= 2,
          json.dumps([p["slug"] for p in llm_filed]))
    check("total capped at MAX_PROPOSALS (5)", len(r["proposals_new"]) <= 5)
    check("non-gardener slug skipped",
          any("non-gardener" in s or "gardener-" in s for s in r["proposals_skipped"])
          or not any(p["slug"] == "not-a-gardener-slug" for p in r["proposals_new"]))


def test_registry_parser_lenient():
    print("registry parser: lenient on malformed rows:")
    rows = mod.parse_registry(
        "| surface | path | exists because | re-check when |\n"
        "|---|---|---|---|\n"
        "| a | `x/y.py` | because | 2020-01-01 |\n"
        "| broken row |\n"
        "| ext | `external:~/t.ts` | because | 2020-01-01 |\n")
    check("well-formed row parsed", len(rows) == 1 and rows[0]["path"] == "x/y.py",
          json.dumps(rows))


def test_slug_guard_direct():
    print("slug guard: non-gardener slugs are refused by _apply_proposals:")
    _reset_dirs()
    rows = mod.parse_registry(REGISTRY_TEXT)
    result = mod._apply_proposals(
        [{"slug": "not-a-gardener-slug", "title": "x", "action": "fix",
          "evidence": ["registry:docs/harness/ABLATION.md#recheck=2020-01-01"]}],
        rows, set(), "2026-12-13", FakeJob(), "chuck")
    check("refused", not result["new"], json.dumps(result)[:200])
    check("skip reason recorded", any("non-gardener" in s for s in result["skipped"]),
          json.dumps(result["skipped"]))


def test_days_clamp():
    print("params: days clamped to 1-90:")
    _reset_dirs()
    r = _run(params={"days": 999})
    check("clamped to 90", r["window_days"] == 90, str(r["window_days"]))
    r2 = _run(params={"days": -5})
    check("floor at 1", r2["window_days"] == 1, str(r2["window_days"]))


def test_no_writes_outside_sandbox():
    print("sandbox: nothing outside proposals/ + artifacts/ + tier log changed:")
    _reset_dirs()
    _run(client=FakeClient(payload={"proposals": []}))
    check("canary untouched", CANARY.read_bytes() == CANARY_BEFORE)
    check("registry unchanged",
          Path(os.environ["HARNESS_GARDENER_REGISTRY"]).read_text() == REGISTRY_TEXT)
    check("no stray files in repo root",
          not any(p.name not in ("docs", "evals", "proposals", "canary_dir")
                  for p in REPO.iterdir()), str(list(REPO.iterdir())))


def main() -> int:
    test_fresh_registry_no_signals_must_not_fire()
    test_registry_stale_must_fire()
    test_dedupe_rerun()
    test_trace_cluster_must_fire()
    test_tool_fail_ratio_must_fire()
    test_below_threshold_must_not_fire()
    test_prune_gate_must_fire_and_not_fire()
    test_forbidden_and_invented_refs()
    test_llm_failure_degrades()
    test_llm_cap_and_guardrails()
    test_slug_guard_direct()
    test_registry_parser_lenient()
    test_days_clamp()
    test_no_writes_outside_sandbox()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        return 1
    print(f"RESULT: ALL PASS ({PASS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
