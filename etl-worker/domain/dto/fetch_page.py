from dataclasses import dataclass

from domain.dto.raw_record import RawRecordDto


@dataclass(frozen=True)
class FetchPage:
    page: int
    records: list[RawRecordDto]
    has_more: bool
