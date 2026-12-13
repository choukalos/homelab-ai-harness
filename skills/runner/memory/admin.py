"""Admin-oriented memory operations (Phase 8).

Backing for the admin REST endpoints. These are authorized by the admin API
key (checked in ``main.py``), so they deliberately BYPASS the
``_valid_user`` gate the chat-path functions use (which rejects
``service``/``unknown``). An admin is explicitly allowed to view and manage
ANY user's memories, including ``service`` and ``household``.

All functions are non-fatal and use the admin timeout budget
(``MEMORY_ADMIN_TIMEOUT_MS``).
"""
from __future__ import annotations

import datetime
import logging
import time
from typing import Dict, List, Optional

from . import metrics as _metrics
from . import spaces as _spaces
from .config import load_config
from .interface import _as_list, _get_client, _normalize_hit

logger = logging.getLogger("memory.admin")


def list_user(
    user_id: str,
    limit: int = 50,
    query: Optional[str] = None,
    scope: str = "all",
) -> List[dict]:
    """List (or search, if ``query`` is set) a user's memories.

    Bypasses the ``_valid_user`` gate (the admin key is the authorization
    boundary). ``scope`` selects which memories to include:
    ``"private"`` (the user's own), ``"household"``, or ``"all"`` (default).

    Returns normalized hits (``{id, text, score, source, metadata}``).
    On error/timeout, degrades to whatever scopes succeeded (possibly
    ``[]``).
    """
    cfg = load_config()
    if not cfg.enabled or not user_id:
        return []
    client = _get_client()
    t0 = time.monotonic()

    scopes: List[tuple] = []
    if scope in ("private", "all"):
        scopes.append(("private", user_id))
    if scope in ("household", "all") and cfg.household_enabled:
        scopes.append(("household", cfg.household_user_id))

    hits: List[dict] = []
    seen = set()
    degraded = False
    for label, uid in scopes:
        def _op(uid=uid, query=query):
            c = client._ensure_client()
            if query:
                return c.search(query, filters={"user_id": uid}, top_k=limit)
            return c.get_all(filters={"user_id": uid}, top_k=limit)
        try:
            raw = client._with_timeout(_op, timeout_s=cfg.admin_timeout_s)
            for h in _as_list(raw):
                nh = _normalize_hit(h, label)
                if nh["id"] not in seen:
                    seen.add(nh["id"])
                    hits.append(nh)
        except Exception as e:  # noqa: BLE001 - degrade per scope
            logger.warning("admin list (%s) failed for %s: %s — fix: check "
                           "the memory DB is up (docker logs skill-runner)",
                           label, user_id, e)
            degraded = True
            _metrics.get_metrics().record_error("admin_list")

    if query:
        hits.sort(key=lambda h: h["score"], reverse=True)
    result = hits[:limit]
    _metrics.get_metrics().record_search(
        "degraded" if degraded else "ok", time.monotonic() - t0, len(result)
    )
    # Refresh the per-user gauge (private count only).
    private_count = sum(1 for h in result if h["source"] == "private")
    _metrics.get_metrics().set_user_count(user_id, private_count)
    return result


def update(memory_id: str, text: str) -> bool:
    """Update a memory's text (admin). Delegates to the interface."""
    from . import interface as _interface
    return _interface.update_memory(memory_id, text)


def delete(memory_id: str) -> bool:
    """Delete a single memory (admin). Delegates to the interface."""
    from . import interface as _interface
    return _interface.delete_memory(memory_id)


def unwind_user(user_id: str) -> Dict[str, int]:
    """Clean-unwind ALL of a user's private data (admin).

    M6 guest gate ("clean unwind on revoke"): three independent,
    best-effort stores — a failure in one must NOT skip the others:
      1. mem0 memories (private scope only; ``delete_all``),
      2. records-layer rows — tombstoned via ``mark_user_deleted``
         (incl. type=episodic summaries; records.py swallows DB errors
         itself, double-guarded here),
      3. profile files (``{uid}.json`` + ``{uid}.md`` under
         MEMORY_PROFILE_DIR).

    Returns ``{"mem0": n, "records_tombstoned": n, "profile_files": n}``
    (-1 = records tombstone did not happen / layer unavailable; 0 =
    nothing found or the step failed). Bypasses the ``_valid_user`` gate.
    """
    cfg = load_config()
    if not cfg.enabled or not user_id:
        return {"mem0": 0, "records_tombstoned": -1, "profile_files": 0}
    result = {"mem0": 0, "records_tombstoned": -1, "profile_files": 0}

    # 1. mem0 memories (private scope — household excluded; see
    #    interface.delete_user_memories for the over-count note).
    try:
        client = _get_client()

        def _count_op():
            return client._ensure_client().get_all(
                filters={"user_id": user_id}, top_k=1000
            )
        raw = client._with_timeout(_count_op, timeout_s=cfg.admin_timeout_s)
        count = len(_as_list(raw))

        def _delete_all_op():
            client._ensure_client().delete_all(user_id=user_id)
        client._with_timeout(_delete_all_op, timeout_s=cfg.admin_timeout_s)
        _metrics.get_metrics().set_user_count(user_id, 0)
        result["mem0"] = count
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("admin unwind: mem0 failed for %s: %s — fix: check "
                       "the mem0/Qdrant service is up", user_id, e)
        _metrics.get_metrics().record_error("delete_user")

    # 2. records-layer rows (tombstone; covers episodic summaries — they
    #    are records with type=episodic).
    try:
        from . import records as _records
        if _records.available():
            result["records_tombstoned"] = _records.mark_user_deleted(user_id)
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("admin unwind: records tombstone failed for %s: %s — "
                       "fix: check the records DB is writable", user_id, e)

    # 3. profile files, if any (same uid-sanitization as the write path).
    try:
        from . import profile as _profile
        for p in _profile.profile_paths(user_id).values():
            try:
                p.unlink()
                result["profile_files"] += 1
            except FileNotFoundError:
                pass
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("admin unwind: profile removal failed for %s: %s — "
                       "fix: check the profile store is reachable", user_id, e)

    logger.info(
        "admin unwind %s: mem0=%d records_tombstoned=%d profile_files=%d",
        user_id, result["mem0"], result["records_tombstoned"],
        result["profile_files"],
    )
    return result


def delete_user(user_id: str) -> int:
    """Delete ALL private memories for a user (admin).

    Backward-compatible wrapper over :func:`unwind_user` returning the
    mem0 count (best-effort; 0 on error/timeout). The full clean unwind
    (mem0 + records tombstone + profile files) happens inside
    ``unwind_user`` — M6 guest gate. Bypasses the ``_valid_user`` gate.
    """
    return unwind_user(user_id)["mem0"]


def seed_space(
    space: str,
    facts,
    audience: str = _spaces.AUDIENCE_ALL,
    seeded: Optional[str] = None,
) -> int:
    """Seed facts into a named shared space (guest plan Phase 3b).

    The public-space admin seeding path: family (Chuck-gated admin key,
    same authorization boundary as the rest of this module) seeds the
    ``public`` space with MOTD / model info / tips that guest
    ``memory_search`` surfaces via the read ACL (``public`` read ``*``).
    Each fact is stored as a discrete point (individually correctable /
    deletable) with provenance metadata ``{space, seeded, kind,
    audience}`` — ``audience`` defaults to ``all`` so family-seeded
    public content is visible to every audience (family-gated content
    belongs in household, not here).

    ``facts`` is a list of strings or ``{"text": ..., "kind": ...}``
    dicts. Returns the number of facts stored (best-effort; 0 on error /
    disabled / invalid input — non-fatal, admin-budget ops).
    """
    cfg = load_config()
    space = (space or "").strip()
    if not cfg.enabled or not space:
        return 0
    if audience not in _spaces.AUDIENCES:
        logger.warning(
            "seed_space: invalid audience %r (use one of %s) — refused",
            audience, list(_spaces.AUDIENCES))
        return 0
    normalized: List[dict] = []
    for f in facts or []:
        if isinstance(f, str):
            normalized.append({"text": f.strip(), "kind": ""})
        elif isinstance(f, dict) and str(f.get("text") or "").strip():
            normalized.append({"text": str(f["text"]).strip(),
                               "kind": str(f.get("kind") or "").strip()})
    if not normalized:
        return 0
    seeded = seeded or datetime.date.today().isoformat()
    scope_uid = _spaces.space_scope_uid(space, cfg.household_user_id)
    client = _get_client()
    stored = 0
    for fact in normalized:
        metadata = {
            "source": "admin_seed",
            "space": space,
            "seeded": seeded,
            "kind": fact["kind"],
            "audience": audience,
        }

        def _add_op(text=fact["text"]):
            return client._ensure_client().add(
                [{"role": "user", "content": text}],
                user_id=scope_uid, metadata=metadata, infer=False,
            )

        try:
            client._with_timeout(_add_op, timeout_s=cfg.admin_timeout_s)
            stored += 1
        except Exception as e:  # noqa: BLE001 - degrade per fact
            logger.warning("seed_space (%s) failed for fact %r: %s — fix: "
                           "check the space/DB is reachable", space,
                           fact["text"][:60], e)
            _metrics.get_metrics().record_error("admin_seed")
    logger.info("seed_space: %d/%d fact(s) seeded into '%s' (audience=%s, seeded=%s)",
                stored, len(normalized), space, audience, seeded)
    return stored


def wipe_key_memories(user_id: str) -> int:
    """Wipe a user's private memory scope on key deletion.

    Guest-access plan rev 2 item 5 (retention cycle): a guest's private
    memory is KEPT WHILE THE KEY LIVES, WIPED WHEN THE KEY IS DELETED
    (post-expiry cleanup includes memory-scope deletion for the guest
    user_id), and PRESERVED ACROSS EXTENSIONS (re-mint under the SAME
    user_id keeps the memory). Shared spaces are untouched — this only
    removes the user's own scope. The retention fact itself is seeded
    into the public space (``spaces.GUEST_RETENTION_FACTS`` via
    :func:`seed_space`) during Phase 3b.

    Bypasses the ``_valid_user`` gate like the rest of this module (the
    admin key is the authorization boundary). Returns the count deleted
    (best-effort; 0 on error/timeout).
    """
    n = delete_user(user_id)
    logger.info(
        "key-deletion memory wipe: user_id=%s removed=%d (retention: kept "
        "while the key lives, wiped on deletion, preserved across "
        "extensions)", user_id, n)
    return n


def health() -> Dict:
    """Return memory service health + counters (for GET /api/memory/health)."""
    from . import interface as _interface
    cfg = load_config()
    m = _metrics.get_metrics()
    try:
        healthy = _interface.is_healthy()
    except Exception:  # noqa: BLE001
        healthy = False
    return {
        "healthy": healthy,
        "enabled": cfg.enabled,
        "retrieval_enabled": cfg.retrieval_enabled,
        "writeback_enabled": cfg.writeback_enabled,
        "household_enabled": cfg.household_enabled,
        "counters": {
            "search_total": _counter_dict(m.search_total),
            "writeback_total": _counter_dict(m.writeback_total),
            "errors_total": _counter_dict(m.errors_total),
            "search_hits_total": m.search_hits.value(),
            "writeback_stored_total": m.writeback_stored.value(),
        },
        "user_counts": _gauge_dict(m.user_count),
        "last_writeback_timestamp": m.last_writeback or None,
    }


def _counter_dict(c) -> Dict[str, float]:
    """Render a labelled counter as ``{label_value: count}``."""
    out: Dict[str, float] = {}
    for key, val in c.items():
        if key:
            # key is a sorted tuple of (name, value); use the value part
            out[key[0][1]] = val
        else:
            out["total"] = val
    return out


def _gauge_dict(g) -> Dict[str, float]:
    """Render a labelled gauge as ``{label_value: value}``."""
    out: Dict[str, float] = {}
    for key, val in g.items():
        if key:
            out[key[0][1]] = val
        else:
            out["total"] = val
    return out