from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RawRecordDto:
    """Unvalidated, mirrors the source's wire format 1:1. May be missing a field or carry the
    wrong type — that's expected. RecordTransformer turns this into either a ValidatedRecordDto
    or a RecordError; nothing else in the pipeline is allowed to touch a RawRecordDto's payload."""

    id: str | None
    payload: dict[str, Any]
    page: int
