"""Rate limits for public endpoints (SEC-07): a sliding one-minute window per key.

Keys are ``"chat-ip:<ip>"``, ``"chat-conv:<conversation id>"`` and ``"auth-ip:<ip>"``. The
counters live in this process: the local demo runs one API process. Several workers or hosts
would need a shared store (Redis); that is a hosting-session item, not P1.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, window: float = 60.0) -> None:
        self._clock = clock
        self._window = window
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int) -> bool:
        """Count one hit for ``key``; False if it is over ``limit`` hits in the window."""
        if limit <= 0:
            return True  # 0 = no limit (tests, local debugging)
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            if len(self._hits) > 50_000:  # drop idle keys so memory stays bounded
                self._prune(now)
            return True

    def _prune(self, now: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or now - v[-1] >= self._window]:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
