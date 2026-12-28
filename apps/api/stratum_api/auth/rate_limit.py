"""Thread-safe bounded sliding-window rate limiter for login attempts."""

import threading
import time
from collections import deque


class LoginRateLimiter:
    """Per-key sliding-window attempt limiter (local single-node defense)."""

    def __init__(self, max_attempts: int, window_seconds: int, max_keys: int = 4096) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return False
            self._prune(bucket, now)
            return len(bucket) >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._buckets) >= self.max_keys and key not in self._buckets:
                # Evict oldest key to keep memory bounded
                oldest_key = next(iter(self._buckets))
                del self._buckets[oldest_key]
            bucket = self._buckets.setdefault(key, deque())
            self._prune(bucket, now)
            bucket.append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._buckets.pop(key, None)
