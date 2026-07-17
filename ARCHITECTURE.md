# Architecture — Data Ingestion Pipeline (ETL)

## 1. Overview

Four containers, `docker compose up`:

```mermaid
flowchart LR
    subgraph src["source-api"]
        RL["rate limit"] --> FAULT["fault injection"] --> DL["GET /records/export?page=N\n(NDJSON)"]
    end
    subgraph worker["etl-worker (timer loop)"]
        EX[extract] --> TR[transform] --> LD[load: upsert + dead-letter + checkpoint]
    end
    subgraph db["Postgres"]
        T1[(records)]; T2[(dead_letter_errors)]; T3[(ingestion_checkpoint)]; T4[(ingestion_runs)]
    end
    subgraph stats["stats-api"]
        S1["GET /stats, /errors"]
    end
    worker -- "retry + backoff" --> src
    LD --> db
    stats -- "read-only" --> db
```

- **source-api** — the simulated external system: paginated export, rate limiting, injected transient failures/malformed/duplicate records (req #6).
- **etl-worker** — the console app. A timer loop, not a request handler, that extracts/validates/loads on an interval.
- **postgres** — output data, dead-letters, and checkpoint/run state in one engine.
- **stats-api** — thin read-only API satisfying req #17 ("query how many records loaded / isolated"). Separate from the worker so the worker stays a pure background process with no HTTP server of its own.

## 2. source-api

`GET /records/export?page=N` returns one page as NDJSON. The dataset (~5k records) is generated once at startup and pages are immutable from then on — same page number always returns the same content.

**Why paginated, not one big file:** a single "download everything" endpoint makes "retry without bringing down the pipeline" (req #14) meaningless — nothing partial to retry. Pagination gives file-based delivery the same retry granularity a queue would give for free: a failure on page 7 only costs a retry of page 7.

- **Rate limiting** — token bucket keyed by client IP, no auth needed (the worker is the only real caller). Over the limit → `429` + `Retry-After`.
- **Fault injection** — config-driven probabilities: some requests `503`, some records malformed (missing field / wrong type), some records duplicated across pages (sometimes with a stale `updated_at`) — exercising at-least-once delivery and out-of-order versions.

## 3. etl-worker

Hexagonal/ports-and-adapters: **domain** (pure types + interfaces, no IO) → **application** (`EtlProcessor`, the orchestrator) → **infrastructure** (concrete adapters) → **entrypoint** (`Worker`, `main.py`). Dependencies point inward.

**Domain DTOs** (`domain/dto/`, one type per file): `RawRecordDto` (unvalidated, mirrors the wire format) and `ValidatedRecordDto` (passed schema validation) are deliberately separate types — a malformed record reaching the DB layer is a type error, not a runtime `if` someone has to remember. Plus `RecordError`, `FetchPage`, `Checkpoint`, `RunSummary`, `RunStats`.

**Ports** (`domain/ports.py`, `ABC` — not `Protocol`, so `Mock(spec=...)` in tests fails loudly on interface drift):

```
RecordFetcher.fetch_page(page) -> FetchPage
RecordTransformer.transform(raw) -> ValidatedRecordDto | RecordError   # sync, no IO
DataProvider:                                     # all persistence IO, one port
  get_checkpoint(source) -> Checkpoint
  get_stats() -> RunStats                          # backs GET /stats
  list_errors(limit, offset) -> list[RecordError]  # backs GET /errors
  create_run() -> run_id
  commit_page(source, page, records, errors)       # atomic: upsert + dead-letter + checkpoint
  complete_run(run_id, summary)
Processor.process_once() -> RunSummary
```

One `DataProvider` instead of a repository-per-table + `UnitOfWork`: `commit_page`'s *implementation* wraps the upsert, dead-letter inserts, and checkpoint advance in a single Postgres transaction — the atomicity guarantee lives inside that one method instead of a separate port.

**`EtlProcessor`** takes exactly three dependencies (`RecordFetcher`, `RecordTransformer`, `DataProvider`) and reads as a lean pipeline: `create_run → resume checkpoint → drain pages → summarize → complete_run`, with the page-walking loop and per-record validation split pushed into small private helpers (not extracted as dependencies — not reusable/complex enough yet to earn a port). Draining pages stops either when the source runs out (`has_more=False`) or extraction fails after its retry budget — a bad page ends *this* run, but the checkpoint stays put so the next tick retries just that page, and the process never crashes.

**Cancellation is threaded through every IO method as an optional parameter, but never polled.** There's no `while not token.is_set()` anywhere. Interruption is native **asyncio Task cancellation**: `main.py` runs `Worker.run()` as a `Task` and cancels it on `SIGTERM`/`SIGINT`, which raises `CancelledError` at whatever's in flight — a plain `asyncio.sleep`, an `httpx` call, an `asyncpg` query — with no cooperative checking required. The `cancellation_token` parameter exists only so a future adapter backed by a library that *does* accept a real token (the way C#'s `HttpClient.SendAsync(request, cancellationToken)` does) has somewhere to hand it off; `httpx`/`asyncpg` don't, so today it's simply unused. If cancelled mid-run, whatever page was in flight never reaches `commit_page`, so nothing partial lands — no special "cancelled" status handling needed, since correctness already comes entirely from the atomic commit + version-aware upsert.

**Infrastructure adapters:** `HttpRecordFetcher` (`httpx` + `tenacity` backoff, handles `429`/`Retry-After`), `PydanticRecordTransformer` (sync schema validation), `PostgresDataProvider` (owns the `asyncpg` pool; the only class touching SQL).

**Why resume-after-crash works:** the checkpoint only ever advances together with the data it describes (one atomic `commit_page`). A crash mid-page loses nothing — that page wasn't committed, so it's retried — and the version-aware upsert (`WHERE records.updated_at < excluded.updated_at`) means retrying a page, or a whole run, can never duplicate rows or revert a record to an older version.

## 4. Data model (Postgres)

```
records              (id pk, payload jsonb, updated_at, ingested_at)
dead_letter_errors   (id pk, source_record_id, raw_payload jsonb, reason, page, occurred_at,
                       unique(source_record_id, page, reason))
ingestion_checkpoint (source pk, last_page, updated_at)
ingestion_runs       (id pk, started_at, finished_at, status, pages_processed,
                       records_loaded, records_errored)
```

Applied once via `db/schema.sql` mounted into `/docker-entrypoint-initdb.d/` — no migration framework.

## 5. stats-api

Read-only: `GET /stats` (loaded/errored counts + latest run status), `GET /errors?limit=&offset=` (dead-letter rows, most recent first). Swagger at `/docs` on both `source-api` and `stats-api`.

## 6. Repo layout

```
/adlab
  docker-compose.yml, README.md, ARCHITECTURE.md, DECISIONS.md, Makefile
  db/schema.sql
  source-api/
    app.py, dataset.py, rate_limiter.py, fault_injector.py
    controllers/source_controller.py      # /records/export, /health
    middlewares/http_middleware.py        # rate-limit + fault-injection middleware
    tests/
  etl-worker/
    domain/dto/ (one file per DTO), domain/ports.py, domain/exceptions.py
    application/processor.py              # EtlProcessor
    infrastructure/ (http_fetcher.py, transformer.py, postgres_data_provider.py)
    worker.py, main.py, config.py
    tests/ (fakes.py, test_processor.py)
  stats-api/
    app.py
```

## 7. Testing strategy

**source-api**: rate limiter and fault injector are plain classes (injectable clock/RNG), unit-tested in isolation and deterministically — not flaky probabilistic assertions. Thin wiring tests cover the actual endpoint/middleware/response shape.

**etl-worker**: `EtlProcessor` is the highest-value target — constructed with all three ports faked/mocked, covering happy path, multi-page pagination, malformed records, exhausted-retry (`partial_failure`), empty pages, and cancellation (spawned as a real `asyncio.Task` and cancelled mid-run, proving `CancelledError` propagates and only already-committed pages persist). Deliberately *not* tested at this level: the version-aware upsert and dead-letter dedupe are SQL behavior inside `PostgresDataProvider.commit_page` — that's integration-test territory, not something worth asserting against a mock.

## 8. docker-compose topology

`postgres` (healthcheck) → `source-api` (healthcheck) → `etl-worker` (depends on both) and `stats-api` (depends on postgres, port exposed for req #17).

## 9. Known simplifications (see DECISIONS.md)

- Single worker instance, no distributed lock — fine for one container.
- Checkpoint is a linear per-source cursor, not per-record.
- No schema-migration tool.
- Rate-limit/fault-injection are fixed distributions, not adaptive.
