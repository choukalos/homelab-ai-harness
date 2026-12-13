"""Uniform Tier A/B auto-write logging — the P1-4 autonomy ladder audit sink.

harness_todo P1-4 codifies the autonomy ladder (governing line: autonomy is
granted by blast radius + reversibility):

  - Tier A (automatic): memory fact writes/supersedes, personal friction
    lessons, profile bullet auto-learn, confidence decay/expiry on inferred
    items, lesson candidate drafts, execution traces/telemetry.
  - Tier B (auto + periodic human review): contradiction resolution among
    existing memories, candidate->validated promotion within personal
    memory, regenerated DRAFT sections of the profile / project summaries.
  - Tier C (approval required): steering rules + core profile sections,
    skill-body/prompt/workflow edits, removals/merges, household/shared
    changes, harness-architecture changes — propose-only via proposals/.

This module is the UNIFORM LOGGING half of the ladder: every automatic
write the dreaming / reflection / profile loops make lands here in ONE
sink + ONE format — a JSONL audit line carrying WHO (user), WHERE
(surface), WHAT KIND (operation), WHICH TIER (A/B/C), the EVIDENCE refs,
and the REVERT path. The weekly ``memory_review`` digest renders it
(``render_digest_lines``), so every auto write is user-visible with a
one-command undo — the P1-4 box "every auto write lands in the weekly
digest with evidence + a one-command revert path".

TEXT-FREE BY DESIGN: entries carry ids, field keys, and evidence refs —
never fact text (the fact stores + the private digests hold the text;
this sink stays safe to retain long-term and to read from any tool).
Callers MUST NOT pass fact text; ``record`` accepts no free-text content
parameter by construction.

Sink: ``MEMORY_TIER_LOG`` (env NAME), default
``/home/chuck/data/user-model/tier_log.jsonl`` — 0700 dir / 0600 file,
outside git, same posture as the profile store. Rotation: ``MAX_LINES``
cap with one generation kept (``tier_log.jsonl.1``).

FAIL-SAFE CONTRACT: ``record`` never raises (the audit log must never
take a write path down); ``read_recent`` / ``render_digest_lines``
degrade to empty on any error.

Pure stdlib — host-unit-testable, same pattern as ``consent.py``.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("memory.tierlog")

# ── Ladder tiers (harness_todo P1-4) ─────────────────────────────────
TIER_A = "A"  # automatic (reversible, own-data, provenance-carrying)
TIER_B = "B"  # auto-applied but flagged in the digest (veto/revert)
TIER_C = "C"  # approval required (logged when a C-tier op still writes)
TIERS = (TIER_A, TIER_B, TIER_C)

# ── Write surfaces (the vocabulary callers use) ──────────────────────
SURFACE_MEMORY = "memory"      # memory fact writes/supersedes/lessons
SURFACE_PROFILE = "profile"    # profile bullets + core-section drafts
SURFACE_DOCS = "docs"          # proposal files (Tier C artifacts)
SURFACE_SESSIONS = "sessions"  # session sync / ingest derivations
SURFACES = (SURFACE_MEMORY, SURFACE_PROFILE, SURFACE_DOCS, SURFACE_SESSIONS)

DEFAULT_TIER_LOG = Path("/home/chuck/data/user-model/tier_log.jsonl")
MAX_LINES = 5000        # rotation cap; one generation kept (.1)
MAX_EVIDENCE = 12       # evidence refs kept per entry (newest first)

_lock = threading.Lock()


def log_path() -> Path:
    """The sink path (env read at CALL time so tests can redirect it)."""
    raw = (os.environ.get("MEMORY_TIER_LOG") or "").strip()
    return Path(raw) if raw else DEFAULT_TIER_LOG


def _now_iso(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def record(user: str, surface: str, operation: str,
           tier: str = TIER_A, evidence: Optional[List[str]] = None,
           revert: str = "", source: str = "", agent: str = "",
           scope: str = "", now: Optional[datetime] = None) -> bool:
    """Append ONE audit entry for an automatic write. Never raises.

    ``tier`` must be A/B/C; ``surface`` must be in ``SURFACES`` — an
    unknown vocabulary value is DROPPED with a warning (a typo'd tier or
    surface would misrepresent the autonomy audit; the caller's own
    logs still carry the failure). ``evidence`` entries are refs/ids/
    keys only — never fact text (the module takes no text parameter).
    Returns True when the entry was written.
    """
    user = str(user or "").strip().lower()
    surface = str(surface or "").strip().lower()
    operation = str(operation or "").strip().lower()
    tier = str(tier or TIER_A).strip().upper()
    if not user or not operation:
        logger.warning("tierlog: entry dropped (user/operation required) — "
                       "fix: pass user and operation")
        return False
    if surface not in SURFACES:
        logger.warning("tierlog: unknown surface %r (known: %s) — dropped — "
                       "fix: use a known surface", surface, ", ".join(SURFACES))
        return False
    if tier not in TIERS:
        logger.warning("tierlog: unknown tier %r (known: %s) — dropped — "
                       "fix: use a known tier", tier, ", ".join(TIERS))
        return False
    ev: List[str] = []
    for ref in evidence or []:
        ref = str(ref or "").strip()
        if ref and ref not in ev:
            ev.append(ref)
        if len(ev) >= MAX_EVIDENCE:
            break
    entry: Dict[str, Any] = {
        "at": _now_iso(now),
        "tier": tier,
        "user": user,
        "surface": surface,
        "operation": operation,
        "source": str(source or "").strip(),
        "agent": str(agent or "").strip(),
        "scope": str(scope or "").strip(),
        "evidence": ev,
        "revert": str(revert or "").strip(),
    }
    line = json.dumps(entry) + "\n"
    with _lock:
        try:
            path = log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.parent.chmod(0o700)
            except OSError:
                pass
            # Rotation: cap the sink, keep one generation.
            if path.exists():
                try:
                    n = sum(1 for ln in path.open("r") if ln.strip())
                except OSError:
                    n = 0
                if n >= MAX_LINES:
                    os.replace(path, path.with_name(path.name + ".1"))
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return True
        except Exception as exc:  # noqa: BLE001 - the log never breaks a write
            logger.warning("tierlog: record failed (%s) — entry dropped — "
                           "fix: check the tierlog table is writable", exc)
            return False


def read_recent(user: Optional[str] = None, days: int = 7,
                limit: int = 500,
                now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Entries for ``user`` within ``days`` — NEWEST FIRST. Never raises."""
    try:
        path = log_path()
        if not path.is_file():
            return []
        ref = now or datetime.now(timezone.utc)
        try:
            cutoff = (ref - timedelta(days=max(1, int(days)))).isoformat()
        except (TypeError, ValueError):
            cutoff = None
        want = str(user or "").strip().lower()
        out: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue  # corrupt line — skip, never fail the read
                if not isinstance(e, dict):
                    continue
                if want and str(e.get("user") or "").strip().lower() != want:
                    continue
                if cutoff is not None and str(e.get("at") or "") < cutoff:
                    continue
                out.append(e)
        out.sort(key=lambda e: str(e.get("at") or ""), reverse=True)
        if limit and limit > 0:
            out = out[:limit]
        return out
    except Exception as exc:  # noqa: BLE001 - degrade, never fail
        logger.warning("tierlog: read failed (%s) — returning empty — fix: "
                       "check the tierlog table is readable", exc)
        return []


def render_digest_lines(user: str, days: int = 7,
                        now: Optional[datetime] = None,
                        max_entries: int = 15) -> List[str]:
    """The digest's Tier A/B auto-write section (pure renderer).

    Counts by surface + the newest entries with evidence refs and revert
    paths. Empty window renders an explicit "_none_" line (the digest
    must never silently omit the section). Never raises.
    """
    ref = now or datetime.now(timezone.utc)
    all_entries = read_recent(user=user, days=days, now=ref, limit=0)
    entries = all_entries[:max(1, int(max_entries))]
    total = len(all_entries)
    lines = [f"## Tier A/B auto-write log ({total} in window) — P1-4", ""]
    if not entries:
        lines += [
            "_none — no automatic writes were logged for this window._",
            "",
        ]
        return lines
    counts: Dict[str, int] = {}
    tiers: Dict[str, int] = {}
    for e in all_entries:
        counts[str(e.get("surface") or "?")] = \
            counts.get(str(e.get("surface") or "?"), 0) + 1
        tiers[str(e.get("tier") or "?")] = \
            tiers.get(str(e.get("tier") or "?"), 0) + 1
    surface_sum = " · ".join(f"{s}: {n}" for s, n in sorted(counts.items()))
    tier_sum = " · ".join(f"Tier {t}: {n}" for t, n in sorted(tiers.items()))
    lines += [surface_sum, tier_sum, ""]
    for e in entries:
        at = str(e.get("at") or "")[:10] or "undated"
        ev = ", ".join(str(x) for x in (e.get("evidence") or [])[:4])
        rev = str(e.get("revert") or "")
        parts = [f"- **[{e.get('tier')}]** {e.get('surface')} · "
                 f"{e.get('operation')} ({at})"]
        if ev:
            parts.append(f"— evidence: {ev}")
        if rev:
            parts.append(f"— revert: `{rev}`")
        lines.append("".join(parts))
    if total > len(entries):
        lines.append(f"- … {total - len(entries)} older entr(ies) — full "
                     f"sink: `{log_path()}`")
    lines += [
        "",
        "_Flag-only audit sink — every auto write is reviewable/deletable at",
        "its source (revert paths above); the log itself is never auto-deleted.",
        "",
    ]
    return lines
