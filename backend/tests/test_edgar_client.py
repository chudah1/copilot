import asyncio
from datetime import date
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services import edgar


def _empty_submissions() -> dict:
    return {
        "filings": {
            "recent": {
                "form": [],
                "filingDate": [],
                "accessionNumber": [],
                "primaryDocument": [],
                "items": [],
            }
        }
    }


@pytest.fixture(autouse=True)
def clear_edgar_caches():
    edgar._submissions_cache.clear()
    edgar._submissions_inflight.clear()
    edgar._company_facts_cache.clear()
    edgar._company_facts_inflight.clear()
    yield
    edgar._submissions_cache.clear()
    edgar._submissions_inflight.clear()
    edgar._company_facts_cache.clear()
    edgar._company_facts_inflight.clear()


@pytest.mark.asyncio
async def test_8k_and_form4_share_one_submissions_fetch():
    request_json = AsyncMock(return_value=_empty_submissions())

    with (
        patch("app.services.edgar.get_cik_for_ticker", new=AsyncMock(return_value="320193")),
        patch("app.services.edgar._request_json", new=request_json),
    ):
        await edgar.get_recent_8k_filings("AAPL", since=date(2026, 7, 1))
        await edgar.get_recent_form4_transactions("AAPL", since=date(2026, 7, 1))

    request_json.assert_awaited_once_with(
        "https://data.sec.gov/submissions/CIK0000320193.json"
    )


@pytest.mark.asyncio
async def test_concurrent_requests_for_same_cik_are_coalesced():
    release = asyncio.Event()

    async def slow_response(_url: str) -> dict:
        await release.wait()
        return _empty_submissions()

    request_json = AsyncMock(side_effect=slow_response)

    with (
        patch("app.services.edgar.get_cik_for_ticker", new=AsyncMock(return_value="1045810")),
        patch("app.services.edgar._request_json", new=request_json),
    ):
        first = asyncio.create_task(
            edgar.get_recent_8k_filings("NVDA", since=date(2026, 7, 1))
        )
        second = asyncio.create_task(
            edgar.get_recent_8k_filings("NVDA", since=date(2026, 7, 1))
        )
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)

    assert request_json.await_count == 1


@pytest.mark.asyncio
async def test_request_retries_429_and_honours_retry_after():
    request = httpx.Request("GET", "https://data.sec.gov/example.json")
    responses = [
        httpx.Response(429, headers={"Retry-After": "2"}, request=request),
        httpx.Response(200, json={"ok": True}, request=request),
    ]
    client = AsyncMock()
    client.get = AsyncMock(side_effect=responses)
    sleep = AsyncMock()

    with (
        patch("app.services.edgar._get_http_client", new=AsyncMock(return_value=client)),
        patch("app.services.edgar._wait_for_request_slot", new=AsyncMock()),
        patch("app.services.edgar.asyncio.sleep", new=sleep),
    ):
        result = await edgar._request_json("https://data.sec.gov/example.json")

    assert result == {"ok": True}
    assert client.get.await_count == 2
    sleep.assert_awaited_once_with(2.0)


@pytest.mark.asyncio
async def test_request_does_not_retry_non_transient_4xx():
    request = httpx.Request("GET", "https://data.sec.gov/missing.json")
    client = AsyncMock()
    client.get = AsyncMock(
        return_value=httpx.Response(404, request=request)
    )

    with (
        patch("app.services.edgar._get_http_client", new=AsyncMock(return_value=client)),
        patch("app.services.edgar._wait_for_request_slot", new=AsyncMock()),
    ):
        with pytest.raises(httpx.HTTPStatusError):
            await edgar._request_json("https://data.sec.gov/missing.json")

    client.get.assert_awaited_once()


async def test_company_facts_coalesce_same_issuer_and_cache_by_cik():
    data = {"entityName": "Alphabet Inc.", "facts": {}}
    lookup = AsyncMock(return_value={"GOOG": "1652044", "GOOGL": "1652044"})
    request = AsyncMock(return_value=data)
    with patch.object(edgar, "_load_ticker_cik_map", lookup), patch.object(edgar, "_request_json", request):
        first, second = await asyncio.gather(edgar.get_company_facts("GOOG"), edgar.get_company_facts("GOOGL"))
        assert first == second == ("1652044", data)
        assert await edgar.get_company_facts("GOOG") == first
        assert await edgar.get_company_facts("GOOGL.L") is None
    request.assert_awaited_once_with("https://data.sec.gov/api/xbrl/companyfacts/CIK0001652044.json")


@pytest.mark.parametrize("ticker", ["BRK.B", "brk.b_us_eq", "BRK-B"])
async def test_share_class_resolves_consistently_for_monitoring_and_research(ticker):
    submissions = {"tickers": ["BRK-A", "BRK-B"], "exchanges": ["Other", "NYSE"]}
    facts = {"facts": {}}
    with (
        patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value={"BRK-B": "1067983"})),
        patch.object(edgar, "_request_json", AsyncMock(return_value=facts)),
        patch.object(edgar, "_get_submissions", AsyncMock(return_value=submissions)),
    ):
        assert await edgar.get_cik_for_ticker(ticker) == "1067983"
        assert await edgar.get_company_facts(ticker) == ("1067983", facts)
        assert (await edgar.get_company_profile(ticker))["exchange"] == "NYSE"


@pytest.mark.parametrize("ticker", ["TEST.L", "TEST_UK_EQ", "TESTL_EQ", "TEST_ZZ_EQ"])
async def test_exchange_suffix_cannot_match_a_different_sec_security(ticker):
    mapping = {"TEST": "1", "TEST-L": "2", "TESTL": "3"}
    with (
        patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value=mapping)),
        patch.object(edgar, "_request_json", AsyncMock()) as request,
        patch.object(edgar, "_get_submissions", AsyncMock()) as submissions,
    ):
        assert await edgar.get_cik_for_ticker(ticker) is None
        assert await edgar.get_company_facts(ticker) is None
        assert await edgar.get_company_profile(ticker) is None
    request.assert_not_awaited()
    submissions.assert_not_awaited()


async def test_exact_sec_symbol_wins_before_alias_lookup():
    mapping = {"BRK.B": "1", "BRK-B": "2"}
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value=mapping)):
        assert await edgar.get_cik_for_ticker(" brk.b ") == "1"


async def test_monitoring_lookup_is_optional_but_research_exposes_outages():
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(side_effect=RuntimeError("offline"))):
        assert await edgar.get_cik_for_ticker("AAPL") is None
        with pytest.raises(RuntimeError, match="offline"):
            await edgar.get_company_facts("AAPL")
        with pytest.raises(RuntimeError, match="offline"):
            await edgar.get_company_profile("AAPL")


async def test_company_facts_failed_fetch_can_retry():
    lookup = AsyncMock(return_value={"NVDA": "1045810"})
    request = AsyncMock(side_effect=[RuntimeError("offline"), {"facts": {}}])
    with patch.object(edgar, "_load_ticker_cik_map", lookup), patch.object(edgar, "_request_json", request):
        with pytest.raises(RuntimeError):
            await edgar.get_company_facts("NVDA")
        assert await edgar.get_company_facts("NVDA") == ("1045810", {"facts": {}})
    assert request.await_count == 2


async def test_profile_uses_submissions_metadata_for_exact_symbol():
    payload = {"name": "Example Bank", "sicDescription": "National Commercial Banks", "tickers": ["TEST", "TEST-P"], "exchanges": ["NYSE", "Nasdaq"], "fiscalYearEnd": "1231"}
    with patch.object(edgar, "_load_ticker_cik_map", AsyncMock(return_value={"TEST": "1"})), patch.object(edgar, "_get_submissions", AsyncMock(return_value=payload)) as load:
        result = await edgar.get_company_profile("TEST")
        assert result["industry"] == "National Commercial Banks"
        assert result["exchange"] == "NYSE"
        assert await edgar.get_company_profile("TEST.L") is None
        load.assert_awaited_once_with("1")
