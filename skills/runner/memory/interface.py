"""The ONLY public surface other code calls for long-term memory.

Every function is NON-FATAL: on error, timeout, or when disabled by config
it logs and returns a safe/degraded result (empty list / False / 0) instead
of raising into the chat path. This is the graceful-degradation
non-negotiable: memory must never take the assistant down.

Functions:
    search_memory(user_id, query, top_k=None) -> list[dict]
    learn_from_turn(user_id, messages, source="chat", agent_id=None, run_id=None)
        -> list[str]
    list_memories(user_id, limit=20) -> list[dict]
    update_memory(memory_id, text) -> bool
    delete_memory(memory_id) -> bool
    delete_user_memories(user_id) -> int
    is_healthy() -> bool

Search hits are dicts: ``{id, text, score, source, metadata, created_at,
updated_at, raw_score, rank_score}`` where ``source`` is the scope label —
``"private"`` or a shared-space name (``"household"``, ``"public"``, …;
Phase 3 spaces), ``score`` is the raw cosine similarity, and
``rank_score`` = raw score x recency boost x importance boost
(memory_todo 3a/3e) — the value hits are ranked by.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import context as _context
from . import policy as _policy
from . import metrics as _metrics
from . import records as _records
from . import spaces as _spaces
from . import consent as _consent
from .client import MemoryClient, MemoryTimeout
from .config import MemoryConfig, load_config

logger = logging.getLogger("memory.interface")

# ── Singleton plumbing ────────────────────────────────────────────────
_cfg: Optional[MemoryConfig] = None
_client: Optional[MemoryClient] = None
_spaces_cache: Optional[Dict[str, _spaces.SpaceSpec]] = None
_lock = threading.Lock()

# ── Search status side-channel (cold-start / degradation flag) ────────
# ``search_memory`` keeps returning a plain list (non-breaking for the
# chat path), but every call updates ``LAST_SEARCH`` so the REST/MCP
# surfaces can surface a "degraded — retry" signal. This matters most
# for COLD START: the first search after process start can hit the
# retrieval timeout while Qdrant/embedding init runs, and an empty
# result then means "transient — retry once", not "no memories".
LAST_SEARCH: Dict[str, Any] = {"degraded": False, "reason": "", "retry": False}
_first_search_done = False


def _get_config() -> MemoryConfig:
    global _cfg
    if _cfg is None:
        with _lock:
            if _cfg is None:
                _cfg = load_config()
    return _cfg


def _get_client() -> MemoryClient:
    global _client
    if _client is None:
        # Resolve the config OUTSIDE the lock: _get_config() acquires the
        # same non-reentrant _lock, so calling it from inside `with _lock:`
        # self-deadlocks the first caller in a process (e.g. is_healthy()
        # before any search/learn ran). Config load is pure/idempotent, so
        # concurrent double-compute is harmless.
        cfg = _get_config()
        with _lock:
            if _client is None:
                _client = MemoryClient(cfg)
    return _client


def _reset_singleton() -> None:
    """Test hook: drop the cached config + client + spaces."""
    global _cfg, _client, _first_search_done, _spaces_cache
    with _lock:
        if _client is not None:
            _client.reset()
        _cfg = None
        _client = None
        _first_search_done = False
        _spaces_cache = None


def _get_spaces() -> Dict[str, _spaces.SpaceSpec]:
    """Cached MEMORY_SPACES_JSON parse (Phase 3 spaces).

    Cached like _cfg so a broken/renamed env blob is a startup decision,
    not a per-search surprise; _reset_singleton (test hook) drops it.
    """
    global _spaces_cache
    if _spaces_cache is None:
        with _lock:
            if _spaces_cache is None:
                _spaces_cache = _spaces.load_spaces(
                    household_enabled=_get_config().household_enabled)
    return _spaces_cache


def _valid_user(user_id: Optional[str]) -> bool:
    """Reject empty/unknown principals (no retrieval or writeback for them)."""
    if not user_id:
        return False
    u = str(user_id).strip().lower()
    return u not in ("", "unknown", "service")


# ── Response-shape helpers (mem0 2.x varies these) ───────────────────
def _as_list(res: Any) -> List[dict]:
    if isinstance(res, dict):
        return res.get("results", res.get("memories", [])) or []
    if isinstance(res, list):
        return res
    return []


def _hit_text(hit: dict) -> str:
    return str(hit.get("memory", hit.get("text", "")) or "")


def _normalize_hit(hit: dict, source: str) -> Dict[str, Any]:
    return {
        "id": hit.get("id"),
        "text": _hit_text(hit),
        "score": float(hit.get("score", 0.0) or 0.0),
        "source": source,
        "metadata": hit.get("metadata", {}) or {},
        # mem0 2.0.19 get_all hits carry created_at/updated_at at the TOP
        # LEVEL (not in metadata) — carry them through so callers (sweep
        # lookback, introspection) can filter by age.
        "created_at": hit.get("created_at"),
        "updated_at": hit.get("updated_at"),
    }


def _extract_ids(res: Any) -> List[str]:
    """Best-effort extraction of newly-added memory IDs from an add() result."""
    ids: List[str] = []
    for item in _as_list(res):
        mid = item.get("id")
        if mid:
            ids.append(str(mid))
    return ids


def _extract_facts(res: Any) -> List[tuple]:
    """Best-effort (id, text) pairs from an add() result.

    mem0 2.x result items carry the stored fact under ``memory`` (or
    ``text``); the truncation guard (proposal memory-fact-truncation-
    guard) needs the TEXT, not just the id. Items without recoverable
    text are skipped (the id still counts as stored).
    """
    out: List[tuple] = []
    for item in _as_list(res):
        mid = item.get("id")
        text = item.get("memory") or item.get("text") or ""
        if mid:
            out.append((str(mid), str(text)))
    return out


def _guard_truncated_facts(
    facts: List[tuple],
    user_id: str,
    source: str,
    run_id: Optional[str],
) -> None:
    """Fix up facts that were hard-cut mid-clause at write time.

    Proposal memory-fact-truncation-guard (2026-12-10): when a composed
    fact exceeds what the extraction produced intact (LLM max_tokens cut,
    upstream cap), the stored text ends mid-sentence. For each stored fact
    that ``policy.looks_truncated`` flags, trim back to the last
    sentence/clause boundary, append the ``[truncated]`` marker, refresh
    the entry in place, and log a warning naming the fact id and the
    dropped length. The source reference for recovery is the fact's
    existing provenance metadata (``source`` / ``turn_id`` — stored on
    every write since Phase 5). Best-effort: any error degrades silently
    (a failed fix-up must never fail the write that produced the fact).
    """
    for mid, text in facts:
        try:
            if not text or not _policy.looks_truncated(text):
                continue
            trimmed = _policy.trim_at_boundary(text)
            dropped = len(text.rstrip()) - len(trimmed.rstrip(" [truncated]"))
            if update_memory(mid, trimmed):
                logger.warning(
                    "memory write truncation guard: fact %s for %s was cut "
                    "mid-clause (source=%s, run_id=%s); trimmed %d char(s) "
                    "at a clause boundary and marked [truncated] — full text "
                    "recoverable from the source reference",
                    mid, user_id, source, run_id or "-", max(dropped, 0),
                )
                _metrics.get_metrics().record_error("writeback-truncated")
            else:
                logger.warning(
                    "memory write truncation guard: fact %s for %s cut "
                    "mid-clause but the in-place trim failed — left as-is",
                    mid, user_id,
                )
        except Exception as e:  # noqa: BLE001 - never fail the write
            logger.warning(
                "memory write truncation guard error for %s: %s", mid, e
            )


def _parse_ts(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp (mem0 format). ``None`` on failure."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _rank_score(hit: dict, cfg: MemoryConfig, now: Optional[datetime] = None) -> float:
    """Rank score = raw score x recency boost x importance boost (3a/3e).

    The relevance gate (``cfg.score_threshold``) is applied to the RAW
    score before this runs, so a boost can only reorder hits that already
    cleared the gate — it can never admit an irrelevant fact.

    - recency: ``1 + (max-1) * 0.5**(age_days / half_life)`` on
      ``updated_at`` (fallback ``created_at``). A just-updated fact gets
      the full boost; it decays to half at one half-life, so volatile
      topics (medical status, appointments) outrank months-old
      equivalents while stable facts are barely affected.
    - importance: flat multiplier for ``importance=high`` facts.
    """
    score = float(hit.get("score", 0.0) or 0.0)
    if score <= 0.0:
        return score
    boosted = score
    if cfg.recency_boost_max > 1.0:
        ts = _parse_ts(hit.get("updated_at")) or _parse_ts(hit.get("created_at"))
        if ts is not None:
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            now = now or datetime.now(timezone.utc)
            age_days = max(0.0, (now - ts).total_seconds() / 86400.0)
            half = cfg.recency_half_life_days if cfg.recency_half_life_days > 0 else 30.0
            boosted *= 1.0 + (cfg.recency_boost_max - 1.0) * (0.5 ** (age_days / half))
    if (hit.get("metadata") or {}).get("importance") == "high":
        if cfg.importance_boost > 1.0:
            boosted *= cfg.importance_boost
    return boosted


# ── Multi-query retrieval (memory_todo 3b) ────────────────────────────
# Sentence-initial / function words that must not be treated as entities.
_SUBQUERY_STOPWORDS = frozenset({
    "the", "a", "an", "what", "when", "where", "which", "who", "whom",
    "why", "how", "did", "does", "do", "is", "are", "was", "were", "have",
    "has", "had", "i", "you", "he", "she", "it", "we", "they", "my",
    "your", "his", "her", "its", "our", "their", "this", "that", "these",
    "those", "there", "here", "and", "or", "but", "if", "then", "than",
    "so", "not", "no", "yes", "please", "can", "could", "would",
    "should", "will", "about", "for", "with", "from", "to", "of", "in",
    "on", "at", "by",
})


def _derive_subqueries(query: str, max_total: int) -> List[str]:
    """Heuristic subqueries for multi-query retrieval (memory_todo 3b).

    Deterministic, no LLM call: extracts quoted phrases ("..." / '...')
    and capitalized entity sequences (2+ consecutive capitalized words,
    or a single capitalized word of length >= 4). Returns up to
    ``max_total - 1`` subqueries, each distinct from the original query
    (case-insensitive) and from each other, at most 5 words each.
    ``[]`` when the query has fewer than 3 words (short queries don't
    benefit) or nothing qualifies.
    """
    max_total = max(2, int(max_total))
    q = (query or "").strip()
    words = q.split()
    if len(words) < 3:
        return []
    candidates: List[str] = []
    # 1) Quoted phrases.
    for m in re.finditer(r'"([^"\n]{3,60})"|\'([^\'\n]{3,60})\'', q):
        phrase = (m.group(1) or m.group(2) or "").strip()
        if phrase:
            candidates.append(phrase)
    # 2) Capitalized entity sequences.
    caps = [
        i for i, w in enumerate(words)
        if len(w) >= 3 and w[0].isupper()
        and w.lower() not in _SUBQUERY_STOPWORDS
    ]
    i = 0
    while i < len(caps):
        j = i
        while j + 1 < len(caps) and caps[j + 1] == caps[j] + 1:
            j += 1
        span = caps[i:j + 1]
        if len(span) >= 2:
            candidates.append(" ".join(words[k] for k in span))
        elif len(words[span[0]]) >= 4:
            candidates.append(words[span[0]])
        i = j + 1
    # Dedup (case-insensitive), drop the original query, cap at max_total-1.
    out: List[str] = []
    seen = {q.lower()}
    for c in candidates:
        key = c.lower()
        if key in seen or len(c.split()) > 5:
            continue
        seen.add(key)
        out.append(c)
        if len(out) >= max_total - 1:
            break
    return out


def _merge_rrf(per_query_hits: List[List[dict]], k: int = 60) -> List[dict]:
    """Reciprocal rank fusion over multiple ranked hit lists (memory_todo 3b).

    ``score`` on merged hits = the BEST raw cosine seen for that id across
    queries (so the relevance gate + score semantics stay comparable);
    ranking uses the RRF score, which is robust to a fact scoring mid on
    several differently-phrased queries. Ties break on raw score.
    """
    rrf: Dict[str, float] = {}
    best: Dict[str, dict] = {}
    for ranked in per_query_hits:
        for rank, h in enumerate(ranked, start=1):
            mid = h.get("id")
            if not mid:
                continue
            rrf[mid] = rrf.get(mid, 0.0) + 1.0 / (k + rank)
            cur = best.get(mid)
            if cur is None or float(h.get("score", 0.0) or 0.0) > \
                    float(cur.get("score", 0.0) or 0.0):
                best[mid] = h
    merged = [dict(h) for h in best.values()]
    for h in merged:
        h["rrf_score"] = rrf[h["id"]]
    merged.sort(key=lambda h: (h["rrf_score"], h.get("score", 0.0)),
                reverse=True)
    return merged


def _search_scopes(
    client: MemoryClient,
    cfg: MemoryConfig,
    scopes: List[tuple],
    queries: List[str],
    k: int,
    threshold: float,
) -> tuple:
    """Run all (query, scope) mem0 searches concurrently (memory_todo 3b).

    ``scopes`` is the caller's resolved scope list (Phase 3 spaces):
    ``[(scope_label, user_id), ...]`` — private first, then each readable
    shared space (household/public/...). Each op carries the retrieval
    timeout (``cfg.timeout_s``); the total wait is capped at 2x that (the
    client pool has enough workers that wall time is ~one op, not the sum
    — the pre-3b single-query path also ran 2 ops, sequentially). Returns
    ``(per_query_hits, degraded, reason)`` where ``per_query_hits[i]`` is
    the scope-merged, deduped, threshold-gated hit list for ``queries[i]``.
    ``reason`` is ``"timeout"`` or ``"error"`` when degraded ("" when
    healthy) so the caller can surface a retry hint. Any op failure
    degrades (empty list for that query/scope) — never raises into the
    chat path.
    """
    futures = []
    for qi, q in enumerate(queries):
        for scope_name, uid in scopes:
            def _op(q=q, uid=uid):
                return client._ensure_client().search(
                    q, filters={"user_id": uid}, top_k=k
                )
            futures.append((client._pool.submit(_op), qi, scope_name))

    per_query: List[List[dict]] = [[] for _ in queries]
    seen: List[set] = [set() for _ in queries]
    degraded = False
    reason = ""
    budget_end = time.monotonic() + 2.0 * cfg.timeout_s
    for fut, qi, scope_name in futures:
        remaining = max(0.05, budget_end - time.monotonic())
        try:
            raw = fut.result(timeout=remaining)
        except Exception as e:  # noqa: BLE001 - degrade
            logger.warning("memory search (%s, query %d) failed: %s — fix: "
                           "check Qdrant/DB reachability (docker logs skill-runner)",
                           scope_name, qi, e)
            degraded = True
            if not reason:
                # TimeoutError (built-in) covers
                # concurrent.futures.TimeoutError (budget exhausted);
                # MemoryTimeout is the per-op timeout. Both have empty
                # str(), so classify by type, not message.
                reason = ("timeout"
                          if isinstance(e, (TimeoutError, MemoryTimeout))
                          else "error")
            _metrics.get_metrics().record_error("search")
            continue
        for h in _as_list(raw):
            nh = _normalize_hit(h, scope_name)
            if nh["id"] not in seen[qi] and nh["score"] >= threshold:
                seen[qi].add(nh["id"])
                per_query[qi].append(nh)
    return per_query, degraded, reason


# ── Write-time dedupe/supersede (harness_reflection lessons) ─────────
def _scored_hit(sp: Any) -> Dict[str, Any]:
    """Normalize a raw Qdrant ``ScoredPoint`` (mem0 ``vector_store.search``).

    The ``score`` here is the RAW cosine similarity — unlike mem0 2.x
    ``Memory.search``, which returns a fused hybrid score (semantic + BM25
    + entity boost, divided by the max possible) that is NOT on the cosine
    scale. The dedupe threshold is defined on raw cosine, so the dedupe
    search runs the semantic stage directly.
    """
    payload = sp.payload or {}
    return {
        "id": str(sp.id),
        "text": str(payload.get("data", "") or ""),
        "score": float(sp.score or 0.0),
        "source": "private",  # label unused by the caller
        "metadata": {},
        "created_at": payload.get("created_at"),
        "updated_at": payload.get("updated_at"),
    }


# ── Wording-arm topicality floor (write-time supersede) ─────────────
# Proposal tier2-dedupe-wording-arm-floor-chuck-20261213 (accepted
# 2026-12-15, implement SECOND after the recent_activity fact lifecycle):
# the explicit-supersede-wording arm of policy.is_supersede fires on ONE
# phrase ("...supersedes the earlier...") with no object requirement —
# unbounded, a supersede-worded write could refresh a topically UNRELATED
# fact (the same root cause as the 2,038-finding detector artifact, fixed
# detector-side in 4065937 with stem_similarity_floor=0.5). Mirror that
# floor HERE at the call site: a WORDING-arm supersede requires token
# overlap (Jaccard) between the new text and the hit >= the floor. The
# lesson-stem arm (textually identical stems) is topical by construction
# and stays ungated. The gate can only SUPPRESS a refresh (the write
# falls back to a plain insert — the pre-floor behavior for unrelated
# pairs); policy.is_supersede itself stays pure (the dreamer detector
# applies its own floor externally).
SUPERSEDE_WORDING_FLOOR_ENV = "MEMORY_DEDUPE_WORDING_FLOOR"
SUPERSEDE_WORDING_FLOOR_DEFAULT = 0.5


def _token_set(text: str) -> set:
    """Content token set for the wording-arm overlap check — mirrors
    ``dreaming._token_set`` (same normalization, same floor semantics)."""
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 2}


def _supersede_wording_floor() -> float:
    """MEMORY_DEDUPE_WORDING_FLOOR (default 0.5; invalid -> default)."""
    try:
        return float(os.environ.get(SUPERSEDE_WORDING_FLOOR_ENV, ""))
    except (TypeError, ValueError):
        return SUPERSEDE_WORDING_FLOOR_DEFAULT


def _lesson_stem_arm(new_text: str, existing_text: str) -> bool:
    """True when the SAME-LESSON-STEM arm of policy.is_supersede matches
    (both texts carry a ``Lesson (date):`` prefix and the date-stripped
    stems are textually the same, case/whitespace normalized)."""
    if not (_policy.lesson_date(new_text) and _policy.lesson_date(existing_text)):
        return False

    def _norm(stem: str) -> str:
        return re.sub(r"\s+", " ", _policy.lesson_stem(stem).lower()).strip()

    return _norm(new_text) == _norm(existing_text)


def _supersede_topical(new_text: str, existing_text: str) -> bool:
    """Topicality gate for a write-time supersede refresh.

    Stem-arm matches pass unconditionally (identical stems ARE the topic).
    Wording-arm matches require Jaccard token overlap between the new text
    and the existing text >= the floor (default 0.5, env-tunable via
    MEMORY_DEDUPE_WORDING_FLOOR). Empty token sets score 0.0 (suppress —
    a false-negative supersede falls back to a plain insert, which the
    dreamer dedupe pass still detects/flags).
    """
    if _lesson_stem_arm(new_text, existing_text):
        return True
    a, b = _token_set(new_text), _token_set(existing_text)
    if not a or not b:
        return False
    return (len(a & b) / float(len(a | b))) >= _supersede_wording_floor()


def _dedupe_find(
    client: MemoryClient,
    cfg: MemoryConfig,
    user_id: str,
    query: str,
    new_text: str,
) -> tuple:
    """Find the existing memory that ``new_text`` should REFRESH instead
    of duplicating (write-time dedupe/supersede).

    Searches ONLY the write scope (``user_id`` — private or household;
    never the merged chat view, so a private write can never refresh a
    household fact and vice versa) with the dedupe query — the lesson
    stem, date prefix stripped (policy.lesson_stem) — using the RAW
    cosine score (mem0's semantic stage: embed the query, query the
    vector store directly; mem0 2.x ``Memory.search`` returns a fused
    hybrid score, not the cosine the threshold is defined on). Returns
    ``(hit, kind)`` for the best qualifying hit, where ``kind`` is
    ``"near-duplicate"`` (raw cosine >= ``cfg.dedupe_threshold`` — the
    strict gate) or ``"supersede"`` (policy.is_supersede: same lesson
    stem / explicit supersede wording, clearing the relevance floor
    ``cfg.score_threshold`` — with the wording arm additionally gated on
    token overlap >= MEMORY_DEDUPE_WORDING_FLOOR, default 0.5; see
    SUPERSEDE_WORDING_FLOOR_ENV). ``(None, None)`` when nothing qualifies —
    or on ANY error (the caller then degrades to a plain insert; memory
    must never take the writer down).
    """
    if not cfg.retrieval_allowed or not query:
        return None, None
    floor = cfg.score_threshold or 0.0

    def _op():
        mem = client._ensure_client()
        qvec = mem.embedding_model.embed(query, "search")
        return mem.vector_store.search(
            query, qvec, top_k=5, filters={"user_id": user_id}
        )

    try:
        raw = client._with_timeout(_op, timeout_s=cfg.timeout_s)
    except Exception as e:  # noqa: BLE001 - degrade to plain insert
        logger.info(
            "memory dedupe search failed for %s (degrading to insert): %s",
            user_id, e,
        )
        return None, None

    best: Optional[dict] = None
    best_kind = ""
    for sp in _as_list(raw):
        nh = _scored_hit(sp)
        if not nh["id"] or nh["score"] < floor:
            continue
        if nh["score"] >= cfg.dedupe_threshold:
            kind = "near-duplicate"
        elif _policy.is_supersede(new_text, nh["text"]):
            if not _supersede_topical(new_text, nh["text"]):
                # Wording arm WITHOUT topical overlap — the artifact class
                # the detector floor (4065937) killed. At write time the
                # refresh is SUPPRESSED (plain insert); a genuine
                # low-overlap supersede is still detected/flagged by the
                # dreamer dedupe pass.
                if cfg.debug_logging:
                    logger.debug(
                        "dedupe supersede suppressed for %s: wording arm "
                        "without token overlap >= %.2f (hit %s)",
                        user_id, _supersede_wording_floor(), nh["id"],
                    )
                continue
            kind = "supersede"
        else:
            continue
        if best is None or nh["score"] > best["score"]:
            best, best_kind = nh, kind
    return (best, best_kind) if best is not None else (None, None)


def _snapshot_key_find(
    client: MemoryClient,
    cfg: MemoryConfig,
    user_id: str,
    fact_text: str,
) -> Optional[dict]:
    """Find an existing fact that ``fact_text`` RESTATES without detail.

    Proposal memory-snapshot-dedupe-key (2026-12-10): scheduled snapshots
    re-state the same closed-out event nightly with wording drift that
    defeats text-similarity dedupe. Search the write scope (raw cosine,
    same mechanism as ``_dedupe_find`` but WITHOUT the threshold gate —
    the event key is the gate), then keep the best candidate whose event
    key matches and that adds no new detail (``policy.
    snapshot_is_restatement``). Returns the hit dict or ``None`` (also on
    any error — the caller degrades to a plain insert).
    """
    if not cfg.retrieval_allowed or not fact_text:
        return None
    query = _policy.lesson_stem(fact_text) or fact_text

    def _op():
        mem = client._ensure_client()
        qvec = mem.embedding_model.embed(query, "search")
        return mem.vector_store.search(
            query, qvec, top_k=5, filters={"user_id": user_id}
        )

    try:
        raw = client._with_timeout(_op, timeout_s=cfg.timeout_s)
    except Exception as e:  # noqa: BLE001 - degrade to plain insert
        logger.info(
            "memory snapshot-key search failed for %s (degrading to insert): %s",
            user_id, e,
        )
        return None

    best: Optional[dict] = None
    for sp in _as_list(raw):
        nh = _scored_hit(sp)
        if not nh["id"] or not nh["text"]:
            continue
        if _policy.snapshot_is_restatement(fact_text, nh["text"]):
            if best is None or nh["score"] > best["score"]:
                best = nh
    return best


# ── Public API ────────────────────────────────────────────────────────
def search_memory(
    user_id: str,
    query: str,
    top_k: Optional[int] = None,
) -> List[dict]:
    """Search the caller's private + readable shared spaces for ``query``.

    Phase 3 (guest-access plan): the scope set is the caller's RESOLVED
    spaces — private (always) + every shared space whose read ACL matches
    (defaults: household for family, public for everyone; guests get
    private + public, never household). Shared-space hits are then
    audience-filtered (design item 6): ``audience: guest`` facts return
    ONLY to guest/admin identities, ``audience: all`` to everyone; the
    chuck key resolves to ALL audiences (rev 2 item 6). A caller's own
    private scope is exempt (own notes are never hidden from their
    author).

    Returns a list of normalized hits (merged, deduped, ranked by
    ``rank_score`` desc, truncated to ``top_k``). Hits scoring below
    ``cfg.score_threshold`` are dropped (conservative relevance gate —
    an unrelated memory is worse than none). Each hit carries both
    ``score`` (raw cosine) and ``rank_score`` (raw x recency x importance
    boosts — memory_todo 3a/3e). Returns ``[]`` on error, timeout, or
    when retrieval is disabled / the user is unknown.

    Multi-query (memory_todo 3b, ``cfg.multiquery_enabled``): heuristic
    subqueries (quoted phrases / capitalized entities) are searched in
    parallel with the original and merged with reciprocal rank fusion —
    catches facts phrased differently. Each query is still threshold-gated
    on its own raw scores.

    Side-channel: every call updates the module-level ``LAST_SEARCH``
    dict (``{degraded, reason, retry}``) so the REST/MCP surfaces can
    tell a TRANSIENT empty (cold-start timeout — retry once) from a real
    "no memories". The return value stays a plain list.
    """
    global _first_search_done
    cfg = _get_config()
    # Reset the status side-channel for this call — the early returns
    # below leave it clean, so a stale degraded flag from a previous
    # request can never leak into the next REST/MCP response.
    LAST_SEARCH.update(degraded=False, reason="", retry=False)
    if not cfg.retrieval_allowed:
        return []
    if not _valid_user(user_id) or not query or not str(query).strip():
        return []

    k = top_k or cfg.top_k
    threshold = cfg.score_threshold or 0.0
    client = _get_client()
    degraded = False
    t0 = time.monotonic()

    # Phase 3 spaces: resolve the caller's scope set (private + readable
    # shared spaces). household keeps the legacy backing namespace via
    # space_scope_uid (no data move); other spaces are named scopes.
    spaces_cfg = _get_spaces()
    resolved = _spaces.resolve_spaces(user_id, spaces=spaces_cfg)
    scopes: List[tuple] = [("private", user_id)]
    scopes += [
        (name, _spaces.space_scope_uid(name, cfg.household_user_id))
        for name in resolved.readable
    ]

    # Multi-query (3b): original + up to cfg.multiquery_max - 1 heuristic
    # subqueries. Short / entity-free queries keep the single-query path.
    queries = [query]
    if cfg.multiquery_enabled:
        subs = _derive_subqueries(query, cfg.multiquery_max)
        if subs:
            queries = [query] + subs

    per_query, degraded, reason = _search_scopes(
        client, cfg, scopes, queries, k, threshold
    )
    hits = per_query[0] if len(queries) == 1 else _merge_rrf(per_query)

    # Audience filter (design item 6): shared-space hits are filtered by
    # the caller's visible audiences (guest facts only for guest/admin
    # identities; chuck sees everything). Private hits are exempt.
    visible = _spaces.visible_audiences(user_id)
    hits = [
        h for h in hits
        if h["source"] == "private"
        or _spaces.fact_audience(h.get("metadata")) in visible
    ]

    # Standing-consent enforcement (TODO 2): fail-closed filter — medical
    # records are never surfaced without a satisfied standing rule,
    # household requires the household rule, and personal scope is
    # enrollment-checked when the identity map is configured.
    n_before = len(hits)
    hits = _consent.enforce_hits(hits, user_id)
    if len(hits) < n_before and cfg.debug_logging:
        logger.info(
            "search_memory consent filter withheld %d hit(s) for %s",
            n_before - len(hits), user_id,
        )

    # Status side-channel: surface degradation (esp. cold start) so
    # REST/MCP clients can retry once instead of concluding "no
    # memories". One retry is cheap; the reason string carries the
    # detail (cold_start vs timeout vs error).
    if degraded:
        if not _first_search_done and reason == "timeout":
            reason = ("cold_start: first search after process start "
                      "(Qdrant/embedding init) — retry once")
        LAST_SEARCH.update(degraded=True, reason=reason, retry=True)
    _first_search_done = True

    # Ranking (3a/3e): keep the raw score for transparency, rank by the
    # boosted score. The threshold gate above already ran on raw scores, so
    # the boosts only reorder relevant hits — never admit new ones.
    for h in hits:
        h["raw_score"] = h["score"]
        h["rank_score"] = _rank_score(h, cfg)
    hits.sort(key=lambda h: h["rank_score"], reverse=True)
    result = hits[:k]
    _metrics.get_metrics().record_search(
        "degraded" if degraded else "ok",
        time.monotonic() - t0,
        len(result),
    )
    return result


def _tierlog_record(user_id: str, ids: List[Any], source: Optional[str],
                    agent_id: Optional[str], scope: str, operation: str,
                    extra_evidence: Optional[List[str]] = None,
                    shared: bool = False) -> None:
    """P1-4 uniform tier log for one memory write (best-effort, never fatal).

    Tier: household/shared writes are Tier-C operations (explicit human
    statements — the human IS the approval; logged for audit); personal
    writes are Tier A (automatic: reversible, own-data, provenance-
    carrying). Evidence = the new memory ids + any caller-supplied refs
    (e.g. the harness_reflection evidence_refs behind a supersedure).
    """
    try:
        from . import tierlog as _tierlog
        ev = [f"memory:{i}" for i in (ids or []) if str(i or "").strip()]
        ev += [str(e) for e in (extra_evidence or []) if str(e or "").strip()]
        _tierlog.record(
            user_id, _tierlog.SURFACE_MEMORY, operation,
            tier=_tierlog.TIER_C if shared else _tierlog.TIER_A,
            evidence=ev[:_tierlog.MAX_EVIDENCE],
            revert=("review + correct/delete: weekly memory_review digest "
                    "(ids listed)"),
            source=source or "", agent=agent_id or "", scope=scope or "",
        )
    except Exception as exc:  # noqa: BLE001 - audit log never breaks writes
        logger.warning("tier log record failed (non-fatal): %s — fix: "
                       "non-fatal; check the tierlog table/DB is reachable",
                       exc)


def learn_from_turn(
    user_id: str,
    messages: List[dict],
    source: str = "chat",
    agent_id: Optional[str] = None,
    run_id: Optional[str] = None,
    importance: str = "normal",
    confidence: str = "normal",
    infer: bool = True,
    prompt: Optional[str] = None,
    household: bool = False,
    space: Optional[str] = None,
    audience: Optional[str] = None,
    tier_evidence: Optional[List[str]] = None,
) -> List[str]:
    """Extract + store durable facts from a conversation turn.

    Runs the policy pre-filter (strip system/tool content, reject
    secret-like content) then calls mem0 ``add``. Returns the list of newly
    added memory IDs (best-effort; may be ``[]`` even on success if mem0's
    response shape omits IDs). Returns ``[]`` on error, timeout, or when
    writeback is disabled / the user is unknown / the turn is not storeable.

    Phase 5 (PDF §6): provenance metadata on every stored fact —
    ``source`` (chat / direct_user / ...), ``importance`` (normal / high),
    ``confidence`` (normal / high — direct user statements are highest
    trust), ``agent``, ``turn_id``.

    NOTE: mem0 2.0.19 strips the identity keys (user_id/agent_id/run_id/
    actor_id) from ``metadata`` and treats top-level agent_id/run_id kwargs
    as *scope* keys (which would also scope mem0's internal dedup search
    per-turn, breaking cross-turn dedup). Provenance is therefore stored
    under the free-form keys ``agent`` / ``turn_id``.

    ``household=True`` writes to the shared family scope
    (``cfg.household_user_id``) instead of the caller's private scope —
    legacy Phase 3 spelling of ``space="household"``. ``space=<name>``
    writes to that named shared space (Phase 3 spaces): the write is
    REFUSED (``[]`` + log) unless the caller's resolved spaces grant it
    write access — guests write private only under the defaults.

    ``audience`` (Phase 3 design item 6) tags the fact for search-time
    filtering: ``family`` (default) | ``guest`` | ``all``. An invalid
    value REFUSES the write (a mis-tagged guest fact leaking to family
    sessions is worse than a lost write).

    ``tier_evidence`` (P1-4 autonomy ladder) carries the caller's evidence
    refs (e.g. harness_reflection's ``evidence_refs`` behind a supersedure)
    into the uniform Tier A/B audit log (``memory/tierlog.py``). Ids/refs
    only — never fact text.

    Write-time dedupe/supersede (harness_reflection only): for
    ``source="harness_reflection"`` deterministic single-fact writes
    (``infer=False``, one user message), the write scope is searched
    first with the lesson stem (date prefix stripped). A hit at/above
    ``cfg.dedupe_threshold`` (MEMORY_DEDUPE_THRESHOLD, default 0.85 raw
    cosine) — or a same-stem / explicit-supersede match
    (``policy.is_supersede``) clearing the relevance floor — is
    refreshed IN PLACE via ``update_memory`` (newer text wins,
    ``updated_at`` bumps) and its existing id is returned instead of a
    new row. Any dedupe search/update error degrades to a plain insert
    (non-fatal). All other sources are unaffected.
    """
    cfg = _get_config()
    if not cfg.writeback_allowed:
        return []
    if not _valid_user(user_id):
        return []
    if audience is not None and str(audience).strip().lower() not in _spaces.AUDIENCES:
        logger.warning(
            "learn_from_turn refused for %s: invalid audience %r "
            "(use one of %s)", user_id, audience, list(_spaces.AUDIENCES))
        return []

    # Phase 3 spaces: resolve the write scope. Private by default; a
    # shared-space write (``household=True`` legacy spelling or
    # ``space=<name>``) requires the caller's resolved write ACL — a
    # refused write returns [] (non-fatal) and NEVER silently falls back
    # to the private scope (that would mislabel a shared fact as private).
    target_space = "household" if household else (
        str(space).strip() if space else None)
    write_scope = user_id
    if target_space:
        spaces_cfg = _get_spaces()
        spec = spaces_cfg.get(target_space)
        resolved = _spaces.resolve_spaces(user_id, spaces=spaces_cfg)
        if spec is None or target_space not in resolved.writable:
            logger.warning(
                "learn_from_turn refused for %s: no write access to space "
                "%r (writable: %s)", user_id, target_space,
                list(resolved.writable) or "none")
            return []
        write_scope = _spaces.space_scope_uid(target_space, cfg.household_user_id)

    ok, reason = _policy.should_store(messages)
    if not ok:
        if cfg.debug_logging:
            logger.debug("learn_from_turn skipped (%s): %s", user_id, reason)
        return []

    cleaned = _policy.sanitize_turn(messages)
    if not any(m["role"] == "user" for m in cleaned):
        return []

    client = _get_client()
    metadata = {
        "source": source,
        "importance": importance,
        "confidence": confidence,
        # Normalized scope tag (TODO 2 consent scoping): one vocabulary
        # shared with consent.scope_tag / dreaming findings — personal,
        # household, public, or the named space. Medical scope is tagged
        # at the SOURCE (medical-skill sessions carry the tag per the
        # standing exclusion rule); write-time content analysis never
        # re-tags a user's own stated facts (that is personal scope).
        "scope": _consent.scope_tag(target_space or "private"),
    }
    if agent_id:
        metadata["agent"] = agent_id
    if run_id:
        metadata["turn_id"] = run_id
    if audience is not None:
        metadata["audience"] = str(audience).strip().lower()
    if target_space:
        # Provenance: which space a shared fact landed in + who wrote it
        # (mem0 strips identity keys from metadata, but free-form keys
        # survive).
        metadata["space"] = target_space
        metadata["written_by"] = user_id

    def _add_op():
        return client._ensure_client().add(
            cleaned, user_id=write_scope, metadata=metadata, infer=infer, prompt=prompt
        )

    t0 = time.monotonic()

    # ── Write-time dedupe/supersede (harness_reflection lessons only) ──
    # The reflection pipeline re-stores the same lessons with minor wording
    # variants (add-only store). For its deterministic single-fact writes
    # (infer=False, exactly one user message), search the WRITE SCOPE for a
    # near-duplicate before inserting: a hit at/above cfg.dedupe_threshold
    # (strict raw-cosine gate) — or a same-stem / explicit-supersede match
    # (policy.is_supersede) clearing the relevance floor — is refreshed IN
    # PLACE (update_memory; newer text wins, updated_at bumps) and its id
    # is returned instead of a new row. Non-fatal: ANY dedupe search/update
    # error degrades to the plain insert below (memory must never take the
    # writer down). Other sources (direct_user / chat / ...) and infer=True
    # extractions are untouched.
    if (
        source == "harness_reflection"
        and not infer
        and cfg.dedupe_threshold > 0.0
        and sum(1 for m in cleaned if m["role"] == "user") == 1
    ):
        fact_text = next(m["content"] for m in cleaned if m["role"] == "user")
        # Dedupe query = the lesson stem (date prefix stripped); non-lesson
        # text (corrections / supersedes) uses the text itself.
        dedupe_query = _policy.lesson_stem(fact_text) or fact_text
        hit, kind = _dedupe_find(client, cfg, write_scope, dedupe_query, fact_text)
        if hit is not None:
            if update_memory(hit["id"], fact_text):
                logger.info(
                    "learn_from_turn dedupe (%s): refreshed existing memory %s "
                    "for %s (score=%.3f) instead of inserting",
                    kind, hit["id"], user_id, hit["score"],
                )
                _metrics.get_metrics().record_writeback(
                    "dedupe", time.monotonic() - t0, 1
                )
                # M1 record sync: the refreshed entry is re-confirmed.
                if cfg.records_enabled:
                    _records.touch(str(hit["id"]))
                # P1-4: a dedupe refresh IS an automatic write (the stored
                # memory changed) — tier-log it with the refreshed id.
                _tierlog_record(user_id, [str(hit["id"])], source, agent_id,
                                str(metadata.get("scope") or ""),
                                "dedupe_refresh", extra_evidence=tier_evidence,
                                shared=bool(target_space))
                return [str(hit["id"])]
            logger.warning(
                "learn_from_turn dedupe refresh failed for %s (%s) — "
                "falling back to plain insert",
                user_id, hit["id"],
            )
        else:
            # Event-key snapshot dedupe (proposal memory-snapshot-dedupe-
            # key, 2026-12-10): text-similarity dedupe missed a nightly
            # restatement of the same closed-out event — check the event
            # key (component, action, dates). A restatement that adds NO
            # detail is SUPPRESSED (the existing entry is returned, its
            # text/updated_at untouched; the suppression is audited via
            # the log line + the writeback metric counter). A candidate
            # that DOES add detail falls through to the merge/insert
            # path below.
            key_hit = _snapshot_key_find(client, cfg, write_scope, fact_text)
            if key_hit is not None:
                logger.info(
                    "learn_from_turn snapshot-key suppression: existing "
                    "memory %s for %s restated without new detail "
                    "(event key match, score=%.3f) — write suppressed, "
                    "existing entry returned unchanged",
                    key_hit["id"], user_id, key_hit["score"],
                )
                _metrics.get_metrics().record_writeback(
                    "dedupe-key", time.monotonic() - t0, 1
                )
                return [str(key_hit["id"])]

    try:
        res = client._with_timeout(
            _add_op, timeout_s=cfg.writeback_timeout_s
        )
        ids = _extract_ids(res)
        _metrics.get_metrics().record_writeback(
            "ok", time.monotonic() - t0, len(ids)
        )
        # Truncation guard (proposal memory-fact-truncation-guard):
        # fix up any stored fact that was hard-cut mid-clause.
        _guard_truncated_facts(_extract_facts(res), user_id, source, run_id)
        # M1 structured record sync (memory_todo §4 Phase M1): upsert a
        # memory_records row per stored fact. NON-FATAL by construction
        # (records.py swallows every DB error) — a records failure never
        # blocks or rolls back the memory write that already succeeded.
        # user_id = the Qdrant point owner (write_scope), so records
        # reconcile 1:1 with the vector index.
        if cfg.records_enabled:
            for mid, ftext in _extract_facts(res):
                _records.sync_add(
                    mid, write_scope, ftext,
                    metadata=metadata, infer=infer, run_id=run_id,
                )
        # P1-4: automatic write logged with evidence (uniform tier sink).
        _tierlog_record(user_id, [str(i) for i in (ids or [])], source,
                        agent_id, str(metadata.get("scope") or ""),
                        "reflection_write" if source == "harness_reflection"
                        else "fact_write",
                        extra_evidence=tier_evidence,
                        shared=bool(target_space))
        if cfg.debug_logging:
            logger.debug("learn_from_turn stored %d fact(s) for %s: %s",
                         len(ids), user_id, ids)
        return ids
    except MemoryTimeout as e:
        logger.warning("learn_from_turn timed out for %s: %s — fix: check "
                       "DB load / cfg.writeback_timeout_s", user_id, e)
        _metrics.get_metrics().record_writeback("timeout", time.monotonic() - t0, 0)
        _metrics.get_metrics().record_error("writeback")
        return []
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("learn_from_turn failed for %s: %s — fix: check the "
                       "memory DB logs (docker logs skill-runner)", user_id, e)
        _metrics.get_metrics().record_writeback("error", time.monotonic() - t0, 0)
        _metrics.get_metrics().record_error("writeback")
        return []


def write_dreamer_fact(
    user_id: str,
    text: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """DREAMER WRITE PATH (memory_todo §4 Phase M2) — the ONLY store-mutating
    surface the dreaming loop uses. Deterministic (``infer=False`` — the
    text is already synthesized; no LLM extraction on a write the dreamer
    decided on).

    Hard rules (code-enforced, memory_todo M2 — not prompt-only):
      - FAMILY KEYS ONLY: refused for any user outside
        ``MEMORY_DREAMER_FAMILY_KEYS`` (default chuck,dylan; agent/service
        keys excluded, guest keys deferred to M6) and for
        service/unknown principals;
      - TOMBSTONE RESPECT: a fact whose text matches a tombstone is
        NEVER written (``records.is_tombstoned`` — fail-closed: an
        unreachable record index counts as tombstoned);
      - NEVER assistant/quoted text as user statements: quoted-text and
        hypothetical rejection + assistant/tool source rejection;
      - every write carries evidence_refs (>=1) — a dreamer write
        without evidence is refused;
      - secret-like text is refused (same policy filter as the write
        path); empty text is refused.

    Returns the list of newly-stored memory IDs (``[]`` on refusal or
    error — non-fatal, same contract as the other write functions).
    """
    from . import synthesis as _synth  # lazy: hard-rule helpers

    cfg = _get_config()
    if not cfg.enabled or not cfg.writeback_allowed:
        return []
    text = (text or "").strip()
    meta = dict(metadata or {})
    if not text:
        logger.warning("write_dreamer_fact refused for %s: empty text — "
                       "fix: pass non-empty text", user_id)
        return []
    if not _synth.is_family_key(user_id):
        logger.warning(
            "write_dreamer_fact refused for %s: not a family key "
            "(agent/service keys excluded; guests deferred to M6) — fix: "
            "call with a family member key", user_id)
        return []
    if not _valid_user(user_id):
        return []
    if _policy.is_secret_like(text):
        logger.warning("write_dreamer_fact refused for %s: secret-like text "
                       "— fix: redact the secret before writing",
                       user_id)
        return []
    if _synth.looks_quoted(text):
        logger.warning("write_dreamer_fact refused for %s: quoted-text "
                       "rejection (never write quoted text as a user "
                       "statement — fix: write the fact as a direct user "
                       "statement)", user_id)
        return []
    if _synth.looks_hypothetical(text):
        logger.warning("write_dreamer_fact refused for %s: hypothetical "
                       "rejection (hypotheticals never become facts) — fix: "
                       "write observed facts", user_id)
        return []
    if _synth.is_assistant_source(meta):
        logger.warning("write_dreamer_fact refused for %s: assistant/tool-"
                       "derived source rejected — fix: write user-sourced "
                       "facts only", user_id)
        return []
    evidence = [str(e) for e in (meta.get("evidence_refs") or []) if str(e)]
    if not evidence:
        logger.warning("write_dreamer_fact refused for %s: no evidence_refs "
                       "(every dreamer write carries evidence) — fix: "
                       "include evidence_refs in metadata", user_id)
        return []
    # TOMBSTONE RESPECT — fail-closed (records.is_tombstoned returns True
    # when the index is unreachable: a forgotten fact is never
    # resurrected by the dreamer, even in degraded mode).
    if _records.is_tombstoned(text):
        logger.warning("write_dreamer_fact refused for %s: text matches a "
                       "tombstone (never resurrect a forgotten fact) — fix: "
                       "choose different text", user_id)
        return []

    client = _get_client()
    write_meta = {
        "source": str(meta.get("source") or "dreamer_synthesis"),
        "importance": str(meta.get("importance") or "normal"),
        "confidence": meta.get("confidence"),
        "scope": str(meta.get("scope")
                     or _consent.scope_tag(meta.get("space"), meta)),
        "dreamer": True,
        "evidence_refs": evidence,
    }
    for k in ("origin", "tier", "scope_tag", "session_id", "kind",
              "pattern_name", "prompt_version", "project"):
        if meta.get(k) is not None:
            write_meta[k] = meta[k]
    if meta.get("inject") is False:
        # Q2 Option A: episodic summaries are NOT injected by default —
        # the retrieval/injection path filters ``inject: false`` hits;
        # memory_search still reaches them.
        write_meta["inject"] = False

    def _add_op():
        return client._ensure_client().add(
            [{"role": "user", "content": text}],
            user_id=user_id, metadata=write_meta, infer=False,
        )

    try:
        res = client._with_timeout(_add_op, timeout_s=cfg.writeback_timeout_s)
    except MemoryTimeout as e:
        logger.warning("write_dreamer_fact timed out for %s: %s — fix: "
                       "check DB load / cfg.writeback_timeout_s", user_id, e)
        _metrics.get_metrics().record_error("writeback")
        return []
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("write_dreamer_fact failed for %s: %s — fix: check "
                       "the memory DB logs (docker logs skill-runner)",
                       user_id, e)
        _metrics.get_metrics().record_error("writeback")
        return []
    ids = _extract_ids(res)
    if cfg.records_enabled:
        # M6 (G6): kind=project dreamer writes are type=project records
        # (scope_tag=project via the metadata "project" tag -> classify).
        kind = str(write_meta.get("kind") or "")
        rtype = {"episodic": "episodic", "project": "project"}.get(
            kind, "preference")
        for mid, ftext in _extract_facts(res):
            _records.upsert_record({
                "memory_id": mid,
                "user_id": user_id,
                "text": ftext,
                "metadata": write_meta,
                "type": rtype,
                "scope_tag": "project" if kind == "project" else None,
                "origin": str(write_meta.get("origin") or "inferred"),
                "confidence": write_meta.get("confidence"),
                "importance": write_meta.get("importance"),
                "evidence_refs": evidence,
            })
    # P1-4: the dreamer's writes are Tier A/B per the ladder (the caller's
    # metadata "tier" key — synthesis.py marks inferred-preference writes B;
    # episodic/project summaries default to A). Evidence = the stored ids
    # plus the mandatory evidence_refs the writer had to supply.
    try:
        from . import tierlog as _tierlog
        kind = str(write_meta.get("kind") or "")
        tier = str(meta.get("tier") or "A").strip().upper()
        if tier not in _tierlog.TIERS:
            tier = _tierlog.TIER_A
        ev = [f"memory:{i}" for i in ids] + [str(e) for e in evidence]
        _tierlog.record(
            user_id, _tierlog.SURFACE_MEMORY,
            f"dreamer_{kind}" if kind else "dreamer_write",
            tier=tier, evidence=ev[:_tierlog.MAX_EVIDENCE],
            revert=("review + correct/delete: weekly memory_review digest "
                    "(ids listed)"),
            source=str(write_meta.get("source") or "dreamer_synthesis"),
            agent="memory_dreamer",
            scope=str(write_meta.get("scope") or ""),
        )
    except Exception as exc:  # noqa: BLE001 - audit log never breaks writes
        logger.warning("tier log record failed (non-fatal): %s — fix: "
                       "non-fatal; check the tierlog table/DB is reachable",
                       exc)
    if cfg.debug_logging:
        logger.info("write_dreamer_fact stored %d fact(s) for %s: %s",
                    len(ids), user_id, ids)
    return [str(i) for i in ids]


def remember_direct(
    user_id: str,
    text: str,
    run_id: Optional[str] = None,
) -> List[str]:
    """Explicit "remember this" command (Phase 5 item 5).

    Stores the user's direct statement with ``source=direct_user``,
    ``importance=high``, ``confidence=high`` (PDF §6: direct user
    statements = highest trust). Returns the stored memory IDs (``[]``
    if nothing was stored / writeback disabled / unknown user).

    Deterministic: stored with ``infer=False`` (raw text, no LLM
    extraction) — an explicit remember command must not silently fail
    because the extraction LLM returned malformed JSON or paraphrased
    the statement. The imperative prefix ("remember that ...") is
    stripped first; the policy pre-filter (secret reject) still applies.
    """
    text = _policy.strip_remember_prefix(text)
    if not text:
        return []
    return learn_from_turn(
        user_id,
        [{"role": "user", "content": text}],
        source="direct_user",
        run_id=run_id,
        importance="high",
        confidence="high",
        infer=False,
    )


def forget_matching(
    user_id: str,
    query: str,
    top_k: int = 3,
) -> List[dict]:
    """Explicit "forget that" command (Phase 5 item 5): targeted delete.

    Searches the user's memories for ``query`` and deletes the hits that
    clear the relevance threshold (default ``MEMORY_SCORE_THRESHOLD``).
    Returns the deleted memories as ``[{"id", "text", "score"}, ...]``
    (empty list if nothing matched or on any error — non-fatal).
    """
    query = (query or "").strip()
    if not query or not _valid_user(user_id):
        return []
    cfg = _get_config()
    try:
        hits = search_memory(user_id, query, top_k=top_k)
        if not hits:
            return []
        deleted: List[dict] = []
        for h in hits:
            mid = h.get("id")
            if not mid:
                continue
            if delete_memory(mid, text=h.get("text")):
                deleted.append(
                    {"id": mid, "text": h.get("text", ""), "score": h.get("score")}
                )
        if deleted and cfg.debug_logging:
            logger.info(
                "forget_matching: deleted %d memor(y/ies) for %s: %s",
                len(deleted), user_id, [d["id"] for d in deleted],
            )
        return deleted
    except Exception as e:  # noqa: BLE001 - degrade
        logger.warning("forget_matching failed for %s: %s — fix: check the "
                       "memory DB logs (docker logs skill-runner)", user_id, e)
        return []


def list_memories(user_id: str, limit: int = 20) -> List[dict]:
    """List a user's stored memories (private + readable shared spaces).

    Phase 3 spaces: private + every shared space whose read ACL matches
    the caller (defaults: household for family, public for everyone).
    Shared-space hits are audience-filtered like search_memory (the
    caller's own private scope is exempt).

    Returns normalized hits (score omitted/0). Returns ``[]`` on error or
    when the user is unknown.
    """
    cfg = _get_config()
    if not cfg.enabled or not _valid_user(user_id):
        return []
    client = _get_client()
    hits: List[dict] = []
    seen_ids = set()

    # Phase 3 spaces: private + readable shared spaces (same resolution
    # as search_memory, so list and search never disagree on scope).
    spaces_cfg = _get_spaces()
    resolved = _spaces.resolve_spaces(user_id, spaces=spaces_cfg)
    scopes: List[tuple] = [("private", user_id)]
    scopes += [
        (name, _spaces.space_scope_uid(name, cfg.household_user_id))
        for name in resolved.readable
    ]

    # get_all is a Qdrant scroll: ~2.3s measured cold, so the 1.5s
    # chat-retrieval budget makes it flaky. List runs in non-blocking
    # contexts (sweep, admin, MCP introspection) → admin budget.
    for label, uid in scopes:
        def _get_all(uid=uid):
            return client._ensure_client().get_all(
                filters={"user_id": uid}, top_k=limit
            )

        try:
            raw = client._with_timeout(_get_all, timeout_s=cfg.admin_timeout_s)
            for h in _as_list(raw):
                nh = _normalize_hit(h, label)
                if nh["id"] in seen_ids:
                    continue
                if label != "private" and _spaces.fact_audience(
                        nh.get("metadata")) not in _spaces.visible_audiences(user_id):
                    continue
                seen_ids.add(nh["id"])
                hits.append(nh)
        except (MemoryTimeout, Exception) as e:  # noqa: BLE001 - degrade
            logger.warning("list_memories (%s) failed for %s: %s — fix: "
                           "check the memory DB is up", label, user_id, e)

    # Standing-consent enforcement (TODO 2): same fail-closed filter as
    # search_memory — medical/household content is withheld unless its
    # standing rule is satisfied; personal scope is enrollment-checked
    # when the identity map is configured.
    n_before = len(hits)
    hits = _consent.enforce_hits(hits, user_id)
    if len(hits) < n_before and cfg.debug_logging:
        logger.info(
            "list_memories consent filter withheld %d hit(s) for %s",
            n_before - len(hits), user_id,
        )

    return hits[:limit]


def fetch_memory(memory_id: str) -> Optional[Dict[str, Any]]:
    """Fetch ONE memory by id (M6 / G9 explain + correct paths).

    mem0 ``Memory.get(memory_id)`` returns the promoted payload — the
    text (``memory`` key) plus the promoted ``user_id`` (the Qdrant point
    owner: the caller for private memories, the household scope uid for
    household ones). Runs in the admin budget (store op, not the hot
    retrieval path). Returns None when missing or on any error/timeout
    (degraded — callers fail closed).
    """
    cfg = _get_config()
    if not cfg.enabled or not memory_id:
        return None
    client = _get_client()

    def _get_op():
        return client._ensure_client().get(str(memory_id))

    try:
        raw = client._with_timeout(_get_op, timeout_s=cfg.admin_timeout_s)
    except Exception as e:  # noqa: BLE001 - degrade, never fatal
        logger.warning("fetch_memory failed for %s: %s — fix: check the "
                       "memory DB is up (docker logs skill-runner)", memory_id, e)
        _metrics.get_metrics().record_error("fetch")
        return None
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if not isinstance(raw, dict):
        return None
    return {
        "id": str(raw.get("id") or memory_id),
        "text": _hit_text(raw),
        "user_id": str(raw.get("user_id") or ""),
        "created_at": raw.get("created_at"),
        "updated_at": raw.get("updated_at"),
    }


def update_memory(memory_id: str, text: str) -> bool:
    """Update a memory's text. Returns False on error/timeout.

    Uses the admin budget (MEMORY_ADMIN_TIMEOUT_MS) — store ops, not the
    hot retrieval path (a single mem0 delete/update can take >1.5s).

    M1 record sync: an in-place refresh re-confirms the record
    (last_confirmed/updated_at bump) when the index is enabled —
    non-fatal.
    """
    cfg = _get_config()
    if not cfg.enabled or not memory_id or not text:
        return False
    client = _get_client()
    def _update_op():
        client._ensure_client().update(memory_id, text)

    try:
        client._with_timeout(_update_op, timeout_s=cfg.admin_timeout_s)
        if cfg.records_enabled:
            _records.touch(str(memory_id))
        return True
    except (MemoryTimeout, Exception) as e:  # noqa: BLE001 - degrade
        logger.warning("update_memory failed for %s: %s — fix: check the "
                       "memory DB is up (docker logs skill-runner)", memory_id, e)
        _metrics.get_metrics().record_error("update")
        return False


def delete_memory(memory_id: str, text: Optional[str] = None) -> bool:
    """Delete a single memory. Returns False on error/timeout.

    Uses the admin budget (MEMORY_ADMIN_TIMEOUT_MS): a single mem0 delete
    was measured at ~2.3s live — over the 1.5s retrieval budget, so the
    op would succeed in the background but the caller would get False.

    M1 tombstone: when the record index is enabled the record status is
    set to ``deleted``; when the fact ``text`` is known (the forget path)
    its sha256 hash also lands in ``memory_tombstones`` so the M2 dreamer
    can never resurrect it. Both are non-fatal (a records failure never
    fails the delete).
    """
    cfg = _get_config()
    if not cfg.enabled or not memory_id:
        return False
    client = _get_client()
    def _delete_op():
        client._ensure_client().delete(memory_id)

    try:
        client._with_timeout(_delete_op, timeout_s=cfg.admin_timeout_s)
        if cfg.records_enabled:
            _records.mark_deleted(str(memory_id), text=text)
        return True
    except (MemoryTimeout, Exception) as e:  # noqa: BLE001 - degrade
        logger.warning("delete_memory failed for %s: %s — fix: check the "
                       "memory DB is up (docker logs skill-runner)", memory_id, e)
        _metrics.get_metrics().record_error("delete")
        return False


def delete_user_memories(user_id: str) -> int:
    """Delete ALL memories for a user. Returns count deleted (best-effort).

    The count reflects only this user's OWN (private) memories — the
    household view is excluded, so it matches what ``delete_all`` actually
    removes. (The merged ``list_memories`` view would over-count for
    non-household users whenever household facts exist: every user's list
    includes the household scope, but ``delete_all(user_id=...)`` only
    removes that user's own points.)

    Both the count and the delete use the admin budget
    (MEMORY_ADMIN_TIMEOUT_MS) — a cold-client get_all can exceed the 1.5s
    retrieval budget, which would degrade the count to 0.

    Returns 0 on error/timeout or when the user is unknown.
    """
    cfg = _get_config()
    if not cfg.enabled or not _valid_user(user_id):
        return 0
    client = _get_client()
    try:
        def _count_op():
            return client._ensure_client().get_all(
                filters={"user_id": user_id}, top_k=1000
            )

        raw = client._with_timeout(_count_op, timeout_s=cfg.admin_timeout_s)
        count = len(_as_list(raw))

        def _delete_all_op():
            client._ensure_client().delete_all(user_id=user_id)

        client._with_timeout(_delete_all_op, timeout_s=cfg.admin_timeout_s)
        # M1: bulk-tombstone the user's records (status only — per-fact
        # text is unavailable on this path). Non-fatal.
        if cfg.records_enabled:
            _records.mark_user_deleted(user_id)
        return count
    except (MemoryTimeout, Exception) as e:  # noqa: BLE001 - degrade
        logger.warning("delete_user_memories failed for %s: %s — fix: check "
                       "the memory DB is up (docker logs skill-runner)",
                       user_id, e)
        _metrics.get_metrics().record_error("delete_user")
        return 0


def is_healthy() -> bool:
    """Return the memory backend health status (cached, cheap)."""
    try:
        return _get_client().is_healthy()
    except Exception:  # noqa: BLE001 - health must never raise
        return False


def warmup() -> bool:
    """Initialize the mem0 client eagerly (idempotent, non-fatal).

    The first mem0 init (lazy import, Qdrant connect, client construction)
    takes several seconds. Called at skill-runner startup in a background
    thread so the one-time cost is NOT paid inside the first chat turn's
    writeback budget (a cold first turn otherwise times out the 30s
    writeback budget and silently loses its facts).

    Returns True when the client is ready, False otherwise (never raises).
    """
    try:
        _get_client()._ensure_client()
        # M1: make sure the records index exists (idempotent, non-fatal —
        # a DB failure here degrades record sync only, never memory).
        if _get_config().records_enabled:
            _records.init_db()
        return True
    except Exception as e:  # noqa: BLE001 - warmup must never raise
        logger.warning("memory warmup failed (non-fatal): %s — fix: "
                       "non-fatal; check DB reachability", e)
        return False


def _profile_layer(user_id: str, cfg: MemoryConfig, token_budget: int,
                   query: str = "") -> str:
    """M5 layer 1 — the always-on profile block (consent-gated).

    Personal-enrolled family keys only (standing consent: personal keys
    auto-sync; ``consent.personal_enrolled``). service/unknown/household
    and guest principals never get a profile layer. Missing/corrupt/empty
    profile degrades to "" (non-fatal — chat never breaks). ``query``
    filters the P1-1 steering block to the rules the gate fires for the
    request (scope discipline); empty query lists all steer rules.
    """
    if not user_id or user_id in ("service", "unknown", "household"):
        return ""
    if user_id.startswith("guest-"):
        return ""  # guest scopes land in M6 — never a profile layer
    try:
        if not _consent.personal_enrolled(user_id):
            return ""
        from . import profile as _profile  # lazy: keep import light
        doc = _profile.load_profile(user_id)
        if not (doc.get("bullets") or doc.get("core")):
            return ""
        return _profile.render_injectable(doc, token_budget,
                                          query=query or None)
    except Exception as exc:  # noqa: BLE001 - profile layer never breaks chat
        logger.warning("profile layer unavailable for %s: %s — fix: check "
                       "the memory DB is up (docker logs skill-runner)",
                       user_id, exc)
        return ""


def _project_layer(user_id: str, query: str, token_budget: int,
                   cfg: MemoryConfig) -> str:
    """M5 layer 2 — project summary (when relevant), budget-capped.

    M6 (G6) content source: the dreamer-refreshed weekly project summary
    sidecar (memory/projects.py — kanban + sessions + git evidence,
    deterministic, idempotent per ISO week). Same consent posture as the
    profile layer: personal-enrolled family keys only, guests/service/
    unknown never get one; missing/stale/irrelevant degrades to "" (its
    budget flows to the other layers). Deterministic, unit-tested.
    """
    if not user_id or user_id in ("service", "unknown", "household"):
        return ""
    if user_id.startswith("guest-"):
        return ""
    try:
        if not _consent.personal_enrolled(user_id):
            return ""
        from . import projects as _projects  # lazy: keep import light
        return _projects.latest_summary(user_id, query=query,
                                        token_budget=token_budget)
    except Exception as exc:  # noqa: BLE001 - project layer never breaks chat
        logger.warning("project layer unavailable for %s: %s — fix: check "
                       "the memory DB is up (docker logs skill-runner)",
                       user_id, exc)
        return ""


def render_context(user_id: str, query: str,
                   budget_tokens: Optional[int] = None) -> str:
    """Layered context injection (Phase 4 render path + M5 layering).

    Returns ``""`` when there is nothing to inject (no profile, no hits
    above the score threshold, error, timeout, disabled, or unknown
    user). Intended for the system-prompt injection path (Phase 4) — the
    ONE place both call sites (``_chat_direct`` and the ``siri_chat``
    skill) use, so the retrieval + rendering behavior stays identical.

    M5 layered budget (memory_todo §4 Q8): within ``budget_tokens``
    (default ``cfg.max_context_tokens`` = 1500 — pi/coding stay lean)
    the block is profile (always-on, consent-gated) + project summary
    (when relevant; source lands in M6) + retrieved memories with the
    remainder. Per-client hint: ``ChatRequest.memory.budget_tokens``
    (chat clients scale 1500 → ~4000). Profile facts can render WITHOUT
    a retrieval hit (always-on layer).
    """
    cfg = _get_config()
    try:
        budget = int(budget_tokens) if budget_tokens is not None else cfg.max_context_tokens
    except (TypeError, ValueError):
        budget = cfg.max_context_tokens
    budget = max(200, min(budget, 8000))  # sanity clamp (hint is untrusted)

    profile_budget, project_budget = _context.allocate_layer_budgets(budget, cfg)
    profile_text = _profile_layer(user_id, cfg, profile_budget, query=query)
    project_text = _project_layer(user_id, query, project_budget, cfg)

    hits = search_memory(user_id, query)
    if not (profile_text or project_text or hits):
        return ""
    return _context.render_layered_block(
        profile_text, project_text, hits, cfg, budget
    )