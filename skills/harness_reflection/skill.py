#!/usr/bin/env python3
"""
harness_reflection skill — weekly closed-loop reflection (Tier 0 + Tier 1).

Purpose:
  Every week (Sunday 23:00 UTC, user=chuck, days=7 — see
  scheduler/schedules.json), analyze the last 7 days of:
    1. new/updated memories (in-process memory interface, both scopes)
    2. ingested pi session transcripts (session_ingests + /data/sessions)
    3. skill_jobs (failures, retries, durations, approvals/cancels)
    4. git log of the homelab repo (what changed, by whom)
    5. kanban board activity (ai_kanban MySQL: tasks in the window,
       state/qa/deploy/merge events + friction log lines, usage spend —
       best-effort SELECT-only input; skipped + noted when the DB is down)
    6. existing open proposals (dedup — never re-propose something open)
  and produce three outputs:

  A. Memory maintenance (Tier 0 writes — written as the TARGET USER via
     the in-process interface, never as service). The memory interface
     dedupes/supersedes at WRITE TIME for harness_reflection facts: a
     near-duplicate or superseding lesson refreshes the existing entry
     in place (newer text wins, updated_at bumps) instead of appending a
     variant — so write ONLY the current truth, never "superseding
     earlier counts" variants:
       - contradictions / superseded facts -> supersede statements
         (self-contained, current truth only, per memory-conventions)
       - corrections detected in sessions (user corrected the agent,
         same correction >=2x) -> preference memory, importance=high,
         provenance (session ref + date)
       - friction lessons (failed jobs, lost work, restarts, retries)
         -> structured lesson memory:
         "Lesson (<date>): <what happened> -> <what to do differently>."

  B. Harness change proposals (Tier 1 — PROPPOSE ONLY, never apply):
       - proposals/YYYY-MM-DD-<slug>.md in the homelab repo
       - row in the `proposals` MySQL table (homelab DB)
       - format: What / Why (evidence) / Risk + rollback / Files touched
       - guardrails (enforced deterministically in code, not just prompt):
         <=5 proposals/run; every proposal >=1 evidence ref that points
         at a REAL input (memory id / job id / session id / git sha /
         quoted user statement); no proposal may touch .env, compose
         restart semantics, or memory privacy scoping; a
         memory-conventions scope-rule change is allowed only when it
         quotes the user's statement as evidence; dedup against open
         proposals by slug, title, same-day file, AND evidence overlap
         (a re-worded proposal citing >=50% of an open proposal's
         evidence refs is dropped).

  P3-1 failure-mining upgrades (all deterministic unless noted):
       - failure records: every failed job in the window is mined into
         terminal cause + causal status + EXACTLY ONE targeted component
         (the skill, else the first repo path in the error, else
         "harness") — carried in the analysis payload + digest.
       - falsifiable predictions: every proposal MUST carry one (the
         deterministic guardrail skips proposals without it); the
         prediction is rendered in the proposal file and the NEXT cycle
         checks it (open proposals carry their parsed prediction; the
         analyst returns prediction_checks verdicts held|failed|unknown,
         filtered to real open slugs; the digest carries the ledger).
       - passing behaviors to preserve: the golden suite's most recent
         passing case ids (evals/results/latest.json) are a first-class
         input — proposals must not regress them (evals/results/latest.json
         absent = degraded to empty, noted in the digest).
       - grep-the-session-store: transcript excerpts are relevance-ranked
         (correction/focus terms first) instead of ingesting the
         transcript head — the session store is grepped, not dumped.

  C. Review digest (<=1 page artifact) + a short pointer pushed into the
     next morning_brief context (minimal documented context hook — the
     brief reads {ARTIFACT_DIR}/latest_pointer.txt; see
     skills/morning_brief/skill.py::_reflection_pointer_block).
     Staleness: proposals open >14 days are flagged in the digest (never
     auto-deleted — pruning is a human decision).

Identity (D10): scheduled jobs run under the `service` identity — the
ANALYSIS is service-scoped, but every memory WRITE goes to the target
user (default chuck) via the in-process interface, exactly like
recent_activity. The interface's _valid_user rejects service/unknown
writers, so this skill cannot accidentally write personal memory as
service.

Constraints:
  - Propose only: this skill NEVER applies harness changes, never
    restarts/recreates anything, never touches .env / compose files /
    memory privacy scoping (Tier 2/3 actions are out of scope by design).
  - The job writes ONLY to the proposals/ repo dir and its own artifact
    dir (enforced by the read-only repo mount + the code).
  - All writes are best-effort; a failed write never fails the job.
  - Max runtime: 600 seconds.
"""

import json
import logging
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("skill.harness_reflection")

# ---------------------------------------------------------------------------
# Configuration (env + skill.yml config)
# ---------------------------------------------------------------------------

DEFAULT_USER = os.environ.get("HARNESS_REFLECTION_USER", "chuck")
GIT_REPO = os.environ.get("HARNESS_REFLECTION_GIT_REPO", "/home/chuck/homelab")
PROPOSALS_DIR = Path(
    os.environ.get("HARNESS_REFLECTION_PROPOSALS_DIR", "/home/chuck/homelab/proposals")
)
ARTIFACT_DIR = Path(
    os.environ.get(
        "HARNESS_REFLECTION_ARTIFACT_DIR",
        "/home/chuck/data/media/homelab_reports/harness_reflection",
    )
)
MODEL_ALIAS = os.environ.get("HARNESS_REFLECTION_MODEL_ALIAS") or os.environ.get("HARNESS_DEFAULT_MODEL") or "matrix-coder"
MAX_PROPOSALS = int(os.environ.get("HARNESS_REFLECTION_MAX_PROPOSALS", "5"))
STALE_DAYS = int(os.environ.get("HARNESS_REFLECTION_STALE_DAYS", "14"))
MAX_MEMORIES = int(os.environ.get("HARNESS_REFLECTION_MAX_MEMORIES", "60"))
MAX_JOBS = int(os.environ.get("HARNESS_REFLECTION_MAX_JOBS", "50"))
MAX_GIT_COMMITS = int(os.environ.get("HARNESS_REFLECTION_MAX_GIT_COMMITS", "40"))
MAX_SESSIONS = int(os.environ.get("HARNESS_REFLECTION_MAX_SESSIONS", "4"))
MAX_SESSION_CHARS = int(os.environ.get("HARNESS_REFLECTION_MAX_SESSION_CHARS", "12000"))
MAX_LESSONS = int(os.environ.get("HARNESS_REFLECTION_MAX_LESSONS", "6"))
# P1-2 procedural memory: execution signals route to the skill-scoped
# lesson store (skills/runner/memory/lessons.py) as status=candidate
# drafts (Tier A) — never validated by the loop, never auto-applied.
# Personal-preference signals keep routing to the profile pipeline
# (profile_bullets, P1-1) and personal memory (the `lessons` path above).
MAX_SKILL_LESSONS = int(os.environ.get("HARNESS_REFLECTION_MAX_SKILL_LESSONS", "5"))
# P2-1: execution-trace summary (skills/runner/execution_traces.py) is a
# first-class reflection input — population stats over job outcomes +
# gateway telemetry (counts/durations only, never conversation text).
MAX_TRACE_SUMMARY_DAYS = int(os.environ.get("HARNESS_REFLECTION_TRACE_DAYS", "7"))
MAX_SUPERSEDES = int(os.environ.get("HARNESS_REFLECTION_MAX_SUPERSEDES", "5"))
MAX_CORRECTIONS = int(os.environ.get("HARNESS_REFLECTION_MAX_CORRECTIONS", "5"))
MAX_KANBAN_TASKS = int(os.environ.get("HARNESS_REFLECTION_MAX_KANBAN_TASKS", "20"))
MAX_KANBAN_EVENTS = int(os.environ.get("HARNESS_REFLECTION_MAX_KANBAN_EVENTS", "100"))
# P1-1 promotion pipeline: candidate profile bullets from repeated
# corrections/accepted steers. Propose-only — Chuck adds them (the
# human path is cli/memory-profile.sh add); steer candidates are Tier C
# and go through the proposals/ lifecycle instead.
MAX_PROFILE_BULLETS = int(os.environ.get("HARNESS_REFLECTION_MAX_PROFILE_BULLETS", "5"))
MIN_PROFILE_BULLET_COUNT = int(os.environ.get("HARNESS_REFLECTION_MIN_BULLET_COUNT", "2"))
# Bounded fetch of the newest log events before the friction filter (log
# rows vastly outnumber state/qa/deploy/merge rows; the filter keeps only
# friction lines, so the fetch must run ahead of the output cap).
KANBAN_LOG_FETCH_LIMIT = int(
    os.environ.get("HARNESS_REFLECTION_KANBAN_LOG_FETCH_LIMIT", "500")
)
# P3-1 failure mining: deterministic failure records (terminal cause +
# causal status + exactly one targeted component) over the window's
# failed jobs; capped so a failure storm cannot crowd the payload.
MAX_FAILURE_RECORDS = int(os.environ.get("HARNESS_REFLECTION_MAX_FAILURE_RECORDS", "12"))
# P3-1 preserve list: golden-suite case ids that PASSED in the most
# recent golden run (behaviors proposals must not regress).
MAX_PRESERVE = int(os.environ.get("HARNESS_REFLECTION_MAX_PRESERVE", "20"))
GOLDEN_RESULTS_PATH = Path(
    os.environ.get(
        "HARNESS_REFLECTION_GOLDEN_RESULTS",
        "/home/chuck/homelab/evals/results/latest.json",
    )
)
# P3-1 grep-the-session-store: rank transcript turns by friction/correction
# signal instead of ingesting the transcript head (set 0 for the legacy
# head-truncation behavior).
GREP_FOCUS_SESSIONS = os.environ.get(
    "HARNESS_REFLECTION_GREP_FOCUS", "1") not in ("0", "false", "")

# ai_kanban DB (the kanban board — SELECT only; the skill never writes here).
# Same pattern as the proposals index (skills/runner/proposals.py): lazy
# pymysql, short-lived connection, short timeouts, env-overridable.
KANBAN_DB_HOST = os.environ.get("KANBAN_DB_HOST", "192.168.4.54")
KANBAN_DB_PORT = int(os.environ.get("KANBAN_DB_PORT", "3306"))
# The password is env-only with an empty default (the proposals.py pattern —
# live credentials are never committed; the value lives in .env / the
# runner's env, see docs/operations/kanban-capture-env.md). Empty pass =
# the connect fails -> the input degrades to None ("kanban: SKIPPED").
KANBAN_DB_USER = os.environ.get("KANBAN_DB_USER", "ai-kanban")
KANBAN_DB_PASS = os.environ.get("KANBAN_DB_PASS", "")
KANBAN_DB_NAME = os.environ.get("KANBAN_DB_NAME", "ai_kanban")

# Where transcripts live (mirrors sessions.SESSIONS_ROOT; the env var is
# read directly so the skill degrades cleanly when the runner module is
# not importable, e.g. standalone unit tests).
SESSIONS_ROOT = Path(os.environ.get("SESSIONS_DATA_ROOT", "/data/sessions"))

# Evidence-ref grammar (deterministic guardrail):
#   memory:<id>  — a memory id from input 1
#   job:<id>     — a job_id from input 3
#   session:<id> — a session_id from input 2
#   git:<sha>    — a commit sha from input 4
#   kanban:<id>  — a kanban task (card) id from input 5 (the ai_kanban board)
#   user:<date> "<quoted statement>" — a verbatim user statement (required
#                  for memory-conventions scope-rule proposals)
EVIDENCE_RE = re.compile(
    r"^(memory|job|session|git|kanban):[A-Za-z0-9._-]+"
    r'|^user:\d{4}-\d{2}-\d{2}\s+"[^"]{3,400}"\Z'
)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")

# Guardrail: files a proposal may NEVER touch (privacy invariant +
# no-restart standing rule + secrets).
FORBIDDEN_FILE_RE = re.compile(
    r"(^|/)\.env(\.|$)|^compose/|docker-compose|(^|/)docker\.yml($|\.)"
    r"|^litellm/|qdrant|(^|/)memory/(policy|config|identity)\.py"
    r"|MEMORY_HOUSEHOLD|privacy",
    re.IGNORECASE,
)
# memory-conventions scope-rule changes are allowed ONLY with a quoted
# user statement as evidence.
CONVENTIONS_FILE = "agents-skills/memory-conventions/SKILL.md"

ANALYSIS_PROMPT = """You are the weekly harness-reflection analyst for a personal homelab assistant.
You analyze one week of signals and propose improvements. You are PROPPOSE-ONLY:
you never apply changes, never restart services, never edit config files.

Below are the signals from the last {days} days for user '{user}':
- MEMORIES: new/updated memory facts (id, date, scope, text)
- SESSIONS: ingested pi session transcripts (user/assistant turns, excerpts)
- JOBS: skill jobs (status, duration, errors, retries, approvals/cancels)
- GIT: commits to the homelab repo (sha, date, author, subject)
- KANBAN: ai_kanban board activity in the window — tasks (id, state, owner, qa_rounds, paused, state_changed_at, resolution), events (state/qa/deploy/merge transitions + friction log lines matching error/fail/retry/oom/timeout/HTTP 4xx-5xx; heartbeat excluded), and usage spend per task/owner. null means the board DB was unreachable this run (input skipped — do not cite kanban refs)
- TRACE SUMMARY (P2-1): population stats over the execution-trace store — per-status/per-skill job counts, duration percentiles, gateway-telemetry tool-failure counts (metadata only). null means the trace store was unavailable/empty this run (no trace refs). Use it to ground skill_lessons in POPULATION numbers (e.g. "skill X failed 4/6 jobs this week") instead of single anecdotes.
- OPEN PROPOSALS: already-open harness change proposals with their evidence refs (NEVER re-propose these — including with a different slug/title that cites the same evidence). Each may carry a `prediction` (the falsifiable outcome recorded when it was filed).
- PRESERVE LIST (P3-1): golden-suite case ids that PASSED in the most recent golden run (evals/results/latest.json) — the "passing behaviors to preserve". Never propose a change that would regress any of them; when a proposal touches behavior covered by a preserve case, its "eval" key must cite that case id. An empty list means no golden run is recorded on this host yet.
- FAILED JOBS (P3-1 failure mining): each failed job in the window is mined deterministically into terminal_cause + causal_status + component (exactly one targeted component). Ground lessons/proposals in these records; do not re-classify causes the miner already states.

Return STRICT JSON (no markdown fences, no commentary) with exactly these keys:
{{
  "supersedes": [{{"text": "<self-contained supersede statement>", "evidence": ["memory:<id>"]}}],
  "corrections": [{{"text": "<durable preference statement>", "evidence": ["session:<session_id>"], "count": <int>}}],
  "lessons": [{{"text": "<what happened> -> <what to do differently>", "evidence": ["job:<job_id>"]}}],
  "skill_lessons": [{{"skill": "<skill name from the JOBS signals>", "category": "execution|quality|verification|communication|workflow|output-format|general", "observation": "<what happened>", "recommendation": "<how to do it differently next time>", "evidence": ["job:<job_id>"]}}],
  "profile_bullets": [{{"text": "<durable bullet text>", "kind": "preference|pitfall|steer", "field": "<kebab-stable-key>", "count": <int>, "evidence": ["session:<session_id>"]}}],
  "proposals": [{{"slug": "<kebab-slug>", "title": "<one line>", "what": "<concrete diff or instruction>", "why": "<evidence summary>", "risk": "<risk + rollback>", "prediction": "<falsifiable, checkable outcome — the observable metric/behavior that must change if this proposal is applied, and the command or metric that measures it>", "files": ["<repo-relative paths>"], "evidence": ["<ref>"], "eval": "<golden-suite target case + before/after scores, if a matching eval exists in evals/fixtures/ — otherwise omit>"}}],
  "prediction_checks": [{{"slug": "<slug of an OPEN PROPOSAL that carries a prediction>", "verdict": "held|failed|unknown", "note": "<one line: what in the window's signals decided it>"}}]
}}

Rules:
- supersedes: ONLY for contradictions or superseded facts among the memories (or a memory contradicted by session/job evidence). Each text must be self-contained (readable without the old fact) and state the current truth — write ONLY the current truth, never "superseding earlier ..." variants: the memory write path merges it into the existing entry (write-time dedupe/supersede).
- corrections: the user corrected the assistant in a session ("no, ...", "I told you ...", "I said that last week"). Only when the SAME correction appears >=2 times (across turns/sessions). text = the durable preference.
- profile_bullets: PROMOTION candidates for the user's profile (P1-1) — durable preferences/pitfalls the user repeated: corrections seen >=2 times, accepted steers, or repeated explicit statements. count = occurrences in the window (>=2 required). field = suggested stable key (lowercase-kebab, stable across weeks). kind: preference (taste) | pitfall (trap to avoid) | steer (challenge rule). These are PROPOSALS: never written to the profile directly — the digest lists them and the user adds them (steer candidates are filed as proposals, Tier C).
- lessons: PERSONAL friction signals (failed jobs, lost work, restarts, retries, long durations) — how the USER's assistant should behave for them. text = "<what happened> -> <what to do differently>" WITHOUT a "Lesson" prefix (it is added automatically). When a lesson SUPERSEDES an earlier one (same lesson, updated counts/details), write ONLY the current truth — no "superseding earlier counts" variants: the memory write path merges it into the existing entry (write-time dedupe/supersede).
- skill_lessons: EXECUTION signals — procedural knowledge about HOW a specific skill works (P1-2 routing split). skill = the skill name from the JOBS/job_signals input. observation = what happened; recommendation = the concrete how-to for next time. These route to the skill-scoped lesson store as CANDIDATES (never validated, never applied by this run). Do NOT put personal aesthetic preferences here (those are corrections/profile_bullets) and do NOT put general personal friction here (that is lessons).
- proposals: harness changes that would reduce friction or close a captured gap. AT MOST 5. Every proposal needs >=1 evidence ref AND a falsifiable "prediction" (the deterministic guardrail SKIPS proposals without one — a prediction is a concrete, checkable statement: what observable change proves the fix worked, and the command/metric that measures it; never "the system improves"). If the change targets a behavior covered by the golden suite (evals/fixtures/), fill the "eval" key with the target case id(s) and the before/after measurement plan (run `python3 evals/golden.py` per docs/harness/EVAL_PROTOCOL.md); proposals touching measurable behavior WITHOUT an eval plan are flagged in the digest.
- prediction_checks (P3-1, checked next cycle): for EVERY open proposal that carries a prediction, judge from THIS window's signals whether the predicted change materialized ("held"), the signals contradict it ("failed"), or the signals cannot decide ("unknown"). Only slugs from the OPEN PROPOSALS list are valid — never invent slugs; omit open proposals whose prediction you cannot assess from the signals.
- Evidence ref grammar (use ONLY these forms, and ONLY ids that appear in the inputs above — never invent refs): memory:<id>, job:<job_id>, session:<session_id>, git:<sha>, kanban:<card_id>, user:<YYYY-MM-DD> "<quoted user statement>".
- Board refs (kanban:<card_id>) must appear in the KANBAN input (card_id = a task id from the KANBAN tasks list); when KANBAN is null, no kanban ref is valid.
- FORBIDDEN (drop any proposal that would touch these): .env files, compose/ files or restart semantics, memory privacy scoping (skills/runner/memory/*, household scope), litellm/ or qdrant config.
- {conventions} scope-rule changes ARE allowed ONLY when the proposal carries a user:<date> "<quoted user statement>" evidence ref quoting the user.
- If a signal is empty, return an empty list for that key. Do not invent evidence or signals."""

CONVENTIONS_CLAUSE = (
    f"agents-skills/memory-conventions/SKILL.md"
)


# ---------------------------------------------------------------------------
# Input collectors (each degrades to []/None on error — never fail the job)
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def _known_users() -> list[str]:
    """All real users from the identity map (excludes 'service')."""
    users: list[str] = []
    for part in os.environ.get("MEMORY_USER_KEYS", "").split(","):
        part = part.strip()
        if "=" not in part:
            continue
        user = part.split("=", 1)[0].strip()
        if user and user != "service" and user not in users:
            users.append(user)
    return users


def _collect_memories(user: str, days: int) -> list[dict]:
    """New/updated memories for the user in the window (both scopes).

    Uses the in-process interface (READ as the target user — the service
    identity has no personal memory; reading the target user's own
    private+household view is the same data the scheduled memory_review
    digest uses).
    """
    try:
        from memory import interface  # lazy: keep the skill importable standalone

        hits = interface.list_memories(user, limit=MAX_MEMORIES)
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the job
        logger.warning("harness_reflection: memory list failed for %s: %s", user, exc)
        return []
    cutoff = _now() - timedelta(days=days)
    out: list[dict] = []
    for h in hits:
        ts = _parse_ts(h.get("updated_at")) or _parse_ts(h.get("created_at"))
        if ts is not None and ts < cutoff:
            continue  # outside the window (dated facts only)
        meta = h.get("metadata") or {}
        out.append(
            {
                "id": str(h.get("id") or ""),
                "text": str(h.get("text") or "")[:300],
                "ts": (ts.isoformat()[:16] if ts else ""),
                "scope": h.get("source") or "private",
                "importance": str(meta.get("importance") or "normal"),
                "source": str(meta.get("source") or ""),
            }
        )
    return out


def _collect_sessions(user: str, days: int) -> list[dict]:
    """Ingested sessions for the user in the window (metadata + excerpts).

    Primary: the session_ingests index (sessions.list_ingests). Fallback
    (index down / no rows): scan the transcript dirs on disk for the
    window's days. Works with zero sessions (returns []).
    """
    cutoff = _now() - timedelta(days=days)
    cutoff_iso = cutoff.isoformat()
    rows: list[dict] = []
    try:
        import sessions  # lazy: runner module (container: /app on sys.path)

        rows = sessions.list_ingests(user, since=cutoff_iso, limit=20)
    except Exception as exc:  # noqa: BLE001 - degrade to disk scan
        logger.warning(
            "harness_reflection: session index unavailable (%s); scanning disk",
            exc,
        )

    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        sid = str(row.get("session_id") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        ingested_at = str(row.get("ingested_at") or "")
        day = ingested_at[:10]
        out.append(
            {
                "session_id": sid,
                "host": str(row.get("host") or ""),
                "ingested_at": ingested_at[:16],
                "excerpts": _read_transcript_excerpts(user, day, sid),
            }
        )
        if len(out) >= MAX_SESSIONS:
            break

    # Disk fallback (index down or empty): scan the user's day dirs.
    if not out:
        try:
            user_dir = SESSIONS_ROOT / user
            if user_dir.is_dir():
                for day_dir in sorted(user_dir.iterdir()):
                    if not day_dir.is_dir() or not re.match(r"^\d{4}-\d{2}-\d{2}$", day_dir.name):
                        continue
                    try:
                        day_ts = datetime.strptime(day_dir.name, "%Y-%m-%d").replace(
                            tzinfo=timezone.utc
                        )
                    except ValueError:
                        continue
                    if day_ts < cutoff:
                        continue
                    for f in sorted(day_dir.glob("*.jsonl")):
                        if len(out) >= MAX_SESSIONS:
                            break
                        if f.stem in seen:
                            continue
                        seen.add(f.stem)
                        out.append(
                            {
                                "session_id": f.stem,
                                "host": "disk-scan",
                                "ingested_at": day_dir.name,
                                "excerpts": _read_transcript_excerpts(user, day_dir.name, f.stem),
                            }
                        )
        except Exception as exc:  # noqa: BLE001
            logger.warning("harness_reflection: session disk scan failed: %s", exc)
    return out


def _read_transcript_excerpts(user: str, day: str, session_id: str) -> list[dict]:
    """Read a transcript jsonl and extract user/assistant turns (capped).

    Tolerant of shape: direct {"role","content"} lines (chat format) and
    nested {"message": {...}} lines (pi session jsonl). Returns
    [{"role","text"}] capped at MAX_SESSION_CHARS total.
    """
    path = SESSIONS_ROOT / user / day / f"{session_id}.jsonl"
    try:
        if not path.is_file():
            return []
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: transcript read failed %s: %s", path, exc)
        return []
    turns: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001 - not JSON; skip
            continue
        if not isinstance(obj, dict):
            continue
        candidates: list[Any] = [obj]
        msg = obj.get("message")
        if isinstance(msg, dict):
            candidates.append(msg)
        for cand in candidates:
            role = str(cand.get("role") or "").lower()
            if role not in ("user", "assistant"):
                continue
            content = cand.get("content")
            if isinstance(content, list):
                content = " ".join(
                    str(p.get("text", "")) for p in content if isinstance(p, dict)
                )
            content = str(content or "").strip()
            if not content:
                continue
            # Skip tool-result / system-ish user turns (pi wraps tool
            # output in user-role lines).
            if role == "user" and content.startswith("[tool"):
                continue
            turns.append({"role": "user" if role == "user" else "assistant", "text": content})
        # P3-1: parse the WHOLE transcript (grep the session store) — the
        # relevance selection below decides what enters the budget; an
        # early break would hide late-file correction signals.
    return _select_focused_turns(turns)
# P3-1 grep-the-session-store: correction markers (user pushback — the
# strongest correction signal) and focus terms (friction vocabulary) used
# to RANK transcript turns instead of ingesting the transcript head.
# NB: no trailing \b — several alternatives end in punctuation (no, / no.)
# where a word boundary can never match; a lookbehind guards the front.
_CORRECTION_RE = re.compile(
    r"(?<![A-Za-z])(no[.,]|wrong|not that|not what|I (told|said) you"
    r"|I (told|said)|actually|that's not|that is not|stop|don't do that)",
    re.I,
)
_FOCUS_RE = re.compile(
    r"\b(error|failed|failure|fix|retry|timeout|broken|bug|issue|problem"
    r"|crash|denied|refused|missing|invalid)\b", re.I)


def _score_turn(turn: dict) -> int:
    """P3-1: relevance score for one transcript turn (0-4)."""
    score = 0
    if turn["role"] == "user" and _CORRECTION_RE.search(turn["text"]):
        score += 3
    if _FOCUS_RE.search(turn["text"]):
        score += 1
    return score


def _select_focused_turns(turns: list[dict]) -> list[dict]:
    """P3-1: budget-constrained relevance selection — highest-scored turns
    are taken FIRST (stable: original order within a score) so a late
    correction turn survives even when earlier filler would exhaust the
    budget; turns are then re-emitted in chronological order so the
    excerpt still reads coherently. Total budget is never exceeded.
    Legacy head-truncation is kept behind GREP_FOCUS_SESSIONS=0."""
    for t in turns:
        t["text"] = t["text"][:2000]
    if not GREP_FOCUS_SESSIONS:
        budget = MAX_SESSION_CHARS
        out: list[dict] = []
        for t in turns:
            if budget <= 0:
                break
            t["text"] = t["text"][:budget]
            budget -= len(t["text"])
            out.append(t)
        return out
    budget = MAX_SESSION_CHARS
    ordered = [(i, t, _score_turn(t)) for i, t in enumerate(turns)]
    picked: set[int] = set()
    for i, t, _score in sorted(ordered, key=lambda it: (-it[2], it[0])):
        cost = len(t["text"])
        if cost <= budget:
            picked.add(i)
            budget -= cost
    return [
        {"role": t["role"], "text": t["text"]}
        for i, t, _score in ordered
        if i in picked
    ]


def _db_conn():
    """Open a short-lived MySQL connection (same pattern as recent_activity)."""
    import pymysql  # lazy

    return pymysql.connect(
        host=os.environ.get("MYSQL_DB_HOST", "thor.local"),
        port=int(os.environ.get("MYSQL_DB_PORT", "3306")),
        user=os.environ.get("AI_DB_USER", ""),
        password=os.environ.get("AI_DB_PASS", ""),
        database=os.environ.get("AI_DB_NAME", "homelab"),
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=10,
    )


def _kanban_conn():
    """Open a short-lived ai_kanban MySQL connection (SELECT only).

    Same pattern as the proposals index (skills/runner/proposals.py
    ``_db_conn``): lazy pymysql import (the host python3 has no pymysql —
    the import failure degrades the input, it never fails the run),
    short-lived connection, short timeouts, env-overridable credentials.
    The skill NEVER writes to this DB.
    """
    import pymysql  # lazy

    return pymysql.connect(
        host=KANBAN_DB_HOST,
        port=KANBAN_DB_PORT,
        user=KANBAN_DB_USER,
        password=KANBAN_DB_PASS,
        database=KANBAN_DB_NAME,
        charset="utf8mb4",
        connect_timeout=5,
        read_timeout=10,
    )


def _collect_jobs(user: str, days: int) -> list[dict]:
    """skill_jobs for the user in the window: failures, retries, durations,
    approvals/cancels.

    Includes service-identity jobs (D10): scheduled runs (recent_activity,
    memory_review, morning_brief, this skill) run under ``service`` but are
    the harness's weekly activity for the target user — friction signals
    (failures, retries, restarts) live there, so a strict user filter would
    leave the jobs input empty on this homelab.
    """
    try:
        conn = _db_conn()
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the job
        logger.warning("harness_reflection: MySQL unavailable: %s", exc)
        return []
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT skill, status, created_at, data
                FROM skill_jobs
                WHERE (JSON_UNQUOTE(JSON_EXTRACT(data, '$.user_id')) = %s
                       OR JSON_UNQUOTE(JSON_EXTRACT(data, '$.user_id')) = 'service')
                  AND created_at >= %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (user, (_now() - timedelta(days=days)).isoformat(), MAX_JOBS),
            )
            rows = cur.fetchall()
        out: list[dict] = []
        for skill, status, created_at, data in rows:
            try:
                d = json.loads(data) if isinstance(data, str) else (data or {})
            except Exception:  # noqa: BLE001
                d = {}
            created = _parse_ts(d.get("created_at") or created_at)
            completed = _parse_ts(d.get("completed_at"))
            duration_s = (
                int((completed - created).total_seconds())
                if (created and completed)
                else None
            )
            params = d.get("params") or {}
            intent = next(
                (str(params[k])[:120] for k in ("prompt", "query", "topic", "interests") if params.get(k)),
                "",
            )
            out.append(
                {
                    "job_id": str(d.get("job_id") or ""),
                    "skill": skill,
                    "status": status,
                    "intent": intent,
                    "error": str(d.get("error") or "")[:200],
                    "duration_s": duration_s,
                    "created_at": str(created_at)[:16],
                }
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: job query failed for %s: %s", user, exc)
        return []
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# P3-1 failure mining (deterministic — no LLM in the classification)
# ---------------------------------------------------------------------------

# (terminal_cause, causal_status, pattern) — first match wins. causal_status
# is "confirmed" for causes the error text states outright, "suspected" for
# causes inferred from weaker signals, "unknown" when nothing matches.
_CAUSE_PATTERNS: list[tuple[str, str, "re.Pattern"]] = [
    ("timeout", "confirmed",
     re.compile(r"timeout|timed out|deadline exceeded|read timed out", re.I)),
    ("connection", "confirmed",
     re.compile(r"connection (refused|reset|closed)|connect(ion)? (error|fail)"
                r"|ECONNREFUSED|unreachable|name or service not known"
                r"|getaddrinfo|broken pipe", re.I)),
    ("permission", "confirmed",
     re.compile(r"permission denied|unauthorized|forbidden|\b40[13]\b"
                r"|access denied|authentication|not authorized", re.I)),
    ("resource", "confirmed",
     re.compile(r"out of memory|\bOOM\b|no space left|disk full|quota exceeded"
                r"|too many open files|resource exhausted", re.I)),
    ("not_found", "confirmed",
     re.compile(r"\b404\b|not found|no such file|does not exist"
                r"|missing table|unknown column", re.I)),
    ("config", "suspected",
     re.compile(r"config(uration)? (error|missing|invalid|file)"
                r"|missing env|environment variable|not configured"
                r"|invalid config|unconfigured", re.I)),
    ("validation", "suspected",
     re.compile(r"validation|invalid (input|parameter|request|argument)"
                r"|bad request|\b400\b|constraint", re.I)),
]
# Exactly-one-component fallback: the first repo-relative path mentioned
# in the error text (when the job carries no skill name).
_REPO_PATH_RE = re.compile(
    r"\b((?:skills|scripts|evals|mcp|cli|litellm|docs|agents-skills"
    r"|compose|pi-extensions)/[A-Za-z0-9._/-]+)")


def _classify_failure(error: Any) -> tuple[str, str]:
    """(terminal_cause, causal_status) from the error text — deterministic."""
    text = str(error or "")
    for cause, status, rx in _CAUSE_PATTERNS:
        if rx.search(text):
            return cause, status
    return "unknown", "unknown"


def mine_failures(failed_jobs: list[dict]) -> list[dict]:
    """P3-1: one enriched failure record per failed job — terminal cause +
    causal status + EXACTLY ONE targeted component (the job's skill when
    known, else the first repo path in the error, else "harness")."""
    out: list[dict] = []
    for j in (failed_jobs or [])[:MAX_FAILURE_RECORDS]:
        cause, status = _classify_failure(j.get("error"))
        component = str(j.get("skill") or "").strip()
        if not component:
            m = _REPO_PATH_RE.search(str(j.get("error") or ""))
            component = m.group(1) if m else "harness"
        out.append(
            {
                "job_id": j.get("job_id"),
                "skill": j.get("skill"),
                "error": str(j.get("error") or "")[:300],
                "terminal_cause": cause,
                "causal_status": status,
                "component": component,
            }
        )
    return out


def _job_signals(jobs: list[dict]) -> dict:
    """Derive friction signals from the raw job list (deterministic)."""
    failed = [j for j in jobs if j["status"] in ("failed", "interrupted")]
    cancelled = [j for j in jobs if j["status"] == "cancelled"]
    approvals = [j for j in jobs if j["status"] == "awaiting_approval"]
    # Retries: same skill + same intent re-run >=2 times in the window.
    by_key: dict[tuple, list[dict]] = {}
    for j in jobs:
        by_key.setdefault((j["skill"], j["intent"]), []).append(j)
    retried = [
        {"skill": k[0], "intent": k[1], "runs": len(v), "job_ids": [x["job_id"] for x in v]}
        for k, v in by_key.items()
        if len(v) >= 2
    ]
    durations = sorted(
        (j["duration_s"] for j in jobs if j["duration_s"] is not None), reverse=True
    )
    return {
        "failed": failed,
        "cancelled": cancelled,
        "awaiting_approval": approvals,
        "retried": retried,
        "slowest": durations[:3],
        # P3-1: enriched failure records (terminal cause + causal status +
        # exactly one targeted component) — the mining output.
        "failure_mining": mine_failures(failed),
    }


def _collect_git(days: int) -> list[dict]:
    """Git log of the homelab repo in the window (what changed, by whom).

    Best-effort: the repo must be reachable (mounted read-only in the
    container). Degrades to [] when absent (e.g. standalone runs).
    """
    if not GIT_REPO or not Path(GIT_REPO).is_dir():
        logger.info("harness_reflection: git repo %s not reachable — skipping", GIT_REPO)
        return []
    try:
        env = dict(os.environ)
        env["GIT_OPTIONAL_LOCKS"] = "0"  # never write to the (ro) repo
        res = subprocess.run(
            [
                "git",
                f"-C",
                GIT_REPO,
                "log",
                f"--since={days} days ago",
                f"-n",
                str(MAX_GIT_COMMITS),
                "--date=short",
                "--pretty=format:%H%x1f%ad%x1f%an%x1f%s",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            env=env,
        )
        if res.returncode != 0:
            logger.warning("harness_reflection: git log failed: %s", res.stderr[:200])
            return []
        out: list[dict] = []
        for line in res.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) < 4:
                continue
            out.append(
                {
                    "sha": parts[0][:12],
                    "date": parts[1],
                    "author": parts[2],
                    "subject": parts[3][:160],
                }
            )
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: git log error: %s", exc)
        return []


def _ms_to_iso(ms: Any) -> str:
    """Epoch milliseconds (the ai_kanban ts format) -> ISO 8601 UTC."""
    try:
        v = int(ms)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    try:
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


# Friction patterns for kanban log events (case-insensitive): the words
# error/fail/retry/oom/timeout + HTTP 4xx/5xx status codes. The numeric
# branch requires a word start and a non-word char after the code, so
# "1280x480" / "500ms" / "480p" do not match.
KANBAN_FRICTION_RE = re.compile(
    r"\b(error|fail|retry|oom|timeout)"
    r"|\b(4\d{2}|5\d{2})(?!\w)",
    re.IGNORECASE,
)


def _kanban_friction(payload: Any) -> bool:
    """True when a kanban log-event payload matches a friction pattern."""
    if isinstance(payload, (dict, list)):
        try:
            text = json.dumps(payload, default=str)
        except Exception:  # noqa: BLE001
            text = str(payload)
    else:
        text = str(payload or "")
    return bool(KANBAN_FRICTION_RE.search(text))


def _kanban_event_detail(etype: str, payload: Any) -> str:
    """Compact one-line detail for a kanban event (capped at 200 chars)."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:  # noqa: BLE001 - not JSON; use verbatim
            return payload[:200]
    if not isinstance(payload, dict):
        return str(payload or "")[:200]
    if etype == "log":
        line = str(payload.get("line") or "")
        if line:
            return line[:200]
    if etype == "state":
        detail = f"{payload.get('from')} -> {payload.get('to')}"
        reason = str(payload.get("reason") or "")
        if reason:
            detail += f" ({reason})"
        return detail[:200]
    if etype == "qa":
        detail = f"pass={payload.get('pass')} round={payload.get('round')}"
        feedback = str(payload.get("feedback") or "")
        if feedback:
            detail += f" feedback={feedback[:120]}"
        return detail[:200]
    if etype == "deploy":
        detail = f"status={payload.get('status')} target={payload.get('target')}"
        extra = str(payload.get("detail") or "")
        if extra:
            detail += f" {extra}"
        return detail[:200]
    return json.dumps(payload, default=str)[:200]


def _collect_kanban(user: str, days: int) -> Optional[dict]:
    """Kanban board activity in the window — the fifth capture input.

    Best-effort, SELECT-only against the ai_kanban MySQL (same server as
    the proposals index). Returns None when the DB is unreachable or any
    query fails (the digest notes the skip) — never fails the run, so the
    run works with any subset of inputs present. Timestamps in ai_kanban
    are epoch MILLISECONDS.

    Collects (window = the last `days` days):
      - tasks (created_at or state_changed_at in the window): id, state,
        state_changed_at, qa_rounds, paused, owner, resolution
      - task_events (by ts): state/qa/deploy/merge events + log events
        whose payload matches a friction pattern (error/fail/retry/oom/
        timeout/HTTP 4xx-5xx); heartbeat events are excluded entirely
      - usage (by ts): spend per task/owner (+ the window total)
    """
    cutoff_ms = int((_now() - timedelta(days=days)).timestamp() * 1000)
    try:
        conn = _kanban_conn()
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_reflection: kanban DB unavailable: %s", exc)
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, state_changed_at, qa_rounds, paused,
                       owner, resolution
                FROM tasks
                WHERE created_at >= %s OR state_changed_at >= %s
                ORDER BY state_changed_at DESC
                LIMIT %s
                """,
                (cutoff_ms, cutoff_ms, MAX_KANBAN_TASKS),
            )
            task_rows = cur.fetchall()
        with conn.cursor() as cur:
            # heartbeat is excluded in SQL (thousands of rows; pure noise).
            cur.execute(
                """
                SELECT task_id, ts, type, payload
                FROM task_events
                WHERE ts >= %s AND type IN ('state', 'qa', 'deploy', 'merge')
                ORDER BY ts DESC
                LIMIT %s
                """,
                (cutoff_ms, MAX_KANBAN_EVENTS),
            )
            structured_rows = cur.fetchall()
        with conn.cursor() as cur:
            # Newest log rows first; the friction filter runs in Python
            # (bounded by KANBAN_LOG_FETCH_LIMIT, then by MAX_KANBAN_EVENTS
            # on the combined output below).
            cur.execute(
                """
                SELECT task_id, ts, type, payload
                FROM task_events
                WHERE ts >= %s AND type = 'log'
                ORDER BY ts DESC
                LIMIT %s
                """,
                (cutoff_ms, KANBAN_LOG_FETCH_LIMIT),
            )
            log_rows = cur.fetchall()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT task_id, owner, SUM(cost) AS total_cost,
                       SUM(tokens_in) AS tokens_in, SUM(tokens_out) AS tokens_out,
                       COUNT(*) AS n_calls
                FROM `usage`
                WHERE ts >= %s
                GROUP BY task_id, owner
                ORDER BY total_cost DESC
                LIMIT %s
                """,
                (cutoff_ms, MAX_KANBAN_TASKS),
            )
            usage_rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: kanban query failed for %s: %s", user, exc)
        return None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    tasks: list[dict] = []
    for row in task_rows:
        tid, state, changed_ms, qa_rounds, paused, owner, resolution = row
        tasks.append(
            {
                "id": str(tid),
                "state": str(state or ""),
                "state_changed_at": _ms_to_iso(changed_ms),
                "qa_rounds": int(qa_rounds or 0),
                "paused": bool(paused),
                "owner": str(owner or ""),
                "resolution": str(resolution or "")[:300],
            }
        )

    def _event(task_id: Any, ts_ms: Any, etype: Any, payload: Any) -> dict:
        return {
            "task_id": "" if task_id is None else str(task_id),
            "ts": _ms_to_iso(ts_ms),
            "type": str(etype or ""),
            "detail": _kanban_event_detail(str(etype or ""), payload),
        }

    events: list[dict] = [_event(*row) for row in structured_rows]
    for row in log_rows:
        if _kanban_friction(row[3]):
            events.append(_event(*row))
    events.sort(key=lambda e: e["ts"], reverse=True)
    events = events[:MAX_KANBAN_EVENTS]

    usage: list[dict] = []
    spend = 0.0
    for task_id, owner, total_cost, tokens_in, tokens_out, n_calls in usage_rows:
        cost = float(total_cost or 0)
        spend += cost
        usage.append(
            {
                "task_id": "" if task_id is None else str(task_id),
                "owner": str(owner or ""),
                "spend_usd": round(cost, 4),
                "tokens_in": int(tokens_in or 0),
                "tokens_out": int(tokens_out or 0),
                "calls": int(n_calls or 0),
            }
        )
    return {
        "tasks": tasks,
        "events": events,
        "usage": usage,
        "spend_usd": round(spend, 4),
    }


def _collect_open_proposals() -> list[dict]:
    """Existing open proposals (dedup input). Degrades to [] when the
    index is down (file-only mode: dedup then uses the proposals/ dir)."""
    try:
        import proposals  # lazy: runner module

        return proposals.list_proposals(status="open", limit=50)
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: open-proposal query failed: %s", exc)
        return _open_proposals_from_disk()


def _collect_trace_summary(days: int) -> Optional[dict]:
    """P2-1 first-class input: the execution-trace population summary.

    Aggregate stats over the durable trace store (skills/runner/
    execution_traces.py): per-status/per-skill job counts, duration
    percentiles, telemetry tool-failure counts. METADATA ONLY — no
    conversation text ever enters the reflection payload from here.
    Degrades to None when the store module is unavailable (standalone
    runs) or empty — the analysis proceeds without it.
    """
    try:
        import execution_traces  # lazy: runner module

        summary = execution_traces.trace_summary(days=days)
        if not summary or summary.get("jobs_total", 0) == 0:
            # Keep the telemetry block even with zero job traces (the
            # gateway callback may have reported usage-only events).
            tel = summary.get("telemetry") or {} if isinstance(summary, dict) else {}
            if not tel or tel.get("events_total", 0) == 0:
                return None
        return summary
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_reflection: trace summary unavailable: %s", exc)
        return None


def _open_proposals_from_disk() -> list[dict]:
    """File-only fallback for dedup (index down): scan proposals/*.md."""
    out: list[dict] = []
    try:
        if not PROPOSALS_DIR.is_dir():
            return out
        for f in sorted(PROPOSALS_DIR.glob("*.md")):
            m = re.match(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$", f.name)
            if not m:
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                continue
            title = ""
            for line in text.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            out.append({"slug": m.group(2), "title": title, "created_at": m.group(1)})
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: proposals dir scan failed: %s", exc)
    return out


def _collect_preserve_behaviors() -> list[dict]:
    """P3-1: the "passing behaviors to preserve" list — golden-suite case
    ids that PASSED in the most recent golden run (evals/results/latest.
    json, written by `python3 evals/golden.py run --live`). Proposals
    must not regress these behaviors. Degrades to [] when no golden run
    has been recorded on this host (the digest notes it).
    """
    try:
        if not GOLDEN_RESULTS_PATH.is_file():
            return []
        record = json.loads(GOLDEN_RESULTS_PATH.read_text(encoding="utf-8"))
        out: list[dict] = []
        for e in record.get("evals") or []:
            if isinstance(e, dict) and e.get("passed") is True:
                out.append(
                    {"id": str(e.get("id") or ""), "category": str(e.get("category") or "")}
                )
            if len(out) >= MAX_PRESERVE:
                break
        return out
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_reflection: golden preserve list unavailable: %s", exc)
        return []


# P3-1: the falsifiable prediction rendered in a proposal file
# ("## Prediction ..." up to the next "## " heading or EOF).
_PREDICTION_SECTION_RE = re.compile(
    r"^## Prediction[^\n]*\n(.*?)(?=^## |\Z)", re.M | re.S)


def _prediction_from_proposal_file(slug: str) -> str:
    """Best-effort: extract the recorded falsifiable prediction from a
    proposal file (proposals/<date>-<slug>.md) — the next-cycle check
    input (P3-1). Returns "" when no prediction is recorded (pre-P3-1
    proposals) or the file is unreadable."""
    if not slug:
        return ""
    try:
        for f in sorted(PROPOSALS_DIR.glob(f"*-{slug}.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            m = _PREDICTION_SECTION_RE.search(text)
            if not m:
                continue
            pred = " ".join(m.group(1).split())
            # Skip the "no prediction yet" placeholder the template uses.
            if pred and not pred.startswith("_("):
                return pred[:400]
    except Exception:  # noqa: BLE001 - degrade, never fail the run
        pass
    return ""


def _augment_predictions(open_proposals: list[dict]) -> None:
    """P3-1: attach each open proposal's recorded prediction (parsed from
    its proposal file) so the NEXT cycle can check it. Mutates in place;
    DB rows carry no prediction column, so the file is the source."""
    for p in open_proposals:
        if isinstance(p, dict) and p.get("prediction") is None:
            p["prediction"] = _prediction_from_proposal_file(str(p.get("slug") or ""))


# ---------------------------------------------------------------------------
# Analysis (one LLM call; deterministic guardrails applied to the output)
# ---------------------------------------------------------------------------


def _analysis_payload(inputs: dict[str, Any]) -> str:
    """Serialize the inputs for the LLM (size-capped).

    The cap covers all six inputs: kanban (the fifth capture input) is
    compacted per-item (resolution 120 / detail 160 / top-5 usage) so a
    busy board cannot crowd the other inputs out of the payload.
    """
    kanban = inputs.get("kanban")
    payload = {
        "memories": inputs["memories"][:MAX_MEMORIES],
        "sessions": [
            {
                "session_id": s["session_id"],
                "host": s["host"],
                "ingested_at": s["ingested_at"],
                "turns": s["excerpts"],
            }
            for s in inputs["sessions"]
        ],
        "jobs": inputs["jobs"][:MAX_JOBS],
        "job_signals": {
            # P3-1: the failed list IS the failure-mining output (each
            # record carries terminal_cause + causal_status + component).
            "failed": [
                {
                    "job_id": r["job_id"],
                    "skill": r["skill"],
                    "error": r["error"],
                    "terminal_cause": r["terminal_cause"],
                    "causal_status": r["causal_status"],
                    "component": r["component"],
                }
                for r in inputs["signals"].get("failure_mining", [])
            ],
            "retried": inputs["signals"]["retried"],
            "cancelled": [j["job_id"] for j in inputs["signals"]["cancelled"]],
            "awaiting_approval": [j["job_id"] for j in inputs["signals"]["awaiting_approval"]],
            "slowest_durations_s": inputs["signals"]["slowest"],
        },
        # P3-1: passing behaviors to preserve (golden-suite case ids from
        # the most recent golden run; [] when none is recorded yet).
        "preserve_behaviors": inputs.get("preserve_behaviors") or [],
        "git": inputs["git"],
        # null = the ai_kanban DB was unreachable this run (input skipped;
        # the LLM must not cite kanban refs in that case).
        "kanban": (
            None
            if kanban is None
            else {
                "tasks": [
                    {
                        "id": t["id"],
                        "state": t["state"],
                        "owner": t["owner"],
                        "qa_rounds": t["qa_rounds"],
                        "paused": t["paused"],
                        "state_changed_at": t["state_changed_at"],
                        "resolution": t["resolution"][:120],
                    }
                    for t in kanban["tasks"]
                ],
                "events": [
                    {
                        "task_id": e["task_id"],
                        "ts": e["ts"][:16],
                        "type": e["type"],
                        "detail": e["detail"][:160],
                    }
                    for e in kanban["events"]
                ],
                "usage": kanban["usage"][:5],
                "spend_usd": kanban["spend_usd"],
            }
        ),
        # P2-1: execution-trace population summary (metadata only).
        "trace_summary": inputs.get("trace_summary"),
        "open_proposals": [
            {
                "slug": p["slug"],
                "title": p["title"],
                "evidence": [str(r) for r in (p.get("evidence") or [])][:10],
                # P3-1: the recorded falsifiable prediction (parsed from
                # the proposal file) — the next-cycle check input.
                "prediction": (p.get("prediction") or "")[:400],
            }
            for p in inputs["open_proposals"]
        ],
    }
    return json.dumps(payload, indent=1, default=str)[:24000]


def _analyze(client: Any, user: str, days: int, inputs: dict[str, Any]) -> dict:
    """One LLM call -> the four output classes ({} on any failure)."""
    prompt = ANALYSIS_PROMPT.format(
        days=days,
        user=user,
        conventions=CONVENTIONS_CLAUSE,
    )
    try:
        res = client.chat_completion(
            MODEL_ALIAS,
            [
                {
                    "role": "system",
                    "content": "You are a precise, conservative harness analyst. "
                    "You output strict JSON only. You never invent evidence.",
                },
                {"role": "user", "content": f"{prompt}\n\nSIGNALS:\n{_analysis_payload(inputs)}"},
            ],
            temperature=0.2,
        )
        text = (res.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        if not text:
            return {}
        # Tolerate a stray markdown fence.
        m = re.match(r"^```(?:json)?\s*(.*?)\s*```\s*$", text, re.DOTALL)
        if m:
            text = m.group(1)
        data = json.loads(text)
        if not isinstance(data, dict):
            return {}
        out: dict[str, list] = {}
        for key in ("supersedes", "corrections", "lessons", "proposals",
                    "profile_bullets", "skill_lessons", "prediction_checks"):
            items = data.get(key) or []
            out[key] = items if isinstance(items, list) else []
        # P3-1 guardrail: prediction_checks may only reference REAL open
        # proposal slugs (never invented ones).
        open_slugs = {
            str(p.get("slug") or "").strip().lower()
            for p in inputs["open_proposals"]
        }
        checks = []
        for c in out["prediction_checks"]:
            if not isinstance(c, dict):
                continue
            slug = str(c.get("slug") or "").strip().lower()
            if slug not in open_slugs:
                continue
            verdict = str(c.get("verdict") or "").strip().lower()
            if verdict not in ("held", "failed", "unknown"):
                verdict = "unknown"
            checks.append(
                {"slug": slug, "verdict": verdict, "note": str(c.get("note") or "")[:200]}
            )
        out["prediction_checks"] = checks
        return out
    except Exception as exc:  # noqa: BLE001 - degrade: deterministic fallback only
        logger.warning("harness_reflection: LLM analysis failed: %s", exc)
        return {}


# ---------------------------------------------------------------------------
# Deterministic guardrails (never trust the LLM output)
# ---------------------------------------------------------------------------


def _valid_evidence_refs(refs: Any, inputs: dict[str, Any]) -> list[str]:
    """Keep only evidence refs that match the grammar AND point at a real
    input (no invented refs). Returns the validated refs."""
    if not isinstance(refs, list):
        return []
    memory_ids = {m["id"] for m in inputs["memories"] if m.get("id")}
    job_ids = {j["job_id"] for j in inputs["jobs"] if j.get("job_id")}
    session_ids = {s["session_id"] for s in inputs["sessions"] if s.get("session_id")}
    git_shas = {g["sha"] for g in inputs["git"] if g.get("sha")}
    kanban_data = inputs.get("kanban")
    kanban_ids = (
        {str(t["id"]) for t in kanban_data["tasks"] if t.get("id")}
        if kanban_data
        else set()
    )
    valid: list[str] = []
    for ref in refs:
        ref = str(ref or "").strip()
        if not EVIDENCE_RE.match(ref):
            continue
        kind = ref.split(":", 1)[0]
        target = ref.split(":", 1)[1].strip()
        if kind == "memory" and target not in memory_ids:
            continue
        if kind == "job" and target not in job_ids:
            continue
        if kind == "session" and target not in session_ids:
            continue
        if kind == "git" and target not in git_shas:
            continue
        if kind == "kanban" and target not in kanban_ids:
            continue
        # user:<date> "<statement>" — verbatim statement; validated by the
        # grammar (quoted, >=3 chars). No input check possible (it is a
        # quote of the user, not a store id).
        valid.append(ref)
    return valid


def _proposal_allowed(p: dict, inputs: dict[str, Any]) -> tuple[bool, str]:
    """Apply the proposal guardrails. Returns (allowed, reason)."""
    evidence = _valid_evidence_refs(p.get("evidence"), inputs)
    if not evidence:
        return False, "no valid evidence ref"
    files = [str(f) for f in (p.get("files") or []) if str(f).strip()]
    if not files:
        return False, "no target files"
    for f in files:
        if FORBIDDEN_FILE_RE.search(f):
            return False, f"forbidden target: {f}"
        if f == CONVENTIONS_FILE and not any(r.startswith("user:") for r in evidence):
            return False, "memory-conventions change requires a quoted user statement"
    return True, ""


def _dedupe_proposal(p: dict, open_proposals: list[dict], date_str: str) -> tuple[bool, str]:
    """Never re-propose something already open (slug, title, or
    evidence match).

    Returns (is_duplicate, reason) — True when the proposal must be
    skipped (already open / file exists), False when it may proceed.
    """
    slug = str(p.get("slug") or "").strip().lower()
    title = str(p.get("title") or "").strip().lower()
    # Evidence refs this proposal would cite. Raw refs are fine here:
    # invented refs cannot match the real refs of an open proposal.
    new_refs = {str(r).strip() for r in (p.get("evidence") or []) if str(r or "").strip()}
    for op in open_proposals:
        op_slug = str(op.get("slug") or "").strip().lower()
        if slug and slug == op_slug:
            return True, f"slug already open: {op.get('slug')}"
        if title and title == str(op.get("title") or "").strip().lower():
            return True, f"title already open: {op.get('slug')}"
        # Evidence overlap: the LLM can re-word a finding (new slug/title)
        # while citing the same jobs/memories. If the two proposals share
        # at least half of each other's evidence refs (>=1), it is the
        # same underlying finding — skip it; the reviewer can extend the
        # open proposal instead. (Disk-fallback rows carry no evidence,
        # so this never fires in file-only mode.)
        op_refs = {str(r).strip() for r in (op.get("evidence") or []) if str(r or "").strip()}
        if new_refs and op_refs:
            overlap = len(new_refs & op_refs)
            if overlap >= 1 and overlap * 2 >= len(new_refs) and overlap * 2 >= len(op_refs):
                return True, f"evidence already open in {op.get('slug')}"
    # Same-day file already exists?
    if slug:
        try:
            if (PROPOSALS_DIR / f"{date_str}-{slug}.md").is_file():
                return True, f"proposal file already exists: {slug}"
        except Exception:  # noqa: BLE001
            pass
    return False, ""


def _slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    return s[:64].strip("-")


# ---------------------------------------------------------------------------
# Writes (all best-effort; a failure never fails the job)
# ---------------------------------------------------------------------------


def _write_memory_fact(
    user: str,
    text: str,
    importance: str = "normal",
    source: str = "harness_reflection",
    job: Any = None,
    tier_evidence: Optional[list] = None,
) -> bool:
    """Store one durable fact for the TARGET USER (never service).

    infer=False: the text is stored verbatim (no extraction LLM) — the
    reflection output is already distilled and must not be paraphrased.

    ``tier_evidence`` (P1-4): the validated evidence refs behind this
    write — carried into the uniform Tier A/B audit log (ids/refs only).
    """
    try:
        from memory import interface  # lazy

        ids = interface.learn_from_turn(
            user,
            [{"role": "user", "content": text}],
            source=source,
            importance=importance,
            confidence="high" if importance == "high" else "normal",
            infer=False,
            agent_id="harness_reflection",
            tier_evidence=tier_evidence,
        )
        if job is not None and hasattr(job, "add_log"):
            job.add_log(f"Memory write ({source}, {importance}): stored={len(ids)}")
        return bool(ids)
    except Exception as exc:  # noqa: BLE001 - writes are non-fatal
        logger.warning("harness_reflection: memory write failed for %s: %s", user, exc)
        return False


def _tier_log_docs(user: str, operation: str, evidence: list,
                   revert: str) -> None:
    """P1-4: log a Tier-C propose-only artifact in the uniform tier log.

    Best-effort; the audit sink never fails the run. Evidence = refs/ids
    only (the proposal file itself is the artifact; this entry carries no
    free text). The proposal lifecycle remains the ONLY approval gate —
    this logging grants nothing.
    """
    try:
        from memory import tierlog as _tierlog  # lazy: runner module
        _tierlog.record(
            user, _tierlog.SURFACE_DOCS, operation, tier=_tierlog.TIER_C,
            evidence=evidence, revert=revert,
            source="harness_reflection", agent="harness_reflection",
        )
    except Exception as exc:  # noqa: BLE001 - audit log never breaks runs
        logger.warning("harness_reflection: tier log record failed: %s", exc)


def _apply_maintenance(
    user: str, analysis: dict, inputs: dict[str, Any], job: Any
) -> dict:
    """Tier 0 writes: supersede statements, correction preferences,
    friction lessons. Returns per-class counts + the stored texts."""
    result = {"supersedes": [], "corrections": [], "lessons": []}

    # --- supersede statements (contradictions / superseded facts) ---
    for item in analysis.get("supersedes", [])[:MAX_SUPERSEDES]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        refs = _valid_evidence_refs(item.get("evidence"), inputs)
        if len(text) < 10 or not refs:
            continue
        if _write_memory_fact(user, text, importance="normal", job=job,
                              tier_evidence=refs):
            result["supersedes"].append(text)

    # --- corrections (same correction >=2x -> preference, importance=high) ---
    for item in analysis.get("corrections", [])[:MAX_CORRECTIONS]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        refs = _valid_evidence_refs(item.get("evidence"), inputs)
        try:
            count = int(item.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        if len(text) < 10 or not refs or count < 2:
            continue
        # Provenance: session ref + date (per the contract).
        session_ref = next((r for r in refs if r.startswith("session:")), refs[0])
        text = f"{text} (preference; corrected the assistant {count}x — {session_ref}, {inputs['date_str']})"
        if _write_memory_fact(user, text, importance="high", job=job,
                              tier_evidence=refs):
            result["corrections"].append(text)

    # --- friction lessons (LLM first, deterministic fallback) ---
    lessons: list[tuple[str, list[str]]] = []
    for item in analysis.get("lessons", []):
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        refs = _valid_evidence_refs(item.get("evidence"), inputs)
        if len(text) < 10 or not refs:
            continue
        lessons.append((text, refs))
    if not lessons:
        # Deterministic fallback: one lesson per unique failed skill and
        # per re-run pattern (no LLM needed; keeps the run useful even
        # when the model call fails).
        signals = inputs["signals"]
        seen_skills: set[str] = set()
        for j in signals["failed"]:
            if j["skill"] in seen_skills:
                continue
            seen_skills.add(j["skill"])
            err = j["error"][:100] or "unknown error"
            lessons.append(
                (
                    f"{j['skill']} job failed ({err}) -> check the skill's inputs and "
                    f"logs before re-running; capture the failing case in a test.",
                    [f"job:{j['job_id']}"] if j["job_id"] else [],
                )
            )
            if len(lessons) >= 3:
                break
        for r in signals["retried"][:2]:
            lessons.append(
                (
                    f"{r['skill']} was re-run {r['runs']}x in one week "
                    f"(intent: {r['intent'][:80] or 'n/a'}) -> the first run likely "
                    f"misfired; tighten the skill's input validation or defaults.",
                    r["job_ids"][:2],
                )
            )
    for text, refs in lessons[:MAX_LESSONS]:
        # Structured lesson format (per the contract).
        if not re.match(r"^Lesson \(\d{4}-\d{2}-\d{2}\):", text):
            text = f"Lesson ({inputs['date_str']}): {text}"
        if _write_memory_fact(user, text, importance="normal", job=job,
                              tier_evidence=refs):
            result["lessons"].append(text)

    return result


# ---------------------------------------------------------------------------
# P1-1 promotion pipeline: candidate profile bullets (propose-only)
# ---------------------------------------------------------------------------


def _profile_data_dir() -> str:
    return os.environ.get("MEMORY_PROFILE_DIR", "/home/chuck/data/user-model")


def _existing_profile_fields(user: str) -> set:
    """Field keys already in the user's profile (dedupe; best-effort).

    The candidate pipeline must not re-propose a bullet that is already
    in the profile. Degrades to an empty set (no dedupe) when the
    profile store is unreachable — the digest reviewer is the safety net.
    """
    try:
        from memory import profile as _profile  # lazy: runner module
        doc = _profile.load_profile(user)
        return set((doc.get("bullets") or {}).keys())
    except Exception as exc:  # noqa: BLE001 - dedupe is best-effort
        logger.warning("harness_reflection: profile dedupe unavailable: %s", exc)
        return set()


def _apply_profile_bullets(
    user: str, analysis: dict, inputs: dict[str, Any], date_str: str, job: Any,
    dry_run: bool = False,
) -> dict:
    """P1-1 promotion pipeline: candidate profile bullets (PROPOSE-ONLY).

    ``harness_reflection`` proposes candidate bullets from repeated
    corrections / accepted steers (>= MIN_PROFILE_BULLET_COUNT
    occurrences, with validated evidence refs); Chuck adds them ("same
    lifecycle as proposals"):

      - preference/pitfall candidates -> the digest section with the
        exact ``cli/memory-profile.sh add ...`` command (the human add
        path, POST /api/memory/profile/bullet);
      - steer candidates -> Tier C (P1-4 ladder: adding/editing steering
        rules requires approval): filed as proposals through the
        proposals/ lifecycle — NEVER written to the profile by this run.

    Deterministic guardrails: kind whitelist, occurrence floor,
    evidence refs must resolve to real inputs (no invented refs),
    stable kebab field keys, dedupe against the current profile and the
    open proposals, cap MAX_PROFILE_BULLETS/run. This function writes
    NOTHING to the profile store. ``dry_run=True`` previews the
    candidates WITHOUT filing steer proposals (no file writes, no DB
    rows) — used by dryrun_promote.py over archived reflections.
    """
    result: dict[str, Any] = {
        "candidates": [],
        "steer_proposals": {"new": [], "skipped": []},
        "skipped": [],
    }
    existing_fields = _existing_profile_fields(user)
    open_slugs = {str(p.get("slug") or "") for p in inputs["open_proposals"]}
    seen_fields: set = set()
    accepted = 0
    for item in analysis.get("profile_bullets", []):
        if accepted >= MAX_PROFILE_BULLETS:
            result["skipped"].append(f"cap {MAX_PROFILE_BULLETS}/run reached")
            break
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        kind = str(item.get("kind") or "preference").strip().lower()
        if kind not in ("preference", "pitfall", "steer"):
            kind = "preference"
        try:
            count = int(item.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        refs = _valid_evidence_refs(item.get("evidence"), inputs)
        field = _slugify(str(item.get("field") or ""))
        if not field:
            field = _slugify(text)[:48] or "profile-bullet"
        # --- deterministic guardrails (never trust the LLM output) ---
        if len(text) < 10:
            result["skipped"].append(f"{field}: text too short")
            continue
        if count < MIN_PROFILE_BULLET_COUNT:
            result["skipped"].append(
                f"{field}: needs >= {MIN_PROFILE_BULLET_COUNT} occurrences "
                f"(got {count})"
            )
            continue
        if not refs:
            result["skipped"].append(f"{field}: no valid evidence ref")
            continue
        if not SLUG_RE.match(field):
            result["skipped"].append(f"unsafe field key: {field!r}")
            continue
        if field in existing_fields:
            result["skipped"].append(f"{field}: already in the profile")
            continue
        if field in seen_fields:
            result["skipped"].append(f"{field}: duplicate this run")
            continue
        seen_fields.add(field)
        accepted += 1
        candidate: dict[str, Any] = {
            "field": field, "text": text, "kind": kind, "count": count,
            "evidence": refs, "scope": "personal", "domain": "general",
        }
        if kind == "steer":
            # Tier C: steering rules enter only via the proposals
            # lifecycle (approval) — never written to the profile here.
            slug = f"profile-steer-{field}"
            if dry_run:
                candidate["proposal"] = {"slug": slug, "path": None,
                                         "dry_run": True}
                result["steer_proposals"]["new"].append(candidate)
                continue
            if slug in open_slugs:
                result["steer_proposals"]["skipped"].append(
                    f"{slug}: already open")
                continue
            p = {
                "slug": slug,
                "title": f"Add steering rule {field} to {user}'s profile",
                "target_user": user,
                "what": (
                    f"Add steering rule **{field}** (kind=steer) to the "
                    f"{user} profile after approval, via:\n\n"
                    f"```\ncli/memory-profile.sh add {field} \"{text}\" "
                    f"--kind steer --domain <domain>\n```\n\n"
                    f"Set --domain/--trigger so the rule fires ONLY inside "
                    f"its scope (scope discipline, P1-1)."
                ),
                "why": "; ".join(refs[:3]),
                "risk": (
                    "Profile-data change (outside git). Rollback: "
                    f"`cli/memory-profile.sh revert {user} {field}`. A steer "
                    "rule only ADDS a challenge step (heads-up + better "
                    "path, then defer) — never silent compliance, never a "
                    "refusal."
                ),
                "files": [f"{_profile_data_dir()}/{user}.json "
                          "(profile data — outside git)"],
                "evidence": refs,
                "eval": (
                    "n/a — profile data; steering-behavior deltas are "
                    "measured with the golden suite when the rule text "
                    "changes (docs/harness/EVAL_PROTOCOL.md)"
                ),
                # P3-1: falsifiable prediction (checked next cycle).
                "prediction": (
                    f"After approval, when a request matching '{field}' "
                    "contradicts a stated goal, the assistant surfaces a "
                    "heads-up with a better path before deferring — "
                    "measured by golden-suite cases targeting the rule + "
                    "session review in the next cycle"
                ),
            }
            try:
                PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)
                path = PROPOSALS_DIR / f"{date_str}-{slug}.md"
                path.write_text(_proposal_markdown(date_str, p, refs),
                                encoding="utf-8")
                p["path"] = str(path)
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.warning(
                    "harness_reflection: steer proposal file write failed: %s",
                    exc)
            try:
                import proposals  # lazy: runner module
                proposals.insert(
                    slug, p["title"], refs, p["files"], status="open",
                    created_at=_now().isoformat(),
                )
            except Exception as exc:  # noqa: BLE001 - best-effort
                logger.warning(
                    "harness_reflection: steer proposal insert failed: %s", exc)
            # P1-4: Tier-C propose-only artifact — uniform tier log.
            _tier_log_docs(user, "steer_proposal_filed", refs,
                           f"cli/proposals.sh dismiss {slug}")
            candidate["proposal"] = {"slug": slug, "path": p.get("path")}
            result["steer_proposals"]["new"].append(candidate)
            if job is not None and hasattr(job, "add_log"):
                job.add_log(
                    f"Steer-rule candidate (open proposal): {slug} — "
                    f"{text[:100]}")
        else:
            result["candidates"].append(candidate)
            if job is not None and hasattr(job, "add_log"):
                job.add_log(
                    f"Profile bullet candidate ({kind}): {field} (x{count}) — "
                    f"{text[:100]}")
    return result


# ---------------------------------------------------------------------------
# P1-2 routing split: skill-scoped lesson candidates (propose-only writes)
# ---------------------------------------------------------------------------


def _lessons_store():
    """Resolve the lesson-store module (runner memory.lessons), or None.

    Degrades like every other harness_reflection input: when the runner
    package is not importable (standalone runs) the split routes
    nowhere and the digest notes it — the personal-memory `lessons`
    path stays intact regardless (no capability change on degrade).
    """
    try:
        from memory import lessons as _lessons  # lazy: runner module
        return _lessons
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        logger.warning("harness_reflection: lesson store unavailable: %s", exc)
        return None


def _apply_skill_lessons(
    user: str, analysis: dict, inputs: dict[str, Any], job: Any,
) -> dict:
    """P1-2 split (execution half): skill lesson CANDIDATES -> lesson store.

    The reflection split (harness_todo P1-2): personal-preference
    signals keep routing to corrections/profile_bullets (P1-1) and the
    personal-memory lessons path; EXECUTION signals land here as
    ``status=candidate`` rows in the skill-keyed lesson store — Tier A
    automatic writes (logged in the uniform tier log with evidence).
    The loop NEVER validates a lesson, NEVER writes SKILL.md, and the
    validated-shared-lesson -> SKILL.md edit stays a proposals/ path
    (P0-2: candidate, eval-checked, human-applied).

    Deterministic guardrails: a skill name must appear in the window's
    JOBS signals (no invented skills), real evidence refs only, cap
    MAX_SKILL_LESSONS/run. Writes are best-effort; a failure never
    fails the run.
    """
    result: dict[str, Any] = {"candidates": [], "skipped": [], "error": None}
    store = _lessons_store()
    if store is None:
        result["error"] = "lesson store unavailable (memory.lessons import failed)"
        return result
    # Skills seen in the window (jobs input + job_signals retry rows).
    known_skills: set[str] = set()
    for j in inputs["jobs"]:
        if j.get("skill"):
            known_skills.add(str(j["skill"]))
    for r in inputs["signals"].get("retried", []):
        if r.get("skill"):
            known_skills.add(str(r["skill"]))
    accepted = 0
    for item in analysis.get("skill_lessons", []):
        if accepted >= MAX_SKILL_LESSONS:
            result["skipped"].append(f"cap {MAX_SKILL_LESSONS}/run reached")
            break
        if not isinstance(item, dict):
            continue
        skill = str(item.get("skill") or "").strip()
        observation = str(item.get("observation") or "").strip()
        recommendation = str(item.get("recommendation") or "").strip()
        category = str(item.get("category") or "general").strip().lower()
        refs = _valid_evidence_refs(item.get("evidence"), inputs)
        label = f"{skill or '?'}/{_slugify(recommendation)[:32] or 'lesson'}"
        if skill not in known_skills:
            result["skipped"].append(f"{label}: skill not in the window's jobs")
            continue
        if len(recommendation) < 10 or not refs:
            result["skipped"].append(f"{label}: needs >=10-char recommendation "
                                     f"and >=1 valid evidence ref")
            continue
        try:
            res = store.add_lesson_candidate(
                skill=skill,
                recommendation=recommendation,
                observation=observation,
                category=category,
                evidence=refs,
                actor="harness_reflection",
                tier_log_user=user,
            )
        except Exception as exc:  # noqa: BLE001 - best-effort write
            logger.warning("harness_reflection: lesson candidate write failed: %s", exc)
            result["skipped"].append(f"{label}: store write failed")
            continue
        if res.get("ok"):
            accepted += 1
            result["candidates"].append(
                {"skill": skill, "id": res.get("id"), "category": category,
                 "recommendation": recommendation[:200], "evidence": refs})
            if job is not None and hasattr(job, "add_log"):
                job.add_log(
                    f"Skill lesson candidate ({skill}): {recommendation[:100]}")
        else:
            result["skipped"].append(f"{label}: {res.get('reason')}")
    return result


def _proposal_markdown(date_str: str, p: dict, evidence: list[str]) -> str:
    """Render one proposal (What / Why / Risk + rollback / Files touched)."""
    files = [str(f) for f in (p.get("files") or [])]
    lines = [
        f"# {p.get('title', p.get('slug', 'proposal')).strip()}",
        "",
        f"- slug: {p.get('slug', '')}",
        f"- date: {date_str}",
        f"- status: open",
        f"- target user: {p.get('target_user', 'chuck')}",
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
        "## Prediction (falsifiable — checked next cycle)",
        str(p.get("prediction") or "").strip()
        or "_(no prediction recorded — pre-P3-1 proposal)_",
        "",
        "## Risk + rollback",
        str(p.get("risk", "")).strip(),
        "",
        "## Eval",
        str(p.get("eval", "")).strip()
        or "_(no golden-suite case matched this proposal yet — run the suite "
           "before accept/dismiss per docs/harness/EVAL_PROTOCOL.md: "
           "`python3 evals/golden.py run --tag <before> --live`, apply, "
           "`--tag <after> --live`, `compare`)..._",
        "",
        "## Files touched",
    ]
    lines += [f"- {f}" for f in files]
    lines += [
        "",
        "---",
        "_Proposed by the weekly harness_reflection run (Tier 1, propose-only). "
        "Review with `cli/proposals.sh`; applying is a human decision (Tier 2)._",
        "",
    ]
    return "\n".join(lines)


def _apply_proposals(
    analysis: dict, inputs: dict[str, Any], date_str: str, job: Any, target_user: str = "chuck"
) -> dict:
    """Tier 1: write proposal files + DB rows (propose only, never apply)."""
    result: dict[str, Any] = {"new": [], "skipped": []}
    open_proposals = inputs["open_proposals"]
    accepted: list[dict] = []
    for p in analysis.get("proposals", []):
        if not isinstance(p, dict):
            continue
        if len(accepted) >= MAX_PROPOSALS:
            result["skipped"].append(f"cap {MAX_PROPOSALS}/run reached")
            break
        slug = _slugify(p.get("slug") or p.get("title") or "")
        if not slug or not SLUG_RE.match(slug):
            result["skipped"].append(f"unsafe slug: {slug!r}")
            continue
        p = dict(p)
        p["slug"] = slug
        p["title"] = str(p.get("title") or slug).strip()[:512]
        p["target_user"] = target_user
        allowed, reason = _proposal_allowed(p, inputs)
        if not allowed:
            result["skipped"].append(f"{slug}: {reason}")
            continue
        # P3-1: every proposal carries a falsifiable prediction (checked
        # by the NEXT cycle). Proposals without one are skipped here —
        # the guardrail, not the prompt, is the enforcement point.
        prediction = str(p.get("prediction") or "").strip()
        if not prediction:
            result["skipped"].append(
                f"{slug}: no falsifiable prediction (P3-1)")
            continue
        p["prediction"] = prediction[:400]
        dup, reason = _dedupe_proposal(p, open_proposals, date_str)
        if dup:
            result["skipped"].append(f"{slug}: {reason}")
            continue
        accepted.append(p)

    for p in accepted:
        evidence = _valid_evidence_refs(p.get("evidence"), inputs)
        files = [str(f) for f in (p.get("files") or [])]
        # (a) file in the repo (best-effort; the file is the source of truth)
        try:
            PROPOSALS_DIR.mkdir(parents=True, exist_ok=True)
            path = PROPOSALS_DIR / f"{date_str}-{p['slug']}.md"
            path.write_text(_proposal_markdown(date_str, p, evidence), encoding="utf-8")
            p["path"] = str(path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("harness_reflection: proposal file write failed: %s", exc)
        # (b) row in the proposals table (best-effort; idempotent on slug)
        try:
            import proposals  # lazy: runner module

            proposals.insert(
                p["slug"],
                p["title"],
                evidence,
                files,
                status="open",
                created_at=_now().isoformat(),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("harness_reflection: proposal insert failed: %s", exc)
        # P1-4: Tier-C propose-only artifact — logged in the uniform tier
        # log (audit only; the proposal lifecycle remains the gate).
        _tier_log_docs(target_user, "proposal_filed", evidence,
                       f"cli/proposals.sh dismiss {p['slug']}")
        result["new"].append(
            {
                "slug": p["slug"],
                "title": p["title"],
                "evidence": evidence,
                "files": files,
                "path": p.get("path"),
                "prediction": p.get("prediction", ""),
            }
        )
        if job is not None and hasattr(job, "add_log"):
            job.add_log(f"Proposal (open): {p['slug']} — {p['title'][:100]}")
    return result


# ---------------------------------------------------------------------------
# Digest + pointer
# ---------------------------------------------------------------------------


def _stale_proposals(open_proposals: list[dict]) -> list[dict]:
    """Proposals open > STALE_DAYS (flagged in the digest; never deleted)."""
    stale: list[dict] = []
    for p in open_proposals:
        ts = _parse_ts(p.get("created_at"))
        if ts is not None and (_now() - ts).days > STALE_DAYS:
            stale.append(p)
    return stale


def _build_digest(
    user: str,
    days: int,
    inputs: dict[str, Any],
    maintenance: dict,
    proposals_result: dict,
    profile_bullets: Optional[dict] = None,
    skill_lessons: Optional[dict] = None,
    prediction_checks: Optional[list] = None,
) -> str:
    """The <=1-page review digest (markdown)."""
    stale = _stale_proposals(inputs["open_proposals"])
    open_count = len(inputs["open_proposals"])
    lines = [
        f"# Harness reflection — {inputs['date_str']} (user {user}, window {days}d)",
        "",
        "## Memory maintenance",
        f"- {len(maintenance['supersedes']) + len(maintenance['corrections']) + len(maintenance['lessons'])} memories maintained "
        f"({len(maintenance['supersedes'])} supersede, {len(maintenance['corrections'])} corrections, {len(maintenance['lessons'])} lessons)",
    ]
    for t in maintenance["supersedes"]:
        lines.append(f"- supersede: {t[:160]}")
    for t in maintenance["corrections"]:
        lines.append(f"- correction (high): {t[:160]}")
    for t in maintenance["lessons"]:
        lines.append(f"- lesson: {t[:160]}")
    if not (maintenance["supersedes"] or maintenance["corrections"] or maintenance["lessons"]):
        lines.append("- nothing to maintain this week")
    lines += [
        "",
        "## Proposals",
        f"- {len(proposals_result['new'])} new this run, {open_count} open before this run",
    ]
    for p in proposals_result["new"]:
        lines.append(f"- NEW open: {p['slug']} — {p['title'][:120]}")
    for p in inputs["open_proposals"]:
        lines.append(f"- open: {p.get('slug')} — {str(p.get('title'))[:120]}")
    if profile_bullets and (profile_bullets.get("candidates")
                            or profile_bullets.get("steer_proposals", {})
                            .get("new")):
        cands = profile_bullets.get("candidates") or []
        steers = profile_bullets.get("steer_proposals", {}).get("new") or []
        lines += [
            "",
            "## Profile bullet candidates (P1-1 — propose-only; Chuck adds)",
            f"- {len(cands)} candidate(s), {len(steers)} steer-rule candidate(s)",
        ]
        for c in cands:
            lines.append(
                f"- {c['kind']}: **{c['field']}** (x{c['count']}; "
                f"{', '.join(c['evidence'][:2])}): {c['text'][:120]}"
            )
            lines.append(
                f"  - add: `cli/memory-profile.sh add {c['field']} \"{c['text']}\" "
                f"--kind {c['kind']} --domain <domain>`"
            )
        for s in steers:
            slug = (s.get("proposal") or {}).get("slug", "?")
            lines.append(
                f"- steer (Tier C — proposal filed): **{s['field']}** "
                f"(x{s['count']}): {s['text'][:100]} → `{slug}`"
            )
        lines.append(
            "- Steering rules and core-profile sections are Tier C "
            "(approval required); preference/pitfall candidates land via "
            "the add command above — the reflection run never writes the "
            "profile itself."
        )
    if skill_lessons is not None:
        cands = skill_lessons.get("candidates") or []
        skipped = skill_lessons.get("skipped") or []
        lines += [
            "",
            "## Skill lesson candidates (P1-2 — propose-only; Tier A drafts)",
            f"- {len(cands)} candidate(s) written to the skill-scoped lesson "
            "store (status=candidate — the loop never validates or applies)",
        ]
        for c in cands:
            lines.append(
                f"- {c['skill']}: {c['recommendation'][:140]} "
                f"({', '.join(c['evidence'][:2])})"
            )
        if skill_lessons.get("error"):
            lines.append(f"- store error: {skill_lessons['error']}")
        for s in skipped[:3]:
            lines.append(f"- skipped: {s}")
        lines.append(
            "- Validate a candidate (shared = Tier C approval): "
            "`cli/memory-lessons.sh validate <id>`. A validated SHARED "
            "lesson becomes a SKILL.md edit only via proposals/ (P0-2)."
        )
    if stale:
        lines += ["", f"## Stale (open >{STALE_DAYS}d — review, never auto-deleted)"]
        for p in stale:
            lines.append(f"- {p.get('slug')} (opened {str(p.get('created_at'))[:10]})")
    lines += [
        "",
        "## Signals (window)",
        f"- memories new/updated: {len(inputs['memories'])}",
        f"- sessions ingested: {len(inputs['sessions'])}",
        f"- jobs: {len(inputs['jobs'])} total, "
        f"{len(inputs['signals']['failed'])} failed, "
        f"{len(inputs['signals']['retried'])} re-run pattern(s), "
        f"{len(inputs['signals']['cancelled'])} cancelled, "
        f"{len(inputs['signals']['awaiting_approval'])} awaiting approval",
        f"- git commits: {len(inputs['git'])}",
    ]
    if inputs.get("kanban") is None:
        lines.append("- kanban: SKIPPED (ai_kanban DB unreachable this run — no board signal captured)")
    else:
        k = inputs["kanban"]
        lines.append(
            f"- kanban: {len(k['tasks'])} task(s) in window, {len(k['events'])} event(s) "
            f"(state/qa/deploy/merge + friction logs, heartbeat excluded), "
            f"spend ${k['spend_usd']:.4f}"
        )
    ts = inputs.get("trace_summary")
    if ts:
        tel = ts.get("telemetry") or {}
        dur = ts.get("duration_s") or {}
        lines.append(
            f"- traces (P2-1): {ts.get('jobs_total', 0)} job terminal(s) in window "
            f"({ts.get('jobs_by_status') or {}}), tool failures {tel.get('tool_failures', 0)}/{tel.get('tool_calls', 0)}"
        )
        if dur.get("count"):
            lines.append(
                f"- trace durations: p50={dur.get('p50')}s p95={dur.get('p95')}s "
                f"max={dur.get('max')}s over {dur.get('count')} job(s)"
            )
    else:
        lines.append("- traces (P2-1): none in window (store empty or unavailable)")

    # P3-1: failure mining (terminal cause + causal status + one component).
    mining = inputs["signals"].get("failure_mining") or []
    lines += ["", "## Failure mining (P3-1)"]
    if mining:
        for r in mining[:8]:
            lines.append(
                f"- job:{r.get('job_id')} skill={r.get('skill') or '?'} "
                f"cause={r.get('terminal_cause')} ({r.get('causal_status')}) "
                f"component={r.get('component')}: {str(r.get('error') or '')[:100]}"
            )
        if len(mining) > 8:
            lines.append(f"- … {len(mining) - 8} more failure record(s)")
    else:
        lines.append("- no failed jobs in the window")

    # P3-1: passing behaviors to preserve (golden-suite case ids).
    preserve = inputs.get("preserve_behaviors") or []
    lines += ["", "## Behaviors to preserve (P3-1)"]
    if preserve:
        lines.append(
            f"- {len(preserve)} golden-suite case(s) passed in the most recent "
            "run — proposals must not regress them (cite in the proposal's eval key):"
        )
        lines.append("- " + ", ".join(p["id"] for p in preserve if p.get("id")))
    else:
        lines.append(
            "- no golden run recorded on this host yet — run "
            "`python3 evals/golden.py run --tag <label> --live` to populate "
            "the preserve list"
        )

    # P3-1: prediction ledger (open proposals + this cycle's verdicts).
    checks_by_slug = {
        str(c.get("slug")): c
        for c in (prediction_checks or [])
        if isinstance(c, dict)
    }
    lines += ["", "## Prediction ledger (P3-1 — checked next cycle)"]
    ledger_rows = 0
    for p in inputs["open_proposals"]:
        pred = str(p.get("prediction") or "").strip()
        slug = str(p.get("slug") or "?")
        if not pred:
            lines.append(f"- {slug}: no prediction recorded (pre-P3-1 proposal)")
        else:
            c = checks_by_slug.get(slug)
            if c:
                verdict = f"{c.get('verdict')}: {str(c.get('note') or '')[:120]}"
            else:
                verdict = "unverified (this cycle's signals cannot decide)"
            lines.append(f"- {slug}: {pred[:140]} → {verdict}")
        ledger_rows += 1
    new_preds = [
        p for p in proposals_result["new"] if str(p.get("prediction") or "").strip()
    ]
    if new_preds:
        lines.append(
            f"- {len(new_preds)} new proposal(s) this run carry predictions — "
            "the NEXT cycle checks them"
        )
    if ledger_rows == 0 and not new_preds:
        lines.append("- no open proposals with predictions")

    lines += [
        "",
        "_Propose-only run: no harness changes were applied. Review with "
        "`cli/proposals.sh list`._",
    ]
    return "\n".join(lines)


def _write_digest_artifact(
    digest: str, date_str: str, counts: dict, job: Any
) -> Optional[str]:
    """Save the digest (private artifact dir) + the morning_brief pointer."""
    try:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = _now().strftime("%Y%m%d_%H%M")
        path = ARTIFACT_DIR / f"harness_reflection_{stamp}.md"
        path.write_text(digest, encoding="utf-8")
        # Pointer for the next morning_brief (minimal documented context
        # hook — see morning_brief._reflection_pointer_block). One short
        # line; the brief only surfaces it while fresh (7d TTL).
        pointer = (
            f"Harness reflection {date_str}: "
            f"{counts.get('maintained', 0)} memories maintained, "
            f"{counts.get('lessons', 0)} lessons, "
            f"{counts.get('proposals_new', 0)} new proposal(s), "
            f"{counts.get('proposals_open', 0)} open. Full digest: {path}. "
            f"Review with cli/proposals.sh list."
        )
        (ARTIFACT_DIR / "latest_pointer.txt").write_text(pointer[:500], encoding="utf-8")
        return str(path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("harness_reflection: digest artifact write failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Skill entry point
# ---------------------------------------------------------------------------


def run(params: dict, job: Any, client: Any) -> dict:
    """Weekly closed-loop reflection for the target user (default chuck).

    Identity (D10): the job runs under the service identity (scheduled) —
    the analysis is service-scoped; every memory write goes to the target
    user via the in-process interface (like recent_activity).
    """
    # --- resolve the target user (never service/unknown) ---
    target = str(params.get("user") or DEFAULT_USER).strip().lower()
    if not target or target in ("service", "unknown"):
        return {
            "error": f"Invalid target user {target!r} — must be a personal user "
            "(e.g. chuck). Scheduled runs pass user=chuck explicitly."
        }
    known = _known_users()
    if known and target not in known:
        logger.warning(
            "harness_reflection: target user %r not in MEMORY_USER_KEYS %s — "
            "proceeding (writes will no-op if the interface rejects it).",
            target,
            known,
        )
    days = max(1, min(int(params.get("days", 7) or 7), 30))
    date_str = _now().strftime("%Y-%m-%d")

    if job is not None and hasattr(job, "add_log"):
        job.add_log(
            f"harness_reflection: target user={target} window={days}d "
            f"(job identity: {getattr(job, 'user_id', '?')})"
        )

    # --- inputs (all best-effort) ---
    inputs: dict[str, Any] = {
        "date_str": date_str,
        "memories": _collect_memories(target, days),
        "sessions": _collect_sessions(target, days),
        "jobs": _collect_jobs(target, days),
        "git": _collect_git(days),
        "kanban": _collect_kanban(target, days),  # None when the DB is down
        # P2-1: execution-trace population summary (None when the store
        # is unavailable/empty — the analysis proceeds without it).
        "trace_summary": _collect_trace_summary(
            int(params.get("trace_days") or MAX_TRACE_SUMMARY_DAYS)),
        "open_proposals": _collect_open_proposals(),
        # P3-1: passing behaviors to preserve (golden-suite case ids from
        # the most recent golden run; [] when none is recorded yet).
        "preserve_behaviors": _collect_preserve_behaviors(),
    }
    inputs["signals"] = _job_signals(inputs["jobs"])
    # P3-1: attach each open proposal's recorded falsifiable prediction
    # (parsed from its proposal file) so this cycle can CHECK it — the
    # next-cycle half of the prediction ledger.
    _augment_predictions(inputs["open_proposals"])
    kanban_label = (
        "down"
        if inputs["kanban"] is None
        else f"{len(inputs['kanban']['tasks'])}t/{len(inputs['kanban']['events'])}e"
    )
    trace_label = (
        "none"
        if not inputs.get("trace_summary")
        else f"{inputs['trace_summary'].get('jobs_total', 0)}j"
    )
    if job is not None and hasattr(job, "add_log"):
        job.add_log(
            "Inputs: memories=%d sessions=%d jobs=%d git=%d kanban=%s traces=%s open_proposals=%d "
            "(failed=%d retried=%d)"
            % (
                len(inputs["memories"]),
                len(inputs["sessions"]),
                len(inputs["jobs"]),
                len(inputs["git"]),
                kanban_label,
                trace_label,
                len(inputs["open_proposals"]),
                len(inputs["signals"]["failed"]),
                len(inputs["signals"]["retried"]),
            )
        )

    # --- Tier 0 + Tier 1 analysis (one LLM call; deterministic fallbacks) ---
    # No signals in the window -> no LLM call (like recent_activity: skip
    # users with no inputs). The digest is still written (all zeros).
    n_signals = (
        len(inputs["memories"])
        + len(inputs["sessions"])
        + len(inputs["jobs"])
        + len(inputs["git"])
        # Kanban activity is a real signal (the board is the org's work
        # tracker) — a week with only board activity still gets analyzed.
        + (1 if inputs["kanban"] and (inputs["kanban"]["tasks"] or inputs["kanban"]["events"]) else 0)
        # P2-1: a non-empty trace summary (job outcomes or telemetry
        # events) is likewise a real signal — population stats alone
        # justify one analysis call.
        + (1 if inputs.get("trace_summary") else 0)
    )
    if n_signals == 0:
        logger.info("harness_reflection: no signals in window — skipping LLM analysis")
        analysis = {}
    else:
        analysis = _analyze(client, target, days, inputs)

    maintenance = _apply_maintenance(target, analysis, inputs, job)
    proposals_result = _apply_proposals(analysis, inputs, date_str, job, target)
    # P1-1 promotion pipeline: candidate profile bullets (propose-only).
    profile_bullets_result = _apply_profile_bullets(
        target, analysis, inputs, date_str, job)
    # P1-2 routing split (execution half): skill lesson candidates ->
    # the skill-scoped lesson store (Tier A candidate writes; the
    # personal-preference half stays in _apply_profile_bullets above).
    skill_lessons_result = _apply_skill_lessons(target, analysis, inputs, job)

    # Learning metrics (Phase 4): count this run + the maintenance items
    # stored (source of the "correction rate / week" north star on the
    # harness-learning dashboard). Best-effort; never fails the run.
    try:
        import learning_metrics  # lazy: runner module

        learning_metrics.record_run()
        learning_metrics.record_maintenance(
            "supersede", len(maintenance["supersedes"])
        )
        learning_metrics.record_maintenance(
            "correction", len(maintenance["corrections"])
        )
        learning_metrics.record_maintenance("lesson", len(maintenance["lessons"]))
    except Exception:  # noqa: BLE001 - metrics must never fail a run
        pass

    # --- digest + pointer ---
    digest = _build_digest(target, days, inputs, maintenance,
                           proposals_result, profile_bullets_result,
                           skill_lessons_result,
                           prediction_checks=analysis.get("prediction_checks") or [])
    maintained = (
        len(maintenance["supersedes"])
        + len(maintenance["corrections"])
        + len(maintenance["lessons"])
    )
    artifact_path = _write_digest_artifact(
        digest,
        date_str,
        {
            "maintained": maintained,
            "lessons": len(maintenance["lessons"]),
            "proposals_new": len(proposals_result["new"]),
            "proposals_open": len(inputs["open_proposals"]),
        },
        job,
    )

    summary_line = (
        f"harness_reflection: user={target} window={days}d — "
        f"{maintained} memories maintained ({len(maintenance['lessons'])} lessons), "
        f"{len(profile_bullets_result['candidates']) + len(profile_bullets_result['steer_proposals']['new'])} "
        f"profile-bullet candidate(s), "
        f"{len(skill_lessons_result['candidates'])} skill-lesson candidate(s), "
        f"{len(proposals_result['new'])} new proposal(s), "
        f"{len(inputs['open_proposals'])} open before run"
    )
    logger.info(summary_line)
    return {
        "summary": summary_line,
        "report": digest,
        "artifact_path": artifact_path,
        "target_user": target,
        "window_days": days,
        "memory_maintenance": {
            "supersedes": len(maintenance["supersedes"]),
            "corrections": len(maintenance["corrections"]),
            "lessons": len(maintenance["lessons"]),
        },
        "proposals_new": proposals_result["new"],
        "proposals_skipped": proposals_result["skipped"],
        # P3-1: this cycle's prediction verdicts (held|failed|unknown,
        # filtered to real open proposal slugs).
        "prediction_checks": analysis.get("prediction_checks") or [],
        "profile_bullet_candidates": {
            "candidates": profile_bullets_result["candidates"],
            "steer_proposals": profile_bullets_result["steer_proposals"],
            "skipped": profile_bullets_result["skipped"],
        },
        "skill_lesson_candidates": {
            "candidates": skill_lessons_result["candidates"],
            "skipped": skill_lessons_result["skipped"],
            "error": skill_lessons_result.get("error"),
        },
        "inputs": {
            "memories": len(inputs["memories"]),
            "sessions": len(inputs["sessions"]),
            "jobs": len(inputs["jobs"]),
            "git": len(inputs["git"]),
            "kanban": (
                None
                if inputs["kanban"] is None
                else {
                    "tasks": len(inputs["kanban"]["tasks"]),
                    "events": len(inputs["kanban"]["events"]),
                    "spend_usd": inputs["kanban"]["spend_usd"],
                }
            ),
            "open_proposals": len(inputs["open_proposals"]),
        },
    }