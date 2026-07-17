import asyncio
import json

from controllers.source_controller import create_router


def _route_endpoint(router, path: str):
    for route in router.routes:
        if route.path == path:
            return route.endpoint
    raise AssertionError(f"route not found: {path}")


def test_export_records_returns_ndjson_with_expected_headers():
    pages = [
        [
            {"id": "rec-1", "name": "item-1", "category": "books", "amount": 10.5, "updated_at": "2026-01-01T00:00:00+00:00"},
            {"id": "rec-2", "name": "item-2", "category": "toys", "amount": 20.0, "updated_at": "2026-01-01T00:01:00+00:00"},
        ],
        [{"id": "rec-3", "name": "item-3", "category": "grocery", "amount": 30.0, "updated_at": "2026-01-01T00:02:00+00:00"}],
    ]
    router = create_router(pages)
    export_records = _route_endpoint(router, "/records/export")

    response = asyncio.run(export_records(page=1))

    assert response.status_code == 200
    assert response.media_type == "application/x-ndjson"
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["x-has-more"] == "true"
    assert response.headers["x-total-pages"] == "2"

    lines = response.body.decode().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["id"] == "rec-1"
    assert json.loads(lines[1])["id"] == "rec-2"


def test_export_records_last_page_sets_has_more_false():
    router = create_router([[{"id": "rec-1"}], [{"id": "rec-2"}]])
    export_records = _route_endpoint(router, "/records/export")

    response = asyncio.run(export_records(page=2))

    assert response.status_code == 200
    assert response.headers["x-has-more"] == "false"


def test_export_records_beyond_dataset_returns_empty_body():
    router = create_router([[{"id": "rec-1"}]])
    export_records = _route_endpoint(router, "/records/export")

    response = asyncio.run(export_records(page=999))

    assert response.status_code == 200
    assert response.body == b""
    assert response.headers["x-has-more"] == "false"


def test_export_records_rejects_page_zero():
    router = create_router([[{"id": "rec-1"}]])
    export_records = _route_endpoint(router, "/records/export")

    response = asyncio.run(export_records(page=0))

    assert response.status_code == 400
    assert json.loads(response.body.decode()) == {"detail": "page must be >= 1"}


def test_health_reports_total_pages():
    router = create_router([[{"id": "rec-1"}], [{"id": "rec-2"}], [{"id": "rec-3"}]])
    health = _route_endpoint(router, "/health")

    response = asyncio.run(health())

    assert response == {"status": "ok", "total_pages": 3}
