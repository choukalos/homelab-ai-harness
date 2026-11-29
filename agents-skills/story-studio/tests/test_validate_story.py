#!/usr/bin/env python3
"""test_validate_story.py — tests for the story-studio deterministic core.

Builds fixture projects in a temp dir and exercises validate_story.py via
subprocess (no pytest — repo pattern). Run:  python3
tests/test_validate_story.py. Exits non-zero on any failure.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "validate_story.py")
LLM = os.path.join(HERE, "..", "tools", "llm_call.py")
PY = sys.executable

PASS, FAIL = [], []


def run(name, cmd, check_fn):
    proc = subprocess.run([PY, cmd[0]] + cmd[1:],
                          capture_output=True, text=True)
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        FAIL.append(name + " (no JSON on stdout: %s)" % proc.stdout[:200])
        return
    try:
        check_fn(report, proc.returncode)
        PASS.append(name)
    except AssertionError as e:
        FAIL.append("%s — %s" % (name, e))


def expect_ok(name, report, rc, want_warning_substr=None):
    assert rc == 0, "expected rc 0, got %d" % rc
    assert report["ok"], "expected ok, errors: %s" % report["errors"]
    if want_warning_substr:
        assert any(want_warning_substr in w for w in report["warnings"]), \
            "expected warning containing %r in %s" % (
                want_warning_substr, report["warnings"])


def expect_error(name, report, rc, substr):
    assert rc == 1, "expected rc 1, got %d" % rc
    assert not report["ok"], "expected ok=false"
    assert any(substr in e for e in report["errors"]), \
        "expected error containing %r in %s" % (substr, report["errors"])


def expect_llm_failure(report, rc):
    assert rc == 1, "expected rc 1, got %d" % rc
    assert report.get("ok") is False, "expected ok=false: %s" % report
    assert report.get("error"), "expected an error field: %s" % report


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1)


def load(path):
    with open(path) as f:
        return json.load(f)


def dump(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f)


def clean_project(root):
    """A minimal valid story project: 2 chars, 2 locations, 3 scenes,
    3 canon facts, 2 threads."""
    write(os.path.join(root, "project.json"),
          {"slug": "test_story", "title": "Test Story", "kind": "story",
           "status": "drafting", "created": "2026-11-29",
           "updated": "2026-11-29", "gates": {}})
    b = os.path.join(root, "story-bible")
    write(os.path.join(b, "canon.json"), [
        {"id": "f001", "fact": "The signal knows Aria's nickname",
         "revealed_to": ["aria", "audience"], "revealed_in": "CH01-SC02"},
        {"id": "f002", "fact": "Voss has been in contact with the signal",
         "revealed_to": ["voss"], "revealed_in": None},
        {"id": "f003", "fact": "Deck 4 comms are tapped",
         "revealed_to": ["aria", "voss", "audience"],
         "revealed_in": "CH01-SC03"},
    ])
    write(os.path.join(b, "characters", "aria.json"),
          {"id": "aria", "name": "Aria Chen", "role": "protagonist",
           "wants": "to prove the signal is a message",
           "needs": "to accept uncertainty", "fears": "being dismissed",
           "wound": "father's research abandoned",
           "secret": "she detected it early",
           "arc": {"start": "certain", "end": "humbled"},
           "voice": "precise, dry humor",
           "knowledge": ["f001"],
           "state": {"location": "station", "injuries": []}})
    write(os.path.join(b, "characters", "voss.json"),
          {"id": "voss", "name": "Cmdr Voss", "role": "antagonist",
           "wants": "to contain the signal",
           "needs": "to trust his crew", "fears": "losing control",
           "wound": "a leak he caused", "secret": "contact with the signal",
           "arc": {"start": "rigid", "end": "compromised"},
           "voice": "formal, clipped",
           "knowledge": ["f002"],
           "state": {"location": "station", "injuries": []}})
    write(os.path.join(b, "locations.json"), [
        {"id": "station", "name": "Kessler Station",
         "description": "orbital platform"},
        {"id": "airlock", "name": "Airlock C", "description": "cold"},
    ])
    write(os.path.join(b, "relationships.json"), [
        {"from": "aria", "to": "voss", "type": "antagonistic",
         "tension": "understand vs contain"}])
    write(os.path.join(b, "timeline.json"), [
        {"id": "e001", "event": "Aria detects the anomaly",
         "scene_id": "CH01-SC01", "time": "day_1",
         "participants": ["aria"]},
        {"id": "e002", "event": "The signal responds",
         "scene_id": "CH01-SC02", "time": "day_1",
         "participants": ["aria"]},
    ])
    write(os.path.join(b, "threads.json"), [
        {"id": "t001", "thread": "Why does the signal know Aria?",
         "opened": "CH01-SC02", "status": "open", "payoff": None},
        {"id": "t002", "thread": "Miro's missing logs",
         "opened": "CH01-SC01", "status": "closed",
         "payoff": "CH01-SC03"},
    ])
    s = os.path.join(root, "scenes")
    write(os.path.join(s, "index.json"),
          {"order": ["CH01-SC01", "CH01-SC02", "CH01-SC03"],
           "chapters": [{"id": "CH01", "title": "The Signal",
                         "scenes": ["CH01-SC01", "CH01-SC02",
                                    "CH01-SC03"]}]})
    write(os.path.join(s, "CH01-SC01.json"),
          {"id": "CH01-SC01", "title": "First Contact",
           "pov": "aria",
           "purpose": {"plot": "establish the anomaly",
                       "character": "show Aria's caution",
                       "theme": "knowledge has a cost"},
           "emotional_start": "routine", "emotional_end": "unease",
           "objective": "log the anomaly",
           "conflict": "the readings don't match any known source",
           "turning_point": "the pattern repeats on purpose",
           "outcome": "Aria reports it against protocol",
           "required_elements": ["sensory_atmosphere"],
           "continuity": {"location": "station", "timeline": "day_1",
                          "characters": ["aria"],
                          "character_state": "solo shift, deck 4"}})
    write(os.path.join(s, "CH01-SC02.json"),
          {"id": "CH01-SC02", "title": "The Discovery",
           "pov": "aria",
           "purpose": {"plot": "the signal responds",
                       "character": "curiosity outruns caution",
                       "theme": "the cost of knowledge"},
           "emotional_start": "curiosity", "emotional_end": "dread",
           "objective": "trace the signal's origin",
           "conflict": "it answers her questions",
           "turning_point": "it uses her childhood nickname",
           "outcome": "she realizes it knows her",
           "required_elements": ["foreshadowing", "character_decision"],
           "assumed_knowledge": {"aria": ["f001"]},
           "continuity": {"location": "station", "timeline": "day_1",
                          "characters": ["aria"],
                          "character_state": "off-shift, hand log open"}})
    write(os.path.join(s, "CH01-SC03.json"),
          {"id": "CH01-SC03", "title": "The Confrontation",
           "pov": "voss",
           "purpose": {"plot": "Voss moves to contain the signal",
                       "character": "control vs trust",
                       "theme": "who decides what knowledge is"},
           "emotional_start": "command", "emotional_end": "doubt",
           "objective": "secure deck 4",
           "conflict": "Aria has already answered the signal",
           "turning_point": "he finds her hand log",
           "outcome": "Voss suspects Aria of contact",
           "continuity": {"location": "airlock", "timeline": "day_2",
                          "characters": ["voss", "aria"],
                          "character_state": "Voss with security detail"}})


def main():
    tmp = tempfile.mkdtemp(prefix="story_validate_")
    try:
        p1 = os.path.join(tmp, "clean")
        os.makedirs(p1)
        clean_project(p1)

        # 1. clean project passes
        run("clean project ok", [TOOL, "all", p1],
            lambda r, rc: expect_ok("clean", r, rc))

        # 2. missing objective
        p2 = os.path.join(tmp, "no_objective")
        shutil.copytree(p1, p2)
        path = os.path.join(p2, "scenes", "CH01-SC01.json")
        sc = load(path)
        del sc["objective"]
        dump(path, sc)
        run("missing objective -> error", [TOOL, "scenes", p2],
            lambda r, rc: expect_error("obj", r, rc, "objective"))

        # 3. bad pov
        p3 = os.path.join(tmp, "bad_pov")
        shutil.copytree(p1, p3)
        path = os.path.join(p3, "scenes", "CH01-SC02.json")
        sc = load(path)
        sc["pov"] = "miru"
        dump(path, sc)
        run("bad pov -> error", [TOOL, "scenes", p3],
            lambda r, rc: expect_error("pov", r, rc, "pov"))

        # 4. knowledge leak in assumed_knowledge
        p4 = os.path.join(tmp, "leak")
        shutil.copytree(p1, p4)
        path = os.path.join(p4, "scenes", "CH01-SC03.json")
        sc = load(path)
        # voss was never revealed f001 (revealed_to: aria, audience)
        sc["assumed_knowledge"] = {"voss": ["f001"]}
        dump(path, sc)
        run("knowledge leak -> error", [TOOL, "scenes", p4],
            lambda r, rc: expect_error("leak", r, rc, "knowledge leak"))

        # 5. character knowledge not in revealed_to
        p5 = os.path.join(tmp, "bad_knowledge")
        shutil.copytree(p1, p5)
        path = os.path.join(p5, "story-bible", "characters", "voss.json")
        ch = load(path)
        ch["knowledge"].append("f001")
        dump(path, ch)
        run("knowledge vs revealed_to -> error",
            [TOOL, "continuity", p5],
            lambda r, rc: expect_error("kt", r, rc, "revealed_to"))

        # 6. closed thread without payoff
        p6 = os.path.join(tmp, "thread_nopayoff")
        shutil.copytree(p1, p6)
        path = os.path.join(p6, "story-bible", "threads.json")
        th = load(path)
        th[1]["payoff"] = None
        dump(path, th)
        run("closed thread w/o payoff -> error", [TOOL, "bible", p6],
            lambda r, rc: expect_error("tp", r, rc, "payoff"))

        # 7. payoff before opened
        p7 = os.path.join(tmp, "thread_order")
        shutil.copytree(p1, p7)
        path = os.path.join(p7, "story-bible", "threads.json")
        th = load(path)
        th[1]["opened"] = "CH01-SC03"   # opened later...
        th[1]["payoff"] = "CH01-SC01"   # ...but pays off earlier
        dump(path, th)
        run("payoff precedes opened -> error",
            [TOOL, "continuity", p7],
            lambda r, rc: expect_error("to", r, rc, "precedes"))

        # 8. bad scene id
        p8 = os.path.join(tmp, "bad_id")
        shutil.copytree(p1, p8)
        os.rename(os.path.join(p8, "scenes", "CH01-SC03.json"),
                  os.path.join(p8, "scenes", "CH1-SC3.json"))
        idx_path = os.path.join(p8, "scenes", "index.json")
        idx = load(idx_path)
        idx["order"] = [s.replace("CH01-SC03", "CH1-SC3")
                        for s in idx["order"]]
        idx["chapters"][0]["scenes"] = [
            s.replace("CH01-SC03", "CH1-SC3")
            for s in idx["chapters"][0]["scenes"]]
        dump(idx_path, idx)
        run("bad scene id -> error", [TOOL, "scenes", p8],
            lambda r, rc: expect_error("id", r, rc, "pattern"))

        # 9. timeline duplicate -> warning only (ok stays true)
        p9 = os.path.join(tmp, "dup_timeline")
        shutil.copytree(p1, p9)
        path = os.path.join(p9, "scenes", "CH01-SC03.json")
        sc = load(path)
        sc["continuity"]["timeline"] = "day_1"
        dump(path, sc)
        run("timeline duplicate -> warning, ok", [TOOL, "scenes", p9],
            lambda r, rc: expect_ok("dup", r, rc,
                                    want_warning_substr="timeline"))

        # 10. scene that changes nothing
        p10 = os.path.join(tmp, "no_change")
        shutil.copytree(p1, p10)
        path = os.path.join(p10, "scenes", "CH01-SC02.json")
        sc = load(path)
        sc["emotional_end"] = "curiosity"
        sc["turning_point"] = ""
        dump(path, sc)
        run("scene changes nothing -> error", [TOOL, "scenes", p10],
            lambda r, rc: expect_error("nc", r, rc, "changes nothing"))

        # 11. early project (bible only, no scenes dir)
        p11 = os.path.join(tmp, "early")
        os.makedirs(p11)
        shutil.copytree(os.path.join(p1, "story-bible"),
                        os.path.join(p11, "story-bible"))
        write(os.path.join(p11, "project.json"),
              {"slug": "early_story", "title": "Early", "kind": "story",
               "status": "bibles", "gates": {}})
        run("bible-only project ok", [TOOL, "bible", p11],
            lambda r, rc: expect_ok("early", r, rc))

        # 12. missing project.json
        p12 = os.path.join(tmp, "no_project")
        os.makedirs(p12)
        run("missing project.json -> error", [TOOL, "project", p12],
            lambda r, rc: expect_error("pj", r, rc, "project.json"))

        # 13. llm_call.py: structured failure path (bad model name —
        # exercises key loading + proxy probe + structured error; no
        # creative output expected)
        run("llm_call bad model -> structured error",
            [LLM, "--model", "definitely_not_a_model", "--prompt", "hi"],
            expect_llm_failure)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=" * 60)
    for name in PASS:
        print("PASS  %s" % name)
    for name in FAIL:
        print("FAIL  %s" % name)
    print("=" * 60)
    print("%d passed, %d failed" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
