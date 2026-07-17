import asyncio
from datetime import datetime, timezone

from domain.dto import Checkpoint, FetchPage, RawRecordDto, RecordError, RunStats, RunSummary, ValidatedRecordDto
from domain.exceptions import ExtractionError
from domain.ports import DataProvider, RecordFetcher, RecordTransformer


class FakeRecordFetcher(RecordFetcher):
    """Scripted by page number. Raises ExtractionError for any page listed in fail_pages,
    simulating a fetcher that has exhausted its retry budget."""

    def __init__(self, pages: dict[int, FetchPage], fail_pages: set[int] | None = None):
        self._pages = pages
        self._fail_pages = fail_pages or set()
        self.calls: list[int] = []

    async def fetch_page(self, page: int, cancellation_token: asyncio.Event | None = None) -> FetchPage:
        self.calls.append(page)
        if page in self._fail_pages:
            raise ExtractionError(f"page {page}: exhausted retries")
        return self._pages[page]


class FakeRecordTransformer(RecordTransformer):
    """Any raw record whose id is missing or starts with 'bad-' becomes a RecordError."""

    def transform(self, raw: RawRecordDto):
        if raw.id is None or raw.id.startswith("bad-"):
            return RecordError(
                source_record_id=raw.id, raw_payload=raw.payload, reason="fake: marked bad", page=raw.page
            )
        return ValidatedRecordDto(id=raw.id, payload=raw.payload, updated_at=datetime.now(timezone.utc))


class FakeDataProvider(DataProvider):
    """In-memory stand-in. commit_page mimics the atomic real behavior closely enough for
    processor-level assertions — the actual atomicity/upsert semantics are Postgres's job,
    covered separately by integration tests, not here."""

    def __init__(self, last_page: int = 0):
        self.checkpoint = Checkpoint(source="fake", last_page=last_page)
        self.committed_pages: list[tuple[int, list[ValidatedRecordDto], list[RecordError]]] = []
        self.completed_runs: list[RunSummary] = []
        self._next_run_id = 1

    async def get_checkpoint(self, source: str, cancellation_token: asyncio.Event | None = None) -> Checkpoint:
        return self.checkpoint

    async def get_stats(self, cancellation_token: asyncio.Event | None = None) -> RunStats:
        raise NotImplementedError("not exercised by processor tests")

    async def list_errors(
        self, limit: int, offset: int, cancellation_token: asyncio.Event | None = None
    ) -> list[RecordError]:
        raise NotImplementedError("not exercised by processor tests")

    async def create_run(self, cancellation_token: asyncio.Event | None = None) -> str:
        run_id = str(self._next_run_id)
        self._next_run_id += 1
        return run_id

    async def commit_page(
        self,
        source: str,
        page: int,
        records: list[ValidatedRecordDto],
        errors: list[RecordError],
        cancellation_token: asyncio.Event | None = None,
    ) -> None:
        self.committed_pages.append((page, list(records), list(errors)))
        self.checkpoint = Checkpoint(source=source, last_page=page)

    async def complete_run(
        self, run_id: str, summary: RunSummary, cancellation_token: asyncio.Event | None = None
    ) -> None:
        self.completed_runs.append(summary)
