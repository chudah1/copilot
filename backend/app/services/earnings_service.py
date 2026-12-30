"""Earnings calendar caching service.

Reads/writes from the earnings_calendar table so we don't hit yfinance
on every API request. Entries are considered stale after 7 days.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.earnings_calendar import EarningsCalendar
from app.services.bounded import bounded_map

logger = logging.getLogger(__name__)

STALE_AFTER_DAYS = 7


def _is_stale(entry: EarningsCalendar) -> bool:
    report_date = entry.report_date
    if report_date is not None:
        normalized_report = report_date if report_date.tzinfo is not None else report_date.replace(tzinfo=timezone.utc)
        if normalized_report.date() < datetime.now(timezone.utc).date():
            return True

    last = entry.last_refreshed_at
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last).days >= STALE_AFTER_DAYS


def _refresh_entry(entry: EarningsCalendar, next_date: datetime | None, now: datetime) -> None:
    # A scheduled refresh can run before the post-earnings sweep. Keep the
    # just-reported date available even when the next quarter isn't known yet.
    if entry.report_date and entry.report_date.date() <= now.date():
        entry.previous_report_date = entry.report_date
    entry.report_date = next_date
    entry.last_refreshed_at = now


async def get_or_refresh_earnings_batch(
    db: AsyncSession,
    tickers: Iterable[str],
    *,
    force: bool = False,
) -> dict[str, datetime | None]:
    """Load the calendar once, then refresh distinct misses without sharing the session."""
    symbols = list(dict.fromkeys(ticker.upper() for ticker in tickers))
    if not symbols:
        return {}

    rows = await db.scalars(select(EarningsCalendar).where(EarningsCalendar.ticker.in_(symbols)))
    entries = {row.ticker: row for row in rows}
    dates = {ticker: entry.report_date for ticker, entry in entries.items()}
    pending = [ticker for ticker in symbols if force or ticker not in entries or _is_stale(entries[ticker])]
    if not pending:
        return dates

    async def fetch(ticker: str) -> datetime | None:
        try:
            return await _fetch_earnings_date(ticker)
        except Exception as exc:
            logger.warning("Could not fetch earnings date for %s: %s", ticker, exc)
            return None

    results = await bounded_map(fetch, pending, limit=4)
    dates.update(zip(pending, results))
    now = datetime.now(timezone.utc)
    try:
        async with db.begin_nested():
            new_rows = []
            for ticker in pending:
                report_date = dates[ticker]
                if ticker in entries:
                    _refresh_entry(entries[ticker], report_date, now)
                else:
                    new_rows.append({
                        "ticker": ticker,
                        "report_date": report_date,
                        "source": "yfinance",
                        "last_refreshed_at": now,
                    })
            if new_rows:
                # Another request may have populated some misses during provider I/O.
                insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
                await db.execute(
                    insert(EarningsCalendar).on_conflict_do_nothing(index_elements=[EarningsCalendar.ticker]),
                    new_rows,
                )
    except Exception as exc:
        if force:
            raise
        logger.warning("Could not persist earnings cache: %s", exc)
    return dates


async def get_or_refresh_earnings(db: AsyncSession, ticker: str) -> datetime | None:
    """Return the next earnings date for a ticker, refreshing the cache if stale."""
    dates = await get_or_refresh_earnings_batch(db, [ticker])
    return dates[ticker.upper()]


async def refresh_earnings_batch(db: AsyncSession, tickers: list[str]) -> None:
    """Refresh earnings cache for a batch of tickers regardless of staleness."""
    await get_or_refresh_earnings_batch(db, tickers, force=True)


async def _fetch_earnings_date(ticker: str) -> datetime | None:
    """Fetch the next earnings date from the market data provider."""
    from app.services.market_data import fetch_company_data

    company_data = await fetch_company_data(ticker)
    return company_data.upcoming_earnings_date if company_data else None
