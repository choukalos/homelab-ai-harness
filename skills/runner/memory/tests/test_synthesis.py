#!/usr/bin/env python3
"""M2 dreamer write-pass gate tests — NO live services, NO mem0 required.

Covers (memory_todo §4 Phase M2 gate):
  - Option C hybrid synthesis: deterministic candidate generation
    (min-observation floor — one-off requests never become preferences),
    injected LLM namer, >=2 evidence refs per write
  - confidence lifecycle boundaries: inferred starts clamped 0.3-0.5,
    rises on re-confirmation, capped 0.9
  - Q7 decay: 59d (no action) / 61d (flag) / 121d (expire) — inferred
    only; stated facts never auto-expire (SQL filter origin='inferred')
  - dedupe MERGE execution (Tier A): keeper choice, tombstone respect,
    per-run cap, supersede link; kill switch
  - episodic summaries (Q2 Option A): inject:false, session back-link,
    idempotency
  - weekly sub-pass: supersede-chain repair links supersedes_id +
    status=superseded; contradiction sweep is flag-only
  - hard rules in code: tombstone resurrection refused (incl. fail-closed
    when the record index is down), quoted-text rejection, hypothetical
    rejection, assistant-source rejection, no-evidence refusal
  - family keys only: agent/service keys + non-family users refused
  - versioned prompt files exist in the skill dir with version markers
  - Tier B writes appear in the digest with evidence + revert path

Run with plain python3 (no pytest, no mem0, no MySQL):
    python3 skills/runner/memory/tests/test_synthesis.py
"""
from __future__ import annotations

import os
import sys
# P1-4 hermeticity: keep the uniform tier log out of the production sink
# (memory.tierlog reads MEMORY_TIER_LOG at call time; the host must never
# accumulate test entries in /home/chuck/data/user-model/tier_log.jsonl).
import tempfile as _tierlog_tmp  # noqa: E402
os.environ.setdefault(
    "MEMORY_TIER_LOG",
    os.path.join(_tierlog_tmp.mkdtemp(prefix="tierlog-test-"),
                 "tier_log.jsonl"))

import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REPO_ROOT = os.path.abspath(os.path.join(RUNNER_ROOT, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import interface, records, synthesis  # noqa: E402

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
    "MEMORY_DREAMER_FAMILY_KEYS", "MEMORY_DREAMER_SYNTHESIS_ENABLED",
    "MEMORY_DREAMER_EPISODIC_ENABLED", "MEMORY_DREAMER_MERGE_ENABLED",
    "MEMORY_DREAMER_MIN_OBSERVATIONS", "MEMORY_DREAMER_INIT_CONFIDENCE",
    "MEMORY_DREAMER_CONFIDENCE_CAP", "MEMORY_DREAMER_DECAY_FLAG_DAYS",
    "MEMORY_DREAMER_DECAY_EXPIRE_DAYS", "MEMORY_DREAMER_MAX_MERGES",
    "MEMORY_DREAMER_MERGE_HARNESS",
    "MEMORY_DREAMER_MAX_WRITES", "MEMORY_ENABLED",
    "MEMORY_RECORDS_ENABLED", "MEMORY_WRITEBACK_ENABLED",
    "MEMORY_DREAMER_ARTIFACT_DIR",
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
    import contextlib

    @contextlib.contextmanager
    def _cm():
        saved = _env_guard()
        os.environ.update(patch)
        try:
            yield
        finally:
            _env_restore(saved)
            interface._reset_singleton()

    return _cm()


def _consent_env():
    return {
        "MEMORY_USER_KEYS": "chuck=KEY_CHUCK,dylan=KEY_DYLAN,service=SVC",
        "MEMORY_HOUSEHOLD_ENABLED": "true",
    }


def _mem(id_, text, source="private", days_old=0, metadata=None, now=None):
    now = now or datetime.now(timezone.utc)
    ts = (now - timedelta(days=days_old)).isoformat()
    return {
        "id": id_, "text": text, "source": source,
        "metadata": metadata or {},
        "created_at": ts, "updated_at": ts,
    }


# ── Fake MySQL (same shape as test_records.py) ───────────────────────
class FakeCursor:
    def __init__(self, log, responses=None):
        self._log = log
        self._responses = responses or {}
        self.rowcount = 1
        self.description = None
        self._last = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self._log.append((" ".join(sql.split()), params))
        key = next((k for k in self._responses if k in sql), None)
        self._last = self._responses.get(key) if key else None
        # Row-dict mapping: expose column names when the canned response
        # is a list of dicts (fetch_records zips cur.description).
        if isinstance(self._last, list) and self._last and \
                isinstance(self._last[0], dict):
            self.description = [(k,) for k in self._last[0].keys()]
        else:
            self.description = None
        self.rowcount = 1

    def fetchone(self):
        return self._last if isinstance(self._last, tuple) else None

    def fetchall(self):
        return self._last if isinstance(self._last, list) else []


class FakeConn:
    def __init__(self, log, responses=None):
        self._log = log
        self._responses = responses or {}

    def cursor(self):
        return FakeCursor(self._log, self._responses)

    def commit(self):
        pass

    def close(self):
        pass


class FailingConn:
    def __init__(self, *a, **k):
        raise OSError("simulated MySQL down")


def _patch_db(factory, responses=None):
    records.reset_latch()
    if factory is FailingConn:
        records._db_conn = factory
        records._DB_AVAILABLE = False
        return None
    log = []
    records._db_conn = lambda: FakeConn(log, responses)
    records.reset_latch()
    records._DB_AVAILABLE = True
    return log


def _restore_db():
    records.reset_latch()
    import importlib
    importlib.reload(records)


# ── Fake mem0/client for the interface write path ────────────────────
class _FakeMem0:
    def __init__(self, facts=None):
        self.added = []
        self.deleted = []
        self._facts = facts or []

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        self.added.append((messages, user_id, metadata, infer))
        return {"results": [{"id": f"id{len(self.added) - 1}",
                             "memory": str(messages[0]["content"])}]}

    def delete(self, mid):
        self.deleted.append(mid)

    def get_all(self, filters=None, top_k=20):
        uid = (filters or {}).get("user_id")
        return {"results": [dict(f) for f in self._facts
                            if f.get("user_id") == uid]}


class _FakeClient:
    def __init__(self, mem):
        self._mem = mem
        self.cfg = interface.load_config()
        self._pool = ThreadPoolExecutor(max_workers=2)

    def _ensure_client(self):
        return self._mem

    def _with_timeout(self, fn, timeout_s=None):
        return fn()

    def reset(self):
        pass


def _fake_iface_env():
    saved = _env_guard()
    os.environ.update({
        "MEMORY_ENABLED": "true",
        "MEMORY_WRITEBACK_ENABLED": "true",
        "MEMORY_RECORDS_ENABLED": "true",
    })
    return saved


# ── helpers ──────────────────────────────────────────────────────────
_NOW = datetime(2026, 12, 12, 3, 0, 0, tzinfo=timezone.utc)


def _rec_pattern_mems():
    """A recurring pattern: 3 distinct memories, same topic."""
    return [
        _mem("m1", "User prefers dark roast coffee for breakfast",
             metadata={"source": "chat"}),
        _mem("m2", "User prefers dark roast coffee at work",
             metadata={"source": "chat"}),
        _mem("m3", "User prefers dark roast coffee while coding late",
             metadata={"source": "chat"}),
    ]


def _capturing_writer():
    writes = []

    def writer(user_id, text, metadata):
        writes.append((user_id, text, metadata))
        return [f"w{len(writes)}"]

    return writes, writer


# ── tests ────────────────────────────────────────────────────────────
def test_candidate_generation():
    print("synthesis: deterministic candidate generation (Option C stage 1):")
    cfg = synthesis.SynthConfig()
    mems = _rec_pattern_mems()
    cands = synthesis.generate_candidates(mems, cfg)
    check("recurring pattern -> 1 candidate", len(cands) == 1, str(len(cands)))
    check("candidate carries >=2 evidence refs",
          cands and len(cands[0]["evidence"]) >= 2)
    # min-observation floor: one-off requests never become preferences
    one_off = [_mem("x1", "User prefers dark roast coffee over light roast",
                    metadata={"source": "chat"})]
    check("single observation -> no candidate (min-obs floor)",
          not synthesis.generate_candidates(one_off, cfg))
    # quoted / hypothetical / assistant sources never generate candidates
    bad = [
        _mem("q1", '"the dark roast coffee is bitter" he said',
             metadata={"source": "chat"}),
        _mem("q2", '"the dark roast coffee is bitter" she said',
             metadata={"source": "chat"}),
    ]
    check("quoted-text pair -> no candidate",
          not synthesis.generate_candidates(bad, cfg))
    hyp = [
        _mem("h1", "User might want to try dark roast coffee someday",
             metadata={"source": "chat"}),
        _mem("h2", "User might want to try dark roast coffee again",
             metadata={"source": "chat"}),
    ]
    check("hypothetical pair -> no candidate",
          not synthesis.generate_candidates(hyp, cfg))
    assist = [
        _mem("a1", "dark roast coffee recommendation for the user",
             metadata={"source": "assistant"}),
        _mem("a2", "dark roast coffee suggestion output",
             metadata={"source": "assistant"}),
    ]
    check("assistant-source pair -> no candidate",
          not synthesis.generate_candidates(assist, cfg))


def test_synthesis_write_and_lifecycle():
    print("synthesis: Tier B write + confidence lifecycle:")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn)
        try:
            writes, writer = _capturing_writer()
            cfg = synthesis.SynthConfig()
            res = synthesis.run_synthesis(
                "chuck", _rec_pattern_mems(), namer=None, writer=writer,
                cfg=cfg, now=_NOW)
            check("one Tier B write", len(res["written"]) == 1, str(res))
            w = res["written"][0]
            check("write tagged tier B", w["tier"] == "B")
            check("confidence starts in 0.3-0.5 band",
                  0.3 <= w["confidence"] <= 0.5, str(w["confidence"]))
            check("evidence refs >= 2 on the write",
                  len(w["evidence"]) >= 2)
            check("writer got dreamer metadata",
                  writes and writes[0][2].get("origin") == "inferred"
                  and writes[0][2].get("tier") == "B")
            # namer path: LLM names the pre-computed candidate
            def namer(cand, prompt, version):
                return {"name": "dark-roast-preference",
                        "statement": "User strongly prefers dark roast coffee",
                        "scope_tag": "global"}
            writes.clear()
            res2 = synthesis.run_synthesis(
                "chuck", _rec_pattern_mems(), namer=namer, writer=writer,
                cfg=cfg, now=_NOW)
            check("LLM namer names the candidate",
                  res2["written"] and res2["written"][0]["name"]
                  == "dark-roast-preference", str(res2))
            # namer output is NOT trusted blindly: quoted statement refused
            def bad_namer(cand, prompt, version):
                return {"name": "quoted", "statement": '"user said it loudly"',
                        "scope_tag": "global"}
            res3 = synthesis.run_synthesis(
                "chuck", _rec_pattern_mems(), namer=bad_namer,
                writer=writer, cfg=cfg, now=_NOW)
            check("namer quoted-text output rejected",
                  not res3["written"]
                  and any(r.get("reason") == "quoted-text rejection"
                          for r in res3["rejected"]), str(res3))
            # re-confirmation: corpus already holds the synthesized fact
            existing = _mem("m9", "User prefers dark roast coffee",
                            metadata={"source": "dreamer_synthesis",
                                      "confidence": 0.5, "dreamer": True})
            res4 = synthesis.run_synthesis(
                "chuck", _rec_pattern_mems() + [existing], namer=None,
                writer=writer, cfg=cfg, now=_NOW)
            check("re-confirmation bumps confidence (no new write)",
                  not res4["written"] and len(res4["reconfirmed"]) == 1,
                  str(res4))
            conf = res4["reconfirmed"][0]["confidence"]
            check("confidence rose but capped at 0.9",
                  conf <= 0.9 and conf > 0.5, str(conf))
            check("bump_confidence SQL emitted",
                  any("confidence" in sql and "memory_records" in sql
                      for sql, _ in log))
            # cap enforcement at the boundary
            hi = _mem("m8", "User prefers dark roast coffee",
                      metadata={"source": "dreamer_synthesis",
                                "confidence": 0.85, "dreamer": True})
            res5 = synthesis.run_synthesis(
                "chuck", _rec_pattern_mems() + [hi], namer=None,
                writer=writer, cfg=cfg, now=_NOW)
            check("confidence capped at 0.9 on re-confirmation",
                  res5["reconfirmed"]
                  and res5["reconfirmed"][0]["confidence"] == 0.9,
                  str(res5.get("reconfirmed")))
        finally:
            _restore_db()


def test_reconfirmation_statement_form():
    """Regression (proposal tier2-dreamer-synthesis-reconfirmation-fix-
    chuck-20261216): a stored fact in the DETERMINISTIC STATEMENT form
    ("User shows a recurring pattern around: ... (observed Nx)") must
    re-confirm against the same cluster. Pre-fix, containment was
    measured against the raw cluster texts only — the statement
    boilerplate diluted it below 0.6 and the pass re-wrote an identical
    copy every night (live 2026-12-16: four copies, all at initial 0.4
    confidence)."""
    print("synthesis: re-confirmation matches the statement form:")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn)
        try:
            writes, writer = _capturing_writer()
            cfg = synthesis.SynthConfig()
            mems = _rec_pattern_mems()
            # First run: writes the fact (statement form, no namer).
            res1 = synthesis.run_synthesis(
                "chuck", mems, namer=None, writer=writer,
                cfg=cfg, now=_NOW)
            check("first run writes one fact", len(res1["written"]) == 1,
                  str(res1))
            statement = res1["written"][0]["statement"]
            check("statement is the deterministic form",
                  statement.startswith("User shows a recurring pattern"),
                  statement)
            # Second run: the corpus now holds the synthesized fact —
            # the SAME cluster must re-confirm, NOT write a duplicate.
            stored = _mem("m9", statement, metadata={
                "source": "dreamer_synthesis", "confidence": 0.4,
                "dreamer": True})
            res2 = synthesis.run_synthesis(
                "chuck", mems + [stored], namer=None, writer=writer,
                cfg=cfg, now=_NOW)
            check("statement-form fact re-confirms (no new write)",
                  not res2["written"] and len(res2["reconfirmed"]) == 1,
                  str(res2))
            conf = res2["reconfirmed"][0]["confidence"]
            check("confidence bumped above the 0.4 initial",
                  conf > 0.4, str(conf))
            # And a THIRD run still re-confirms (no drift into duplicates).
            stored2 = _mem("m9", statement, metadata={
                "source": "dreamer_synthesis", "confidence": conf,
                "dreamer": True})
            res3 = synthesis.run_synthesis(
                "chuck", mems + [stored2], namer=None, writer=writer,
                cfg=cfg, now=_NOW)
            check("third run re-confirms again",
                  not res3["written"] and len(res3["reconfirmed"]) == 1,
                  str(res3))
        finally:
            _restore_db()


def test_decay_boundaries():
    print("synthesis: Q7 decay boundaries (59/61/121 days):")
    env = dict(_consent_env())
    with _env_patch(env):
        recs = [
            {"memory_id": "d59", "last_confirmed": (_NOW - timedelta(days=59)),
             "created_at": None, "first_observed": None},
            {"memory_id": "d61", "last_confirmed": (_NOW - timedelta(days=61)),
             "created_at": None, "first_observed": None},
            {"memory_id": "d121", "last_confirmed": (_NOW - timedelta(days=121)),
             "created_at": None, "first_observed": None},
        ]
        log = _patch_db(FakeConn, responses={"SELECT memory_id": recs})
        try:
            cfg = synthesis.SynthConfig()
            res = synthesis.run_decay("chuck", cfg=cfg, now=_NOW)
            flagged = {f["memory_id"] for f in res["flagged"]}
            expired = {e["memory_id"] for e in res["expired"]}
            check("59d untouched", "d59" not in flagged | expired)
            check("61d flagged (>= 60d)", flagged == {"d61"}, str(flagged))
            check("121d expired (>= 120d)", expired == {"d121"}, str(expired))
            check("expiry writes status=expired + expires_at",
                  any("status = 'expired'" in sql and "expires_at" in sql
                      for sql, _ in log))
            check("decay query filters origin=inferred (stated never expire)",
                  any("origin = %s" in sql or "origin =" in sql
                      for sql, _ in log if "SELECT" in sql))
        finally:
            _restore_db()


def test_merge_execution():
    print("synthesis: dedupe MERGE execution (Tier A):")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None})  # nothing tombstoned
        try:
            mems = [
                _mem("k1", "homelab backup job failed on 2026-12-01 (disk full)",
                     metadata={"importance": "normal"}, days_old=10),
                _mem("k2", "homelab backup job failed on 2026-12-01 (disk full) "
                           "again", metadata={"importance": "normal"},
                     days_old=2),
            ]
            by_id = {m["id"]: m for m in mems}

            class Rep:
                findings = [{
                    "type": "duplication", "signal": "token_overlap",
                    "similarity": 0.92, "evidence": ["k1", "k2"],
                }]

            deleted = []
            deleter = lambda mid, text=None: deleted.append((mid, text)) or True
            cfg = synthesis.SynthConfig()
            res = synthesis.run_merge(Rep(), "chuck", mems, deleter=deleter,
                                      cfg=cfg)
            check("merge executed", len(res["merged"]) == 1, str(res))
            m = res["merged"][0]
            check("keeper = newer record, loser deleted",
                  m["kept"] == "k2" and m["removed"] == "k1"
                  and deleted and deleted[0][0] == "k1", str(deleted))
            check("delete carried the loser text (tombstone path)",
                  deleted and bool(deleted[0][1]))
            check("supersede link emitted (status=superseded + supersedes_id)",
                  any("status = 'superseded'" in sql and "supersedes_id" in sql
                      for sql, _ in log))
            # tombstone respect
            _patch_db(FakeConn, responses={
                "SELECT 1 FROM memory_tombstones": (1,)})
            deleted.clear()
            res2 = synthesis.run_merge(Rep(), "chuck", mems, deleter=deleter,
                                       cfg=cfg)
            check("tombstoned pair -> merge refused",
                  not res2["merged"] and not deleted, str(res2))
            # evidence must resolve to real memories
            class RepBad:
                findings = [{"type": "duplication", "signal": "token_overlap",
                             "similarity": 0.95, "evidence": ["zz1", "zz2"]}]
            res3 = synthesis.run_merge(RepBad(), "chuck", mems,
                                       deleter=deleter, cfg=cfg)
            check("unresolvable evidence -> skip (no phantom merges)",
                  not res3["merged"]
                  and any("resolve" in s.get("reason", "")
                          for s in res3["skipped"]), str(res3))
            # kill switch
            cfg_off = synthesis.SynthConfig(merge_enabled=False)
            res4 = synthesis.run_merge(Rep(), "chuck", mems, deleter=deleter,
                                       cfg=cfg_off)
            check("merge kill switch -> nothing executed", not res4["merged"])
        finally:
            _restore_db()


def test_merge_harness_gate():
    print("synthesis: harness-implication merge gate (TODO 3 / tier-2):")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None})  # nothing tombstoned
        try:
            mems = [
                _mem("h1", "Lesson (2026-11-01): backup job ran long -> "
                           "raise the timeout", days_old=30),
                _mem("h2", "Lesson (2026-12-01): backup job ran long -> "
                           "raise the timeout", days_old=2),
            ]

            class RepHarness:
                findings = [{
                    "type": "duplication", "signal": "supersede_stem",
                    "similarity": 0.95, "evidence": ["h1", "h2"],
                    "harness_implication": (
                        "write-time dedupe detection (policy.is_supersede) "
                        "missed a stored pair"),
                }]

            deleted = []
            deleter = lambda mid, text=None: deleted.append(mid) or True
            cfg = synthesis.SynthConfig()
            check("default: harness findings NOT merged", not cfg.merge_harness_findings)
            res = synthesis.run_merge(RepHarness(), "chuck", mems,
                                      deleter=deleter, cfg=cfg)
            check("harness-implication finding skipped by default",
                  not res["merged"] and not deleted, str(res))
            check("skip reason points at the propose-only lifecycle",
                  any("propose-only" in s.get("reason", "")
                      for s in res["skipped"]), str(res["skipped"]))
            # explicit human override allows the merge
            cfg_on = synthesis.SynthConfig(merge_harness_findings=True)
            res2 = synthesis.run_merge(RepHarness(), "chuck", mems,
                                       deleter=deleter, cfg=cfg_on)
            check("MEMORY override -> harness finding merges",
                  len(res2["merged"]) == 1 and deleted == ["h1"], str(res2))
            # env knob parsing (default False; true enables)
            with _env_patch({"MEMORY_DREAMER_MERGE_HARNESS": "true"}):
                check("env knob true -> merge_harness_findings on",
                      synthesis.SynthConfig.from_env().merge_harness_findings)
            with _env_patch({"MEMORY_DREAMER_MERGE_HARNESS": ""}):
                check("env knob unset/empty -> default off",
                      not synthesis.SynthConfig.from_env().merge_harness_findings)
            # pure token_overlap (no harness implication) still merges
            class RepOverlap:
                findings = [{"type": "duplication", "signal": "token_overlap",
                             "similarity": 0.92, "evidence": ["h1", "h2"]}]
            deleted.clear()
            res3 = synthesis.run_merge(RepOverlap(), "chuck", mems,
                                       deleter=deleter, cfg=cfg)
            check("token_overlap finding merges (gate is harness-only)",
                  len(res3["merged"]) == 1 and deleted == ["h1"], str(res3))
        finally:
            _restore_db()


def test_episodic_summaries():
    print("synthesis: episodic summaries (Q2 Option A):")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn, responses={"SELECT memory_id": []})
        try:
            writes, writer = _capturing_writer()
            cfg = synthesis.SynthConfig()
            mems = [
                _mem("s1", "fixed the backup job timeout",
                     metadata={"session_id": "sess-42"}),
                _mem("s2", "verified qdrant snapshot restored",
                     metadata={"session_id": "sess-42"}),
                _mem("s3", "closed the disk-full ticket",
                     metadata={"session_id": "sess-42"}),
            ]
            res = synthesis.run_episodic("chuck", mems, writer=writer, cfg=cfg)
            check("one episodic summary written",
                  len(res["written"]) == 1, str(res))
            w = res["written"][0]
            check("session back-link present", w["session_id"] == "sess-42")
            meta = writes[0][2]
            check("inject:false (not injected by default)",
                  meta.get("inject") is False)
            check("type/kind episodic + session_id back-link in metadata",
                  meta.get("kind") == "episodic"
                  and meta.get("session_id") == "sess-42")
            check("evidence refs include session: + memory: refs",
                  any(r.startswith("session:") for r in meta["evidence_refs"])
                  and any(r.startswith("memory:") for r in meta["evidence_refs"]))
            # idempotency: a session already summarized in the corpus is skipped
            done_mem = _mem("s4", "Session summary (sess-42): ...",
                            metadata={"kind": "episodic",
                                      "session_id": "sess-42",
                                      "source": "dreamer_episodic"})
            res2 = synthesis.run_episodic(
                "chuck", list(mems) + [done_mem], writer=writer, cfg=cfg)
            check("already-summarized session skipped (idempotent)",
                  not res2["written"]
                  and any(s.get("reason") == "already summarized"
                          for s in res2["skipped"]), str(res2))
            # too-few group
            res3 = synthesis.run_episodic(
                "chuck", mems[:2], writer=writer, cfg=cfg)
            check("group < 3 memories skipped",
                  not res3["written"]
                  and any(s.get("reason") == "too few memories"
                          for s in res3["skipped"]), str(res3))
        finally:
            _restore_db()


def test_weekly_subpass():
    print("synthesis: weekly contradiction/supersede-repair sub-pass:")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn)
        try:
            mems = [
                _mem("old1", "Lesson (2026-11-01): backup job times out -> "
                             "raise the timeout", days_old=40),
                _mem("new1", "Lesson (2026-12-01): backup job times out -> "
                             "raise the timeout", days_old=5),
            ]
            cfg = synthesis.SynthConfig()
            res = synthesis.run_weekly("chuck", mems, now=_NOW, cfg=cfg)
            check("supersede-chain repair linked",
                  len(res["repairs"]) == 1, str(res))
            r = res["repairs"][0]
            check("older marked superseded, newer is current",
                  r["superseded"] == "old1" and r["current"] == "new1")
            check("mark_superseded SQL emitted",
                  any("status = 'superseded'" in sql for sql, _ in log))
            # contradiction sweep is flag-only
            cm = [
                _mem("c1", "the `nginx` proxy no longer serves the tls "
                           "cert on 2026-12-01"),
                _mem("c2", "`nginx` never serves the tls cert on 2026-12-01"),
            ]
            res2 = synthesis.run_weekly("chuck", cm, now=_NOW, cfg=cfg)
            check("contradiction pair flagged (flag-only)",
                  len(res2["contradiction_flags"]) == 1
                  and not res2["repairs"], str(res2))
        finally:
            _restore_db()


def test_hard_rules_write_path():
    print("hard rules: interface.write_dreamer_fact enforcement:")
    saved = _fake_iface_env()
    env = dict(_consent_env())
    with _env_patch({**env, "MEMORY_ENABLED": "true",
                     "MEMORY_WRITEBACK_ENABLED": "true",
                     "MEMORY_RECORDS_ENABLED": "true"}):
        mem = _FakeMem0()
        interface._reset_singleton()
        interface._client = _FakeClient(mem)
        base_meta = {"evidence_refs": ["memory:m1", "memory:m2"],
                     "origin": "inferred", "confidence": 0.4, "tier": "B"}
        # happy path
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None})
        try:
            ids = interface.write_dreamer_fact(
                "chuck", "User strongly prefers dark roast coffee", base_meta)
            check("family-key write succeeds", ids == ["id0"], str(ids))
            check("stored infer=False (deterministic write)",
                  mem.added and mem.added[0][3] is False)
            check("record synced with evidence refs",
                  any("INSERT INTO memory_records" in sql for sql, _ in log))
            # tombstone respect
            _patch_db(FakeConn, responses={
                "SELECT 1 FROM memory_tombstones": (1,)})
            ids2 = interface.write_dreamer_fact(
                "chuck", "User strongly prefers dark roast coffee", base_meta)
            check("tombstoned text refused (never resurrect)", ids2 == [])
            # fail-closed: record index DOWN -> treated as tombstoned
            _patch_db(FailingConn)
            ids3 = interface.write_dreamer_fact(
                "chuck", "brand new fact never seen before", base_meta)
            check("records index down -> write refused (fail-closed)",
                  ids3 == [])
        finally:
            _restore_db()
        # quoted / hypothetical / assistant-source / no-evidence refusals
        _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None})
        try:
            ids4 = interface.write_dreamer_fact(
                "chuck", '"the user said coffee is fine"', base_meta)
            check("quoted-text write refused", ids4 == [])
            ids5 = interface.write_dreamer_fact(
                "chuck", "What if the user prefers tea instead", base_meta)
            check("hypothetical write refused", ids5 == [])
            ids6 = interface.write_dreamer_fact(
                "chuck", "User prefers dark roast coffee",
                {"evidence_refs": ["memory:m1"], "source": "assistant"})
            check("assistant-source write refused", ids6 == [])
            ids7 = interface.write_dreamer_fact(
                "chuck", "User prefers dark roast coffee",
                {"evidence_refs": []})
            check("no-evidence write refused", ids7 == [])
            # family keys only
            ids8 = interface.write_dreamer_fact(
                "service", "User prefers dark roast coffee", base_meta)
            check("service key refused", ids8 == [])
            ids9 = interface.write_dreamer_fact(
                "guestperson", "User prefers dark roast coffee", base_meta)
            check("non-family (guest) key refused", ids9 == [])
            ids10 = interface.write_dreamer_fact(
                "dylan", "User prefers dark roast coffee", base_meta)
            check("dylan (family) allowed", ids10 and ids10[0].startswith("id"),
                  str(ids10))
        finally:
            _restore_db()


def test_orchestrator_gates():
    print("synthesis: orchestrator gates (family keys + consent):")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None, "SELECT memory_id": []})
        try:
            writes, writer = _capturing_writer()
            res = synthesis.run_m2_write_pass(
                "chuck", _rec_pattern_mems(), writer=writer, now=_NOW,
                weekly=False)
            check("chuck pass runs (no errors)", not res["errors"], str(res))
            check("synthesis wrote for chuck",
                  len(res["synthesis"]["written"]) == 1, str(res["synthesis"]))
            res2 = synthesis.run_m2_write_pass(
                "service", _rec_pattern_mems(), writer=writer, now=_NOW)
            check("service key refused at orchestrator",
                  res2["errors"] and not res2["synthesis"], str(res2))
            # consent denied -> empty result
            with _env_patch({"MEMORY_USER_KEYS": "someoneelse=K"}):
                res3 = synthesis.run_m2_write_pass(
                    "chuck", _rec_pattern_mems(), writer=writer, now=_NOW)
                check("unenrolled user -> consent denied (fail-closed)",
                      any("consent denied" in e for e in res3["errors"]),
                      str(res3))
        finally:
            _restore_db()


def test_versioned_prompts():
    print("versioned prompt files in the skill dir:")
    pdir = Path(REPO_ROOT) / "skills" / "memory_dreamer" / "prompts"
    for name in synthesis.PROMPT_FILES:
        p = pdir / name
        check(f"{name} exists", p.is_file())
        if p.is_file():
            text = p.read_text()
            m = synthesis.PROMPT_VERSION_RE.search(text)
            check(f"{name} carries a prompt-version marker",
                  m is not None, text[:60])
    txt, ver = synthesis.load_prompt("dream.md", prompts_dir=pdir)
    check("load_prompt reads the skill-dir file", "Option C" in txt and ver)
    # missing dir -> embedded fallback (non-fatal)
    txt2, ver2 = synthesis.load_prompt("dream.md",
                                       prompts_dir=Path("/nonexistent"))
    check("missing prompt file -> embedded fallback", "RECURRING PATTERN" in txt2)


def test_digest_rendering():
    print("digest: Tier B writes appear with evidence + revert path:")
    env = dict(_consent_env())
    with _env_patch(env):
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None, "SELECT memory_id": []})
        try:
            writes, writer = _capturing_writer()
            res = synthesis.run_m2_write_pass(
                "chuck", _rec_pattern_mems(), writer=writer, now=_NOW,
                weekly=False)
            md = synthesis.render_write_digest("chuck", res, now=_NOW)
            check("digest mentions the Tier B write",
                  "Tier B" in md and "memory:m1" in md)
            check("digest carries a revert path",
                  "revert" in md and "delete_memory" in md)
            check("digest notes autonomy ladder + propose-only boundary",
                  "autonomy ladder" in md and "proposals/" in md)
        finally:
            _restore_db()


def main():
    test_candidate_generation()
    test_synthesis_write_and_lifecycle()
    test_reconfirmation_statement_form()
    test_decay_boundaries()
    test_merge_execution()
    test_merge_harness_gate()
    test_episodic_summaries()
    test_weekly_subpass()
    test_hard_rules_write_path()
    test_orchestrator_gates()
    test_versioned_prompts()
    test_digest_rendering()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()