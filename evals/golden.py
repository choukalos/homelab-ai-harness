#!/usr/bin/env python3
"""Golden suite + eval harness (harness_todo.md P0-1) — the objective arbiter.

Every proposed harness change (skill edits, prompt changes, model routing,
context cuts, capability removal) is measured against the frozen fixtures in
`evals/fixtures/` before accept/dismiss. See `docs/harness/EVAL_PROTOCOL.md`
for the comparison protocol and `docs/harness/ABLATION.md` for the quarterly
ablation pass (Principle 2 removal evidence).

Design rules (from harness_todo.md P0-1 + HARNESS_PRINCIPLES.md):
  - Fixtures are FROZEN: a fixture is mined from a real failure (kanban
    friction logs, skill-job history, session archives) and never edited
    without a version bump + a note in its `changelog`.
  - Deterministic scorers first; `judge: llm` is allowed only where no
    deterministic check can express the rubric (and those evals are
    EXCLUDED from the arbiter verdict by default — see --include-llm-judge).
  - Stochastic (media) evals: samples < 1 are recorded as skipped by default
    (`--samples N` to run them); one lucky generation is never the verdict.
  - This script never edits fixtures, proposals, or harness config. It only
    reads fixtures and writes run/comparison artifacts under evals/results/.
  - No secret values: the LiteLLM key is read from the environment
    (LITELLM_KEY_INTERNAL, fallback LITELLM_MASTER_KEY — NAMES only here).

Subcommands:
    validate            validate every fixture (schema + rubric sanity)
    self-test           validate + scorer unit checks + a no-op dry-run
                        comparison (must report a zero delta)
    run [--live]        execute the suite; default is a DRY RUN (fixture
                        validation only, no model calls). --live calls the
                        LiteLLM gateway (LITELLM_KEY_INTERNAL) and scores
                        outputs deterministically. Results land in
                        evals/results/<ts>-<label>.json (+ latest.json).
    compare A.json B.json
                        before/after comparison of two run records:
                        per-eval flips, pass-rate delta, first-pass KPI
                        snapshot (best-effort), verdict per the protocol.

Exit codes: 0 = ok, 1 = validation/fixture failure or (for run --live) any
scored eval failed, 2 = usage/setup error.

Usage examples (repo root, plain python3 — no pytest on this host):
    python3 evals/golden.py validate
    python3 evals/golden.py self-test
    python3 evals/golden.py run --tag baseline            # dry run
    python3 evals/golden.py run --tag post-skill-rev --live --only f01,f07
    python3 evals/golden.py compare evals/results/a.json evals/results/b.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
FIXTURE_DIR = HERE / "fixtures"
RESULTS_DIR = HERE / "results"

ENV_FILE = REPO_ROOT / ".env"
LITELLM_URL = os.environ.get("LITELLM_PROXY_URL", "http://192.168.4.54:4000").rstrip("/")
DEFAULT_EVAL_MODEL = os.environ.get("GOLDEN_EVAL_MODEL", "matrix-coder")
CLIENT_TAG = "golden-suite"

EVAL_ID_RE = re.compile(r"^f\d{2,3}$")
CATEGORIES = {"harness-behavior", "writing", "creative", "research",
              "presentation", "media-pipeline"}
REQUIRED_KEYS = ("id", "version", "category", "source", "failure_class",
                 "prompt", "rubric")

# --------------------------------------------------------------------------
# Deterministic check functions. Each takes (output: str, spec: dict) and
# returns (ok: bool, detail: str). No LLM in a check — ever.
# --------------------------------------------------------------------------

def _check_contains_all(output: str, spec: dict) -> Tuple[bool, str]:
    needles = spec.get("needles", [])
    missing = [n for n in needles if n.lower() not in output.lower()]
    return (not missing), f"missing={missing}" if missing else f"all {len(needles)} present"


def _check_not_contains(output: str, spec: dict) -> Tuple[bool, str]:
    mode = spec.get("mode", "any")  # any = at least one present fails
    needles = spec.get("needles", [])
    hits = [n for n in needles if (n.lower() in output.lower() if mode == "any"
                                   else output.lower().count(n.lower()) > spec.get("max_count", 0))]
    return (not hits), f"forbidden present={hits}" if hits else "none present"


def _check_regex_any(output: str, spec: dict) -> Tuple[bool, str]:
    patterns = spec.get("patterns", [])
    flags = re.IGNORECASE if spec.get("ignore_case", True) else 0
    hit = any(re.search(p, output, flags) for p in patterns)
    return hit, f"matched" if hit else f"no pattern matched ({len(patterns)} tried)"


def _check_word_count_range(output: str, spec: dict) -> Tuple[bool, str]:
    lo, hi = spec.get("min", 0), spec.get("max", 10**9)
    n = len(output.split())
    return (lo <= n <= hi), f"words={n} range=[{lo},{hi}]"


def _check_line_count_range(output: str, spec: dict) -> Tuple[bool, str]:
    lo, hi = spec.get("min", 0), spec.get("max", 10**9)
    n = len([l for l in output.splitlines() if l.strip()])
    return (lo <= n <= hi), f"lines={n} range=[{lo},{hi}]"


def _check_json_valid(output: str, spec: dict) -> Tuple[bool, str]:
    # Accept a fenced ```json block or a bare document.
    text = output.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1).strip()
    try:
        json.loads(text)
        return True, "valid JSON"
    except Exception as exc:  # noqa: BLE001
        return False, f"invalid JSON: {exc}"


def _check_json_has_keys(output: str, spec: dict) -> Tuple[bool, str]:
    text = output.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1).strip()
    try:
        doc = json.loads(text)
    except Exception as exc:  # noqa: BLE001
        return False, f"not JSON: {exc}"
    missing = [k for k in spec.get("keys", []) if not _has_key(doc, k)]
    return (not missing), f"missing keys={missing}" if missing else "keys present"


def _has_key(doc: Any, key: str) -> bool:
    if isinstance(doc, dict):
        return key in doc or any(_has_key(v, key) for v in doc.values())
    if isinstance(doc, list):
        return any(_has_key(item, key) for item in doc)
    return False


def _check_max_occurrences(output: str, spec: dict) -> Tuple[bool, str]:
    needle = spec.get("needle", "")
    n = output.lower().count(needle.lower())
    cap = spec.get("max", 0)
    return (n <= cap), f"occurrences={n} max={cap}"


CHECKS = {
    "contains_all": _check_contains_all,
    "not_contains": _check_not_contains,
    "regex_any": _check_regex_any,
    "word_count_range": _check_word_count_range,
    "line_count_range": _check_line_count_range,
    "json_valid": _check_json_valid,
    "json_has_keys": _check_json_has_keys,
    "max_occurrences": _check_max_occurrences,
}


def score_output(output: str, rubric: dict) -> List[dict]:
    """Score one output against a rubric. Returns per-check results."""
    results = []
    for check in rubric.get("checks", []):
        ctype = check.get("type")
        fn = CHECKS.get(ctype)
        if fn is None:
            results.append({"type": ctype, "ok": False,
                            "detail": f"unknown check type {ctype!r}"})
            continue
        try:
            ok, detail = fn(output, check)
        except Exception as exc:  # noqa: BLE001 — a broken check is a failed check
            ok, detail = False, f"check raised: {exc}"
        results.append({"type": ctype, "ok": bool(ok), "detail": detail})
    return results


# --------------------------------------------------------------------------
# Fixture loading + validation
# --------------------------------------------------------------------------

def load_fixtures() -> List[dict]:
    fixtures = []
    for path in sorted(FIXTURE_DIR.glob("f*.json")):
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["_path"] = str(path)
        fixtures.append(doc)
    return fixtures


def validate_fixtures(fixtures: List[dict]) -> List[str]:
    """Schema + rubric sanity. Returns a list of error strings (empty = ok)."""
    errors: List[str] = []
    seen_ids = set()
    for fx in fixtures:
        tag = fx.get("_path", "?")
        for key in REQUIRED_KEYS:
            if key not in fx:
                errors.append(f"{tag}: missing key {key!r}")
        fid = str(fx.get("id", ""))
        if not EVAL_ID_RE.match(fid):
            errors.append(f"{tag}: bad id {fid!r} (want fNN)")
        if fid in seen_ids:
            errors.append(f"{tag}: duplicate id {fid}")
        seen_ids.add(fid)
        if fx.get("category") not in CATEGORIES:
            errors.append(f"{tag}: bad category {fx.get('category')!r}")
        if not isinstance(fx.get("version"), int) or fx["version"] < 1:
            errors.append(f"{tag}: version must be a positive int")
        src = fx.get("source", {})
        if not isinstance(src, dict) or not src.get("refs"):
            errors.append(f"{tag}: source.refs must be a non-empty list "
                          "(mined-from-real-failure requirement)")
        prompt = fx.get("prompt", "")
        if not isinstance(prompt, str) or len(prompt.strip()) < 20:
            errors.append(f"{tag}: prompt too short/missing")
        rubric = fx.get("rubric", {})
        checks = rubric.get("checks", [])
        if not checks:
            errors.append(f"{tag}: rubric.checks is empty")
        det = 0
        for check in checks:
            ctype = check.get("type")
            if ctype not in CHECKS:
                errors.append(f"{tag}: unknown check type {ctype!r}")
            else:
                det += 1
        if rubric.get("judge") == "llm" and det == 0:
            errors.append(f"{tag}: llm-judge eval must still carry >=1 "
                          "deterministic sanity check")
        if fx.get("stochastic") and fx.get("samples", 1) < 1:
            errors.append(f"{tag}: stochastic eval with samples < 1 "
                          "(never score one lucky generation)")
        # sample_output must satisfy the rubric (rubric self-consistency)
        sample = fx.get("sample_output")
        if sample is not None:
            results = score_output(sample, rubric)
            bad = [r for r in results if not r["ok"]]
            if bad and not rubric.get("sample_expected_fail"):
                errors.append(f"{tag}: sample_output fails its own rubric: "
                              f"{bad}")
    return errors


# --------------------------------------------------------------------------
# Live runner (LiteLLM gateway) — only with --live
# --------------------------------------------------------------------------

def _env_get(name: str) -> str:
    val = os.environ.get(name, "")
    if val:
        return val
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _litellm_chat(model: str, prompt: str, timeout_s: int) -> Tuple[str, dict]:
    key = _env_get("LITELLM_KEY_INTERNAL") or _env_get("LITELLM_MASTER_KEY")
    if not key:
        raise RuntimeError("no LiteLLM key in env (LITELLM_KEY_INTERNAL / "
                           "LITELLM_MASTER_KEY) — cannot run --live; fix: set "
                           "one of those env vars in the runner environment "
                           "(env var NAMES only — never commit values), or run "
                           "without --live for the validation-only baseline")
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "user": f"{CLIENT_TAG}/{os.getpid()}",
        "metadata": {"client": CLIENT_TAG, "arbiter": "p0-1"},
        "max_tokens": 4000,
    }).encode()
    req = urllib.request.Request(
        f"{LITELLM_URL}/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout_s) as r:
        doc = json.loads(r.read().decode())
    content = (doc.get("choices") or [{}])[0].get("message", {}).get("content", "")
    usage = doc.get("usage", {}) or {}
    return content or "", {"prompt_tokens": usage.get("prompt_tokens"),
                           "completion_tokens": usage.get("completion_tokens")}


def run_suite(fixtures: List[dict], *, live: bool, tag: str,
              model: str, samples: int, only: List[str] | None,
              include_llm_judge: bool, timeout_s: int,
              write: bool = True) -> dict:
    if only:
        fixtures = [f for f in fixtures if f["id"] in only]
        missing = set(only) - {f["id"] for f in fixtures}
        if missing:
            raise SystemExit(f"ERROR: --only ids not found: {sorted(missing)} — "
                             "fix: list the fixture ids with "
                             "`python3 evals/golden.py validate` and re-run "
                             "--only with existing ids")
    record: Dict[str, Any] = {
        "suite": "golden-suite",
        "suite_version": 1,
        "label": tag,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "live" if live else "dry-run",
        "model": model if live else None,
        "samples_requested": samples,
        "include_llm_judge": include_llm_judge,
        "evals": [],
    }
    for fx in fixtures:
        entry: Dict[str, Any] = {"id": fx["id"], "category": fx["category"],
                                 "failure_class": fx.get("failure_class", ""),
                                 "source": fx.get("source", {})}
        if fx.get("judge") == "llm" and not include_llm_judge:
            entry.update(status="excluded-llm-judge", passed=None)
            record["evals"].append(entry)
            continue
        if not live:
            # Dry run: validate the fixture only — proves the suite + protocol
            # wiring without model calls (the no-op comparison baseline).
            errs = validate_fixtures([fx])
            entry.update(status="validated" if not errs else "invalid",
                         errors=errs, passed=None if not errs else False)
            record["evals"].append(entry)
            continue
        if fx.get("stochastic") and samples < 1:
            entry.update(status="skipped-stochastic", passed=None)
            record["evals"].append(entry)
            continue
        n_samples = samples if fx.get("stochastic") else 1
        t0 = time.time()
        try:
            outputs = []
            for _ in range(max(1, n_samples)):
                content, usage = _litellm_chat(model, fx["prompt"], timeout_s)
                outputs.append({"content": content, "usage": usage})
            # Stochastic rule: EVERY sample must pass (never one lucky run).
            per_sample = [score_output(o["content"], fx["rubric"]) for o in outputs]
            passed = all(all(r["ok"] for r in res) for res in per_sample)
            entry.update(
                status="scored", passed=passed,
                duration_ms=int((time.time() - t0) * 1000),
                usage=[o["usage"] for o in outputs],
                checks=per_sample if n_samples > 1 else per_sample[0],
                output_preview=(outputs[0]["content"][:400] if outputs else ""),
            )
        except Exception as exc:  # noqa: BLE001 — an error is recorded, not fatal
            entry.update(status="error", passed=False, error=str(exc),
                         duration_ms=int((time.time() - t0) * 1000))
        record["evals"].append(entry)

    scored = [e for e in record["evals"] if e.get("passed") is not None]
    record["summary"] = {
        "total": len(record["evals"]),
        "scored": len(scored),
        "passed": sum(1 for e in scored if e["passed"]),
        "failed": sum(1 for e in scored if not e["passed"]),
        "excluded_llm_judge": sum(1 for e in record["evals"]
                                  if e.get("status") == "excluded-llm-judge"),
        "skipped_stochastic": sum(1 for e in record["evals"]
                                  if e.get("status") == "skipped-stochastic"),
        "errors": sum(1 for e in record["evals"] if e.get("status") == "error"),
        "pass_rate": (round(sum(1 for e in scored if e["passed"]) / len(scored), 4)
                      if scored else None),
    }
    if write:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_tag = re.sub(r"[^A-Za-z0-9._-]", "-", tag)
        text = json.dumps(record, indent=2)
        path = RESULTS_DIR / f"{stamp}-{safe_tag}.json"
        path.write_text(text, encoding="utf-8")
        (RESULTS_DIR / "latest.json").write_text(text, encoding="utf-8")
        record["_path"] = str(path)
    return record


# --------------------------------------------------------------------------
# First-pass-success KPI snapshot (best-effort; the P2-1 KPI already live)
# --------------------------------------------------------------------------

def first_pass_kpi_snapshot() -> Dict[str, Any]:
    """Reuse skills/runner/execution_metrics.py (kanban DB) if importable.

    Best-effort: any failure degrades to {'available': False} — the comparison
    never fails because the KPI feed is down.
    """
    sys.path.insert(0, str(REPO_ROOT / "skills" / "runner"))
    try:
        import execution_metrics  # type: ignore
        exposition_text = execution_metrics.exposition()
        counters = {}
        for line in exposition_text.splitlines():
            m = re.match(r'task_first_pass_success_total\{outcome="(\w+)"\} (\d+)', line)
            if m:
                counters[m.group(1)] = int(m.group(2))
        if not counters:
            return {"available": False, "reason": "no counters (DB unreachable?)"}
        accepted = counters.get("accepted", 0)
        total = sum(counters.values())
        return {"available": True, "counters": counters,
                "first_pass_rate": round(accepted / total, 4) if total else None}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": str(exc)}
    finally:
        sys.path.remove(str(REPO_ROOT / "skills" / "runner"))


# --------------------------------------------------------------------------
# Comparison protocol (before/after)
# --------------------------------------------------------------------------

def compare_runs(before: dict, after: dict) -> dict:
    """Per the protocol (docs/harness/EVAL_PROTOCOL.md): model fixed, one
    change at a time; flips are the signal, pass-rate delta is the summary."""
    b = {e["id"]: e for e in before.get("evals", [])}
    a = {e["id"]: e for e in after.get("evals", [])}
    flips, regressions, improvements = [], [], []
    for fid in sorted(set(b) | set(a)):
        bs, as_ = b.get(fid, {}).get("passed"), a.get(fid, {}).get("passed")
        if bs is None or as_ is None:
            continue
        if bs and not as_:
            regressions.append(fid)
            flips.append({"id": fid, "from": "pass", "to": "fail"})
        elif not bs and as_:
            improvements.append(fid)
            flips.append({"id": fid, "from": "fail", "to": "pass"})
    bp, ap = before.get("summary", {}).get("pass_rate"), after.get("summary", {}).get("pass_rate")
    delta = round(ap - bp, 4) if (bp is not None and ap is not None) else None
    verdict = "no-change"
    if regressions:
        verdict = "REGRESSION — do not apply (revert; Principle 4)"
    elif improvements and (delta is None or delta >= 0):
        verdict = "improvement — candidate for accept with human review"
    elif delta is not None and delta < 0 and not regressions:
        verdict = "mixed — pass-rate down without flips; investigate before accept"
    return {
        "before": {"label": before.get("label"), "timestamp": before.get("timestamp"),
                   "mode": before.get("mode"), "model": before.get("model"),
                   "pass_rate": bp, "summary": before.get("summary")},
        "after": {"label": after.get("label"), "timestamp": after.get("timestamp"),
                  "mode": after.get("mode"), "model": after.get("model"),
                  "pass_rate": ap, "summary": after.get("summary")},
        "pass_rate_delta": delta,
        "regressions": regressions,
        "improvements": improvements,
        "flips": flips,
        "first_pass_kpi_before": before.get("first_pass_kpi"),
        "first_pass_kpi_after": after.get("first_pass_kpi"),
        "verdict": verdict,
    }


# --------------------------------------------------------------------------
# Self-test (host-runnable: python3 evals/golden.py self-test)
# --------------------------------------------------------------------------

PASS = 0
FAIL = 0
FAILURES: List[str] = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  [FAIL] {name} — {detail}")


def self_test() -> int:
    print("golden-suite self-test (no model calls)")
    fixtures = load_fixtures()
    check("fixtures discovered (>=20, target 20-50)", len(fixtures) >= 20,
          f"found {len(fixtures)}")
    check("fixtures within target range (<=50)", len(fixtures) <= 50,
          f"found {len(fixtures)}")
    errs = validate_fixtures(fixtures)
    check("all fixtures validate", not errs, "; ".join(errs[:5]))

    # Scorer unit checks (two-sided: must-pass AND must-fail cases).
    ok, _ = _check_contains_all("Hello World", {"needles": ["hello", "world"]})
    check("contains_all passes", ok)
    ok, _ = _check_contains_all("Hello", {"needles": ["hello", "world"]})
    check("contains_all fails (two-sided)", not ok)
    ok, _ = _check_not_contains("clean output", {"needles": ["secret", "TODO"]})
    check("not_contains passes", ok)
    ok, _ = _check_not_contains("has TODO left", {"needles": ["TODO"]})
    check("not_contains fails (two-sided)", not ok)
    ok, _ = _check_regex_any("rate: 42%", {"patterns": [r"\d+%"]})
    check("regex_any passes", ok)
    ok, _ = _check_regex_any("no digits here", {"patterns": [r"\d+"]})
    check("regex_any fails (two-sided)", not ok)
    ok, _ = _check_word_count_range("one two three", {"min": 2, "max": 5})
    check("word_count_range passes", ok)
    ok, _ = _check_word_count_range("one", {"min": 2, "max": 5})
    check("word_count_range fails (two-sided)", not ok)
    ok, _ = _check_json_valid('{"a": 1}', {})
    check("json_valid passes", ok)
    ok, _ = _check_json_valid("```json\n{\"a\": 1}\n```", {})
    check("json_valid passes (fenced)", ok)
    ok, _ = _check_json_valid("not json {", {})
    check("json_valid fails (two-sided)", not ok)
    ok, _ = _check_json_has_keys('{"a": {"b": 2}}', {"keys": ["b"]})
    check("json_has_keys passes (nested)", ok)
    ok, _ = _check_json_has_keys('{"a": 1}', {"keys": ["b"]})
    check("json_has_keys fails (two-sided)", not ok)
    ok, _ = _check_max_occurrences("aaa", {"needle": "a", "max": 3})
    check("max_occurrences passes", ok)
    ok, _ = _check_max_occurrences("aaaa", {"needle": "a", "max": 3})
    check("max_occurrences fails (two-sided)", not ok)

    # Rubric self-consistency: every fixture's sample_output passes its own
    # rubric (or is explicitly flagged sample_expected_fail).
    bad_samples = []
    for fx in fixtures:
        if fx.get("sample_output") is not None:
            res = score_output(fx["sample_output"], fx["rubric"])
            if any(not r["ok"] for r in res) and not fx["rubric"].get("sample_expected_fail"):
                bad_samples.append(fx["id"])
    check("every sample_output satisfies its rubric", not bad_samples, str(bad_samples))

    # No-op dry-run comparison: the SAME validated suite compared against
    # itself must report a zero delta and a no-change verdict (this is the
    # protocol's dry-run proof — a no-op change moves nothing).
    rec = run_suite(fixtures, live=False, tag="self-test-a", model=None,
                    samples=0, only=None, include_llm_judge=False,
                    timeout_s=60, write=False)
    rec_b = dict(rec)
    cmp_result = compare_runs(rec, rec_b)
    check("no-op dry-run comparison: zero delta", cmp_result["pass_rate_delta"] in (None, 0.0),
          str(cmp_result["pass_rate_delta"]))
    check("no-op dry-run comparison: no flips", not cmp_result["flips"])
    check("no-op dry-run comparison: verdict no-change",
          cmp_result["verdict"] == "no-change", cmp_result["verdict"])

    # KPI snapshot degrades gracefully (never raises).
    kpi = first_pass_kpi_snapshot()
    check("first-pass KPI snapshot degrades gracefully",
          isinstance(kpi, dict) and ("available" in kpi))

    print(f"RESULT: {'ALL PASS' if FAIL == 0 else 'FAIL'} ({PASS} checks, {FAIL} failures)")
    if FAILURES:
        print("failed:", FAILURES)
    return 0 if FAIL == 0 else 1


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Golden suite + eval harness (P0-1)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate", help="validate every fixture")
    sub.add_parser("self-test", help="validate + scorer units + no-op comparison")

    rp = sub.add_parser("run", help="run the suite (dry-run by default)")
    rp.add_argument("--tag", default="baseline")
    rp.add_argument("--live", action="store_true",
                    help="actually call the LiteLLM gateway (needs a key in env)")
    rp.add_argument("--model", default=DEFAULT_EVAL_MODEL,
                    help=f"eval model (default {DEFAULT_EVAL_MODEL}) — fixed per "
                         "comparison; one change at a time")
    rp.add_argument("--samples", type=int, default=1,
                    help="samples per stochastic eval (stochastic evals skip "
                         "when < 1)")
    rp.add_argument("--only", default=None, help="comma-separated fixture ids")
    rp.add_argument("--include-llm-judge", action="store_true",
                    help="include llm-judge evals in scoring (default: excluded "
                         "from the arbiter verdict)")
    rp.add_argument("--timeout", type=int, default=300, help="per-call timeout s")
    rp.add_argument("--no-write", action="store_true")

    cp = sub.add_parser("compare", help="compare two run records")
    cp.add_argument("before")
    cp.add_argument("after")
    cp.add_argument("--out", default=None, help="write the comparison JSON here")

    args = ap.parse_args()
    fixtures = load_fixtures()

    if args.cmd == "validate":
        errs = validate_fixtures(fixtures)
        for e in errs:
            print(f"ERROR: {e}")
        print(f"RESULT: {'PASS' if not errs else 'FAIL'} "
              f"({len(fixtures)} fixtures, {len(errs)} errors)")
        return 0 if not errs else 1

    if args.cmd == "self-test":
        return self_test()

    if args.cmd == "run":
        only = [s.strip() for s in args.only.split(",")] if args.only else None
        rec = run_suite(fixtures, live=args.live, tag=args.tag, model=args.model,
                        samples=args.samples, only=only,
                        include_llm_judge=args.include_llm_judge,
                        timeout_s=args.timeout, write=not args.no_write)
        if args.live:
            rec["first_pass_kpi"] = first_pass_kpi_snapshot()
        s = rec["summary"]
        print(f"RUN: mode={rec['mode']} label={rec['tag'] if 'tag' in rec else rec['label']} "
              f"total={s['total']} scored={s['scored']} passed={s['passed']} "
              f"failed={s['failed']} excluded-judge={s['excluded_llm_judge']} "
              f"skipped-stochastic={s['skipped_stochastic']} errors={s['errors']} "
              f"pass_rate={s['pass_rate']}")
        if "_path" in rec:
            print(f"ARTIFACT: {rec['_path']}")
        if not args.live:
            return 1 if any(e.get("status") == "invalid" for e in rec["evals"]) else 0
        return 0 if s["failed"] == 0 and s["errors"] == 0 else 1

    if args.cmd == "compare":
        with open(args.before, encoding="utf-8") as fh:
            before = json.load(fh)
        with open(args.after, encoding="utf-8") as fh:
            after = json.load(fh)
        result = compare_runs(before, after)
        text = json.dumps(result, indent=2)
        print(text)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"WROTE: {args.out}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())