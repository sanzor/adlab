import asyncio
import logging
import signal

import asyncpg
import httpx

from application.processor import EtlProcessor
from config import load_config
from infrastructure.http_fetcher import HttpRecordFetcher
from infrastructure.postgres_data_provider import PostgresDataProvider
from infrastructure.transformer import PydanticRecordTransformer
from worker import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


async def main() -> None:
    config = load_config()

    pool = await asyncpg.create_pool(config.database_url)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            fetcher = HttpRecordFetcher(client, config.source_url, max_attempts=config.http_max_attempts)
            transformer = PydanticRecordTransformer()
            data_provider = PostgresDataProvider(pool)
            processor = EtlProcessor(fetcher, transformer, data_provider, config.source_name)
            worker = Worker(processor, config.poll_interval_seconds)

            logger.info("etl-worker starting, polling %s every %ss", config.source_url, config.poll_interval_seconds)

            # Shutdown is real Task cancellation, not a flag Worker.run() polls: cancelling
            # worker_task raises CancelledError at whatever await is in flight inside it, which
            # unwinds cleanly (any open Postgres transaction rolls back) without Worker or
            # EtlProcessor needing to cooperate via a checked token.
            worker_task = asyncio.ensure_future(worker.run())
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, worker_task.cancel)

            try:
                await worker_task
            except asyncio.CancelledError:
                logger.info("shutdown requested, worker stopped")
    finally:
        await pool.close()
        logger.info("etl-worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
