# Data ingestion pipeline (ETL)

A small pipeline that continuously pulls data from a (simulated) external source, validates it,
and loads it into Postgres — handling the failure modes a real integration actually has: retries,
rate limits, malformed records, duplicates, and crash recovery. See [ARCHITECTURE.md](ARCHITECTURE.md)
for the full design and [DECISIONS.md](DECISIONS.md) for the trade-offs made under the time box.

## The components

**`source-api`** stands in for the external system. It hands out the dataset one page at a time,
and deliberately misbehaves the way a real API does: it rate-limits aggressively, fails a
percentage of requests with a `503`, and seeds a few percent of records with a missing field, a
wrong type, or a duplicate/older-version of a record delivered elsewhere.

**`etl-worker`** is the actual pipeline — a console app with no HTTP server of its own. On a
timer, it asks `source-api` for the next page, validates each record, and writes the good ones to
Postgres while isolating the bad ones. It never loses its place: every page's data and its
progress marker land in the database together, so a crash mid-run just means the next tick picks
up exactly where it left off, without re-processing or duplicating anything already saved.

**`postgres`** holds the result: the loaded records, the isolated (dead-lettered) ones with the
reason each was rejected, and a small audit trail of each run.

**`stats-api`** is a thin, read-only window into that Postgres data — how many records loaded
successfully, which ones were isolated and why. This is what satisfies the "query the result"
requirement.

## Decisions

### Why this stack

Python was the fastest way to get something correct and easy to follow within a 2–3 hour window.
The standard library's `asyncio` covers the worker's timer loop and IO without pulling in a
scheduler framework, FastAPI gives both HTTP services request validation and free interactive docs
for almost no code, and `pytest` keeps the test suite quick to write and quick to run. Nothing in
the requirements — throughput, latency, concurrency — pushes toward a compiled language instead:
the bottleneck here is always the simulated source's rate limit and injected failures, never the
pipeline's own raw speed, so there was nothing to gain from a heavier stack and a real cost
(slower iteration in a short time box) to picking one.

### How the source is exposed

`source-api` exposes one endpoint, `GET /records/export?page=N`, that hands back a page of the
dataset as a downloadable NDJSON file, rather than something like a message queue. That mirrors
how a lot of real external integrations actually behave: you pull a batch on demand, you don't
subscribe to a live stream. It's paginated rather than a single "download everything" response
because of retry granularity — if the whole dataset came back as one file, "retry a failed
request without restarting the whole extraction" would be almost meaningless, since there'd be
nothing partial to retry. Splitting it into pages turns each one into its own small,
independently-retryable unit, giving a file-based, pull-style source the same resilience
properties a message queue would give for free, without needing an actual broker. `etl-worker`
mirrors that shape on its side too: it's a console app polling on a timer, not a web server,
because the job itself is a scheduled batch pull, not something that responds to inbound requests.

### Further developments

Given more time, roughly in priority order:

- **CI on every push** — a GitHub Actions workflow running `make test` and a `docker compose build`
  sanity check. The Makefile already has everything a pipeline would need to call; it's just not
  wired up yet.
- **A replay path for dead-lettered records** — `/errors` is read-only today. Once a schema issue
  is understood and fixed, there's no way to re-run just the isolated records without re-running
  the whole source; a small retry endpoint would close that loop.
- **Real schema migrations** — `db/schema.sql` is applied once at container init, fine for a
  single environment. A migration tool (Alembic or similar) would be the first thing added before
  this touched a second one.
- **Basic observability** — structured logs exist, but there's no metrics endpoint or tracing. A
  `/metrics` route (records loaded/errored, run duration, retry counts) would make the pipeline's
  health visible without reading logs.
- **Simulated timeouts as real hangs, not just `503`s** — today "transient failure" only exercises
  the retry-on-error path, not the retry-on-timeout path, which behaves slightly differently in a
  real HTTP client.

## Run it

```
make up
```

(or `docker compose up --build -d` directly — the Makefile is just a convenience wrapper). This
builds and starts all four containers. Nothing else is required: no manual migration, no seed
script. Run `make help` (or just `make`) to see every available command.

Give it a few seconds, then check progress:

```
make stats
```

`records_loaded` climbs over the first few ticks until `source-api`'s dataset (a few thousand
records) is fully consumed, then further ticks become no-ops. Watch it happen live with
`make logs-worker`.

## Explore it interactively

Both HTTP services expose Swagger UI:

- **`source-api`** — http://localhost:8000/docs (the endpoint the worker pulls pages from)
- **`stats-api`** — http://localhost:8001/docs (the reporting endpoints — try `/stats` and `/errors` from the browser)

## Query the result

- `GET http://localhost:8001/stats` — records loaded, records isolated as errors, and the status
  of the most recent run.
- `GET http://localhost:8001/errors` — the isolated records themselves, most recent first, each
  with the reason it failed validation.

`make stats` and `make errors` do the same from the terminal.

## Exercising the resilience behavior

- **Retries and rate limiting**: `source-api` is seeded to fail a chunk of requests and to
  rate-limit hard by design — `make logs-worker` shows the worker retrying and backing off live.
- **Crash recovery**: `make kill-worker` force-kills the worker mid-run; bring it back with
  `make up`. It resumes from its last committed page rather than starting over, and the final
  counts in `/stats` come out identical to an uninterrupted run — no duplicates, nothing lost.
  `make stop-worker` exercises the graceful-shutdown path the same way.
- **Malformed records**: `make errors` shows a live sample — missing fields, wrong types, all
  isolated rather than dropped or crashing the run.

## Configuration

Every tunable (dataset size, page size, failure/malformed/duplicate rates, rate-limit thresholds,
poll interval, retry budget) lives in `docker-compose.yml` as plain environment variables — see
that file for the full list and current defaults.

## Running the tests

```
make test          # both services
make test-source    # source-api only
make test-worker    # etl-worker only
```

`etl-worker`'s tests are pure unit tests against the orchestrator (`EtlProcessor`) with every
dependency faked or mocked — no HTTP, no Postgres involved. `source-api`'s tests cover the rate
limiter and fault injector in isolation (deterministic, seeded), plus a handful of thin endpoint
wiring tests. `make test` creates each service's virtualenv on first run.
