import random

from fault_injector import FaultInjector


def test_should_fail_request_respects_rate_deterministically():
    injector = FaultInjector(fail_rate=0.2, malformed_rate=0.0, duplicate_rate=0.0, rng=random.Random(1))
    outcomes = [injector.should_fail_request() for _ in range(2000)]
    ratio = sum(outcomes) / len(outcomes)
    assert 0.15 < ratio < 0.25


def test_should_corrupt_respects_rate_deterministically():
    injector = FaultInjector(fail_rate=0.0, malformed_rate=0.1, duplicate_rate=0.0, rng=random.Random(2))
    outcomes = [injector.should_corrupt() for _ in range(2000)]
    ratio = sum(outcomes) / len(outcomes)
    assert 0.05 < ratio < 0.15


def test_zero_rate_never_fires():
    injector = FaultInjector(fail_rate=0.0, malformed_rate=0.0, duplicate_rate=0.0, rng=random.Random(3))
    assert not any(injector.should_fail_request() for _ in range(500))
    assert not any(injector.should_corrupt() for _ in range(500))
    assert not any(injector.should_duplicate() for _ in range(500))


def test_full_rate_always_fires():
    injector = FaultInjector(fail_rate=1.0, malformed_rate=1.0, duplicate_rate=1.0, rng=random.Random(4))
    assert all(injector.should_fail_request() for _ in range(50))
    assert all(injector.should_corrupt() for _ in range(50))
    assert all(injector.should_duplicate() for _ in range(50))


def test_corrupt_produces_one_of_the_known_variants():
    injector = FaultInjector(fail_rate=0.0, malformed_rate=0.0, duplicate_rate=0.0, rng=random.Random(5))
    valid_record = {
        "id": "rec-000001",
        "name": "item-rec-000001",
        "category": "books",
        "amount": 12.5,
        "updated_at": "2026-01-01T00:00:00+00:00",
    }

    seen_variants = set()
    for _ in range(200):
        corrupted = injector.corrupt(valid_record)
        if "id" not in corrupted:
            seen_variants.add("missing_id")
        elif "updated_at" not in corrupted:
            seen_variants.add("missing_updated_at")
        elif "name" not in corrupted:
            seen_variants.add("missing_name")
        elif corrupted["amount"] == "not-a-number":
            seen_variants.add("bad_amount_type")
        else:
            raise AssertionError(f"unexpected corrupted record shape: {corrupted}")

    assert seen_variants == {"missing_id", "missing_updated_at", "missing_name", "bad_amount_type"}


def test_corrupt_does_not_mutate_the_input_record():
    injector = FaultInjector(fail_rate=0.0, malformed_rate=0.0, duplicate_rate=0.0, rng=random.Random(6))
    original = {"id": "rec-000002", "name": "x", "category": "toys", "amount": 1.0, "updated_at": "t"}
    snapshot = dict(original)

    injector.corrupt(original)

    assert original == snapshot
