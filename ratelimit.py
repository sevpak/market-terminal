"""Shared in-memory per-key rate limiter. In-memory is safe here specifically
because this app runs gunicorn with a single worker process
(--workers 1 --threads 4, see docs/engineering-notes.md) -- revisit if that ever changes to
multiple workers."""

import threading
import time


class RateLimiter:
    def __init__(self, max_attempts: int, window_seconds: int):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._log: dict[str, list[float]] = {}

    def check(self, key: str) -> bool:
        """Returns True iff `key` should be rejected as rate-limited;
        otherwise records this attempt and returns False. Rejected attempts
        are not recorded, so this is a plain sliding window."""
        now = time.monotonic()
        with self._lock:
            attempts = self._log.setdefault(key, [])
            attempts[:] = [t for t in attempts if now - t < self.window_seconds]
            if len(attempts) >= self.max_attempts:
                return True
            attempts.append(now)
            return False

    def evict_stale(self) -> None:
        """Drop keys whose attempt list is now empty -- without this, every
        distinct IP that has ever called check() once leaves a permanent dict
        entry for the life of the process (see issue #145)."""
        now = time.monotonic()
        with self._lock:
            for key in [k for k, attempts in self._log.items()
                        if not [t for t in attempts if now - t < self.window_seconds]]:
                del self._log[key]
