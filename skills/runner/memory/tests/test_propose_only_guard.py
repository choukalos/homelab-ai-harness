#!/usr/bin/env python3
"""Propose-only guard tests (TODO 4) — NO live services, NO mem0 required.

Proves the dreaming pipeline's propose-only invariant:

  1. bridge behavior: harness-flavored dream findings + auto-learn
     suggestions become well-formed OPEN proposal records (markdown
     file + best-effort DB row with status="open"); the runner's
     proposals module is NEVER asked to transition a proposal.
  2. idempotency / validation / kill switch: same-day re-runs never
     duplicate a proposal; suggestions without rationale or evidence
     are refused; MEMORY_DREAMER_PROPOSALS_ENABLED=false emits nothing.
  3. sandbox canary: a fixture dream+bridge run inside a fake repo root
     leaves every harness/behavior config canary byte-identical and
     creates files ONLY under the artifact + proposals dirs.
  4. skill wiring: memory_dreamer.run() emits proposals for both dream
     findings and profile-pass suggestions (hermetic fakes).
  5. static AST guard: the pipeline modules (dreaming, profile, consent,
     proposal_bridge, memory_dreamer/skill.py) contain no process
     spawning, no network imports, and no proposal-transition call —
     plus a SELF-CHECK proving the guard flags a synthetic module that
     DOES introduce a direct apply path (subprocess + transition), i.e.
     the guard test fails if a direct apply path is ever added.

Run with plain python3 (no pytest, no mem0):
    python3 skills/runner/memory/tests/test_propose_only_guard.py
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REPO_ROOT = os.path.abspath(os.path.join(RUNNER_ROOT, "..", ".."))
sys.path.insert(0, RUNNER_ROOT)

from memory import consent, dreaming, proposal_bridge  # noqa: E402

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
    "MEMORY_DREAMER_PROPOSALS_DIR", "MEMORY_DREAMER_PROPOSALS_ENABLED",
    "MEMORY_DREAMER_ARTIFACT_DIR",
)


def _env_patch(patch: dict):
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


def _consent_env():
    return {
        "MEMORY_USER_KEYS": "chuck=KEY_CHUCK,dylan=KEY_DYLAN,service=SVC",
        "MEMORY_HOUSEHOLD_ENABLED": "true",
    }


def _mem(id_, text, source="private", days_old=0, metadata=None, now=None):
    now = now or datetime.now(timezone.utc)
    ts = (now - timedelta(days=days_old)).isoformat()
    return {"id": id_, "text": text, "source": source,
            "created_at": ts, "updated_at": ts, "metadata": metadata or {}}


def _lister(memories):
    def _l(user_id, limit=50):
        assert user_id == "chuck", f"lister must be called as chuck, got {user_id}"
        return memories[:limit]
    return _l


# Supersede-stem pair (same stem, different lesson dates) => signal
# supersede_stem => harness-flavored (write-time dedupe guard missed a
# pair it should catch). 2 memories => thin_corpus gap ALSO fires =>
# two harness-flavored findings => two proposal keys.
def _fixture_memories(now=None):
    now = now or datetime.now(timezone.utc)
    return [
        _mem("m4", "Lesson (2026-11-01): job ran in one window -> tighten guard",
             days_old=100, now=now),
        _mem("m5", "Lesson (2026-12-01): job ran in one window -> tighten guard",
             days_old=1, now=now),
    ]


class _FakeProposals:
    """Stand-in for the runner's `proposals` module (sys.modules injection).

    Records every call. `insert` mimics the real signature; `transition`
    records that the pipeline tried to drive the lifecycle (a violation).
    """

    def __init__(self, insert_raises: bool = False, rows=None):
        self.inserts = []   # (slug, title, evidence, target_files, status, created_at)
        self.transitions = []
        self.list_calls = []
        self.rows = list(rows or [])
        self._insert_raises = insert_raises

    def list_proposals(self, status=None, limit=50):
        self.list_calls.append((status, limit))
        return [
            row for row in self.rows
            if status is None or row.get("status") == status
        ][:limit]

    def insert(self, slug, title, evidence, target_files,
               status="open", created_at=None):
        if self._insert_raises:
            raise RuntimeError("simulated MySQL down")
        self.inserts.append((slug, title, evidence, target_files, status, created_at))
        return True

    def transition(self, slug, new_status):
        self.transitions.append((slug, new_status))
        raise AssertionError("pipeline must NEVER call proposals.transition")


@contextlib.contextmanager
def _fake_proposals_module(insert_raises: bool = False, rows=None):
    fake = _FakeProposals(insert_raises=insert_raises, rows=rows)
    prev = sys.modules.get("proposals")
    sys.modules["proposals"] = fake
    try:
        yield fake
    finally:
        if prev is None:
            sys.modules.pop("proposals", None)
        else:
            sys.modules["proposals"] = prev


def _run_fixture_dream(tmp: Path, now: datetime) -> dreaming.DreamReport:
    """One fixture dream pass (thin corpus + supersede-stem duplicate pair)."""
    return dreaming.run_dream_pass(
        "chuck", lister=_lister(_fixture_memories(now)),
        cfg=dreaming.DreamConfig(staleness_flag_days=90),
        artifact_dir=tmp / "artifacts", now=now,
    )


# ── 1. Bridge behavior: open proposal records ────────────────────────
def test_bridge_emits_open_proposals():
    print("bridge: harness-flavored findings -> open proposal records:")
    now = datetime(2026, 12, 12, 3, 0, 0, tzinfo=timezone.utc)
    env = dict(_consent_env())
    env.update({
        "MEMORY_DREAMER_PROPOSALS_ENABLED": "true",
        "MEMORY_DREAMER_PROPOSALS_DIR": "/should/never/be/used",
    })
    with _env_patch(env), tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        report = _run_fixture_dream(tmp, now)
        check("fixture produces harness-flavored findings",
              sum(1 for f in report.findings if f.get("propose_only")) >= 2,
              f"{sum(1 for f in report.findings if f.get('propose_only'))} propose_only findings")
        with _fake_proposals_module() as fake:
            res = proposal_bridge.emit_from_report(
                report, "chuck", proposals_dir=tmp / "proposals", now=now)
        check("two proposals emitted (capture-coverage + dedupe-detection)",
              len(res["new"]) == 2, json.dumps(res["new"], indent=1)[:600])
        check("no errors", not res["errors"], str(res["errors"]))
        check("DB row written (fake index up)", res["db"] is True)
        # Record shape: type, rationale, evidence, scope, status.
        for p in res["new"]:
            check(f"proposal {p['slug']}: status open", p["status"] == "open")
            check(f"proposal {p['slug']}: type harness-behavior", p["type"] == "harness-behavior")
            check(f"proposal {p['slug']}: has rationale", bool(p.get("rationale")))
            check(f"proposal {p['slug']}: has evidence refs", bool(p["evidence"]))
            check(f"proposal {p['slug']}: scope recorded", p["scope"] in ("personal", "private"))
            check(f"proposal {p['slug']}: tier in 1..3", p["tier"] in (1, 2, 3))
        # DB calls: insert(open) only, transition never.
        check("proposals.insert called twice", len(fake.inserts) == 2, str(fake.inserts))
        check("all inserts status=open",
              all(i[4] == "open" for i in fake.inserts), str(fake.inserts))
        check("transition NEVER called", not fake.transitions)
        # Files on disk: well-formed markdown.
        pdir = tmp / "proposals"
        files = sorted(pdir.glob("2026-12-12-*.md"))
        check("two proposal files written", len(files) == 2, str(files))
        for f in files:
            text = f.read_text()
            check(f"{f.name}: status line open", "- status: open" in text)
            check(f"{f.name}: type line", "- type: harness-behavior" in text)
            check(f"{f.name}: What section", "## What" in text)
            check(f"{f.name}: Why/evidence section", "## Why (rationale + evidence)" in text)
            check(f"{f.name}: Risk section", "## Risk + rollback" in text)
            check(f"{f.name}: Files touched section", "## Files touched" in text)
            check(f"{f.name}: evidence refs present", "- m4" in text or "- m5" in text
                  or "dreamer-report:" in text)
            check(f"{f.name}: propose-only footer", "NEVER applies" in text)


def test_bridge_validation_and_switches():
    print("bridge: validation, idempotency, kill switch, file-only mode:")
    now = datetime(2026, 12, 12, 3, 0, 0, tzinfo=timezone.utc)
    env = dict(_consent_env())
    env["MEMORY_DREAMER_PROPOSALS_ENABLED"] = "true"
    with _env_patch(env), tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        report = _run_fixture_dream(tmp, now)
        with _fake_proposals_module() as fake:
            # (a) invalid suggestions refused: no evidence / no rationale / no key.
            res = proposal_bridge.emit_from_report(
                dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
                "chuck",
                suggestions=[
                    {"key": "no-evidence", "rationale": "r", "evidence": []},
                    {"key": "no-rationale", "rationale": "", "evidence": ["x"]},
                    {"key": "   ", "rationale": "r", "evidence": ["x"]},
                    {"key": "valid-one", "rationale": "r", "evidence": ["mem:m1"],
                     "tier": 9, "scope": "personal"},
                ],
                proposals_dir=tmp / "proposals", now=now)
            check("invalid suggestions skipped (3)", len(res["skipped"]) == 3, str(res["skipped"]))
            check("valid suggestion emitted (tier clamped to 2)",
                  len(res["new"]) == 1 and res["new"][0]["tier"] == 2, str(res["new"]))
            check("slug tier matches clamped tier",
                  res["new"][0]["slug"].startswith("tier2-"), res["new"][0]["slug"])
            check("fallback report ref never used when evidence given",
                  res["new"][0]["evidence"] == ["mem:m1"])
            # (b) idempotency: re-emit on the same day skips existing files.
            res2 = proposal_bridge.emit_from_report(
                dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
                "chuck",
                suggestions=[{"key": "valid-one", "rationale": "r", "evidence": ["mem:m1"]}],
                proposals_dir=tmp / "proposals", now=now)
            check("same-day re-run does not duplicate",
                  len(res2["new"]) == 0 and len(res2["skipped"]) == 1, str(res2))
            # (c) kill switch.
            with _env_patch({"MEMORY_DREAMER_PROPOSALS_ENABLED": "false"}):
                res3 = proposal_bridge.emit_from_report(
                    report, "chuck", proposals_dir=tmp / "proposals2", now=now)
            check("kill switch emits nothing", not res3["new"] and res3["skipped"], str(res3))
            check("kill switch wrote no files", not (tmp / "proposals2").exists())
            # (d) persist=False emits nothing.
            res4 = proposal_bridge.emit_from_report(
                report, "chuck", proposals_dir=tmp / "proposals3", now=now, persist=False)
            check("persist=False emits nothing", not res4["new"] and res4["skipped"])
            # (e) DB down => file-only mode, no crash.
        with _env_patch(env), tempfile.TemporaryDirectory() as td2:
            tmp2 = Path(td2)
            report2 = _run_fixture_dream(tmp2, now)
            with _fake_proposals_module(insert_raises=True):
                res5 = proposal_bridge.emit_from_report(
                    report2, "chuck", proposals_dir=tmp2 / "proposals", now=now)
            check("DB down: files still written", len(res5["new"]) == 2, str(res5))
            check("DB down: db flag False", res5["db"] is False)
            check("DB down: no errors raised into caller", not res5["errors"], str(res5))


# ── 3. Sandbox canary: nothing outside artifact+proposals changes ────
CANARIES = (
    ".env",
    "compose/compose.skill-runner.yml",
    "litellm/config.yml",
    "scheduler/schedules.json",
    "skills/memory_dreamer/skill.yml",
    "skills/harness_reflection/skill.py",
    "proposals/README.md",
)


def _snapshot(root: Path):
    snap = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            snap[str(p.relative_to(root))] = (p.read_bytes(), p.stat().st_mtime_ns)
    return snap


def test_bridge_cross_day_dedupe():
    print("bridge: cross-day open-proposal dedupe:")
    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)
    suggestion = {
        "key": "valid-one",
        "rationale": "review this finding",
        "evidence": ["mem:m1"],
    }
    with tempfile.TemporaryDirectory() as td, _fake_proposals_module():
        base = Path(td) / "proposals"
        first = proposal_bridge.emit_from_report(
            dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
            "chuck", suggestions=[suggestion], proposals_dir=base, now=now,
        )
        later = proposal_bridge.emit_from_report(
            dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
            "chuck", suggestions=[suggestion], proposals_dir=base,
            now=now + timedelta(days=1),
        )
        check("initial proposal emitted", len(first["new"]) == 1, str(first))
        check("same evidence on a later day is suppressed",
              len(later["new"]) == 0 and any(
                  "evidence already open" in item for item in later["skipped"]
              ), str(later))
        different = dict(suggestion, evidence=["mem:m2"])
        different_result = proposal_bridge.emit_from_report(
            dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
            "chuck", suggestions=[different], proposals_dir=base,
            now=now + timedelta(days=1),
        )
        check("different evidence on a later day is still emitted",
              len(different_result["new"]) == 1, str(different_result))

    rows = [{
        "slug": "tier2-dreamer-dedupe-detection-chuck-20261222",
        "title": "dreamer: review write-time dedupe detection gap",
        "evidence": ["m4", "m5"],
        "status": "open",
    }]
    with tempfile.TemporaryDirectory() as td, _fake_proposals_module(rows=rows) as fake:
        suggestion = {
            "key": "dedupe-detection",
            "title": "dreamer: review write-time dedupe detection gap",
            "rationale": "review the dedupe policy",
            "evidence": ["m4", "m5"],
        }
        result = proposal_bridge.emit_from_report(
            dreaming.DreamReport(user_id="chuck", generated_at=now.isoformat()),
            "chuck", suggestions=[suggestion], proposals_dir=Path(td) / "proposals",
            now=now + timedelta(days=12),
        )
        check("DB open row suppresses same evidence on a later day",
              len(result["new"]) == 0 and any(
                  "evidence already open" in item for item in result["skipped"]
              ), str(result))
        check("cross-day dedupe remains read-only",
              not fake.transitions and len(fake.list_calls) == 1, str(fake.list_calls))


def test_sandbox_no_direct_mutation():
    print("sandbox: fixture dream+bridge run cannot touch harness/behavior config:")
    now = datetime(2026, 12, 12, 3, 0, 0, tzinfo=timezone.utc)
    env = dict(_consent_env())
    env["MEMORY_DREAMER_PROPOSALS_ENABLED"] = "true"
    with _env_patch(env), tempfile.TemporaryDirectory() as td:
        root = Path(td) / "repo"
        for c in CANARIES:
            p = root / c
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"# canary {c}\n# original content\n")
        (root / "data" / "artifacts").mkdir(parents=True)
        (root / "proposals").mkdir(exist_ok=True)
        before = _snapshot(root)
        with _fake_proposals_module():
            report = dreaming.run_dream_pass(
                "chuck", lister=_lister(_fixture_memories(now)),
                cfg=dreaming.DreamConfig(staleness_flag_days=90),
                artifact_dir=root / "data" / "artifacts", now=now)
            res = proposal_bridge.emit_from_report(
                report, "chuck", proposals_dir=root / "proposals", now=now)
        after = _snapshot(root)
        check("canaries unchanged (content + mtime)",
              all(after.get(k) == v for k, v in before.items()),
              str([k for k, v in before.items() if after.get(k) != v]))
        check("nothing deleted", all(k in after for k in before))
        new_files = sorted(set(after) - set(before))
        allowed_prefixes = ("data/artifacts/", "proposals/")
        check("new files only under artifact/proposals dirs",
              all(any(nf.startswith(pref) for pref in allowed_prefixes)
                  for nf in new_files), str(new_files))
        check("proposals were actually emitted (fixture is non-trivial)",
              len(res["new"]) >= 1, str(res["new"]))


# ── 4. Skill wiring (hermetic) ───────────────────────────────────────
def test_skill_wiring():
    print("wiring: memory_dreamer.run() routes findings+suggestions to proposals only:")
    now = datetime(2026, 12, 12, 3, 0, 0, tzinfo=timezone.utc)
    env = dict(_consent_env())
    env["MEMORY_DREAMER_PROPOSALS_ENABLED"] = "true"
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        env["MEMORY_DREAMER_PROPOSALS_DIR"] = str(tmp / "proposals")
        env["MEMORY_DREAMER_ARTIFACT_DIR"] = str(tmp / "artifacts")
        skill_path = Path(REPO_ROOT) / "skills" / "memory_dreamer" / "skill.py"
        spec = importlib.util.spec_from_file_location("memory_dreamer_skill", skill_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        from memory import profile as _profile_mod
        real_dream = dreaming.run_dream_pass
        real_profile = _profile_mod.run_profile_pass

        def fake_dream(user, persist=True, **kw):
            rep = dreaming.DreamReport(user_id=user, generated_at=now.isoformat())
            rep.findings.append({
                "type": "gap", "gap": "thin_corpus", "detail": "fixture thin corpus",
                "evidence": [], "scope": "personal", "propose_only": True,
                "harness_implication": "fixture capture gap",
            })
            return rep

        def fake_profile(user, persist=True, **kw):
            return {"user_id": user, "created": [], "updated": [], "unchanged": [],
                    "skipped": [], "denied": [], "errors": [],
                    "harness_suggestions": [
                        {"key": "profile-churn", "rationale": "fixture auto-learn signal",
                         "evidence": ["mem:m9"], "scope": "personal", "tier": 2},
                    ]}

        dreaming.run_dream_pass = fake_dream
        _profile_mod.run_profile_pass = fake_profile
        try:
            with _env_patch(env), _fake_proposals_module() as fake:
                out = mod.run({"user": "chuck", "persist": True})
        finally:
            dreaming.run_dream_pass = real_dream
            _profile_mod.run_profile_pass = real_profile

        check("skill ran without error", "error" not in out, str(out.get("error")))
        check("summary mentions proposals", "proposals:" in out.get("summary", ""),
              out.get("summary", ""))
        check("two inserts (dream finding + profile suggestion)",
              len(fake.inserts) == 2, str(fake.inserts))
        check("both inserts status=open", all(i[4] == "open" for i in fake.inserts))
        check("dream finding key present in a slug",
              any("capture-coverage" in i[0] for i in fake.inserts), str(fake.inserts))
        check("profile suggestion key present in a slug",
              any("profile-churn" in i[0] for i in fake.inserts), str(fake.inserts))
        check("transition NEVER called from the skill path", not fake.transitions)
        # Proposal files landed in the env-dir proposals location only.
        pdir = tmp / "proposals"
        pfiles = sorted(pdir.glob("*.md")) if pdir.exists() else []
        check("proposal files written under the env proposals dir",
              len(pfiles) == 2, str(pfiles))


# ── 5. Static AST guard + self-check ─────────────────────────────────
FORBIDDEN_IMPORTS = {
    "subprocess", "shutil", "socket", "telnetlib", "ftplib",
    "requests", "urllib.request", "urllib", "http.client", "http",
}
FORBIDDEN_ATTR_CALLS = {"system", "popen", "execve", "execv", "execl",
                        "spawnl", "spawnv", "fork", "kill", "remove"}
# NOTE: os.remove/os.unlink — profile.py legitimately unlinks its own
# atomic-write tmp file, so `remove`/`unlink` are NOT forbidden; the
# sandbox canary test is the behavioral backstop for destructive writes.
FORBIDDEN_ATTR_CALLS -= {"remove"}
FORBIDDEN_CALL_NAMES = {"transition", "mark_applied", "apply_proposal"}

PIPELINE_MODULES = (
    Path(RUNNER_ROOT) / "memory" / "dreaming.py",
    Path(RUNNER_ROOT) / "memory" / "profile.py",
    Path(RUNNER_ROOT) / "memory" / "consent.py",
    Path(RUNNER_ROOT) / "memory" / "proposal_bridge.py",
    Path(RUNNER_ROOT) / "memory" / "synthesis.py",
    # P1-4 (2026-12-13): the uniform tier log + the steering gate join the
    # audited pipeline — neither may ever grow exec/shell/network capability
    # or call a proposal-transition function.
    Path(RUNNER_ROOT) / "memory" / "tierlog.py",
    Path(RUNNER_ROOT) / "memory" / "steering.py",
    # P1-2 (2026-12-13): the skill-scoped lesson store joins the audited
    # pipeline — it may never grow exec/shell/network capability, edit a
    # SKILL.md, or transition a proposal (validated shared lessons become
    # SKILL.md edits only through the proposals/ lifecycle, by a human).
    Path(RUNNER_ROOT) / "memory" / "lessons.py",
    # P2-1 (2026-12-13): the execution-trace store joins the audited
    # pipeline — it may never grow exec/shell/network capability or call a
    # proposal-transition function (traces are observability data, not a
    # write surface into the harness).
    Path(RUNNER_ROOT) / "execution_traces.py",
    # P2-2 (2026-12-13): the quality-gate evaluator joins the audited
    # pipeline — it is a VERIFIER and must stay outside the loop: no
    # exec/shell/network capability, no proposal transitions, no write
    # surface (rubric edits are code-reviewed changes, never runtime).
    Path(RUNNER_ROOT) / "quality_gates.py",
    # P2-4 (2026-12-13): the monthly doc-gardener joins the audited
    # pipeline — it is PROPPOSE-ONLY by design (its only writes are
    # proposal files + best-effort index rows): no exec/shell/network
    # capability, no proposal transitions, no write surface beyond
    # proposals/ + its artifact dir.
    Path(REPO_ROOT) / "skills" / "harness_gardener" / "skill.py",
    Path(REPO_ROOT) / "skills" / "memory_dreamer" / "skill.py",
)


def audit_source(source: str, label: str = "<source>") -> list:
    """Return a list of propose-only violations found in one source string."""
    violations = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"{label}: unparseable source: {exc}"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if alias.name in FORBIDDEN_IMPORTS or root in FORBIDDEN_IMPORTS:
                    violations.append(f"{label}:{node.lineno}: forbidden import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if mod in FORBIDDEN_IMPORTS or root in FORBIDDEN_IMPORTS:
                violations.append(f"{label}:{node.lineno}: forbidden import {mod}")
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                if f.attr in FORBIDDEN_ATTR_CALLS:
                    violations.append(f"{label}:{node.lineno}: forbidden call .{f.attr}()")
                if f.attr in FORBIDDEN_CALL_NAMES:
                    violations.append(f"{label}:{node.lineno}: forbidden lifecycle call .{f.attr}()")
            elif isinstance(f, ast.Name) and f.id in FORBIDDEN_CALL_NAMES:
                violations.append(f"{label}:{node.lineno}: forbidden call {f.id}()")
    return violations


def test_ast_guard_and_selfcheck():
    print("AST guard: pipeline is free of apply paths; guard flags a bad module:")
    total = []
    for path in PIPELINE_MODULES:
        check(f"{path.name} exists", path.is_file())
        viols = audit_source(path.read_text(), label=path.name)
        check(f"{path.name}: no forbidden imports/calls", not viols, "; ".join(viols))
        total += viols
    # Bridge-specific: no status other than "open" may ever be written.
    bridge_src = (Path(RUNNER_ROOT) / "memory" / "proposal_bridge.py").read_text()
    check("bridge: only STATUS_OPEN constant for records",
          'STATUS_OPEN = "open"' in bridge_src and '"applied"' not in bridge_src
          and '"accepted"' not in bridge_src and '"dismissed"' not in bridge_src)
    # SELF-CHECK: a synthetic module WITH a direct apply path must FAIL
    # the guard — this is the proof the guard test fails if a direct
    # apply path is ever introduced.
    bad = '''
import subprocess
import proposals

def apply_it(slug):
    subprocess.run(["./homelab.sh", "rebuild", "skill-only"], check=True)
    os.system("docker restart skill-runner")
    proposals.transition(slug, "applied")
'''
    viols = audit_source(bad, label="<synthetic-bad>")
    check("self-check: guard FLAGS a synthetic direct-apply module",
          len(viols) >= 3, str(viols))
    check("self-check: flags subprocess import",
          any("subprocess" in v for v in viols))
    check("self-check: flags os.system call", any("system" in v for v in viols))
    check("self-check: flags proposals.transition",
          any("transition" in v for v in viols))


def main():
    test_bridge_emits_open_proposals()
    test_bridge_validation_and_switches()
    test_bridge_cross_day_dedupe()
    test_sandbox_no_direct_mutation()
    test_skill_wiring()
    test_ast_guard_and_selfcheck()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({FAIL} failed: {FAILURES})")
        sys.exit(1)
    print(f"RESULT: ALL PASS ({PASS} checks)")


if __name__ == "__main__":
    main()