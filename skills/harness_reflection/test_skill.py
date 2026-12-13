#!/usr/bin/env python3
"""Unit tests for the harness_reflection skill (Phase 3) — NO live services.

Covers:
  - zero inputs (no sessions/memories/jobs/git) -> completes cleanly,
    digest artifact produced, no LLM call, no writes (must work with
    zero sessions)
  - identity (D10): job runs under the service identity; every memory
    write lands on the TARGET user (chuck), never service
  - planted correction (same correction >=2x) -> preference memory with
    importance=high + provenance (session ref + date)
  - friction lessons -> structured "Lesson (<date>): ..." memory
  - deterministic lesson fallback when the LLM call fails
  - supersede statements -> memory writes with valid evidence
  - proposal guardrails: <=5/run; every proposal >=1 REAL evidence ref;
    no .env / compose restart semantics / memory privacy scoping targets;
    memory-conventions scope changes require a quoted user statement;
    dedup against open proposals by slug, title, same-day file, AND
    evidence overlap (re-worded proposal citing >=50% of an open
    proposal's evidence refs is dropped)
  - staleness: proposals open >14d flagged in the digest (never deleted)
  - kanban (fifth capture input): _collect_kanban window cutoff (epoch-ms)
    + row shaping; heartbeat excluded in SQL; friction-pattern log filtering
    (error/fail/retry/oom/timeout/HTTP 4xx-5xx — "500ms"/"1280x480" must
    NOT match); usage spend aggregation; DB unreachable -> input skipped +
    noted in the digest (the run never fails); kanban:<card_id> evidence ref
    accepted for a real card id, rejected for an invented id / DB down
  - LIVE row-shape regression (2026-11-08 dry run): the REAL
    skills/runner/proposals.py module is exercised with rows shaped
    exactly like real MySQL rows (7-tuples, JSON columns as str/bytes/
    pre-parsed/NULL) — the original bug was a module-level ``def list``
    shadowing the builtin ``list``, which broke isinstance() in
    _row_to_dict on every real row while the mocked tests passed
  - no file outside proposals/ + the artifact dir modified by the job
  - invalid target user (service/unknown) rejected

Run with plain python3 (no pytest, no fastapi, no pymysql, no mem0):
    python3 skills/harness_reflection/test_skill.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_PATH = os.path.join(HERE, "skill.py")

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


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeJob:
    def __init__(self, user_id: str = "service"):
        self.user_id = user_id
        self.run_id = "test-run-1"
        self.logs: list[str] = []

    def add_log(self, msg: str) -> None:
        self.logs.append(msg)


class FakeClient:
    """Canned-JSON LLM client (None payload = empty content = LLM failure)."""

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def chat_completion(self, model, messages, **kw):
        self.calls += 1
        if self.payload is None:
            return {"choices": [{"message": {"content": ""}}]}
        return {"choices": [{"message": {"content": json.dumps(self.payload)}}]}


class FakeMemoryInterface:
    def __init__(self):
        self.memories: list[dict] = []
        self.writes: list[dict] = []

    def list_memories(self, user, limit=20):
        return self.memories

    def learn_from_turn(self, user_id, messages, source="chat", agent_id=None,
                        run_id=None, importance="normal", confidence="normal",
                        infer=True, prompt=None, household=False,
                        tier_evidence=None):
        self.writes.append(
            {
                "user_id": user_id,
                "content": messages[0]["content"],
                "source": source,
                "importance": importance,
                "infer": infer,
                "agent_id": agent_id,
                "household": household,
                "tier_evidence": tier_evidence,
            }
        )
        return [f"mem-{len(self.writes)}"]


class FakeTierLog:
    """Stand-in for memory.tierlog (P1-4 uniform tier log).

    Captures record() calls so tests can assert the ladder wiring: Tier-A
    memory writes carry their evidence, Tier-C propose-only artifacts are
    logged with a dismiss revert path. The log grants nothing — the
    proposal lifecycle remains the only approval gate.
    """
    TIER_A = "A"
    TIER_B = "B"
    TIER_C = "C"
    TIERS = ("A", "B", "C")
    SURFACE_MEMORY = "memory"
    SURFACE_PROFILE = "profile"
    SURFACE_DOCS = "docs"
    SURFACE_SESSIONS = "sessions"
    MAX_EVIDENCE = 12

    def __init__(self):
        self.entries: list[dict] = []

    def record(self, user, surface, operation, tier="A", evidence=None,
               revert="", source="", agent="", scope="", now=None):
        self.entries.append({
            "user": user, "surface": surface, "operation": operation,
            "tier": tier, "evidence": list(evidence or []), "revert": revert,
            "source": source, "agent": agent, "scope": scope,
        })
        return True


class FakeProposals:
    def __init__(self):
        self.open: list[dict] = []
        self.inserted: list[dict] = []
        self.db_up = True

    def list_proposals(self, status=None, limit=50):
        if not self.db_up:
            raise RuntimeError("proposals index unavailable (MySQL)")
        return [p for p in self.open if status is None or p.get("status") == status]

    def insert(self, slug, title, evidence, target_files, status="open", created_at=None):
        self.inserted.append(
            {
                "slug": slug,
                "title": title,
                "evidence": evidence,
                "target_files": target_files,
                "status": status,
                "created_at": created_at,
            }
        )
        return True


class FakeSessions:
    def __init__(self):
        self.ingests: list[dict] = []
        self.db_up = True

    def list_ingests(self, user_id, since=None, limit=100):
        if not self.db_up:
            raise RuntimeError("session index unavailable (MySQL)")
        return self.ingests


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.sql = ""
        self.args = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        self.sql = sql
        self.args = args

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self, rows):
        self._rows = rows
        self.closed = False

    def cursor(self):
        return FakeCursor(self._rows)

    def close(self):
        self.closed = True


class FakeKanbanCursor:
    def __init__(self, conn):
        self._conn = conn
        self.rows: list = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=None):
        s = " ".join(sql.split()).lower()
        if "from task_events" in s:
            # The collector runs two task_events queries: the structured
            # one (type IN (...)) and the log one (type = 'log').
            self.rows = self._conn.log_rows if "type = 'log'" in s else self._conn.structured_rows
        elif "from tasks" in s:
            self.rows = self._conn.task_rows
        elif "usage" in s:
            self.rows = self._conn.usage_rows
        else:
            self.rows = []
        self._conn.queries.append((s, args))

    def fetchall(self):
        return self.rows


class FakeKanbanConn:
    """Fake ai_kanban connection: dispatches on the SQL text (tasks /
    task_events / usage), like the real short-lived conn. Row shapes are
    plain tuples (the default pymysql cursor)."""

    def __init__(self, task_rows=(), structured_rows=(), log_rows=(), usage_rows=()):
        self.task_rows = list(task_rows)
        self.structured_rows = list(structured_rows)
        self.log_rows = list(log_rows)
        self.usage_rows = list(usage_rows)
        self.queries: list[tuple[str, object]] = []
        self.closed = False

    def cursor(self):
        return FakeKanbanCursor(self)

    def close(self):
        self.closed = True


# ---------------------------------------------------------------------------
# Skill module loading (importlib, like the runner does)
# ---------------------------------------------------------------------------


def load_skill(tmp: Path) -> types.ModuleType:
    """Load the skill module with test env (temp dirs, no identity map)."""
    os.environ["HARNESS_REFLECTION_PROPOSALS_DIR"] = str(tmp / "proposals")
    os.environ["HARNESS_REFLECTION_ARTIFACT_DIR"] = str(tmp / "artifacts")
    os.environ["SESSIONS_DATA_ROOT"] = str(tmp / "sessions")
    os.environ["HARNESS_REFLECTION_GIT_REPO"] = str(tmp / "no-such-repo")
    os.environ["MEMORY_USER_KEYS"] = "chuck=FAKE_KEY_CHUCK"

    spec = importlib.util.spec_from_file_location("skill_harness_reflection", SKILL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def install_fakes(
    mod: types.ModuleType,
    mem: FakeMemoryInterface,
    props: FakeProposals,
    sess: FakeSessions,
    job_rows=None,
    kanban=None,
    tierlog=None,
):
    """Inject fake memory/proposals/sessions modules + job DB conn + kanban conn.

    kanban=None -> the ai_kanban DB is down (degrade path, hermetic default);
    kanban=(tasks, structured_events, log_events, usage) -> a FakeKanbanConn
    serving those rows.

    tierlog=None -> a fresh FakeTierLog is installed (P1-4 uniform tier
    log); pass an explicit instance to assert on the captured entries.
    """
    memory_pkg = types.ModuleType("memory")
    memory_pkg.interface = mem
    if tierlog is None:
        tierlog = FakeTierLog()
    memory_pkg.tierlog = tierlog
    sys.modules["memory"] = memory_pkg
    sys.modules["memory.interface"] = mem
    sys.modules["memory.tierlog"] = tierlog
    sys.modules["proposals"] = props
    sys.modules["sessions"] = sess
    if job_rows is None:
        def _db_down():
            raise RuntimeError("MySQL unreachable")
        mod._db_conn = _db_down
    else:
        mod._db_conn = lambda: FakeConn(job_rows)
    if kanban is None:
        def _kanban_down():
            raise RuntimeError("ai_kanban unreachable")
        mod._kanban_conn = _kanban_down
    else:
        tasks, structured, logs, usage = kanban
        conn = FakeKanbanConn(tasks, structured, logs, usage)
        mod._kanban_conn = lambda: conn


def now_iso(offset_days: float = 0.0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=offset_days)).isoformat()


def make_job_rows() -> list:
    """skill_jobs rows: (skill, status, created_at, data_json)."""
    def data(job_id, skill, created, completed=None, error=None):
        d = {
            "job_id": job_id,
            "skill": skill,
            "user_id": "chuck",
            "created_at": created,
            "completed_at": completed,
            "status": "completed",
            "params": {"prompt": "do the thing"},
        }
        if error:
            d["error"] = error
        return json.dumps(d)

    return [
        # failed job (friction)
        (
            "homelab_report",
            "failed",
            now_iso(2),
            data("job-fail-1", "homelab_report", now_iso(2), now_iso(2), "boom: timeout"),
        ),
        # completed job with duration
        (
            "morning_brief",
            "completed",
            now_iso(1),
            data("job-ok-1", "morning_brief", now_iso(1), now_iso(1) + "01:00:00"),
        ),
        # re-run pattern (retry signal): same skill + intent twice
        (
            "research_brief",
            "completed",
            now_iso(3),
            data("job-retry-1", "research_brief", now_iso(3), now_iso(3), None),
        ),
        (
            "research_brief",
            "completed",
            now_iso(1),
            data("job-retry-2", "research_brief", now_iso(1), now_iso(1), None),
        ),
    ]


def make_memories() -> list[dict]:
    return [
        {
            "id": "mem-old-1",
            "text": "Chuck uses triads for metal tabs (OUTDATED)",
            "created_at": now_iso(40),
            "updated_at": now_iso(2),
            "metadata": {"source": "chat", "importance": "normal"},
        },
        {
            "id": "mem-new-1",
            "text": "The homelab uses a matrix-coder model alias",
            "created_at": now_iso(3),
            "updated_at": now_iso(3),
            "metadata": {"source": "scheduled", "importance": "normal"},
        },
    ]


def make_session_transcript(tmp: Path, user: str, sid: str) -> None:
    """Write a planted-correction transcript (same correction twice)."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    d = tmp / "sessions" / user / day
    d.mkdir(parents=True, exist_ok=True)
    turns = [
        {"role": "user", "content": "rip this riff in power chords"},
        {"role": "assistant", "content": "done — power chords throughout"},
        {"role": "user", "content": "no, use triads for metal — I said that last week too"},
        {"role": "assistant", "content": "sorry, redone with triads"},
        {"role": "user", "content": "no, triads for metal — I told you before"},
        {"role": "assistant", "content": "fixed with triads this time"},
    ]
    (d / f"{sid}.jsonl").write_text("\n".join(json.dumps(t) for t in turns))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_zero_inputs():
    print("test_zero_inputs")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess)  # job DB down too
        client = FakeClient(None)
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        check("no LLM call with zero signals", client.calls == 0)
        check("no memory writes", len(mem.writes) == 0)
        check("no proposals", len(props.inserted) == 0)
        check("digest artifact produced", bool(res.get("artifact_path")))
        art = Path(res["artifact_path"])
        check("digest file exists", art.is_file())
        check(
            "digest says nothing to maintain",
            "nothing to maintain" in art.read_text(),
        )
        check(
            "pointer file written",
            (tmp / "artifacts" / "latest_pointer.txt").is_file(),
        )
        check("summary mentions user", "user=chuck" in res["summary"])


def test_identity_d10():
    print("test_identity_d10")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        install_fakes(mod, mem, props, sess)
        client = FakeClient(
            {
                "supersedes": [
                    {
                        "text": "Chuck uses triads (not power chords) for metal tabs — updated 2026-11-08.",
                        "evidence": ["memory:mem-old-1"],
                    }
                ],
                "corrections": [],
                "lessons": [],
                "proposals": [],
            }
        )
        job = FakeJob(user_id="service")  # scheduled run identity
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        check("one memory write", len(mem.writes) == 1, f"got {len(mem.writes)}")
        if mem.writes:
            w = mem.writes[0]
            check("write attributed to chuck (not service)", w["user_id"] == "chuck")
            check("write source=harness_reflection", w["source"] == "harness_reflection")
            check("write verbatim (infer=False)", w["infer"] is False)


def test_planted_correction():
    print("test_planted_correction")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        make_session_transcript(tmp, "chuck", "sess-corr-1")
        sess.ingests = [
            {
                "user_id": "chuck",
                "host": "mac",
                "session_id": "sess-corr-1",
                "ingested_at": now_iso(1),
            }
        ]
        install_fakes(mod, mem, props, sess)
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [
                    {
                        "text": "Use triads (not power chords) for metal riffs.",
                        "evidence": ["session:sess-corr-1"],
                        "count": 2,
                    }
                ],
                "lessons": [],
                "proposals": [],
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        corr = [w for w in mem.writes if w["importance"] == "high"]
        check("correction stored with importance=high", len(corr) == 1, f"got {len(corr)}")
        if corr:
            check(
                "provenance: session ref + date",
                "session:sess-corr-1" in corr[0]["content"]
                and datetime.now(timezone.utc).strftime("%Y-%m-%d") in corr[0]["content"],
                corr[0]["content"][:120],
            )
        check("digest lists the correction", "correction (high)" in res["report"])


def test_lessons_and_fallback():
    print("test_lessons_and_fallback")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        # (a) LLM-provided lesson with real job evidence
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [
                    {
                        "text": "homelab_report timed out on a large query -> cap the query window",
                        "evidence": ["job:job-fail-1"],
                    }
                ],
                "proposals": [],
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        lessons = [w for w in mem.writes if w["content"].startswith(f"Lesson ({today}):")]
        check("LLM lesson stored with structured prefix", len(lessons) == 1, str(lessons))
        # (b) LLM failure -> deterministic fallback from the failed job
        mem2, props2, sess2 = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem2, props2, sess2, job_rows=make_job_rows())
        client2 = FakeClient(None)  # empty content = LLM failure
        res2 = mod.run({"user": "chuck", "days": 7}, job, client2)
        lessons2 = [
            w for w in mem2.writes if w["content"].startswith(f"Lesson ({today}):")
        ]
        check(
            "deterministic fallback lesson on LLM failure",
            len(lessons2) >= 1,
            str(lessons2)[:200],
        )
        check("no error on LLM failure", "error" not in res2)


def test_proposal_guardrails():
    print("test_proposal_guardrails")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        # 4 good proposals + the conventions-with-quote proposal below =
        # exactly 5 (the cap); one more good proposal (good-proposal-cap,
        # placed AFTER the accepted ones) must be rejected by the cap.
        proposals = []
        for i in range(4):
            proposals.append(
                {
                    "slug": f"good-proposal-{i}",
                    "title": f"Good proposal {i}",
                    "what": f"Do thing {i}",
                    "why": f"Because {i}",
                    "risk": "Low; revert the file",
                    "prediction": f"Thing {i} measurably improves; check the target case next cycle",
                    "files": [f"skills/some_skill_{i}/skill.py"],
                    "evidence": ["memory:mem-new-1"],
                }
            )
        # no evidence
        proposals.append(
            {
                "slug": "no-evidence",
                "title": "No evidence proposal",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": ["skills/x/skill.py"],
                "evidence": [],
            }
        )
        # invented evidence (id not in inputs)
        proposals.append(
            {
                "slug": "invented-evidence",
                "title": "Invented evidence proposal",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": ["skills/x/skill.py"],
                "evidence": ["memory:mem-does-not-exist"],
            }
        )
        # forbidden: .env
        proposals.append(
            {
                "slug": "touch-env",
                "title": "Touch .env",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": [".env"],
                "evidence": ["memory:mem-new-1"],
            }
        )
        # forbidden: compose restart semantics
        proposals.append(
            {
                "slug": "touch-compose",
                "title": "Touch compose restart",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": ["compose/compose.skill-runner.yml"],
                "evidence": ["memory:mem-new-1"],
            }
        )
        # forbidden: memory privacy scoping
        proposals.append(
            {
                "slug": "touch-privacy",
                "title": "Touch memory privacy scoping",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": ["skills/runner/memory/policy.py"],
                "evidence": ["memory:mem-new-1"],
            }
        )
        # memory-conventions WITHOUT a quoted user statement -> rejected
        proposals.append(
            {
                "slug": "conventions-no-quote",
                "title": "Change conventions scope rules",
                "what": "x",
                "why": "y",
                "risk": "z",
                "files": ["agents-skills/memory-conventions/SKILL.md"],
                "evidence": ["memory:mem-new-1"],
            }
        )
        # memory-conventions WITH a quoted user statement -> allowed
        proposals.append(
            {
                "slug": "conventions-with-quote",
                "title": "Medical voice notes default to private",
                "what": "Default wife's medical content to private",
                "why": "Chuck stated this on 2026-11-08",
                "risk": "Low; revert the SKILL.md",
                "prediction": "Medical voice notes land private; verify with a test write next cycle",
                "files": ["agents-skills/memory-conventions/SKILL.md"],
                "evidence": [
                    'user:2026-11-08 "my wife\'s medical voice notes should stay private to me"'
                ],
            }
        )
        # one more good proposal, AFTER the 5 accepted above -> cap rejection
        proposals.append(
            {
                "slug": "good-proposal-cap",
                "title": "Good proposal over the cap",
                "what": "x",
                "why": "y",
                "risk": "z",
                "prediction": "Cap behaviour is measurable: the 6th proposal is rejected",
                "files": ["skills/some_skill_cap/skill.py"],
                "evidence": ["memory:mem-new-1"],
            }
        )
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": proposals,
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        slugs = [p["slug"] for p in res["proposals_new"]]
        check(
            f"<=5 proposals (got {len(slugs)})",
            len(slugs) <= 5,
            str(slugs),
        )
        check("all new proposals have >=1 evidence ref",
              all(p["evidence"] for p in res["proposals_new"]))
        check("no-evidence rejected", "no-evidence" not in slugs)
        check("invented-evidence rejected", "invented-evidence" not in slugs)
        check(".env proposal rejected", "touch-env" not in slugs)
        check("compose proposal rejected", "touch-compose" not in slugs)
        check("privacy-scoping proposal rejected", "touch-privacy" not in slugs)
        check("conventions without quote rejected", "conventions-no-quote" not in slugs)
        check(
            "conventions with quoted user statement allowed",
            "conventions-with-quote" in slugs,
            str(slugs),
        )
        check("cap enforced (6th good proposal rejected)",
              "good-proposal-cap" not in slugs, str(slugs))
        # proposal files on disk: What/Why/Risk/Files sections + evidence refs
        if slugs:
            f = tmp / "proposals" / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-{slugs[0]}.md"
            check("proposal file written in proposals/", f.is_file(), str(f))
            if f.is_file():
                text = f.read_text()
                check(
                    "proposal format: What/Why/Prediction/Risk/Eval/Files",
                    all(s in text for s in ("## What", "## Why",
                                            "## Prediction", "## Risk + rollback",
                                            "## Eval", "## Files touched")),
                )
                check("proposal file carries the falsifiable prediction",
                      "measurably improves" in text)
                check("proposal file lists evidence refs", "Evidence refs:" in text)
        # DB rows: same slugs as files, status open
        check(
            "DB rows match files",
            [r["slug"] for r in props.inserted] == slugs,
            str([r["slug"] for r in props.inserted]),
        )
        check("DB rows status=open", all(r["status"] == "open" for r in props.inserted))


def test_proposal_dedup():
    print("test_proposal_dedup")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        # Open proposals carry evidence refs (the DB rows do; the disk
        # fallback does not) — the evidence-overlap dedup needs them.
        props.open = [
            {
                "slug": "already-open",
                "title": "Already open proposal",
                "status": "open",
                "evidence": ["job:job-fail-1", "job:job-ok-1"],
            },
            {
                "slug": "other-open",
                "title": "Already open proposal",
                "status": "open",
                "evidence": ["job:job-retry-1"],
            },
        ]
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": [
                    {
                        "slug": "already-open",
                        "title": "Fresh title",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/x/skill.py"],
                        "evidence": ["memory:mem-new-1"],
                    },
                    {
                        "slug": "fresh-slug",
                        "title": "Already open proposal",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/y/skill.py"],
                        "evidence": ["memory:mem-new-1"],
                    },
                    {
                        "slug": "brand-new",
                        "title": "Brand new proposal",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/z/skill.py"],
                        "evidence": ["memory:mem-new-1"],
                    },
                    # Re-worded finding: new slug/title but cites both of
                    # already-open's evidence refs (>=50% of each set)
                    # -> must be dropped as a duplicate.
                    {
                        "slug": "reworded-finding",
                        "title": "Re-worded title for the same finding",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/w/skill.py"],
                        "evidence": ["job:job-fail-1", "job:job-ok-1", "memory:mem-new-1"],
                    },
                    # Different evidence (no >=50% overlap with any open
                    # proposal) -> must still land.
                    {
                        "slug": "different-evidence",
                        "title": "Different evidence proposal",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/v/skill.py"],
                        "evidence": ["job:job-retry-2", "memory:mem-new-1"],
                    },
                ],
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        slugs = [p["slug"] for p in res["proposals_new"]]
        check("same slug not re-proposed", "already-open" not in slugs)
        check("same title not re-proposed", "fresh-slug" not in slugs)
        check("new proposal still lands", "brand-new" in slugs, str(slugs))
        check(
            "re-worded finding citing the same evidence not re-proposed",
            "reworded-finding" not in slugs,
            str(slugs),
        )
        check("different evidence still lands", "different-evidence" in slugs, str(slugs))
        check(
            "skipped reasons recorded",
            any("already open" in s for s in res["proposals_skipped"]),
            str(res["proposals_skipped"]),
        )
        check(
            "evidence-overlap skip reason recorded",
            any("evidence already open" in s for s in res["proposals_skipped"]),
            str(res["proposals_skipped"]),
        )


def test_staleness():
    print("test_staleness")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        props.open = [
            {
                "slug": "ancient-proposal",
                "title": "Ancient proposal",
                "status": "open",
                "created_at": now_iso(20),  # > 14 days
            },
            {
                "slug": "recent-proposal",
                "title": "Recent proposal",
                "status": "open",
                "created_at": now_iso(3),
            },
        ]
        install_fakes(mod, mem, props, sess)
        client = FakeClient({"supersedes": [], "corrections": [], "lessons": [], "proposals": []})
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        check("stale section present", "## Stale (open >14d" in res["report"])
        # Extract ONLY the Stale section (up to the next "## " header) —
        # the digest carries more sections after it (P3-1 failure mining,
        # preserve list, prediction ledger).
        stale_part = res["report"].split("## Stale", 1)[1]
        stale_part = stale_part.split("\n## ", 1)[0]
        check("stale proposal flagged", "ancient-proposal" in stale_part)
        check("fresh proposal not in stale section",
              "recent-proposal" not in stale_part)
        check("never auto-deleted (no delete API on the fake)",
              not hasattr(props, "delete") and len(props.open) == 2)


def test_no_out_of_scope_writes():
    print("test_no_out_of_scope_writes")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        make_session_transcript(tmp, "chuck", "sess-w-1")
        sess.ingests = [
            {"user_id": "chuck", "host": "mac", "session_id": "sess-w-1", "ingested_at": now_iso(1)}
        ]
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": [
                    {
                        "slug": "scoped-write",
                        "title": "Scoped write",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/x/skill.py"],
                        "evidence": ["memory:mem-new-1"],
                    }
                ],
            }
        )
        job = FakeJob(user_id="service")
        # Snapshot pre-existing fixture files (test inputs) so the check
        # only flags files the JOB itself created.
        before = {p for p in tmp.rglob("*") if p.is_file()}
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        # Every file the job created must live under proposals/ or artifacts/.
        allowed_roots = [tmp / "proposals", tmp / "artifacts"]
        offenders = []
        for p in tmp.rglob("*"):
            if p.is_file() and p not in before:
                if not any(p.is_relative_to(r) for r in allowed_roots):
                    offenders.append(str(p))
        check("no file outside proposals/ + artifact dir", not offenders, str(offenders))
        # The sessions volume (read input) must be untouched (no new files;
        # the single input transcript is still there).
        sess_files = [p for p in (tmp / "sessions").rglob("*") if p.is_file()]
        check("session transcripts untouched (1 input file only)",
              len(sess_files) == 1 and sess_files[0].name == "sess-w-1.jsonl")


def test_invalid_target_user():
    print("test_invalid_target_user")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess)
        client = FakeClient(None)
        job = FakeJob(user_id="service")
        res = mod.run({"user": "service", "days": 7}, job, client)
        check("service target rejected", "error" in res, str(res))
        res2 = mod.run({"user": "unknown", "days": 7}, job, client)
        check("unknown target rejected", "error" in res2)
        check("no writes for invalid target", len(mem.writes) == 0)


def test_git_evidence_validation():
    print("test_git_evidence_validation")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        install_fakes(mod, mem, props, sess)
        # Canned git log (monkeypatch the collector).
        mod._collect_git = lambda days: [
            {"sha": "abc123def456", "date": now_iso(1)[:10], "author": "Chuck",
             "subject": "skills: fix the thing"}
        ]
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": [
                    {
                        "slug": "git-real-ref",
                        "title": "Proposal citing a real commit",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/x/skill.py"],
                        "evidence": ["git:abc123def456"],
                    },
                    {
                        "slug": "git-fake-ref",
                        "title": "Proposal citing a fake commit",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "files": ["skills/y/skill.py"],
                        "evidence": ["git:deadbeef0000"],
                    },
                ],
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        slugs = [p["slug"] for p in res["proposals_new"]]
        check("real git sha accepted", "git-real-ref" in slugs)
        check("invented git sha rejected", "git-fake-ref" not in slugs)


def test_jobs_input_includes_service_jobs():
    print("test_jobs_input_includes_service_jobs")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        # Capture the SQL the job query actually runs (D10: scheduled jobs
        # are service-identity; the input must include them, otherwise the
        # jobs input is always empty and friction lessons have no signal).
        conn = FakeConn(make_job_rows())
        seen: list[tuple[str, object]] = []
        orig_cursor = conn.cursor

        def cursor():
            c = orig_cursor()
            orig_exec = c.execute

            def execute(sql, args=None):
                seen.append((sql, args))
                return orig_exec(sql, args)

            c.execute = execute
            return c

        conn.cursor = cursor
        mod._db_conn = lambda: conn
        jobs = mod._collect_jobs("chuck", 7)
        check("job rows returned", len(jobs) == 4, str(len(jobs)))
        sql = " ".join(seen[0][0].split()) if seen else ""
        check(
            "query includes service-identity jobs (D10)",
            "'service'" in sql and "user_id" in sql,
            sql[:200],
        )


def make_kanban_rows():
    """ai_kanban rows (epoch-MILLIS timestamps) shaped like real MySQL rows.

    Returns (tasks, structured_events, log_events, usage):
      tasks:   (id, state, state_changed_at, qa_rounds, paused, owner, resolution)
      events:  (task_id, ts, type, payload_json_str)
      usage:   (task_id, owner, total_cost, tokens_in, tokens_out, n_calls)
    """
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    def ms(days_ago: float) -> int:
        return int(now_ms - days_ago * 86400 * 1000)

    tasks = [
        (28, "done", ms(0.2), 0, 0, "chuck", "published the album; verified at target"),
        (27, "running", ms(1.0), 3, 1, "chuck", None),
    ]
    structured = [
        (28, ms(0.2), "state", '{"from": "deploy", "to": "done"}'),
        (27, ms(0.3), "state", '{"to": "needs_attention", "from": "running", "reason": "QA exhausted after 2 rounds"}'),
        (27, ms(0.5), "qa", '{"pass": false, "round": 3, "feedback": "black tail"}'),
        (27, ms(0.6), "deploy", '{"status": "ok", "target": "/publish/x/"}'),
        (27, ms(0.65), "deploy", '{"status": "failed", "target": "/publish/y/", "detail": "deploy failed: target not found"}'),
        (27, ms(0.7), "merge", '{"branch": "task/27"}'),
    ]
    logs = [
        (27, ms(0.8), "log", '{"line": "[qa] [tool] bash failed in 702ms"}'),
        (27, ms(0.9), "log", '{"line": "OOM kill: retry with lower batch size"}'),
        (27, ms(1.0), "log", '{"line": "HTTP 500 from the pipeline endpoint"}'),
        # clean line: no friction pattern ("500ms"/"1280x480" must not match)
        (27, ms(1.1), "log", '{"line": "all good — rendered 1280x480 in 500ms"}'),
    ]
    usage = [
        (28, "chuck", 26.41, 900000, 12000, 340),
        (27, "chuck", 3.02, 120000, 1500, 41),
        (None, "chuck", 0.55, 40000, 500, 12),
    ]
    return tasks, structured, logs, usage


def test_kanban_collect():
    """_collect_kanban: window cutoff (epoch ms), row shaping, heartbeat
    exclusion (in SQL), friction log filtering, usage aggregation."""
    print("test_kanban_collect")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess)  # kanban down by default
        tasks, structured, logs, usage = make_kanban_rows()
        conn = FakeKanbanConn(tasks, structured, logs, usage)
        mod._kanban_conn = lambda: conn
        kb = mod._collect_kanban("chuck", 7)
        check("collector returns a dict", isinstance(kb, dict), str(type(kb)))
        # Window: every query carries the 7d cutoff in epoch MILLISECONDS.
        cutoffs = [a[0] for s, a in conn.queries if a]
        expected = (datetime.now(timezone.utc) - timedelta(days=7)).timestamp() * 1000
        check(
            "all 4 queries carry the 7d cutoff (epoch ms)",
            len(cutoffs) == 4 and all(abs(c - expected) < 60_000 for c in cutoffs),
            str([int(c) for c in cutoffs]),
        )
        sqls = " ".join(s for s, _ in conn.queries)
        check(
            "tasks window = created_at OR state_changed_at",
            "created_at >= %s or state_changed_at >= %s" in sqls,
            sqls[:200],
        )
        check(
            "event queries exclude heartbeat in SQL",
            "type in ('state', 'qa', 'deploy', 'merge')" in sqls and "type = 'log'" in sqls,
            sqls[:300],
        )
        # Tasks shaped.
        check(
            "tasks shaped (id/state/owner/qa_rounds/paused/resolution)",
            kb["tasks"][0]["id"] == "28" and kb["tasks"][0]["state"] == "done"
            and kb["tasks"][0]["qa_rounds"] == 0 and kb["tasks"][0]["paused"] is False
            and kb["tasks"][1]["paused"] is True and kb["tasks"][1]["resolution"] == "",
            str(kb["tasks"]),
        )
        check(
            "state_changed_at converted from epoch-ms to ISO",
            kb["tasks"][0]["state_changed_at"].startswith("20"),
            kb["tasks"][0]["state_changed_at"],
        )
        # Events: structured kept, friction logs kept, clean log dropped.
        types = [e["type"] for e in kb["events"]]
        check(
            "structured events kept (state/qa/deploy/merge)",
            {"state", "qa", "deploy", "merge"} <= set(types),
            str(types),
        )
        check(
            "state reason surfaced in detail (live payload shape)",
            any("QA exhausted after 2 rounds" in e["detail"] for e in kb["events"]),
            str([e["detail"] for e in kb["events"] if e["type"] == "state"]),
        )
        check(
            "failed deploy detail surfaced (live payload shape)",
            any(e["type"] == "deploy" and "deploy failed" in e["detail"] for e in kb["events"]),
            str([e["detail"] for e in kb["events"] if e["type"] == "deploy"]),
        )
        check(
            "friction log lines kept (3 of 4)",
            sum(1 for e in kb["events"] if e["type"] == "log") == 3,
            str([e["detail"] for e in kb["events"] if e["type"] == "log"]),
        )
        check(
            "clean log line (no friction) dropped",
            not any("1280x480" in e["detail"] for e in kb["events"]),
        )
        check("no heartbeat events emitted", "heartbeat" not in types)
        check("event cap honored", len(kb["events"]) <= mod.MAX_KANBAN_EVENTS)
        # Usage aggregation.
        check(
            "usage spend per task/owner (NULL task_id tolerated)",
            kb["usage"][0]["task_id"] == "28" and kb["usage"][0]["spend_usd"] == 26.41
            and kb["usage"][0]["owner"] == "chuck" and kb["usage"][2]["task_id"] == "",
            str(kb["usage"]),
        )
        check(
            "total spend = sum of groups",
            abs(kb["spend_usd"] - 29.98) < 0.001,
            str(kb["spend_usd"]),
        )
        check("conn closed (short-lived pattern)", conn.closed is True)


def test_kanban_friction_patterns():
    """The friction matcher: error/fail/retry/oom/timeout/HTTP 4xx-5xx —
    timing ("500ms") and dimensions ("1280x480"/"480p") must NOT match."""
    print("test_kanban_friction_patterns")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        f = mod._kanban_friction
        check("error matches", f('{"line": "build error at step 3"}'))
        check("fail matches (failed)", f('{"line": "bash failed in 702ms"}'))
        check("retry matches", f("retry attempt 2"))
        check("oom matches (case-insensitive)", f('{"line": "OOM kill"}'))
        check("timeout matches", f('{"line": "upstream timeout after 30s"}'))
        check("HTTP 500 matches", f('{"line": "got HTTP 500 from endpoint"}'))
        check("HTTP 404 matches", f('{"line": "404 not found"}'))
        check("clean line does not match", not f('{"line": "all good — done in 12s"}'))
        check("500ms does not match (timing, not a status code)",
              not f('{"line": "rendered in 500ms"}'))
        check("1280x480 does not match (dims, not a status code)",
              not f('{"line": "scaled to 1280x480"}'))
        check("480p does not match", not f('{"line": "output 480p"}'))
        check("None payload does not match", not f(None))


def test_kanban_db_down():
    """DB unreachable -> the input is skipped + noted in the digest; the
    run never fails (best-effort fifth input)."""
    print("test_kanban_db_down")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        install_fakes(mod, mem, props, sess)  # kanban down (default)
        check("_collect_kanban returns None when the DB is down",
              mod._collect_kanban("chuck", 7) is None)
        client = FakeClient(
            {"supersedes": [], "corrections": [], "lessons": [], "proposals": []}
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("run completes (no error)", "error" not in res, str(res.get("error")))
        check("digest notes the kanban skip", "kanban: SKIPPED" in res["report"],
              res["report"][-400:])
        check("result inputs.kanban is null", res["inputs"]["kanban"] is None)
        check("job log notes kanban down", any("kanban=down" in l for l in job.logs),
              str(job.logs))


def test_kanban_evidence_ref():
    """kanban:<card_id> ref form: accepted for a real card id from the
    KANBAN input; rejected for an invented id and when the DB is down."""
    print("test_kanban_evidence_ref")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        tasks, structured, logs, usage = make_kanban_rows()
        install_fakes(mod, mem, props, sess, kanban=(tasks, structured, logs, usage))
        client = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": [
                    {
                        "slug": "kanban-real-ref",
                        "title": "Proposal citing a real board card",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "prediction": "Measurable outcome; check next cycle",
                        "files": ["skills/x/skill.py"],
                        "evidence": ["kanban:27"],
                    },
                    {
                        "slug": "kanban-fake-ref",
                        "title": "Proposal citing an invented card",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "files": ["skills/y/skill.py"],
                        "evidence": ["kanban:999"],
                    },
                ],
            }
        )
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        slugs = [p["slug"] for p in res["proposals_new"]]
        check("real kanban card id accepted", "kanban-real-ref" in slugs, str(slugs))
        check("invented kanban card id rejected", "kanban-fake-ref" not in slugs, str(slugs))
        # DB down -> no kanban ref is valid (the KANBAN input is null).
        install_fakes(mod, mem, props, sess)  # kanban down
        client2 = FakeClient(
            {
                "supersedes": [],
                "corrections": [],
                "lessons": [],
                "proposals": [
                    {
                        "slug": "kanban-ref-db-down",
                        "title": "Proposal citing a card with the DB down",
                        "what": "x",
                        "why": "y",
                        "risk": "z",
                        "files": ["skills/z/skill.py"],
                        "evidence": ["kanban:27"],
                    },
                ],
            }
        )
        res2 = mod.run({"user": "chuck", "days": 7}, job, client2)
        check(
            "kanban ref rejected when the DB is down",
            "kanban-ref-db-down" not in [p["slug"] for p in res2["proposals_new"]],
            str(res2["proposals_new"]),
        )


def test_live_row_shape_proposals_module():
    """Regression test for the LIVE open-proposal dedup path (Phase 3).

    The real skills/runner/proposals.py module (NOT the FakeProposals
    stub) is exercised end-to-end with rows shaped exactly like real
    MySQL rows from the default pymysql cursor: 7-tuples
    (slug, title, evidence, target_files, status, created_at,
    reviewed_at) with the JSON columns as str / bytes / pre-parsed
    dict-list / NULL. The original bug (2026-11-08 dry run, job
    72afd0cfd2de): the module's ``def list`` shadowed the builtin
    ``list`` in the module globals, so ``isinstance(value, (dict,
    list))`` inside ``_row_to_dict`` raised "isinstance() arg 2 must be
    a type, a tuple of types, or a union" on every real row — the
    mocked unit tests never ran the real module's row conversion.
    """
    print("test_live_row_shape_proposals_module")
    import importlib.util as iul

    proposals_path = os.path.normpath(os.path.join(HERE, "..", "runner", "proposals.py"))
    check("real proposals module exists", os.path.isfile(proposals_path), proposals_path)
    spec = iul.spec_from_file_location("runner_proposals_live_test", proposals_path)
    mod = iul.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Guard against this class of bug: the module must not shadow the
    # builtin `list` (a module-level `def list` breaks isinstance() in
    # _row_to_dict's _json closure on every real row).
    check(
        "module does not shadow builtin list",
        "list" not in vars(mod),
        str(type(vars(mod).get("list"))),
    )

    # LIVE row shapes (pymysql default cursor): 7-tuples; the JSON
    # columns may come back as str (typical), bytes, pre-parsed
    # dict/list, or NULL (None); reviewed_at is NULL until a transition.
    live_rows = [
        (
            "str-json-row",
            "String JSON columns (typical pymysql shape)",
            '["user:2026-11-08 \\"private by default\\""]',
            '["agents-skills/memory-conventions/SKILL.md"]',
            "open",
            "2026-11-08T19:33:53.740885+00:00",
            None,
        ),
        (
            "bytes-json-row",
            "Bytes JSON columns",
            b'["job:abc-123"]',
            b'["skills/runner/main.py"]',
            "open",
            "2026-11-08T19:33:53.891466+00:00",
            None,
        ),
        (
            "parsed-json-row",
            "Pre-parsed JSON columns (dict/list)",
            ["memory:mem-1"],
            {"weird": True},
            "accepted",
            "2026-11-01T00:00:00+00:00",
            "2026-11-02T00:00:00+00:00",
        ),
        (
            "null-json-row",
            "NULL JSON columns",
            None,
            None,
            "dismissed",
            "2026-11-03T00:00:00+00:00",
            "2026-11-04T00:00:00+00:00",
        ),
    ]
    # Exercise the EXACT live path that failed in the 2026-11-08 dry
    # run: list_proposals() -> fetchall() -> _row_to_dict() -> _json().
    mod._DB_AVAILABLE = True
    mod._db_conn = lambda: FakeConn(live_rows)
    try:
        rows = mod.list_proposals(status=None, limit=50)
    except TypeError as exc:
        check("no isinstance TypeError on live rows", False, str(exc))
        return
    check("rows converted without error", len(rows) == 4, str(len(rows)))
    by_slug = {r["slug"]: r for r in rows}
    check(
        "str JSON columns parsed to list",
        by_slug["str-json-row"]["evidence"] == ['user:2026-11-08 "private by default"'],
        str(by_slug["str-json-row"]["evidence"]),
    )
    check(
        "bytes JSON columns parsed to list",
        by_slug["bytes-json-row"]["evidence"] == ["job:abc-123"],
        str(by_slug["bytes-json-row"]["evidence"]),
    )
    check(
        "pre-parsed JSON columns passed through",
        by_slug["parsed-json-row"]["evidence"] == ["memory:mem-1"]
        and by_slug["parsed-json-row"]["target_files"] == {"weird": True},
    )
    check(
        "NULL JSON columns stay None",
        by_slug["null-json-row"]["evidence"] is None
        and by_slug["null-json-row"]["target_files"] is None,
    )
    check(
        "status/created_at/reviewed_at preserved",
        by_slug["str-json-row"]["status"] == "open"
        and by_slug["str-json-row"]["reviewed_at"] is None
        and by_slug["parsed-json-row"]["reviewed_at"] == "2026-11-02T00:00:00+00:00",
    )
    # The skill's dedup call shape (status filter) must also work.
    mod._db_conn = lambda: FakeConn([live_rows[0]])
    open_rows = mod.list_proposals(status="open", limit=50)
    check(
        "status-filtered call (skill dedup path) works",
        len(open_rows) == 1 and open_rows[0]["slug"] == "str-json-row",
        str(open_rows),
    )


def test_open_proposal_dedup_live_module():
    """End-to-end: the skill's dedup input collector against the REAL
    proposals module (the exact call that logged
    "open-proposal query failed" in the 2026-11-08 live dry run)."""
    print("test_open_proposal_dedup_live_module")
    import importlib.util as iul

    proposals_path = os.path.normpath(os.path.join(HERE, "..", "runner", "proposals.py"))
    spec = iul.spec_from_file_location("runner_proposals_e2e_test", proposals_path)
    real = iul.module_from_spec(spec)
    spec.loader.exec_module(real)
    live_rows = [
        (
            "recent-activity-slow-run-optimization",
            "Optimize recent_activity slow runs",
            '["job:72afd0cfd2de"]',
            '["skills/recent_activity/skill.py"]',
            "open",
            "2026-11-08T19:33:53.891466+00:00",
            None,
        ),
    ]
    real._DB_AVAILABLE = True
    real._db_conn = lambda: FakeConn(live_rows)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        skill_mod = load_skill(tmp)
        sys.modules["proposals"] = real
        try:
            open_props = skill_mod._collect_open_proposals()
        finally:
            sys.modules.pop("proposals", None)
    check(
        "_collect_open_proposals returns live rows (no query failure)",
        isinstance(open_props, list) and len(open_props) == 1,
        str(open_props),
    )
    check(
        "live row slug + title surfaced for dedup",
        open_props and open_props[0]["slug"] == "recent-activity-slow-run-optimization"
        and open_props[0]["title"] == "Optimize recent_activity slow runs",
        str(open_props),
    )


def test_profile_bullet_promotion():
    """P1-1 promotion pipeline: candidate profile bullets are
    propose-only. Repeated corrections (>=2, real evidence) become
    digest candidates with the exact add command; steer candidates go
    through the proposals lifecycle (Tier C); low-count and invented-
    evidence candidates are rejected; the profile store is never written
    by the run."""
    print("test_profile_bullet_promotion")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        make_session_transcript(tmp, "chuck", "sess-promo-1")
        sess.ingests = [
            {"user_id": "chuck", "host": "mac", "session_id": "sess-promo-1",
             "ingested_at": now_iso(1)},
        ]
        install_fakes(mod, mem, props, sess)
        client = FakeClient({
            "supersedes": [], "corrections": [], "lessons": [],
            "proposals": [],
            "profile_bullets": [
                # Valid: >=2 occurrences + a real session ref.
                {"text": "Use triads (not power chords) for metal riffs.",
                 "kind": "preference", "field": "triads-for-metal",
                 "count": 3, "evidence": ["session:sess-promo-1"]},
                # Rejected: below the occurrence floor.
                {"text": "Likes a niche jazz fusion subgenre",
                 "kind": "preference", "field": "jazz-fusion",
                 "count": 1, "evidence": ["session:sess-promo-1"]},
                # Rejected: invented evidence ref.
                {"text": "Prefers dark mode everywhere",
                 "kind": "preference", "field": "dark-mode",
                 "count": 2, "evidence": ["session:sess-does-not-exist"]},
                # Steer: Tier C -> proposals lifecycle, never the profile.
                {"text": "If a request contradicts a stated goal, surface a "
                         "heads-up with a better path, then defer.",
                 "kind": "steer", "field": "steer-1",
                 "count": 2, "evidence": ["session:sess-promo-1"]},
            ],
        })
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        pbc = res.get("profile_bullet_candidates") or {}
        cands = pbc.get("candidates") or []
        check("valid candidate promoted (propose-only)",
              any(c["field"] == "triads-for-metal" for c in cands), str(cands))
        cand = next((c for c in cands if c["field"] == "triads-for-metal"), {})
        check("candidate carries count + evidence",
              cand.get("count") == 3
              and cand.get("evidence") == ["session:sess-promo-1"])
        check("low-count candidate rejected",
              not any(c["field"] == "jazz-fusion" for c in cands))
        check("invented-evidence candidate rejected",
              not any(c["field"] == "dark-mode" for c in cands))
        skipped = pbc.get("skipped") or []
        check("rejections reported with reasons",
              any("jazz-fusion" in s for s in skipped)
              and any("dark-mode" in s for s in skipped), str(skipped))
        steers = (pbc.get("steer_proposals") or {}).get("new") or []
        check("steer candidate routed to the proposals lifecycle",
              any(s["field"] == "steer-1" for s in steers), str(steers))
        check("steer proposal inserted (open)",
              any(i["slug"] == "profile-steer-steer-1"
                  and i["status"] == "open" for i in props.inserted),
              str(props.inserted))
        pfiles = list((tmp / "proposals").glob("*profile-steer-steer-1.md")) \
            if (tmp / "proposals").is_dir() else []
        check("steer proposal file written", bool(pfiles))
        if pfiles:
            txt = pfiles[0].read_text()
            check("proposal carries the human add command",
                  "cli/memory-profile.sh add steer-1" in txt)
            check("proposal is open (propose-only)", "- status: open" in txt)
            check("proposal names the rollback",
                  "cli/memory-profile.sh revert" in txt)
        # Propose-only guards: no profile-store writes, no memory fact
        # written FOR a candidate (candidates are not memories).
        check("no profile writes via the memory interface",
              all(w.get("source") != "profile" for w in mem.writes))
        digest = Path(res["artifact_path"]).read_text()
        check("digest has the candidates section",
              "## Profile bullet candidates" in digest)
        check("digest lists the candidate + add command",
              "triads-for-metal" in digest
              and "cli/memory-profile.sh add triads-for-metal" in digest)
        check("digest notes Tier C for steers",
              "Tier C" in digest and "profile-steer-steer-1" in digest)


def test_profile_bullet_dry_run_writes_nothing():
    """The dry-run mode previews steer candidates WITHOUT filing them
    (no proposal file, no DB row) — used over archived reflections."""
    print("test_profile_bullet_dry_run_writes_nothing")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess)
        inputs = {
            "date_str": "2026-12-13",
            "memories": [], "jobs": [], "git": [], "kanban": None,
            "sessions": [{"session_id": "sess-x"}],
            "open_proposals": [],
            "signals": {"failed": [], "retried": [], "cancelled": [],
                        "awaiting_approval": []},
        }
        analysis = {"profile_bullets": [
            {"text": "If a request contradicts a stated goal, heads-up then "
                     "defer to the user.",
             "kind": "steer", "field": "steer-9",
             "count": 2, "evidence": ["session:sess-x"]},
        ]}
        result = mod._apply_profile_bullets(
            "chuck", analysis, inputs, "2026-12-13", job=None, dry_run=True)
        steers = result["steer_proposals"]["new"]
        check("steer candidate previewed", any(s["field"] == "steer-9"
                                               for s in steers))
        check("dry-run preview marked", steers
              and steers[0]["proposal"].get("dry_run") is True)
        check("no proposal file written",
              not (tmp / "proposals").exists()
              or not list((tmp / "proposals").glob("*steer-9*")))
        check("no proposal DB row", not props.inserted)


def test_tier_log_wiring():
    """P1-4: Tier-A memory writes carry their evidence refs (tier_evidence)
    and Tier-C propose-only artifacts (proposals + steer proposals) are
    logged in the uniform tier log (surface=docs, tier=C, dismiss revert).
    The log grants nothing — the proposal lifecycle stays the only gate."""
    print("test_tier_log_wiring")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        make_session_transcript(tmp, "chuck", "sess-tier-1")
        sess.ingests = [
            {"user_id": "chuck", "host": "mac", "session_id": "sess-tier-1",
             "ingested_at": now_iso(1)},
        ]
        tl = FakeTierLog()
        install_fakes(mod, mem, props, sess, tierlog=tl)
        client = FakeClient({
            "supersedes": [
                {"text": "The backup job now runs at 02:30 UTC daily.",
                 "evidence": ["session:sess-tier-1"]},
            ],
            "corrections": [
                {"text": "Use triads (not power chords) for metal riffs.",
                 "evidence": ["session:sess-tier-1"], "count": 2},
            ],
            "lessons": [
                {"text": "verify the deploy window before merging",
                 "evidence": ["session:sess-tier-1"]},
            ],
            "proposals": [
                {"slug": "tier-log-probe", "title": "Tier log probe",
                 "what": "Probe the tier log wiring",
                 "why": "P1-4 audit", "risk": "Low",
                 "prediction": "Measurable outcome; check next cycle",
                 "files": ["skills/x/skill.py"],
                 "evidence": ["memory:mem-new-1"]},
            ],
            "profile_bullets": [
                {"text": "If a request contradicts a stated goal, surface a "
                         "heads-up with a better path, then defer.",
                 "kind": "steer", "field": "steer-tier-1",
                 "count": 2, "evidence": ["session:sess-tier-1"]},
            ],
        })
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        # (a) Tier-A memory writes carry tier_evidence.
        sup = [w for w in mem.writes if "02:30" in w["content"]]
        check("supersede stored", len(sup) == 1, str(len(sup)))
        if sup:
            check("supersede carries tier_evidence",
                  sup[0]["tier_evidence"] == ["session:sess-tier-1"],
                  str(sup[0].get("tier_evidence")))
        corr = [w for w in mem.writes if w["importance"] == "high"]
        check("correction stored", len(corr) == 1)
        if corr:
            check("correction carries tier_evidence",
                  corr[0]["tier_evidence"] == ["session:sess-tier-1"],
                  str(corr[0].get("tier_evidence")))
        les = [w for w in mem.writes
               if w["content"].startswith("Lesson (")]
        check("lesson stored", len(les) == 1, str(len(les)))
        if les:
            check("lesson carries tier_evidence",
                  les[0]["tier_evidence"] == ["session:sess-tier-1"],
                  str(les[0].get("tier_evidence")))
        # (b) Tier-C artifacts logged in the uniform tier log.
        ops = [(e["operation"], e["tier"], e["surface"]) for e in tl.entries]
        check("proposal_filed logged Tier C/docs",
              ("proposal_filed", "C", "docs") in ops, str(ops))
        entry = next((e for e in tl.entries
                      if e["operation"] == "proposal_filed"), {})
        check("proposal_filed evidence",
              entry.get("evidence") == ["memory:mem-new-1"],
              str(entry.get("evidence")))
        check("proposal_filed revert = dismiss",
              "cli/proposals.sh dismiss tier-log-probe"
              in entry.get("revert", ""), entry.get("revert", ""))
        check("steer_proposal_filed logged Tier C/docs",
              ("steer_proposal_filed", "C", "docs") in ops, str(ops))
        steer_entry = next((e for e in tl.entries
                            if e["operation"] == "steer_proposal_filed"), {})
        check("steer entry revert = dismiss",
              "cli/proposals.sh dismiss profile-steer-steer-tier-1"
              in steer_entry.get("revert", ""), steer_entry.get("revert", ""))
        # (c) The profile store was NOT written (propose-only unchanged).
        check("steer candidate still propose-only (no profile write)",
              any("profile-steer-steer-tier-1" in p.get("slug", "")
                  for p in props.inserted),
              str([p.get("slug") for p in props.inserted]))


def test_skill_lesson_routing_split():
    """P1-2 routing split: EXECUTION signals (skill_lessons) route to
    the skill-scoped lesson store as status=candidate Tier A writes;
    personal-preference signals keep the profile/memory paths; invented
    skills and evidence-less candidates are rejected; the loop never
    validates and never writes a SKILL.md."""
    print("test_skill_lesson_routing_split")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        mem.memories = make_memories()
        # The REAL lesson store module, redirected into the tmp dir.
        # (sys.modules['memory'] is a fake here, so load lessons.py via
        # importlib under its real package name 'memory.lessons' — the
        # fake 'memory' pkg object carries __path__ so the relative
        # `from . import tierlog` resolves to the real tierlog.py; the
        # skill's tierlog fake stays separate via sys.modules.)
        import importlib.util as _ilu
        lessons_dir = tmp / "lessons"
        memory_pkg_dir = (Path(SKILL_PATH).parent.parent / "runner"
                          / "memory")
        sys.modules["memory"].__path__ = [str(memory_pkg_dir)]
        _spec = _ilu.spec_from_file_location(
            "memory.lessons", str(memory_pkg_dir / "lessons.py"))
        lessons_mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(lessons_mod)
        sys.modules["memory.lessons"] = lessons_mod
        os.environ["MEMORY_LESSONS_DIR"] = str(lessons_dir)
        tl = FakeTierLog()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows(),
                      tierlog=tl)
        # Route the skill's lazy `from memory import lessons` to the
        # real module loaded above, and inject the fake tier log into
        # it (module-level override seam — prod value is None).
        sys.modules["memory"].lessons = lessons_mod
        lessons_mod._TIERLOG_OVERRIDE["module"] = tl
        client = FakeClient({
            "supersedes": [], "corrections": [], "lessons": [],
            "proposals": [], "profile_bullets": [],
            "skill_lessons": [
                # Valid: research_brief IS in the window's jobs (retried
                # pattern) + a real job ref.
                {"skill": "research_brief", "category": "execution",
                 "observation": "research_brief was re-run twice in one "
                                "week (retry storm).",
                 "recommendation": "Tighten research_brief input "
                                   "validation before the first run so "
                                   "re-runs stop happening.",
                 "evidence": ["job:job-retry-1"]},
                # Rejected: skill not in the window's jobs.
                {"skill": "not-a-real-skill",
                 "observation": "nothing",
                 "recommendation": "an actionable recommendation here",
                 "evidence": ["job:job-retry-1"]},
                # Rejected: no valid evidence ref.
                {"skill": "research_brief",
                 "observation": "nothing",
                 "recommendation": "an actionable recommendation here",
                 "evidence": ["job:invented-job-id"]},
            ],
        })
        job = FakeJob(user_id="service")
        res = mod.run({"user": "chuck", "days": 7}, job, client)
        check("no error", "error" not in res, str(res.get("error")))
        slc = res.get("skill_lesson_candidates") or {}
        cands = slc.get("candidates") or []
        check("valid execution signal routed to the lesson store",
              len(cands) == 1 and cands[0]["skill"] == "research_brief",
              str(cands))
        skipped = slc.get("skipped") or []
        check("invented skill rejected",
              any("not in the window" in s for s in skipped), str(skipped))
        check("invented evidence rejected",
              any("evidence" in s for s in skipped), str(skipped))
        # The store holds ONE candidate row for the valid lesson.
        rows = lessons_mod.load_lessons(lessons_dir)
        check("one candidate row stored", len(rows) == 1, str(rows))
        if rows:
            r = rows[0]
            check("row is candidate (loop never validates)",
                  r.get("status") == "candidate")
            check("skill key normalized",
                  r.get("skill") == "research-brief", str(r.get("skill")))
            check("evidence carried", r.get("evidence") == ["job:job-retry-1"])
        # Tier A uniform-log entry for the candidate write.
        ops = [(e["operation"], e["tier"], e["surface"]) for e in tl.entries]
        check("lesson_candidate logged Tier A/memory",
              ("lesson_candidate", "A", "memory") in ops, str(ops))
        # Personal path intact: the personal-memory lessons write path
        # still works when `lessons` (personal) output is present.
        check("result reports skill-lesson counts",
              "skill_lesson_candidates" in res)
        digest = Path(res["artifact_path"]).read_text()
        check("digest has the P1-2 section",
              "## Skill lesson candidates" in digest)
        check("digest names the candidate + validate path",
              "research_brief" in digest
              and "cli/memory-lessons.sh validate" in digest)
        check("digest notes propose-only posture",
              "never validates" in digest)
        # No SKILL.md touched anywhere (propose-only invariant).
        check("no proposals filed by the split", not props.inserted)
        lessons_mod._TIERLOG_OVERRIDE["module"] = None
        del os.environ["MEMORY_LESSONS_DIR"]


def test_skill_lesson_store_unavailable():
    """Degrade path: when memory.lessons cannot be imported the split
    reports the error in the result + digest; the run never fails and
    the personal lesson path is untouched."""
    print("test_skill_lesson_store_unavailable")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())
        client = FakeClient({
            "lessons": [{"text": "check inputs before re-running",
                         "evidence": ["job:job-fail-1"]}],
            "skill_lessons": [
                {"skill": "homelab_report",
                 "observation": "job failed with a timeout",
                 "recommendation": "raise the timeout or shard the report",
                 "evidence": ["job:job-fail-1"]},
            ],
        })
        # Break the lesson-store import (memory pkg has no lessons attr).
        orig = mod._lessons_store
        mod._lessons_store = lambda: None
        try:
            job = FakeJob(user_id="service")
            res = mod.run({"user": "chuck", "days": 7}, job, client)
        finally:
            mod._lessons_store = orig
        check("run completes despite store outage",
              "error" not in res, str(res.get("error")))
        slc = res.get("skill_lesson_candidates") or {}
        check("store outage reported",
              bool(slc.get("error")), str(slc))
        # The personal lesson path still wrote (no capability loss).
        les = [w for w in mem.writes if w["content"].startswith("Lesson (")]
        check("personal lessons path intact on degrade", len(les) == 1,
              str(les))


def test_trace_summary_input():
    """P2-1: the execution-trace summary is a first-class reflection
    input — _collect_trace_summary degrades to None when the runner
    module is unavailable, surfaces the aggregate when present, and the
    digest + analysis payload carry it (metadata only, never text)."""
    print("test_trace_summary_input")
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        mod = load_skill(tmp)
        mem, props, sess = FakeMemoryInterface(), FakeProposals(), FakeSessions()
        install_fakes(mod, mem, props, sess, job_rows=make_job_rows())

        # 1. Degrade: runner module absent -> None (run still works).
        check("trace summary degrades to None",
              mod._collect_trace_summary(7) is None)

        # 2. Present: a fake execution_traces module on sys.path-root.
        runner_root = Path(SKILL_PATH).parent.parent / "runner"
        sys.path.insert(0, str(runner_root))
        try:
            import importlib
            import execution_traces as et
            importlib.reload(et)
            store = tmp / "traces"
            os.environ["EXECUTION_TRACES_DIR"] = str(store)
            now = datetime.now(timezone.utc)

            class TJ:
                job_id = "job-tr-1"
                skill = "media_film"
                status = "failed"
                user_id = "chuck"
                run_id = "r"
                channel = "chat"
                created_at = (now - timedelta(minutes=5)).isoformat()
                completed_at = now.isoformat()
                error = "boom"
                artifact_path = None
                model_alias = None
                tool_bundle = None
                checkpoint = None
                dry_run = False

            et.record_job_terminal(TJ())
            summary = mod._collect_trace_summary(7)
            check("summary surfaced when the store has rows",
                  summary is not None and summary.get("jobs_total") == 1,
                  str(summary))
            check("summary is metadata only",
                  "messages" not in json.dumps(summary)
                  and "content" not in json.dumps(summary).replace(
                      "content_writer", ""))

            # 3. Full run: the analysis payload + digest carry it.
            captured: dict = {}

            class CapturingClient(FakeClient):
                def chat_completion(self, model, messages, **kw):
                    captured["user"] = messages[-1]["content"]
                    return super().chat_completion(model, messages, **kw)

            client = CapturingClient({
                "supersedes": [], "corrections": [], "lessons": [],
                "proposals": [], "profile_bullets": [], "skill_lessons": [],
            })
            job = FakeJob(user_id="service")
            res = mod.run({"user": "chuck", "days": 7}, job, client)
            check("run completes with trace input",
                  "error" not in res, str(res.get("error")))
            check("payload carries trace_summary",
                  '"trace_summary"' in captured.get("user", ""))
            check("payload carries the job row",
                  "media_film" in captured.get("user", ""))
            digest = Path(res["artifact_path"]).read_text()
            check("digest has the P2-1 traces line",
                  "traces (P2-1): 1 job terminal(s)" in digest,
                  digest[-600:])
        finally:
            sys.path.remove(str(runner_root))
            for m in list(sys.modules):
                if m == "execution_traces":
                    del sys.modules[m]
            os.environ.pop("EXECUTION_TRACES_DIR", None)


def main():
    tests = [
        test_zero_inputs,
        test_identity_d10,
        test_planted_correction,
        test_lessons_and_fallback,
        test_proposal_guardrails,
        test_proposal_dedup,
        test_staleness,
        test_no_out_of_scope_writes,
        test_invalid_target_user,
        test_git_evidence_validation,
        test_jobs_input_includes_service_jobs,
        test_kanban_collect,
        test_kanban_friction_patterns,
        test_kanban_db_down,
        test_kanban_evidence_ref,
        test_live_row_shape_proposals_module,
        test_open_proposal_dedup_live_module,
        test_profile_bullet_promotion,
        test_profile_bullet_dry_run_writes_nothing,
        test_tier_log_wiring,
        test_skill_lesson_routing_split,
        test_skill_lesson_store_unavailable,
        test_trace_summary_input,
    ]
    for fn in tests:
        fn()
    print()
    print(f"{'=' * 60}")
    print(f"PASS: {PASS}  FAIL: {FAIL}")
    if FAILURES:
        print("Failures:")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)


if __name__ == "__main__":
    main()