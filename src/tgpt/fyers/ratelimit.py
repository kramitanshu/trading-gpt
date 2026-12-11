"""Thread-safe sliding-window rate limiter shared by all download workers."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable


class DailyLimitReached(RuntimeError):
    pass


class RateLimiter:
    def __init__(
        self,
        per_second: int,
        per_minute: int,
        per_day: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.windows = [(1.0, per_second), (60.0, per_minute)]
        self.per_day = per_day
        self.day_count = 0
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()
        self._clock = clock
        self._sleep = sleep

    def acquire(self) -> None:
        """Block until a request is allowed, then record it."""
        while True:
            with self._lock:
                now = self._clock()
                while self._calls and now - self._calls[0] >= 60.0:
                    self._calls.popleft()
                wait = 0.0
                for window, cap in self.windows:
                    recent = [t for t in self._calls if now - t < window]
                    if len(recent) >= cap:
                        oldest_blocking = recent[len(recent) - cap]
                        wait = max(wait, window - (now - oldest_blocking))
                if wait <= 0:
                    if self.per_day is not None and self.day_count >= self.per_day:
                        raise DailyLimitReached(f"Daily request budget of {self.per_day} used up")
                    self._calls.append(now)
                    self.day_count += 1
                    return
            self._sleep(wait + 0.01)
