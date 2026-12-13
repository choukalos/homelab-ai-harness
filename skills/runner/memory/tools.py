"""User-scoped MCP tool logic — memory_todo.md §4 Phase M6 / G9.

Backing for the three G9 tools exposed through ``mcp_memory`` (and the
runner endpoints that front them):

  - ``memory_correct(memory_id, text)``  — fix the CALLER's own wrong
    memory in one call (the user-key counterpart of the admin REST
    ``PATCH /api/memory/{id}``; household/shared-space memories stay
    admin-only);
  - ``memory_get_project()``             — the caller's dreamer-
    refreshed weekly project summary (the G6 sidecar + ``type=project``
    records) with its real evidence refs;
  - ``memory_explain(memory_id)``        — "why do you think this?":
    the record-layer row (type/scope/origin/confidence/status/timeline)
    plus EVERY evidence ref resolved against the real stores (mem0
    memories, session index, kanban board, git repo) — no placeholders.

Hard rules (locked, unchanged):
  - Per-user scoping: every function takes the CALLER's user_id, which
    the runner resolves server-side from the caller's key
    (``resolve_user_id``). The model NEVER supplies a user_id, and no
    function here reads or writes another user's data. Ownership is
    verified against the records layer first and the mem0 payload
    second, FAIL-CLOSED (unverified -> refused).
  - Evidence refs of other scopes are never leaked through explain: a
    ``memory:`` ref owned by another principal resolves to "exists,
    text withheld" — the ref itself (which lives in the caller's own
    record) is reported, the foreign text is not.
  - Non-fatal + degrading like the rest of the package: store failures
    degrade to explicit ``status``/``detail`` fields, never exceptions.

Pure stdlib on top of lazy imports — unit-testable on the host with
fakes (no mem0, no MySQL, no live services).
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from . import policy as _policy

logger = logging.getLogger("memory.tools")

# Status vocabulary for the returned dicts (mapped to HTTP codes in
# main.py / MCP error text in mcp_memory).
STATUS_OK = "ok"
STATUS_BAD_REQUEST = "bad_request"
STATUS_NOT_FOUND = "not_found"
STATUS_FORBIDDEN = "forbidden"
STATUS_BACKEND_ERROR = "backend_error"

MAX_TEXT_CHARS = 4000
MAX_EVIDENCE_TEXT_CHARS = 500
_WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")
_MEMORY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")
_GIT_REPO_DEFAULT = "/home/chuck/homelab"
_GIT_REPO_ENV = "MEMORY_PROJECTS_GIT_REPO"


# ---------------------------------------------------------------------------
# Ownership / scope helpers
# ---------------------------------------------------------------------------
def _household_uid() -> str:
    from .config import load_config
    return str(load_config().household_user_id or "")


def household_readable(user_id: str, owner: str) -> bool:
    """True when a household-owned memory is readable by ``user_id``
    (household scope enabled + the caller passes the household standing
    consent rule). Mirrors the read-path enforcement."""
    from . import consent as _consent
    from .config import load_config
    cfg = load_config()
    if not cfg.household_enabled or not owner:
        return False
    if owner != str(cfg.household_user_id or ""):
        return False
    return _consent.check(_consent.SCOPE_HOUSEHOLD, user_id).allowed


def owner_of(memory_id: str) -> Optional[Dict[str, str]]:
    """Resolve a memory's owner: the records layer first (authoritative
    for type/scope/evidence), the mem0 payload second. Returns
    ``{"user_id", "via"}`` or None when neither store can confirm an
    owner (fail-closed: callers refuse the operation)."""
    from . import interface as _interface
    from . import records as _records
    rec = _records.fetch_record(memory_id)
    if rec:
        uid = str(rec.get("user_id") or "")
        if uid:
            return {"user_id": uid, "via": "record"}
    mem = _interface.fetch_memory(memory_id)
    if mem:
        uid = str(mem.get("user_id") or "")
        if uid:
            return {"user_id": uid, "via": "mem0"}
    return None


def _readable(user_id: str, owner: str) -> bool:
    """The caller may READ a memory owned by ``owner``: their own
    private scope, or a household memory while household consent holds."""
    return owner == str(user_id) or household_readable(user_id, owner)


# ---------------------------------------------------------------------------
# memory_correct
# ---------------------------------------------------------------------------
def correct_memory(user_id: str, memory_id: str, text: str) -> Dict[str, Any]:
    """Fix the CALLER's own wrong memory in one call (G9).

    Validates the replacement text (policy secret filter included),
    verifies ownership FAIL-CLOSED (records layer, then mem0 payload),
    then refreshes the memory text in place via ``interface.update_memory``
    (which re-confirms the record row). Household/shared-space memories
    are ADMIN-ONLY on this surface — correcting another principal's
    memory through the user key is refused.
    """
    out: Dict[str, Any] = {
        "user_id": str(user_id or ""),
        "memory_id": str(memory_id or "").strip(),
        "status": STATUS_BAD_REQUEST,
        "reason": "",
        "corrected": False,
    }
    memory_id = out["memory_id"]
    text = str(text or "").strip()
    if not memory_id or not _MEMORY_ID_RE.match(memory_id):
        out["reason"] = "memory_id is required (a memory id as returned by memory_search/memory_list)"
        return out
    if not text:
        out["reason"] = "text is required"
        return out
    if len(text) > MAX_TEXT_CHARS:
        out["reason"] = f"text too long (max {MAX_TEXT_CHARS} chars)"
        return out
    if _policy.is_secret_like(text):
        out["reason"] = "text rejected by the secret filter (no secrets in memory)"
        return out

    owner = owner_of(memory_id)
    if owner is None:
        out["status"] = STATUS_NOT_FOUND
        out["reason"] = "memory not found (ownership could not be verified)"
        return out
    if owner["user_id"] != str(user_id):
        # Another principal's memory (incl. household scope): the user
        # surface never writes it — admin REST remains the path.
        out["status"] = STATUS_FORBIDDEN
        out["reason"] = ("memory is not the caller's own private memory "
                         "(household/shared memories are admin-managed)")
        return out

    from . import interface as _interface
    previous = _interface.fetch_memory(memory_id)
    ok = _interface.update_memory(memory_id, text)
    if not ok:
        out["status"] = STATUS_BACKEND_ERROR
        out["reason"] = "update failed (backend timeout/error)"
        return out
    out["status"] = STATUS_OK
    out["corrected"] = True
    out["previous_text"] = (previous or {}).get("text")
    logger.info("memory_correct: %s corrected memory %s", user_id, memory_id)
    return out


# ---------------------------------------------------------------------------
# memory_get_project
# ---------------------------------------------------------------------------
def get_project(user_id: str, limit: int = 20) -> Dict[str, Any]:
    """The CALLER's weekly project summary + active ``type=project``
    records (the G6 layer, read side).

    Reads the private per-user sidecar (the dreamer-refreshed weekly
    summary text + evidence refs) and the record-layer rows. Consent is
    the CALLER's concern and enforced by the endpoint (same posture as
    the profile endpoint and the M5 project injection layer: personal-
    enrolled family keys only; guests/service/unknown never get one).
    Degrades to ``available=false`` with an explicit reason — never
    raises.
    """
    from . import projects as _projects
    from . import records as _records

    out: Dict[str, Any] = {
        "user_id": str(user_id or ""),
        "available": False,
        "week": None,
        "generated_at": None,
        "summary": None,
        "counts": {},
        "evidence_refs": [],
        "memory_ids": [],
        "stale": None,
        "max_age_days": None,
        "records": [],
        "records_total": 0,
        "reason": "",
    }
    if not user_id:
        out["reason"] = "no user context"
        return out
    try:
        cfg = _projects.ProjectConfig.from_env()
    except Exception as exc:  # noqa: BLE001 - degrade
        out["reason"] = f"project config unavailable: {exc}"
        return out
    out["max_age_days"] = cfg.max_age_days

    doc = _projects.load_sidecar(user_id)
    if doc:
        out["week"] = doc.get("week")
        out["generated_at"] = doc.get("generated_at")
        out["summary"] = doc.get("summary")
        out["counts"] = doc.get("counts") or {}
        out["evidence_refs"] = [str(r) for r in (doc.get("evidence_refs") or [])]
        out["memory_ids"] = [str(m) for m in (doc.get("memory_ids") or [])]
        gen = _parse_iso(str(doc.get("generated_at") or ""))
        if gen is not None:
            out["stale"] = ((datetime.now(timezone.utc) - gen).days
                            > cfg.max_age_days)
        out["available"] = True

    try:
        recs = _records.fetch_records(user_id, status="active",
                                      rtype="project",
                                      limit=max(1, min(int(limit), 100)))
    except Exception as exc:  # noqa: BLE001 - records are best-effort
        logger.warning("get_project: record fetch failed for %s: %s — fix: "
                       "check the records DB is reachable",
                       user_id, exc)
        recs = []
    out["records"] = [_public_record(r) for r in (recs or [])]
    out["records_total"] = len(out["records"])
    if out["records"]:
        # Records alone make the tool usable (the sidecar is the text
        # source, but the record rows carry the real evidence refs).
        out["available"] = True
    if not out["available"]:
        out["reason"] = ("no project summary yet — the dreamer writes one "
                         "weekly from kanban/sessions/git evidence")
    return out


# ---------------------------------------------------------------------------
# memory_explain
# ---------------------------------------------------------------------------
def _public_record(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Project a record row to its public (non-text) shape — the record
    layer deliberately carries no fact text (M1 design)."""
    keys = ("memory_id", "type", "scope_tag", "origin", "confidence",
            "importance", "status", "supersedes_id", "evidence_count",
            "first_observed", "last_confirmed", "expires_at",
            "created_at", "updated_at")
    row = {k: rec.get(k) for k in keys if rec.get(k) is not None}
    row["evidence_refs"] = [str(r) for r in (rec.get("evidence_refs") or [])]
    return row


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


# ── Evidence-ref resolvers (one per ref kind; monkeypatchable seams) ──
def _resolve_memory_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``memory:<id>`` -> the referenced memory's real stored text.

    Cross-scope refs never leak: a ref owned by another principal
    resolves to "exists, text withheld" (the ref itself lives in the
    caller's own record, so its existence is not a leak; the foreign
    text is).
    """
    from . import interface as _interface
    mem = _interface.fetch_memory(value)
    if not mem:
        return {"resolved": False,
                "detail": "referenced memory not found (deleted or unreadable)"}
    owner = str(mem.get("user_id") or "")
    if not _readable(user_id, owner):
        return {"resolved": True, "scope": "withheld",
                "detail": "referenced memory exists but is outside the "
                          "caller's scope; text withheld"}
    return {
        "resolved": True,
        "scope": "private" if owner == str(user_id) else "household",
        "text": (mem.get("text") or "")[:MAX_EVIDENCE_TEXT_CHARS],
        "created_at": mem.get("created_at"),
        "updated_at": mem.get("updated_at"),
    }


def _resolve_session_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``session:<id>`` -> the caller's session-ingest index row."""
    import sessions  # lazy: runner module (container: /app on sys.path)
    rows = sessions.list_ingests(user_id, limit=500) or []
    for row in rows:
        if str(row.get("session_id") or "") == value:
            return {"resolved": True,
                    "day": str(row.get("ingested_at") or "")[:10],
                    "bytes": row.get("bytes")}
    return {"resolved": False,
            "detail": "session not in the caller's ingest index"}


def _resolve_git_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``git:<sha>`` -> the commit's real subject/date from the repo."""
    repo = os.environ.get(_GIT_REPO_ENV, _GIT_REPO_DEFAULT)
    proc = subprocess.run(
        ["git", "-C", repo, "log", "-1", "--format=%H|%ad|%s",
         "--date=short", str(value)],
        capture_output=True, text=True, timeout=10,
    )
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        return {"resolved": False, "detail": "commit not found in the repo"}
    sha, date, subject = proc.stdout.strip().split("|", 2)
    return {"resolved": True, "sha": sha, "date": date,
            "subject": subject[:120]}


def _resolve_kanban_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``kanban:<id>`` -> the card's real state/owner from the board."""
    from . import projects as _projects
    card = _projects.fetch_kanban_card(value)
    if not card:
        return {"resolved": False,
                "detail": "card not found (or board unreachable)"}
    return {"resolved": True, "state": card.get("state"),
            "state_changed_at": card.get("state_changed_at"),
            "owner": card.get("owner")}


def _resolve_turn_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``turn:<run_id>`` -> a memory whose metadata carries the turn id.

    The write path stores ``metadata.turn_id = run_id`` on every fact it
    writes from a turn; resolution scans the caller's own memories for
    that id (admin budget — one Qdrant scroll, not a vector search).
    """
    from . import interface as _interface
    from .config import load_config
    cfg = load_config()
    client = _interface._get_client()

    def _scan():
        return client._ensure_client().get_all(
            filters={"user_id": user_id}, top_k=1000)

    try:
        raw = client._with_timeout(_scan, timeout_s=cfg.admin_timeout_s)
    except Exception as exc:  # noqa: BLE001 - degrade
        return {"resolved": False, "detail": f"turn scan unavailable: {exc}"}
    for hit in _interface._as_list(raw):
        meta = hit.get("metadata") or {}
        if str(meta.get("turn_id") or "") == value:
            return {"resolved": True, "memory_id": str(hit.get("id") or ""),
                    "text": _interface._hit_text(hit)[:MAX_EVIDENCE_TEXT_CHARS]}
    return {"resolved": False,
            "detail": "no memory in the caller's scope carries this turn_id "
                      "(it may have been superseded or deleted)"}


def _resolve_week_ref(user_id: str, value: str) -> Dict[str, Any]:
    """``week:<YYYY-Www>`` -> the ISO year-week bucket (time reference,
    not a stored record — validated, never fabricated)."""
    if _WEEK_RE.match(str(value or "")):
        return {"resolved": True, "detail": "ISO year-week bucket"}
    return {"resolved": False, "detail": "malformed week key"}


_REF_RESOLVERS: Dict[str, Callable[[str, str], Dict[str, Any]]] = {
    "memory": _resolve_memory_ref,
    "session": _resolve_session_ref,
    "git": _resolve_git_ref,
    "kanban": _resolve_kanban_ref,
    "turn": _resolve_turn_ref,
    "week": _resolve_week_ref,
}


def resolve_evidence_ref(user_id: str, ref: str) -> Dict[str, Any]:
    """Resolve ONE evidence ref against the real stores. Never raises —
    a resolver failure degrades to ``resolved=false`` + detail."""
    ref = str(ref or "").strip()
    kind, _, value = ref.partition(":")
    out: Dict[str, Any] = {"ref": ref, "kind": kind or "unknown",
                           "resolved": False, "detail": ""}
    resolver = _REF_RESOLVERS.get(kind)
    if resolver is None or not value:
        out["detail"] = "unknown evidence kind (expected memory:/session:/git:/kanban:/turn:/week:)"
        return out
    try:
        info = resolver(user_id, value) or {}
    except Exception as exc:  # noqa: BLE001 - degrade per ref
        out["detail"] = f"resolution unavailable: {exc}"
        return out
    out.update({k: v for k, v in info.items() if k != "ref"})
    return out


def explain_memory(user_id: str, memory_id: str) -> Dict[str, Any]:
    """Answer "why do you think this?" for ONE memory (G9).

    Returns the record-layer row (type/scope/origin/confidence/status/
    timeline — the record layer carries no fact text by M1 design) plus
    the mem0 text when the point is readable, and EVERY stored evidence
    ref resolved against the real stores (no placeholders — a ref that
    cannot be resolved says so explicitly with a reason).
    """
    out: Dict[str, Any] = {
        "user_id": str(user_id or ""),
        "memory_id": str(memory_id or "").strip(),
        "status": STATUS_BAD_REQUEST,
        "found": False,
        "reason": "",
        "text": None,
        "created_at": None,
        "updated_at": None,
        "record": None,
        "evidence_refs": [],
        "evidence": [],
        "evidence_count": 0,
    }
    memory_id = out["memory_id"]
    if not memory_id or not _MEMORY_ID_RE.match(memory_id):
        out["reason"] = "memory_id is required (a memory id as returned by memory_search/memory_list)"
        return out

    owner = owner_of(memory_id)
    if owner is None:
        out["status"] = STATUS_NOT_FOUND
        out["reason"] = "memory not found (ownership could not be verified)"
        return out
    if not _readable(user_id, owner["user_id"]):
        out["status"] = STATUS_FORBIDDEN
        out["reason"] = "memory is outside the caller's scope"
        return out

    from . import interface as _interface
    from . import records as _records
    out["found"] = True
    out["status"] = STATUS_OK
    out["owner_via"] = owner["via"]

    mem = _interface.fetch_memory(memory_id)
    if mem:
        out["text"] = mem.get("text")
        out["created_at"] = mem.get("created_at")
        out["updated_at"] = mem.get("updated_at")

    rec = _records.fetch_record(memory_id)
    if rec:
        out["record"] = _public_record(rec)
        out["evidence_refs"] = [str(r) for r in (rec.get("evidence_refs") or [])]
    else:
        out["record_note"] = ("no record-layer row for this memory (index "
                              "degraded or pre-M1 write) — evidence refs "
                              "unavailable")
    out["evidence"] = [resolve_evidence_ref(user_id, r)
                       for r in out["evidence_refs"]]
    out["evidence_count"] = len(out["evidence_refs"])
    logger.info("memory_explain: %s explained memory %s (%d evidence ref(s))",
                user_id, memory_id, out["evidence_count"])
    return out