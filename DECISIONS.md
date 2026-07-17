# Decisions

Full design detail is in [ARCHITECTURE.md](ARCHITECTURE.md); this is the short version of what was
chosen and why, plus what got simplified under the time box.

## Main decisions

- **Paginated source, not one big file.** `source-api` exposes `GET /records/export?page=N` instead
  of a single dump. This gives file-based delivery the same retry granularity a queue would give for
  free: a transient failure only costs a retry of one page, and the worker's checkpoint is simply
  "last committed page number" — no byte-offset bookkeeping needed.
- **Idempotency lives in the destination, not in the pipeline.** Loads are `INSERT ... ON CONFLICT
  ... WHERE records.updated_at < excluded.updated_at`. This single mechanism handles duplicates
  within a page, duplicates across pages, and crash-and-replay of an already-fetched page uniformly
  — there's no separate "have I seen this before" tracking to get wrong.
- **Resume-after-crash is a checkpoint advanced atomically with the data it describes.** Records,
  dead-letter rows, and the checkpoint commit together in one Postgres transaction
  (`DataProvider.commit_page`). A crash mid-page loses nothing and never double-applies anything,
  because of the point above — checkpointing here is a performance optimization (skip re-fetching
  already-committed pages), not a correctness requirement.
- **Hexagonal/DDD layering** (`domain` → `application` → `infrastructure`, plus a thin `Worker`
  entrypoint). `EtlProcessor` depends on three ABC ports only (`RecordFetcher`, `RecordTransformer`,
  `DataProvider`) — no HTTP or Postgres imports in the orchestrator, which is what makes it fully
  unit-testable with fakes/mocks (see `etl-worker/tests/`).
- **One `DataProvider` port, not a repository per table.** Simpler surface than a `UnitOfWork` +
  four repositories; the atomicity guarantee moved from an explicit port into `commit_page`'s
  implementation, without losing it.
- **Rate limiting is IP-keyed, no auth.** The only real caller is the worker, so there's nothing to
  authenticate — a token bucket keyed by `request.client.host` is enough to make the limit real and
  testable.
- **Async throughout, with native `asyncio` Task cancellation for shutdown — not a polled flag.**
  `Worker.run()` runs as a `Task`; shutdown calls `task.cancel()`, which interrupts whatever's in
  flight (an HTTP call, a DB query, a sleep) with no `while token.is_set()` loops anywhere. Every
  IO method still accepts an optional `cancellation_token`, forwarded but unused today — there
  purely so a future adapter backed by a library that natively accepts one has somewhere to hand
  it off.

## Simplifications made for time

- **Single worker instance**, no distributed lock. Fine for one container; would need e.g. a
  Postgres advisory lock before running multiple replicas.
- **No schema migration tool** — `schema.sql` applied once via `docker-entrypoint-initdb.d`.
- **Simulated timeouts are just `503`s**, not actual slow/hanging connections — keeps tests fast;
  the worker's retry path treats them identically either way.
- **Dead-letter dedupe is imperfect for the "missing id" malformed variant**: the idempotent-insert
  guard is `unique(source_record_id, page, reason)`, and Postgres treats `NULL` as distinct across
  rows, so replaying a page with an id-less malformed record after a crash can insert it into
  `dead_letter_errors` more than once. Doesn't affect `records_loaded` correctness, only slightly
  inflates the isolated-error count in that specific edge case.
- **Rate-limit and fault-injection parameters are fixed distributions** (env-configured), not
  adaptive/bursty — enough to exercise retry/backoff and 429 handling, not a full traffic model.
- **`source-api`'s dataset is generated once at startup** and held in memory (not persisted) — a
  restart of `source-api` itself regenerates a fresh dataset from the same seed, it doesn't resume
  a prior generation. Restarting `etl-worker` is the resume scenario the requirements ask about;
  restarting `source-api` isn't.
- **`stats-api` and `etl-worker` don't share a Postgres access library** — small, deliberate
  duplication (a handful of read queries) rather than introducing a shared package for three files'
  worth of SQL.
