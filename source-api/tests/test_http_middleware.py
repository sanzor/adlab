import asyncio
import json
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from middlewares.http_middleware import create_fault_injection_middleware, create_rate_limit_middleware


def _request(path: str, client_host: str = "127.0.0.1") -> Request:
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
        "client": (client_host, 12345),
        "server": ("testserver", 80),
    }
    return Request(scope)


@dataclass
class _RateLimitResult:
    allowed: bool
    retry_after_seconds: float


class FakeRateLimiter:
    def __init__(self, result: _RateLimitResult):
        self.result = result
        self.calls: list[str] = []

    def check(self, key: str) -> _RateLimitResult:
        self.calls.append(key)
        return self.result


class FakeFaultInjector:
    def __init__(self, should_fail: bool):
        self.should_fail = should_fail
        self.calls = 0

    def should_fail_request(self) -> bool:
        self.calls += 1
        return self.should_fail


def test_rate_limit_middleware_returns_429_without_calling_next():
    middleware = create_rate_limit_middleware(FakeRateLimiter(_RateLimitResult(False, 1.25)))
    next_called = False

    async def call_next(request):
        nonlocal next_called
        next_called = True
        return JSONResponse({"ok": True})

    response = asyncio.run(middleware(_request("/records/export"), call_next))

    assert response.status_code == 429
    assert json.loads(response.body.decode()) == {"detail": "rate limit exceeded"}
    assert response.headers["retry-after"] == "1.25"
    assert not next_called


def test_rate_limit_middleware_passes_allowed_requests_through():
    limiter = FakeRateLimiter(_RateLimitResult(True, 0.0))
    middleware = create_rate_limit_middleware(limiter)

    async def call_next(request):
        return JSONResponse({"path": request.url.path})

    response = asyncio.run(middleware(_request("/health", client_host="10.0.0.8"), call_next))

    assert response.status_code == 200
    assert json.loads(response.body.decode()) == {"path": "/health"}
    assert limiter.calls == ["10.0.0.8"]


def test_fault_injection_middleware_returns_503_for_failed_export_request():
    injector = FakeFaultInjector(should_fail=True)
    middleware = create_fault_injection_middleware(injector)
    next_called = False

    async def call_next(request):
        nonlocal next_called
        next_called = True
        return JSONResponse({"ok": True})

    response = asyncio.run(middleware(_request("/records/export"), call_next))

    assert response.status_code == 503
    assert json.loads(response.body.decode()) == {"detail": "transient failure, retry"}
    assert injector.calls == 1
    assert not next_called


def test_fault_injection_middleware_skips_non_export_paths():
    injector = FakeFaultInjector(should_fail=True)
    middleware = create_fault_injection_middleware(injector)

    async def call_next(request):
        return JSONResponse({"path": request.url.path})

    response = asyncio.run(middleware(_request("/health"), call_next))

    assert response.status_code == 200
    assert json.loads(response.body.decode()) == {"path": "/health"}
    assert injector.calls == 0


def test_fault_injection_middleware_allows_export_when_injector_does_not_fail():
    injector = FakeFaultInjector(should_fail=False)
    middleware = create_fault_injection_middleware(injector)

    async def call_next(request):
        return JSONResponse({"ok": True})

    response = asyncio.run(middleware(_request("/records/export"), call_next))

    assert response.status_code == 200
    assert json.loads(response.body.decode()) == {"ok": True}
    assert injector.calls == 1
