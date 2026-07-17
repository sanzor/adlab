import asyncio
from unittest.mock import AsyncMock

import pytest

from application.processor import EtlProcessor
from domain.dto import Checkpoint, FetchPage, RawRecordDto
from domain.ports import DataProvider
from tests.fakes import FakeDataProvider, FakeRecordFetcher, FakeRecordTransformer

SOURCE = "fake-source"


def _raw(id_: str, page: int) -> RawRecordDto:
    return RawRecordDto(id=id_, payload={"id": id_}, page=page)


@pytest.mark.asyncio
async def test_happy_path_single_page():
    fetcher = FakeRecordFetcher({1: FetchPage(page=1, records=[_raw("a", 1), _raw("b", 1)], has_more=False)})
    data = FakeDataProvider()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    summary = await processor.process_once()

    assert summary.status == "completed"
    assert summary.pages_processed == 1
    assert summary.records_loaded == 2
    assert summary.records_errored == 0
    assert len(data.committed_pages) == 1
    page, records, errors = data.committed_pages[0]
    assert page == 1
    assert {r.id for r in records} == {"a", "b"}
    assert errors == []
    assert data.completed_runs[-1].status == "completed"


@pytest.mark.asyncio
async def test_multi_page_pagination_advances_page_numbers():
    fetcher = FakeRecordFetcher(
        {
            1: FetchPage(page=1, records=[_raw("a", 1)], has_more=True),
            2: FetchPage(page=2, records=[_raw("b", 2)], has_more=False),
        }
    )
    data = FakeDataProvider()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    summary = await processor.process_once()

    assert fetcher.calls == [1, 2]
    assert summary.pages_processed == 2
    assert [page for page, _, _ in data.committed_pages] == [1, 2]


@pytest.mark.asyncio
async def test_resumes_from_existing_checkpoint():
    fetcher = FakeRecordFetcher({6: FetchPage(page=6, records=[], has_more=False)})
    data = FakeDataProvider(last_page=5)
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    await processor.process_once()

    assert fetcher.calls == [6]  # picks up right after the existing checkpoint, not from page 1


@pytest.mark.asyncio
async def test_malformed_record_is_isolated_not_loaded():
    fetcher = FakeRecordFetcher(
        {1: FetchPage(page=1, records=[_raw("bad-1", 1), _raw("good-1", 1)], has_more=False)}
    )
    data = FakeDataProvider()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    summary = await processor.process_once()

    assert summary.records_loaded == 1
    assert summary.records_errored == 1
    _, records, errors = data.committed_pages[0]
    assert [r.id for r in records] == ["good-1"]
    assert [e.source_record_id for e in errors] == ["bad-1"]


@pytest.mark.asyncio
async def test_extraction_failure_stops_run_without_advancing_past_it():
    fetcher = FakeRecordFetcher(
        pages={1: FetchPage(page=1, records=[_raw("a", 1)], has_more=True)},
        fail_pages={2},
    )
    data = FakeDataProvider()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    summary = await processor.process_once()

    assert summary.status == "partial_failure"
    assert fetcher.calls == [1, 2]
    assert data.checkpoint.last_page == 1  # page 1 landed; page 2 never committed, so it's retried next tick


@pytest.mark.asyncio
async def test_cancellation_is_native_task_cancellation_not_token_polling():
    """There's no cancellation_token.is_set() check anywhere in EtlProcessor — interruption comes
    from cancelling the asyncio Task running process_once(), the same way cancelling a C#
    CancellationTokenSource unwinds an in-flight HttpClient.SendAsync. Page 2's fetch hangs on a
    plain asyncio.sleep; cancelling the task raises CancelledError out of that sleep on its own."""
    page_one_committed = asyncio.Event()

    class HangsOnPageTwo(FakeRecordFetcher):
        async def fetch_page(self, page, cancellation_token=None):
            if page == 2:
                await asyncio.sleep(3600)
            return await super().fetch_page(page, cancellation_token)

    class SignalsAfterPageOne(FakeDataProvider):
        async def commit_page(self, source, page, records, errors, cancellation_token=None):
            await super().commit_page(source, page, records, errors, cancellation_token)
            if page == 1:
                page_one_committed.set()

    fetcher = HangsOnPageTwo(
        {
            1: FetchPage(page=1, records=[_raw("a", 1)], has_more=True),
            2: FetchPage(page=2, records=[_raw("b", 2)], has_more=False),
        }
    )
    data = SignalsAfterPageOne()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    task = asyncio.ensure_future(processor.process_once())
    await page_one_committed.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert [page for page, _, _ in data.committed_pages] == [1]  # page 2 never committed
    assert data.completed_runs == []  # cancelled before reaching complete_run


@pytest.mark.asyncio
async def test_empty_page_still_commits_and_advances_checkpoint():
    fetcher = FakeRecordFetcher({1: FetchPage(page=1, records=[], has_more=False)})
    data = FakeDataProvider()
    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)

    summary = await processor.process_once()

    assert summary.status == "completed"
    assert len(data.committed_pages) == 1
    assert data.checkpoint.last_page == 1


@pytest.mark.asyncio
async def test_data_provider_driven_through_spec_mock_catches_interface_drift():
    """AsyncMock(spec=DataProvider) only allows attributes that exist on the ABC — a renamed or
    removed DataProvider method would raise AttributeError here instead of silently no-op'ing."""
    fetcher = FakeRecordFetcher({1: FetchPage(page=1, records=[_raw("a", 1)], has_more=False)})
    data = AsyncMock(spec=DataProvider)
    data.create_run.return_value = "run-1"
    data.get_checkpoint.return_value = Checkpoint(source=SOURCE, last_page=0)

    processor = EtlProcessor(fetcher, FakeRecordTransformer(), data, SOURCE)
    await processor.process_once()

    data.commit_page.assert_awaited_once()
    args, _ = data.commit_page.await_args
    assert args[0] == SOURCE
    assert args[1] == 1
    data.complete_run.assert_awaited_once()
