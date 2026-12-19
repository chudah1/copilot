from datetime import date
from unittest.mock import AsyncMock, patch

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


async def test_public_valuation_route_historical_never_calls_quote_or_current_profile(client):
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
    from app.config import settings
    monkeypatch.setattr(settings, "research_quotes_enabled", False)
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", valuation_payload()))), patch("app.routes.research.fetch_research_quote", AsyncMock()) as quote:
        response = await client.get("/api/research/companies/TEST/valuation")
        assert response.status_code == 200
        assert response.json()["quote_mode"] == "manual"
        quote.assert_not_awaited()


async def test_quote_requires_matching_provider_symbol(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "research_quotes_enabled", True)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", "fixture")
    data = {"Time Series (Daily)": {"2025-05-05": {"4. close": "10", "8. split coefficient": "1"}}}
    with patch("app.services.research_valuation._cached_request", AsyncMock(return_value=data)) as request:
        assert await fetch_research_quote("TEST", CUTOFF, CUTOFF) is None
        data["Meta Data"] = {"2. Symbol": "OTHER"}
        assert await fetch_research_quote("TEST", CUTOFF, CUTOFF) is None
        data["Meta Data"] = {"2. Symbol": "TEST"}
        quote = await fetch_research_quote("TEST_US_EQ", CUTOFF, CUTOFF)
        assert request.await_args.kwargs["symbol"] == "TEST"
        assert quote["price"] == 10
