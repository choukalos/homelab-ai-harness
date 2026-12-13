#!/usr/bin/env python3
"""M1 structured record layer unit tests — NO live services required.

Covers (memory_todo §4 Phase M1 gate):
  - classify(): lesson/episodic/preference typing, scope tags, origin +
    the Q7 confidence lifecycle (stated 0.9 / inferred 0.4)
  - record sync: upsert_record SQL shape + params; sync_add non-fatal on
    DB failure (fake conn that raises — the write must degrade, never
    propagate)
  - write-path integration: learn_from_turn still returns ids when the
    records index is DOWN (fake mem0 + failing _db_conn); update_memory
    touches the record; delete_memory tombstones; forget_matching writes
    the text-hash tombstone; delete_user_memories bulk-tombstones
  - tombstones: mark_deleted writes status=deleted + text hash;
    is_tombstoned match/miss; is_tombstoned FAIL-CLOSED when the DB is
    unreachable (a forgotten fact must never be silently resurrectable)
  - backfill: supersede_links grouping (stem + date chain, no self-
    links, non-lessons excluded); upsert idempotency (same memory_id
    twice -> one row, lifecycle fields first-write-wins)

Run with plain python3 (no pytest, no MySQL, no mem0):
    python3 skills/runner/memory/tests/test_records.py
"""
from __future__ import annotations

import json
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

from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import interface, policy, records  # noqa: E402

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


# ── Fake MySQL (records SQL capture + canned responses) ──────────────
class FakeCursor:
    def __init__(self, log, responses=None):
        self._log = log
        self._responses = responses or {}
        self.rowcount = 0
        self._last = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self._log.append((" ".join(sql.split()), params))
        key = next((k for k in self._responses if k in sql), None)
        self._last = self._responses.get(key) if key else None
        self.rowcount = 1 if self._last is None or self._last == "ok" else 0

    def fetchone(self):
        return self._last if isinstance(self._last, tuple) else None

    def fetchall(self):
        return self._last if isinstance(self._last, list) else []


class FakeConn:
    def __init__(self, log, responses=None):
        self._log = log
        self._responses = responses or {}
        self.committed = 0

    def cursor(self):
        return FakeCursor(self._log, self._responses)

    def commit(self):
        self.committed += 1

    def close(self):
        pass


class FailingConn:
    def __init__(self, *a, **k):
        raise OSError("simulated MySQL down")


def _patch_db(factory, responses=None):
    """Point records._db_conn at a fake; reset the degraded latch."""
    records.reset_latch()
    if factory is FailingConn:
        records._db_conn = factory
        records._DB_AVAILABLE = False
    else:
        log = []
        records._db_conn = lambda: FakeConn(log, responses)
        records.reset_latch()
        records._DB_AVAILABLE = True
    return log if factory is not FailingConn else None


def _restore_db():
    records.reset_latch()
    # restore the real lazy connector
    import importlib
    importlib.reload(records)


# ── classify() ────────────────────────────────────────────────────────
def test_classify():
    print("records.classify():")
    c = records.classify("Lesson (2026-12-01): job ran long -> raise timeout")
    check("Lesson prefix -> type=lesson", c["type"] == "lesson", str(c))
    check("default origin=stated, confidence 0.9",
          c["origin"] == "stated" and c["confidence"] == 0.9, str(c))
    c = records.classify("User prefers exec summaries",
                         {"source": "harness_reflection"})
    check("harness_reflection -> lesson", c["type"] == "lesson", str(c))
    c = records.classify("User prefers exec summaries", infer=True)
    check("infer=True -> origin=inferred, confidence 0.4",
          c["origin"] == "inferred" and c["confidence"] == 0.4, str(c))
    c = records.classify("fact", {"space": "household"})
    check("space tag -> scope_tag=domain", c["scope_tag"] == "domain", str(c))
    c = records.classify("fact", {"project": "mcp_roadtrip"})
    check("project tag -> scope_tag=project", c["scope_tag"] == "project", str(c))
    c = records.classify("fact")
    check("plain fact -> global/preference",
          c["scope_tag"] == "global" and c["type"] == "preference", str(c))
    c = records.classify("fact", {"importance": "BOGUS"})
    check("bad importance normalized", c["importance"] == "normal", str(c))


# ── upsert / sync_add ─────────────────────────────────────────────────
def test_upsert_and_nofatal():
    print("records.upsert_record / sync_add (fake DB):")
    log = _patch_db(FakeConn)
    ok = records.upsert_record({
        "memory_id": "m1", "user_id": "chuck",
        "text": "Lesson (2026-12-01): x -> y", "metadata": {},
    })
    check("upsert ok", ok is True)
    check("INSERT ... ON DUPLICATE KEY UPDATE emitted",
          log and log[0][0].startswith("INSERT INTO memory_records")
          and "ON DUPLICATE KEY UPDATE" in log[0][0], log[0][0][:80] if log else "")
    params = log[0][1]
    check("params carry id/user/type",
          params[0] == "m1" and params[1] == "chuck" and params[2] == "lesson",
          str(params[:3]))
    check("lifecycle status defaults active", params[7] == "active", str(params[7:9]))

    ok2 = records.upsert_record({"memory_id": "", "user_id": "chuck"})
    check("empty id refused (no SQL)", ok2 is False and len(log) == 1)

    # DB down -> sync_add degrades, never raises
    _patch_db(FailingConn)
    try:
        ok3 = records.sync_add("m2", "chuck", "some fact")
        check("sync_add on DB-down returns False (no raise)", ok3 is False)
    except Exception as e:  # noqa: BLE001
        check("sync_add on DB-down returns False (no raise)", False, repr(e))
    _restore_db()


# ── tombstones ────────────────────────────────────────────────────────
def test_tombstones():
    print("records tombstones:")
    log = _patch_db(FakeConn)
    ok = records.mark_deleted("m9", text="the forgotten fact", user_id="chuck")
    check("mark_deleted ok", ok is True)
    check("status=deleted UPDATE emitted",
          any("status = 'deleted'" in sql for sql, _ in log), str(log[:1]))
    check("text-hash tombstone row emitted",
          any("memory_tombstones" in sql for sql, _ in log))
    h = [p for sql, p in log if "memory_tombstones" in sql][0][2]
    check("hash is sha256 of text (not the text)",
          h == records.text_hash("the forgotten fact") and len(h) == 64)

    # is_tombstoned: match via canned fetchone
    _patch_db(FakeConn, responses={"SELECT 1 FROM memory_tombstones": (1,)})
    check("is_tombstoned hit -> True", records.is_tombstoned("x") is True)
    _patch_db(FakeConn, responses={"SELECT 1 FROM memory_tombstones": None})
    check("is_tombstoned miss -> False", records.is_tombstoned("x") is False)
    # FAIL-CLOSED: DB down must report tombstoned (never resurrect)
    _patch_db(FailingConn)
    check("is_tombstoned DB-down -> True (fail-closed)",
          records.is_tombstoned("x") is True)
    _restore_db()


# ── interface write-path integration ─────────────────────────────────
class _FakeMem0:
    """Minimal mem0 fake mirroring the test_unit.py pattern."""

    def __init__(self, facts=None):
        self.added = []
        self.updates = []
        self.deleted = []
        self.deleted_all = []
        self._facts = facts or []

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        self.added.append((messages, user_id, metadata))
        return {"results": [{"id": f"id{n}", "memory": str(m["content"])}
                            for n, m in enumerate(messages) if m["role"] == "user"]}

    def update(self, mid, text):
        self.updates.append((mid, text))

    def delete(self, mid):
        self.deleted.append(mid)

    def delete_all(self, user_id=None):
        self.deleted_all.append(user_id)

    def get_all(self, filters=None, top_k=20):
        uid = (filters or {}).get("user_id")
        return {"results": [dict(f) for f in self._facts if f.get("user_id") == uid]}

    def search(self, *a, **k):
        return []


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


def _fake_env():
    saved = {k: os.environ.get(k) for k in (
        "MEMORY_ENABLED", "MEMORY_RECORDS_ENABLED", "MEMORY_WRITEBACK_ENABLED")}
    os.environ["MEMORY_ENABLED"] = "true"
    os.environ["MEMORY_WRITEBACK_ENABLED"] = "true"
    os.environ["MEMORY_RECORDS_ENABLED"] = "true"
    return saved


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    interface._reset_singleton()


def test_interface_sync():
    print("interface write-path sync (fake mem0 + fake DB):")
    saved = _fake_env()
    log = _patch_db(FakeConn)
    try:
        mem = _FakeMem0()
        interface._reset_singleton()
        interface._client = _FakeClient(mem)
        ids = interface.learn_from_turn(
            "chuck", [{"role": "user", "content": "User likes dark roast coffee"}],
            source="chat", run_id="turn1")
        check("learn returns ids", ids == ["id0"], str(ids))
        check("record synced for the stored fact",
              any("INSERT INTO memory_records" in sql for sql, _ in log))
        ins_params = [p for sql, p in log if "INSERT INTO memory_records" in sql][0]
        check("sync params: id + write scope + fact text",
              ins_params[0] == "id0" and ins_params[1] == "chuck", str(ins_params[:2]))

        # update_memory touches the record
        log.clear()
        ok = interface.update_memory("id0", "User likes light roast coffee")
        check("update ok", ok is True)
        check("record touched (last_confirmed bump)",
              any("last_confirmed" in sql for sql, _ in log), str(log[:1]))

        # delete_memory tombstones (no text on this path)
        log.clear()
        ok = interface.delete_memory("id0")
        check("delete ok", ok is True)
        check("delete tombstones the record",
              any("status = 'deleted'" in sql for sql, _ in log))
        check("no text-hash tombstone without text",
              not any("memory_tombstones" in sql for sql, _ in log))

        # forget_matching: text known -> hash tombstone
        log.clear()

        class _SearchMem(_FakeMem0):
            def search(self, *a, **k):
                return {"results": [{"id": "fh1",
                                     "memory": "the forgotten wifi password",
                                     "score": 0.99, "metadata": {}}]}

        smem = _SearchMem()
        interface._reset_singleton()
        interface._client = _FakeClient(smem)
        deleted = interface.forget_matching("chuck", "wifi password")
        check("forget deleted the hit", [d["id"] for d in deleted] == ["fh1"],
              str(deleted))
        check("forget wrote text-hash tombstone",
              any("memory_tombstones" in sql for sql, _ in log))

        # delete_user_memories bulk-tombstones
        log.clear()
        n = interface.delete_user_memories("chuck")
        check("delete_user ran", n == 0)
        check("bulk tombstone emitted",
              any("status = 'deleted'" in sql and "user_id" in sql
                  for sql, _ in log), str(log[:2]))
    finally:
        _restore_env(saved)
        _restore_db()


def test_interface_sync_db_down():
    print("interface sync with the records index DOWN (writes must survive):")
    saved = _fake_env()
    _patch_db(FailingConn)
    try:
        mem = _FakeMem0()
        interface._reset_singleton()
        interface._client = _FakeClient(mem)
        ids = interface.learn_from_turn(
            "chuck", [{"role": "user", "content": "User prefers tea over coffee"}],
            source="chat")
        check("learn_from_turn still returns ids with records DB down",
              ids == ["id0"], str(ids))
        ok = interface.update_memory("id0", "newer text")
        check("update_memory still ok with records DB down", ok is True)
        ok = interface.delete_memory("id0")
        check("delete_memory still ok with records DB down", ok is True)
    finally:
        _restore_env(saved)
        _restore_db()


def test_records_disabled():
    print("MEMORY_RECORDS_ENABLED=false -> no sync SQL at all:")
    saved = _fake_env()
    os.environ["MEMORY_RECORDS_ENABLED"] = "false"
    log = _patch_db(FakeConn)
    try:
        mem = _FakeMem0()
        interface._reset_singleton()
        interface._client = _FakeClient(mem)
        ids = interface.learn_from_turn(
            "chuck", [{"role": "user", "content": "User likes jazz"}],
            source="chat")
        check("learn ok with records disabled", ids == ["id0"], str(ids))
        check("no records SQL emitted",
              not any("memory_records" in sql for sql, _ in log), str(log[:1]))
    finally:
        _restore_env(saved)
        _restore_db()


# ── backfill helpers ──────────────────────────────────────────────────
def test_backfill_links():
    print("backfill supersede_links (imported from scripts/):")
    sys.path.insert(0, os.path.join(RUNNER_ROOT, "..", "..", "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "backfill_memory_records",
        os.path.join(RUNNER_ROOT, "..", "..", "scripts",
                     "backfill-memory-records.py"))
    bf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bf)

    memories = [
        {"id": "a", "text": "Lesson (2026-11-01): sync ran long -> raise timeout"},
        {"id": "b", "text": "Lesson (2026-12-01): sync ran long -> raise timeout"},
        {"id": "c", "text": "Lesson (2026-11-15): other lesson -> do thing"},
        {"id": "d", "text": "User likes coffee"},  # non-lesson: never links
    ]
    links = bf.supersede_links(memories)
    check("newer same-stem lesson links to older", links.get("b") == "a", str(links))
    check("single-member stem: no link", "c" not in links)
    check("non-lesson excluded", "d" not in links and "a" not in links)

    # idempotent upsert shape: same memory_id twice -> second upsert keeps
    # status/lifecycle first-write-wins (no status column in the UPDATE set)
    log = _patch_db(FakeConn)
    try:
        rec = {"memory_id": "x1", "user_id": "chuck", "text": "fact one"}
        records.upsert_record(rec)
        records.upsert_record(rec)
        updates = [sql for sql, _ in log if "INSERT INTO memory_records" in sql]
        check("re-upsert uses ON DUPLICATE (idempotent, one row)",
              len(updates) == 2 and all("ON DUPLICATE KEY UPDATE" in u
                                        for u in updates))
        upd_set = updates[0].split("ON DUPLICATE KEY UPDATE", 1)[1]
        check("duplicate branch does NOT reset status/supersedes/created",
              "status" not in upd_set and "supersedes_id" not in upd_set
              and "created_at" not in upd_set, upd_set.strip()[:120])
    finally:
        _restore_db()


def main():
    test_classify()
    test_upsert_and_nofatal()
    test_tombstones()
    test_interface_sync()
    test_interface_sync_db_down()
    test_records_disabled()
    test_backfill_links()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()