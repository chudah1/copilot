"""Filing-backed valuation inputs, separate from the portfolio FX service."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.services.company_research import _facts, _pick, _source, build_company_research
from app.services.market_data import _alpha_vantage_request, _CACHE_TTL_LONG
from app.services.public_data import singleflight
from app.services.reasoning.simple_cache import TTLCache
from app.services.trading212 import canonical_ticker

SHARES_TAG = ("EntityCommonStockSharesOutstanding",)
EQUITY_TAG = ("StockholdersEquity",)
US_EASTERN = ZoneInfo("America/New_York")
_close_series = TTLCache(ttl_seconds=_CACHE_TTL_LONG, max_items=128)
_replay_prices = TTLCache(ttl_seconds=_CACHE_TTL_LONG, max_items=48)


def completed_us_session(now: datetime) -> date:
    """Latest eligible weekday. On holidays the provider may only have an earlier close."""
    eastern = now.astimezone(US_EASTERN)
    day = eastern.date()
    if eastern.hour < 16:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def verified_us_listing(profile: dict | None, symbol: str, cik: str | None) -> bool:
    return bool(
        profile
        and (cik is None or profile.get("cik") == cik)
        and isinstance(profile.get("listed_symbols"), list)
        and canonical_ticker(symbol) in profile["listed_symbols"]
        and profile.get("exchange") in {"Nasdaq", "NYSE", "NYSE American"}
    )


def single_us_listing(profile: dict | None, symbol: str, cik: str | None = None) -> bool:
    return verified_us_listing(profile, symbol, cik) and len(profile["listed_symbols"]) == 1


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
        return number if isfinite(number) and number > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def _raw_quote(payload: dict, cutoff: date, shares_date: date | None) -> dict | None:
    """An as-traded close, with a bounded age and checked share split basis.

    Alpha Vantage Daily Adjusted supplies both raw close and split coefficients.
    Require the series to cover the share-count observation before deriving a
    multiple. Never use dividend-adjusted prices for equity market value.
    """
    series = payload.get("Time Series (Daily)", {})
    if not isinstance(series, dict):
        return None
    rows = []
    for key, row in series.items():
        try:
            day = date.fromisoformat(key)
            if day <= cutoff and isinstance(row, dict):
                rows.append((day, row))
        except (ValueError, TypeError):
            continue
    if not rows:
        return None
    rows.sort(key=lambda row: row[0])
    day, latest = rows[-1]
    price = _positive(latest.get("4. close"))
    if price is None or day.weekday() >= 5 or (cutoff - day).days > 7:
        return None
    # Missing coverage or a split between the reported share count and price
    # means the denominator's share basis cannot be trusted.
    split_basis_verified = bool(
        shares_date is not None and rows[0][0] <= shares_date <= day
        and all(_positive(row.get("8. split coefficient")) == 1 for when, row in rows if shares_date <= when <= day)
        and all((later[0] - earlier[0]).days <= 7 for earlier, later in zip(rows, rows[1:]) if later[0] >= shares_date)
    )
    return {"price": price, "date": day, "source": "Alpha Vantage", "split_basis_verified": split_basis_verified}


async def _daily_series(symbol: str, *, full: bool = False) -> dict | None:
    try:
        async with asyncio.timeout(12):
            async with httpx.AsyncClient() as client:
                payload = await _alpha_vantage_request(
                    client, "TIME_SERIES_DAILY_ADJUSTED", symbol=symbol, outputsize="full" if full else "compact",
                )
        metadata = payload.get("Meta Data") if isinstance(payload, dict) else None
        if not isinstance(metadata, dict) or metadata.get("2. Symbol") != symbol:
            return None
        if full:
            # Keep only the field used by replays, not decades of OHLCV records.
            payload = {key: _positive(row.get("5. adjusted close")) if isinstance(row, dict) else None
                       for key, row in payload["Time Series (Daily)"].items()}
            if payload:
                _replay_prices.set(symbol, payload)
        return payload
    except Exception:
        # No quote is preferable to a silently substituted price.
        return None


async def fetch_research_quote(ticker: str, cutoff: date, shares_date: date | None = None) -> dict | None:
    """Omit shares_date for a close alone; this never verifies a valuation multiple."""
    if not settings.research_quotes_enabled or not settings.alpha_vantage_api_key:
        return None
    # A pre-bell response can contain a partial bar. Never reuse the series
    # for another session, even if the provider already included that date.
    symbol = canonical_ticker(ticker)
    key = f"{symbol}:{cutoff}"
    if cached := _close_series.get(key):
        return _raw_quote(cached, cutoff, shares_date)

    async def load_close() -> dict | None:
        payload = await _daily_series(symbol)
        # A lagging feed can still answer "last available", but retry next time.
        quote = _raw_quote(payload, cutoff, None) if payload else None
        if quote and quote["date"] == cutoff:
            _close_series.set(key, payload)
        return payload

    # Only the public series is shared; split coverage depends on each caller.
    payload = await singleflight(("research-prices", "compact", key), load_close)
    return _raw_quote(payload, cutoff, shares_date) if payload else None


async def replay_return(ticker: str, opening: date, final: date) -> dict | None:
    """Adjusted closes, never raw quotes or same-day/pre-filing prices."""
    if not settings.research_quotes_enabled or not settings.alpha_vantage_api_key:
        return None
    symbol = canonical_ticker(ticker)
    series = _replay_prices.get(symbol)
    if not series:
        series = await singleflight(("research-prices", "full", symbol), lambda: _daily_series(symbol, full=True))
    if not series:
        return None
    prices = []
    for key, value in series.items():
        try:
            day = date.fromisoformat(key)
        except (ValueError, TypeError):
            continue
        if opening < day and (day - final).days <= 7:
            if value is None:
                return None
            prices.append((day, value))
    prices.sort()
    if not prices or (prices[0][0] - opening).days > 7:
        return None
    start, initial = prices[0]
    for (prior, _), (day, value) in zip(prices, prices[1:]):
        if (day - prior).days > 7:
            return None
        if day > final:
            multiple = _positive(value / initial)
            if multiple and isfinite(multiple * 1000):
                return {"start": start, "end": day, "multiple": multiple}
            break
    return None


def build_valuation_inputs(ticker: str, cik: str, data: dict, cutoff: date, *, single_class: bool) -> dict:
    report = build_company_research(ticker, cik, data, cutoff, "ttm")
    values = {item["key"]: item for item in report["metrics"]}
    shares = _pick(
        _facts(data, SHARES_TAG, cutoff, annual=False, quarterly=True, taxonomy="dei", unit="shares"),
        SHARES_TAG,
    ) if single_class else None
    if shares and ((cutoff - shares.end).days > 150 or _positive(shares.value) is None):
        shares = None
    equity = _pick(_facts(data, EQUITY_TAG, cutoff, annual=False, quarterly=True), EQUITY_TAG)
    # Keep the stock of shareholder equity aligned with the financial period.
    if equity and equity.end != report.get("period_end"):
        equity = None
    def value(key):
        return values.get(key, {}).get("value")
    return {
        "ticker": ticker,
        "company_name": report["company_name"],
        "as_of": cutoff,
        "period_start": report["period_start"],
        "period_end": report["period_end"],
        "status": report["status"],
        "revenue": value("revenue"),
        "revenue_label": values.get("revenue", {}).get("label", "Revenue"),
        "revenue_tag": report.get("revenue_tag"),
        "net_income_tag": report.get("net_income_tag"),
        "net_income": value("net_income"),
        "free_cash_flow": value("free_cash_flow"),
        "operating_margin": value("operating_margin"),
        "revenue_growth": value("revenue_growth"),
        "net_interest_income": value("net_interest_income"),
        "book_equity": equity.value if equity else None,
        "shares": shares.value if shares else None,
        "shares_date": shares.end if shares else None,
        "shares_source": _source(cik, shares) if shares else None,
        "equity_source": _source(cik, equity) if equity else None,
        "financial_sources": {key: item["sources"] for key, item in values.items() if item["value"] is not None},
        "quote": None,
        "multiples": None,
    }


def attach_market_quote(inputs: dict, quote: dict | None) -> dict:
    """A quote is useful only when it is date- and share-basis-compatible."""
    if not quote:
        return inputs
    price = _positive(quote.get("price"))
    shares = _positive(inputs.get("shares"))
    quote_date = quote.get("date")
    if not isinstance(quote_date, date) or not price or quote_date > inputs["as_of"] or (inputs["as_of"] - quote_date).days > 7:
        return inputs
    inputs["quote"] = quote
    sources = [source for key in ("net_income", "revenue", "free_cash_flow") for source in inputs["financial_sources"].get(key, [])]
    sources += [source for source in (inputs.get("shares_source"), inputs.get("equity_source")) if source]
    if not shares or not quote.get("split_basis_verified") or any(source["filed_at"] >= quote_date for source in sources):
        return inputs
    market_cap = price * shares
    def multiple(key):
        denominator = _positive(inputs.get(key))
        return market_cap / denominator if denominator else None
    inputs["multiples"] = {"market_cap": market_cap, "price_earnings": multiple("net_income"),
                          "price_sales": multiple("revenue"), "price_book": multiple("book_equity"),
                          "price_free_cash_flow": multiple("free_cash_flow")}
    return inputs
