#!/usr/bin/env python3
"""harness_gardener skill — monthly doc-gardener (harness_todo.md P2-4).

Purpose (OpenAI's doc-gardener pattern, propose-only):
  Once a month, scan for harness rot and file FIX-UP PROPOSALS — never
  edits. Two deterministic signal sources + an optional LLM pass:

    1. PROVENANCE REGISTRY STALENESS — parse docs/harness/PROVENANCE.md
       (the P2-4 one-line-per-guard/skill/hook registry); any entry
       whose "re-check when" DATE has lapsed becomes a finding: the
       entry's provenance line is rot and a human (or a Chuck-accepted
       proposal) must refresh it. The gardener NEVER edits the registry.
    2. HARNESS-CAUSED ERRATIC BEHAVIOR — the execution-trace store
       (skills/runner/execution_traces.py, P2-1): a skill with >=
       MIN_TRACE_FAILURES failed/interrupted jobs in the window, or a
       gateway tool-failure ratio over the threshold, becomes a finding
       (investigate + propose a fix-up through the proposals lifecycle).

  PRUNE-BEFORE-PLANT (harness_todo.md P2-4 + Principle 2): any proposal
  whose action is prune/delete/retire/merge MUST carry at least one
  P0-1 evidence ref (golden:<...> or ablation:<...>) — without it the
  proposal is DROPPED in code, not just discouraged. Golden refs are
  only valid when a golden-run artifact (evals/results/latest.json)
  actually exists; ablation refs only when docs/harness/ABLATION.md
  exists. No P0-1 evidence, no pruning — ever.

  An optional LLM pass (same plumbing as harness_reflection: one
  chat_completion call, strict JSON, deterministic guardrails applied
  to the output afterward) may add fix-up proposals synthesized from
  the findings — at most MAX_LLM_PROPOSALS on top of the deterministic
  findings, hard cap MAX_PROPOSALS total per run.

Identity/permissions:
  - The job writes ONLY to the proposals/ repo dir (proposal files +
    best-effort DB rows with status="open") and its own artifact dir.
    It never edits docs/, skills/, configs, or anything else — the
    read-only repo mount + the code enforce this.
  - Every filed proposal is logged in the uniform tier log as a Tier-C
    propose-only artifact (P1-4). The proposals lifecycle is the ONLY
    approval gate; this skill never transitions a proposal.
  - All writes are best-effort; a failed write never fails the job.
  - Max runtime: 300 seconds.

Scheduling: monthly (see skill.yml + the scheduler/schedules.json entry
`monthly-harness-gardener`, staged DISABLED — enabling is Chuck's
batched-activation decision; the reflection plumbing is identical:
scheduler -> dispatch_fn -> run(params, job, client)).

Provenance (docs/harness/PROVENANCE.md): exists because P2-4
(2026-12-13): rot control — registry staleness + trace failure clusters
become fix-up proposals (propose-only, prune-before-plant with P0-1
evidence). Re-check when the registry format or trace summary shape
changes (backstop 2027-06-30).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("skill.harness_gardener")

# ---------------------------------------------------------------------------
# Configuration (env NAMES only — no secret values anywhere)
# ---------------------------------------------------------------------------

DEFAULT_REPO = os.environ.get("HARNESS_GARDENER_REPO", "/home/chuck/homelab")
REPO = Path(os.environ.get("HARNESS_GARDENER_REPO", DEFAULT_REPO))
REGISTRY_PATH = Path(
    os.environ.get("HARNESS_GARDENER_REGISTRY", str(REPO / "docs" / "harness" / "PROVENANCE.md"))
)
PROPOSALS_DIR = Path(
    os.environ.get("HARNESS_GARDENER_PROPOSALS_DIR", str(REPO / "proposals"))
)
ARTIFACT_DIR = Path(
    os.environ.get(
        "HARNESS_GARDENER_ARTIFACT_DIR",
        "/home/chuck/data/media/homelab_reports/harness_gardener",
    )
)
EVAL_RESULTS_DIR = Path(
    os.environ.get("HARNESS_GARDENER_EVAL_RESULTS", str(REPO / "evals" / "results"))
)
ABLATION_DOC = Path(
    os.environ.get("HARNESS_GARDENER_ABLATION_DOC", str(REPO / "docs" / "harness" / "ABLATION.md"))
)
MODEL_ALIAS = os.environ.get("HARNESS_GARDENER_MODEL_ALIAS") or os.environ.get("HARNESS_DEFAULT_MODEL") or "matrix-coder"
MAX_PROPOSALS = int(os.environ.get("HARNESS_GARDENER_MAX_PROPOSALS", "5"))
MAX_LLM_PROPOSALS = int(os.environ.get("HARNESS_GARDENER_MAX_LLM_PROPOSALS", "2"))
MAX_DETERMINISTIC_PROPOSALS = int(
    os.environ.get("HARNESS_GARDENER_MAX_DETERMINISTIC", "3"))
TRACE_DAYS = int(os.environ.get("HARNESS_GARDENER_TRACE_DAYS", "30"))
MIN_TRACE_FAILURES = int(os.environ.get("HARNESS_GARDENER_MIN_TRACE_FAILURES", "3"))
MIN_TOOL_CALLS = int(os.environ.get("HARNESS_GARDENER_MIN_TOOL_CALLS", "10"))
TOOL_FAIL_RATIO = float(os.environ.get("HARNESS_GARDENER_TOOL_FAIL_RATIO", "0.5"))

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
EVIDENCE_RE = re.compile(r"^(registry|trace|golden|ablation):[A-Za-z0-9._#=/\-]+$")

# Actions that remove/merge capability or content — the prune gate.
PRUNE_ACTIONS = {"prune", "delete", "retire", "merge"}

# Files a gardener proposal may NEVER target (same invariants as
# harness_reflection: privacy + no-restart standing rule + secrets).
FORBIDDEN_FILE_RE = re.compile(
    r"(^|/)\.env(\.|$)|^compose/|docker-compose|(^|/)docker\.yml($|\.)"
    r"|^litellm/|qdrant|MEMORY_HOUSEHOLD|privacy",
    re.IGNORECASE,
)

ANALYSIS_PROMPT = """You are the monthly harness doc-gardener for a personal homelab assistant.
You are PROPPOSE-ONLY: you never apply changes, never edit files, never restart services.

You are given FINDINGS from deterministic scans:
- registry_stale: a docs/harness/PROVENANCE.md provenance entry whose re-check date lapsed
- trace_failure_cluster: a skill with repeated failed/interrupted jobs in the window
- tool_fail_ratio: the gateway tool-failure ratio over threshold

For each finding you judge worth a fix-up, return ONE proposal. Return STRICT JSON
(no markdown fences, no commentary):
{{
  "proposals": [{{"slug": "<gardener-kebab-slug>", "title": "<one line>",
                  "what": "<concrete fix-up instruction>", "why": "<evidence summary>",
                  "risk": "<risk + rollback>", "action": "fix|investigate|prune",
                  "files": ["<repo-relative paths, may be empty for investigate>"],
                  "evidence": ["<ref from the findings below — never invent refs>"]}}]
}}

Rules:
- AT MOST {max_llm} proposals; skip findings that need no change.
- Evidence refs: ONLY the refs listed with each finding (registry:<path>#..., trace:<skill>).
- "prune"/"delete"/"retire"/"merge" actions require a golden: or ablation: evidence ref
  (P0-1 evidence) — the code drops any prune proposal without one, so do not propose them
  unless you actually have such a ref.
- Never target .env, compose/, litellm/, or memory privacy files.
- If no finding needs a proposal, return {{"proposals": []}}.

FINDINGS:
{findings}"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return s[:64].strip("-")


# ---------------------------------------------------------------------------
# Signal 1: provenance registry staleness
# ---------------------------------------------------------------------------


def parse_registry(text: str) -> list[dict]:
    """Parse the PROVENANCE.md markdown table (self-contained; the
    evals/provenance.py validator owns the full contract — this parse is
    deliberately lenient and degrades to [] on any problem)."""
    rows: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 4:
            continue
        if cells[0].lower() == "surface" or set(cells[0]) <= set("-: "):
            continue
        path = cells[1].strip("`")
        if not path or path.startswith("external:"):
            continue
        rows.append({"surface": cells[0], "path": path,
                     "because": cells[2], "recheck": cells[3]})
    return rows


def _collect_registry(rows: list[dict], now: Optional[datetime] = None) -> list[dict]:
    """Registry entries whose re-check DATE has lapsed -> findings."""
    now = now or _now()
    today = now.strftime("%Y-%m-%d")
    findings: list[dict] = []
    for r in rows:
        m = DATE_RE.search(r["recheck"])
        if not m:
            continue  # condition-based re-checks never lapse by date
        if m.group(0) < today:
            findings.append(
                {
                    "kind": "registry_stale",
                    "path": r["path"],
                    "surface": r["surface"],
                    "recheck": r["recheck"],
                    "lapsed": m.group(0),
                    "evidence": f"registry:{r['path']}#recheck={m.group(0)}",
                }
            )
    return findings


# ---------------------------------------------------------------------------
# Signal 2: harness-caused erratic behavior (execution traces, P2-1)
# ---------------------------------------------------------------------------


def _collect_trace_summary(days: int) -> Optional[dict]:
    """Degrades to None when the store module is unavailable (standalone
    runs) or the window is empty — the run proceeds without it."""
    try:
        import execution_traces  # lazy: runner module

        summary = execution_traces.trace_summary(days=days)
        if not summary or summary.get("jobs_total", 0) == 0:
            return None
        return summary
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_gardener: trace summary unavailable: %s", exc)
        return None


def _trace_findings(summary: Optional[dict]) -> list[dict]:
    findings: list[dict] = []
    if not summary:
        return findings
    for skill, failed in (summary.get("worst_failure_skills") or []):
        if isinstance(failed, int) and failed >= MIN_TRACE_FAILURES:
            findings.append(
                {
                    "kind": "trace_failure_cluster",
                    "skill": str(skill),
                    "failed": failed,
                    "evidence": f"trace:{skill}",
                }
            )
    tel = summary.get("telemetry") or {}
    calls = tel.get("tool_calls") or 0
    fails = tel.get("tool_failures") or 0
    if calls >= MIN_TOOL_CALLS and fails / max(calls, 1) >= TOOL_FAIL_RATIO:
        findings.append(
            {
                "kind": "tool_fail_ratio",
                "tool_calls": calls,
                "tool_failures": fails,
                "evidence": "trace:telemetry",
            }
        )
    return findings


# ---------------------------------------------------------------------------
# Evidence validation + the prune gate (deterministic, in code)
# ---------------------------------------------------------------------------


def _golden_evidence_available() -> bool:
    """P0-1 evidence exists only when a golden-run artifact does."""
    try:
        return (EVAL_RESULTS_DIR / "latest.json").is_file()
    except Exception:  # noqa: BLE001
        return False


def _ablation_evidence_available() -> bool:
    try:
        return ABLATION_DOC.is_file()
    except Exception:  # noqa: BLE001
        return False


def _valid_evidence(refs: Any, rows: list[dict], trace_skills: set) -> list[str]:
    """Keep only grammar-valid refs that resolve against REAL inputs
    (registry rows / trace findings / available golden-ablation evidence).
    Never fabricated refs (the P2-3 lesson, applied here)."""
    if not isinstance(refs, list):
        return []
    registry_paths = {r["path"] for r in rows}
    golden_ok = _golden_evidence_available()
    ablation_ok = _ablation_evidence_available()
    valid: list[str] = []
    for ref in refs:
        ref = str(ref or "").strip()
        if not EVIDENCE_RE.match(ref):
            continue
        kind, target = ref.split(":", 1)
        if kind == "registry":
            path = target.split("#", 1)[0]
            if path not in registry_paths:
                continue
        elif kind == "trace":
            if target not in trace_skills:
                continue
        elif kind == "golden" and not golden_ok:
            continue  # no golden-run artifact exists -> no valid golden ref
        elif kind == "ablation" and not ablation_ok:
            continue
        valid.append(ref)
    return valid


def _proposal_allowed(p: dict, rows: list[dict], trace_skills: set) -> tuple[bool, str]:
    evidence = _valid_evidence(p.get("evidence"), rows, trace_skills)
    if not evidence:
        return False, "no valid evidence ref"
    action = str(p.get("action") or "fix").strip().lower()
    if action in PRUNE_ACTIONS:
        # PRUNE-BEFORE-PLANT: P0-1 evidence is mandatory, checked here
        # in code — not left to the prompt.
        if not any(r.startswith(("golden:", "ablation:")) for r in evidence):
            return False, f"prune action without P0-1 (golden/ablation) evidence"
    files = [str(f) for f in (p.get("files") or []) if str(f).strip()]
    for f in files:
        if FORBIDDEN_FILE_RE.search(f):
            return False, f"forbidden target: {f}"
    return True, ""


# ---------------------------------------------------------------------------
# Dedup against open proposals (file-only; the index is optional)
# ---------------------------------------------------------------------------


def _open_gardener_slugs(date_str: str) -> set:
    out: set = set()
    try:
        if not PROPOSALS_DIR.is_dir():
            return out
        for f in sorted(PROPOSALS_DIR.glob("*.md")):
            m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$", f.name)
            if m:
                out.add(m.group(2))
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_gardener: proposals dir scan failed: %s", exc)
    return out


# ---------------------------------------------------------------------------
# LLM pass (optional; deterministic guardrails apply to the output)
# ---------------------------------------------------------------------------


def _findings_payload(findings: list[dict]) -> str:
    compact = [
        {k: v for k, v in f.items() if k != "kind"} | {"kind": f["kind"]}
        for f in findings[:12]
    ]
    return json.dumps(compact, indent=1, default=str)[:8000]


def _analyze(client: Any, findings: list[dict]) -> dict:
    prompt = ANALYSIS_PROMPT.format(max_llm=MAX_LLM_PROPOSALS,
                                    findings=_findings_payload(findings))
    try:
        res = client.chat_completion(
            MODEL_ALIAS,
            [
                {"role": "system",
                 "content": "You are a precise, conservative harness doc-gardener. "
                            "You output strict JSON only. You never invent evidence."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        text = (res.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        if not text:
            return {}
        m = re.match(r"^```(?:json)?\s*(.*?)\s*```\s*$", text, re.DOTALL)
        if m:
            text = m.group(1)
        data = json.loads(text)
        if not isinstance(data, dict):
            return {}
        items = data.get("proposals") or []
        return {"proposals": items if isinstance(items, list) else []}
    except Exception as exc:  # noqa: BLE001 - LLM failure never fails the run
        logger.warning("harness_gardener: LLM analysis failed: %s", exc)
        return {}


# ---------------------------------------------------------------------------
# Proposal writes (propose-only; best-effort; never fail the job)
# ---------------------------------------------------------------------------


def _proposal_markdown(date_str: str, p: dict, evidence: list) -> str:
    files = [str(f) for f in (p.get("files") or [])]
    lines = [
        f"# {str(p.get('title') or p.get('slug', 'proposal')).strip()}",
        "",
        f"- slug: {p.get('slug', '')}",
        f"- date: {date_str}",
        f"- status: open",
        f"- action: {p.get('action') or 'fix'}",
        f"- source: harness_gardener (monthly doc-gardener, P2-4)",
        "",
        "## What",
        str(p.get("what", "")).strip(),
        "",
        "## Why (evidence)",
        str(p.get("why", "")).strip(),
        "",
        "Evidence refs:",
    ]
    lines += [f"- {r}" for r in evidence]
    lines += [
        "",
        "## Risk + rollback",
        str(p.get("risk", "")).strip(),
        "",
        "## Files touched",
    ]
    lines += [f"- {f}" for f in files] if files else ["- _(none — investigation proposal)_"]
    lines += [
        "",
        "---",
        "_Proposed by the monthly harness_gardener run (P2-4, propose-only). "
        "Review with `cli/proposals.sh`; applying is a human decision (Tier 2). "
        "Prune/merge proposals carry the P0-1 evidence requirement enforced "
        "in code (prune-before-plant)._",
        "",
    ]
    return "\n".join(lines)


def _tier_log_docs(user: str, operation: str, evidence: list, revert: str) -> None:
    """P1-4: Tier-C propose-only artifact logged in the uniform tier log.
    Best-effort; the audit sink never fails the run. Evidence = refs only."""
    try:
        from memory import tierlog as _tierlog  # lazy: runner module

        _tierlog.record(
            user, _tierlog.SURFACE_DOCS, operation, tier=_tierlog.TIER_C,
            evidence=evidence, revert=revert,
            source="harness_gardener", agent="harness_gardener",
        )
    except Exception as exc:  # noqa: BLE001 - audit log never breaks runs
        logger.warning("harness_gardener: tier log record failed: %s", exc)


def _apply_proposals(candidates: list[dict], rows: list[dict], trace_skills: set,
                     date_str: str, job: Any, user: str) -> dict:
    """Validate + cap + dedup + write proposal files (propose only)."""
    result: dict[str, Any] = {"new": [], "skipped": []}
    open_slugs = _open_gardener_slugs(date_str)
    accepted = 0
    for p in candidates:
        if accepted >= MAX_PROPOSALS:
            result["skipped"].append(f"cap {MAX_PROPOSALS}/run reached")
            break
        if not isinstance(p, dict):
            continue
        slug = _slugify(str(p.get("slug") or p.get("title") or ""))
        if not slug.startswith("gardener-") or not SLUG_RE.match(slug):
            result["skipped"].append(f"unsafe or non-gardener slug: {slug!r}")
            continue
        p = dict(p)
        p["slug"] = slug
        p["title"] = str(p.get("title") or slug).strip()[:512]
        p["action"] = str(p.get("action") or "fix").strip().lower() or "fix"
        allowed, reason = _proposal_allowed(p, rows, trace_skills)
        if not allowed:
            result["skipped"].append(f"{slug}: {reason}")
            continue
        if slug in open_slugs:
            result["skipped"].append(f"{slug}: proposal already open")
            continue
        evidence = _valid_evidence(p.get("evidence"), rows, trace_skills)
        files = [str(f) for f in (p.get("files") or []) if str(f).strip()]
        try:
            PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)
            path = PROPOSALS_DIR / f"{date_str}-{slug}.md"
            path.write_text(_proposal_markdown(date_str, p, evidence), encoding="utf-8")
            p["path"] = str(path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("harness_gardener: proposal file write failed: %s", exc)
        try:
            import proposals  # lazy: runner module (MySQL index, optional)

            proposals.insert(
                slug, p["title"], evidence, files,
                status="open", created_at=_now().isoformat(),
            )
        except Exception as exc:  # noqa: BLE001 - file is the source of truth
            logger.warning("harness_gardener: proposal insert failed: %s", exc)
        _tier_log_docs(user, "proposal_filed", evidence,
                       f"cli/proposals.sh dismiss {slug}")
        accepted += 1
        open_slugs.add(slug)
        result["new"].append(
            {"slug": slug, "title": p["title"], "action": p["action"],
             "evidence": evidence, "files": files, "path": p.get("path")}
        )
        if job is not None and hasattr(job, "add_log"):
            job.add_log(f"Gardener proposal (open): {slug} — {p['title'][:100]}")
    return result


# ---------------------------------------------------------------------------
# Deterministic proposal builders
# ---------------------------------------------------------------------------


def _deterministic_proposals(findings: list[dict], rows: list[dict]) -> list[dict]:
    """One fix-up proposal per finding (capped); the gardener never
    edits anything itself — it files the fix-up for a human."""
    out: list[dict] = []
    for f in findings:
        kind = f["kind"]
        if kind == "registry_stale":
            slug = f"gardener-provenance-{_slugify(f['path'])}"
            out.append(
                {
                    "slug": slug,
                    "title": f"Refresh lapsed provenance entry: {f['path']}",
                    "what": (
                        f"The provenance registry entry for {f['path']} ({f['surface']}) "
                        f"has a lapsed re-check date ({f['lapsed']}). Re-verify the "
                        "entry still reflects reality (incident origin + re-check "
                        "condition) and refresh the line in docs/harness/PROVENANCE.md "
                        "(human edit — the gardener never edits the registry). "
                        "Run `python3 evals/provenance.py verify` after the edit."
                    ),
                    "why": f"registry staleness scan (P2-4): re-check date {f['lapsed']} < today",
                    "risk": "doc-only; rollback = revert the registry line (git)",
                    "action": "fix",
                    "files": ["docs/harness/PROVENANCE.md"],
                    "evidence": [f["evidence"]],
                }
            )
        elif kind == "trace_failure_cluster":
            slug = f"gardener-investigate-{_slugify(f['skill'])}-failures"
            out.append(
                {
                    "slug": slug,
                    "title": f"Investigate harness-caused failures in skill {f['skill']}",
                    "what": (
                        f"Skill {f['skill']} failed/interrupted {f['failed']} jobs in "
                        f"the trace window (P2-1 store). Investigate whether the cause "
                        "is harness-side (prompt/manifest/routing) and file the fix-up "
                        "as a follow-up proposal; check the skill's lesson-store "
                        "candidates first (cli/memory-lessons.sh)."
                    ),
                    "why": f"trace failure cluster: {f['failed']} failures >= {MIN_TRACE_FAILURES} threshold",
                    "risk": "investigation only; no direct change",
                    "action": "investigate",
                    "files": [],
                    "evidence": [f["evidence"]],
                }
            )
        elif kind == "tool_fail_ratio":
            out.append(
                {
                    "slug": "gardener-investigate-gateway-tool-failures",
                    "title": "Investigate gateway tool-failure ratio over threshold",
                    "what": (
                        f"Gateway telemetry shows {f['tool_failures']}/{f['tool_calls']} "
                        f"tool calls failing (>= {TOOL_FAIL_RATIO:.0%}). Check the "
                        "litellm telemetry store (staged inert until activation) and "
                        "recent gateway changes before proposing any fix."
                    ),
                    "why": "telemetry tool-failure ratio over threshold (P2-1)",
                    "risk": "investigation only; no direct change",
                    "action": "investigate",
                    "files": [],
                    "evidence": [f["evidence"]],
                }
            )
    return out[:MAX_DETERMINISTIC_PROPOSALS]


# ---------------------------------------------------------------------------
# Digest artifact
# ---------------------------------------------------------------------------


def _build_digest(date_str: str, days: int, findings: list[dict],
                  proposals_result: dict, summary: Optional[dict]) -> str:
    lines = [
        f"# Harness gardener — {date_str} (monthly doc-gardener, P2-4)",
        "",
        "## Findings (deterministic scans)",
        f"- {len(findings)} finding(s) in a {days}-day window",
    ]
    for f in findings:
        kind = f["kind"]
        if kind == "registry_stale":
            lines.append(f"- registry_stale: {f['path']} (re-check lapsed {f['lapsed']})")
        elif kind == "trace_failure_cluster":
            lines.append(f"- trace_failure_cluster: {f['skill']} ({f['failed']} failed jobs)")
        elif kind == "tool_fail_ratio":
            lines.append(f"- tool_fail_ratio: {f['tool_failures']}/{f['tool_calls']} tool calls failing")
    if not findings:
        lines.append("- no rot signals this cycle (registry fresh, no failure clusters)")
    lines += [
        "",
        "## Proposals (propose-only — nothing was edited)",
        f"- {len(proposals_result['new'])} new this run",
    ]
    for p in proposals_result["new"]:
        lines.append(f"- NEW open [{p['action']}]: {p['slug']} — {p['title'][:120]}")
    for s in proposals_result["skipped"]:
        lines.append(f"- skipped: {s}")
    if summary:
        lines += [
            "",
            "## Trace window (P2-1 store)",
            f"- jobs in window: {summary.get('jobs_total', 0)} "
            f"(by status: {summary.get('jobs_by_status') or {}})",
        ]
    else:
        lines += ["", "## Trace window (P2-1 store)", "- store unavailable/empty this run"]
    lines += [
        "",
        "_Propose-only run: no docs, guards, or configs were edited. Review with "
        "`cli/proposals.sh list`. Prune/merge proposals require P0-1 evidence "
        "(prune-before-plant, enforced in code)._",
    ]
    return "\n".join(lines)


def _write_digest_artifact(digest: str, date_str: str, job: Any) -> Optional[str]:
    try:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = _now().strftime("%Y%m%d_%H%M")
        path = ARTIFACT_DIR / f"harness_gardener_{stamp}.md"
        path.write_text(digest, encoding="utf-8")
        if job is not None and hasattr(job, "set_artifact"):
            try:
                job.set_artifact(str(path))
            except Exception:  # noqa: BLE001
                pass
        return str(path)
    except Exception as exc:  # noqa: BLE001 - artifacts are best-effort
        logger.warning("harness_gardener: digest artifact write failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Entry point (runner contract: run(params, job, client))
# ---------------------------------------------------------------------------


def run(params: dict, job: Any, client: Any) -> dict:
    """Monthly doc-gardener run: scan -> findings -> fix-up proposals."""
    days = max(1, min(int(params.get("days") or TRACE_DAYS or TRACE_DAYS), 90))
    user = str(params.get("user") or "chuck").strip().lower() or "chuck"
    date_str = _now().strftime("%Y-%m-%d")

    if job is not None and hasattr(job, "add_log"):
        job.add_log(f"harness_gardener: window={days}d registry={REGISTRY_PATH}")

    # --- signal 1: registry staleness ---
    rows: list[dict] = []
    try:
        rows = parse_registry(REGISTRY_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_gardener: registry unreadable: %s", exc)
    registry_findings = _collect_registry(rows)

    # --- signal 2: trace failure clusters ---
    summary = _collect_trace_summary(days)
    trace_skills = {str(s) for s, _ in (summary or {}).get("worst_failure_skills") or []}
    if (summary or {}).get("telemetry", {}).get("tool_calls"):
        trace_skills.add("telemetry")
    trace_findings = _trace_findings(summary)

    findings = registry_findings + trace_findings
    if job is not None and hasattr(job, "add_log"):
        job.add_log(
            f"Findings: {len(registry_findings)} registry-stale, "
            f"{len(trace_findings)} trace ({summary.get('jobs_total', 0) if summary else 0} jobs in window)"
        )

    # --- candidates: deterministic findings first, then optional LLM ---
    candidates = _deterministic_proposals(findings, rows)
    llm_count = 0
    if client is not None and findings:
        analysis = _analyze(client, findings)
        llm_proposals = analysis.get("proposals") or []
        llm_count = min(len(llm_proposals), MAX_LLM_PROPOSALS)
        candidates += llm_proposals[:MAX_LLM_PROPOSALS]

    proposals_result = _apply_proposals(candidates, rows, trace_skills, date_str, job, user)

    digest = _build_digest(date_str, days, findings, proposals_result, summary)
    artifact_path = _write_digest_artifact(digest, date_str, job)

    summary_line = (
        f"harness_gardener: window={days}d — {len(findings)} finding(s) "
        f"({len(registry_findings)} registry-stale, {len(trace_findings)} trace), "
        f"{len(proposals_result['new'])} proposal(s) filed, "
        f"{len(proposals_result['skipped'])} skipped"
    )
    logger.info(summary_line)
    return {
        "summary": summary_line,
        "report": digest,
        "artifact_path": artifact_path,
        "window_days": days,
        "findings": findings,
        "proposals_new": proposals_result["new"],
        "proposals_skipped": proposals_result["skipped"],
        "llm_proposals": llm_count,
        "registry_rows": len(rows),
        "trace_summary": (
            {"jobs_total": summary.get("jobs_total", 0),
             "jobs_by_status": summary.get("jobs_by_status")}
            if summary else None
        ),
    }
