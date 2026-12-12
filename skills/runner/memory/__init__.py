"""Long-term memory for the Thor skill runner.

In-process Mem0 backed by Qdrant (collection ``mem0_memories``) with
LiteLLM as the single LLM + embedding gateway (no direct backend access).

Design (memory_todo.md Phase 2):
  - ``config``   — env-driven settings (pure, unit-testable)
  - ``policy``   — inclusion/exclusion rules (pure, unit-testable)
  - ``context``  — renders the <long_term_memory> block (pure)
  - ``client``   — lazy, timeout-guarded Mem0 wrapper
  - ``interface``— the ONLY surface other code calls (graceful degradation)

Non-negotiables honored here:
  - No LiteLLM bypass (all LLM + embedding traffic via litellm-proxy).
  - Graceful degradation: every interface call is non-fatal; on error or
    timeout it returns an empty/degraded result and logs, never raising
    into the chat path (never take the assistant down).
  - Telemetry off (MEM0_TELEMETRY=false, set in client + compose).
"""
from .config import MemoryConfig, load_config
from . import spaces  # noqa: F401  (Phase 3 — re-exported for callers)
from .interface import (
    delete_memory,
    delete_user_memories,
    list_memories,
    learn_from_turn,
    remember_direct,
    forget_matching,
    search_memory,
    update_memory,
    is_healthy,
    warmup,
)
from . import consent  # noqa: F401  (standing-consent choke point, TODO 2 extends)
from .dreaming import (  # M2 dreaming gap-analysis (TODO 1)
    DreamConfig,
    DreamReport,
    run_dream_pass,
)
from . import proposal_bridge  # noqa: F401  (TODO 4 — propose-only bridge)
from . import projects  # noqa: F401  (M6 G6 — project records + weekly summaries)
from .projects import (  # M6 G6 project pass
    ProjectConfig,
    run_project_pass,
    latest_summary as latest_project_summary,
)
from . import tools  # noqa: F401  (M6 G9 — user-scoped MCP tool logic)
from .tools import (  # M6 G9 user-scoped tool operations
    correct_memory,
    explain_memory,
    get_project,
)
from .profile import (  # M3 profile auto-learn (TODO 3, Q13)
    ProfileConfig,
    auto_learn,
    revert_field,
    run_profile_pass,
)
from .jobctx import (
    job_identity,
    retrieve,
    writeback_turn,
    writeback_outcome,
)
# Phase 8 — admin + observability (importable submodules).
from . import admin  # noqa: F401
from . import metrics  # noqa: F401

__all__ = [
    "MemoryConfig",
    "load_config",
    "search_memory",
    "learn_from_turn",
    "remember_direct",
    "forget_matching",
    "list_memories",
    "update_memory",
    "delete_memory",
    "delete_user_memories",
    "is_healthy",
    "warmup",
    # Phase 7 — job-aware helpers (identity propagation for skills)
    "job_identity",
    "retrieve",
    "writeback_turn",
    "writeback_outcome",
    # Phase 8 — admin + observability
    "admin",
    "metrics",
    # M2 / TODO 1 — dreaming gap-analysis + standing-consent choke point
    "consent",
    "DreamConfig",
    "DreamReport",
    "run_dream_pass",
    # M3 / TODO 3 — profile auto-learn with provenance (Q13)
    "ProfileConfig",
    "auto_learn",
    "revert_field",
    "run_profile_pass",
    # TODO 4 — propose-only bridge (dream findings -> proposals/ records)
    "proposal_bridge",
    # M6 / G6 — project records + dreamer weekly project summaries
    "ProjectConfig",
    "run_project_pass",
    "latest_project_summary",
    "projects",
    # M6 / G9 — user-scoped MCP tool logic (correct/project/explain)
    "tools",
    "correct_memory",
    "explain_memory",
    "get_project",
    # Phase 3 (guest-access plan) — memory spaces / audiences / seeding
    "spaces",
]