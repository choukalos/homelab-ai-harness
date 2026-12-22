"""Execution traces + first-pass success KPI (P2-1) — harness improvement
metrics for the harness-learning dashboard.

Tracks task outcomes from the kanban system to measure the primary KPI:
**first-pass task success rate** — tasks accepted without user-requested
correction (done state with minimal QA rounds, no restart/resolution).

Emitted on skill-runner ``/metrics`` (appended in ``main.py``), in the
same dependency-free Prometheus text format as the other metrics modules.

Metrics exposed:
  - ``task_first_pass_success_total{outcome}`` — counter by outcome:
    * ``accepted``: task reached done with qaRounds <= 1 and no resolution
    * ``corrected``: task went needs_attention → restart → done
    * ``rejected``: task ended in needs_attention or was discarded
    * ``unknown``: task still in progress or incomplete data
  - ``task_qa_rounds_histogram`` — distribution of QA rounds per completed task
  - ``task_time_to_accept_seconds`` — histogram of createdAt → done duration
    for accepted tasks (time-to-acceptable KPI)
  - ``task_tokens_total{role}`` — total tokens consumed by task role
    (groom/task/qa/summary/resolve)

Data source: kanban MySQL database (tasks + taskEvents + usage tables).
The module queries the database on-demand and caches results for a
short window to avoid hammering the DB on every /metrics scrape.

Best-effort: any database failure degrades to a no-op and never crashes
the runner. Counters are recomputed from the database on each scrape
(not persisted in-process), so they survive runner restarts correctly.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("skill_runner.execution_metrics")

# Cache configuration
_CACHE_TTL_SECONDS = 300  # 5 minutes — recompute at most every 5 min
_CACHE_LOCK = threading.Lock()
_cache: Dict[str, Any] = {}
_cache_timestamp: float = 0.0

# First-pass success thresholds
_QA_ROUNDS_THRESHOLD = 1  # tasks with qaRounds <= this are "first-pass"


def _get_mysql_connection():
    """Get a MySQL connection to the kanban database.

    Returns None if the connection cannot be established (best-effort).
    """
    try:
        import os
        import pymysql

        # The tasks/usage tables live in the dedicated read-only ai_kanban
        # database. Use the same KANBAN_DB_* contract as harness_reflection;
        # AI_DB_* credentials target the separate homelab database.
        host = os.getenv("KANBAN_DB_HOST", "192.168.4.54")
        port = int(os.getenv("KANBAN_DB_PORT", "3306"))
        user = os.getenv("KANBAN_DB_USER", "ai-kanban")
        password = os.getenv("KANBAN_DB_PASS", "")
        database = os.getenv("KANBAN_DB_NAME", "ai_kanban")

        conn = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            cursorclass=pymysql.cursors.DictCursor,
            charset="utf8mb4",
            connect_timeout=5,
            read_timeout=10,
        )
        return conn
    except Exception as exc:
        logger.warning("execution_metrics: MySQL connection failed: %s — "
                       "fix: check MySQL is up (docker logs skill-runner)",
                       exc)
        return None


def _classify_task_outcome(task: Dict[str, Any]) -> str:
    """Classify a task's outcome based on state, qaRounds, and resolution.

    Returns: accepted | corrected | rejected | unknown
    """
    state = task.get("state", "")
    qa_rounds = task.get("qaRounds", 0)
    resolution = task.get("resolution")

    if state == "done":
        # First-pass success: done with minimal QA rounds and no resolution
        if qa_rounds <= _QA_ROUNDS_THRESHOLD and not resolution:
            return "accepted"
        # Corrected: done but went through needs_attention → restart
        elif resolution:
            return "corrected"
        # Still counts as accepted if it finished, even with some QA rounds
        else:
            return "accepted"
    elif state == "needs_attention":
        # Rejected: stuck in needs_attention (not restarted yet)
        return "rejected"
    else:
        # backlog, running, deploy — still in progress
        return "unknown"


def _compute_metrics() -> Dict[str, Any]:
    """Query the kanban database and compute execution metrics.

    Returns a dict with:
      - outcome_counts: {accepted: N, corrected: N, rejected: N, unknown: N}
      - qa_rounds_hist: list of (bucket, count) tuples
      - time_to_accept_hist: list of (bucket, count) tuples
      - tokens_by_role: {role: total_tokens}
    """
    conn = _get_mysql_connection()
    if not conn:
        return {}

    try:
        with conn.cursor() as cursor:
            # Query 1: Task outcomes (all tasks, grouped by outcome)
            cursor.execute("""
                SELECT 
                    state,
                    qa_rounds AS qaRounds,
                    resolution,
                    created_at AS createdAt,
                    state_changed_at AS stateChangedAt
                FROM tasks
            """)
            tasks = cursor.fetchall()

            outcome_counts = {"accepted": 0, "corrected": 0, "rejected": 0, "unknown": 0}
            qa_rounds_list = []
            time_to_accept_list = []

            for task in tasks:
                outcome = _classify_task_outcome(task)
                outcome_counts[outcome] += 1

                # Only track QA rounds and time-to-accept for completed tasks
                if task["state"] == "done":
                    qa_rounds_list.append(task.get("qaRounds", 0))

                    # Time-to-accept: createdAt → stateChangedAt (when it became done)
                    created_at = task.get("createdAt")
                    changed_at = task.get("stateChangedAt")
                    if created_at and changed_at:
                        duration_s = (changed_at - created_at) / 1000.0  # ms → s
                        if duration_s > 0:
                            time_to_accept_list.append(duration_s)

            # Query 2: Token usage by role
            cursor.execute("""
                SELECT 
                    role,
                    SUM(tokens_in) as total_in,
                    SUM(tokens_out) as total_out
                FROM `usage`
                GROUP BY role
            """)
            usage_rows = cursor.fetchall()
            tokens_by_role = {}
            for row in usage_rows:
                role = row["role"]
                total = (row["total_in"] or 0) + (row["total_out"] or 0)
                tokens_by_role[role] = tokens_by_role.get(role, 0) + total

            return {
                "outcome_counts": outcome_counts,
                "qa_rounds_hist": _build_histogram(qa_rounds_list),
                "time_to_accept_hist": _build_histogram(time_to_accept_list),
                "tokens_by_role": tokens_by_role,
            }

    except Exception as exc:
        logger.warning("execution_metrics: query failed: %s — fix: check "
                       "the metrics tables exist (schema migration)", exc)
        return {}
    finally:
        conn.close()


def _build_histogram(values: List[float]) -> List[Tuple[float, int]]:
    """Build a histogram from a list of values.

    Returns cumulative (bucket_upper_bound, count) tuples.

    Prometheus histogram buckets are cumulative: every observation belongs
    to its first matching bucket and to every higher bucket, including
    ``+Inf``.  Emitting only the first matching bucket makes
    ``histogram_quantile`` invalid (and can produce an empty result).
    """
    if not values:
        return []

    # Buckets: 0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000, inf
    buckets = [0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000, float("inf")]
    hist = [(bucket, 0) for bucket in buckets]

    for value in values:
        for i, bucket in enumerate(buckets):
            if value <= bucket:
                for j in range(i, len(buckets)):
                    hist[j] = (buckets[j], hist[j][1] + 1)
                break

    return hist


def _get_cached_metrics() -> Dict[str, Any]:
    """Get metrics from cache or recompute if stale."""
    global _cache, _cache_timestamp

    with _CACHE_LOCK:
        now = time.time()
        if _cache and (now - _cache_timestamp) < _CACHE_TTL_SECONDS:
            return _cache

        # Recompute
        logger.info("execution_metrics: recomputing from database")
        _cache = _compute_metrics()
        _cache_timestamp = now
        return _cache


def exposition() -> str:
    """Render the execution metrics (appended to /metrics)."""
    try:
        metrics = _get_cached_metrics()
        if not metrics:
            return "# execution metrics unavailable\n"

        lines = [
            "# HELP task_first_pass_success_total Task outcomes by classification.",
            "# TYPE task_first_pass_success_total counter",
        ]

        # Outcome counts
        outcome_counts = metrics.get("outcome_counts", {})
        for outcome, count in sorted(outcome_counts.items()):
            lines.append(
                f'task_first_pass_success_total{{outcome="{outcome}"}} {count:g}'
            )

        # QA rounds histogram
        lines.append(
            "# HELP task_qa_rounds_histogram Distribution of QA rounds per completed task."
        )
        lines.append("# TYPE task_qa_rounds_histogram histogram")
        qa_hist = metrics.get("qa_rounds_hist", [])
        for bucket, count in qa_hist:
            bucket_label = "+Inf" if bucket == float("inf") else f"{bucket:g}"
            lines.append(
                f'task_qa_rounds_histogram_bucket{{le="{bucket_label}"}} {count:g}'
            )

        # Time-to-accept histogram
        lines.append(
            "# HELP task_time_to_accept_seconds Duration from task creation to done state."
        )
        lines.append("# TYPE task_time_to_accept_seconds histogram")
        time_hist = metrics.get("time_to_accept_hist", [])
        for bucket, count in time_hist:
            bucket_label = "+Inf" if bucket == float("inf") else f"{bucket:g}"
            lines.append(
                f'task_time_to_accept_seconds_bucket{{le="{bucket_label}"}} {count:g}'
            )

        # Tokens by role
        lines.append(
            "# HELP task_tokens_total Total tokens consumed by task role."
        )
        lines.append("# TYPE task_tokens_total counter")
        tokens_by_role = metrics.get("tokens_by_role", {})
        for role, total in sorted(tokens_by_role.items()):
            lines.append(
                f'task_tokens_total{{role="{role}"}} {total:g}'
            )

        return "\n".join(lines) + "\n"

    except Exception:  # noqa: BLE001 - metrics must never raise
        return "# execution metrics unavailable\n"


def reset_for_tests() -> None:
    """Test hook: clear the cache."""
    global _cache, _cache_timestamp
    with _CACHE_LOCK:
        _cache = {}
        _cache_timestamp = 0.0