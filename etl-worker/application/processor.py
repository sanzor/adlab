import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from domain.dto import RecordError, RunSummary, ValidatedRecordDto
from domain.exceptions import ExtractionError
from domain.ports import DataProvider, Processor, RecordFetcher, RecordTransformer

logger = logging.getLogger(__name__)


@dataclass
class _RunTotals:
    status: str = "completed"
    pages_processed: int = 0
    records_loaded: int = 0
    records_errored: int = 0


class EtlProcessor(Processor):
    """The orchestrator. Depends only on the three IO ports — no HTTP, no Postgres, no FastAPI.

    cancellation_token is accepted and forwarded to every IO call, never polled here — see
    domain/ports.py for why. There's no while-loop gated on it; the pipeline below just runs
    until the pages run out (or extraction fails), and relies on native asyncio Task cancellation
    for interruption."""

    def __init__(
        self,
        fetcher: RecordFetcher,
        transformer: RecordTransformer,
        data: DataProvider,
        source_name: str,
    ):
        self._record_fetcher_service = fetcher
        self._transformer = transformer
        self._data_provider = data
        self._source_name = source_name

    async def process_once(self, cancellation_token: asyncio.Event | None = None) -> RunSummary:
        run_id = await self._data_provider.create_run(cancellation_token)
        started_at = datetime.now(timezone.utc)

        start_page = await self._next_page(cancellation_token)
        totals = await self._drain_pages(start_page, cancellation_token)

        summary = self._summarize_run(run_id, started_at, totals)
        await self._data_provider.complete_run(run_id, summary, cancellation_token)
        return summary

    async def _next_page(self, cancellation_token: asyncio.Event | None) -> int:
        checkpoint = await self._data_provider.get_checkpoint(self._source_name, cancellation_token)
        return checkpoint.last_page + 1

    async def _drain_pages(self, start_page: int, cancellation_token: asyncio.Event | None) -> _RunTotals:
        """Walks pages from start_page until the source runs out or extraction fails. Not a
        cancellation-check loop — this is the actual pagination business logic."""
        totals = _RunTotals()
        page = start_page

        while True:
            try:
                fetched = await self._record_fetcher_service.fetch_page(page, cancellation_token)
            except ExtractionError:
                logger.warning("extraction failed for source=%s page=%s, stopping run", self._source_name, page)
                totals.status = "partial_failure"
                break

            valid, errors = self._split(fetched.records)
            await self._data_provider.commit_page(self._source_name, page, valid, errors, cancellation_token)
            # commit_page is atomic internally — records, dead-letters, and the checkpoint move together.

            totals.pages_processed += 1
            totals.records_loaded += len(valid)
            totals.records_errored += len(errors)

            if not fetched.has_more:
                break
            page += 1

        return totals

    def _split(self, raw_records) -> tuple[list[ValidatedRecordDto], list[RecordError]]:
        valid: list[ValidatedRecordDto] = []
        errors: list[RecordError] = []
        for raw in raw_records:
            result = self._transformer.transform(raw)  # sync — no IO
            (valid if isinstance(result, ValidatedRecordDto) else errors).append(result)
        return valid, errors

    def _summarize_run(self, run_id: str, started_at: datetime, totals: _RunTotals) -> RunSummary:
        return RunSummary(
            run_id=run_id,
            started_at=started_at,
            finished_at=datetime.now(timezone.utc),
            status=totals.status,
            pages_processed=totals.pages_processed,
            records_loaded=totals.records_loaded,
            records_errored=totals.records_errored,
        )
