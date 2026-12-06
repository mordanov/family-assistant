import time
from collections import deque

from app.core.errors import ApiError, ErrorCode


class RateLimiter:
    """Per-process sliding-window limiter for unauthenticated or high-frequency endpoints.

    Persistent lockouts (failed admin logins and code attempts) are counted from audit events;
    this limiter only bounds request volume per client.
    """

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, window_seconds: float) -> None:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            retry_after = max(1, int(hits[0] + window_seconds - now) + 1)
            raise ApiError(
                429,
                ErrorCode.RATE_LIMITED,
                "Too many requests",
                headers={"Retry-After": str(retry_after)},
            )
        hits.append(now)
        if len(self._hits) > 10_000:
            self._prune(now - window_seconds)

    def _prune(self, cutoff: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            del self._hits[key]
