"""Tiny in-process TTL cache for read-model counts that are expensive to
recompute (full-collection counts/aggregates) but don't need to be real-time
-- the dashboard tiles and the System Stats snapshot. Per-process only, which
is fine here: the API is a single uvicorn worker, and a stale number for a few
seconds is the whole point."""

import threading
import time


class TTLCache:
    def __init__(self, ttl_seconds: float, max_entries: int = 256):
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._entries: dict = {}
        self._lock = threading.Lock()

    def get_or_compute(self, key, compute):
        now = time.monotonic()
        with self._lock:
            hit = self._entries.get(key)
            if hit and hit[0] > now:
                return hit[1]
        # Computed outside the lock so one slow query doesn't block every
        # other cache key; two concurrent misses on the same key just both
        # compute, which is harmless for read-only counts.
        value = compute()
        with self._lock:
            if len(self._entries) >= self.max_entries:
                self._entries = {
                    k: v for k, v in self._entries.items() if v[0] > now
                }
                if len(self._entries) >= self.max_entries:
                    self._entries.clear()
            self._entries[key] = (time.monotonic() + self.ttl, value)
        return value
