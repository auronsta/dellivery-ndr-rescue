"""Per-API-key token bucket enforcing the TMS 30 requests/minute client budget."""

from __future__ import annotations

import asyncio
from collections import deque
import math
import random
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class _Bucket:
    tokens: float
    last_ms: float
    window: deque[float] = field(default_factory=deque)


class RateLimiter:
    def __init__(
        self,
        *,
        capacity: int = 30,
        per_minute: int = 30,
        now_ms: Callable[[], float] | None = None,
    ) -> None:
        self.capacity = capacity
        self.per_minute = max(1, per_minute)
        self.per_ms = per_minute / 60000.0
        self.now_ms = now_ms or (lambda: time.monotonic() * 1000.0)
        self.buckets: dict[str, _Bucket] = {}

    def _bucket(self, key: str) -> _Bucket:
        b = self.buckets.get(key)
        if b is None:
            b = _Bucket(tokens=float(self.capacity), last_ms=self.now_ms())
            self.buckets[key] = b
        return b

    def reserve(self, key: str) -> int:
        b = self._bucket(key)
        t = self.now_ms()
        while b.window and t - b.window[0] >= 60000.0:
            b.window.popleft()
        elapsed = max(0.0, t - b.last_ms)
        b.tokens = min(float(self.capacity), b.tokens + elapsed * self.per_ms)
        b.last_ms = t
        if len(b.window) >= self.per_minute:
            return max(1, int(math.ceil((b.window[0] + 60000.0) - t)))
        if b.tokens >= 1.0:
            b.tokens -= 1.0
            b.window.append(t)
            return 0
        return int(math.ceil((1.0 - b.tokens) / self.per_ms))

    async def acquire(self, key: str) -> None:
        for _ in range(1000):
            wait_ms = self.reserve(key)
            if wait_ms <= 0:
                return
            await asyncio.sleep((wait_ms + random.randint(0, 49)) / 1000.0)
        raise RuntimeError("Rate limiter stuck")


global_limiter = RateLimiter()
