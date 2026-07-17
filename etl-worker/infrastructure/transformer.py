from datetime import datetime

from pydantic import BaseModel, ConfigDict, ValidationError

from domain.dto import RawRecordDto, RecordError, ValidatedRecordDto
from domain.ports import RecordTransformer


class _RecordSchema(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    category: str
    amount: float
    updated_at: datetime


class PydanticRecordTransformer(RecordTransformer):
    """Synchronous — pure validation, no IO."""

    def transform(self, raw: RawRecordDto) -> ValidatedRecordDto | RecordError:
        try:
            parsed = _RecordSchema.model_validate(raw.payload)
        except ValidationError as exc:
            return RecordError(
                source_record_id=raw.id,
                raw_payload=raw.payload,
                reason=_summarize(exc),
                page=raw.page,
            )
        return ValidatedRecordDto(id=parsed.id, payload=raw.payload, updated_at=parsed.updated_at)


def _summarize(exc: ValidationError) -> str:
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first["loc"])
    return f"{location}: {first['msg']}"
