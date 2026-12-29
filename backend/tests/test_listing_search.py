from unittest.mock import Mock

import httpx
import pytest

from app.services import listing_search
from app.services.listing_search import ListingSearchUnavailable, search_listings
from app.services.reasoning.simple_cache import TTLCache


@pytest.fixture
def yahoo(monkeypatch):
    monkeypatch.setattr(listing_search, "_cache", TTLCache(ttl_seconds=300))
    handler = Mock()
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    return handler


async def test_portfolio_keeps_global_listings_and_filters_bad_or_duplicate_rows(client, yahoo):
    yahoo.return_value = httpx.Response(200, json={"quotes": [
        None, {"quoteType": "EQUITY"}, {"quoteType": "EQUITY", "symbol": "../invalid"},
        {"quoteType": "CRYPTOCURRENCY", "symbol": "BTC-USD"},
        {"quoteType": "ETF", "symbol": "vusa.l", "longname": "Vanguard S&P 500", "exchange": "LSE"},
        {"quoteType": "ETF", "symbol": "VUSA.L", "longname": "Duplicate"},
        {"quoteType": "EQUITY", "symbol": "0700.HK", "shortname": "Tencent", "longname": 123},
        {"quoteType": "EQUITY", "symbol": "BRK-B", "exchange": None},
    ]})
    response = await client.get("/api/portfolio/search", params={"q": "  Mixed  listings  "})
    assert response.status_code == 200
    assert response.json() == [
        {"ticker": "VUSA.L", "name": "Vanguard S&P 500", "exchange": "LSE"},
        {"ticker": "0700.HK", "name": "Tencent", "exchange": ""},
        {"ticker": "BRK-B", "name": "BRK-B", "exchange": ""},
    ]
    assert yahoo.call_args.args[0].url.params["q"] == "Mixed listings"
    results = await search_listings("MIXED LISTINGS")
    results[0]["name"] = "Replaced by the caller"
    assert await search_listings("mixed listings") == response.json()
    yahoo.assert_called_once()


async def test_limits_results_and_skips_invalid_queries(yahoo):
    for term in ("", "   ", "x" * 101):
        assert await search_listings(term) == []
    yahoo.assert_not_called()
    yahoo.return_value = httpx.Response(200, json={"quotes": [
        {"quoteType": "EQUITY", "symbol": f"T{i}"} for i in range(10)
    ]})
    assert [row["ticker"] for row in await search_listings("t")] == [f"T{i}" for i in range(8)]


@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("timeout"), httpx.Response(429), httpx.Response(200, text="not json"),
    httpx.Response(200, json={"quotes": None}), httpx.Response(200, json={}),
])
async def test_provider_error_is_distinct_from_no_match_and_never_cached(client, yahoo, failure):
    yahoo.side_effect = [failure, httpx.Response(503), httpx.Response(200, json={"quotes": []})]
    with pytest.raises(ListingSearchUnavailable):
        await search_listings("example")
    response = await client.get("/api/portfolio/search?q=example")
    assert response.status_code == 200
    assert response.json() == []
    assert await search_listings("example") == []
    assert await search_listings("example") == []
    assert yahoo.call_count == 3
