from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    started_at: datetime
    finished_at: datetime | None
    status: str  # "running" | "completed" | "partial_failure" | "cancelled"
    pages_processed: int
    records_loaded: int
    records_errored: int
