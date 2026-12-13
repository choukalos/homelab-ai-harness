#!/usr/bin/env python3
"""Per-skill quality gates + bounded revision loops (harness_todo P2-2).

Extends the creative-regression pattern (fixed set + deterministic checks,
diffed per run — agents-skills/creative-regression/SKILL.md) beyond the
creative skills: task-specific rubrics per major skill family (song, comic,
infographic, presentation, research brief, video), scored by DETERMINISTIC
checks first and the LLM-judge second.

Design boundaries (HARNESS_PRINCIPLES.md):

* **No LLM in a check — ever** (creative-regression rule, P0-1 posture):
  every rubric check here is deterministic (the evals/golden.py check
  vocabulary, self-contained because evals/ is not on the runner path).
  The LLM-judge is the SECOND pass and is ADVISORY ONLY: ``judge_result``
  is recorded with the gate result and never flips a deterministic
  verdict (P0-1: LLM-judge evals are excluded from the arbiter verdict by
  default).
* **Evaluator/approval gates live OUTSIDE the self-improvement loop**
  (Principle 5): this module is a pure gate — no writes, no network, no
  process spawning, no proposal transitions (AST-guarded: it is listed in
  skills/runner/memory/tests/test_propose_only_guard.py PIPELINE_MODULES).
  The rubrics are code-reviewed module data; the dreaming loops cannot
  edit them at runtime (P0-2 direct-edit ban extends to gate rubrics).
  The bounded revision loop NEVER self-approves: at the cap it escalates
  propose-only (weak spots flagged); applying anything is a human
  decision via the proposals/ lifecycle.
* **Critical failures block delivery regardless of score** (doc P2-2):
  failure classes ``facts`` / ``privacy`` / ``functional`` are marked
  ``critical`` on a check; ANY critical failure makes the verdict
  ``blocked`` and overrides pass/fail. Two universal critical checks run
  for EVERY family: empty output (functional breakage — nothing to
  deliver) and a secret-like-content scan (privacy, via
  memory.policy.is_secret_like — fail-closed: if the policy module is
  unavailable the gate blocks rather than wave through).
* **Counter-evidence recorded before doubling down** (Principle 6): the
  one published ablation (NLAH arXiv 2603.25723) found a reviewer agent
  LOWERED success 8%, and >4 handoffs "almost always failed" (Microsoft).
  Our QA chain earns its keep only if the golden suite says so — A/B it
  with ``python3 evals/golden.py compare`` before any gate tightens or
  any skill adopts the loop. Handoff depth is hard-capped at
  MAX_HANDOFF_DEPTH = 4 (enforced + two-sided tested). Per-skill adoption
  of the bounded loop is propose-only until that A/B exists
  (proposals/2026-12-13-tier2-p2-2-skill-gate-adoption.md).

Calibration (doc P2-2: "calibrated against Chuck's real accept/reject
history (from P2-1)"): ``calibration()`` reads the P2-1 outcome feed
(execution_metrics — accepted/corrected/rejected/unknown over the kanban
tasks) best-effort and cross-tabs it against scored gate runs when any
exist. No scored gate history exists yet, so the report is an explicit
zero-with-note (same posture as context_diet.py until telemetry fills).
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "FAMILIES", "CRITICAL_CLASSES", "MAX_REVISION_CYCLES",
    "DEFAULT_REVISION_CYCLES", "MAX_HANDOFF_DEPTH", "RUBRICS",
    "evaluate", "rubrics_listing", "run_bounded_revision", "calibration",
]

# ── Constants (doc P2-2) ────────────────────────────────────────────────

#: Bounded auto-revision: max 1–2 cycles inside a skill before handing
#: back with known-weak spots flagged. HARD cap — no agent-critic chain
#: of unbounded depth, ever.
MAX_REVISION_CYCLES = 2
DEFAULT_REVISION_CYCLES = 1

#: Microsoft (via the P2-2 counter-evidence note): >4 handoffs "almost
#: always failed" — the depth is capped, not suggested.
MAX_HANDOFF_DEPTH = 4

#: Critical failure classes that block delivery regardless of score.
CRITICAL_CLASSES = ("facts", "privacy", "functional")

FAMILIES = ("song", "comic", "infographic", "presentation",
            "research_brief", "video")

_PLACEHOLDER_NEEDLES = ["TODO", "FIXME", "lorem ipsum", "[insert",
                        "<placeholder"]

# ── Deterministic check functions ───────────────────────────────────────
# Mirrors the evals/golden.py check vocabulary (self-contained: evals/ is
# not on the runner's import path). Each takes (output: str, spec: dict)
# and returns (ok: bool, detail: str). No LLM in a check — ever.


def _extract_json_text(output: str) -> str:
    """Accept a fenced ```json block or a bare document."""
    text = output.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1).strip()
    return text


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
    return hit, "matched" if hit else f"no pattern matched ({len(patterns)} tried)"


def _check_word_count_range(output: str, spec: dict) -> Tuple[bool, str]:
    lo, hi = spec.get("min", 0), spec.get("max", 10**9)
    n = len(output.split())
    return (lo <= n <= hi), f"words={n} range=[{lo},{hi}]"


def _check_line_count_range(output: str, spec: dict) -> Tuple[bool, str]:
    lo, hi = spec.get("min", 0), spec.get("max", 10**9)
    n = len([l for l in output.splitlines() if l.strip()])
    return (lo <= n <= hi), f"lines={n} range=[{lo},{hi}]"


def _check_json_valid(output: str, spec: dict) -> Tuple[bool, str]:
    try:
        json.loads(_extract_json_text(output))
        return True, "valid JSON"
    except Exception as exc:  # noqa: BLE001
        return False, f"invalid JSON: {exc}"


def _has_key(doc: Any, key: str) -> bool:
    if isinstance(doc, dict):
        return key in doc or any(_has_key(v, key) for v in doc.values())
    if isinstance(doc, list):
        return any(_has_key(item, key) for item in doc)
    return False


def _check_json_has_keys(output: str, spec: dict) -> Tuple[bool, str]:
    try:
        doc = json.loads(_extract_json_text(output))
    except Exception as exc:  # noqa: BLE001
        return False, f"not JSON: {exc}"
    missing = [k for k in spec.get("keys", []) if not _has_key(doc, k)]
    return (not missing), f"missing keys={missing}" if missing else "keys present"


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

# ── Rubrics (code-reviewed module data — the loop cannot edit them) ─────
# Structural, machine-checkable checks only (the creative-regression
# posture): quality judgement lives in the ADVISORY judge criteria, never
# in a deterministic check. ``critical`` marks the P2-2 blocking classes
# (facts / privacy / functional); any critical failure blocks delivery
# regardless of score.

RUBRICS: Dict[str, Dict[str, Any]] = {
    "song": {
        "version": 1,
        "description": "Song lyric/structure output (song-create family).",
        "checks": [
            {"type": "word_count_range", "min": 60, "max": 6000},
            {"type": "line_count_range", "min": 8, "max": 600},
            {"type": "regex_any",
             "patterns": [r"(verse|chorus|bridge|intro|outro|hook|pre-chorus)"]},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional",
             "note": "placeholder text in a deliverable is functional breakage"},
        ],
        "judge_criteria": [
            "melodic hook clarity", "lyrical cohesion and imagery",
            "structure recall", "genre/brief fit",
        ],
    },
    "comic": {
        "version": 1,
        "description": "Comic storyboard JSON (comic-book / story-studio).",
        "checks": [
            {"type": "json_valid", "critical": "functional",
             "note": "unparseable storyboard = functional breakage"},
            {"type": "json_has_keys", "keys": ["panels"],
             "critical": "functional"},
            {"type": "word_count_range", "min": 40, "max": 12000},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional"},
        ],
        "judge_criteria": [
            "panel-to-panel narrative flow", "character consistency",
            "dialogue subtext", "visual storytelling",
        ],
    },
    "infographic": {
        "version": 1,
        "description": "Infographic spec/brief text (claims must carry sources).",
        "checks": [
            {"type": "word_count_range", "min": 80, "max": 8000},
            {"type": "regex_any",
             "patterns": [r"(source|citation|reference|data from|per )"],
             "critical": "facts",
             "note": "unsourced claims in an infographic block delivery"},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional"},
        ],
        "judge_criteria": [
            "visual hierarchy", "data accuracy and labeling",
            "readability at a glance", "aesthetic fit",
        ],
    },
    "presentation": {
        "version": 1,
        "description": "Slide-deck JSON (presentation family).",
        "checks": [
            {"type": "json_valid", "critical": "functional"},
            {"type": "json_has_keys", "keys": ["slides"],
             "critical": "functional"},
            {"type": "word_count_range", "min": 60, "max": 20000},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional"},
        ],
        "judge_criteria": [
            "narrative arc", "one idea per slide",
            "audience fit", "timing feasibility",
        ],
    },
    "research_brief": {
        "version": 1,
        "description": "Research brief (claims must map to cited evidence).",
        "checks": [
            {"type": "regex_any",
             "patterns": [r"(sources|references|citations|works cited|bibliography)"],
             "critical": "facts",
             "note": "a research brief without a sources section blocks delivery"},
            {"type": "word_count_range", "min": 200, "max": 30000},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional"},
        ],
        "judge_criteria": [
            "claim-to-evidence mapping", "source quality",
            "synthesis over summary", "actionability",
        ],
    },
    "video": {
        "version": 1,
        "description": "Video shot-list JSON (media-film family).",
        "checks": [
            {"type": "json_valid", "critical": "functional"},
            {"type": "json_has_keys", "keys": ["shots"],
             "critical": "functional"},
            {"type": "word_count_range", "min": 40, "max": 15000},
            {"type": "not_contains", "needles": _PLACEHOLDER_NEEDLES,
             "critical": "functional"},
        ],
        "judge_criteria": [
            "shot continuity", "pacing",
            "visual coherence", "brief adherence",
        ],
    },
}

# ── Universal critical checks (every family, always) ────────────────────


def _privacy_scan(output: str) -> Tuple[bool, str]:
    """Secret-like-content scan (privacy critical). FAIL-CLOSED: if the
    policy module is unavailable the gate blocks rather than wave through
    (EXTRACTION_PRIVACY posture: fail-closed everywhere)."""
    try:
        from memory import policy
    except Exception:  # noqa: BLE001
        return False, "privacy gate failed closed: memory.policy unavailable"
    if policy.is_secret_like(output):
        return False, "secret-like content detected in output"
    return True, "no secret-like content"


def _universal_checks(output: str) -> List[dict]:
    """The two built-in critical checks that run for EVERY family."""
    results: List[dict] = []
    if not output.strip():
        results.append({
            "type": "non_empty_output", "ok": False,
            "critical": "functional",
            "detail": "empty output — nothing to deliver (functional breakage)",
        })
    else:
        results.append({
            "type": "non_empty_output", "ok": True, "critical": "functional",
            "detail": "non-empty",
        })
    ok, detail = _privacy_scan(output)
    results.append({"type": "privacy_scan", "ok": ok,
                    "critical": "privacy", "detail": detail})
    return results


# ── The gate ────────────────────────────────────────────────────────────


def evaluate(family: str, output: str,
             judge_result: Optional[str] = None) -> Dict[str, Any]:
    """Score one output against its family rubric. Deterministic only.

    Verdict rules (P2-2):
      * ANY critical failure (facts/privacy/functional) -> ``blocked``
        regardless of score (blocks delivery);
      * otherwise all checks pass -> ``pass``; any failure -> ``fail``.

    ``score`` (passed/total checks) is diagnostic only. ``judge_result``
    (the second, LLM-judge pass) is recorded ADVISORY and never flips the
    verdict. Raises ValueError on an unknown family (the endpoint maps it
    to 400).
    """
    rubric = RUBRICS.get(family)
    if rubric is None:
        raise ValueError(
            f"unknown family {family!r}; known: {sorted(RUBRICS)}")
    output = output if isinstance(output, str) else ""

    checks: List[dict] = []
    checks.extend(_universal_checks(output))
    if output.strip():
        # Deep-copy the rubric specs per call: the evaluator is frozen
        # module data — nothing a caller (or a reviser) hands in can
        # mutate it (Principle 5: the loop cannot touch the verifier).
        for spec in copy.deepcopy(rubric["checks"]):
            ctype = spec.get("type")
            critical = spec.get("critical")
            note = spec.get("note", "")
            fn = CHECKS.get(ctype)
            if fn is None:
                checks.append({"type": ctype, "ok": False,
                               "critical": critical,
                               "detail": f"unknown check type {ctype!r}"})
                continue
            try:
                ok, detail = fn(output, spec)
            except Exception as exc:  # noqa: BLE001 — a broken check is a failed check
                ok, detail = False, f"check raised: {exc}"
            checks.append({"type": ctype, "ok": bool(ok),
                           "critical": critical,
                           "detail": detail + (f" ({note})" if note and not ok else "")})

    total = len(checks)
    passed = sum(1 for c in checks if c["ok"])
    critical_failures = [
        {"type": c["type"], "critical": c["critical"], "detail": c["detail"]}
        for c in checks if not c["ok"] and c.get("critical")
    ]
    weak_spots = [
        {"type": c["type"], "detail": c["detail"]}
        for c in checks if not c["ok"] and not c.get("critical")
    ]
    if critical_failures:
        verdict = "blocked"
    elif passed == total:
        verdict = "pass"
    else:
        verdict = "fail"

    return {
        "family": family,
        "rubric_version": rubric["version"],
        "verdict": verdict,
        "score": round(passed / total, 4) if total else 0.0,
        "checks": checks,
        "critical_failures": critical_failures,
        "weak_spots": weak_spots,
        "judge": {
            "criteria": list(rubric["judge_criteria"]),
            "result": judge_result,
            "advisory": True,
            "affects_verdict": False,
        },
    }


def rubrics_listing() -> List[dict]:
    """Inspectability surface: the rubric registry at a glance."""
    out = []
    for family in FAMILIES:
        rubric = RUBRICS[family]
        classes = sorted({c.get("critical") for c in rubric["checks"]
                          if c.get("critical")})
        out.append({
            "family": family,
            "version": rubric["version"],
            "description": rubric["description"],
            "check_count": len(rubric["checks"]) + 2,  # + universal checks
            "critical_classes": classes,
            "judge_criteria": list(rubric["judge_criteria"]),
        })
    return out


# ── Bounded revision loop (hard cap; escalate propose-only) ─────────────


def run_bounded_revision(
    family: str,
    output: str,
    reviser: Callable[[str, Dict[str, Any], int], str],
    max_cycles: Optional[int] = None,
    handoff_depth: int = 0,
) -> Dict[str, Any]:
    """Bounded auto-revision: max 1–2 cycles, then hand back escalated.

    ``reviser(output, gate_result, cycle) -> new_output`` is CALLER
    supplied (the skill side wires the actual revision model; this module
    never calls an LLM itself). The evaluator is fixed and outside the
    loop: the reviser receives deep copies and can never mutate the
    rubric, the scorer, or a verdict.

    Outcomes:
      * ``passed`` — the gate passed (cycles_used counts reviser calls);
      * ``escalated`` — the cap (or a reviser failure, or the handoff
        depth cap) was hit: the result carries the LAST gate result with
        known-weak spots flagged and a propose-only escalation record.
        This module NEVER files or applies anything (Principle 5); the
        escalation record is the contract for the human/proposals path.
    """
    if handoff_depth > MAX_HANDOFF_DEPTH:
        return {
            "status": "escalated",
            "verdict": None,
            "cycles_used": 0,
            "result": None,
            "handoff_depth": handoff_depth,
            "escalation": {
                "action": "propose-only",
                "reason": (f"handoff depth {handoff_depth} exceeds cap "
                           f"{MAX_HANDOFF_DEPTH} — >4 handoffs almost "
                           f"always failed (Microsoft; P2-2 note)"),
                "weak_spots": [],
                "critical_failures": [],
            },
        }

    if max_cycles is None:
        cycles = DEFAULT_REVISION_CYCLES
    else:
        try:
            cycles = max(0, min(int(max_cycles), MAX_REVISION_CYCLES))
        except (TypeError, ValueError):
            cycles = DEFAULT_REVISION_CYCLES

    result = evaluate(family, output)
    current = output
    used = 0
    while result["verdict"] != "pass" and used < cycles:
        used += 1
        try:
            revised = reviser(copy.deepcopy(current),
                              copy.deepcopy(result), used)
        except Exception as exc:  # noqa: BLE001 — a reviser failure is
            # data, never a crash: escalate with the last gate result.
            return _escalate(family, result, used, handoff_depth,
                             reason=f"reviser failed: {exc}")
        if not isinstance(revised, str):
            return _escalate(family, result, used, handoff_depth,
                             reason="reviser returned a non-string output")
        current = revised
        result = evaluate(family, current)

    if result["verdict"] == "pass":
        return {
            "status": "passed",
            "verdict": "pass",
            "cycles_used": used,
            "result": result,
            "handoff_depth": handoff_depth,
            "escalation": None,
        }
    return _escalate(family, result, used, handoff_depth,
                     reason=(f"revision cap ({cycles}) reached without a "
                             f"pass; verdict={result['verdict']}"))


def _escalate(family: str, result: Dict[str, Any], cycles_used: int,
              handoff_depth: int, reason: str) -> Dict[str, Any]:
    """Build the escalated outcome: weak spots flagged, propose-only."""
    return {
        "status": "escalated",
        "verdict": result.get("verdict"),
        "cycles_used": cycles_used,
        "result": result,
        "handoff_depth": handoff_depth,
        "escalation": {
            "action": "propose-only",
            "reason": reason,
            "weak_spots": list(result.get("weak_spots", [])),
            "critical_failures": list(result.get("critical_failures", [])),
            "note": ("delivery BLOCKED — do not ship; human decision via "
                     "the proposals/ lifecycle (this module never files "
                     "or applies anything)"),
        },
    }


# ── Calibration against Chuck's real accept/reject history (P2-1) ───────


def _load_p2_1_outcomes() -> Tuple[Dict[str, int], Optional[str]]:
    """Best-effort read of the P2-1 outcome feed (execution_metrics over
    the kanban DB). Returns (counts, note); never raises."""
    try:
        import execution_metrics  # lazy: keeps this module import-light
        metrics = execution_metrics._compute_metrics() or {}
        counts = metrics.get("outcome_counts") or {}
        clean = {str(k): int(v) for k, v in counts.items()}
        if not clean:
            return {}, "P2-1 outcome feed unreachable or empty (zero-with-note)"
        return clean, None
    except Exception as exc:  # noqa: BLE001
        return {}, f"P2-1 outcome feed unavailable: {exc}"


def _cross_tab(rows: List[dict]) -> Dict[str, Any]:
    """Pure cross-tab: gate verdicts vs REAL outcomes (P2-1 classes).

    Agreement pairs (honest ones only): pass+accepted, fail+corrected,
    fail+rejected, blocked+rejected. Anything else with a known verdict
    AND a known outcome is a mismatch. Unknown verdicts/outcomes are
    counted separately and never judged.
    """
    agree_pairs = {("pass", "accepted"), ("fail", "corrected"),
                   ("fail", "rejected"), ("blocked", "rejected")}
    agree = mismatch = 0
    skipped = 0
    matrix: Dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            skipped += 1
            continue
        verdict = str(row.get("verdict") or "")
        outcome = str(row.get("outcome") or "")
        if verdict not in ("pass", "fail", "blocked") or \
                outcome not in ("accepted", "corrected", "rejected", "unknown"):
            skipped += 1
            continue
        matrix[f"{verdict}/{outcome}"] = matrix.get(f"{verdict}/{outcome}", 0) + 1
        if (verdict, outcome) in agree_pairs:
            agree += 1
        elif outcome != "unknown":
            mismatch += 1
    judged = agree + mismatch
    return {
        "gate_runs": sum(matrix.values()),
        "agreement": agree,
        "mismatch": mismatch,
        "agreement_rate": round(agree / judged, 4) if judged else None,
        "skipped_rows": skipped,
        "matrix": matrix,
    }


def calibration(history: Optional[List[dict]] = None) -> Dict[str, Any]:
    """Calibration report (P2-2 bullet 1, calibration clause).

    Reads Chuck's real accept/reject history (P2-1 outcome feed)
    best-effort and, when scored gate-run history rows are supplied
    (``history``: rows of {"verdict", "outcome"}), cross-tabs gate
    verdicts against the real outcomes. No scored history yet -> explicit
    zero-with-note (Principle 6; same posture as context_diet.py until
    the adoption A/B produces runs). Never raises.
    """
    outcomes, note = _load_p2_1_outcomes()
    rows = list(history or [])
    tab = _cross_tab(rows)
    report = {
        "p2_1_outcomes": outcomes,
        "p2_1_note": note,
        "gate_history_rows": len(rows),
        "cross_tab": tab,
    }
    if not rows:
        report["note"] = ("zero-with-note: no scored gate history yet — "
                          "cross-tab lands with the adoption A/B "
                          "(proposals/2026-12-13-tier2-p2-2-skill-gate-"
                          "adoption.md); P2-1 outcome feed shown above is "
                          "the calibration target")
    return report