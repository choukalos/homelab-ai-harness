"""Structured record layer — memory_todo.md §4 Phase M1 (FOUNDATION).

Qdrant/mem0 stays the vector index; the ``memory_records`` table in the
EXISTING homelab MySQL (same DB that holds ``proposals`` / ``skill_jobs``
— no new containers) is authoritative for type / scope / origin /
confidence / status / evidence / temporal metadata.

Design rules (M1):
  - NON-FATAL everywhere: a records failure NEVER blocks or fails a
    memory write. Every public function catches its own exceptions,
    logs, and returns a degraded result (False / 0 / []). Same
    best-effort MySQL pattern as ``skills/runner/proposals.py``
    (lazy pymysql import, degraded latch + self-healing reprobe).
  - TOMBSTONES on forget: ``mark_deleted(memory_id, text=...)`` sets
    ``status='deleted'`` on the record AND writes the fact's sha256
    text-hash to the ``memory_tombstones`` table, so the M2 dreamer can
    never resurrect a forgotten fact (it checks ``is_tombstoned``).
  - No secrets: the policy filter runs BEFORE the mem0 write, and this
    layer only ever sees already-filtered text (hashes, never raw text,
    are stored in the tombstone table).

Pure stdlib on top of a lazy pymysql import — unit-testable on the host
with a fake connection (no MySQL required), same pattern as the rest of
the package.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import policy as _policy

logger = logging.getLogger("memory.records")

_RECORDS_TABLE = "memory_records"
_TOMBSTONES_TABLE = "memory_tombstones"

# Degraded-mode latch (same shape as proposals.py): a DB failure never
# raises into the caller; the latch is re-probed at most once per
# _REPROBE_INTERVAL_S so a truly-down MySQL is never hammered.
_DB_AVAILABLE = False
_DB_LOCK = threading.Lock()
_REPROBE_INTERVAL_S = 60.0
_last_reprobe_at = 0.0  # time.monotonic()

# §4 Phase M1 vocabularies.
RECORD_TYPES = (
    "identity", "preference", "behavioral", "project",
    "episodic", "decision", "lesson",
)
SCOPE_TAGS = ("global", "domain", "project", "task")
ORIGINS = ("stated", "inferred")
STATUSES = ("active", "superseded", "expired", "deleted")

# Confidence lifecycle (memory_todo §4 / Q7): inferred starts low and
# caps at 0.9; stated facts (direct user statements) are high-trust.
_CONFIDENCE_INFERRED = 0.4
_CONFIDENCE_STATED = 0.9


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _db_conn():
    """Open a short-lived MySQL connection (same env vars as proposals.py)."""
    import pymysql  # lazy: the host imports this module without pymysql

    return pymysql.connect(
        host=os.environ.get("MYSQL_DB_HOST", "thor.local"),
        port=int(os.environ.get("MYSQL_DB_PORT", "3306")),
        user=os.environ.get("AI_DB_USER", ""),
        password=os.environ.get("AI_DB_PASS", ""),
        database=os.environ.get("AI_DB_NAME", "homelab"),
        charset="utf8mb4",
        connect_timeout=3,
        read_timeout=5,
        write_timeout=5,
    )


def available() -> bool:
    """True when the records index is reachable (degraded otherwise)."""
    return _DB_AVAILABLE


def _maybe_reprobe() -> None:
    """Self-heal the degraded latch (at most one probe per interval)."""
    global _last_reprobe_at
    if _DB_AVAILABLE:
        return
    with _DB_LOCK:  # check + stamp only — init_db takes the lock itself
        now = time.monotonic()
        if now - _last_reprobe_at < _REPROBE_INTERVAL_S:
            return
        _last_reprobe_at = now
    logger.info("records: index degraded — re-probing MySQL")
    init_db(attempts=1)


def init_db(attempts: int = 3) -> bool:
    """Create the M1 tables if missing (idempotent). Non-fatal on failure.

    The ``ai`` MySQL user has ALL PRIVILEGES on ``homelab.*`` (same
    assumption as the proposals index), so the tables auto-create.
    Returns True when the index is ready.
    """
    global _DB_AVAILABLE, _last_reprobe_at
    n = max(1, int(attempts))
    ok = False
    last_exc: Optional[Exception] = None
    for attempt in range(n):
        try:
            with _DB_LOCK:
                conn = _db_conn()
                try:
                    with conn.cursor() as cur:
                        cur.execute(
                            f"""
                            CREATE TABLE IF NOT EXISTS {_RECORDS_TABLE} (
                                memory_id      VARCHAR(64)  NOT NULL,
                                user_id        VARCHAR(64)  NOT NULL,
                                type           VARCHAR(32)  NOT NULL DEFAULT 'preference',
                                scope_tag      VARCHAR(32)  NOT NULL DEFAULT 'global',
                                origin         VARCHAR(16)  NOT NULL DEFAULT 'stated',
                                confidence     DOUBLE       NOT NULL DEFAULT 0.5,
                                importance     VARCHAR(16)  NOT NULL DEFAULT 'normal',
                                status         VARCHAR(16)  NOT NULL DEFAULT 'active',
                                supersedes_id  VARCHAR(64)  NULL,
                                evidence_count INT          NOT NULL DEFAULT 1,
                                evidence_refs  JSON         NULL,
                                first_observed DATETIME     NULL,
                                last_confirmed DATETIME     NULL,
                                expires_at     DATETIME     NULL,
                                created_at     DATETIME     NOT NULL,
                                updated_at     DATETIME     NOT NULL,
                                PRIMARY KEY (memory_id),
                                KEY idx_mr_user (user_id, status),
                                KEY idx_mr_status (status)
                            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                            """
                        )
                        cur.execute(
                            f"""
                            CREATE TABLE IF NOT EXISTS {_TOMBSTONES_TABLE} (
                                memory_id  VARCHAR(64)  NOT NULL,
                                user_id    VARCHAR(64)  NULL,
                                text_hash  CHAR(64)     NOT NULL,
                                created_at DATETIME     NOT NULL,
                                PRIMARY KEY (memory_id),
                                UNIQUE KEY uq_tomb_hash (text_hash)
                            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                            """
                        )
                    conn.commit()
                finally:
                    conn.close()
            ok = True
            break
        except Exception as exc:  # noqa: BLE001 - must never break the writer
            last_exc = exc
            if attempt + 1 < n:
                time.sleep(0.5)
    _DB_AVAILABLE = ok
    if ok:
        _last_reprobe_at = time.monotonic()
        logger.info(
            "memory records ready (MySQL %s.%s)",
            os.environ.get("AI_DB_NAME", "homelab"), _RECORDS_TABLE,
        )
    else:
        logger.warning(
            "memory records unavailable (MySQL %s: %s) — record sync "
            "degraded; memory writes are UNAFFECTED.",
            os.environ.get("AI_DB_NAME", "homelab"), last_exc,
        )
    return ok


def _run_write(sql: str, params: tuple) -> int:
    """Execute one write statement; non-fatal. Returns rows-affected (or
    -1 when the write did not happen)."""
    global _DB_AVAILABLE
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        return -1
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    affected = cur.rowcount
                conn.commit()
            finally:
                conn.close()
        return int(affected or 0)
    except Exception as exc:  # noqa: BLE001 - records never break writes
        _DB_AVAILABLE = False
        logger.warning("memory records write failed (non-fatal): %s — fix: "
                       "non-fatal; check the records DB is writable", exc)
        return -1


# ── Classification (pure — unit-testable without any DB) ─────────────
def text_hash(text: str) -> str:
    """sha256 hex of the fact text — the tombstone key (never the text)."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def classify(text: str, metadata: Optional[Dict[str, Any]] = None,
             infer: bool = False) -> Dict[str, Any]:
    """Deterministic type/scope/origin classification for one fact.

    Rules (M1 minimum — richer typing arrives with the M2 synthesis
    pass):
      - type=lesson: ``Lesson (YYYY-MM-DD):`` prefix or
        source=harness_reflection;
      - type=episodic: source/metadata marks it episodic;
      - otherwise type=preference (the default durable-fact type);
      - scope_tag: ``project`` when metadata carries a project tag,
        ``domain`` when it carries a shared-space tag, else ``global``;
      - origin: ``inferred`` when the write came from mem0 extraction
        (infer=True), else ``stated`` — with the Q7 confidence
        lifecycle (inferred 0.4 start, stated 0.9).
    """
    meta = metadata or {}
    source = str(meta.get("source") or "")
    body = (text or "").strip()

    if source == "harness_reflection" or _policy.LESSON_PREFIX_RE.match(body):
        rtype = "lesson"
    elif source == "episodic" or str(meta.get("kind") or "") == "episodic":
        rtype = "episodic"
    else:
        rtype = "preference"

    if meta.get("project"):
        scope_tag = "project"
    elif meta.get("space") or source in ("household",):
        scope_tag = "domain"
    else:
        scope_tag = "global"

    if infer:
        origin, confidence = "inferred", _CONFIDENCE_INFERRED
    else:
        origin, confidence = "stated", _CONFIDENCE_STATED

    importance = str(meta.get("importance") or "normal").lower()
    if importance not in ("low", "normal", "high"):
        importance = "normal"

    return {
        "type": rtype,
        "scope_tag": scope_tag,
        "origin": origin,
        "confidence": confidence,
        "importance": importance,
    }


def _evidence_refs(run_id: Optional[str]) -> tuple:
    """(evidence_count, evidence_refs JSON) for a fresh sync_add."""
    refs: List[str] = []
    if run_id:
        refs.append(f"turn:{run_id}")
    return (len(refs) + 1, json.dumps(refs))


# ── Write-path sync (all non-fatal) ───────────────────────────────────
_UPSERT_SQL = f"""
INSERT INTO {_RECORDS_TABLE} (
    memory_id, user_id, type, scope_tag, origin, confidence, importance,
    status, supersedes_id, evidence_count, evidence_refs,
    first_observed, last_confirmed, expires_at, created_at, updated_at
) VALUES (
    %s, %s, %s, %s, %s, %s, %s,
    %s, %s, %s, %s,
    %s, %s, %s, %s, %s
) ON DUPLICATE KEY UPDATE
    type           = VALUES(type),
    scope_tag      = VALUES(scope_tag),
    origin         = VALUES(origin),
    confidence     = VALUES(confidence),
    importance     = VALUES(importance),
    last_confirmed = VALUES(last_confirmed),
    updated_at     = VALUES(updated_at)
"""


def upsert_record(rec: Dict[str, Any]) -> bool:
    """Upsert one full record dict (backfill + sync_add path).

    Required keys: memory_id, user_id. Classification keys
    (type/scope_tag/origin/confidence/importance) default via
    ``classify`` when absent. On duplicate key the classification and
    confirmation timestamps refresh; status/supersedes_id/created_at/
    first_observed are preserved (first-write-wins for lifecycle
    fields — re-adding a deleted memory_id must not resurrect it).

    M2 dreamer path: explicit ``evidence_refs`` (a list — serialized to
    JSON), ``type``, ``origin``, ``confidence`` and ``importance``
    override the classify() defaults (the dreamer's writes carry
    machine-checked evidence refs and the Option-C confidence start).
    """
    memory_id = str(rec.get("memory_id") or "").strip()
    user_id = str(rec.get("user_id") or "").strip()
    if not memory_id or not user_id:
        return False
    cls = classify(rec.get("text") or "", rec.get("metadata"),
                   infer=bool(rec.get("infer", False)))
    merged = {**cls, **{k: rec[k] for k in (
        "type", "scope_tag", "origin", "confidence", "importance",
        "status", "supersedes_id") if rec.get(k) is not None}}
    now = rec.get("now") or _now()
    first = rec.get("first_observed") or now
    if rec.get("evidence_refs") is not None:
        refs_list = [str(r) for r in (rec.get("evidence_refs") or []) if str(r)]
        refs_count = max(1, len(refs_list))
        refs_json = json.dumps(refs_list)
    else:
        refs_count, refs_json = _evidence_refs(rec.get("run_id"))
    return _run_write(_UPSERT_SQL, (
        memory_id, user_id,
        merged["type"], merged["scope_tag"], merged["origin"],
        float(merged["confidence"]), merged["importance"],
        merged.get("status") or "active",
        merged.get("supersedes_id"),
        int(rec.get("evidence_count") or refs_count), refs_json,
        first, now, rec.get("expires_at"),
        rec.get("created_at") or now, now,
    )) >= 0


def sync_add(memory_id: str, user_id: str, text: str,
             metadata: Optional[Dict[str, Any]] = None,
             infer: bool = False, run_id: Optional[str] = None) -> bool:
    """Write-path sync after a successful mem0 add (NON-FATAL).

    A records failure logs and returns False — the memory write itself
    already succeeded and is never rolled back or retried here.
    """
    if not memory_id or not user_id:
        return False
    return upsert_record({
        "memory_id": str(memory_id),
        "user_id": str(user_id),
        "text": text,
        "metadata": metadata,
        "infer": infer,
        "run_id": run_id,
    })


def touch(memory_id: str) -> bool:
    """Bump last_confirmed/updated_at after an in-place text refresh
    (the write-time dedupe/supersede path calls update_memory)."""
    if not memory_id:
        return False
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET last_confirmed = %s, updated_at = %s "
        f"WHERE memory_id = %s AND status = 'active'",
        (now, now, str(memory_id)),
    ) >= 0


def link_supersedes(memory_id: str, supersedes_id: str) -> bool:
    """Link a newer record to the one it supersedes (backfill / M2
    supersede-chain repair). Never mutates the supersedee's text."""
    if not memory_id or not supersedes_id or memory_id == supersedes_id:
        return False
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET supersedes_id = %s, updated_at = %s "
        f"WHERE memory_id = %s",
        (str(supersedes_id), now, str(memory_id)),
    ) >= 0


def mark_deleted(memory_id: str, text: Optional[str] = None,
                 user_id: Optional[str] = None) -> bool:
    """TOMBSTONE on forget: status='deleted' + (when the text is known)
    the sha256 text-hash in ``memory_tombstones`` so the M2 dreamer can
    never resurrect the fact. Non-fatal; returns False on failure."""
    if not memory_id:
        return False
    now = _now()
    ok = _run_write(
        f"UPDATE {_RECORDS_TABLE} SET status = 'deleted', updated_at = %s "
        f"WHERE memory_id = %s",
        (now, str(memory_id)),
    ) >= 0
    if text:
        _run_write(
            f"INSERT INTO {_TOMBSTONES_TABLE} (memory_id, user_id, text_hash, created_at) "
            f"VALUES (%s, %s, %s, %s) "
            f"ON DUPLICATE KEY UPDATE text_hash = VALUES(text_hash)",
            (str(memory_id), user_id, text_hash(text), now),
        )
    return ok


def mark_user_deleted(user_id: str) -> int:
    """Bulk-tombstone every active record for a user (delete_user_memories
    path). Text hashes are unavailable on this path (no per-fact text),
    so only the record status is tombstoned. Returns rows affected
    (-1 when the write did not happen)."""
    if not user_id:
        return -1
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET status = 'deleted', updated_at = %s "
        f"WHERE user_id = %s AND status <> 'deleted'",
        (now, str(user_id)),
    )


def mark_superseded(memory_id: str, superseded_by: str) -> bool:
    """M2 merge/repair: status='superseded' + link ``supersedes_id``.

    Used by the dreamer's dedupe MERGE execution and the weekly
    supersede-chain repair: the loser of a merge/repair is never
    silently dropped — its record keeps its row, marked superseded and
    linked to the keeper. Non-fatal; returns False on failure.
    """
    if not memory_id or not superseded_by or memory_id == superseded_by:
        return False
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET status = 'superseded', "
        f"supersedes_id = %s, updated_at = %s WHERE memory_id = %s",
        (str(superseded_by), now, str(memory_id)),
    ) >= 0


def bump_confidence(memory_id: str, confidence: float,
                    cap: float = 0.9) -> bool:
    """M2 Q7 lifecycle: rise an inferred record's confidence on
    re-confirmation (pattern recurred / user affirmed). The write is
    clamped to [0, cap] and never RAISES the record above the cap or
    above its current value + step (callers pass the target; this
    function only enforces the cap). Non-fatal.
    """
    if not memory_id:
        return False
    try:
        conf = float(confidence)
    except (TypeError, ValueError):
        return False
    conf = max(0.0, min(float(cap), conf))
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET confidence = %s, last_confirmed = %s, "
        f"updated_at = %s WHERE memory_id = %s AND status = 'active'",
        (conf, now, now, str(memory_id)),
    ) >= 0


def expire_record(memory_id: str, when: Optional[datetime] = None) -> bool:
    """M2 Q7 decay: status='expired' + ``expires_at`` for an inferred
    record unconfirmed past the expire window. A record-layer status
    write — the vector point stays (expiry is reversible via
    ``mark_active``). Stated records are never expired here (the
    caller filters origin='inferred'). Non-fatal.
    """
    if not memory_id:
        return False
    ts = (when or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M:%S")
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET status = 'expired', expires_at = %s, "
        f"updated_at = %s WHERE memory_id = %s AND status = 'active'",
        (ts, now, str(memory_id)),
    ) >= 0


def mark_active(memory_id: str) -> bool:
    """Revert hook: restore an expired/superseded record to active
    (the digest's revert path for decay expiries + supersede repairs).
    Non-fatal.
    """
    if not memory_id:
        return False
    now = _now()
    return _run_write(
        f"UPDATE {_RECORDS_TABLE} SET status = 'active', updated_at = %s "
        f"WHERE memory_id = %s",
        (now, str(memory_id)),
    ) >= 0


def fetch_records(user_id: str, status: Optional[str] = None,
                  origin: Optional[str] = None,
                  rtype: Optional[str] = None,
                  limit: int = 500) -> List[Dict[str, Any]]:
    """Read records for the M2 write passes (decay, re-confirmation,
    episodic idempotency). Returns [] on any DB error (degraded —
    callers treat an empty list as 'nothing to do').
    """
    global _DB_AVAILABLE
    _maybe_reprobe()
    if not _DB_AVAILABLE or not user_id:
        return []
    sql = (
        f"SELECT memory_id, user_id, type, scope_tag, origin, confidence, "
        f"importance, status, supersedes_id, evidence_count, evidence_refs, "
        f"first_observed, last_confirmed, expires_at, created_at, updated_at "
        f"FROM {_RECORDS_TABLE} WHERE user_id = %s"
    )
    params: List[Any] = [str(user_id)]
    if status:
        sql += " AND status = %s"
        params.append(str(status))
    if origin:
        sql += " AND origin = %s"
        params.append(str(origin))
    if rtype:
        sql += " AND type = %s"
        params.append(str(rtype))
    sql += " ORDER BY updated_at DESC LIMIT %s"
    params.append(int(limit))
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(sql, tuple(params))
                    cols = [d[0] for d in (cur.description or [])]
                    raw = cur.fetchall() or []
            finally:
                conn.close()
        rows: List[Dict[str, Any]] = []
        for r in raw:
            row = dict(r) if isinstance(r, dict) else dict(zip(cols, r))
            refs = row.get("evidence_refs")
            if isinstance(refs, str):
                try:
                    row["evidence_refs"] = json.loads(refs)
                except ValueError:
                    row["evidence_refs"] = []
            rows.append(row)
        return rows
    except Exception as exc:  # noqa: BLE001 - degraded, never fatal
        _DB_AVAILABLE = False
        logger.warning("fetch_records failed (non-fatal): %s — fix: "
                       "non-fatal; check the records DB is reachable", exc)
        return []


def fetch_record(memory_id: str) -> Optional[Dict[str, Any]]:
    """Fetch ONE record row by primary key (M6 / G9 explain + correct).

    Returns the row dict (``evidence_refs`` parsed to a list) or None
    when the row is missing / the index is degraded (callers treat None
    as "not found" — fail-closed for ownership checks).
    """
    global _DB_AVAILABLE
    _maybe_reprobe()
    if not _DB_AVAILABLE or not memory_id:
        return None
    sql = (
        f"SELECT memory_id, user_id, type, scope_tag, origin, confidence, "
        f"importance, status, supersedes_id, evidence_count, evidence_refs, "
        f"first_observed, last_confirmed, expires_at, created_at, updated_at "
        f"FROM {_RECORDS_TABLE} WHERE memory_id = %s LIMIT 1"
    )
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(sql, (str(memory_id),))
                    cols = [d[0] for d in (cur.description or [])]
                    raw = cur.fetchone()
            finally:
                conn.close()
        if not raw:
            return None
        row = dict(raw) if isinstance(raw, dict) else dict(zip(cols, raw))
        refs = row.get("evidence_refs")
        if isinstance(refs, str):
            try:
                row["evidence_refs"] = json.loads(refs)
            except ValueError:
                row["evidence_refs"] = []
        return row
    except Exception as exc:  # noqa: BLE001 - degraded, never fatal
        _DB_AVAILABLE = False
        logger.warning("fetch_record failed (non-fatal): %s — fix: "
                       "non-fatal; check the records DB is reachable", exc)
        return None


def is_tombstoned(text: str) -> bool:
    """True when the fact's text-hash was forgotten (M2 dreamer gate:
    never write a fact matching a tombstone). Fail-CLOSED on DB error:
    an unreachable index must not silently allow a resurrection — the
    caller treats an error as 'tombstoned' (skip the write)."""
    global _DB_AVAILABLE
    h = text_hash(text)
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        return True  # fail-closed for the resurrection guard
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT 1 FROM {_TOMBSTONES_TABLE} "
                        f"WHERE text_hash = %s LIMIT 1", (h,),
                    )
                    row = cur.fetchone()
            finally:
                conn.close()
        return row is not None
    except Exception as exc:  # noqa: BLE001 - fail-closed
        _DB_AVAILABLE = False
        logger.warning("tombstone check failed (fail-closed): %s", exc)
        return True


def record_counts() -> Dict[str, int]:
    """Per-(user_id, status) record counts — the M1 gate reconciliation
    input. Returns {} when the index is unavailable (degraded)."""
    global _DB_AVAILABLE
    _maybe_reprobe()
    if not _DB_AVAILABLE:
        return {}
    try:
        with _DB_LOCK:
            conn = _db_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT user_id, status, COUNT(*) FROM "
                        f"{_RECORDS_TABLE} GROUP BY user_id, status"
                    )
                    rows = cur.fetchall() or []
            finally:
                conn.close()
        out: Dict[str, int] = {}
        for user_id, status, cnt in rows:
            out[f"{user_id}/{status}"] = int(cnt)
        return out
    except Exception as exc:  # noqa: BLE001 - degraded
        _DB_AVAILABLE = False
        logger.warning("record_counts failed (non-fatal): %s — fix: "
                       "non-fatal; check the records DB is reachable", exc)
        return {}


def reset_latch() -> None:
    """Test hook: clear the degraded latch + reprobe timestamp."""
    global _DB_AVAILABLE, _last_reprobe_at
    with _DB_LOCK:
        _DB_AVAILABLE = False
        _last_reprobe_at = 0.0