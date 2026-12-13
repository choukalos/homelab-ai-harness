#!/usr/bin/env python3
"""M6 project-memory layer unit tests (memory_todo §4 Phase M6 / G6).

Covers (all pure/host-side; no MySQL, no mem0, no live services):
  - week_key: ISO year-week idempotency key
  - build_summary: deterministic text + evidence refs + counts from a
    fixture evidence bundle (kanban / sessions / git); kanban-unavailable
    note; empty evidence -> empty sections
  - run_project_pass gates: family keys only (service/guest refused),
    personal standing consent (unenrolled refused), disabled kill switch
  - run_project_pass happy path: writes via the injected writer with
    kind=project metadata + evidence refs; sidecar persisted (0600)
  - IDEMPOTENCY: a second run in the same week is skipped via the
    sidecar; with no sidecar, the record-layer week:<key> ref skips it
  - no-evidence week: valid no-op that never overwrites a prior summary
  - latest_summary: fresh + relevant renders; stale (> max_age_days),
    irrelevant query, missing/corrupt sidecar -> ""
  - interface._project_layer: consent gating (service/unknown/guest/
    unenrolled never render) + happy path through the sidecar
  - write_dreamer_fact kind=project -> record type=project,
    scope_tag=project (fake MySQL capture)

Run with plain python3 (no pytest, no MySQL, no mem0):
    python3 skills/runner/memory/tests/test_projects.py
"""
from __future__ import annotations

import json
import os
import stat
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

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import consent, interface, projects, records  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS: {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  FAIL: {name}" + (f" — {detail}" if detail else ""))


ENV_KEYS = (
    "MEMORY_USER_KEYS", "MEMORY_HOUSEHOLD_ENABLED",
    "MEMORY_DREAMER_FAMILY_KEYS", "MEMORY_ENABLED",
    "MEMORY_WRITEBACK_ENABLED", "MEMORY_RECORDS_ENABLED",
    "MEMORY_PROJECTS_ENABLED", "MEMORY_PROJECTS_DIR",
    "MEMORY_PROJECTS_WINDOW_DAYS", "MEMORY_PROJECTS_MAX_AGE_DAYS",
    "MEMORY_PROFILE_DIR",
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


# ── Fake MySQL (records SQL capture; same pattern as test_synthesis) ──
class FakeCursor:
    def __init__(self, log, responses=None):
        self._log = log
        self._responses = responses or {}
        self.rowcount = 0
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


# ── Fake mem0/client for the write_dreamer_fact path ─────────────────
class _FakeMem0:
    def __init__(self):
        self.added = []

    def add(self, messages, user_id=None, metadata=None, infer=True, prompt=None):
        self.added.append((messages, user_id, metadata, infer))
        return {"results": [{"id": f"id{len(self.added) - 1}",
                             "memory": str(messages[0]["content"])}]}


class _FakeClient:
    def __init__(self, mem):
        self._mem = mem

    def _ensure_client(self):
        return self._mem

    def _with_timeout(self, fn, timeout_s=None, **kw):
        return fn()

    def reset(self):
        pass


# ── fixtures ─────────────────────────────────────────────────────────
_NOW = datetime(2026, 12, 13, 5, 0, 0, tzinfo=timezone.utc)  # a Sunday
EVIDENCE = {
    "kanban": [
        {"id": "42", "state": "in_progress", "state_changed_at": "",
         "owner": "chuck", "resolution": ""},
        {"id": "43", "state": "done", "state_changed_at": "",
         "owner": "chuck", "resolution": "shipped"},
    ],
    "sessions": [
        {"session_id": "sess-a", "day": "2026-12-11"},
        {"session_id": "sess-b", "day": "2026-12-12"},
    ],
    "git": [
        {"sha": "abc123def456", "date": "2026-12-12",
         "subject": "memory: project records + weekly summaries"},
    ],
}


def _capturing_writer():
    writes = []

    def writer(user_id, text, metadata):
        writes.append((user_id, text, metadata))
        return [f"w{len(writes)}"]

    return writes, writer


def _mk_cfg(tmp: str, **kw) -> projects.ProjectConfig:
    base = dict(enabled=True, window_days=7, max_age_days=21,
                git_repo="/nonexistent", projects_dir=tmp,
                family_keys=("chuck", "dylan"))
    base.update(kw)
    return projects.ProjectConfig(**base)


# ── tests ────────────────────────────────────────────────────────────
def test_week_key():
    print("projects: week_key (ISO year-week):")
    check("2026-12-13 is 2026-W50",
          projects.week_key(datetime(2026, 12, 13, tzinfo=timezone.utc))
          == "2026-W50")
    check("year boundary handled",
          projects.week_key(datetime(2027, 1, 4, tzinfo=timezone.utc))
          in ("2027-W01", "2026-W53"))


def test_build_summary():
    print("projects: build_summary (deterministic, evidence refs):")
    text, refs, counts = projects.build_summary("chuck", EVIDENCE, _NOW)
    check("mentions the week key", "2026-W50" in text)
    check("counts kanban/sessions/git",
          counts == {"kanban": 2, "sessions": 2, "git": 1}, str(counts))
    check("kanban refs present", "kanban:42" in refs and "kanban:43" in refs)
    check("session refs present",
          "session:sess-a" in refs and "session:sess-b" in refs)
    check("git ref present", "git:abc123def456" in refs)
    check("week ref first", refs[0] == "week:2026-W50")
    check("deterministic (same input -> same output)",
          projects.build_summary("chuck", EVIDENCE, _NOW)[:2]
          == (text, refs))
    # kanban unavailable -> explicit note, no invented refs
    text2, refs2, counts2 = projects.build_summary(
        "chuck", {"kanban": None, "sessions": [], "git": []}, _NOW)
    check("kanban-unavailable noted", "unavailable" in text2)
    check("no kanban refs when unavailable",
          not any(r.startswith("kanban:") for r in refs2))
    check("empty everything -> zero counts",
          counts2 == {"kanban": 0, "sessions": 0, "git": 0})


def test_gates():
    print("projects: run_project_pass gates (fail-closed):")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(),
                     "MEMORY_PROJECTS_DIR": tmp}):
        cfg = _mk_cfg(tmp)
        # disabled kill switch
        res = projects.run_project_pass(
            "chuck", evidence=EVIDENCE, now=_NOW,
            cfg=_mk_cfg(tmp, enabled=False))
        check("disabled -> status=disabled", res["status"] == "disabled")
        # non-family keys refused
        for user in ("service", "guest-bob", "someone"):
            res = projects.run_project_pass(
                user, evidence=EVIDENCE, now=_NOW, cfg=cfg)
            check(f"{user} refused (not a family key)",
                  res["status"] == "refused", str(res))
        # unenrolled (consent denied) family-listed user refused
        with _env_patch({"MEMORY_USER_KEYS": "other=K"}):
            res = projects.run_project_pass(
                "chuck", evidence=EVIDENCE, now=_NOW, cfg=cfg)
            check("unenrolled chuck -> consent refused",
                  res["status"] == "refused"
                  and any("consent denied" in e for e in res["errors"]),
                  str(res))


def test_happy_path_and_idempotency():
    print("projects: happy path + weekly idempotency:")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(), "MEMORY_PROJECTS_DIR": tmp}):
        cfg = _mk_cfg(tmp)
        writes, writer = _capturing_writer()
        res = projects.run_project_pass(
            "chuck", writer=writer, evidence=EVIDENCE, now=_NOW, cfg=cfg)
        check("status=written", res["status"] == "written", str(res))
        check("one write captured", len(writes) == 1)
        if writes:
            user, text, meta = writes[0]
            check("write scoped to the target user", user == "chuck")
            check("metadata kind=project", meta.get("kind") == "project")
            check("evidence refs on the write",
                  bool(meta.get("evidence_refs"))
                  and "week:2026-W50" in meta["evidence_refs"])
        side = projects.load_sidecar("chuck", cfg)
        check("sidecar persisted for the user",
              side.get("week") == "2026-W50" and side.get("summary"))
        sp = projects.sidecar_path("chuck", cfg)
        check("sidecar mode 0600",
              stat.S_IMODE(os.stat(sp).st_mode) == 0o600,
              oct(stat.S_IMODE(os.stat(sp).st_mode)))
        # per-user isolation: dylan's sidecar is untouched
        check("other user's sidecar not created",
              not projects.sidecar_path("dylan", cfg).exists())
        # idempotent: second run in the SAME week skips (sidecar check)
        res2 = projects.run_project_pass(
            "chuck", writer=writer, evidence=EVIDENCE, now=_NOW, cfg=cfg)
        check("same week -> skipped (sidecar)",
              res2["status"] == "skipped", str(res2))
        check("no second write", len(writes) == 1)
        # idempotent via the RECORD layer when the sidecar is gone
        os.unlink(sp)

        class _StubRecords:
            @staticmethod
            def fetch_records(user_id, status=None, origin=None, rtype=None,
                              limit=500):
                return [{
                    "memory_id": "m1", "user_id": user_id, "type": "project",
                    "status": "active", "origin": "inferred",
                    "confidence": 0.5, "importance": "normal",
                    "evidence_refs": ["week:2026-W50"],
                }]

        _saved_records = projects._records_ref
        projects._records_ref = _StubRecords
        try:
            res3 = projects.run_project_pass(
                "chuck", writer=writer, evidence=EVIDENCE, now=_NOW, cfg=cfg)
            check("record-layer week ref -> skipped",
                  res3["status"] == "skipped", str(res3))
            check("still no second write", len(writes) == 1)
        finally:
            projects._records_ref = _saved_records
        # NEXT week writes again (refresh, not permanent lock)
        next_week = _NOW + timedelta(days=7)
        res4 = projects.run_project_pass(
            "chuck", writer=writer, evidence=EVIDENCE, now=next_week, cfg=cfg)
        check("next week -> written again", res4["status"] == "written",
              str(res4))
        check("two writes total", len(writes) == 2)


def test_no_evidence_and_errors():
    print("projects: no-evidence no-op + writer failure handling:")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(), "MEMORY_PROJECTS_DIR": tmp}):
        cfg = _mk_cfg(tmp)
        # a good summary FIRST (prior week), then an empty week in the
        # CURRENT week must be a no-op that does NOT clobber it
        writes, writer = _capturing_writer()
        prior = _NOW - timedelta(days=14)
        res_prior = projects.run_project_pass(
            "chuck", writer=writer, evidence=EVIDENCE, now=prior, cfg=cfg)
        check("prior week written (setup)", res_prior["status"] == "written",
              str(res_prior))
        before = projects.load_sidecar("chuck", cfg)
        res = projects.run_project_pass(
            "chuck", writer=writer, evidence={"kanban": None, "sessions": [],
                                              "git": []},
            now=_NOW, cfg=cfg)
        check("empty week -> no_evidence", res["status"] == "no_evidence",
              str(res))
        after = projects.load_sidecar("chuck", cfg)
        check("prior summary NOT overwritten by an empty week",
              after.get("summary") == before.get("summary"))
        # writer raising -> error recorded, non-fatal
        def bad_writer(user_id, text, metadata):
            raise RuntimeError("boom")
        res2 = projects.run_project_pass(
            "chuck", writer=bad_writer, evidence=EVIDENCE,
            now=_NOW + timedelta(days=14), cfg=cfg)
        check("writer failure -> status=error (non-fatal)",
              res2["status"] == "error" and res2["errors"], str(res2))


def test_latest_summary():
    print("projects: latest_summary (injection source):")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(), "MEMORY_PROJECTS_DIR": tmp}):
        cfg = _mk_cfg(tmp)
        check("missing sidecar -> ''", projects.latest_summary("chuck", cfg=cfg) == "")
        projects.save_sidecar("chuck", {
            "user_id": "chuck", "week": "2026-W50",
            "generated_at": _NOW.isoformat(),
            "summary": "Weekly project summary (week 2026-W50): "
                       "Kanban: 2 card(s) touched — homelab AI platform.",
            "counts": {}, "evidence_refs": [],
        }, cfg)
        out = projects.latest_summary("chuck", cfg=cfg)
        check("fresh sidecar renders", "2026-W50" in out)
        check("query relevance: matching token renders",
              "homelab" in projects.latest_summary(
                  "chuck", query="what about the homelab AI platform", cfg=cfg))
        check("query relevance: unrelated query -> ''",
              projects.latest_summary(
                  "chuck", query="tell me about shield cameras weather",
                  cfg=cfg) == "")
        # stale sidecar -> ""
        old = _NOW - timedelta(days=30)
        projects.save_sidecar("chuck", {
            "user_id": "chuck", "week": "2026-W46",
            "generated_at": old.isoformat(),
            "summary": "Old weekly project summary about homelab things.",
        }, cfg)
        check("stale (> max_age_days) -> ''",
              projects.latest_summary("chuck", cfg=cfg) == "")
        # corrupt sidecar -> "" (non-fatal)
        projects.sidecar_path("chuck", cfg).write_text("{not json")
        check("corrupt sidecar -> ''",
              projects.latest_summary("chuck", cfg=cfg) == "")
        # token budget cap
        projects.save_sidecar("chuck", {
            "user_id": "chuck", "week": "2026-W50",
            "generated_at": _NOW.isoformat(),
            "summary": "\n".join(f"- bullet line number {i} about homelab"
                                 for i in range(50)),
        }, cfg)
        capped = projects.latest_summary("chuck", token_budget=50, cfg=cfg)
        check("token budget caps the render",
              len(capped) < len("x" * 50 * 8) and capped, str(len(capped)))


def test_project_layer_consent():
    print("interface._project_layer (M5 layer 2, G6 source):")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(), "MEMORY_PROFILE_DIR": tmp,
                     "MEMORY_PROJECTS_DIR": tmp}):
        cfg = _mk_cfg(tmp)
        projects.save_sidecar("chuck", {
            "user_id": "chuck", "week": "2026-W50",
            "generated_at": _NOW.isoformat(),
            "summary": "Weekly project summary: homelab AI platform work.",
        }, cfg)
        projects.save_sidecar("guest-bob", {
            "user_id": "guest-bob", "week": "2026-W50",
            "generated_at": _NOW.isoformat(),
            "summary": "SECRET guest project summary about lanterns.",
        }, cfg)
        iface_cfg = interface.load_config()
        out = interface._project_layer("chuck", "homelab platform", 375, iface_cfg)
        check("enrolled family key renders the project layer",
              "homelab AI platform" in out, out[:120])
        for bad in ("service", "unknown", "household", "guest-bob"):
            check(f"{bad}: no project layer",
                  interface._project_layer(bad, "lanterns", 375, iface_cfg) == "")
        check("unenrolled user: no project layer",
              interface._project_layer("nobody", "homelab", 375, iface_cfg) == "")


def test_write_dreamer_fact_project_type():
    print("write_dreamer_fact: kind=project -> record type=project:")
    tmp = tempfile.mkdtemp(prefix="memory-test-projects-")
    with _env_patch({**_consent_env(),
                     "MEMORY_ENABLED": "true",
                     "MEMORY_WRITEBACK_ENABLED": "true",
                     "MEMORY_RECORDS_ENABLED": "true",
                     "MEMORY_PROFILE_DIR": tmp}):
        mem = _FakeMem0()
        interface._reset_singleton()
        interface._client = _FakeClient(mem)
        log = _patch_db(FakeConn, responses={
            "SELECT 1 FROM memory_tombstones": None})
        try:
            ids = interface.write_dreamer_fact(
                "chuck",
                "Weekly project summary (week 2026-W50): Kanban: 2 card(s).",
                {"source": "dreamer_project", "kind": "project",
                 "project": "weekly-2026-W50", "origin": "inferred",
                 "confidence": 0.5,
                 "evidence_refs": ["week:2026-W50", "kanban:42"]})
            check("project write stored", ids == ["id0"], str(ids))
            ins = [sql for sql, _ in log if "INSERT INTO memory_records" in sql]
            check("record synced", len(ins) == 1)
            # the upsert params carry type=project + scope_tag=project
            params = next(p for sql, p in log
                           if "INSERT INTO memory_records" in sql)
            check("record type=project", "project" in params,
                  str(params[:8]))
            check("record scope_tag=project",
                  params.count("project") >= 2, str(params[:8]))
        finally:
            _restore_db()
        interface._reset_singleton()


def main():
    test_week_key()
    test_build_summary()
    test_gates()
    test_happy_path_and_idempotency()
    test_no_evidence_and_errors()
    test_latest_summary()
    test_project_layer_consent()
    test_write_dreamer_fact_project_type()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()