import json

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response


def create_router(pages: list[list[dict]]) -> APIRouter:
    router = APIRouter()

    @router.get(
        "/records/export",
        summary="Download one page of the dataset",
        description=(
            "Returns one page of the simulated dataset as newline-delimited JSON (NDJSON), one "
            "record per line. The dataset is generated once at startup and pages are immutable "
            "afterwards — the same page number always returns the same content.\n\n"
            "Subject to rate limiting (`429`) and injected transient failures (`503`); a well-behaved "
            "client retries both. Check `X-Has-More` to know whether to request the next page."
        ),
        tags=["export"],
        responses={
            200: {
                "description": "NDJSON body. See the X-Has-More / X-Total-Pages / Content-Disposition response headers.",
                "content": {"application/x-ndjson": {}},
            },
            400: {"description": "`page` must be >= 1."},
            429: {"description": "Rate limit exceeded for this client IP — see the Retry-After header."},
            503: {"description": "Simulated transient failure — safe to retry with backoff."},
        },
    )
    async def export_records(page: int = Query(..., ge=1, description="1-indexed page number.")):
        if page < 1:
            return JSONResponse(status_code=400, content={"detail": "page must be >= 1"})

        total_pages = len(pages)
        records = pages[page - 1] if page <= total_pages else []
        has_more = page < total_pages

        body = "\n".join(json.dumps(record) for record in records)
        return Response(
            content=body,
            media_type="application/x-ndjson",
            headers={
                "Content-Disposition": f'attachment; filename="page-{page}.ndjson"',
                "X-Has-More": "true" if has_more else "false",
                "X-Total-Pages": str(total_pages),
            },
        )

    @router.get(
        "/health",
        summary="Liveness check",
        description="Reports the total number of pages in the generated dataset.",
        tags=["health"],
    )
    async def health():
        return {"status": "ok", "total_pages": len(pages)}

    return router
