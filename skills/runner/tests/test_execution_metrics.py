"""Tests for execution_metrics.py (P2-1: execution traces + first-pass KPI).

Offline tests: mock the MySQL connection and verify the classification
logic, histogram building, and exposition format.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Add the parent directory to the path so we can import execution_metrics
sys.path.insert(0, str(Path(__file__).parent.parent))

import execution_metrics


def test_classify_task_outcome_accepted_first_pass():
    """Task done with 0-1 QA rounds and no resolution = accepted."""
    task = {"state": "done", "qaRounds": 0, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "accepted"

    task = {"state": "done", "qaRounds": 1, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "accepted"


def test_classify_task_outcome_accepted_with_qa_rounds():
    """Task done with >1 QA rounds but no resolution = still accepted."""
    task = {"state": "done", "qaRounds": 3, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "accepted"


def test_classify_task_outcome_corrected():
    """Task done but with a resolution (went through needs_attention → restart) = corrected."""
    task = {"state": "done", "qaRounds": 2, "resolution": "Regenerated with fixes"}
    assert execution_metrics._classify_task_outcome(task) == "corrected"


def test_classify_task_outcome_rejected():
    """Task in needs_attention = rejected."""
    task = {"state": "needs_attention", "qaRounds": 2, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "rejected"


def test_classify_task_outcome_unknown():
    """Task in backlog/running/deploy = unknown (still in progress)."""
    task = {"state": "backlog", "qaRounds": 0, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "unknown"

    task = {"state": "running", "qaRounds": 1, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "unknown"

    task = {"state": "deploy", "qaRounds": 0, "resolution": None}
    assert execution_metrics._classify_task_outcome(task) == "unknown"


def test_build_histogram_empty():
    """Empty input returns empty histogram."""
    hist = execution_metrics._build_histogram([])
    assert hist == []


def test_build_histogram_single_value():
    """Single value falls into the correct bucket."""
    hist = execution_metrics._build_histogram([5])
    # Should have counts in buckets 0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000, inf
    assert len(hist) == 13
    # Bucket 5 should have count 1
    assert hist[4] == (5, 1)  # bucket=5, count=1
    # All higher buckets should have count 0
    for i in range(5, 13):
        assert hist[i][1] == 0


def test_build_histogram_multiple_values():
    """Multiple values distributed correctly across buckets."""
    values = [0, 1, 2, 5, 10, 15, 50, 100, 500, 1000, 2000]
    hist = execution_metrics._build_histogram(values)

    # Check that all values are accounted for (total count = len(values))
    total_count = sum(count for _, count in hist)
    assert total_count == len(values)


def test_exposition_format():
    """Exposition output is valid Prometheus format."""
    # Mock the metrics computation
    mock_metrics = {
        "outcome_counts": {"accepted": 10, "corrected": 2, "rejected": 1, "unknown": 5},
        "qa_rounds_hist": [(0, 5), (1, 3), (2, 2), (float("inf"), 0)],
        "time_to_accept_hist": [(60, 4), (300, 3), (float("inf"), 0)],
        "tokens_by_role": {"task": 50000, "qa": 10000},
    }

    # Temporarily patch the cache
    original_cache = execution_metrics._cache
    original_timestamp = execution_metrics._cache_timestamp

    try:
        execution_metrics._cache = mock_metrics
        execution_metrics._cache_timestamp = float("inf")  # Never stale

        output = execution_metrics.exposition()

        # Check that the output contains the expected metric names
        assert "task_first_pass_success_total" in output
        assert "task_qa_rounds_histogram" in output
        assert "task_time_to_accept_seconds" in output
        assert "task_tokens_total" in output

        # Check that the output contains the outcome labels
        assert 'outcome="accepted"' in output
        assert 'outcome="corrected"' in output
        assert 'outcome="rejected"' in output
        assert 'outcome="unknown"' in output

    finally:
        # Restore the original cache
        execution_metrics._cache = original_cache
        execution_metrics._cache_timestamp = original_timestamp


def test_mysql_connection_uses_kanban_env():
    """Metrics use the dedicated read-only Kanban DB, not AI_DB_* vars."""
    captured = {}

    class FakeConnection:
        def close(self):
            pass

    def connect(**kwargs):
        captured.update(kwargs)
        return FakeConnection()

    fake_pymysql = SimpleNamespace(
        connect=connect,
        cursors=SimpleNamespace(DictCursor=object()),
    )
    env = {
        "KANBAN_DB_HOST": "db.test",
        "KANBAN_DB_PORT": "3307",
        "KANBAN_DB_USER": "metrics-readonly",
        "KANBAN_DB_PASS": "test-password",
        "KANBAN_DB_NAME": "metrics_test",
        # Conflicting legacy/homelab values must not leak into this connection.
        "MYSQL_HOST": "wrong-host",
        "MYSQL_AI_USER": "wrong-user",
        "MYSQL_AI_PASSWORD": "wrong-password",
        "MYSQL_KANBAN_DB": "wrong-database",
        "AI_DB_USER": "wrong-ai-user",
        "AI_DB_PASS": "wrong-ai-password",
        "AI_DB_NAME": "wrong-ai-database",
    }
    with patch.dict(os.environ, env, clear=True), patch.dict(
        sys.modules, {"pymysql": fake_pymysql}
    ):
        conn = execution_metrics._get_mysql_connection()

    assert conn is not None
    assert captured["host"] == "db.test"
    assert captured["port"] == 3307
    assert captured["user"] == "metrics-readonly"
    assert captured["password"] == "test-password"
    assert captured["database"] == "metrics_test"
    assert captured["charset"] == "utf8mb4"
    assert captured["connect_timeout"] == 5
    assert captured["read_timeout"] == 10
    conn.close()


def test_compute_metrics_quotes_usage_table():
    """The usage table name is quoted for MySQL's reserved-word parser."""
    queries = []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, query):
            queries.append(" ".join(query.split()))

        def fetchall(self):
            return []

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    with patch.object(
        execution_metrics, "_get_mysql_connection", return_value=FakeConnection()
    ):
        metrics = execution_metrics._compute_metrics()

    assert any("FROM `usage`" in query for query in queries)
    task_query = next(query for query in queries if "FROM tasks" in query)
    assert "qa_rounds AS qaRounds" in task_query
    assert "created_at AS createdAt" in task_query
    assert "state_changed_at AS stateChangedAt" in task_query
    usage_query = next(query for query in queries if "FROM `usage`" in query)
    assert "SUM(tokens_in)" in usage_query
    assert "SUM(tokens_out)" in usage_query
    assert metrics["outcome_counts"] == {
        "accepted": 0,
        "corrected": 0,
        "rejected": 0,
        "unknown": 0,
    }


def test_reset_for_tests():
    """reset_for_tests clears the cache."""
    execution_metrics._cache = {"test": "data"}
    execution_metrics._cache_timestamp = 12345

    execution_metrics.reset_for_tests()

    assert execution_metrics._cache == {}
    assert execution_metrics._cache_timestamp == 0.0


if __name__ == "__main__":
    # Simple test runner
    test_functions = [
        test_classify_task_outcome_accepted_first_pass,
        test_classify_task_outcome_accepted_with_qa_rounds,
        test_classify_task_outcome_corrected,
        test_classify_task_outcome_rejected,
        test_classify_task_outcome_unknown,
        test_build_histogram_empty,
        test_build_histogram_single_value,
        test_build_histogram_multiple_values,
        test_mysql_connection_uses_kanban_env,
        test_compute_metrics_quotes_usage_table,
        test_exposition_format,
        test_reset_for_tests,
    ]

    passed = 0
    failed = 0

    for test_func in test_functions:
        try:
            test_func()
            print(f"✓ {test_func.__name__}")
            passed += 1
        except Exception as exc:
            print(f"✗ {test_func.__name__}: {exc}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)