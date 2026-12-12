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
    test_artifact_persistence()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()
