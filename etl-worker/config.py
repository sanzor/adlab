import os
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkerConfig:
    source_url: str
    database_url: str
    poll_interval_seconds: float
    source_name: str
    http_max_attempts: int


def load_config() -> WorkerConfig:
    return WorkerConfig(
        source_url=os.environ["SOURCE_URL"],
        database_url=os.environ["DATABASE_URL"],
        poll_interval_seconds=float(os.getenv("POLL_INTERVAL_SECONDS", "30")),
        source_name=os.getenv("SOURCE_NAME", "source-api"),
        http_max_attempts=int(os.getenv("HTTP_MAX_ATTEMPTS", "6")),
    )
