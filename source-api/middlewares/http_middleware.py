from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from fault_injector import FaultInjector
from rate_limiter import TokenBucketRateLimiter


def create_rate_limit_middleware(
    rate_limiter: TokenBucketRateLimiter,
) -> Callable[[Request, Callable[[Request], Awaitable[Any]]], Awaitable[Any]]:
    async def rate_limit_middleware(request: Request, call_next: Callable[[Request], Awaitable[Any]]):
        client_ip = request.client.host if request.client else "unknown"
        result = rate_limiter.check(client_ip)
        if not result.allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "rate limit exceeded"},
                headers={"Retry-After": str(round(result.retry_after_seconds, 2))},
            )
        return await call_next(request)

    return rate_limit_middleware


def create_fault_injection_middleware(
    fault_injector: FaultInjector,
) -> Callable[[Request, Callable[[Request], Awaitable[Any]]], Awaitable[Any]]:
    async def fault_injection_middleware(request: Request, call_next: Callable[[Request], Awaitable[Any]]):
        if request.url.path == "/records/export" and fault_injector.should_fail_request():
            return JSONResponse(status_code=503, content={"detail": "transient failure, retry"})
        return await call_next(request)

    return fault_injection_middleware
