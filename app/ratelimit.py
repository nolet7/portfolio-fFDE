"""Per-identity token bucket.

This limiter is per process. With several replicas, enforce the same limit at the
gateway or swap this class for a shared (e.g. Redis) implementation; the interface
is deliberately small so that is a drop-in change.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic, max_keys: int = 50_000) -> None:
        self.capacity = float(per_minute)
        self.refill_per_second = per_minute / 60.0
        self.clock = clock
        self.max_keys = max_keys
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> int:
        """Consume one token. Returns 0 when allowed, otherwise seconds until retry."""
        now = self.clock()
        with self._lock:
            tokens, updated = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - updated) * self.refill_per_second)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                allowed = 0
            else:
                self._buckets[key] = (tokens, now)
                allowed = max(1, math.ceil((1 - tokens) / self.refill_per_second))
            if len(self._buckets) > self.max_keys:
                self._evict(now)
            return allowed

    def _evict(self, now: float) -> None:
        full_after = self.capacity / self.refill_per_second
        stale = [k for k, (_, updated) in self._buckets.items() if now - updated > full_after]
        for key in stale:
            del self._buckets[key]
