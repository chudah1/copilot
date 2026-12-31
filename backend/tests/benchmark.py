"""Run offline budgets with python -m tests.benchmark, or journeys with --critical."""
import argparse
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--critical", action="store_true")
    args = parser.parse_args()
    # Override local .env values before pytest imports app.config or opens a DB.
    os.environ.update(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        TEST_DATABASE_URL="sqlite+aiosqlite:///:memory:",
        ENABLE_SCHEDULER="false", ENABLE_FIRST_PULSE="false", RUN_WORK_INLINE="true",
        ENABLE_PUBLIC_REGISTRATION="true",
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

    cases = [
        "tests/test_auth.py::test_register_follow_and_sign_in_again",
        "tests/test_check_now.py::test_first_check_opens_one_review_then_clears_it",
        "tests/test_check_now.py::test_run_check_now_respects_alert_dispatch_mode",
        "tests/test_check_now.py::test_all_sources_unavailable_records_a_finished_failed_check",
        "tests/test_idea_tracking_job.py::test_follow_check_review_with_real_filing_extraction",
    ] if args.critical else [
        "tests/test_dashboard_overview.py::test_overview_matches_separate_views_and_has_flat_read_cost",
        "tests/test_portfolio_concurrency.py::test_csv_bounds_parallel_work_and_avoids_per_row_reads",
        "tests/test_research_budget.py",
    ]
    result = pytest.main(["-q", "-s", "-p", "no:cacheprovider", "--disable-warnings", *cases])
    # Provider fallback code can swallow an exception. Fail on the attempt too.
    if blocked:
        raise SystemExit(f"Blocked network operations: {sorted(blocked)}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
