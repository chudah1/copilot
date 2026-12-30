import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event, select

from app.models.earnings_calendar import EarningsCalendar
from app.models.holding import Holding
from app.services.earnings_service import get_or_refresh_earnings, refresh_earnings_batch


@pytest.mark.asyncio
async def test_get_or_refresh_earnings_reuses_fresh_future_entry(db):
    future_date = datetime.now(timezone.utc) + timedelta(days=5)
    entry = EarningsCalendar(
        ticker="AAPL",
        report_date=future_date,
        source="test",
        last_refreshed_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    await db.commit()

    with patch("app.services.earnings_service._fetch_earnings_date", new_callable=AsyncMock) as mock_fetch:
        report_date = await get_or_refresh_earnings(db, "AAPL")

    assert report_date == future_date
    mock_fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_or_refresh_earnings_refreshes_recent_past_entry(db):
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    next_quarter = datetime.now(timezone.utc) + timedelta(days=60)
    entry = EarningsCalendar(
        ticker="AAPL",
        report_date=yesterday,
        source="test",
        last_refreshed_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    await db.commit()

    with patch("app.services.earnings_service._fetch_earnings_date", new_callable=AsyncMock, return_value=next_quarter) as mock_fetch:
        report_date = await get_or_refresh_earnings(db, "AAPL")

    assert report_date == next_quarter
    mock_fetch.assert_awaited_once()
    refreshed = (await db.execute(select(EarningsCalendar).where(EarningsCalendar.ticker == "AAPL"))).scalar_one()
    assert refreshed.report_date == next_quarter
    assert refreshed.previous_report_date == yesterday


@pytest.mark.asyncio
async def test_upcoming_earnings_batches_reads_and_limits_provider_calls(client, auth_headers, db, test_user):
    now = datetime.now(timezone.utc)
    tickers = ["AAPL", "MSFT", "TSLA", "AMD", "NVDA", "META", "aapl", "WARM", "NONE"]
    db.add_all([
        Holding(
            user_id=test_user.id, ticker=ticker, name=ticker, quantity=1,
            average_cost_basis=1, current_value=100 - index,
        )
        for index, ticker in enumerate(tickers)
    ])
    db.add(EarningsCalendar(ticker="NONE", report_date=None, last_refreshed_at=now))
    db.add(EarningsCalendar(ticker="WARM", report_date=now + timedelta(days=2), last_refreshed_at=now))
    await db.commit()

    active = peak = reads = 0
    calls = []

    async def fetch(ticker):
        nonlocal active, peak
        calls.append(ticker)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return now + timedelta(days=1)

    def count_reads(conn, cursor, statement, parameters, context, executemany):
        nonlocal reads
        if statement.lstrip().startswith("SELECT") and "FROM earnings_calendar" in statement:
            reads += 1

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count_reads)
    try:
        with patch("app.services.earnings_service._fetch_earnings_date", fetch):
            response = await client.get("/api/portfolio/upcoming-earnings", headers=auth_headers)
            warm = await client.get("/api/portfolio/upcoming-earnings", headers=auth_headers)
    finally:
        event.remove(engine, "before_cursor_execute", count_reads)

    assert response.status_code == warm.status_code == 200
    for result in (response, warm):
        assert [row["ticker"] for row in result.json()] == tickers[:-1]
    assert sorted(calls) == sorted(tickers[:6])
    assert (reads, peak) == (2, 4)


@pytest.mark.asyncio
async def test_forced_refresh_keeps_report_day_when_next_quarter_unknown(db):
    now = datetime.now(timezone.utc)
    entry = EarningsCalendar(ticker="AAPL", report_date=now, last_refreshed_at=now)
    db.add(entry)
    await db.commit()
    with patch("app.services.earnings_service._fetch_earnings_date", return_value=None) as fetch:
        await refresh_earnings_batch(db, ["AAPL", "aapl"])
    fetch.assert_awaited_once_with("AAPL")
    assert entry.report_date is None
    assert entry.previous_report_date == now


@pytest.mark.asyncio
async def test_refresh_isolates_provider_failure_and_preserves_passed_date(db):
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)
    entry = EarningsCalendar(ticker="MISS", report_date=yesterday, last_refreshed_at=now)
    db.add(entry)
    await db.commit()

    async def fetch(ticker):
        if ticker == "MISS":
            raise TimeoutError
        return now + timedelta(days=1)

    with patch("app.services.earnings_service._fetch_earnings_date", fetch):
        await refresh_earnings_batch(db, ["MISS", "MSFT"])
    assert entry.previous_report_date == yesterday
    other = await db.scalar(select(EarningsCalendar).where(EarningsCalendar.ticker == "MSFT"))
    assert other.report_date.date() == (now + timedelta(days=1)).date()
