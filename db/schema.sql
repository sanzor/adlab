-- Applied once at container init via /docker-entrypoint-initdb.d/ (no migration framework, see DECISIONS.md).

create table if not exists records (
    id           text primary key,
    payload      jsonb not null,
    updated_at   timestamptz not null,
    ingested_at  timestamptz not null default now()
);

create table if not exists dead_letter_errors (
    id                bigserial primary key,
    source_record_id  text,
    raw_payload       jsonb not null,
    reason            text not null,
    page              int,
    occurred_at       timestamptz not null default now(),
    -- NULL source_record_id (e.g. the "missing id" malformed variant) isn't deduped by this constraint,
    -- since Postgres treats NULLs as distinct in unique indexes — see DECISIONS.md.
    unique (source_record_id, page, reason)
);

create table if not exists ingestion_checkpoint (
    source      text primary key,
    last_page   int not null default 0,
    updated_at  timestamptz not null default now()
);

create table if not exists ingestion_runs (
    id               bigserial primary key,
    started_at       timestamptz not null default now(),
    finished_at      timestamptz,
    status           text not null default 'running',
    pages_processed  int not null default 0,
    records_loaded   int not null default 0,
    records_errored  int not null default 0
);
