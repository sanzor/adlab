from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    retry_after_seconds: float


class TokenBucketRateLimiter:
    """Per-key token bucket. Keyed by client IP in source-api, no auth/identity needed."""

    def __init__(self, capacity: int, refill_per_second: float, clock: Callable[[], float] | None = None):
        self._capacity = capacity
        self._refill_per_second = refill_per_second
        self._clock = clock or _default_clock
        self._buckets: dict[str, tuple[float, float]] = {}

    def check(self, key: str) -> RateLimitResult:
        now = self._clock()
        tokens, last_refill = self._buckets.get(key, (float(self._capacity), now))
        tokens = min(self._capacity, tokens + (now - last_refill) * self._refill_per_second)

        if tokens < 1:
            retry_after = (1 - tokens) / self._refill_per_second
            self._buckets[key] = (tokens, now)
            return RateLimitResult(allowed=False, retry_after_seconds=retry_after)

        self._buckets[key] = (tokens - 1, now)
        return RateLimitResult(allowed=True, retry_after_seconds=0.0)


def _default_clock() -> float:
    import time
    return time.monotonic()
