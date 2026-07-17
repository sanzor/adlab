import asyncio
import logging

from domain.ports import Processor

logger = logging.getLogger(__name__)


class Worker:
    """The entrypoint: a timer loop, hosting-agnostic (console app or background task — see
    ARCHITECTURE.md §3). Depends only on the Processor port.

    No cancellation-checking loop here: shutdown is native asyncio Task cancellation. The caller
    runs Worker.run() as a Task and cancels that task; asyncio.sleep below (and, deeper down, an
    in-flight httpx/asyncpg call) raises CancelledError on its own the moment that happens. An
    optional cancellation_token is still forwarded into process_once purely as a pass-through —
    see domain/ports.py for why."""

    def __init__(self, processor: Processor, interval_seconds: float):
        self._processor = processor
        self._interval = interval_seconds

    async def run(self, cancellation_token: asyncio.Event | None = None) -> None:
        while True:
            try:
                summary = await self._processor.process_once(cancellation_token)
                logger.info(
                    "run %s status=%s pages=%s loaded=%s errored=%s",
                    summary.run_id,
                    summary.status,
                    summary.pages_processed,
                    summary.records_loaded,
                    summary.records_errored,
                )
            except Exception:
                # A single bad tick must not take down the process — log and try again next tick.
                # asyncio.CancelledError is a BaseException, not an Exception, so a real shutdown
                # request still propagates straight through this handler untouched.
                logger.exception("unexpected error in process_once — worker keeps running")

            await asyncio.sleep(self._interval)
