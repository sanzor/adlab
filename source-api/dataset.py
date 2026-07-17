import random
from datetime import datetime, timedelta, timezone

from fault_injector import FaultInjector

CATEGORIES = ("electronics", "books", "toys", "grocery", "clothing")


def _valid_payload(rng: random.Random, record_id: str, updated_at: datetime) -> dict:
    return {
        "id": record_id,
        "name": f"item-{record_id}",
        "category": rng.choice(CATEGORIES),
        "amount": round(rng.uniform(1.0, 500.0), 2),
        "updated_at": updated_at.isoformat(),
    }


def generate_pages(
    total_records: int, page_size: int, content_seed: int, fault_injector: FaultInjector
) -> list[list[dict]]:
    """Generates the whole dataset once, chunks it into fixed pages, and returns them.
    Pages are immutable/append-only from this point on — the caller should generate this
    exactly once at startup and serve GET /records/export?page=N from the result forever after,
    so a given page number always returns the same content (see ARCHITECTURE.md §2)."""
    content_rng = random.Random(content_seed)
    base_time = datetime.now(timezone.utc)

    events: list[dict] = []
    for i in range(total_records):
        record_id = f"rec-{i:06d}"
        events.append(_valid_payload(content_rng, record_id, base_time))

    # Duplicate a subset of records, sometimes with a stale updated_at, sometimes a fresher one —
    # exercises at-least-once delivery + out-of-order versions (requirement #7).
    for record in list(events):
        if fault_injector.should_duplicate():
            direction = fault_injector.pick_version_direction()
            offset = timedelta(seconds=direction * content_rng.randint(1, 3600))
            events.append(_valid_payload(content_rng, record["id"], base_time + offset))

    # Corrupt a subset in place — exercises malformed-record isolation (requirement #10).
    for idx, record in enumerate(events):
        if fault_injector.should_corrupt():
            events[idx] = fault_injector.corrupt(record)

    # Shuffle so duplicates/malformed records aren't clustered — delivery order shouldn't matter
    # to a correct consumer, and shuffling makes sure the pipeline can't quietly rely on order.
    content_rng.shuffle(events)

    return [events[i : i + page_size] for i in range(0, len(events), page_size)]
