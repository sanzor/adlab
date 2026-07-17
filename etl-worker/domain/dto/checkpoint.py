from dataclasses import dataclass


@dataclass(frozen=True)
class Checkpoint:
    source: str
    last_page: int
