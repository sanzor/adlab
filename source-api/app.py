import os
import random

from fastapi import FastAPI

import dataset
from controllers.source_controller import create_router
from fault_injector import FaultInjector
from middlewares.http_middleware import create_fault_injection_middleware, create_rate_limit_middleware
from rate_limiter import TokenBucketRateLimiter

SEED = int(os.getenv("SEED", "42"))
TOTAL_RECORDS = int(os.getenv("TOTAL_RECORDS", "5000"))
PAGE_SIZE = int(os.getenv("PAGE_SIZE", "200"))
FAIL_RATE = float(os.getenv("FAIL_RATE", "0.15"))
MALFORMED_RATE = float(os.getenv("MALFORMED_RATE", "0.03"))
DUPLICATE_RATE = float(os.getenv("DUPLICATE_RATE", "0.02"))
RATE_LIMIT_CAPACITY = int(os.getenv("RATE_LIMIT_CAPACITY", "5"))
RATE_LIMIT_REFILL_PER_SECOND = float(os.getenv("RATE_LIMIT_REFILL_PER_SECOND", "2"))

fault_injector = FaultInjector(
    fail_rate=FAIL_RATE,
    malformed_rate=MALFORMED_RATE,
    duplicate_rate=DUPLICATE_RATE,
    rng=random.Random(SEED),
)
PAGES = dataset.generate_pages(
    total_records=TOTAL_RECORDS, page_size=PAGE_SIZE, content_seed=SEED, fault_injector=fault_injector
)
rate_limiter = TokenBucketRateLimiter(
    capacity=RATE_LIMIT_CAPACITY, refill_per_second=RATE_LIMIT_REFILL_PER_SECOND
)

app = FastAPI(
    title="source-api",
    description=(
        "Simulated external data source for the ingestion pipeline. Behaves like a real-world "
        "integration: paginated export, per-IP rate limiting, injected transient failures (5xx), "
        "and a fraction of malformed/duplicate/out-of-order records baked into the dataset."
    ),
    version="1.0.0",
    openapi_tags=[
        {"name": "export", "description": "The paginated dataset the ETL worker consumes."},
        {"name": "health", "description": "Liveness/status."},
    ],
)
app.middleware("http")(create_rate_limit_middleware(rate_limiter))
app.middleware("http")(create_fault_injection_middleware(fault_injector))
app.include_router(create_router(PAGES))
