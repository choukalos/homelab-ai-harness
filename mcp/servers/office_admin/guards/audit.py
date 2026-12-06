"""Audit log — JSONL append of every tool call (requirements §5).

Line shape (forward-compatible: args is a free-form JSON blob so the future
write-phase can add pending-action objects without a migration):

    {"ts": "...", "tool": "...", "args": {...}, "duration_ms": 142,
     "bytes_returned": 18342, "caller": "mcp"}

Rotation: size-based at AUDIT_MAX_BYTES (default 10 MB) -> audit.jsonl.1,
.2, ... ; retention: drop rotated files older than AUDIT_RETENTION_DAYS
(default 7). Append-only by construction — no tool ever reads this file.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


class AuditLogger:
    def __init__(self, directory: str, max_bytes: int = 10 * 1024 * 1024,
                 retention_days: int = 7) -> None:
        self.dir = Path(directory)
        self.max_bytes = max_bytes
        self.retention = timedelta(days=retention_days)
        self.path = self.dir / "audit.jsonl"

    def _rotate(self) -> None:
        if not self.path.exists() or self.path.stat().st_size < self.max_bytes:
            return
        # Drop the oldest, shift .1 <- .2 <- ... <- .8, then live -> .1.
        (self.dir / "audit.jsonl.9").unlink(missing_ok=True)
        for i in range(8, 0, -1):
            src = self.dir / f"audit.jsonl.{i}"
            if src.exists():
                src.replace(self.dir / f"audit.jsonl.{i + 1}")
        self.path.replace(self.dir / "audit.jsonl.1")

    def _prune(self) -> None:
        cutoff = datetime.now(timezone.utc) - self.retention
        for p in self.dir.glob("audit.jsonl.*"):
            try:
                mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
                if mtime < cutoff:
                    p.unlink(missing_ok=True)
            except OSError:
                pass

    def log(self, tool: str, args: dict | None, duration_ms: int,
            bytes_returned: int, caller: str = "mcp") -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._rotate()
            self._prune()
            line = {
                "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "tool": tool,
                "args": args or {},
                "duration_ms": duration_ms,
                "bytes_returned": bytes_returned,
                "caller": caller,
            }
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, default=str) + "\n")
        except OSError:
            # Audit failure must never break the tool call path, but must be
            # loud in the container log (stdout) for the human inspecting it.
            print(f"AUDIT WRITE FAILED: {tool}", flush=True)