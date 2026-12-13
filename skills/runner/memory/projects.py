"""Project-memory layer — memory_todo.md §4 Phase M6 / G6.

``type=project`` records + a WEEKLY project summary refreshed by the
dreamer from the same three evidence sources the weekly
``harness_reflection`` already collects:

  - kanban  (ai_kanban MySQL, SELECT only — the user's OWN cards:
             tasks whose ``owner`` matches the user; degrades to None);
  - sessions (the user's ingested transcripts — ``sessions.list_ingests``
             with a disk-scan fallback under SESSIONS_ROOT; per-user by
             construction; degrades to []);
  - git      (``git log`` of the homelab repo in the window — shared
              repo evidence; degrades to []).

Design rules (same family as ``dreaming.py`` / ``synthesis.py``):
  - DETERMINISTIC: the summary is built from counts, ids, states and
    dates — no LLM call, no free-text synthesis. Idempotent per ISO
    week: a second run in the same week is a no-op (sidecar week check
    first, record-layer ``week:<key>`` evidence-ref check second).
  - Per-user scoped: the record + sidecar are written under the TARGET
    user only (family keys + personal standing consent, fail-closed —
    the model/caller can never supply a user_id here; the dreamer
    resolves it exactly like every other sub-pass).
  - Non-fatal everywhere: every collector and every write degrades to
    an empty/None result and is logged; an all-empty evidence week is
    a valid no-op (``status: no_evidence``) that never overwrites the
    previous summary.
  - Writes go through ``interface.write_dreamer_fact`` (kind=project →
    record ``type=project``): the hard rules (family keys only,
    tombstone respect, evidence refs on every write, secret filter) are
    enforced there, not re-invented here.
  - The summary text ALSO lands in a private per-user sidecar JSON
    (0600, outside the repo — same pattern as the profile store) so the
    M5 injection layer (``interface._project_layer``) can render it
    without a vector search; staleness-gated + query-relevance-gated.

Pure stdlib on top of lazy pymysql/subprocess imports — unit-testable
on the host with fakes (no MySQL, no Qdrant, no live services).
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import consent as _consent

logger = logging.getLogger("memory.projects")

# Test seam: the records module reference used by the idempotency check
# (patchable without reloading the records module itself).
_records_ref = None

# ── Sidecar store (private; same pattern as the profile files) ───────
DEFAULT_PROJECTS_DIR = "/home/chuck/data/user-model/projects"
FAMILY_KEYS_DEFAULT = "chuck,dylan"

# Evidence-ref caps per source (the summary is signal, not a firehose).
MAX_KANBAN_REFS = 10
MAX_SESSION_REFS = 10
MAX_GIT_REFS = 15
MAX_GIT_SUBJECTS_IN_TEXT = 3
MAX_SUMMARY_CHARS = 900

# Injection relevance: a query token (len > 3, not a stopword) must
# appear in the summary for the project layer to render.
_STOPWORDS = frozenset({
    "what", "when", "where", "which", "about", "with", "from", "that",
    "this", "have", "been", "were", "does", "doing", "working", "work",
    "there", "their", "then", "than", "them", "into", "your", "yours",
    "could", "would", "should", "tell", "know", "looking", "currently",
})

_WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")
_UID_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


@dataclass
class ProjectConfig:
    """Knobs for the project pass (env-driven defaults)."""

    enabled: bool = True
    window_days: int = 7
    max_age_days: int = 21          # injection freshness gate
    git_repo: str = "/home/chuck/homelab"
    projects_dir: str = DEFAULT_PROJECTS_DIR
    family_keys: Tuple[str, ...] = ("chuck", "dylan")

    @classmethod
    def from_env(cls) -> "ProjectConfig":
        def _b(name: str, default: bool) -> bool:
            raw = os.environ.get(name)
            if raw is None or not raw.strip():
                return default
            return raw.strip().lower() in ("1", "true", "yes", "on")

        def _i(name: str, default: int) -> int:
            try:
                return int(os.environ.get(name, "").strip() or default)
            except ValueError:
                return default

        raw_keys = (os.environ.get("MEMORY_DREAMER_FAMILY_KEYS") or "").strip()
        keys = tuple(
            k.strip().lower() for k in (raw_keys or FAMILY_KEYS_DEFAULT).split(",")
            if k.strip()
        ) or ("chuck", "dylan")
        return cls(
            enabled=_b("MEMORY_PROJECTS_ENABLED", True),
            window_days=max(1, _i("MEMORY_PROJECTS_WINDOW_DAYS", 7)),
            max_age_days=max(1, _i("MEMORY_PROJECTS_MAX_AGE_DAYS", 21)),
            git_repo=(os.environ.get("MEMORY_PROJECTS_GIT_REPO", "").strip()
                      or "/home/chuck/homelab"),
            projects_dir=(os.environ.get("MEMORY_PROJECTS_DIR", "").strip()
                          or DEFAULT_PROJECTS_DIR),
            family_keys=keys,
        )


# ── Evidence collectors (each degrades; never fails the pass) ────────
def _kanban_conn():
    """Short-lived SELECT-only ai_kanban connection (same env vars and
    lazy-pymysql pattern as harness_reflection / records.py)."""
    import pymysql  # lazy: the host imports this module without pymysql

    return pymysql.connect(
        host=os.environ.get("KANBAN_DB_HOST", "192.168.4.54"),
        port=int(os.environ.get("KANBAN_DB_PORT", "3306")),
        user=os.environ.get("KANBAN_DB_USER", "ai-kanban"),
        password=os.environ.get("KANBAN_DB_PASS", ""),
        database=os.environ.get("KANBAN_DB_NAME", "ai_kanban"),
        charset="utf8mb4",
        connect_timeout=3,
        read_timeout=5,
    )


def collect_kanban(user_id: str, days: int) -> Optional[List[dict]]:
    """The user's OWN kanban cards touched in the window (per-user scope:
    ``owner`` must match the user). Returns None when the board is
    unreachable (the pass then simply has no kanban evidence)."""
    cutoff_ms = int((datetime.now(timezone.utc)
                     - timedelta(days=days)).timestamp() * 1000)
    try:
        conn = _kanban_conn()
    except Exception as exc:  # noqa: BLE001 - degrade, never fail
        logger.warning("projects: kanban DB unavailable (%s) — input "
                       "skipped — fix: check the kanban DB is up (docker "
                       "logs skill-runner)", exc)
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, state_changed_at, owner, resolution
                FROM tasks
                WHERE (created_at >= %s OR state_changed_at >= %s)
                  AND LOWER(owner) = %s
                ORDER BY state_changed_at DESC
                LIMIT 20
                """,
                (cutoff_ms, cutoff_ms, str(user_id).strip().lower()),
            )
            rows = cur.fetchall() or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("projects: kanban query failed (%s) — input skipped "
                       "— fix: check the kanban DB query/table", exc)
        return None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    out: List[dict] = []
    for row in rows:
        tid, state, changed_ms, owner, resolution = row
        out.append({
            "id": str(tid),
            "state": str(state or ""),
            "state_changed_at": _ms_to_iso(changed_ms),
            "owner": str(owner or ""),
            "resolution": str(resolution or "")[:120],
        })
    return out


def fetch_kanban_card(card_id: str) -> Optional[Dict[str, Any]]:
    """Fetch ONE kanban card by id (M6 / G9 explain evidence resolution).

    Board data is shared (not per-user private) — the dreamer already
    reads it SELECT-only; this is the same read by primary key. Returns
    None when the card is missing or the board is unreachable (the
    explain resolver degrades to "unresolved" — never fatal).
    """
    if not card_id:
        return None
    try:
        conn = _kanban_conn()
    except Exception as exc:  # noqa: BLE001 - degrade, never fail
        logger.warning("projects: kanban DB unavailable for card %s: %s — "
                       "fix: check the kanban DB is up", card_id, exc)
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, state_changed_at, owner, resolution
                FROM tasks WHERE id = %s LIMIT 1
                """,
                (str(card_id),),
            )
            row = cur.fetchone()
    except Exception as exc:  # noqa: BLE001
        logger.warning("projects: kanban card lookup failed for %s: %s — "
                       "fix: check the card exists in the kanban DB",
                       card_id, exc)
        return None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    if not row:
        return None
    tid, state, changed_ms, owner, resolution = row
    return {
        "id": str(tid),
        "state": str(state or ""),
        "state_changed_at": _ms_to_iso(changed_ms),
        "owner": str(owner or ""),
        "resolution": str(resolution or "")[:120],
    }


def _ms_to_iso(ms: Any) -> str:
    try:
        v = int(ms)
    except (TypeError, ValueError):
        return ""
    try:
        return datetime.fromtimestamp(v / 1000.0, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def collect_sessions(user_id: str, days: int,
                     sessions_root: Optional[Path] = None) -> List[dict]:
    """The user's ingested sessions in the window (metadata only —
    transcripts are NEVER read here). Index first, disk-scan fallback
    (same pattern as harness_reflection). Per-user by construction."""
    root = Path(sessions_root) if sessions_root else Path(
        os.environ.get("SESSIONS_DATA_ROOT", "/data/sessions"))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    out: List[dict] = []
    try:
        import sessions  # lazy: runner module (container: /app on sys.path)

        rows = sessions.list_ingests(
            user_id, since=cutoff.isoformat(), limit=20) or []
        for row in rows:
            sid = str(row.get("session_id") or "")
            if sid:
                out.append({"session_id": sid,
                            "day": str(row.get("ingested_at") or "")[:10]})
    except Exception as exc:  # noqa: BLE001 - degrade to disk scan
        logger.info("projects: session index unavailable (%s) — disk scan", exc)
        out = []
    if not out:
        try:
            user_dir = root / str(user_id)
            if user_dir.is_dir():
                for day_dir in sorted(user_dir.iterdir()):
                    if not day_dir.is_dir() or not re.match(
                            r"^\d{4}-\d{2}-\d{2}$", day_dir.name):
                        continue
                    try:
                        day_ts = datetime.strptime(
                            day_dir.name, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    except ValueError:
                        continue
                    if day_ts < cutoff:
                        continue
                    for f in sorted(day_dir.glob("*.jsonl")):
                        if f.stem.startswith(".") or ".part" in f.stem:
                            continue
                        out.append({"session_id": f.stem, "day": day_dir.name})
        except Exception as exc:  # noqa: BLE001
            logger.warning("projects: session disk scan failed: %s — fix: "
                           "check the session dir is readable", exc)
    return out[:20]


def collect_git(days: int, repo: Optional[str] = None) -> List[dict]:
    """Git commits in the repo window (shared repo evidence — subjects
    truncated). Degrades to [] when the repo is unreachable."""
    repo_path = repo or os.environ.get("MEMORY_PROJECTS_GIT_REPO", "").strip() \
        or "/home/chuck/homelab"
    if not Path(repo_path).is_dir():
        logger.info("projects: git repo %s not reachable — input skipped", repo_path)
        return []
    try:
        env = dict(os.environ)
        env["GIT_OPTIONAL_LOCKS"] = "0"  # never write to the (ro) repo
        res = subprocess.run(
            ["git", "-C", repo_path, "log", f"--since={days} days ago",
             "-n", "40", "--date=short",
             "--pretty=format:%H%x1f%ad%x1f%s"],
            capture_output=True, text=True, timeout=20, env=env,
        )
        if res.returncode != 0:
            logger.warning("projects: git log failed: %s", res.stderr[:200])
            return []
        out: List[dict] = []
        for line in res.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) < 3:
                continue
            out.append({"sha": parts[0][:12], "date": parts[1],
                        "subject": parts[2][:160]})
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("projects: git log error: %s", exc)
        return []


def collect_evidence(user_id: str, days: int,
                     cfg: Optional[ProjectConfig] = None) -> Dict[str, Any]:
    """All three inputs for one user/window (each independently degrading)."""
    cfg = cfg or ProjectConfig.from_env()
    return {
        "kanban": collect_kanban(user_id, days),
        "sessions": collect_sessions(user_id, days),
        "git": collect_git(days, cfg.git_repo),
    }


# ── Deterministic weekly summary ─────────────────────────────────────
def week_key(now: Optional[datetime] = None) -> str:
    """ISO year-week key (the idempotency unit): '2026-W50'."""
    now = now or datetime.now(timezone.utc)
    y, w, _ = now.isocalendar()
    return f"{y}-W{w:02d}"


def _token_set(text: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower())
            if len(t) > 3 and t not in _STOPWORDS}


def build_summary(user_id: str, evidence: Dict[str, Any],
                  now: Optional[datetime] = None) -> Tuple[str, List[str], Dict[str, int]]:
    """Build the deterministic weekly summary text + evidence refs.

    Returns ``(text, evidence_refs, counts)``. Pure — no store access.
    """
    now = now or datetime.now(timezone.utc)
    wk = week_key(now)
    kanban = evidence.get("kanban")
    sessions = evidence.get("sessions") or []
    git = evidence.get("git") or []

    parts = [f"Weekly project summary (week {wk}, "
             f"generated {now.date().isoformat()}) for {user_id}:"]
    refs: List[str] = [f"week:{wk}"]
    counts: Dict[str, int] = {"kanban": 0, "sessions": 0, "git": 0}

    if kanban:
        by_state: Dict[str, List[str]] = {}
        for t in kanban:
            by_state.setdefault(t.get("state") or "?", []).append(t.get("id", "?"))
            counts["kanban"] += 1
        seg = ", ".join(
            f"{len(ids)} {state} (kanban ids {', '.join(ids[:5])})"
            for state, ids in sorted(by_state.items()))
        parts.append(f"Kanban: {len(kanban)} card(s) touched — {seg}.")
        refs += [f"kanban:{t['id']}" for t in kanban[:MAX_KANBAN_REFS] if t.get("id")]

    if sessions:
        counts["sessions"] = len(sessions)
        days_seen = sorted({s.get("day", "") for s in sessions if s.get("day")})
        parts.append(
            f"Sessions: {len(sessions)} ingested session(s)"
            + (f" on {', '.join(days_seen[:5])}" if days_seen else "") + ".")
        refs += [f"session:{s['session_id']}" for s in sessions[:MAX_SESSION_REFS]
                 if s.get("session_id")]

    if git:
        counts["git"] = len(git)
        subjects = "; ".join(f'"{c["subject"][:80]}"' for c in git[:MAX_GIT_SUBJECTS_IN_TEXT])
        parts.append(f"Git: {len(git)} commit(s) in the homelab repo — {subjects}.")
        refs += [f"git:{c['sha']}" for c in git[:MAX_GIT_REFS] if c.get("sha")]

    if kanban is None:
        parts.append("Kanban: input unavailable this run (board unreachable — skipped).")
    text = " ".join(parts)[:MAX_SUMMARY_CHARS]
    return text, refs, counts


# ── Sidecar store (private per-user JSON; injection source) ──────────
def projects_dir(cfg: Optional[ProjectConfig] = None) -> Path:
    cfg = cfg or ProjectConfig.from_env()
    return Path(cfg.projects_dir)


def sidecar_path(user_id: str, cfg: Optional[ProjectConfig] = None) -> Path:
    uid = _UID_RE.sub("_", str(user_id).strip().lower())
    return projects_dir(cfg) / f"{uid}.json"


def load_sidecar(user_id: str,
                 cfg: Optional[ProjectConfig] = None) -> Dict[str, Any]:
    """Load the per-user project sidecar; missing/corrupt -> {} (non-fatal)."""
    p = sidecar_path(user_id, cfg)
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001 - corrupt sidecar is non-fatal
        logger.warning("projects: sidecar load failed for %s: %s — fix: "
                       "check the sidecar file is readable JSON", user_id, exc)
        return {}


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".projects-")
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


def save_sidecar(user_id: str, doc: Dict[str, Any],
                 cfg: Optional[ProjectConfig] = None) -> bool:
    """Persist the sidecar (0600). Non-fatal; returns True on success."""
    try:
        _atomic_write(sidecar_path(user_id, cfg),
                      json.dumps(doc, indent=2, sort_keys=True))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("projects: sidecar write failed for %s: %s — fix: "
                       "check the sidecar dir is writable", user_id, exc)
        return False


def latest_summary(user_id: str, query: Optional[str] = None,
                   token_budget: Optional[int] = None,
                   cfg: Optional[ProjectConfig] = None) -> str:
    """Fresh, query-relevant project summary text for the injection layer.

    Returns "" when: no sidecar, stale (older than ``max_age_days``), or
    (when a query is given) no relevance — no significant query token
    appears in the summary. Deterministic; never raises.
    """
    cfg = cfg or ProjectConfig.from_env()
    doc = load_sidecar(user_id, cfg)
    if not doc:
        return ""
    text = str(doc.get("summary") or "").strip()
    if not text:
        return ""
    gen = _parse_iso(str(doc.get("generated_at") or ""))
    if gen is None:
        return ""
    age = (datetime.now(timezone.utc) - gen).days
    if age > cfg.max_age_days:
        return ""
    if query:
        q_tokens = _token_set(str(query))
        if q_tokens and not (q_tokens & _token_set(text)):
            return ""
    if token_budget is not None:
        try:
            budget = int(token_budget)
        except (TypeError, ValueError):
            budget = None
        if budget and budget > 0:
            from . import context as _context  # lazy: reuse the cap helper
            text = _context._cap_lines(text, budget)
    return text


def _parse_iso(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


# ── The weekly project pass (the dreamer sub-pass entry point) ───────
def _week_in_records(user_id: str, wk: str) -> bool:
    """True when an active type=project record already carries this
    week's evidence ref (record-layer idempotency — the sidecar may be
    gone but the record survives). Best-effort: [] on degradation."""
    global _records_ref
    try:
        if _records_ref is None:
            from . import records as _records  # lazy
            _records_ref = _records
        for rec in (_records_ref.fetch_records(
                user_id, status="active", rtype="project", limit=20) or []):
            for ref in (rec.get("evidence_refs") or []):
                if str(ref) == f"week:{wk}":
                    return True
    except Exception as exc:  # noqa: BLE001 - idempotency is best-effort
        logger.warning("projects: record idempotency check failed: %s", exc)
    return False


def run_project_pass(user_id: str,
                     writer: Optional[Callable] = None,
                     evidence: Optional[Dict[str, Any]] = None,
                     now: Optional[datetime] = None,
                     cfg: Optional[ProjectConfig] = None,
                     persist_sidecar: bool = True) -> Dict[str, Any]:
    """One weekly project-summary refresh for one user (the dreamer
    sub-pass). Idempotent per ISO week; per-user scoped; family keys +
    personal standing consent only (fail-closed).

    ``writer`` mirrors ``interface.write_dreamer_fact`` (injected for
    tests); ``evidence`` may be pre-collected (tests / dry runs).
    Returns {"status", "week", "counts", "errors"} — status is one of
    ``written`` / ``skipped`` (already done this week) / ``no_evidence``
    / ``refused`` / ``disabled``.
    """
    cfg = cfg or ProjectConfig.from_env()
    now = now or datetime.now(timezone.utc)
    user_id = str(user_id or "").strip().lower()
    wk = week_key(now)
    out: Dict[str, Any] = {"user_id": user_id, "week": wk, "status": "",
                           "counts": {}, "errors": []}
    if not cfg.enabled:
        out["status"] = "disabled"
        return out
    # Gates (fail-closed; same shape as the other dreamer write passes).
    if user_id not in {k.lower() for k in cfg.family_keys}:
        out["status"] = "refused"
        out["errors"].append(
            f"user '{user_id}' is not a family key — project writes refused")
        return out
    decision = _consent.check(_consent.SCOPE_PERSONAL, user_id)
    if not decision.allowed:
        out["status"] = "refused"
        out["errors"].append(f"consent denied: {decision.reason}")
        return out

    # Idempotency: sidecar week first (cheap), record layer second.
    side = load_sidecar(user_id, cfg)
    if _WEEK_RE.match(str(side.get("week") or "")) and side.get("week") == wk:
        out["status"] = "skipped"
        out["counts"] = dict(side.get("counts") or {})
        return out
    if _week_in_records(user_id, wk):
        out["status"] = "skipped"
        return out

    if evidence is None:
        evidence = collect_evidence(user_id, cfg.window_days, cfg)
    text, refs, counts = build_summary(user_id, evidence, now)
    out["counts"] = counts
    has_evidence = bool(
        (evidence.get("kanban") or []) or (evidence.get("sessions") or [])
        or (evidence.get("git") or []))
    if not has_evidence:
        # An empty week is a VALID no-op — never overwrite a good
        # previous summary with an empty one.
        out["status"] = "no_evidence"
        return out

    if writer is None:
        from . import interface as _interface  # lazy
        writer = _interface.write_dreamer_fact
    metadata = {
        "source": "dreamer_project",
        "kind": "project",
        "project": f"weekly-{wk}",   # -> records scope_tag=project (classify)
        "importance": "normal",
        "origin": "inferred",
        "confidence": 0.5,
        "evidence_refs": refs,
    }
    try:
        ids = writer(user_id, text, metadata) or []
    except Exception as exc:  # noqa: BLE001 - write failure is non-fatal
        out["status"] = "error"
        out["errors"].append(f"project write failed: {exc}")
        return out
    if not ids:
        out["status"] = "refused"
        out["errors"].append("writer refused the write (hard rules — see logs)")
        return out

    out["status"] = "written"
    out["memory_ids"] = [str(i) for i in ids]
    if persist_sidecar:
        save_sidecar(user_id, {
            "user_id": user_id,
            "week": wk,
            "generated_at": now.isoformat(),
            "summary": text,
            "counts": counts,
            "evidence_refs": refs,
            "memory_ids": [str(i) for i in ids],
        }, cfg)
    logger.info(
        "projects pass %s week=%s: written (kanban=%s sessions=%d git=%d)",
        user_id, wk, counts.get("kanban", 0), counts.get("sessions", 0),
        counts.get("git", 0))
    return out