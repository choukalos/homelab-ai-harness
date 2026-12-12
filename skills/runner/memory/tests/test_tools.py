#!/usr/bin/env python3
"""M6 G9 user-scoped tool unit tests (memory_todo §4 Phase M6 / G9).

Covers the memory/tools.py logic behind the three new MCP tools
(memory_correct, memory_get_project, memory_explain) — all pure/
host-side with fakes (no mem0, no MySQL, no live services):

  - correct_memory: validation (id shape, empty/oversized text, secret
    filter), fail-closed ownership (record layer -> mem0 payload),
    forbidden cross-principal corrections (incl. household), backend
    failure mapping, previous_text in the response
  - get_project: sidecar read (fresh/stale/corrupt/missing), record
    rows, no-summary reason, per-user isolation
  - explain_memory: bad id, not-found, cross-scope refusal, happy path
    (record + mem0 text + evidence refs), missing record row note
  - resolve_evidence_ref: dispatch + unknown kind + resolver failure;
    memory refs (own / household / foreign-withheld / missing);
    session refs (fake sessions module); git refs (real temp repo);
    kanban refs (fake board); turn refs (fake client scan); week refs
  - owner_of / household_readable scoping rules

Run with plain python3 (no pytest, no MySQL, no mem0):
    python3 skills/runner/memory/tests/test_tools.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import interface, projects, records, tools  # noqa: E402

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
    "MEMORY_ENABLED", "MEMORY_PROJECTS_DIR",
    "MEMORY_PROJECTS_MAX_AGE_DAYS", "MEMORY_PROJECTS_GIT_REPO",
)
_SAVED_ENV = {k: os.environ.get(k) for k in ENV_KEYS}


def _set_env():
    os.environ["MEMORY_USER_KEYS"] = "chuck=KEY_CHUCK,dylan=KEY_DYLAN"
    os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "true"
    os.environ["MEMORY_ENABLED"] = "true"


def _restore_env():
    for k, v in _SAVED_ENV.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# ---------------------------------------------------------------------------
# Fakes / monkeypatch seams
# ---------------------------------------------------------------------------
class FakeRecords:
    """Patchable stand-in for the records-layer reads."""

    def __init__(self):
        self.by_id = {}       # memory_id -> row dict
        self.project_rows = []

    def fetch_record(self, memory_id):
        return self.by_id.get(str(memory_id))

    def fetch_records(self, user_id, status=None, origin=None, rtype=None,
                      limit=500):
        rows = [r for r in self.project_rows if r.get("user_id") == user_id]
        if rtype:
            rows = [r for r in rows if r.get("type") == rtype]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return rows[:limit]


class FakeMem0:
    """Patchable stand-in for interface.fetch_memory / update_memory."""

    def __init__(self):
        self.by_id = {}       # memory_id -> {id,text,user_id,...}
        self.updated = []     # (memory_id, text)
        self.update_ok = True

    def fetch_memory(self, memory_id):
        row = self.by_id.get(str(memory_id))
        return dict(row) if row else None  # copy: the real fetch builds fresh dicts

    def update_memory(self, memory_id, text):
        if not self.update_ok:
            return False
        self.updated.append((str(memory_id), text))
        if str(memory_id) in self.by_id:
            self.by_id[str(memory_id)]["text"] = text
        return True


RECORDS = FakeRecords()
MEM0 = FakeMem0()
records.fetch_record = RECORDS.fetch_record
records.fetch_records = RECORDS.fetch_records
interface.fetch_memory = MEM0.fetch_memory
interface.update_memory = MEM0.update_memory


def mem(mid, text, uid):
    return {"id": mid, "text": text, "user_id": uid,
            "created_at": "2026-12-01T00:00:00",
            "updated_at": "2026-12-01T00:00:00"}


def rec(mid, uid, **kw):
    row = {"memory_id": mid, "user_id": uid, "type": "preference",
           "scope_tag": "global", "origin": "stated", "confidence": 0.9,
           "importance": "normal", "status": "active",
           "evidence_refs": [], "first_observed": "2026-12-01 00:00:00",
           "last_confirmed": "2026-12-01 00:00:00"}
    row.update(kw)
    return row


# ---------------------------------------------------------------------------
def test_correct_memory():
    print("correct_memory — validation")
    _set_env()
    out = tools.correct_memory("chuck", "", "text")
    check("empty memory_id -> bad_request",
          out["status"] == tools.STATUS_BAD_REQUEST)
    out = tools.correct_memory("chuck", "not a valid id!", "text")
    check("malformed memory_id -> bad_request",
          out["status"] == tools.STATUS_BAD_REQUEST)
    out = tools.correct_memory("chuck", "abc12345xyz", "   ")
    check("empty text -> bad_request",
          out["status"] == tools.STATUS_BAD_REQUEST)
    out = tools.correct_memory("chuck", "abc12345xyz", "x" * 4001)
    check("oversized text -> bad_request",
          out["status"] == tools.STATUS_BAD_REQUEST)
    out = tools.correct_memory("chuck", "abc12345xyz",
                               "api_key=sk-1234567890abcdef")
    check("secret-like text -> bad_request (secret filter)",
          out["status"] == tools.STATUS_BAD_REQUEST
          and "secret" in out["reason"], out.get("reason"))

    print("correct_memory — fail-closed ownership")
    RECORDS.by_id.clear()
    MEM0.by_id.clear()
    out = tools.correct_memory("chuck", "abc12345xyz", "fixed text")
    check("no record + no mem0 point -> not_found (fail closed)",
          out["status"] == tools.STATUS_NOT_FOUND)
    check("no update attempted when unverified", MEM0.updated == [])

    RECORDS.by_id["abc12345xyz"] = rec("abc12345xyz", "dylan")
    out = tools.correct_memory("chuck", "abc12345xyz", "fixed text")
    check("record owned by another user -> forbidden",
          out["status"] == tools.STATUS_FORBIDDEN)
    check("no update attempted for foreign memory", MEM0.updated == [])

    RECORDS.by_id["abc12345xyz"] = rec("abc12345xyz", "household")
    out = tools.correct_memory("chuck", "abc12345xyz", "fixed text")
    check("household-owned memory -> forbidden (admin-only surface)",
          out["status"] == tools.STATUS_FORBIDDEN)

    print("correct_memory — happy path")
    del RECORDS.by_id["abc12345xyz"]
    MEM0.by_id["def98765wvu"] = mem("def98765wvu", "Chuck prefers dark mode",
                                    "chuck")
    out = tools.correct_memory("chuck", "def98765wvu",
                               "Chuck prefers light mode")
    check("own memory (mem0-only ownership) -> ok",
          out["status"] == tools.STATUS_OK and out["corrected"], str(out))
    check("update called with new text",
          MEM0.updated == [("def98765wvu", "Chuck prefers light mode")],
          str(MEM0.updated))
    check("previous_text returned",
          out.get("previous_text") == "Chuck prefers dark mode",
          str(out.get("previous_text")))

    RECORDS.by_id["ghi11111ghi"] = rec("ghi11111ghi", "chuck")
    MEM0.by_id["ghi11111ghi"] = mem("ghi11111ghi", "old", "chuck")
    out = tools.correct_memory("chuck", "ghi11111ghi", "new")
    check("own memory (record ownership) -> ok",
          out["status"] == tools.STATUS_OK and out["corrected"])

    print("correct_memory — backend failure")
    MEM0.update_ok = False
    out = tools.correct_memory("chuck", "ghi11111ghi", "newer")
    check("update failure -> backend_error",
          out["status"] == tools.STATUS_BACKEND_ERROR, str(out))
    MEM0.update_ok = True


def test_get_project():
    print("get_project — sidecar + records")
    _set_env()
    tmpdir = tempfile.mkdtemp(prefix="tools-projects-")
    os.environ["MEMORY_PROJECTS_DIR"] = tmpdir
    os.environ["MEMORY_PROJECTS_MAX_AGE_DAYS"] = "21"

    out = tools.get_project("chuck")
    check("no sidecar + no records -> available=false with reason",
          not out["available"] and "dreamer" in out["reason"], str(out))
    check("no user -> not available",
          not tools.get_project("")["available"])

    now = datetime.now(timezone.utc)
    projects.save_sidecar("chuck", {
        "user_id": "chuck",
        "week": projects.week_key(now),
        "generated_at": now.isoformat(),
        "summary": "Weekly project summary (week X): 3 card(s) touched.",
        "counts": {"kanban": 3, "sessions": 1, "git": 2},
        "evidence_refs": ["week:2026-W50", "kanban:11", "git:abc1234"],
        "memory_ids": ["proj12345ab"],
    })
    RECORDS.project_rows = [rec("proj12345ab", "chuck", type="project",
                                scope_tag="project",
                                evidence_refs=["week:2026-W50"])]
    out = tools.get_project("chuck")
    check("sidecar present -> available=true", out["available"])
    check("summary + week + refs passthrough",
          out["summary"].startswith("Weekly project summary")
          and out["week"] == projects.week_key(now)
          and "git:abc1234" in out["evidence_refs"], str(out))
    check("fresh summary -> stale=false", out["stale"] is False)
    check("project record row included (text-free shape)",
          out["records_total"] == 1
          and out["records"][0]["type"] == "project"
          and "text" not in out["records"][0], str(out["records"]))

    # per-user isolation: dylan sees nothing of chuck's
    out = tools.get_project("dylan")
    check("other user's sidecar/records not visible",
          not out["available"] and out["records_total"] == 0, str(out))

    # stale sidecar
    old = now - timedelta(days=30)
    projects.save_sidecar("dylan", {
        "user_id": "dylan", "week": "2026-W40",
        "generated_at": old.isoformat(), "summary": "old summary",
        "counts": {}, "evidence_refs": [], "memory_ids": [],
    })
    out = tools.get_project("dylan")
    check("30-day-old summary -> available but stale=true",
          out["available"] and out["stale"] is True, str(out))

    # corrupt sidecar -> treated as missing, never raises
    with open(projects.sidecar_path("chuck"), "w") as fh:
        fh.write("{not json")
    out = tools.get_project("chuck")
    check("corrupt sidecar degrades to records-only (no crash)",
          out["available"] and out["summary"] is None
          and out["records_total"] == 1, str(out))


def test_explain_memory():
    print("explain_memory — guards")
    _set_env()
    out = tools.explain_memory("chuck", "bad id!")
    check("malformed memory_id -> bad_request",
          out["status"] == tools.STATUS_BAD_REQUEST)
    out = tools.explain_memory("chuck", "zz99999zzz")
    check("unknown memory -> not_found",
          out["status"] == tools.STATUS_NOT_FOUND and not out["found"])

    RECORDS.by_id["exp12345ab"] = rec("exp12345ab", "dylan")
    out = tools.explain_memory("chuck", "exp12345ab")
    check("foreign memory -> forbidden",
          out["status"] == tools.STATUS_FORBIDDEN and not out["found"])

    print("explain_memory — happy path with real evidence refs")
    saved_kanban = projects.fetch_kanban_card
    projects.fetch_kanban_card = lambda cid: None  # no board in tests
    RECORDS.by_id["exp12345ab"] = rec(
        "exp12345ab", "chuck", type="lesson", scope_tag="global",
        origin="inferred", confidence=0.5,
        evidence_refs=["memory:own98765cd", "memory:foreign4321",
                       "week:2026-W50", "kanban:77", "boguskind:1"])
    MEM0.by_id["exp12345ab"] = mem("exp12345ab",
                                   "Lesson: prefer small diffs", "chuck")
    MEM0.by_id["own98765cd"] = mem("own98765cd",
                                   "user said: keep diffs small", "chuck")
    MEM0.by_id["foreign4321"] = mem("foreign4321",
                                   "ANOTHER USER'S PRIVATE TEXT", "dylan")
    out = tools.explain_memory("chuck", "exp12345ab")
    check("found + text from mem0",
          out["found"] and out["text"] == "Lesson: prefer small diffs",
          str(out.get("text")))
    check("record row projected (no text field)",
          out["record"] and out["record"]["type"] == "lesson"
          and "text" not in out["record"])
    check("evidence refs reported verbatim",
          out["evidence_refs"] == ["memory:own98765cd", "memory:foreign4321",
                                   "week:2026-W50", "kanban:77",
                                   "boguskind:1"], str(out["evidence_refs"]))
    ev = {e["ref"]: e for e in out["evidence"]}
    check("own memory ref resolves to real text",
          ev["memory:own98765cd"]["resolved"] is True
          and ev["memory:own98765cd"]["text"] == "user said: keep diffs small")
    check("foreign memory ref: resolved but text WITHHELD",
          ev["memory:foreign4321"]["resolved"] is True
          and ev["memory:foreign4321"]["scope"] == "withheld"
          and "ANOTHER USER'S" not in json.dumps(ev["memory:foreign4321"]))
    check("week ref validates", ev["week:2026-W50"]["resolved"] is True)
    check("kanban ref degrades cleanly (no board in tests)",
          ev["kanban:77"]["resolved"] is False and ev["kanban:77"]["detail"])
    check("unknown kind reported, never fabricated",
          ev["boguskind:1"]["resolved"] is False
          and "unknown evidence kind" in ev["boguskind:1"]["detail"])
    projects.fetch_kanban_card = saved_kanban

    print("explain_memory — missing record row")
    del RECORDS.by_id["exp12345ab"]
    out = tools.explain_memory("chuck", "exp12345ab")
    check("mem0-only memory: found, record_note, no evidence",
          out["found"] and out["record"] is None
          and "record_note" in out and out["evidence"] == [])


def test_resolvers():
    print("resolve_evidence_ref — dispatch")
    _set_env()
    out = tools.resolve_evidence_ref("chuck", "")
    check("empty ref -> unknown kind", out["resolved"] is False)
    out = tools.resolve_evidence_ref("chuck", "nocolon")
    check("ref without kind separator -> unknown kind",
          out["resolved"] is False
          and "unknown evidence kind" in out["detail"], str(out))

    print("resolve_evidence_ref — session refs (fake index)")
    fake_sessions = types.ModuleType("sessions")

    def fake_list_ingests(user_id, since=None, limit=100):
        if user_id != "chuck":
            raise RuntimeError("SessionIndexUnavailable (fake)")
        return [{"session_id": "sess-1", "ingested_at": "2026-12-10T08:00:00",
                 "bytes": 1234}]
    fake_sessions.list_ingests = fake_list_ingests
    sys.modules["sessions"] = fake_sessions
    try:
        out = tools.resolve_evidence_ref("chuck", "session:sess-1")
        check("own session ref resolves",
              out["resolved"] is True and out["day"] == "2026-12-10",
              str(out))
        out = tools.resolve_evidence_ref("chuck", "session:sess-other")
        check("unknown session ref -> unresolved with reason",
              out["resolved"] is False and out["detail"])
        out = tools.resolve_evidence_ref("dylan", "session:sess-1")
        check("resolver failure degrades (never raises)",
              out["resolved"] is False and "unavailable" in out["detail"],
              str(out))
    finally:
        sys.modules.pop("sessions", None)

    print("resolve_evidence_ref — git refs (real temp repo)")
    repo = tempfile.mkdtemp(prefix="tools-git-")
    env = {**os.environ,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", repo], check=True, env=env,
                   capture_output=True)
    with open(os.path.join(repo, "f.txt"), "w") as fh:
        fh.write("x")
    subprocess.run(["git", "-C", repo, "add", "f.txt"], check=True,
                   env=env, capture_output=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm",
                    "memory: add tools test fixture"], check=True, env=env,
                   capture_output=True)
    sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"],
                         check=True, env=env, capture_output=True,
                         text=True).stdout.strip()
    saved = os.environ.get("MEMORY_PROJECTS_GIT_REPO")
    os.environ["MEMORY_PROJECTS_GIT_REPO"] = repo
    try:
        out = tools.resolve_evidence_ref("chuck", f"git:{sha}")
        check("git ref resolves to the real commit subject",
              out["resolved"] is True
              and out["subject"] == "memory: add tools test fixture",
              str(out))
        out = tools.resolve_evidence_ref("chuck", "git:" + "0" * 40)
        check("missing commit -> unresolved with reason",
              out["resolved"] is False and out["detail"])
    finally:
        if saved is None:
            os.environ.pop("MEMORY_PROJECTS_GIT_REPO", None)
        else:
            os.environ["MEMORY_PROJECTS_GIT_REPO"] = saved

    print("resolve_evidence_ref — kanban refs (fake board)")
    saved_fetch = projects.fetch_kanban_card
    projects.fetch_kanban_card = lambda cid: (
        {"id": cid, "state": "done", "state_changed_at": "2026-12-11",
         "owner": "chuck", "resolution": ""} if cid == "77" else None)
    try:
        out = tools.resolve_evidence_ref("chuck", "kanban:77")
        check("kanban ref resolves to the real card state",
              out["resolved"] is True and out["state"] == "done", str(out))
        out = tools.resolve_evidence_ref("chuck", "kanban:999")
        check("missing card -> unresolved with reason",
              out["resolved"] is False and out["detail"])
    finally:
        projects.fetch_kanban_card = saved_fetch

    print("resolve_evidence_ref — turn refs (fake client scan)")

    class FakeClient:
        def _ensure_client(self):
            return self

        def get_all(self, filters=None, top_k=None):
            return {"results": [
                {"id": "turnmem01", "memory": "fact from that turn",
                 "metadata": {"turn_id": "run-42"}},
            ]}

        def _with_timeout(self, fn, timeout_s=None):
            return fn()

    fake_client = FakeClient()
    saved_get_client = interface._get_client
    interface._get_client = lambda: fake_client
    try:
        out = tools.resolve_evidence_ref("chuck", "turn:run-42")
        check("turn ref resolves via metadata.turn_id scan",
              out["resolved"] is True and out["memory_id"] == "turnmem01",
              str(out))
        out = tools.resolve_evidence_ref("chuck", "turn:run-none")
        check("unknown turn_id -> unresolved with reason",
              out["resolved"] is False and out["detail"])
    finally:
        interface._get_client = saved_get_client

    print("resolve_evidence_ref — week refs")
    out = tools.resolve_evidence_ref("chuck", "week:2026-W50")
    check("valid week key resolves", out["resolved"] is True)
    out = tools.resolve_evidence_ref("chuck", "week:not-a-week")
    check("malformed week key -> unresolved",
          out["resolved"] is False and out["detail"])


def test_scoping_helpers():
    print("owner_of / household_readable")
    _set_env()
    RECORDS.by_id.clear()
    MEM0.by_id.clear()
    check("no stores -> owner None (fail closed)",
          tools.owner_of("zz00000zzz") is None)
    RECORDS.by_id["own00000ow"] = rec("own00000ow", "chuck")
    owner = tools.owner_of("own00000ow")
    check("record ownership preferred (via=record)",
          owner == {"user_id": "chuck", "via": "record"}, str(owner))
    MEM0.by_id["mem00000mm"] = mem("mem00000mm", "t", "dylan")
    owner = tools.owner_of("mem00000mm")
    check("mem0 payload ownership fallback (via=mem0)",
          owner == {"user_id": "dylan", "via": "mem0"}, str(owner))
    check("household readable by enrolled family user",
          tools.household_readable("chuck", "household") is True)
    check("non-household owner is not household-readable",
          tools.household_readable("chuck", "dylan") is False)
    # household consent off -> not readable
    os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "false"
    check("household scope disabled -> not readable",
          tools.household_readable("chuck", "household") is False)
    os.environ["MEMORY_HOUSEHOLD_ENABLED"] = "true"
    # explain: household-owned memory IS readable by family
    RECORDS.by_id["hh00000hhh"] = rec("hh00000hhh", "household")
    MEM0.by_id["hh00000hhh"] = mem("hh00000hhh",
                                   "family fact", "household")
    out = tools.explain_memory("chuck", "hh00000hhh")
    check("household memory explainable by family user",
          out["found"] and out["status"] == tools.STATUS_OK, str(out))
    # ... but still NOT correctable through the user surface
    out = tools.correct_memory("chuck", "hh00000hhh", "tampered")
    check("household memory NOT correctable via user surface",
          out["status"] == tools.STATUS_FORBIDDEN, str(out))


def main():
    _set_env()
    try:
        test_correct_memory()
        test_get_project()
        test_explain_memory()
        test_resolvers()
        test_scoping_helpers()
    finally:
        _restore_env()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()