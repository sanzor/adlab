import asyncio
import json

import asyncpg

from domain.dto import Checkpoint, RecordError, RunStats, RunSummary, ValidatedRecordDto
from domain.ports import DataProvider


class PostgresDataProvider(DataProvider):
    """The only class touching SQL. Owns the pool; commit_page wraps its three writes in one
    transaction — that's where the atomicity guarantee lives (see ARCHITECTURE.md §3).

    cancellation_token is accepted on every method (see domain/ports.py) but unused: asyncpg has
    no equivalent of a cancellation token either, so like HttpRecordFetcher this relies on native
    asyncio Task cancellation to interrupt an in-flight query."""

    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def get_checkpoint(self, source: str, cancellation_token: asyncio.Event | None = None) -> Checkpoint:
        row = await self._pool.fetchrow(
            "select last_page from ingestion_checkpoint where source = $1", source
        )
        return Checkpoint(source=source, last_page=row["last_page"] if row else 0)

    async def get_stats(self, cancellation_token: asyncio.Event | None = None) -> RunStats:
        async with self._pool.acquire() as conn:
            records_loaded = await conn.fetchval("select count(*) from records")
            records_errored = await conn.fetchval("select count(*) from dead_letter_errors")
            last_run = await conn.fetchrow(
                "select finished_at, status from ingestion_runs order by id desc limit 1"
            )
        return RunStats(
            records_loaded=records_loaded,
            records_errored=records_errored,
            last_run_at=last_run["finished_at"] if last_run else None,
            last_run_status=last_run["status"] if last_run else None,
        )

    async def list_errors(
        self, limit: int, offset: int, cancellation_token: asyncio.Event | None = None
    ) -> list[RecordError]:
        rows = await self._pool.fetch(
            """
            select source_record_id, raw_payload, reason, page
            from dead_letter_errors
            order by id desc
            limit $1 offset $2
            """,
            limit,
            offset,
        )
        return [
            RecordError(
                source_record_id=row["source_record_id"],
                raw_payload=json.loads(row["raw_payload"]),
                reason=row["reason"],
                page=row["page"],
            )
            for row in rows
        ]

    async def create_run(self, cancellation_token: asyncio.Event | None = None) -> str:
        run_id = await self._pool.fetchval(
            "insert into ingestion_runs (started_at, status) values (now(), 'running') returning id"
        )
        return str(run_id)

    async def commit_page(
        self,
        source: str,
        page: int,
        records: list[ValidatedRecordDto],
        errors: list[RecordError],
        cancellation_token: asyncio.Event | None = None,
    ) -> None:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                for record in records:
                    await conn.execute(
                        """
                        insert into records (id, payload, updated_at)
                        values ($1, $2::jsonb, $3)
                        on conflict (id) do update
                            set payload = excluded.payload,
                                updated_at = excluded.updated_at
                        where records.updated_at < excluded.updated_at
                        """,
                        record.id,
                        json.dumps(record.payload),
                        record.updated_at,
                    )
                for error in errors:
                    await conn.execute(
                        """
                        insert into dead_letter_errors (source_record_id, raw_payload, reason, page)
                        values ($1, $2::jsonb, $3, $4)
                        on conflict (source_record_id, page, reason) do nothing
                        """,
                        error.source_record_id,
                        json.dumps(error.raw_payload),
                        error.reason,
                        error.page,
                    )
                await conn.execute(
                    """
                    insert into ingestion_checkpoint (source, last_page, updated_at)
                    values ($1, $2, now())
                    on conflict (source) do update
                        set last_page = excluded.last_page, updated_at = now()
                    """,
                    source,
                    page,
                )

    async def complete_run(
        self, run_id: str, summary: RunSummary, cancellation_token: asyncio.Event | None = None
    ) -> None:
        await self._pool.execute(
            """
            update ingestion_runs
            set finished_at = $2, status = $3, pages_processed = $4,
                records_loaded = $5, records_errored = $6
            where id = $1
            """,
            int(run_id),
            summary.finished_at,
            summary.status,
            summary.pages_processed,
            summary.records_loaded,
            summary.records_errored,
        )
