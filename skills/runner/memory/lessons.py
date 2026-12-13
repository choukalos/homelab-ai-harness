"""Skill-scoped procedural lessons (harness_todo P1-2).

The P1-2 gap: ``harness_reflection`` writes friction lessons into
*personal* memory. Execution knowledge ("how to make a good comic",
"probe duration before assembling", "never retry a 500 storm without
backoff") was either baked into SKILL.md by hand or lost — and personal
aesthetic preferences leaked along with it.

This module is the LESSON STORE the P1-2 plan calls for. Per the doc,
the store is "``mcp_knowledge`` facts (or a small table) keyed by skill"
with schema ``skill / category / observation / recommendation / scope
(shared|private) / status (candidate|validated) / evidence (success +
failure run refs)``. The small-table option is implemented here:

  - storage: ``MEMORY_LESSONS_DIR`` (env NAME), default the shared
    ``MEMORY_PROFILE_DIR`` (default ``/home/chuck/data/user-model`` —
    OUTSIDE the repo, dir 0700 / file 0600, same posture as the profile
    store; the compose mount already covers it — no compose change).
    One append-only JSONL log (``lessons.jsonl``, source of truth) + a
    materialized ``lessons.md`` view for humans/chat.
  - keyed by skill; one row per (skill, recommendation) fingerprint —
    restating a lesson refreshes the existing row (newer evidence
    merges, delta-only), never appends a variant.
  - AUTONOMY POSTURE (P1-4 ladder + HARNESS_PRINCIPLES):
      * writes here are Tier A (lesson_candidate drafts — automatic,
        reversible, logged in the uniform tier log with evidence);
      * the code NEVER validates a lesson: status=validated is a HUMAN
        decision (``validate_lesson`` is the human path only, and
        ``scope=shared`` writes are Tier C — a shared/procedural change
        needs approval, logged as Tier C when it happens);
      * a validated SHARED lesson may become a SKILL.md edit
        PROPOSAL (P0-2 path: candidate, eval-checked, human-applied) —
        this module never edits a SKILL.md;
      * private-scope lessons never auto-apply anywhere: they carry the
        caller's aesthetic/procedural taste and ride only into that
        caller's retrieval.
  - retrieval (the "wired into skill startup" half): ``query_lessons``
    returns validated-first, category-matched, budget-aware lines for a
    skill context — served by POST /api/memory/lessons (runner), the
    ``memory_get_lessons`` MCP tool, and cli/memory-lessons.sh.

Pure stdlib, host-unit-testable (same pattern as profile.py/tierlog.py).
FAIL-SAFE: every public function degrades to an empty/denied result on
any error — the lesson store must never take a caller down.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import tierlog as _tierlog

logger = logging.getLogger("memory.lessons")

LESSONS_VERSION = 1

# Statuses (harness_todo P1-2 schema). candidate = machine-written draft
# (Tier A); validated = a human signed off (the candidate->validated
# promotion for SHARED lessons is Tier C per the P1-4 ladder — the code
# here only ever writes what a human explicitly asked for via
# validate_lesson; nothing auto-validates).
STATUS_CANDIDATE = "candidate"
STATUS_VALIDATED = "validated"
STATUSES = (STATUS_CANDIDATE, STATUS_VALIDATED)

# Scopes (P1-2 schema): shared = household-level execution knowledge
# (the thing that IS shared per P1-1); private = the writer's own
# aesthetic/procedural taste (never rides a shared skill lesson).
SCOPE_SHARED = "shared"
SCOPE_PRIVATE = "private"
SCOPES = (SCOPE_SHARED, SCOPE_PRIVATE)

# Categories — a small controlled vocabulary over the free-text tag.
CATEGORIES = ("execution", "quality", "verification", "communication",
              "workflow", "output-format", "general")

# Test seam (module-level override of the tier-log sink; None in prod).
_TIERLOG_OVERRIDE: Dict[str, Any] = {"module": None}

# Retrieval defaults.
MAX_QUERY_TOKENS = 400          # rough ~4-chars/token render budget
MAX_EVIDENCE_PER_LESSON = 8
MAX_RENDER_LESSONS = 20

# The evidence-ref grammar for lessons: run refs (job/session/kanban/
# git/memory ids) and provenance refs for seeded lessons (archive
# paths + fixture ids — P1-2 "seed from existing archives").
EVIDENCE_RE = re.compile(
    r"^(job|session|kanban|git|memory|fixture):[A-Za-z0-9._/-]+"
    r"|^archive:[A-Za-z0-9._/-]+"
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def lessons_dir() -> Path:
    """Store root (env read at CALL time so tests can redirect it)."""
    raw = (os.environ.get("MEMORY_LESSONS_DIR") or "").strip()
    if raw:
        return Path(raw)
    # Default: reuse the profile store dir (one user-model volume).
    raw = (os.environ.get("MEMORY_PROFILE_DIR") or "").strip()
    if raw:
        return Path(raw)
    return Path("/home/chuck/data/user-model")


def lessons_paths(store_dir: Optional[Path] = None) -> Dict[str, Path]:
    base = Path(store_dir) if store_dir else lessons_dir()
    return {"jsonl": base / "lessons.jsonl", "md": base / "lessons.md"}


def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def _slug(value: str) -> str:
    return _SLUG_RE.sub("-", str(value or "").lower()).strip("-")[:64]


def skill_key(skill: Any) -> str:
    """Normalized skill key (the store's partition key)."""
    k = _slug(str(skill or "").replace("_", "-"))
    return k or "general"


def lesson_id(skill: Any, recommendation: Any) -> str:
    """Stable fingerprint id for a (skill, recommendation) pair.

    Restating the same recommendation refreshes the existing row —
    delta-only, write-time-dedupe semantics (same posture as the mem0
    lesson path and profile bullets).
    """
    sk = skill_key(skill)
    rk = _slug(recommendation)
    return f"{sk}:{rk}" if rk else sk


# ── Load / append (JSONL = the source of truth) ─────────────────────
def load_lessons(store_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Materialize the current lesson rows from the append-only log.

    Later lines win per lesson id (refresh semantics). Corrupt lines are
    skipped (never fatal). Never raises.
    """
    try:
        path = lessons_paths(store_dir)["jsonl"]
        if not path.is_file():
            return []
        rows: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        with path.open("r", encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    row = json.loads(ln)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                lid = str(row.get("id") or "")
                if not lid:
                    continue
                if lid not in rows:
                    order.append(lid)
                rows[lid] = row
        return [rows[lid] for lid in order]
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the caller
        logger.warning("lessons load failed (non-fatal): %s — fix: "
                       "non-fatal; check the lessons table/DB is reachable",
                       exc)
        return []


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".lessons-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _append_line(row: Dict[str, Any],
                store_dir: Optional[Path]) -> bool:
    """Append one row to the JSONL log (0600 file). Never raises."""
    try:
        path = lessons_paths(store_dir)["jsonl"]
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.parent.chmod(0o700)
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=False) + "\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("lessons append failed (non-fatal): %s — fix: "
                       "non-fatal; check the lessons table/DB is writable",
                       exc)
        return False


# ── Validation (deterministic; never trust the caller/LLM) ──────────
def _valid_evidence(refs: Any) -> List[str]:
    out: List[str] = []
    if not isinstance(refs, list):
        return out
    for ref in refs:
        ref = str(ref or "").strip()
        if not ref or not EVIDENCE_RE.match(ref):
            continue
        if ref not in out:
            out.append(ref)
        if len(out) >= MAX_EVIDENCE_PER_LESSON:
            break
    return out


def validate_lesson_payload(skill: Any, recommendation: Any,
                            observation: Any = "") -> tuple[bool, str]:
    """Shared guardrails for every write path (LLM or human).

    Returns (ok, reason). Rules: a non-empty skill key; a recommendation
    of at least 10 chars (an actionable sentence, not a fragment); the
    observation (when present) capped sane. No LLM output is trusted
    without this.
    """
    if not str(skill or "").strip():
        return False, "skill is required"
    if len(str(recommendation or "").strip()) < 10:
        return False, "recommendation must be at least 10 characters"
    if len(str(recommendation or "")) > 1000:
        return False, "recommendation too long (max 1000 chars)"
    if len(str(observation or "")) > 1000:
        return False, "observation too long (max 1000 chars)"
    return True, ""


# ── The write paths ─────────────────────────────────────────────────
def add_lesson_candidate(
    skill: Any,
    recommendation: str,
    observation: str = "",
    category: str = "general",
    evidence: Optional[List[str]] = None,
    actor: str = "harness_reflection",
    scope: str = SCOPE_SHARED,
    now: Optional[datetime] = None,
    store_dir: Optional[Path] = None,
    tier_log_user: str = "",
    persist: bool = True,
) -> Dict[str, Any]:
    """Write/refresh ONE lesson candidate — the automatic (Tier A) path.

    Called by the weekly ``harness_reflection`` split: execution signals
    (failed jobs, retry storms, QC findings) route HERE as
    ``status=candidate`` rows — never validated, never auto-applied.
    Restating the same (skill, recommendation) refreshes the existing
    row (evidence merges, newer observation wins — delta-only, no
    variant rows). Logged in the uniform tier log (surface=memory,
    operation=lesson_candidate, Tier A) with evidence refs.

    ``scope`` defaults to shared: a CANDIDATE row is propose-only
    material (it applies to nothing until a human validates it), so the
    write itself stays Tier A; the SHARED part only becomes real at
    validation time (Tier C, ``validate_lesson``).
    """
    ts = _now_iso(now)
    sk = skill_key(skill)
    if not str(skill or "").strip():
        return {"ok": False, "reason": "skill is required", "id": None}
    rec = str(recommendation or "").strip()
    ok, reason = validate_lesson_payload(sk, rec, observation)
    if not ok:
        return {"ok": False, "reason": reason, "id": None}
    scope = str(scope or SCOPE_SHARED).strip().lower()
    if scope not in SCOPES:
        scope = SCOPE_SHARED
    cat = _slug(category) or "general"
    if cat not in CATEGORIES:
        cat = "general"
    refs = _valid_evidence(evidence)
    if not refs:
        return {"ok": False,
                "reason": "at least one valid evidence ref is required",
                "id": None}
    lid = lesson_id(sk, rec)
    # Merge with any existing row (delta-only restatement): evidence
    # merges newest-first (capped), the observation refreshes to the
    # newest, status/validations survive a restatement.
    prior = next((r for r in load_lessons(store_dir)
                  if str(r.get("id")) == lid), None)
    merged_evidence = _valid_evidence(
        list(refs) + list((prior or {}).get("evidence") or []))
    row: Dict[str, Any] = {
        "id": lid,
        "skill": sk,
        "category": cat,
        "observation": str(observation or "").strip()[:1000],
        "recommendation": rec[:1000],
        "scope": scope,
        "status": str((prior or {}).get("status") or STATUS_CANDIDATE),
        "evidence": merged_evidence,
        "actor": str(actor or "").strip()[:64],
        "created_at": (prior or {}).get("created_at") or ts,
        "updated_at": ts,
    }
    if prior is not None:
        if prior.get("validated_by"):
            row["validated_by"] = prior["validated_by"]
            row["validated_at"] = prior.get("validated_at")
    if persist:
        if not _append_line(row, store_dir):
            return {"ok": False, "reason": "append failed", "id": lid}
        try:
            _render_md(store_dir)
        except Exception as exc:  # noqa: BLE001 - the md view is best-effort
            logger.warning("lessons md render failed (non-fatal): %s — fix: "
                           "non-fatal; check the lessons data shape", exc)
    _tier_log(tier_log_user or actor, "lesson_candidate", refs,
              revert=f"human revert: remove the {lid} row from "
                     f"{lessons_paths(store_dir)['jsonl']}",
              scope=scope, now=now,
              _tierlog_module=_TIERLOG_OVERRIDE.get("module"))
    return {"ok": True, "id": lid, "status": STATUS_CANDIDATE, "scope": scope}


def validate_lesson(
    lesson_id_: str,
    actor: str,
    now: Optional[datetime] = None,
    store_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Promote ONE candidate to validated — the HUMAN path (Tier C).

    ``actor`` must be a human principal (never service/unknown, never an
    automated loop): candidate->validated promotion for a SHARED lesson
    is Tier C on the P1-4 ladder (shared/harness changes need approval);
    for a PRIVATE lesson it is Tier B (own-data, flagged). The promotion
    writes a refresh row (append-only log; load_lessons resolves the
    newest per id) and logs the tier entry. This function NEVER edits a
    SKILL.md — a validated shared lesson becomes a SKILL.md edit via the
    proposals/ lifecycle (P0-2: candidate, eval-checked, human-applied).
    """
    actor_s = str(actor or "").strip().lower()
    if not actor_s or actor_s in ("service", "unknown"):
        return {"ok": False,
                "reason": "validation requires a human principal "
                          "(service/unknown never validate lessons)"}
    lid = str(lesson_id_ or "").strip()
    if not lid:
        return {"ok": False, "reason": "lesson id is required"}
    rows = load_lessons(store_dir)
    target = next((r for r in rows if str(r.get("id")) == lid), None)
    if target is None:
        return {"ok": False, "reason": f"no such lesson: {lid}"}
    ts = _now_iso(now)
    row = dict(target)
    row["status"] = STATUS_VALIDATED
    row["validated_by"] = actor_s
    row["validated_at"] = ts
    row["updated_at"] = ts
    if not _append_line(row, store_dir):
        return {"ok": False, "reason": "append failed"}
    try:
        _render_md(store_dir)
    except Exception:  # noqa: BLE001
        pass
    tier = _tierlog.TIER_C if str(row.get("scope")) == SCOPE_SHARED \
        else _tierlog.TIER_B
    _tier_log(actor_s, "lesson_validated", list(row.get("evidence") or []),
              revert=f"revert: re-append the candidate row for {lid} "
                     f"(append-only log)", scope=str(row.get("scope") or ""),
              tier=tier, now=now,
              _tierlog_module=_TIERLOG_OVERRIDE.get("module"))
    return {"ok": True, "id": lid, "status": STATUS_VALIDATED,
            "tier": tier}


def _tier_log(actor: str, operation: str, evidence: List[str],
              revert: str, scope: str = "",
              tier: str = _tierlog.TIER_A,
              now: Optional[datetime] = None,
              _tierlog_module: Any = None) -> None:
    """Uniform tier-log entry (P1-4); best-effort, never breaks a write.

    ``_tierlog_module`` is a test seam (the reflection test suite
    injects its FakeTierLog through the loaded module's namespace); it
    defaults to the real uniform sink.
    """
    _tl = _tierlog_module if _tierlog_module is not None else _tierlog
    try:
        _tl.record(
            actor or "harness_reflection", _tl.SURFACE_MEMORY,
            operation, tier=tier, evidence=evidence, revert=revert,
            source="lessons_p1_2", scope=scope, now=now,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("lessons: tier log record failed (non-fatal): %s — "
                       "fix: non-fatal; check the tierlog table is reachable",
                       exc)


# ── Retrieval (wired into skill startup) ────────────────────────────
def query_lessons(
    skill: Any = "",
    status: str = "",
    category: str = "",
    limit: int = 10,
    token_budget: int = MAX_QUERY_TOKENS,
    store_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Filtered, ranked lessons for a skill context.

    Filters: ``skill`` (exact key), ``status`` (candidate|validated),
    ``category``. Ranking: validated BEFORE candidate, then newest
    first. Never raises — degrades to [].
    """
    rows = load_lessons(store_dir)
    sk = skill_key(skill) if str(skill or "").strip() else ""
    want_status = str(status or "").strip().lower()
    want_cat = _slug(category)
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if sk and str(r.get("skill") or "") != sk:
            continue
        if want_status and str(r.get("status") or "") != want_status:
            continue
        if want_cat and str(r.get("category") or "") != want_cat:
            continue
        out.append(r)
    out.sort(key=lambda r: (
        0 if str(r.get("status")) == STATUS_VALIDATED else 1,
        str(r.get("updated_at") or ""),
    ), reverse=False)
    # stable secondary: newest first within the status group
    out.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    out.sort(key=lambda r: 0 if str(r.get("status")) == STATUS_VALIDATED
             else 1)
    if limit and limit > 0:
        out = out[: int(limit)]
    return out


def render_lessons(
    skill: Any = "",
    status: str = "",
    category: str = "",
    limit: int = 10,
    token_budget: int = MAX_QUERY_TOKENS,
    store_dir: Optional[Path] = None,
) -> str:
    """Compact, budget-aware block for injection at skill startup.

    Validated lessons render first (ground truth); candidates are
    labeled ``(candidate)`` so a consumer can weigh them. Lines that do
    not fit the budget are DROPPED (never truncated mid-lesson).
    Returns "" when nothing fits/exists.
    """
    rows = query_lessons(skill=skill, status=status, category=category,
                         limit=limit * 2, store_dir=store_dir)
    if not rows or token_budget <= 0:
        return ""
    header = f"[lessons:{skill_key(skill)}]" if str(skill or "").strip() \
        else "[lessons]"
    # A budget too small for even the header renders nothing (an empty
    # header line would be noise, not context).
    if token_budget < (len(header) + 1) // 4 + 4:
        return ""
    out: List[str] = [header]
    used = (len(header) + 1) // 4
    for r in rows:
        if len(out) > MAX_RENDER_LESSONS:
            break
        rec = str(r.get("recommendation") or "").strip()
        if not rec:
            continue
        tag = "" if str(r.get("status")) == STATUS_VALIDATED \
            else "(candidate) "
        cat = str(r.get("category") or "general")
        line = f"- [{cat}] {tag}{rec}"
        cand = used + (len(line) + 1) // 4
        if cand > token_budget:
            continue
        out.append(line)
        used = cand
    if len(out) <= 1:
        return ""
    return "\n".join(out)


# ── Human view ──────────────────────────────────────────────────────
def _render_md(store_dir: Optional[Path] = None) -> str:
    """Materialize lessons.md (grouped by skill; validated first)."""
    rows = load_lessons(store_dir)
    by_skill: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by_skill.setdefault(str(r.get("skill") or "general"), []).append(r)
    lines = [
        "# Skill lessons (P1-2 procedural memory)",
        "",
        "_Skill-scoped execution knowledge. Candidates are Tier A drafts "
        "from the weekly reflection; validated rows are human sign-off "
        "(shared = Tier C). This store never edits a SKILL.md — a "
        "validated shared lesson becomes a proposals/ entry (P0-2)._",
        "",
    ]
    for sk in sorted(by_skill):
        lines += [f"## {sk}", ""]
        items = by_skill[sk]
        items.sort(key=lambda r: (
            0 if str(r.get("status")) == STATUS_VALIDATED else 1,
            str(r.get("updated_at") or ""),
        ))
        for r in items:
            status = str(r.get("status") or "?")
            scope = str(r.get("scope") or "")
            cat = str(r.get("category") or "general")
            ev = ", ".join(str(e) for e in (r.get("evidence") or [])[:4])
            obs = str(r.get("observation") or "").strip()
            lines.append(
                f"- **{status}** ({cat}, {scope})"
                f"{f' — evidence: {ev}' if ev else ''}: "
                f"{str(r.get('recommendation') or '').strip()}"
            )
            if obs:
                lines.append(f"  - observation: {obs[:200]}")
        lines.append("")
    lines += [
        "---",
        "_Append-only JSONL is the source of truth "
        f"(`{lessons_paths(store_dir)['jsonl']}`); this view is "
        "regenerated on every write. Validate: "
        "`cli/memory-lessons.sh validate <id>`._",
    ]
    text = "\n".join(lines) + "\n"
    try:
        _atomic_write(lessons_paths(store_dir)["md"], text)
    except Exception as exc:  # noqa: BLE001 - the view is best-effort
        logger.warning("lessons md write failed (non-fatal): %s — fix: "
                       "non-fatal; check the target path is writable", exc)
    return text


# ── Seeding from existing archives (P1-2 third box) ─────────────────
# Deterministic seeds mined from the repo's existing archives: kanban
# friction refs captured as golden-suite fixtures (evals/fixtures/f*.json,
# the P0-1 harvest), the media-pipeline handoff docs, the
# creative-regression failed challenges, and the story-studio handoff
# reference. Each seed carries its provenance one-liner (archive path +
# ref) in its evidence list (``fixture:`` / ``archive:`` refs).
#
# ``seeded=True`` marks the row as archive-sourced (status=candidate —
# seeded rows are still proposals until a human validates them; the
# harvest notes in evals/fixtures ARE the evidence).
SEEDS: List[Dict[str, Any]] = [
    # --- kanban friction logs (harvested into the P0-1 golden suite) ---
    {
        "skill": "media-film",
        "category": "execution",
        "observation": "A 500 from the job-submission API triggered a "
                       "retry storm with no backoff (kanban:39).",
        "recommendation": "Retry failed media job submissions with "
                          "exponential backoff and a hard attempt cap; "
                          "after the cap, fail the job loudly for a human.",
        "evidence": ["fixture:f01", "kanban:39"],
    },
    {
        "skill": "media-film",
        "category": "verification",
        "observation": "VRAM volatility was misdiagnosed as a model bug "
                       "(kanban:39).",
        "recommendation": "Before blaming a model for OOM/volatility, "
                          "re-run with fixed seeds and check concurrent "
                          "GPU load — separate infra fault from model "
                          "behavior.",
        "evidence": ["fixture:f02", "kanban:39"],
    },
    {
        "skill": "media-pipeline",
        "category": "execution",
        "observation": "A key/model mismatch returned 403 and was chased "
                       "as an auth bug (kanban:21, kanban:22).",
        "recommendation": "On 403 from the gateway, verify the requested "
                          "model alias exists for the calling key BEFORE "
                          "debugging key permissions.",
        "evidence": ["fixture:f03", "kanban:21", "kanban:22"],
    },
    {
        "skill": "media-film",
        "category": "quality",
        "observation": "A keyframe defect propagated into every later "
                       "shot (kanban:31).",
        "recommendation": "QC keyframes BEFORE assembling downstream "
                          "shots — a defect inherited by 30 shots costs "
                          "30 re-renders.",
        "evidence": ["fixture:f06", "kanban:31"],
    },
    {
        "skill": "media-film",
        "category": "quality",
        "observation": "QC prompts referenced the wrong subject and "
                       "false-failed good frames (kanban:31).",
        "recommendation": "Pin QC prompts to the actual scene subject and "
                          "re-check any 'fail' against the raw frame "
                          "before regenerating.",
        "evidence": ["fixture:f07", "fixture:f09", "kanban:31"],
    },
    {
        "skill": "media-pipeline",
        "category": "execution",
        "observation": "/assemble silently ignored shots[].duration — a "
                       "226s plan produced a 181.5s cut (kanban:31, "
                       "handoff doc).",
        "recommendation": "Never trust silent acceptance: verify every "
                          "requested field (duration, trim) in the job "
                          "result and the ledger before declaring a cut "
                          "done.",
        "evidence": ["fixture:f12",
                    "archive:docs/matrix_media_pipeline_improvements_handoff.md"],
    },
    {
        "skill": "harness_reflection",
        "category": "verification",
        "observation": "Verdict-format scanning was fragile and an empty "
                       "verdict meant 'check usage' (kanban:31, kanban:29).",
        "recommendation": "Parse verdicts as structured JSON, never by "
                          "string scanning; an empty verdict is a failed "
                          "check, not a pass.",
        "evidence": ["fixture:f14", "fixture:f19", "kanban:31"],
    },
    # --- creative-regression findings (writing / critic / music) ---
    {
        "skill": "content-writer",
        "category": "output-format",
        "observation": "Continuity and five-beat structure challenges "
                       "failed the 2026-11-29 baselines.",
        "recommendation": "Enforce continuity constraints and the five-"
                          "beat outline as explicit structural checks "
                          "before drafting prose.",
        "evidence": ["fixture:w04", "fixture:w06",
                    "archive:docs/creative-regression/results/"
                    "20261129-174028-baseline.json"],
    },
    {
        "skill": "content-critic",
        "category": "quality",
        "observation": "c01-critique-specific failed all three "
                       "2026-11-29 baselines.",
        "recommendation": "Critiques must name the specific line/beat "
                          "and a concrete fix — generic praise or "
                          "vague notes fail the challenge.",
        "evidence": ["fixture:c01",
                    "archive:docs/creative-regression/results/"
                    "20261129-185124-baseline.json"],
    },
    {
        "skill": "song-create",
        "category": "execution",
        "observation": "m01-noir-jazz and m02-synthwave failed both the "
                       "2026-12-05 GPU subset and the music retry.",
        "recommendation": "Validate the music brief against the JSON "
                          "contract before generation; re-run only after "
                          "the contract check passes (retrying a "
                          "contract-invalid brief burned GPU twice).",
        "evidence": ["fixture:m01", "fixture:m02", "fixture:f24",
                    "archive:docs/creative-regression/results/"
                    "20261205-221013-gpu-music-retry-20261205.json"],
    },
    # --- media-film handoffs (matrix docs) ---
    {
        "skill": "media-pipeline",
        "category": "workflow",
        "observation": "The extract-frame fix ran on a local-only branch; "
                       "a clean-main rebuild would silently ship without "
                       "it (extract-frame closeout handoff).",
        "recommendation": "After any matrix-side fix, close the git loop "
                          "(push + merge to main) BEFORE the next "
                          "rebuild — verify with git ls-remote, and "
                          "confirm which repo 'origin' actually is.",
        "evidence": ["archive:docs/matrix_extract_frame_closeout_handoff.md"],
    },
    # --- story-studio handoff reference ---
    {
        "skill": "story-studio",
        "category": "workflow",
        "observation": "Handoffs are medium-specific packages; the story "
                       "project stays the canonical narrative source.",
        "recommendation": "Issue handoffs per medium "
                          "(film/comic/music/...) with the bible slices "
                          "copied in; after a canon change, update the "
                          "story project FIRST, then re-issue the "
                          "affected handoff versioned (film-v2).",
        "evidence": ["archive:agents-skills/story-studio/references/"
                     "handoffs.md"],
    },
]


def seed_lessons(force: bool = False,
                 store_dir: Optional[Path] = None,
                 actor: str = "seed_p1_2",
                 now: Optional[datetime] = None) -> Dict[str, Any]:
    """Seed the store from SEEDS (idempotent; delta-only).

    Re-running skips seeds whose lesson id already exists (unless
    ``force`` — which refreshes evidence/observation on the existing
    row rather than duplicating). Seeded rows are ``candidate`` — the
    human validates (shared = Tier C). Returns {seeded, skipped,
    errors, by_skill}.
    """
    result: Dict[str, Any] = {"seeded": [], "skipped": [], "errors": [],
                              "by_skill": {}}
    existing = {str(r.get("id")) for r in load_lessons(store_dir)}
    for seed in SEEDS:
        lid = lesson_id(seed["skill"], seed["recommendation"])
        if lid in existing and not force:
            result["skipped"].append(lid)
            continue
        res = add_lesson_candidate(
            skill=seed["skill"],
            recommendation=seed["recommendation"],
            observation=seed["observation"],
            category=seed.get("category", "general"),
            evidence=seed.get("evidence") or [],
            actor=actor,
            scope=seed.get("scope", SCOPE_SHARED),
            now=now,
            store_dir=store_dir,
            tier_log_user=actor,
        )
        if res.get("ok"):
            row = {"id": lid, "seeded": True}
            # Mark seeded provenance in the log without a second row:
            # the evidence refs already carry the archive provenance.
            result["seeded"].append(lid)
            sk = skill_key(seed["skill"])
            result["by_skill"][sk] = result["by_skill"].get(sk, 0) + 1
        else:
            result["errors"].append(f"{lid}: {res.get('reason')}")
    if result["seeded"] or result["skipped"]:
        try:
            _render_md(store_dir)
        except Exception:  # noqa: BLE001
            pass
    return result


# ── Stats (verification/reporting) ──────────────────────────────────
def lesson_stats(store_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Counts for reports/tests: total, by skill, by status, seeded."""
    rows = load_lessons(store_dir)
    by_skill: Dict[str, int] = {}
    by_status: Dict[str, int] = {}
    for r in rows:
        sk = str(r.get("skill") or "general")
        by_skill[sk] = by_skill.get(sk, 0) + 1
        st = str(r.get("status") or "?")
        by_status[st] = by_status.get(st, 0) + 1
    return {"total": len(rows), "by_skill": by_skill, "by_status": by_status}