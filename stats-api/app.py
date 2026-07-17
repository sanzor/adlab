import json
import os
from contextlib import asynccontextmanager
from datetime import datetime

import asyncpg
from fastapi import FastAPI, Query
from pydantic import BaseModel

DATABASE_URL = os.environ["DATABASE_URL"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await asyncpg.create_pool(DATABASE_URL)
    yield
    await app.state.pool.close()


app = FastAPI(
    title="stats-api",
    description=(
        "Read-only reporting over the ingestion pipeline's Postgres store — how many records "
        "were loaded successfully, which ones were isolated as errors and why, and the status "
        "of the most recent run."
    ),
    version="1.0.0",
    openapi_tags=[
        {"name": "reporting", "description": "Aggregate counts and dead-lettered records."},
        {"name": "health", "description": "Liveness/status."},
    ],
    lifespan=lifespan,
)


class StatsResponse(BaseModel):
    records_loaded: int
    records_errored: int
    last_run_at: datetime | None
    last_run_status: str | None


class ErrorRecord(BaseModel):
    source_record_id: str | None
    raw_payload: dict
    reason: str
    page: int | None
    occurred_at: datetime


@app.get(
    "/stats",
    response_model=StatsResponse,
    summary="Ingestion totals",
    description="Total records loaded vs. isolated as errors, and the status of the most recent run.",
    tags=["reporting"],
)
async def get_stats() -> StatsResponse:
    async with app.state.pool.acquire() as conn:
        records_loaded = await conn.fetchval("select count(*) from records")
        records_errored = await conn.fetchval("select count(*) from dead_letter_errors")
        last_run = await conn.fetchrow(
            "select finished_at, status from ingestion_runs order by id desc limit 1"
        )
    return StatsResponse(
        records_loaded=records_loaded,
        records_errored=records_errored,
        last_run_at=last_run["finished_at"] if last_run else None,
        last_run_status=last_run["status"] if last_run else None,
    )


@app.get(
    "/errors",
    response_model=list[ErrorRecord],
    summary="Isolated (dead-lettered) records",
    description="Records that failed schema validation, most recent first. `reason` explains why each was rejected.",
    tags=["reporting"],
)
async def list_errors(
    limit: int = Query(50, ge=1, le=500, description="Max rows to return."),
    offset: int = Query(0, ge=0, description="Rows to skip, for paging through results."),
) -> list[ErrorRecord]:
    async with app.state.pool.acquire() as conn:
        rows = await conn.fetch(
            """
            select source_record_id, raw_payload, reason, page, occurred_at
            from dead_letter_errors
            order by id desc
            limit $1 offset $2
            """,
            limit,
            offset,
        )
    return [
        ErrorRecord(
            source_record_id=row["source_record_id"],
            raw_payload=json.loads(row["raw_payload"]),
            reason=row["reason"],
            page=row["page"],
            occurred_at=row["occurred_at"],
        )
        for row in rows
    ]


@app.get("/health", summary="Liveness check", tags=["health"])
async def health():
    return {"status": "ok"}
