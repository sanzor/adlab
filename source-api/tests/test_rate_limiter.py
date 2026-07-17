from rate_limiter import TokenBucketRateLimiter


class FakeClock:
    def __init__(self, start: float = 0.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_allows_requests_within_capacity():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(capacity=3, refill_per_second=1, clock=clock)

    for _ in range(3):
        result = limiter.check("client-a")
        assert result.allowed

    result = limiter.check("client-a")
    assert not result.allowed
    assert result.retry_after_seconds > 0


def test_refills_over_time():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(capacity=1, refill_per_second=1, clock=clock)

    assert limiter.check("client-a").allowed
    assert not limiter.check("client-a").allowed

    clock.advance(1.0)
    assert limiter.check("client-a").allowed


def test_keys_are_independent():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(capacity=1, refill_per_second=1, clock=clock)

    assert limiter.check("client-a").allowed
    assert not limiter.check("client-a").allowed
    assert limiter.check("client-b").allowed


def test_retry_after_is_positive_when_blocked():
    clock = FakeClock()
    limiter = TokenBucketRateLimiter(capacity=1, refill_per_second=0.5, clock=clock)

    assert limiter.check("client-a").allowed
    result = limiter.check("client-a")
    assert not result.allowed
    assert result.retry_after_seconds == 2.0
