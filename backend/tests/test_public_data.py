import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import market_data as market


async def test_shared_fetch_survives_one_cancelled_waiter_and_retries_failure():
    from app.services.public_data import singleflight
    entered, finish = asyncio.Event(), asyncio.Event()

    async def fetch():
        entered.set()
        await finish.wait()
        raise ValueError("provider unavailable")

    mock = AsyncMock(side_effect=fetch)
    first = asyncio.create_task(singleflight("q", mock))
    await entered.wait()
    second = asyncio.create_task(singleflight("q", mock))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    finish.set()
    with pytest.raises(ValueError):
        await second
    mock.assert_awaited_once()
    assert await singleflight("q", AsyncMock(return_value=3)) == 3


async def test_shared_company_results_are_independent_and_misses_retry(monkeypatch):
    monkeypatch.setattr(market, "_cache", market._TTLCache())
    monkeypatch.setattr(market.settings, "market_data_provider", "yfinance")
    monkeypatch.setattr(market.settings, "alpha_vantage_api_key", "")
    data = SimpleNamespace(ticker="XYZ", provider_payload={"notes": []})
    fetch = AsyncMock(side_effect=[None, data])
    monkeypatch.setattr(market, "_fetch_yfinance_company_data", fetch)
    assert await market.fetch_company_data("XYZ") is None
    first, second = await asyncio.gather(market.fetch_company_data("XYZ"), market.fetch_company_data("xyz"))
    first.provider_payload["notes"].append("only first")
    assert not second.provider_payload["notes"]
    assert not (await market.fetch_company_data("XYZ")).provider_payload["notes"]
    assert fetch.await_count == 2


def test_cache_is_bounded_and_evicts_least_recently_used():
    cache = market._TTLCache(max_items=2)
    cache.set("one", 1, 60)
    cache.set("two", 2, 60)
    assert cache.get("one") == 1
    cache.set("three", 3, 60)
    assert cache.get("two") is None and cache.get("one") == 1


async def test_coalesce_each_fx_pair_but_never_cache_a_miss(monkeypatch):
    monkeypatch.setattr(market, "_cache", market._TTLCache())
    fetch = AsyncMock(side_effect=[None, None, 0.8, 1.3])
    monkeypatch.setattr(market, "_fetch_fx_rate_direct", fetch)
    assert await market.get_fx_rate_optional("USD", "GBP") is None
    assert await asyncio.gather(*(market.get_fx_rate_optional("USD", "GBP") for _ in range(8))) == [0.8] * 8
    assert await market.get_fx_rate_optional("USD", "CAD") == 1.3
    assert fetch.await_count == 4
