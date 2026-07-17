import random


class FaultInjector:
    """Owns every probabilistic decision source-api makes: transient request failures,
    dataset-generation-time record corruption, and dataset-generation-time duplication.
    All decisions go through one injectable RNG so tests are deterministic (seed it and assert)."""

    _CORRUPT_VARIANTS = ("missing_id", "missing_updated_at", "bad_amount_type", "missing_name")

    def __init__(self, fail_rate: float, malformed_rate: float, duplicate_rate: float, rng: random.Random):
        self._fail_rate = fail_rate
        self._malformed_rate = malformed_rate
        self._duplicate_rate = duplicate_rate
        self._rng = rng

    def should_fail_request(self) -> bool:
        return self._rng.random() < self._fail_rate

    def should_corrupt(self) -> bool:
        return self._rng.random() < self._malformed_rate

    def should_duplicate(self) -> bool:
        return self._rng.random() < self._duplicate_rate

    def pick_version_direction(self) -> int:
        """+1 => duplicate carries a newer updated_at than the original, -1 => a stale one."""
        return self._rng.choice((-1, 1))

    def corrupt(self, record: dict) -> dict:
        record = dict(record)
        variant = self._rng.choice(self._CORRUPT_VARIANTS)
        if variant == "missing_id":
            record.pop("id", None)
        elif variant == "missing_updated_at":
            record.pop("updated_at", None)
        elif variant == "bad_amount_type":
            record["amount"] = "not-a-number"
        elif variant == "missing_name":
            record.pop("name", None)
        return record
