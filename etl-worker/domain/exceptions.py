class ExtractionError(Exception):
    """Raised by a RecordFetcher when it has exhausted its retry budget for a page.
    EtlProcessor catches this to stop the run without crashing the worker process."""
