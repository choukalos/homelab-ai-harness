#!/usr/bin/env python3
"""Dreaming gap-analysis unit tests — NO live services, NO mem0 required.

Covers (memory_todo M2 / TODO 1):
  - consent choke point (personal/household/medical standing rules,
    fail-closed on unknown scopes + non-personal principals)
  - happy path: gap / duplication / staleness findings on a fixture corpus
  - consent-denied: household withheld (rule unsatisfied) + medical
    always withheld (no standing rule) + personal-refusal path
  - empty corpus: valid outcome (thin_corpus gap, zero errors)
  - duplicate records: supersede-stem pair + token-overlap pair flagged
    (flag-only — nothing is mutated)
  - staleness: 89d (no flag) vs 91d (flag) vs undated (no flag)
  - medical exclusion: metadata-tagged + text-net records never appear
    in findings, denial recorded
  - artifact persistence: JSON + markdown written, 0600, findings +
    withheld scopes present; side_effects=none marker

Run with plain python3 (no pytest, no mem0):
    python3 skills/runner/memory/tests/test_dreaming.py
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import consent, dreaming  # noqa: E402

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


ENV_KEYS = (
    "MEMORY_USER_KEYS", "MEMORY_HOUSEHOLD_ENABLED",
    "MEMORY_STALENESS_FLAG_DAYS", "MEMORY_DREAMER_DUP_THRESHOLD",
    "MEMORY_DREAMER_MAX_MEMORIES",
    "MEMORY_DREAMER_STEM_SIM_FLOOR", "MEMORY_DREAMER_MAX_PAIRS_PER_STEM",
    "MEMORY_DREAMER_MAX_DUP_FINDINGS",
)


def _env_guard():
    return {k: os.environ.get(k) for k in ENV_KEYS}


def _env_restore(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _env_patch(patch: dict):
    """Context manager: apply an env patch for one test block only.

    The pass must read the STANDING RULES from the environment (the same
    source production uses); tests never mutate module state.
    """
    import contextlib

    saved = {k: os.environ.get(k) for k in patch}

    @contextlib.contextmanager
    def _cm():
        try:
            os.environ.update(patch)
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    return _cm()


def _consent_env(household: str = "true"):
    return {
        "MEMORY_USER_KEYS": "chuck=KEY_CHUCK,dylan=KEY_DYLAN,service=SVC",
        "MEMORY_HOUSEHOLD_ENABLED": household,
    }


def _mem(id_, text, source="private", days_old=0, metadata=None, now=None):
    now = now or datetime.now(timezone.utc)
    ts = (now - timedelta(days=days_old)).isoformat()
    return {
        "id": id_, "text": text, "source": source,
        "created_at": ts, "updated_at": ts,
        "metadata": metadata or {},
    }


def _lister(memories):
    """Fake lister mirroring interface.list_memories(user_id, limit)."""
    def _l(user_id, limit=50):
        assert user_id == "chuck", f"lister must be called as the target user, got {user_id}"
        return memories[:limit]
    return _l


# ── Consent choke point ──────────────────────────────────────────────
def test_consent():
    print("consent: standing rules (stub backend, fail-closed):")
    env = _consent_env()
    d = consent.check(consent.SCOPE_PERSONAL, "chuck", env)
    check("personal: enrolled key allowed", d.allowed, d.reason)
    d = consent.check(consent.SCOPE_PERSONAL, "rando", env)
    check("personal: unenrolled key denied", not d.allowed, d.reason)
    d = consent.check(consent.SCOPE_PERSONAL, "service", env)
    check("personal: service principal denied", not d.allowed)
    d = consent.check(consent.SCOPE_HOUSEHOLD, "chuck", env)
    check("household: enabled -> allowed (recorded opt-in switch)", d.allowed, d.reason)
    env2 = _consent_env(household="false")
    d = consent.check(consent.SCOPE_HOUSEHOLD, "chuck", env2)
    check("household: disabled -> denied", not d.allowed, d.reason)
    d = consent.check(consent.SCOPE_MEDICAL, "chuck", env)
    check("medical: NO standing rule -> denied (fail-closed)", not d.allowed, d.reason)
    d = consent.check("nonsense", "chuck", env)
    check("unknown scope -> denied (fail-closed)", not d.allowed)
    check("medical metadata tag detected",
          consent.is_medical_metadata({"kb_medical": "true"})
          and consent.is_medical_metadata({"my_medical_note": "x"})
          and not consent.is_medical_metadata({"source": "chat"}))
    check("medical text net",
          consent.is_medical_text("discussed my blood work results")
          and not consent.is_medical_text("prefers exec-summary-first"))


# ── Happy path ───────────────────────────────────────────────────────
def test_happy_path():
    print("dream pass: happy path (gap + duplication + staleness):")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    memories = [
        _mem("m1", "User prefers executive-summary-first deliverables",
             days_old=10, now=now),
        _mem("m2", "User switched from Mac Studio to Matrix for inference",
             days_old=5, now=now),
        _mem("m3", "User prefers executive-summary-first deliverables in digests",
             days_old=2, now=now),  # near-dup of m1 (token overlap)
        _mem("m4", "Lesson (2026-11-01): job ran 4x in one window -> tighten guard",
             days_old=100, now=now),  # stale + supersede-stem candidate
        _mem("m5", "Lesson (2026-12-01): job ran 5x in one window -> tighten guard",
             days_old=1, now=now),  # newer stem -> supersede pair with m4
    ]
    with _env_patch(_consent_env()), tempfile.TemporaryDirectory() as td:
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(staleness_flag_days=90, dup_threshold=0.85),
            artifact_dir=Path(td), now=now,
        )
    types = rep.counts()
    check("corpus admitted", rep.corpus_size == 5, str(rep.corpus_size))
    check("duplication finding present", types.get("duplication", 0) >= 1, str(types))
    check("staleness finding present", types.get("staleness", 0) >= 1, str(types))
    # m1/m3 token overlap and m4/m5 supersede stem — find both pairs:
    dup_pairs = {tuple(f["evidence"]) for f in rep.findings
                 if f["type"] == dreaming.FINDING_DUPLICATION}
    check("near-dup pair flagged (m1,m3)", ("m1", "m3") in dup_pairs or ("m3", "m1") in dup_pairs,
          str(dup_pairs))
    check("supersede-stem pair flagged (m4,m5)",
          ("m4", "m5") in dup_pairs or ("m5", "m4") in dup_pairs, str(dup_pairs))
    stale = [f for f in rep.findings if f["type"] == dreaming.FINDING_STALENESS]
    check("staleness flag is on the old fact",
          any(f["evidence"] == ["m4"] for f in stale), str(stale))
    check("personal consent satisfied on artifact",
          any(c["scope"] == "personal" and c["allowed"] for c in rep.consents))
    check("no errors", rep.errors == [], str(rep.errors))
    check("side_effects marker", rep.to_dict()["side_effects"] == "none")


# ── Empty corpus ─────────────────────────────────────────────────────
def test_empty_corpus():
    print("dream pass: empty corpus (valid outcome):")
    with _env_patch(_consent_env()), tempfile.TemporaryDirectory() as td:
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister([]),
            cfg=dreaming.DreamConfig(), artifact_dir=Path(td),
        )
        artifact_written = (Path(td) / "chuck").is_dir()
    check("zero corpus", rep.corpus_size == 0)
    check("thin_corpus gap emitted",
          any(f["type"] == dreaming.FINDING_GAP and f["gap"] == "thin_corpus"
              for f in rep.findings))
    check("no duplication/staleness findings",
          rep.counts().get("duplication", 0) == 0
          and rep.counts().get("staleness", 0) == 0)
    check("no errors", rep.errors == [], str(rep.errors))
    check("artifact written", artifact_written)


# ── Consent-denied paths ─────────────────────────────────────────────
def test_consent_denied():
    print("dream pass: consent-denied (fail-closed):")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    memories = [
        _mem("m1", "private fact one", days_old=1, now=now),
        _mem("m2", "private fact two", days_old=1, now=now),
        _mem("m3", "private fact three", days_old=1, now=now),
        _mem("m4", "the family should know the wifi password changed",
             source="household", days_old=1, now=now),
        _mem("m5", "discussion of my blood work results",
             days_old=1, now=now, metadata={"kb_medical": "true"}),
        _mem("m6", "another private fact about coffee", days_old=1, now=now),
    ]
    with _env_patch(_consent_env(household="false")), \
            tempfile.TemporaryDirectory() as td:
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(), artifact_dir=Path(td), now=now,
        )
    check("household + medical withheld from corpus",
          rep.corpus_size == 4, str(rep.corpus_size))
    scopes_withheld = {w["withheld_scope"] for w in rep.withheld}
    check("household denial recorded", "household" in scopes_withheld,
          str(rep.withheld))
    check("medical denial recorded", "medical" in scopes_withheld,
          str(rep.withheld))
    check("consent_denied finding present",
          rep.counts().get("consent_denied", 0) >= 1)
    ids_in_findings = {e for f in rep.findings
                       if f["type"] != dreaming.FINDING_CONSENT_DENIED
                       for e in f.get("evidence", [])}
    check("withheld ids never surface in analysis findings",
          "m4" not in ids_in_findings and "m5" not in ids_in_findings,
          str(ids_in_findings))
    # The household fact, when household IS consented, is admitted but
    # its TEXT is withheld from findings/digest (id/scope only).
    with _env_patch(_consent_env(household="true")), \
            tempfile.TemporaryDirectory() as td:
        rep2 = dreaming.run_dream_pass(
            "chuck",
            lister=_lister([
                _mem("m1", "private fact one", days_old=1, now=now),
                _mem("m2", "private fact two", days_old=1, now=now),
                _mem("m3", "private fact three", days_old=1, now=now),
                _mem("m4", "the family should know the wifi password changed",
                     source="household", days_old=1, now=now),
            ]),
            cfg=dreaming.DreamConfig(), artifact_dir=Path(td), now=now,
        )
    check("household admitted when rule satisfied", rep2.corpus_size == 4)
    digest_txt = dreaming.render_digest(rep2)
    check("household TEXT withheld from digest",
          "wifi password" not in digest_txt)

    # Personal-scope refusal: unenrolled user -> pass refuses outright.
    with _env_patch(_consent_env()), tempfile.TemporaryDirectory() as td:
        rep = dreaming.run_dream_pass(
            "rando", lister=_lister([]),
            cfg=dreaming.DreamConfig(), artifact_dir=Path(td),
        )
    check("unenrolled user: pass refused",
          any(f["type"] == dreaming.FINDING_CONSENT_DENIED
              and "refused" in f["detail"] for f in rep.findings))
    check("unenrolled user: no corpus read", rep.corpus_size == 0)


# ── Staleness boundary ───────────────────────────────────────────────
def test_staleness_boundary():
    print("dream pass: staleness boundary (89d clean / 91d flagged / undated kept):")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    memories = [
        _mem("m1", "fresh private fact about coffee habits", days_old=1, now=now),
        _mem("m2", "second private fact about work projects", days_old=1, now=now),
        _mem("m3", "third private fact about family trips", days_old=1, now=now),
        _mem("m4", "fact untouched eighty nine days", days_old=89, now=now),
        _mem("m5", "fact untouched ninety one days", days_old=91, now=now),
        {"id": "m6", "text": "undated fact", "source": "private",
         "created_at": None, "updated_at": None, "metadata": {}},
    ]
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(staleness_flag_days=90), persist=False, now=now,
        )
    stale_ids = {e for f in rep.findings if f["type"] == dreaming.FINDING_STALENESS
                 for e in f["evidence"]}
    check("89d not flagged", "m4" not in stale_ids, str(stale_ids))
    check("91d flagged", "m5" in stale_ids, str(stale_ids))
    check("undated not flagged", "m6" not in stale_ids, str(stale_ids))


# ── Artifact persistence ─────────────────────────────────────────────
# ── Dedupe tuning (TODO 1 — 2026-12-12: 2038-finding live baseline) ──
def _dup_findings(rep):
    return [f for f in rep.findings if f["type"] == dreaming.FINDING_DUPLICATION]


def test_dedupe_similarity_gate():
    print("dream pass: dedupe tuning — similarity gate on stem signals:")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    # is_supersede's explicit-wording arm fires on ONE phrase ("supersedes
    # the earlier ..."); unbounded it matched every fact in the corpus.
    # With the content-similarity floor these unrelated pairs must NOT be
    # flagged as supersede_stem.
    memories = [
        _mem("m1", "Lesson (2026-11-01): backup job failed twice -> "
                    "supersedes the earlier retry guidance, tighten guard "
                    "and extend the retry window on the storage node",
             days_old=30, now=now),
        _mem("m2", "User prefers executive-summary-first deliverables "
                    "in all written reports", days_old=5, now=now),
        _mem("m3", "User drives a gray Ford F-150 and parks it near the "
                    "side gate on cold mornings", days_old=5, now=now),
        _mem("m4", "Lesson (2026-12-01): backup job failed twice -> "
                    "tighten guard and extend the retry window on the "
                    "storage node", days_old=1, now=now),
    ]
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(), persist=False, now=now,
        )
    dups = _dup_findings(rep)
    stem_pairs = {tuple(f["evidence"]) for f in dups
                  if f.get("signal") == "supersede_stem"}
    check("unrelated facts NOT flagged by supersede wording alone",
          ("m1", "m2") not in stem_pairs and ("m1", "m3") not in stem_pairs
          and ("m2", "m3") not in stem_pairs, str(stem_pairs))
    check("genuine same-stem pair still flagged (m1,m4)",
          ("m1", "m4") in stem_pairs or ("m4", "m1") in stem_pairs,
          str(stem_pairs))
    check("stem findings carry MEASURED similarity (not hardcoded 1.0)",
          all(0.0 < f["similarity"] <= 1.0 for f in dups))
    # TODO 3 (2026-12-12, tier-2 dedupe-gap resolution): stem findings
    # are HARNESS-flavored (the write-time dedupe guard missed the pair)
    # — they must carry the propose-only implication so downstream
    # consumers (synthesis.run_merge) refuse to auto-merge them.
    stem_findings = [f for f in dups if f.get("signal") == "supersede_stem"]
    check("supersede-stem findings are propose-only (harness flavor)",
          all(f.get("propose_only") and f.get("harness_implication")
              for f in stem_findings), str(stem_findings))


def test_dedupe_restatement_gate():
    print("dream pass: dedupe tuning — restatement gate (empty event key):")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    # snapshot_is_restatement's ("", action) key fires on ANY two texts
    # sharing an action verb ("failed"/"fixed") with no component or
    # date — unrelated pairs must NOT be flagged.
    memories = [
        _mem("m1", "the deploy failed overnight and rolled back",
             days_old=2, now=now),
        _mem("m2", "user fixed the sink leak with a new washer",
             days_old=2, now=now),
        _mem("m3", "the backup job failed again and rolled back cleanly",
             days_old=2, now=now),
    ]
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(), persist=False, now=now,
        )
    restatement_pairs = {tuple(f["evidence"])
                         for f in _dup_findings(rep)
                         if f.get("signal") == "snapshot_restatement"}
    check("unrelated action-verb pair NOT flagged as restatement",
          not any(set(p) <= {"m1", "m2"} or set(p) <= {"m2", "m3"}
                  for p in restatement_pairs), str(restatement_pairs))


def test_dedupe_source_aware():
    print("dream pass: write-time dedupe provenance is source-aware:")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    capture = [
        _mem("c1", 'User prefers "blue" hallway lighting', days_old=2, now=now,
             metadata={"source": "litellm_capture", "origin": "inferred"}),
        _mem("c2", 'User prefers "blue" lighting in the hallway', days_old=1, now=now,
             metadata={"source": "litellm_capture", "origin": "inferred"}),
    ]
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(capture), cfg=dreaming.DreamConfig(),
            persist=False, now=now,
        )
    capture_dups = [
        f for f in _dup_findings(rep)
        if f.get("signal") == "snapshot_restatement"
    ]
    check("capture paraphrase remains a duplicate finding", bool(capture_dups),
          str(capture_dups))
    check("capture paraphrase is flag-only, not a policy proposal",
          bool(capture_dups) and all(
              not f.get("propose_only") and "harness_implication" not in f
              for f in capture_dups
          ), str(capture_dups))

    reflection = [
        _mem("r1", "Lesson (2026-11-01): hallway light failed -> replace bulb",
             days_old=30, now=now,
             metadata={"source": "harness_reflection", "origin": "stated"}),
        _mem("r2", "Lesson (2026-12-01): hallway light failed -> replace bulb",
             days_old=1, now=now,
             metadata={"source": "harness_reflection", "origin": "stated"}),
    ]
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(reflection), cfg=dreaming.DreamConfig(),
            persist=False, now=now,
        )
    reflection_dups = [
        f for f in _dup_findings(rep)
        if f.get("signal") == "supersede_stem"
    ]
    check("reflection same-stem pair remains harness-flavored",
          bool(reflection_dups) and all(
              f.get("propose_only") and f.get("harness_implication")
              for f in reflection_dups
          ), str(reflection_dups))

    check("unknown non-lesson provenance is not dedupe-eligible",
          not dreaming._write_time_dedupe_eligible(
              _mem("unknown", "User prefers a quiet room", now=now)))
    check("unknown explicit lesson provenance keeps legacy fallback",
          dreaming._write_time_dedupe_eligible(
              _mem("legacy", "Lesson (2026-12-01): light failed -> replace bulb",
                   now=now)))


def test_dedupe_stem_cap():
    print("dream pass: dedupe tuning — per-stem pair cap:")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    stem = "Lesson (2026-12-{:02d}): nightly sync ran long -> raise timeout"
    memories = [_mem(f"m{i:02d}", stem.format(i), days_old=i, now=now)
                for i in range(1, 9)]  # 8 same-stem lessons -> 28 pairs raw
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(max_pairs_per_stem=3),
            persist=False, now=now,
        )
    stem_dups = [f for f in _dup_findings(rep)
                 if f.get("signal") in ("supersede_stem",
                                        "snapshot_restatement")]
    check("pairs per stem cluster capped at 3 (raw would be 28)",
          len(stem_dups) == 3, str(len(stem_dups)))


def test_dedupe_sanity_ceiling():
    print("dream pass: dedupe tuning — findings-count sanity ceiling:")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    stem = "Lesson (2026-12-{:02d}): nightly sync ran long -> raise timeout"
    memories = [_mem(f"m{i:02d}", stem.format(i), days_old=i, now=now)
                for i in range(1, 11)]  # 10 same-stem -> 45 pairs raw
    with _env_patch(_consent_env()):
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(max_pairs_per_stem=50,
                                     max_dup_findings=10),
            persist=False, now=now,
        )
    dups = _dup_findings(rep)
    real = [f for f in dups if f.get("signal") != "truncation_summary"]
    check("duplication findings truncated at ceiling", len(real) == 10,
          str(len(real)))
    check("truncation summary finding emitted",
          any(f.get("signal") == "truncation_summary" for f in dups))
    trun = [f for f in dups if f.get("signal") == "truncation_summary"]
    check("summary reports the omitted count",
          trun and "35" in trun[0]["detail"],
          trun[0]["detail"] if trun else "")
    check("kept findings are the highest-similarity ones",
          all(f["similarity"] >= real[-1]["similarity"] for f in real))


def test_dedupe_env_knobs():
    print("dream pass: dedupe tuning — env knobs:")
    saved = _env_guard()
    os.environ["MEMORY_DREAMER_STEM_SIM_FLOOR"] = "0.42"
    os.environ["MEMORY_DREAMER_MAX_PAIRS_PER_STEM"] = "7"
    os.environ["MEMORY_DREAMER_MAX_DUP_FINDINGS"] = "33"
    try:
        cfg = dreaming.DreamConfig.from_env()
        check("stem sim floor from env", cfg.stem_similarity_floor == 0.42)
        check("stem pair cap from env", cfg.max_pairs_per_stem == 7)
        check("dup ceiling from env", cfg.max_dup_findings == 33)
    finally:
        _env_restore(saved)


def test_artifact_persistence():
    print("dream pass: artifact persistence (JSON + markdown, private):")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    memories = [
        _mem("m1", "private fact about coffee", days_old=200, now=now),
        _mem("m2", "private fact about work", days_old=200, now=now),
        _mem("m3", "private fact about family", days_old=1, now=now),
    ]
    with _env_patch(_consent_env()), tempfile.TemporaryDirectory() as td:
        rep = dreaming.run_dream_pass(
            "chuck", lister=_lister(memories),
            cfg=dreaming.DreamConfig(staleness_flag_days=90),
            artifact_dir=Path(td), now=now,
        )
        d = Path(td) / "chuck"
        jsons = sorted(d.glob("dream_*.json"))
        mds = sorted(d.glob("dream_*.md"))
        check("json artifact written", len(jsons) == 1, str(jsons))
        check("markdown artifact written", len(mds) == 1, str(mds))
        check("json mode 0600",
              jsons and stat.S_IMODE(jsons[0].stat().st_mode) == 0o600)
        data = json.loads(jsons[0].read_text())
        check("json carries findings", len(data["findings"]) >= 1)
        check("json carries consents", len(data["consents"]) == 3)
        check("json side_effects=none", data["side_effects"] == "none")
        md = mds[0].read_text()
        check("markdown has staleness section", "Staleness" in md)
        check("markdown has no-apply footer", "proposals/" in md)
        check("report counts match artifact", data["counts"] == rep.counts())


def main():
    test_consent()
    test_happy_path()
    test_empty_corpus()
    test_consent_denied()
    test_staleness_boundary()
    test_dedupe_similarity_gate()
    test_dedupe_restatement_gate()
    test_dedupe_source_aware()
    test_dedupe_stem_cap()
    test_dedupe_sanity_ceiling()
    test_dedupe_env_knobs()
    test_artifact_persistence()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
