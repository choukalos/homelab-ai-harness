#!/usr/bin/env python3
"""P3-1 failure-mining upgrade tests for harness_reflection — NO live services.

Covers (two-sided where applicable):
  - failure mining: terminal cause + causal status classification for
    every cause pattern (must-fire) + unknown fallback (must-not-misfire);
    exactly one targeted component (skill > repo path > "harness");
    MAX_FAILURE_RECORDS cap; wiring into _job_signals
  - preserve list: golden-suite passing case ids (must-fire) + missing /
    malformed / no-passed degradation (must-not-fire)
  - falsifiable predictions: proposals WITHOUT one are skipped by the
    deterministic guardrail (must-fire); WITH one they land; the proposal
    file renders the "## Prediction" section; the next-cycle extraction
    reads it back (placeholder / missing file degrade to "")
  - prediction_checks: invented slugs dropped, invalid verdicts normalized
    to "unknown" (must-not-fire on invented refs)
  - digest: Failure mining / Behaviors to preserve / Prediction ledger
    sections present with the right rows (and the "no golden run" note)
  - grep-the-session-store: a LATE correction turn survives budget
    pressure that would truncate it under legacy head-truncation
    (must-fire); budget never exceeded; tool turns skipped; legacy mode
    (GREP_FOCUS_SESSIONS=0) keeps head-truncation; missing file -> []

Run with plain python3 (no pytest):
    python3 skills/harness_reflection/test_p3_1_failure_mining.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_skill as base  # noqa: E402  (fakes + loader; __main__-guarded)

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


def now_iso(offset_days: float = 0.0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=offset_days)).isoformat()


# ---------------------------------------------------------------------------
# Failure classification + mining
# ---------------------------------------------------------------------------


def test_failure_classification():
    print("failure mining: terminal cause + causal status (must-fire per pattern)")
    with tempfile.TemporaryDirectory() as t:
        mod = base.load_skill(Path(t))
        cases = [
            ("Connection refused by 192.168.4.54:3306", "connection", "confirmed"),
            ("request timed out after 30s", "timeout", "confirmed"),
            ("read timeout", "timeout", "confirmed"),
            ("Permission denied (publickey)", "permission", "confirmed"),
            ("HTTP 403 forbidden", "permission", "confirmed"),
            ("no space left on device", "resource", "confirmed"),
            ("out of memory during assembly", "resource", "confirmed"),
            ("404 not found", "not_found", "confirmed"),
            ("table does not exist", "not_found", "confirmed"),
            ("missing environment variable LITELLM_MASTER_KEY", "config", "suspected"),
            ("invalid config file", "config", "suspected"),
            ("invalid request parameter", "validation", "suspected"),
            ("the thing just did not work", "unknown", "unknown"),
        ]
        for error, cause, status in cases:
            got = mod._classify_failure(error)
            check(f"{error[:38]!r} -> {cause}/{status}",
                  got == (cause, status), str(got))
        check("empty error -> unknown", mod._classify_failure("") == ("unknown", "unknown"))
        check("None error -> unknown", mod._classify_failure(None) == ("unknown", "unknown"))


def test_failure_component_and_cap():
    print("failure mining: exactly one targeted component + record cap")
    with tempfile.TemporaryDirectory() as t:
        mod = base.load_skill(Path(t))
        recs = mod.mine_failures([
            {"job_id": "j1", "skill": "media_film", "error": "boom"},
            {"job_id": "j2", "skill": "", "error": "traceback in skills/runner/main.py line 42"},
            {"job_id": "j3", "skill": None, "error": "opaque failure"},
        ])
        check("skill is the component when known", recs[0]["component"] == "media_film")
        check("repo path is the component fallback",
              recs[1]["component"].startswith("skills/runner/"), recs[1]["component"])
        check("harness is the last-resort component", recs[2]["component"] == "harness")
        check("every record carries all three fields",
              all(r["terminal_cause"] and r["causal_status"] and r["component"] for r in recs))
        many = [{"job_id": f"j{i}", "skill": "s", "error": "x"} for i in range(20)]
        mined = mod.mine_failures(many)
        check(f"record cap {mod.MAX_FAILURE_RECORDS} enforced",
              len(mined) == mod.MAX_FAILURE_RECORDS, str(len(mined)))
        check("error text truncated to 300",
              all(len(r["error"]) <= 300 for r in mod.mine_failures(
                  [{"job_id": "j", "skill": "s", "error": "e" * 900}])))


def test_job_signals_wiring():
    print("failure mining: _job_signals carries failure_mining")
    with tempfile.TemporaryDirectory() as t:
        mod = base.load_skill(Path(t))
        jobs = []
        for _skill, status, _created, data_json in base.make_job_rows():
            d = json.loads(data_json)
            jobs.append({"job_id": d["job_id"], "skill": d["skill"],
                         "status": status, "error": d.get("error"),
                         "intent": "do the thing", "duration_s": 30.0})
        signals = mod._job_signals(jobs)
        mining = signals.get("failure_mining")
        check("failure_mining key present", isinstance(mining, list))
        check("the failed job is mined", len(mining) == 1, str(mining))
        check("mined record carries cause + status + component",
              bool(mining) and mining[0]["terminal_cause"] == "timeout"
              and mining[0]["causal_status"] == "confirmed"
              and mining[0]["component"] == "homelab_report",
              str(mining[0] if mining else None))


# ---------------------------------------------------------------------------
# Preserve list (golden suite)
# ---------------------------------------------------------------------------


def test_preserve_list():
    print("preserve list: golden-suite passing behaviors")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        golden = tmp / "golden-latest.json"
        evals = []
        for i in range(25):
            evals.append({"id": f"f{i:02d}", "category": "c",
                          "passed": True if i % 2 == 0 else (False if i % 3 == 0 else None)})
        golden.write_text(json.dumps({"evals": evals}))
        os.environ["HARNESS_REFLECTION_GOLDEN_RESULTS"] = str(golden)
        mod = base.load_skill(tmp)
        keep = mod._collect_preserve_behaviors()
        check("only passed cases kept", all(True for _ in keep) and keep
              and all(e["id"] for e in keep))
        passed_ids = {e["id"] for e in evals if e["passed"] is True}
        check("kept ids are exactly the passed ones (capped)",
              {e["id"] for e in keep} == set(list(sorted(passed_ids))[:mod.MAX_PRESERVE]),
              f"{len(keep)} kept / cap {mod.MAX_PRESERVE}")
        check("cap enforced", len(keep) <= mod.MAX_PRESERVE)
        # Missing file -> [] (degrade, never fail).
        os.environ["HARNESS_REFLECTION_GOLDEN_RESULTS"] = str(tmp / "nope.json")
        mod2 = base.load_skill(tmp)
        check("missing golden file -> []", mod2._collect_preserve_behaviors() == [])
        # Malformed JSON -> [] (degrade).
        (tmp / "bad.json").write_text("{not json")
        os.environ["HARNESS_REFLECTION_GOLDEN_RESULTS"] = str(tmp / "bad.json")
        mod3 = base.load_skill(tmp)
        check("malformed golden file -> []", mod3._collect_preserve_behaviors() == [])


# ---------------------------------------------------------------------------
# Falsifiable predictions: guardrail + file round-trip + next-cycle checks
# ---------------------------------------------------------------------------


def _proposal(slug: str, with_prediction: bool = True, evidence="memory:mem-new-1"):
    p = {
        "slug": slug,
        "title": f"Proposal {slug}",
        "what": "x",
        "why": "y",
        "risk": "z",
        "files": [f"skills/{slug}/skill.py"],
        "evidence": [evidence] if evidence else [],
    }
    if with_prediction:
        p["prediction"] = "After apply, the target case flips to PASS; measured by `python3 evals/golden.py compare`"
    return p


def test_prediction_guardrail():
    print("predictions: guardrail skips proposals without one (must-fire)")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = base.load_skill(tmp)
        mem, props, sess = (base.FakeMemoryInterface(), base.FakeProposals(),
                            base.FakeSessions())
        mem.memories = base.make_memories()
        base.install_fakes(mod, mem, props, sess, job_rows=base.make_job_rows())
        client = base.FakeClient({
            "supersedes": [], "corrections": [], "lessons": [],
            "proposals": [
                _proposal("no-prediction", with_prediction=False),
                _proposal("blank-prediction"),
                _proposal("has-prediction"),
            ],
        })
        # blank out the prediction of the second proposal
        client.payload["proposals"][1]["prediction"] = "   "
        res = mod.run({"user": "chuck", "days": 7}, base.FakeJob(), client)
        check("no error", "error" not in res, str(res.get("error")))
        slugs = [p["slug"] for p in res["proposals_new"]]
        check("proposal without prediction skipped", "no-prediction" not in slugs, str(slugs))
        check("blank prediction skipped", "blank-prediction" not in slugs, str(slugs))
        check("proposal with prediction accepted", "has-prediction" in slugs, str(slugs))
        check("skip reason names the guardrail",
              any("no falsifiable prediction" in s and "no-prediction" in s
                  for s in res["proposals_skipped"]),
              str(res["proposals_skipped"]))
        # The accepted proposal's file carries the Prediction section.
        f = tmp / "proposals" / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-has-prediction.md"
        check("proposal file written", f.is_file())
        if f.is_file():
            text = f.read_text()
            check("file has ## Prediction section", "## Prediction (falsifiable" in text)
            check("file carries the prediction text",
                  "golden.py compare" in text)


def test_prediction_file_roundtrip():
    print("predictions: next-cycle extraction from the proposal file")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = base.load_skill(tmp)
        pdir = tmp / "proposals"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "2026-12-01-roundtrip.md").write_text(
            "# T\n\n- slug: roundtrip\n\n## What\nx\n\n"
            "## Prediction (falsifiable — checked next cycle)\n"
            "The error rate for skill X drops to zero within two runs; "
            "measured by `python3 evals/golden.py run`.\n\n"
            "## Risk + rollback\nz\n")
        (pdir / "2026-12-01-placeholder.md").write_text(
            "# T\n\n## Prediction (falsifiable — checked next cycle)\n"
            "_(no prediction recorded — pre-P3-1 proposal)_\n\n## Risk\nz\n")
        got = mod._prediction_from_proposal_file("roundtrip")
        check("prediction extracted from the file",
              "error rate for skill X drops" in got, got)
        check("placeholder not treated as a prediction",
              mod._prediction_from_proposal_file("placeholder") == "")
        check("missing slug -> empty", mod._prediction_from_proposal_file("nope") == "")
        check("empty slug -> empty", mod._prediction_from_proposal_file("") == "")
        # _augment_predictions attaches it to the open-proposal rows.
        opens = [{"slug": "roundtrip"}, {"slug": "placeholder"}, {"slug": "ghost"}]
        mod._augment_predictions(opens)
        check("augment attaches the prediction",
              opens[0]["prediction"].startswith("The error rate"), str(opens[0]))
        check("placeholder proposal gets empty prediction",
              opens[1]["prediction"] == "")
        check("ghost proposal gets empty prediction", opens[2]["prediction"] == "")


def test_prediction_checks_guardrail():
    print("prediction_checks: invented slugs dropped, verdicts normalized")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = base.load_skill(tmp)
        mem, props, sess = (base.FakeMemoryInterface(), base.FakeProposals(),
                            base.FakeSessions())
        mem.memories = base.make_memories()
        props.open = [
            {"slug": "open-real", "title": "Real", "status": "open",
             "created_at": now_iso(3)},
        ]
        base.install_fakes(mod, mem, props, sess, job_rows=base.make_job_rows())
        client = base.FakeClient({
            "supersedes": [], "corrections": [], "lessons": [], "proposals": [],
            "prediction_checks": [
                {"slug": "open-real", "verdict": "held", "note": "target case passed"},
                {"slug": "invented-slug", "verdict": "held", "note": "x"},
                {"slug": "open-real", "verdict": "MAYBE", "note": "normalizes"},
            ],
        })
        res = mod.run({"user": "chuck", "days": 7}, base.FakeJob(), client)
        checks = res["prediction_checks"]
        check("no error", "error" not in res, str(res.get("error")))
        check("invented slug dropped",
              all(c["slug"] != "invented-slug" for c in checks), str(checks))
        check("valid check kept", any(c["slug"] == "open-real" and c["verdict"] == "held"
                                      for c in checks), str(checks))
        check("invalid verdict normalized to unknown",
              any(c["slug"] == "open-real" and c["verdict"] == "unknown" for c in checks),
              str(checks))


# ---------------------------------------------------------------------------
# Digest sections
# ---------------------------------------------------------------------------


def test_digest_sections():
    print("digest: failure mining + preserve list + prediction ledger")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        golden = tmp / "golden.json"
        golden.write_text(json.dumps({"evals": [
            {"id": "f07", "category": "tool_use", "passed": True},
            {"id": "f08", "category": "format", "passed": False},
        ]}))
        os.environ["HARNESS_REFLECTION_GOLDEN_RESULTS"] = str(golden)
        mod = base.load_skill(tmp)
        mem, props, sess = (base.FakeMemoryInterface(), base.FakeProposals(),
                            base.FakeSessions())
        mem.memories = base.make_memories()
        props.open = [
            {"slug": "open-pred", "title": "Open with prediction", "status": "open",
             "created_at": now_iso(2)},
        ]
        base.install_fakes(mod, mem, props, sess, job_rows=base.make_job_rows())
        # The open proposal's file carries a prediction (next-cycle check).
        pdir = tmp / "proposals"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "2026-12-05-open-pred.md").write_text(
            "# Open with prediction\n\n## Prediction (falsifiable — checked next cycle)\n"
            "Job failures for homelab_report drop to zero; measured by traces.\n")
        client = base.FakeClient({
            "supersedes": [], "corrections": [], "lessons": [],
            "proposals": [_proposal("fresh-pred")],
            "prediction_checks": [
                {"slug": "open-pred", "verdict": "failed",
                 "note": "the job failed again this window"},
            ],
        })
        res = mod.run({"user": "chuck", "days": 7}, base.FakeJob(), client)
        check("no error", "error" not in res, str(res.get("error")))
        digest = Path(res["artifact_path"]).read_text()
        check("Failure mining section present", "## Failure mining (P3-1)" in digest)
        check("mined failure row in digest",
              "cause=timeout (confirmed)" in digest and "component=homelab_report" in digest,
              digest[digest.find("## Failure mining"):][:220]
              if "## Failure mining" in digest else "")
        check("Behaviors to preserve section present",
              "## Behaviors to preserve (P3-1)" in digest)
        check("preserve list cites the passing case", "f07" in digest)
        check("failed golden case NOT in preserve list",
              "f08" not in digest.split("## Behaviors to preserve")[1].split("\n## ")[0])
        check("Prediction ledger section present",
              "## Prediction ledger (P3-1" in digest)
        ledger = digest.split("## Prediction ledger")[1].split("\n## ")[0]
        check("ledger shows the verdict from this cycle",
              "failed: the job failed again" in ledger, ledger[:200])
        check("ledger notes new predictions for next cycle",
              "carry predictions" in ledger, ledger[:200])
        # Degraded preserve list: no golden file -> the note, not an empty list.
        os.environ["HARNESS_REFLECTION_GOLDEN_RESULTS"] = str(tmp / "absent.json")
        mod2 = base.load_skill(tmp)
        mem2, props2, sess2 = (base.FakeMemoryInterface(), base.FakeProposals(),
                               base.FakeSessions())
        mem2.memories = base.make_memories()
        base.install_fakes(mod2, mem2, props2, sess2)
        res2 = mod2.run({"user": "chuck", "days": 7}, base.FakeJob(),
                        base.FakeClient({"supersedes": [], "corrections": [],
                                          "lessons": [], "proposals": []}))
        digest2 = Path(res2["artifact_path"]).read_text()
        check("missing golden file -> preserve note (degrade, not fail)",
              "no golden run recorded" in digest2
              and "evals/golden.py run" in digest2)
        check("no failed jobs -> mining note",
              "no failed jobs in the window" in digest2)


# ---------------------------------------------------------------------------
# grep-the-session-store
# ---------------------------------------------------------------------------


def _write_transcript(tmp: Path, user: str, sid: str, turns: list[dict]) -> None:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    d = tmp / "sessions" / user / day
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.jsonl").write_text("\n".join(json.dumps(t) for t in turns))


def test_grep_session_store():
    print("grep-the-session-store: late correction survives budget pressure")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        os.environ["HARNESS_REFLECTION_GREP_FOCUS"] = "1"
        mod = base.load_skill(tmp)
        # 30 filler turns (~600 chars each = 18000 > MAX_SESSION_CHARS=12000)
        # then ONE correction turn. Legacy head-truncation drops it;
        # relevance-ranked selection must keep it.
        turns = [
            {"role": "user", "content": "filler turn %d — talk about the weather and unrelated things" % i
             + " x" * 560}
            for i in range(30)
        ]
        turns.append(
            {"role": "user", "content": "no, that's wrong — use the staging compose, I told you so"})
        _write_transcript(tmp, "chuck", "sess-grep-1", turns)
        excerpts = mod._read_transcript_excerpts("chuck",
                                                 datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                                                 "sess-grep-1")
        joined = " ".join(e["text"] for e in excerpts)
        check("late correction turn is emitted (must-fire)",
              "staging compose" in joined)
        total = sum(len(e["text"]) for e in excerpts)
        check("total budget respected", total <= mod.MAX_SESSION_CHARS, str(total))
        # Chronological order: the emitted turns' positions in the source
        # transcript must be strictly increasing.
        positions = []
        for e in excerpts:
            for idx, src in enumerate(turns):
                if src["content"][:80] == e["text"][:80]:
                    positions.append(idx)
                    break
        check("turns emitted chronologically",
              positions == sorted(positions) and len(positions) == len(excerpts),
              str(positions))
        # Tool turns are still skipped.
        turns2 = [
            {"role": "user", "content": "[tool result] some big output " + "y" * 300},
            {"role": "user", "content": "real question about a failed job"},
        ]
        _write_transcript(tmp, "chuck", "sess-grep-2", turns2)
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ex2 = mod._read_transcript_excerpts("chuck", day, "sess-grep-2")
        check("tool-result turn skipped",
              all(not e["text"].startswith("[tool") for e in ex2), str(ex2)[:120])
        # Missing file -> [].
        check("missing transcript -> []",
              mod._read_transcript_excerpts("chuck", day, "sess-ghost") == [])
        # Legacy mode: head truncation (the correction is dropped).
        os.environ["HARNESS_REFLECTION_GREP_FOCUS"] = "0"
        mod_legacy = base.load_skill(tmp)
        check("legacy switch exists", mod_legacy.GREP_FOCUS_SESSIONS is False)
        ex_legacy = mod_legacy._read_transcript_excerpts("chuck", day, "sess-grep-1")
        joined_legacy = " ".join(e["text"] for e in ex_legacy)
        check("legacy mode keeps head-truncation (correction NOT emitted)",
              "staging compose" not in joined_legacy)
        os.environ["HARNESS_REFLECTION_GREP_FOCUS"] = "1"


def test_score_turn():
    print("grep-the-session-store: turn scoring (must-not-fire on plain turns)")
    with tempfile.TemporaryDirectory() as t:
        mod = base.load_skill(Path(t))
        check("plain user turn scores 0",
              mod._score_turn({"role": "user", "text": "what is the weather"}) == 0)
        check("plain assistant turn scores 0",
              mod._score_turn({"role": "assistant", "text": "here is the summary"}) == 0)
        check("assistant turn with a focus term scores 1",
              mod._score_turn({"role": "assistant", "text": "the job failed"}) == 1)
        check("user correction scores 3",
              mod._score_turn({"role": "user", "text": "no, that's wrong"}) == 3)
        check("user correction + focus term scores 4",
              mod._score_turn({"role": "user", "text": "no, the fix failed"}) == 4)
        check("assistant correction wording scores 0 (marker is user-only)",
              mod._score_turn({"role": "assistant", "text": "I said I would handle it"}) == 0)


# ---------------------------------------------------------------------------
# Full-run integration (degradation paths)
# ---------------------------------------------------------------------------


def test_run_degrades_cleanly():
    print("integration: zero-signal run still completes with the new sections")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = base.load_skill(tmp)
        mem, props, sess = (base.FakeMemoryInterface(), base.FakeProposals(),
                            base.FakeSessions())
        base.install_fakes(mod, mem, props, sess)
        res = mod.run({"user": "chuck", "days": 7}, base.FakeJob(),
                      base.FakeClient(None))
        check("no error", "error" not in res, str(res.get("error")))
        check("prediction_checks defaults to []", res["prediction_checks"] == [])
        digest = Path(res["artifact_path"]).read_text()
        for section in ("## Failure mining (P3-1)",
                        "## Behaviors to preserve (P3-1)",
                        "## Prediction ledger (P3-1"):
            check(f"digest has {section}", section in digest)


def main() -> int:
    tests = [
        test_failure_classification,
        test_failure_component_and_cap,
        test_job_signals_wiring,
        test_preserve_list,
        test_prediction_guardrail,
        test_prediction_file_roundtrip,
        test_prediction_checks_guardrail,
        test_digest_sections,
        test_grep_session_store,
        test_score_turn,
        test_run_degrades_cleanly,
    ]
    for fn in tests:
        fn()
    print()
    print("=" * 60)
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        return 1
    print(f"RESULT: ALL PASS ({PASS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
