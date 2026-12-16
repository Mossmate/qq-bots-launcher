"""Per-address failure limiting for authentication and pairing attempts."""

from __future__ import annotations

import threading
import time
from collections import deque


class FailureLimiter:
    def __init__(
        self,
        max_failures: int = 10,
        window_seconds: float = 60.0,
        block_seconds: float = 120.0,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.block_seconds = block_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = {}
        self._blocked_until: dict[str, float] = {}

    def _cleanup(self, ip: str, now: float) -> deque[float]:
        bucket = self._failures.get(ip)
        if bucket is None:
            bucket = deque()
            self._failures[ip] = bucket
        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()
        return bucket

    def blocked_for(self, ip: str) -> int:
        now = time.monotonic()
        with self._lock:
            until = self._blocked_until.get(ip)
            if until is not None:
                if now < until:
                    return max(1, int(until - now + 0.999))
                self._blocked_until.pop(ip, None)
                self._failures.pop(ip, None)
            return 0

    def record_failure(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            bucket = self._cleanup(ip, now)
            bucket.append(now)
            if len(bucket) >= self.max_failures:
                self._blocked_until[ip] = now + self.block_seconds
                self._failures.pop(ip, None)

    def record_success(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
            self._blocked_until.pop(ip, None)
