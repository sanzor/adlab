from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RecordError:
    """A record that failed validation — isolated here instead of halting or being dropped."""

    source_record_id: str | None
    raw_payload: dict[str, Any]
    reason: str
    page: int
