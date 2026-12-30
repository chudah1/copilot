import asyncio
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.config import settings
from app.schemas.research_idea import ResearchIdeaCompany
from app.services import idea_quotes, research_valuation as valuation
from app.services.research_valuation import _raw_quote, attach_market_quote, build_valuation_inputs, fetch_research_quote
from tests.test_quarterly_research import payload


CUTOFF = date(2025, 5, 5)


def valuation_payload():
    data = payload()
    gaap = data["facts"]["us-gaap"]
    revenue = gaap["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    gaap["NetIncomeLoss"] = {"units": {"USD": [{**record, "val": record["val"] / 10} for record in revenue]}}
    gaap["StockholdersEquity"] = {"units": {"USD": [{"val": 400, "end": "2025-03-31", "filed": "2025-05-01", "accn": "0000000001-25-000005", "form": "10-Q"}]}}
    data["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"val": 100, "end": "2025-04-28", "filed": "2025-05-01", "accn": "0000000001-25-000005", "form": "10-Q"},
        {"val": 200, "end": "2025-05-04", "filed": "2025-06-01", "accn": "0000000001-25-000006", "form": "10-Q"},
    ]}}}
    return data


def test_as_of_valuation_uses_ttm_and_point_in_time_shares():
    result = build_valuation_inputs("TEST", "1", valuation_payload(), CUTOFF, single_class=True)
    assert result["revenue"] == 500
    assert result["period_start"] == date(2024, 4, 1)
    assert result["revenue_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert result["net_income_tag"] == "NetIncomeLoss"
    assert result["net_income"] == 50
    assert result["free_cash_flow"] == 90
    assert result["shares"] == 100
    assert result["shares_date"] == date(2025, 4, 28)
    assert result["book_equity"] == 400
    assert result["multiples"] is None

    attach_market_quote(result, {"price": 10, "date": CUTOFF, "source": "fixture", "split_basis_verified": True})
    assert result["multiples"] == {
        "market_cap": 1000, "price_earnings": 20, "price_sales": 2, "price_book": 2.5, "price_free_cash_flow": 1000 / 90,
    }


def test_negative_profit_and_multiclass_issuer_not_assigned_wrong_multiples():
    data = valuation_payload()
    result = build_valuation_inputs("TEST", "1", data, CUTOFF, single_class=True)
    result["net_income"] = -5
    quote = {"price": 10, "date": CUTOFF, "source": "fixture", "split_basis_verified": True}
    attach_market_quote(result, quote)
    assert result["multiples"]["price_earnings"] is None
    multi = build_valuation_inputs("TEST", "1", data, CUTOFF, single_class=False)
    attach_market_quote(multi, quote)
    assert multi["shares"] is None
    assert multi["multiples"] is None


def test_price_before_filing_is_not_combined_with_later_known_financials():
    result = build_valuation_inputs("TEST", "1", valuation_payload(), CUTOFF, single_class=True)
    attach_market_quote(result, {"price": 10, "date": date(2025, 4, 30), "source": "fixture", "split_basis_verified": True})
    assert result["multiples"] is None
    attach_market_quote(result, {"price": 10, "date": date(2025, 5, 1), "source": "fixture", "split_basis_verified": True})
    assert result["multiples"] is None  # filing time is not known within the day


def test_raw_price_and_split_coverage_are_required():
    values = {"Time Series (Daily)": {
        "2025-04-28": {"4. close": "20", "5. adjusted close": "8", "8. split coefficient": "1"},
        "2025-05-05": {"4. close": "10", "5. adjusted close": "4", "8. split coefficient": "2"},
        "2025-05-06": {"4. close": "11", "8. split coefficient": "1"},
    }}
    quote = _raw_quote(values, CUTOFF, date(2025, 4, 28))
    assert quote["price"] == 10
    assert quote["date"] == CUTOFF
    assert quote["split_basis_verified"] is False
    values["Time Series (Daily)"]["2025-05-05"]["8. split coefficient"] = "1"
    assert _raw_quote(values, CUTOFF, date(2025, 4, 28))["split_basis_verified"]
    assert not _raw_quote(values, CUTOFF, date(2025, 4, 27))["split_basis_verified"]
    assert _raw_quote(values, date(2025, 6, 1), date(2025, 4, 28)) is None


@pytest.fixture
def price_request(monkeypatch):
    monkeypatch.setattr(settings, "research_quotes_enabled", True)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", "fixture")
    monkeypatch.setattr(valuation, "_close_series", valuation.TTLCache(ttl_seconds=3600))
    monkeypatch.setattr(valuation, "_replay_prices", valuation.TTLCache(ttl_seconds=3600))
    request = AsyncMock()
    monkeypatch.setattr(valuation, "_alpha_vantage_request", request)
    return request


async def test_concurrent_prices_share_only_matching_public_series(price_request):
    async def provider(client, function, *, symbol, outputsize):
        await asyncio.sleep(0)  # Let all other readers encounter the same cold cache.
        return {"Meta Data": {"2. Symbol": symbol}, "Time Series (Daily)": {
            "2025-05-02": {"4. close": "9", "5. adjusted close": "4"},
            "2025-05-05": {"4. close": "11" if symbol == "OTHER" else "10",
                           "5. adjusted close": "5", "8. split coefficient": "1"},
            "2025-05-06": {"5. adjusted close": "6"},
        }}

    price_request.side_effect = provider
    prior = date(2025, 5, 2)
    plain, verified, previous, other, first, second = await asyncio.gather(
        fetch_research_quote("TEST", CUTOFF),
        fetch_research_quote("TEST_US_EQ", CUTOFF, CUTOFF),
        fetch_research_quote("TEST", prior),
        fetch_research_quote("OTHER", CUTOFF),
        valuation.replay_return("TEST", date(2025, 5, 1), CUTOFF),
        valuation.replay_return("TEST_US_EQ", prior, CUTOFF),
    )
    assert plain["price"] == 10 and not plain["split_basis_verified"]
    assert verified["price"] == 10 and verified["split_basis_verified"]
    assert previous["price"] == 9 and other["price"] == 11
    assert first["multiple"] == 1.5 and second["multiple"] == 1.2
    assert sorted((call.kwargs["symbol"], call.kwargs["outputsize"]) for call in price_request.await_args_list) == [
        ("OTHER", "compact"), ("TEST", "compact"), ("TEST", "compact"), ("TEST", "full"),
    ]


async def test_concurrent_lagging_quote_is_retried_after_flight(price_request):
    async def lagging(client, function, **params):
        await asyncio.sleep(0)
        return {"Meta Data": {"2. Symbol": "TEST"}, "Time Series (Daily)": {
            "2025-05-02": {"4. close": "9"},
        }}

    price_request.side_effect = lagging
    quotes = await asyncio.gather(*(fetch_research_quote("TEST", CUTOFF) for _ in range(3)))
    assert all(quote["price"] == 9 for quote in quotes)
    price_request.assert_awaited_once()
    price_request.side_effect = None
    price_request.return_value = {"Meta Data": {"2. Symbol": "TEST"}, "Time Series (Daily)": {
        "2025-05-05": {"4. close": "10"},
    }}
    assert (await fetch_research_quote("TEST", CUTOFF))["price"] == 10
    assert price_request.await_count == 2


@pytest.mark.parametrize(("utc", "session"), [
    ("2025-01-15T20:59:59", "2025-01-14"),  # EST
    ("2025-01-15T21:00:00", "2025-01-15"),
    ("2025-05-05T19:59:59", "2025-05-02"),  # EDT, Monday before the bell
    ("2025-05-05T20:00:00", "2025-05-05"),
    ("2025-05-06T01:00:00", "2025-05-05"),  # UTC midnight isn't a new US session
    ("2025-05-11T22:00:00", "2025-05-09"),
])
def test_last_completed_us_session(utc, session):
    now = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
    assert valuation.completed_us_session(now) == date.fromisoformat(session)


async def test_valuation_and_idea_share_completed_session_without_changing_filing_cutoff(client, price_request):
    profile = {"cik": "1", "listed_symbols": ["TEST"], "exchange": "Nasdaq"}
    company = ResearchIdeaCompany(
        ticker="TEST", name="Test Inc.", cik="1", role="Example", connection="Example.", check="Sales?",
    )
    prior = {
        "2025-04-28": {"4. close": "8", "8. split coefficient": "1"},
        "2025-05-02": {"4. close": "9", "8. split coefficient": "1"},
    }
    price_request.side_effect = [
        {"Meta Data": {"2. Symbol": "TEST"}, "Time Series (Daily)": {
            **prior, "2025-05-05": {"4. close": price, "8. split coefficient": "1"},
        }}
        for price in ("99", "10")
    ]
    path = "/api/research/companies/TEST/valuation"
    with (
        patch("app.routes.research.datetime") as clock,
        patch.object(idea_quotes, "datetime", clock),
        patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", valuation_payload()))),
        patch("app.routes.research.get_company_profile", AsyncMock(return_value=profile)),
        patch.object(idea_quotes, "get_company_profile", AsyncMock(return_value=profile)),
    ):
        clock.now.return_value = datetime(2025, 5, 5, 19, 59, tzinfo=timezone.utc)
        idea = await idea_quotes.quote_idea("TEST last close", [company])
        assert "US$9.00" in idea.explanation
        before = (await client.get(path)).json()
        assert before["as_of"] == "2025-05-05"
        assert before["quote"]["date"] == "2025-05-02"
        assert before["multiples"]["market_cap"] == 900

        clock.now.return_value = datetime(2025, 5, 5, 20, tzinfo=timezone.utc)
        after = (await client.get(path + "?as_of=2025-05-05")).json()
        assert after["quote"]["date"] == "2025-05-05"
        assert after["multiples"]["market_cap"] == 1000
        idea = await idea_quotes.quote_idea("TEST last close", [company])
        assert "US$10.00" in idea.explanation
        assert price_request.await_count == 2


async def test_public_valuation_route_historical_never_calls_quote_or_current_profile(client, price_request):
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", valuation_payload()))), patch("app.routes.research.get_company_profile", AsyncMock()) as profile, patch("app.routes.research.fetch_research_quote", AsyncMock()) as quote:
        response = await client.get("/api/research/companies/TEST/valuation?as_of=2025-05-05")
        assert response.status_code == 200
        result = response.json()
        assert result["period_start"] == "2024-04-01"
        assert result["revenue_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
        assert result["net_income_tag"] == "NetIncomeLoss"
        assert result["net_income"] == 50
        assert result["shares"] is None
        assert result["quote"] is None
        profile.assert_not_awaited()
        quote.assert_not_awaited()
    assert (await client.get("/api/research/companies/TEST/valuation?as_of=2999-01-01")).status_code == 400


async def test_public_quote_provider_disabled_does_not_fetch_prices(client, monkeypatch):
    monkeypatch.setattr(settings, "research_quotes_enabled", False)
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", valuation_payload()))), patch("app.routes.research.fetch_research_quote", AsyncMock()) as quote:
        response = await client.get("/api/research/companies/TEST/valuation")
        assert response.status_code == 200
        assert response.json()["quote_mode"] == "manual"
        quote.assert_not_awaited()


async def test_only_valid_matching_closes_are_cached_and_basis_is_checked_per_request(price_request, monkeypatch):
    series = {"2025-05-05": {"4. close": "10", "8. split coefficient": "1"}}
    metadata = {"2. Symbol": "TEST"}
    invalid = [
        {"Time Series (Daily)": series},
        {"Meta Data": {"2. Symbol": "OTHER"}, "Time Series (Daily)": series},
        {"Meta Data": metadata, "Time Series (Daily)": []},
        {"Meta Data": metadata, "Time Series (Daily)": {"2025-05-05": {"4. close": "NaN"}}},
    ]
    price_request.side_effect = [*invalid, {"Meta Data": metadata, "Time Series (Daily)": series}]
    for _ in invalid:
        assert await fetch_research_quote("TEST", CUTOFF, CUTOFF) is None
    quote = await fetch_research_quote("TEST_US_EQ", CUTOFF, CUTOFF)
    assert price_request.await_args.kwargs["symbol"] == "TEST"
    assert quote["price"] == 10 and quote["split_basis_verified"]
    assert not (await fetch_research_quote("TEST", CUTOFF))["split_basis_verified"]
    monkeypatch.setattr(settings, "research_quotes_enabled", False)
    assert await fetch_research_quote("TEST", CUTOFF) is None
    assert price_request.await_count == len(invalid) + 1
