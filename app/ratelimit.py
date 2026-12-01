"""Tiny in-memory sliding-window limiter. Fine for one server process;
use Redis if you ever run several."""
import threading
import time
from collections import defaultdict, deque


class SlidingWindow:
    def __init__(self, max_events: int, window_seconds: float):
        self.max_events = max_events
        self.window = window_seconds
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key, now):
        q = self._events[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_events

    def record(self, key) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def reset(self, key) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


create_limiter = SlidingWindow(10, 600)       # room creations per IP
join_limiter = SlidingWindow(10, 60)          # join attempts per IP
reclaim_fail_limiter = SlidingWindow(5, 900)  # failed reclaims per code+name


def clear_all() -> None:
    for limiter in (create_limiter, join_limiter, reclaim_fail_limiter):
        limiter.clear()
