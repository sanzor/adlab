import asyncio
from abc import ABC, abstractmethod

from domain.dto import Checkpoint, FetchPage, RawRecordDto, RecordError, RunStats, RunSummary, ValidatedRecordDto

# Every IO-performing port method accepts an optional cancellation_token. It's forwarded down the
# call chain, not polled — nothing here writes `if cancellation_token.is_set(): ...` loops. Actual
# interruption is native asyncio Task cancellation (cancelling the task running Worker.run() raises
# CancelledError at whatever await is in flight — asyncio.sleep, an httpx request, an asyncpg query
# — with no cooperative checking required). The parameter exists so an adapter backed by a library
# that *does* accept a real cancellation token/deadline (unlike httpx/asyncpg today) has somewhere
# to hand it off, the same way C#'s HttpClient.SendAsync(request, cancellationToken) does.


class RecordFetcher(ABC):
    @abstractmethod
    async def fetch_page(self, page: int, cancellation_token: asyncio.Event | None = None) -> FetchPage: ...


class RecordTransformer(ABC):
    @abstractmethod
    def transform(self, raw: RawRecordDto) -> ValidatedRecordDto | RecordError:
        """Sync — pure validation, no IO, no cancellation_token."""


class DataProvider(ABC):
    """All persistence IO for the pipeline — one port, one adapter, no repository-per-table sprawl."""

    # reads
    @abstractmethod
    async def get_checkpoint(self, source: str, cancellation_token: asyncio.Event | None = None) -> Checkpoint: ...

    @abstractmethod
    async def get_stats(self, cancellation_token: asyncio.Event | None = None) -> RunStats: ...

    @abstractmethod
    async def list_errors(
        self, limit: int, offset: int, cancellation_token: asyncio.Event | None = None
    ) -> list[RecordError]: ...

    # writes
    @abstractmethod
    async def create_run(self, cancellation_token: asyncio.Event | None = None) -> str: ...

    @abstractmethod
    async def commit_page(
        self,
        source: str,
        page: int,
        records: list[ValidatedRecordDto],
        errors: list[RecordError],
        cancellation_token: asyncio.Event | None = None,
    ) -> None:
        """Atomic: upserts records, inserts dead-letters, and advances the checkpoint together."""

    @abstractmethod
    async def complete_run(
        self, run_id: str, summary: RunSummary, cancellation_token: asyncio.Event | None = None
    ) -> None: ...


class Processor(ABC):
    @abstractmethod
    async def process_once(self, cancellation_token: asyncio.Event | None = None) -> RunSummary: ...
