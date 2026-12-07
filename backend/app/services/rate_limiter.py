import time
from collections import defaultdict, deque
from threading import Lock

from app.config import get_settings


class SlidingWindowRateLimiter:
    """In-memory per-user sliding window rate limiter (protects Gemini free tier)."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_settings = get_settings()
chat_rate_limiter = SlidingWindowRateLimiter(_settings.chat_rate_limit_per_min, 60)
report_rate_limiter = SlidingWindowRateLimiter(_settings.report_rate_limit_per_min, 60)
