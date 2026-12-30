"""Run the offline performance gates from backend with python -m tests.benchmark."""
import os
import sys
from time import perf_counter

from sqlalchemy import event


async def measure_request(db, request):
    """Count reads during one ASGI request, excluding fixture setup and assertions."""
    reads = 0

    def count(conn, cursor, statement, *args):
        nonlocal reads
        if statement.lstrip()[:6].upper().startswith(("SELECT", "WITH")):
            reads += 1

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        start = perf_counter()
        response = await request
        elapsed_ms = (perf_counter() - start) * 1000
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return response, reads, elapsed_ms


def main():
    # Override local .env values before pytest imports app.config or opens a DB.
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        TEST_DATABASE_URL="sqlite+aiosqlite:///:memory:",
        ENABLE_SCHEDULER="false", ENABLE_FIRST_PULSE="false",
        OPENAI_API_KEY="", ANTHROPIC_API_KEY="", GEMINI_API_KEY="",
        RESEND_API_KEY="", SENTRY_DSN="", ALPHA_VANTAGE_API_KEY="",
        METRICS_TOKEN="", GOOGLE_CLIENT_ID="", STRIPE_SECRET_KEY="",
        JWT_SECRET="disposable-test-key-used-only-in-memory-for-benchmarks",
    )

    blocked = set()

    def offline(event, args):
        if event in {"socket.connect", "socket.getaddrinfo"}:
            blocked.add(event)
            raise AssertionError(f"Unexpected network access in offline benchmark: {event}")

    sys.addaudithook(offline)
    import pytest

    result = pytest.main([
        "-q", "-s", "-p", "no:cacheprovider", "--disable-warnings",
        "tests/test_dashboard_overview.py::test_overview_matches_separate_views_and_has_flat_read_cost",
        "tests/test_portfolio_concurrency.py::test_csv_bounds_parallel_work_and_avoids_per_row_reads",
        "tests/test_research_budget.py",
    ])
    # Provider fallback code can swallow an exception. Fail on the attempt too.
    if blocked:
        raise SystemExit(f"Blocked network operations: {sorted(blocked)}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
