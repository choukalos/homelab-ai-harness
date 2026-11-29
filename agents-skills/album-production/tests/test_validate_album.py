#!/usr/bin/env python3
"""test_validate_album.py — tests for the album-production deterministic core.

Builds fixture album projects in a temp dir and exercises
validate_album.py via subprocess (no pytest — repo pattern). Run:
python3 tests/test_validate_album.py. Exits non-zero on any failure.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "validate_album.py")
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


def expect_ok(report, rc, want_warning_substr=None):
    assert rc == 0, "expected rc 0, got %d" % rc
    assert report["ok"], "expected ok, errors: %s" % report["errors"]
    if want_warning_substr:
        assert any(want_warning_substr in w for w in report["warnings"]), \
            "expected warning containing %r in %s" % (
                want_warning_substr, report["warnings"])


def expect_error(report, rc, substr):
    assert rc == 1, "expected rc 1, got %d" % rc
    assert not report["ok"], "expected ok=false"
    assert any(substr in e for e in report["errors"]), \
        "expected error containing %r in %s" % (substr, report["errors"])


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


def clean_album(root):
    """A minimal valid 3-track album project."""
    write(os.path.join(root, "project.json"),
          {"slug": "midnight_drive", "title": "Midnight Drive",
           "kind": "album", "status": "drafting", "created": "2026-11-29",
           "updated": "2026-11-29", "gates": {}})
    write(os.path.join(root, "album-identity.json"),
          {"id": "ai-001", "version": 1, "title": "Midnight Drive",
           "artist": "The Kessler Station",
           "genre": "dark cinematic alternative rock",
           "instrumentation": ["clean electric guitar", "sub-bass",
                                "gated drums", "ambient pads"],
           "vocal_character": "female alto, restrained verses, open choruses",
           "production": "wide stereo, punchy mix, analog warmth",
           "key_scheme": "relative minor family",
           "bpm_range": [72, 96],
           "energy_curve": [3, 5, 7],
           "notes": "opens quiet, peaks on 3, resolves"})
    write(os.path.join(root, "tracklist.json"),
          {"order": ["01-signal", "02-static", "03-dawn"],
           "tracks": [
               {"id": "01-signal", "title": "The Signal", "position": 1,
                "brief": "tracks/01-signal.json", "key": "Am", "bpm": 78,
                "energy": 3, "transition_in": "album opener — cold start",
                "transition_out": "fade into 02"},
               {"id": "02-static", "title": "Static", "position": 2,
                "brief": "tracks/02-static.json", "key": "F#m", "bpm": 84,
                "energy": 5, "transition_in": "fade from 01",
                "transition_out": "hard stop into 03"},
               {"id": "03-dawn", "title": "Dawn", "position": 3,
                "brief": "tracks/03-dawn.json", "key": "Am", "bpm": 92,
                "energy": 7, "transition_in": "hard stop from 02",
                "transition_out": "album closer — out to silence"},
           ]})
    for tid, title, bpm, energy in (("01-signal", "The Signal", 78, 3),
                                    ("02-static", "Static", 84, 5),
                                    ("03-dawn", "Dawn", 92, 7)):
        write(os.path.join(root, "tracks", tid + ".json"),
              {"id": tid, "title": title, "position": int(tid[:2]),
               "genre": "dark cinematic alternative rock",
               "mood": "restless" if tid == "01-signal" else
                       "driving" if tid == "02-static" else "resolving",
               "bpm": bpm, "key": "Am" if tid in ("01-signal", "03-dawn")
               else "F#m",
               "instrumentation": ["clean electric guitar", "sub-bass",
                                    "gated drums"],
               "vocal": "female alto, restrained",
               "structure": "intro, verse, chorus, verse, chorus, outro",
               "duration_s": 165,
               "transition_in": "album opener — cold start"})
    write(os.path.join(root, "provenance.json"),
          {"album": "midnight_drive", "title": "Midnight Drive",
           "artist": "The Kessler Station",
           "cataloged": "2026-11-29T12:00:00Z",
           "engine": "ACE-Step (media_generate_music)",
           "tracks": [
               {"id": "01-signal", "take": 2, "seed": 42,
                "prompt": "dark cinematic alternative rock, ...",
                "qc": "PASS", "file": "final/01-signal.wav"},
               {"id": "02-static", "take": 1, "seed": 43,
                "prompt": "dark cinematic alternative rock, ...",
                "qc": "PASS", "file": "final/02-static.wav"},
               {"id": "03-dawn", "take": 3, "seed": 44,
                "prompt": "dark cinematic alternative rock, ...",
                "qc": "ACCEPTED-WITH-NOTE", "file": "final/03-dawn.wav"},
           ],
           "artwork": {"file": "artwork/cover.png",
                       "spec": "artwork/cover-spec.json",
                       "workflow": "book_cover", "seed": 123456789},
           "library_path":
               "/mnt/lego-media-store/creative-studio/library/music/"
               "midnight_drive/"})


def main():
    tmp = tempfile.mkdtemp(prefix="album_validate_")
    try:
        p1 = os.path.join(tmp, "clean")
        os.makedirs(p1)
        clean_album(p1)

        # 1. clean album passes
        run("clean album ok", [TOOL, "all", p1],
            lambda r, rc: expect_ok(r, rc))

        # 2. bpm outside identity range
        p2 = os.path.join(tmp, "bpm_out")
        shutil.copytree(p1, p2)
        tl = load(os.path.join(p2, "tracklist.json"))
        tl["tracks"][0]["bpm"] = 140
        dump(os.path.join(p2, "tracklist.json"), tl)
        run("bpm outside identity range -> error",
            [TOOL, "tracks", p2],
            lambda r, rc: expect_error(r, rc, "bpm"))

        # 3. duration over the ACE-Step cap
        p3 = os.path.join(tmp, "dur_cap")
        shutil.copytree(p1, p3)
        b = load(os.path.join(p3, "tracks", "01-signal.json"))
        b["duration_s"] = 300
        dump(os.path.join(p3, "tracks", "01-signal.json"), b)
        run("duration over ACE-Step cap -> error",
            [TOOL, "briefs", p3],
            lambda r, rc: expect_error(r, rc, "cap"))

        # 4. genre mismatch
        p4 = os.path.join(tmp, "genre_mismatch")
        shutil.copytree(p1, p4)
        b = load(os.path.join(p4, "tracks", "02-static.json"))
        b["genre"] = "upbeat pop punk"
        dump(os.path.join(p4, "tracks", "02-static.json"), b)
        run("genre mismatch -> error", [TOOL, "briefs", p4],
            lambda r, rc: expect_error(r, rc, "genre"))

        # 5. missing brief file
        p5 = os.path.join(tmp, "no_brief")
        shutil.copytree(p1, p5)
        os.remove(os.path.join(p5, "tracks", "03-dawn.json"))
        run("missing brief file -> error", [TOOL, "tracks", p5],
            lambda r, rc: expect_error(r, rc, "brief file missing"))

        # 6. non-sequential positions
        p6 = os.path.join(tmp, "positions")
        shutil.copytree(p1, p6)
        tl = load(os.path.join(p6, "tracklist.json"))
        tl["tracks"][1]["position"] = 9
        dump(os.path.join(p6, "tracklist.json"), tl)
        run("non-sequential position -> error", [TOOL, "tracks", p6],
            lambda r, rc: expect_error(r, rc, "position"))

        # 7. provenance missing a track
        p7 = os.path.join(tmp, "prov_missing")
        shutil.copytree(p1, p7)
        prov = load(os.path.join(p7, "provenance.json"))
        prov["tracks"] = prov["tracks"][:2]
        dump(os.path.join(p7, "provenance.json"), prov)
        run("provenance missing a track -> error",
            [TOOL, "provenance", p7],
            lambda r, rc: expect_error(r, rc, "missing from provenance"))

        # 8. instrumental identity + vocal brief
        p8 = os.path.join(tmp, "vocal_mismatch")
        shutil.copytree(p1, p8)
        ident = load(os.path.join(p8, "album-identity.json"))
        ident["vocal_character"] = ""
        dump(os.path.join(p8, "album-identity.json"), ident)
        run("instrumental identity + vocal brief -> error",
            [TOOL, "briefs", p8],
            lambda r, rc: expect_error(r, rc, "instrumental"))

        # 9. bad track id
        p9 = os.path.join(tmp, "bad_id")
        shutil.copytree(p1, p9)
        tl = load(os.path.join(p9, "tracklist.json"))
        tl["order"][0] = "1-signal"
        tl["tracks"][0]["id"] = "1-signal"
        tl["tracks"][0]["brief"] = "tracks/1-signal.json"
        dump(os.path.join(p9, "tracklist.json"), tl)
        os.rename(os.path.join(p9, "tracks", "01-signal.json"),
                  os.path.join(p9, "tracks", "1-signal.json"))
        run("bad track id -> error", [TOOL, "tracks", p9],
            lambda r, rc: expect_error(r, rc, "pattern"))

        # 10. early album (identity only, no tracklist) — identity section
        # passes, tracks section errors (expected at this stage)
        p10 = os.path.join(tmp, "early")
        os.makedirs(p10)
        shutil.copy(os.path.join(p1, "album-identity.json"),
                    os.path.join(p10, "album-identity.json"))
        write(os.path.join(p10, "project.json"),
              {"slug": "early_album", "title": "Early", "kind": "album",
               "status": "concept", "gates": {}})
        run("early album: identity ok", [TOOL, "identity", p10],
            lambda r, rc: expect_ok(r, rc))
        run("early album: tracks errors", [TOOL, "tracks", p10],
            lambda r, rc: expect_error(r, rc, "tracklist.json"))

        # 11. instrumental extra in a brief -> warning, not error
        p11 = os.path.join(tmp, "extra_inst")
        shutil.copytree(p1, p11)
        b = load(os.path.join(p11, "tracks", "01-signal.json"))
        b["instrumentation"].append("harp")
        dump(os.path.join(p11, "tracks", "01-signal.json"), b)
        run("instrumentation extra -> warning, ok",
            [TOOL, "briefs", p11],
            lambda r, rc: expect_ok(r, rc,
                                    want_warning_substr="not in identity"))

        # 12. sectioned brief over the cap -> warning (plan stated), ok
        p12 = os.path.join(tmp, "sectioned")
        shutil.copytree(p1, p12)
        b = load(os.path.join(p12, "tracks", "03-dawn.json"))
        b["duration_s"] = 275
        b["sections"] = ("generate verse+chorus blocks <=240 s, "
                         "stitch at the chorus boundary")
        dump(os.path.join(p12, "tracks", "03-dawn.json"), b)
        run("sectioned brief over cap -> warning, ok",
            [TOOL, "briefs", p12],
            lambda r, rc: expect_ok(r, rc,
                                    want_warning_substr="sectioned"))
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
