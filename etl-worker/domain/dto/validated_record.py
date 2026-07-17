from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class ValidatedRecordDto:
    """Has passed schema validation and is safe to persist. The only record type
    DataProvider.commit_page accepts — a malformed record can never reach it by construction."""

    id: str
    payload: dict[str, Any]
    updated_at: datetime
