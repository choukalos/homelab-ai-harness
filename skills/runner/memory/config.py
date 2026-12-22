"""Environment-driven configuration for the long-term memory module.

All values come from ``MEMORY_*`` env vars (see compose/compose.skill-runner.yml
and .env). This module is pure (no mem0 import) so it can be unit-tested
without the live services running.

The dedicated service credential (MEMORY_LITELLM_KEY) is a model-restricted
LiteLLM key (user_id=memory-service) that can only reach
matrix-main / homelab-embedding-v1 — least privilege; legacy aliases are
only explicit rollback scopes.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


@dataclass
class MemoryConfig:
    """Runtime settings for the memory module."""

    # Master + per-feature flags. MEMORY_ENABLED is the single kill switch;
    # MEMORY_RETRIEVAL_ENABLED / MEMORY_WRITEBACK_ENABLED are the fine-grained
    # switches (one env var disables retrieval or writeback independently).
    enabled: bool = True
    retrieval_enabled: bool = True
    writeback_enabled: bool = True
    mcp_enabled: bool = False  # Phase 6 (MCP server) — off in v1
    household_enabled: bool = True
    debug_logging: bool = False

    # LiteLLM (the ONLY LLM + embedding gateway — no direct backend access).
    litellm_base_url: str = "http://litellm-proxy:4000/v1"
    litellm_api_key: str = ""  # dedicated, model-restricted key
    extraction_model: str = "matrix-main"
    embed_model: str = "homelab-embedding-v1"

    # Qdrant vector store.
    # Phase 9 hardening: qdrant_api_key is a JWT RBAC token (HS256, signed
    # with the Qdrant admin key) scoped to THIS collection only (rw). See
    # scripts/qdrant-jwt.py and docs/memory/IMPLEMENTATION_STATE.md.
    # Empty = no auth header (pre-hardening / local dev without auth).
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    collection: str = "mem0_memories"
    embed_dim: int = 768

    # Tuning.
    top_k: int = 6
    # Relevance gate for injected memories: hits scoring below this cosine
    # similarity are dropped (conservative — an unrelated memory injected
    # into an unrelated task is worse than none). 0 disables the gate.
    score_threshold: float = 0.5
    # Write-time dedupe/supersede (harness_reflection lessons only): a
    # near-duplicate write (raw cosine >= this on the dedupe query — the
    # lesson stem, date prefix stripped) refreshes the existing entry IN
    # PLACE (update_memory, updated_at bumps) instead of inserting a new
    # row. Deliberately STRICTER than score_threshold (0.5): only
    # near-identical wordings merge. 0 disables the dedupe search (plain
    # insert — the pre-dedupe add-only behavior).
    dedupe_threshold: float = 0.85
    # Ranking boosts (memory_todo 3a/3e, 2026-10-21): multiplicative boosts
    # applied to the RAW score AFTER the relevance gate, before ranking —
    # a boost can never admit an irrelevant fact, only reorder relevant
    # ones. 1.0 disables each boost.
    #   recency_boost_max: max boost for a just-updated fact, decaying with
    #   a half-life of recency_half_life_days (volatile topics — medical
    #   status, appointments — should outrank months-old equivalents).
    #   importance_boost: flat boost for importance=high facts.
    recency_boost_max: float = 1.2
    recency_half_life_days: float = 30.0
    importance_boost: float = 1.15
    # Multi-query retrieval (memory_todo 3b): derive up to
    # multiquery_max total queries (original + heuristic subqueries) and
    # merge with reciprocal rank fusion. Off by default (A/B first).
    multiquery_enabled: bool = False
    multiquery_max: int = 3
    # Retrieval timeout (blocks the chat response — must stay fast).
    timeout_ms: int = 1500
    # Writeback timeout (LLM extraction is slow; runs as a background task
    # in Phase 4/5, so it can be generous).
    writeback_timeout_ms: int = 30000
    # Admin timeout for update/delete/delete_user ops (non-hot-path, no LLM,
    # but a single mem0 delete was measured at ~2.3s — well over the 1.5s
    # retrieval budget). 10s is generous headroom for store ops.
    admin_timeout_ms: int = 10000
    max_context_tokens: int = 1500
    # M5 layered injection (memory_todo §4 Phase M5 / Q8): the total
    # chat budget scales 1500 → ~4000 via the per-client hint
    # (ChatRequest.memory.budget_tokens); within a budget the layers are
    # profile (always-on, capped at context_profile_tokens) + project
    # summary (when relevant, capped at context_project_tokens) +
    # memories with the remainder. pi/coding sessions stay lean at the
    # default 1500 (no hint).
    context_profile_tokens: int = 750
    context_project_tokens: int = 1250
    # M1 structured record layer (memory_todo §4 Phase M1): the
    # memory_records table in the existing homelab MySQL mirrors every
    # stored fact (type/scope/origin/confidence/status/evidence).
    # Write-path sync is NON-FATAL — a records failure never blocks a
    # memory write. Kill switch for the sync (the vector store is
    # unaffected either way).
    records_enabled: bool = True
    # Dreaming gap-analysis (memory_todo.md M2 / TODO 1): the dreamer is
    # READ + ANALYZE ONLY — it persists gap/duplication/staleness findings
    # as data artifacts and never mutates memories, the harness, or any
    # behavior config (harness/behavior changes are propose-only via the
    # proposals/ lifecycle). Staleness = a fact untouched for this many
    # days is flagged for review (a finding, never an auto-delete).
    dreamer_enabled: bool = True
    staleness_flag_days: int = 90
    # Duplicate-record detection: raw cosine >= this on the dedupe query
    # marks a likely-duplicate pair (same knob as write-time dedupe by
    # default; the dreamer only FLAGS — merges are a later phase).
    dreamer_dup_threshold: float = 0.85
    # Dedupe tuning (TODO 1, 2026-12-12 — the first live run produced
    # 2038 findings on a 200-memory corpus): stem/restatement signals
    # require content similarity >= this floor BEYOND the policy match;
    # pairs per stem cluster capped; duplication findings truncated at
    # the sanity ceiling (ranked by similarity + one summary finding).
    # Flag-only in all cases — no merge execution anywhere.
    dreamer_stem_sim_floor: float = 0.5
    dreamer_max_pairs_per_stem: int = 5
    dreamer_max_dup_findings: int = 200
    # M2 dreamer WRITE passes (Phase M2 completion, Option C + Q2/Q7):
    # Tier A/B writes within the P1-4 autonomy ladder — episodic summary
    # records (Q2 Option A, inject:false), dedupe MERGE execution +
    # confidence-decay writes (Q7: 60d flag / 120d expire, inferred only),
    # hybrid pattern synthesis (deterministic candidates + LLM naming,
    # >=2 evidence refs, min-observation floor, confidence 0.3-0.5 cap
    # 0.9), weekly contradiction/supersede-repair sub-pass. Kill switches
    # + family-key scope (chuck,dylan; agent/service excluded, guests M6).
    dreamer_synthesis_enabled: bool = True
    dreamer_episodic_enabled: bool = True
    dreamer_merge_enabled: bool = True
    dreamer_min_observations: int = 2
    dreamer_init_confidence: float = 0.4
    dreamer_confidence_step: float = 0.1
    dreamer_confidence_cap: float = 0.9
    dreamer_decay_flag_days: int = 60
    dreamer_decay_expire_days: int = 120
    dreamer_max_merges: int = 10
    dreamer_max_writes: int = 10
    dreamer_family_keys: str = "chuck,dylan"
    dreamer_prompts_dir: str = ""
    # Propose-only bridge (TODO 4): harness-flavored dream findings become
    # OPEN proposal records in proposals/ (file + best-effort DB row).
    # The bridge never applies a proposal — applying is a human decision
    # (cli/proposals.sh). Kill switch + dir (same mount contract as
    # harness_reflection's proposals dir).
    dreamer_proposals_enabled: bool = True
    dreamer_proposals_dir: str = "/home/chuck/homelab/proposals"
    # Profile auto-learn (memory_todo M3 / TODO 3, Q13): the profile
    # auto-learns from consolidated memory — NO approval gate; every
    # bullet carries provenance + scope and is revertible via the
    # change log (memory/profile.py). Files live OUTSIDE the repo
    # (MEMORY_PROFILE_DIR, default /home/chuck/data/user-model, 0600).
    profile_enabled: bool = True
    profile_dir: str = "/home/chuck/data/user-model"
    # Phase 5: custom instructions appended to mem0's fact-extraction
    # prompt (inclusion/exclusion + trust rules, PDF §6). Empty string =
    # use policy.DEFAULT_EXTRACTION_INSTRUCTIONS.
    extraction_instructions: str = ""
    # Truncation guard (proposal memory-fact-truncation-guard, 2026-12-10):
    # mem0's OpenAIConfig defaults the extraction LLM to max_tokens=2000 —
    # a multi-fact extraction that hits the cap is hard-cut MID-SENTENCE
    # (the 2026-11-30 evidence: two facts stored ending '...action sequences
    # need' / '...comic pages 3-4 have near-'). Raise the generation budget
    # so composed facts fit; the write-path guard in interface.py trims any
    # residual cut at a sentence boundary and marks it '[truncated]'.
    extraction_max_tokens: int = 4000

    # Virtual user_id used to scope household (explicitly shared) facts.
    household_user_id: str = "household"

    @property
    def timeout_s(self) -> float:
        return self.timeout_ms / 1000.0

    @property
    def writeback_timeout_s(self) -> float:
        return self.writeback_timeout_ms / 1000.0

    @property
    def admin_timeout_s(self) -> float:
        return self.admin_timeout_ms / 1000.0

    @property
    def retrieval_allowed(self) -> bool:
        return self.enabled and self.retrieval_enabled

    @property
    def writeback_allowed(self) -> bool:
        return self.enabled and self.writeback_enabled


def load_config() -> MemoryConfig:
    """Build a ``MemoryConfig`` from the process environment."""
    return MemoryConfig(
        enabled=_env_bool("MEMORY_ENABLED", True),
        retrieval_enabled=_env_bool("MEMORY_RETRIEVAL_ENABLED", True),
        writeback_enabled=_env_bool("MEMORY_WRITEBACK_ENABLED", True),
        mcp_enabled=_env_bool("MEMORY_MCP_ENABLED", False),
        household_enabled=_env_bool("MEMORY_HOUSEHOLD_ENABLED", True),
        debug_logging=_env_bool("MEMORY_DEBUG_LOGGING", False),
        litellm_base_url=os.environ.get(
            "MEMORY_LITELLM_BASE_URL", "http://litellm-proxy:4000/v1"
        ),
        litellm_api_key=os.environ.get("MEMORY_LITELLM_KEY", ""),
        # Single-knob default (tier2-harness-default-model-consolidation):
        # override -> HARNESS_DEFAULT_MODEL -> last-resort literal.
        extraction_model=(
            os.environ.get("MEMORY_EXTRACTION_MODEL")
            or os.environ.get("HARNESS_DEFAULT_MODEL")
            or "matrix-main"
        ),
        extraction_max_tokens=_env_int("MEMORY_EXTRACTION_MAX_TOKENS", 4000),
        qdrant_url=os.environ.get("MEMORY_QDRANT_URL", "http://qdrant:6333"),
        qdrant_api_key=os.environ.get("MEMORY_QDRANT_API_KEY", ""),
        collection=os.environ.get("MEMORY_COLLECTION", "mem0_memories"),
        embed_dim=_env_int("MEMORY_EMBED_DIM", 768),
        top_k=_env_int("MEMORY_TOP_K", 6),
        score_threshold=_env_float("MEMORY_SCORE_THRESHOLD", 0.5),
        dedupe_threshold=_env_float("MEMORY_DEDUPE_THRESHOLD", 0.85),
        recency_boost_max=_env_float("MEMORY_RECENCY_BOOST_MAX", 1.2),
        recency_half_life_days=_env_float("MEMORY_RECENCY_HALF_LIFE_DAYS", 30.0),
        importance_boost=_env_float("MEMORY_IMPORTANCE_BOOST", 1.15),
        multiquery_enabled=_env_bool("MEMORY_MULTIQUERY", False),
        multiquery_max=_env_int("MEMORY_MULTIQUERY_MAX", 3),
        timeout_ms=_env_int("MEMORY_TIMEOUT_MS", 1500),
        writeback_timeout_ms=_env_int("MEMORY_WRITEBACK_TIMEOUT_MS", 30000),
        admin_timeout_ms=_env_int("MEMORY_ADMIN_TIMEOUT_MS", 10000),
        max_context_tokens=_env_int("MEMORY_MAX_CONTEXT_TOKENS", 1500),
        context_profile_tokens=_env_int("MEMORY_CONTEXT_PROFILE_TOKENS", 750),
        context_project_tokens=_env_int("MEMORY_CONTEXT_PROJECT_TOKENS", 1250),
        extraction_instructions=os.environ.get(
            "MEMORY_EXTRACTION_INSTRUCTIONS", ""
        ).strip(),
        dreamer_enabled=_env_bool("MEMORY_DREAMER_ENABLED", True),
        records_enabled=_env_bool("MEMORY_RECORDS_ENABLED", True),
        staleness_flag_days=_env_int("MEMORY_STALENESS_FLAG_DAYS", 90),
        dreamer_dup_threshold=_env_float("MEMORY_DREAMER_DUP_THRESHOLD", 0.85),
        dreamer_stem_sim_floor=_env_float("MEMORY_DREAMER_STEM_SIM_FLOOR", 0.5),
        dreamer_max_pairs_per_stem=_env_int("MEMORY_DREAMER_MAX_PAIRS_PER_STEM", 5),
        dreamer_max_dup_findings=_env_int("MEMORY_DREAMER_MAX_DUP_FINDINGS", 200),
        dreamer_synthesis_enabled=_env_bool("MEMORY_DREAMER_SYNTHESIS_ENABLED", True),
        dreamer_episodic_enabled=_env_bool("MEMORY_DREAMER_EPISODIC_ENABLED", True),
        dreamer_merge_enabled=_env_bool("MEMORY_DREAMER_MERGE_ENABLED", True),
        dreamer_min_observations=_env_int("MEMORY_DREAMER_MIN_OBSERVATIONS", 2),
        dreamer_init_confidence=_env_float("MEMORY_DREAMER_INIT_CONFIDENCE", 0.4),
        dreamer_confidence_step=_env_float("MEMORY_DREAMER_CONFIDENCE_STEP", 0.1),
        dreamer_confidence_cap=_env_float("MEMORY_DREAMER_CONFIDENCE_CAP", 0.9),
        dreamer_decay_flag_days=_env_int("MEMORY_DREAMER_DECAY_FLAG_DAYS", 60),
        dreamer_decay_expire_days=_env_int("MEMORY_DREAMER_DECAY_EXPIRE_DAYS", 120),
        dreamer_max_merges=_env_int("MEMORY_DREAMER_MAX_MERGES", 10),
        dreamer_max_writes=_env_int("MEMORY_DREAMER_MAX_WRITES", 10),
        dreamer_family_keys=os.environ.get(
            "MEMORY_DREAMER_FAMILY_KEYS", "chuck,dylan"
        ).strip() or "chuck,dylan",
        dreamer_prompts_dir=os.environ.get("MEMORY_DREAMER_PROMPTS_DIR", "").strip(),
        dreamer_proposals_enabled=_env_bool(
            "MEMORY_DREAMER_PROPOSALS_ENABLED", True
        ),
        dreamer_proposals_dir=os.environ.get(
            "MEMORY_DREAMER_PROPOSALS_DIR", "/home/chuck/homelab/proposals"
        ).strip() or "/home/chuck/homelab/proposals",
        profile_enabled=_env_bool("MEMORY_PROFILE_ENABLED", True),
        profile_dir=os.environ.get(
            "MEMORY_PROFILE_DIR", "/home/chuck/data/user-model"
        ).strip() or "/home/chuck/data/user-model",
    )