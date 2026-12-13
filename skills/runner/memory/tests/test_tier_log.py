"""P1-4 autonomy ladder — uniform Tier A/B log tests (standalone host suite).

Run:  python3 skills/runner/memory/tests/test_tier_log.py
(no pytest — host suites are standalone per the task constraints)

Covers:
  1. sink basics: JSONL shape, file modes, validation, evidence cap/dedupe,
     fail-safe (never raises), text-free by construction;
  2. read_recent: user filter, window, newest-first, limit, corrupt lines,
     missing file;
  3. rotation: MAX_LINES cap keeps one generation (.1);
  4. render_digest_lines: counts + entries + empty-window "_none_";
  5. profile hooks: auto_learn bullet_create/bullet_update (Tier A),
     household derivation (Tier C), core_draft (Tier B), unchanged = no
     new entry;
  6. learn_from_turn hooks: fact_write / reflection_write (Tier A) with
     tier_evidence carried, suppressed writes log nothing, shared unit
     helper logs Tier C;
  7. write_dreamer_fact hooks: dreamer_<kind> ops, tier from metadata,
     evidence = ids + evidence_refs, refusals log nothing.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

# Belt-and-braces hermeticity: even a forgotten per-block env must never
# touch the production sink (per-block _Env blocks override this anyway).
os.environ["MEMORY_TIER_LOG"] = os.path.join(
    tempfile.mkdtemp(prefix="tierlog-selftest-"), "tier_log.jsonl")

from memory import interface, profile, tierlog  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name, cond, detail=""):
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


def _tmp_sink(tmp: str) -> str:
    return os.path.join(tmp, "tier_log.jsonl")


def _mem(mid, text, source="chat", metadata=None):
    return {"id": mid, "text": text, "source": source,
            "metadata": metadata or {}}


def _base_env(household="true", keys="chuck=KEY_C,dylan=KEY_D"):
    return {
        "MEMORY_USER_KEYS": keys,
        "MEMORY_HOUSEHOLD_ENABLED": household,
        "MEMORY_PROFILE_ENABLED": "true",
        "MEMORY_PROFILE_DIR": None,  # every test passes an explicit tmp dir
    }


# ---------------------------------------------------------------------------
# Fakes for the interface write paths (test_dedupe/test_synthesis pattern)
# ---------------------------------------------------------------------------
class _FakeMem0:
    def __init__(self):
        self.added = []

    def add(self, messages, user_id=None, metadata=None, infer=True, **kw):
        self.added.append((messages, user_id, metadata, infer))
        return [{"id": "id0", "memory": messages[0]["content"]}]

    def search(self, *a, **kw):
        return []

    def get_all(self, *a, **kw):
        return []

    def update(self, *a, **kw):
        return True


class _FakeClient:
    def __init__(self, mem=None):
        self._mem = mem if mem is not None else _FakeMem0()

    def _ensure_client(self):
        return self._mem

    def _with_timeout(self, fn, timeout_s=None):
        return fn()

    def reset(self):
        pass


IFACE_ENV_KEYS = (
    "MEMORY_ENABLED", "MEMORY_WRITEBACK_ENABLED", "MEMORY_USER_KEYS",
    "MEMORY_RECORDS_ENABLED", "MEMORY_DEDUPE_THRESHOLD",
    "MEMORY_HOUSEHOLD_ENABLED", "MEMORY_TIMEOUT_MS",
    "MEMORY_DREAMER_FAMILY_KEYS",
)


def _guard_iface_env():
    return {k: os.environ.get(k) for k in IFACE_ENV_KEYS}


def _restore_iface_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    interface._reset_singleton()
    interface._client = None


# ---------------------------------------------------------------------------
# 1. sink basics
# ---------------------------------------------------------------------------
def test_sink_basics():
    print("tierlog: sink basics (shape, modes, validation, fail-safe):")
    with tempfile.TemporaryDirectory() as tmp, _Env(
            MEMORY_TIER_LOG=_tmp_sink(tmp)):
        p = Path(tierlog.log_path())
        ok = tierlog.record(
            "chuck", "memory", "fact_write", tier="A",
            evidence=["memory:m1", "memory:m1", "session:s1"],
            revert="review + correct/delete", source="chat",
            agent="harness_reflection", scope="personal",
            now=datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc))
        check("record returns True", ok is True)
        lines = p.read_text().strip().split("\n")
        check("one JSONL line", len(lines) == 1, str(len(lines)))
        e = json.loads(lines[0])
        expected_keys = {"at", "tier", "user", "surface", "operation",
                         "source", "agent", "scope", "evidence", "revert"}
        check("entry keys exact (text-free by construction)",
              set(e.keys()) == expected_keys, str(sorted(e.keys())))
        check("no fact text in the entry (ids/refs only)",
              "dark roast" not in lines[0])
        check("evidence deduped, order kept",
              e["evidence"] == ["memory:m1", "session:s1"], str(e["evidence"]))
        check("timestamp recorded",
              e["at"].startswith("2026-12-13T12:00:00"))
        st = p.stat()
        check("file mode 0600", oct(st.st_mode & 0o777) == "0o600",
              oct(st.st_mode & 0o777))
        check("dir mode 0700",
              oct(p.parent.stat().st_mode & 0o777) == "0o700")
        # Validation: bad tier / surface / missing fields are DROPPED.
        n_before = len(p.read_text().strip().split("\n"))
        check("bad tier rejected",
              tierlog.record("chuck", "memory", "x", tier="D") is False)
        check("bad surface rejected",
              tierlog.record("chuck", "bogus", "x") is False)
        check("missing user rejected",
              tierlog.record("", "memory", "x") is False)
        check("missing operation rejected",
              tierlog.record("chuck", "memory", "") is False)
        after = len(p.read_text().strip().split("\n"))
        check("rejected entries wrote nothing", after == n_before)
        # Evidence cap.
        many = [f"memory:m{i}" for i in range(20)]
        tierlog.record("chuck", "memory", "cap_test", evidence=many)
        cap_entry = json.loads(p.read_text().strip().split("\n")[-1])
        check("evidence capped at MAX_EVIDENCE",
              len(cap_entry["evidence"]) == tierlog.MAX_EVIDENCE,
              str(len(cap_entry["evidence"])))
    # Fail-safe: unwritable sink never raises.
    with tempfile.TemporaryDirectory() as tmp:
        blocker = Path(tmp) / "afile"
        blocker.write_text("not a dir")
        with _Env(MEMORY_TIER_LOG=str(blocker / "sub" / "tier.jsonl")):
            try:
                ok = tierlog.record("chuck", "memory", "fact_write")
                check("unwritable sink: no exception, returns False",
                      ok is False)
            except Exception as exc:  # noqa: BLE001
                check("unwritable sink: no exception, returns False",
                      False, f"raised {exc}")


# ---------------------------------------------------------------------------
# 2. read_recent
# ---------------------------------------------------------------------------
def test_read_recent():
    print("tierlog: read_recent (filters, order, corrupt lines):")
    with tempfile.TemporaryDirectory() as tmp, _Env(
            MEMORY_TIER_LOG=_tmp_sink(tmp)):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        tierlog.record("chuck", "memory", "recent1", now=now)
        tierlog.record("chuck", "memory", "recent2",
                       now=now - timedelta(hours=1))
        tierlog.record("dylan", "memory", "other_user", now=now)
        tierlog.record("chuck", "memory", "too_old",
                       now=now - timedelta(days=8))
        out = tierlog.read_recent("chuck", days=7, now=now)
        ops = [e["operation"] for e in out]
        check("user filter + window", ops == ["recent1", "recent2"],
              str(ops))
        check("newest first", out[0]["operation"] == "recent1")
        out_all = tierlog.read_recent(days=7, now=now)
        check("no user filter -> all users",
              len(out_all) == 3, str(len(out_all)))
        out_lim = tierlog.read_recent("chuck", days=7, now=now, limit=1)
        check("limit respected", len(out_lim) == 1)
        # Corrupt line + missing file degrade silently.
        p = Path(tierlog.log_path())
        with p.open("a") as fh:
            fh.write("not-json{{{\n")
        out2 = tierlog.read_recent("chuck", days=7, now=now)
        check("corrupt line skipped", len(out2) == 2, str(len(out2)))
        os.environ["MEMORY_TIER_LOG"] = os.path.join(tmp, "missing",
                                                     "tier.jsonl")
        check("missing file -> []",
              tierlog.read_recent("chuck", days=7) == [])


# ---------------------------------------------------------------------------
# 3. rotation
# ---------------------------------------------------------------------------
def test_rotation():
    print("tierlog: rotation (cap keeps one generation):")
    with tempfile.TemporaryDirectory() as tmp, _Env(
            MEMORY_TIER_LOG=_tmp_sink(tmp)):
        saved_max = tierlog.MAX_LINES
        tierlog.MAX_LINES = 3
        try:
            for i in range(4):
                tierlog.record("chuck", "memory", f"op{i}")
            p = Path(tierlog.log_path())
            gen = p.with_name(p.name + ".1")
            check("generation file created", gen.is_file())
            check("main file rotated down",
                  len(p.read_text().strip().split("\n")) == 1)
            check("generation holds the capped lines",
                  len(gen.read_text().strip().split("\n")) == 3)
        finally:
            tierlog.MAX_LINES = saved_max


# ---------------------------------------------------------------------------
# 4. digest renderer
# ---------------------------------------------------------------------------
def test_render_digest_lines():
    print("tierlog: render_digest_lines (counts, entries, empty window):")
    with tempfile.TemporaryDirectory() as tmp, _Env(
            MEMORY_TIER_LOG=_tmp_sink(tmp)):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        empty = tierlog.render_digest_lines("chuck", days=7, now=now)
        check("empty window renders explicit _none_",
              any("_none" in ln for ln in empty), str(empty[:3]))
        tierlog.record("chuck", "memory", "fact_write", tier="A",
                       evidence=["memory:m1"], revert="digest review",
                       now=now)
        tierlog.record("chuck", "profile", "bullet_create", tier="A",
                       evidence=["memory:m2"],
                       revert="cli/memory-profile.sh revert chuck x",
                       now=now)
        tierlog.record("chuck", "profile", "core_draft", tier="B",
                       evidence=["profile-bullet:pref-brief"],
                       revert="approve-core chuck communication", now=now)
        tierlog.record("dylan", "memory", "fact_write", now=now)
        lines = tierlog.render_digest_lines("chuck", days=7, now=now)
        text = "\n".join(lines)
        check("header with window count",
              "## Tier A/B auto-write log (3 in window)" in text)
        check("surface counts line", "memory: 1" in text and "profile: 2"
              in text, text[:200])
        check("tier counts line", "Tier A: 2" in text and "Tier B: 1"
              in text)
        check("entry line carries tier + op + evidence",
              "[A]" in text and "fact_write" in text
              and "memory:m1" in text)
        check("revert path rendered",
              "cli/memory-profile.sh revert chuck x" in text)
        check("other user excluded", "other user" not in text
              and "dylan" not in text)


# ---------------------------------------------------------------------------
# 5. profile hooks
# ---------------------------------------------------------------------------
def test_profile_auto_learn_hooks():
    print("profile hooks: auto_learn bullet_create/update + household Tier C:")
    with tempfile.TemporaryDirectory() as tmp, _Env(
            **_base_env(), MEMORY_TIER_LOG=_tmp_sink(tmp)):
        now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        res = profile.auto_learn(
            "chuck",
            [_mem("m1", "user prefers dark roast coffee",
                  metadata={"profile_field": "coffee-pref"})],
            profile_dir=Path(tmp), now=now)
        check("bullet created", res["created"] == ["coffee-pref"], str(res))
        entries = tierlog.read_recent("chuck", days=7)
        check("bullet_create logged Tier A",
              len(entries) == 1 and entries[0]["operation"] == "bullet_create"
              and entries[0]["tier"] == "A", str(entries))
        check("evidence = the source memory id",
              entries[0]["evidence"] == ["memory:m1"])
        check("one-command revert path",
              entries[0]["revert"] == "cli/memory-profile.sh revert chuck "
              "coffee-pref", entries[0]["revert"])
        # Scope provenance = the record's normalized scope tag (the same
        # value auto_learn's change log records; "chat" source -> verbatim).
        check("scope provenance recorded", entries[0]["scope"] == "chat",
              entries[0]["scope"])
        # Stated override -> bullet_update (text changed; +1min so the
        # newest-first ordering is deterministic).
        res2 = profile.auto_learn(
            "chuck",
            [_mem("m2", "user prefers light roast coffee",
                  metadata={"source": "direct_user",
                            "profile_field": "coffee-pref"})],
            profile_dir=Path(tmp), now=now + timedelta(minutes=1))
        check("stated override updated the bullet",
              res2["updated"] == ["coffee-pref"], str(res2))
        entries = tierlog.read_recent("chuck", days=7)
        check("bullet_update logged (newest first)",
              len(entries) == 2
              and entries[0]["operation"] == "bullet_update",
              str([e["operation"] for e in entries]))
        # Identical restatement -> unchanged, NO new tier entry.
        profile.auto_learn(
            "chuck",
            [_mem("m3", "user prefers light roast coffee",
                  metadata={"profile_field": "coffee-pref"})],
            profile_dir=Path(tmp), now=now + timedelta(minutes=2))
        check("unchanged restatement logs nothing new",
              len(tierlog.read_recent("chuck", days=7)) == 2)
        # Household-scope derivation -> Tier C (shared-state audit).
        res3 = profile.auto_learn(
            "chuck",
            [_mem("h1", "the family should know about the weekend plans",
                  source="household")],
            profile_dir=Path(tmp), now=now + timedelta(minutes=3))
        entries = tierlog.read_recent("chuck", days=7)
        check("household derivation logged Tier C (newest first)",
              len(entries) == 3 and entries[0]["tier"] == "C"
              and entries[0]["scope"] == "household",
              str([(e["tier"], e["scope"]) for e in entries]))


def test_profile_core_draft_hook():
    print("profile hooks: draft_core_sections logs Tier B core_draft:")
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    iso = now.isoformat()
    prof = {
        "user_id": "chuck", "version": 1, "updated_at": None,
        "bullets": {
            "pref-brief": {
                "field": "pref-brief", "section": "communication",
                "text": "prefers brief answers", "origin": "stated",
                "kind": "preference", "scope": "personal",
                "domain": "general", "evidence": ["m1"],
                "created_at": iso, "updated_at": iso,
            },
        },
        "core": {}, "history": [],
    }
    with tempfile.TemporaryDirectory() as tmp, _Env(
            MEMORY_TIER_LOG=_tmp_sink(tmp)):
        res = profile.draft_core_sections(prof, now=now)
        check("core section drafted", res["drafted"] == ["communication"],
              str(res))
        entries = tierlog.read_recent("chuck", days=7)
        check("core_draft logged Tier B",
              len(entries) == 1 and entries[0]["operation"] == "core_draft"
              and entries[0]["tier"] == "B", str(entries))
        check("evidence = source bullet keys",
              entries[0]["evidence"] == ["profile-bullet:pref-brief"])
        check("revert path names approve-core",
              "approve-core" in entries[0]["revert"]
              and "chuck" in entries[0]["revert"])
        # Approved sections are never re-drafted -> no duplicate entry.
        prof["core"]["communication"]["status"] = "approved"
        prof["bullets"]["pref-brief"]["text"] = "changed text"
        res2 = profile.draft_core_sections(prof, now=now)
        check("approved section skipped",
              res2["approved_skipped"] == ["communication"], str(res2))
        check("no new tier entry for the skipped draft",
              len(tierlog.read_recent("chuck", days=7)) == 1)


# ---------------------------------------------------------------------------
# 6. learn_from_turn hooks
# ---------------------------------------------------------------------------
def test_learn_from_turn_hooks():
    print("interface hooks: learn_from_turn fact_write/reflection_write:")
    saved = _guard_iface_env()
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_TIER_LOG=_tmp_sink(tmp)):
        try:
            os.environ.update({
                "MEMORY_ENABLED": "true",
                "MEMORY_WRITEBACK_ENABLED": "true",
                "MEMORY_USER_KEYS": "chuck=KEY_C",
                "MEMORY_RECORDS_ENABLED": "false",
                "MEMORY_DEDUPE_THRESHOLD": "0.0",
                "MEMORY_HOUSEHOLD_ENABLED": "false",
                "MEMORY_TIMEOUT_MS": "1500",
            })
            interface._reset_singleton()
            interface._client = _FakeClient()
            # (a) normal chat write -> fact_write Tier A.
            ids = interface.learn_from_turn(
                "chuck",
                [{"role": "user", "content": "user prefers dark roast coffee"}],
                source="chat")
            check("write succeeded", ids == ["id0"], str(ids))
            entries = tierlog.read_recent("chuck", days=7)
            check("fact_write logged Tier A",
                  len(entries) == 1
                  and entries[0]["operation"] == "fact_write"
                  and entries[0]["tier"] == "A", str(entries))
            check("evidence carries the new memory id",
                  entries[0]["evidence"] == ["memory:id0"])
            check("source recorded", entries[0]["source"] == "chat")
            # (b) reflection write with tier_evidence -> reflection_write.
            interface.learn_from_turn(
                "chuck",
                [{"role": "user",
                  "content": "Lesson (2026-12-13): backup job timed out "
                             "-> raise the timeout"}],
                source="harness_reflection", infer=False,
                agent_id="harness_reflection",
                tier_evidence=["session:s1", "job:j2"])
            entries = tierlog.read_recent("chuck", days=7)
            check("reflection_write logged",
                  len(entries) == 2
                  and entries[0]["operation"] == "reflection_write",
                  str([e["operation"] for e in entries]))
            check("tier_evidence carried into the log entry",
                  "session:s1" in entries[0]["evidence"]
                  and "job:j2" in entries[0]["evidence"],
                  str(entries[0]["evidence"]))
            check("new id also in evidence",
                  "memory:id0" in entries[0]["evidence"])
            check("agent recorded",
                  entries[0]["agent"] == "harness_reflection")
            # (c) suppressed write (no user message) logs nothing.
            n = len(tierlog.read_recent("chuck", days=7))
            out = interface.learn_from_turn("chuck", [], source="chat")
            check("empty turn refused", out == [], str(out))
            check("suppressed write logs nothing",
                  len(tierlog.read_recent("chuck", days=7)) == n)
            # (d) shared/household unit helper -> Tier C.
            interface._tierlog_record(
                "chuck", ["x1"], "chat", None, "household", "fact_write",
                shared=True)
            entries = tierlog.read_recent("chuck", days=7, limit=1)
            check("shared write logged Tier C",
                  entries[0]["tier"] == "C"
                  and entries[0]["scope"] == "household",
                  str(entries[0]))
        finally:
            _restore_iface_env(saved)


# ---------------------------------------------------------------------------
# 7. write_dreamer_fact hooks
# ---------------------------------------------------------------------------
def test_write_dreamer_fact_hooks():
    print("interface hooks: write_dreamer_fact dreamer_<kind> logging:")
    saved = _guard_iface_env()
    with tempfile.TemporaryDirectory() as tmp, _Env(MEMORY_TIER_LOG=_tmp_sink(tmp)):
        try:
            os.environ.update({
                "MEMORY_ENABLED": "true",
                "MEMORY_WRITEBACK_ENABLED": "true",
                "MEMORY_USER_KEYS": "chuck=KEY_C",
                "MEMORY_RECORDS_ENABLED": "false",
                "MEMORY_DREAMER_FAMILY_KEYS": "chuck",
            })
            interface._reset_singleton()
            interface._client = _FakeClient()
            orig_ts = interface._records.is_tombstoned
            interface._records.is_tombstoned = lambda *a, **k: False
            try:
                # (a) happy path: kind=episodic, tier B from metadata.
                ids = interface.write_dreamer_fact(
                    "chuck", "User prefers a 6am standup summary",
                    {"evidence_refs": ["memory:m1", "session:s1"],
                     "tier": "B", "kind": "episodic"})
                check("dreamer write succeeded", ids == ["id0"], str(ids))
                entries = tierlog.read_recent("chuck", days=7)
                check("dreamer_episodic logged",
                      len(entries) == 1
                      and entries[0]["operation"] == "dreamer_episodic",
                      str(entries))
                check("tier B from metadata", entries[0]["tier"] == "B")
                check("evidence = ids + evidence_refs",
                      entries[0]["evidence"] == ["memory:id0", "memory:m1",
                                                 "session:s1"],
                      str(entries[0]["evidence"]))
                check("agent memory_dreamer",
                      entries[0]["agent"] == "memory_dreamer")
                check("revert path names the digest",
                      "memory_review" in entries[0]["revert"])
                # (b) default tier A, no kind -> dreamer_write.
                interface.write_dreamer_fact(
                    "chuck", "User tracks deployments on fridays",
                    {"evidence_refs": ["memory:m2"]})
                entries = tierlog.read_recent("chuck", days=7, limit=1)
                check("default tier A dreamer_write",
                      entries[0]["operation"] == "dreamer_write"
                      and entries[0]["tier"] == "A",
                      str((entries[0]["operation"], entries[0]["tier"])))
                # (c) refusal (no evidence_refs) logs nothing.
                n = len(tierlog.read_recent("chuck", days=7))
                ids2 = interface.write_dreamer_fact("chuck",
                                                    "no evidence write", {})
                check("no-evidence write refused", ids2 == [], str(ids2))
                check("refusal logs nothing",
                      len(tierlog.read_recent("chuck", days=7)) == n)
            finally:
                interface._records.is_tombstoned = orig_ts
        finally:
            _restore_iface_env(saved)


def main():
    test_sink_basics()
    test_read_recent()
    test_rotation()
    test_render_digest_lines()
    test_profile_auto_learn_hooks()
    test_profile_core_draft_hook()
    test_learn_from_turn_hooks()
    test_write_dreamer_fact_hooks()
    print(f"\nRESULT: {PASS} passed, {FAIL} failed")
    if FAILURES:
        print("Failures:")
        for f in FAILURES:
            print(f"  - {f}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
