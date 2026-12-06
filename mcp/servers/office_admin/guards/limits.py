"""Rate limiting — token buckets (requirements §4).

Global bucket (default 60 calls/min across all tools) + per-tool bucket for
the expensive ones (mail.read_message: 20/min). On exhaustion: structured
RATE_LIMITED with retry_after_ms — never a crash, never a silent pass.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class _Bucket:
    capacity: float
    refill_per_sec: float
    _tokens: float = field(init=False)
    _last: float = field(init=False, default=0.0)

    def __post_init__(self) -> None:
        self._tokens = self.capacity
        self._last = time.monotonic()

    def take(self) -> tuple[bool, int]:
        """Consume one token. Returns (allowed, retry_after_ms)."""
        now = time.monotonic()
        self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.refill_per_sec)
        self._last = now
        if self._tokens >= 1:
            self._tokens -= 1
            return True, 0
        wait_s = (1 - self._tokens) / self.refill_per_sec
        return False, int(wait_s * 1000) + 1


class RateLimiter:
    def __init__(self, global_per_min: int, per_tool: dict[str, int] | None = None) -> None:
        self.global_bucket = _Bucket(capacity=global_per_min, refill_per_sec=global_per_min / 60.0)
        self.per_tool: dict[str, _Bucket] = {}
        for tool, per_min in (per_tool or {}).items():
            self.per_tool[tool] = _Bucket(capacity=per_min, refill_per_sec=per_min / 60.0)

    def allow(self, tool: str) -> tuple[bool, int]:
        ok, retry = self.global_bucket.take()
        if not ok:
            return False, retry
        bucket = self.per_tool.get(tool)
        if bucket is not None:
            ok, retry = bucket.take()
            if not ok:
                return False, retry
        return True, 0