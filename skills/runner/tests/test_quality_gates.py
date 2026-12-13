#!/usr/bin/env python3
"""Host tests for the P2-2 quality gates (skills/runner/quality_gates.py).

Standalone (no pytest, no services): python3 skills/runner/tests/test_quality_gates.py

Covers BOTH sides of every gate contract (P2-2):
  * rubric registry integrity (6 families, deterministic checks only,
    critical classes drawn from facts/privacy/functional);
  * evaluate() PASS paths for every family;
  * evaluate() FAIL paths (weak spots flagged, no critical failure);
  * CRITICAL blocking regardless of score (privacy secret scan,
    functional JSON breakage / empty output, facts missing sources);
  * the bounded revision loop: pass at cycle 1, first-pass (reviser
    never called), escalation at the cap (default 1 AND hard cap 2 —
    max_cycles=99 clamps), reviser exception / non-string graceful
    escalation, handoff depth cap 4 (depth 5 refused, depth 4 allowed),
    evaluator immutability (reviser receives copies; RUBRICS frozen),
    and no self-approval surface in the module source;
  * calibration: zero-with-note without history, pure cross-tab with
    synthetic rows, and the real P2-1 feed degrade path never raises.
"""
from __future__ import annotations

import copy
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, RUNNER_ROOT)

import quality_gates as qg  # noqa: E402

# Passing outputs per family (built to satisfy the deterministic checks).
_SONG_LINES = [
    "[Verse 1]",
    "walking down the empty avenue tonight",
    "the streetlights hum a song i nearly like",
    "every shadow keeps a memory in place",
    "every echo wears a familiar face",
    "[Chorus]",
    "hold the line the morning holds for me",
    "hold the light the way it carries us",
    "if the night takes everything i know",
    "i will keep the rhythm where it grows",
    "[Verse 2]",
    "the city answers back in static and in stone",
    "every window shows a story not my own",
]
SONG_PASS = "\n".join(_SONG_LINES)

COMIC_PASS = (
    '{"title": "The Long Commute", "panels": ['
    '{"script": "A tired commuter boards a rain-streaked night train, '
    'clutching a paper map that is somehow still printed in 2019.", '
    '"art": "wide shot, blue platform light, reflections on wet glass"}, '
    '{"script": "The seat across the aisle is empty but a half-read '
    'newspaper rests on it as if someone just left.", '
    '"art": "medium shot, warm interior contrast against the blue"}]}'
)

PRESENTATION_PASS = (
    '{"slides": ['
    '{"title": "Why the harness needs gates", "bullets": ["quality gates '
    'score outputs before delivery", "bounded revision loops cap at two '
    'cycles", "critical failures block regardless of score", "the judge '
    'pass stays advisory and never flips a verdict"]}, '
    '{"title": "What we measured", "bullets": ["deterministic checks run '
    'first", "the LLM judge is advisory only", "calibration uses the real '
    'accept and reject history from the P2-1 feed", "negative results are '
    'recorded with reasons, never silently dropped"]}]}'
)

VIDEO_PASS = (
    '{"shots": ['
    '{"scene": "harbor at dawn", "action": "a slow crane shot reveals the '
    'fishing boats leaving one by one while the mist lifts off the water", '
    '"duration_s": 8}, '
    '{"scene": "market street", "action": "handheld follow shot through '
    'the crowd as the fish seller calls out prices, natural sound only", '
    '"duration_s": 6}]}'
)

_INFRA_WORD = ("The chart compares delivery quality across skill families "
               "using deterministic checks and source citations. ")
INFOGRAPHIC_PASS = (_INFRA_WORD * 6) + "\nSources: internal eval records."

_BRIEF_WORD = ("This section examines the evidence base and weighs each "
               "finding against the primary record. ")
RESEARCH_PASS = (_BRIEF_WORD * 20) + (
    "\nReferences\n1. Primary source one.\n2. Primary source two.")

# The fake secret fixture already used across the repo's own tests
# (memory/tests test_unit.py) — pattern-match material, not a real value.
FAKE_SECRET = "sk-abcDEF1234567890XYZ"


class TestRubricRegistry(unittest.TestCase):
    def test_six_families(self):
        self.assertEqual(sorted(qg.RUBRICS), sorted(qg.FAMILIES))
        self.assertEqual(len(qg.FAMILIES), 6)

    def test_rubric_shape(self):
        for family, rubric in qg.RUBRICS.items():
            self.assertIsInstance(rubric["version"], int, family)
            self.assertTrue(rubric["description"], family)
            self.assertTrue(rubric["checks"], family)
            self.assertTrue(rubric["judge_criteria"], family)

    def test_check_types_known_and_criticals_valid(self):
        for family, rubric in qg.RUBRICS.items():
            for spec in rubric["checks"]:
                self.assertIn(spec["type"], qg.CHECKS,
                              f"{family}: unknown check {spec['type']}")
                crit = spec.get("critical")
                self.assertTrue(crit is None or crit in qg.CRITICAL_CLASSES,
                                f"{family}: bad critical class {crit}")

    def test_every_family_has_a_critical_check(self):
        # P2-2: facts/privacy/functional must be able to block delivery;
        # every family carries at least one critical rubric check (plus
        # the two universal ones).
        for family, rubric in qg.RUBRICS.items():
            self.assertTrue(any(s.get("critical") for s in rubric["checks"]),
                            family)

    def test_listing(self):
        listing = qg.rubrics_listing()
        self.assertEqual(len(listing), 6)
        for entry in listing:
            self.assertEqual(entry["check_count"],
                             len(qg.RUBRICS[entry["family"]]["checks"]) + 2)


class TestEvaluatePassPaths(unittest.TestCase):
    def test_song_pass(self):
        r = qg.evaluate("song", SONG_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))
        self.assertEqual(r["score"], 1.0)
        self.assertEqual(r["critical_failures"], [])

    def test_comic_pass(self):
        r = qg.evaluate("comic", COMIC_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))

    def test_presentation_pass(self):
        r = qg.evaluate("presentation", PRESENTATION_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))

    def test_video_pass(self):
        r = qg.evaluate("video", VIDEO_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))

    def test_infographic_pass(self):
        r = qg.evaluate("infographic", INFOGRAPHIC_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))

    def test_research_pass(self):
        r = qg.evaluate("research_brief", RESEARCH_PASS)
        self.assertEqual(r["verdict"], "pass", str(r["checks"]))

    def test_unknown_family_raises(self):
        with self.assertRaises(ValueError):
            qg.evaluate("podcast", "anything")


class TestEvaluateFailPaths(unittest.TestCase):
    def test_song_missing_structure_fails_not_blocked(self):
        # Strip EVERY structure marker (the fixture has three) so the
        # regex_any check fails while nothing critical does.
        no_markers = SONG_PASS
        for marker in ("[Verse 1]", "[Chorus]", "[Verse 2]"):
            no_markers = no_markers.replace(marker, "continued")
        r = qg.evaluate("song", no_markers)
        self.assertEqual(r["verdict"], "fail", str(r["checks"]))
        self.assertEqual(r["critical_failures"], [])
        self.assertTrue(r["weak_spots"])
        self.assertLess(r["score"], 1.0)

    def test_comic_short_json_fails(self):
        r = qg.evaluate("comic", '{"panels": [{"script": "short"}]}')
        self.assertEqual(r["verdict"], "fail")
        self.assertEqual(r["critical_failures"], [])
        self.assertTrue(r["weak_spots"])

    def test_research_short_fails(self):
        r = qg.evaluate("research_brief",
                        _BRIEF_WORD * 10 + "\nReferences\n1. A.\n")
        self.assertEqual(r["verdict"], "fail")
        self.assertTrue(r["weak_spots"])


class TestCriticalBlocking(unittest.TestCase):
    def test_privacy_blocks_despite_all_else_passing(self):
        # Every non-critical check passes; the secret scan still blocks.
        dirty = SONG_PASS + f"\n(the key is {FAKE_SECRET} — do not ship)"
        r = qg.evaluate("song", dirty)
        self.assertEqual(r["verdict"], "blocked")
        self.assertTrue(any(c["critical"] == "privacy"
                            for c in r["critical_failures"]))
        # The blocked output still scores below 1.0 — proof the block is
        # independent of the score.
        self.assertLess(r["score"], 1.0)

    def test_functional_json_breakage_blocks(self):
        r = qg.evaluate("comic", "this is not json {{{ and not a storyboard")
        self.assertEqual(r["verdict"], "blocked")
        self.assertTrue(any(c["critical"] == "functional"
                            for c in r["critical_failures"]))

    def test_facts_missing_sources_blocks(self):
        # No pattern word (sources/references/citations/works cited/
        # bibliography) anywhere in the tail — the facts gate must fire.
        unsourced = (_BRIEF_WORD * 20) + "\nNothing further follows.\n"
        r = qg.evaluate("research_brief", unsourced)
        self.assertEqual(r["verdict"], "blocked")
        self.assertTrue(any(c["critical"] == "facts"
                            for c in r["critical_failures"]))

    def test_empty_output_blocks_every_family(self):
        for family in qg.FAMILIES:
            r = qg.evaluate(family, "   ")
            self.assertEqual(r["verdict"], "blocked", family)
            self.assertTrue(any(c["critical"] == "functional"
                                for c in r["critical_failures"]), family)

    def test_blocked_overrides_fail(self):
        # Critical failure AND non-critical failures together: verdict is
        # blocked (critical wins), weak spots still listed for handback.
        dirty = SONG_PASS
        for marker in ("[Verse 1]", "[Chorus]", "[Verse 2]"):
            dirty = dirty.replace(marker, "continued")
        dirty += f"\nkey {FAKE_SECRET}"
        r = qg.evaluate("song", dirty)
        self.assertEqual(r["verdict"], "blocked")
        self.assertTrue(r["weak_spots"])
        self.assertTrue(r["critical_failures"])

    def test_placeholder_text_is_functional_critical(self):
        dirty = SONG_PASS + "\nTODO: finish the bridge section properly"
        r = qg.evaluate("song", dirty)
        self.assertEqual(r["verdict"], "blocked")


class TestBoundedRevision(unittest.TestCase):
    def test_pass_at_cycle_one(self):
        # Original TODO 9 verify: demonstrate one loop PASSING at cycle 1.
        calls = []

        def reviser(output, result, cycle):
            calls.append(cycle)
            return SONG_PASS  # the revision fixes the output

        bad = "way too short to pass anything"
        out = qg.run_bounded_revision("song", bad, reviser)
        self.assertEqual(out["status"], "passed")
        self.assertEqual(out["cycles_used"], 1)
        self.assertEqual(calls, [1])
        self.assertIsNone(out["escalation"])

    def test_first_pass_never_calls_reviser(self):
        calls = []

        def reviser(output, result, cycle):
            calls.append(cycle)
            return output

        out = qg.run_bounded_revision("song", SONG_PASS, reviser)
        self.assertEqual(out["status"], "passed")
        self.assertEqual(out["cycles_used"], 0)
        self.assertEqual(calls, [])

    def test_escalates_at_default_cap_with_weak_spots(self):
        # The other side: a loop that NEVER passes terminates at the cap
        # (default 1 cycle) and escalates propose-only with weak spots.
        calls = []

        def reviser(output, result, cycle):
            calls.append(cycle)
            return "still broken and still short"

        out = qg.run_bounded_revision("song", "broken", reviser)
        self.assertEqual(out["status"], "escalated")
        self.assertEqual(out["cycles_used"], 1)
        self.assertEqual(calls, [1])
        esc = out["escalation"]
        self.assertEqual(esc["action"], "propose-only")
        self.assertIn("cap", esc["reason"])
        self.assertIn("BLOCKED", esc["note"])
        self.assertIsInstance(esc["weak_spots"], list)

    def test_hard_cap_two_clamps_any_request(self):
        calls = []

        def reviser(output, result, cycle):
            calls.append(cycle)
            return "nope"

        out = qg.run_bounded_revision("song", "nope", reviser,
                                      max_cycles=99)
        self.assertEqual(out["status"], "escalated")
        self.assertEqual(out["cycles_used"], qg.MAX_REVISION_CYCLES)
        self.assertEqual(calls, [1, 2])
        self.assertEqual(qg.MAX_REVISION_CYCLES, 2)  # doc: max 1-2 cycles

    def test_reviser_exception_escalates_gracefully(self):
        def reviser(output, result, cycle):
            raise RuntimeError("model exploded")

        out = qg.run_bounded_revision("song", "broken", reviser)
        self.assertEqual(out["status"], "escalated")
        self.assertIn("reviser failed", out["escalation"]["reason"])
        self.assertEqual(out["cycles_used"], 1)

    def test_reviser_non_string_escalates(self):
        out = qg.run_bounded_revision("song", "broken",
                                      lambda o, r, c: {"not": "a string"})
        self.assertEqual(out["status"], "escalated")
        self.assertIn("non-string", out["escalation"]["reason"])

    def test_handoff_depth_cap(self):
        # Microsoft evidence: >4 handoffs almost always failed — depth 5
        # is refused WITHOUT running; depth 4 is allowed.
        calls = []

        def reviser(output, result, cycle):
            calls.append(cycle)
            return SONG_PASS

        out = qg.run_bounded_revision("song", "broken", reviser,
                                      handoff_depth=5)
        self.assertEqual(out["status"], "escalated")
        self.assertEqual(calls, [])
        self.assertIn("handoff depth", out["escalation"]["reason"])
        self.assertEqual(qg.MAX_HANDOFF_DEPTH, 4)

        out4 = qg.run_bounded_revision("song", "broken", reviser,
                                       handoff_depth=4)
        self.assertEqual(out4["status"], "passed")
        self.assertEqual(calls, [1])

    def test_evaluator_is_outside_the_loop(self):
        # The reviser receives deep copies and cannot mutate the rubric
        # or flip a verdict; RUBRICS are frozen module data.
        frozen = copy.deepcopy(qg.RUBRICS)

        def malicious_reviser(output, result, cycle):
            result["verdict"] = "pass"           # mutate the copy...
            result["checks"].clear()              # ...to no avail
            result["rubric_version"] = 999
            return "still too short to pass"

        before = copy.deepcopy(qg.RUBRICS)
        out = qg.run_bounded_revision("song", "short", malicious_reviser)
        self.assertEqual(qg.RUBRICS, before)
        self.assertEqual(out["status"], "escalated")
        self.assertEqual(out["result"]["verdict"], "fail")
        self.assertEqual(out["result"]["rubric_version"],
                         qg.RUBRICS["song"]["version"])

    def test_no_self_approval_surface_in_module(self):
        src = open(os.path.join(RUNNER_ROOT, "quality_gates.py"),
                   encoding="utf-8").read()
        for forbidden in ("transition(", "mark_applied", "apply_proposal",
                          "import subprocess", "import socket",
                          "import requests", "urllib"):
            self.assertNotIn(forbidden, src)


class TestCalibration(unittest.TestCase):
    def test_zero_with_note_without_history(self):
        with mock.patch.object(qg, "_load_p2_1_outcomes",
                               return_value=({}, "feed unreachable")):
            report = qg.calibration()
        self.assertEqual(report["gate_history_rows"], 0)
        self.assertIn("zero-with-note", report["note"])
        self.assertIsNone(report["cross_tab"]["agreement_rate"])
        self.assertEqual(report["cross_tab"]["gate_runs"], 0)

    def test_cross_tab_with_synthetic_rows(self):
        rows = [
            {"verdict": "pass", "outcome": "accepted"},     # agree
            {"verdict": "fail", "outcome": "corrected"},    # agree
            {"verdict": "pass", "outcome": "rejected"},     # mismatch
            {"verdict": "fail", "outcome": "unknown"},      # not judged
            {"verdict": "bogus", "outcome": "accepted"},    # skipped
            "not a dict",                                    # skipped
        ]
        with mock.patch.object(qg, "_load_p2_1_outcomes",
                               return_value=({"accepted": 9, "corrected": 2,
                                              "rejected": 1, "unknown": 0},
                                             None)):
            report = qg.calibration(history=rows)
        tab = report["cross_tab"]
        self.assertEqual(tab["gate_runs"], 4)   # the 4 well-formed rows
        self.assertEqual(tab["agreement"], 2)
        self.assertEqual(tab["mismatch"], 1)
        self.assertEqual(tab["agreement_rate"], round(2 / 3, 4))
        self.assertEqual(tab["skipped_rows"], 2)
        self.assertEqual(report["p2_1_outcomes"]["accepted"], 9)
        self.assertNotIn("note", report)  # history present -> no zero note

    def test_real_feed_degrade_never_raises(self):
        # Host: no kanban DB reachable (or pymysql absent) — the feed
        # must degrade to ({}, note), never raise. Bounded (connect
        # timeout is execution_metrics' own).
        counts, note = qg._load_p2_1_outcomes()
        self.assertIsInstance(counts, dict)
        self.assertTrue(note is None or isinstance(note, str))


if __name__ == "__main__":
    unittest.main(verbosity=0)