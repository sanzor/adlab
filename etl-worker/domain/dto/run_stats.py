from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RunStats:
    """Aggregate returned by DataProvider.get_stats — backs GET /stats on stats-api."""

    records_loaded: int
    records_errored: int
    last_run_at: datetime | None
    last_run_status: str | None
