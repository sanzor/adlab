import asyncio
import json
import logging

import httpx
from tenacity import AsyncRetrying, RetryError, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from domain.dto import FetchPage, RawRecordDto
from domain.exceptions import ExtractionError
from domain.ports import RecordFetcher

logger = logging.getLogger(__name__)


class _TransientHttpError(Exception):
    """5xx or a network-level failure — bounded, backed-off retries via tenacity."""


class HttpRecordFetcher(RecordFetcher):
    """Calls source-api's paginated export endpoint. Owns all retry/backoff/429 mechanics —
    the domain layer doesn't know (or care) that the source is even HTTP.

    cancellation_token is accepted (see domain/ports.py) but not polled: httpx doesn't take a
    cancellation token the way C#'s HttpClient.SendAsync does, so there's nothing native to hand
    it to. Interruption instead comes for free from asyncio — cancelling the enclosing Task raises
    CancelledError out of whatever's in flight here (the httpx call, or the plain asyncio.sleep
    used for backoff/429 waits below), no manual checking required."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        max_attempts: int = 6,
        initial_backoff: float = 0.5,
        max_backoff: float = 15.0,
    ):
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._max_attempts = max_attempts
        self._initial_backoff = initial_backoff
        self._max_backoff = max_backoff

    async def fetch_page(self, page: int, cancellation_token: asyncio.Event | None = None) -> FetchPage:
        while True:
            response = await self._get_with_backoff(page)

            if response.status_code == 429:
                # Expected steady-state behavior of the source, not a failure — sleep exactly what
                # it asks for and retry, uncounted against the transient-failure retry budget.
                retry_after = float(response.headers.get("Retry-After", "1"))
                await asyncio.sleep(retry_after)
                continue

            return self._parse_response(page, response)

    async def _get_with_backoff(self, page: int) -> httpx.Response:
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_attempts),
                wait=wait_exponential_jitter(initial=self._initial_backoff, max=self._max_backoff),
                retry=retry_if_exception_type(_TransientHttpError),
                reraise=True,
            ):
                with attempt:
                    return await self._get_once(page)
        except (_TransientHttpError, RetryError) as exc:
            raise ExtractionError(f"page {page}: exhausted retry budget ({exc})") from exc
        raise AssertionError("unreachable")  # AsyncRetrying always returns or raises

    async def _get_once(self, page: int) -> httpx.Response:
        try:
            response = await self._client.get(f"{self._base_url}/records/export", params={"page": page})
        except httpx.TransportError as exc:
            raise _TransientHttpError(str(exc)) from exc

        if response.status_code >= 500:
            raise _TransientHttpError(f"status {response.status_code}")

        return response

    @staticmethod
    def _parse_response(page: int, response: httpx.Response) -> FetchPage:
        response.raise_for_status()  # anything else unexpected (4xx) is a real bug, not transient
        lines = [line for line in response.text.splitlines() if line.strip()]
        records = [RawRecordDto(id=data.get("id"), payload=data, page=page) for data in (json.loads(line) for line in lines)]
        has_more = response.headers.get("X-Has-More", "false").lower() == "true"
        return FetchPage(page=page, records=records, has_more=has_more)
