from datetime import date
from unittest.mock import AsyncMock, patch

from app.services.company_research import build_company_research


async def test_profile_description_is_cached_and_optional(client, monkeypatch):
    from app.services import market_data

    monkeypatch.setattr(market_data, "_cache", market_data._TTLCache())
    profile = {"name": "Example", "filings_url": "https://www.sec.gov/", "industry": "Software"}
    with patch("app.routes.research.get_company_profile", AsyncMock(return_value=profile)), patch(
        "app.services.market_data._yfinance_info_sync",
        side_effect=[
            {"symbol": "BRK-A", "longBusinessSummary": "Example  makes software."},
            {"symbol": "OTHER", "longBusinessSummary": "Wrong company."},
            TimeoutError(),
        ],
    ) as info:
        for symbol in ["BRK.A", "BRK-A"]:
            response = await client.get(f"/api/research/companies/{symbol}/profile")
            assert response.json()["description"] == "Example makes software."
        info.assert_called_once_with("BRK-A")
        for symbol in ["EXM.L", "EXM2"]:
            response = await client.get(f"/api/research/companies/{symbol}/profile")
            assert response.json()["description"] is None
            assert response.json()["industry"] == "Software"
        assert info.call_args_list[1].args == ("EXM.L",)


def annual(value, *, year=2024, filed=None, accession=None, form="10-K"):
    return {
        "val": value, "start": f"{year}-01-01", "end": f"{year}-12-31",
        "filed": filed or f"{year + 1}-02-20", "accn": accession or f"0000000001-{year % 100:02}-000001",
        "form": form,
    }


def instant(value, **kwargs):
    fact = annual(value, **kwargs)
    fact.pop("start")
    return fact


def facts_payload(*, restatement=True):
    current = annual(120)
    prior = annual(100, year=2023, filed=current["filed"], accession=current["accn"])
    quarterly = {**annual(900), "start": "2024-10-01", "form": "10-Q"}
    revenue = [current, prior, quarterly, annual(500, year=2025)]
    if restatement:
        revenue.append(annual(135, filed="2025-05-01", accession="0000000001-25-000002", form="10-K/A"))
    return {
        "entityName": "Example Corporation",
        "facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in {
            "RevenueFromContractWithCustomerExcludingAssessedTax": revenue,
            "OperatingIncomeLoss": [annual(30)],
            "NetIncomeLoss": [annual(-5)],
            "NetCashProvidedByUsedInOperatingActivities": [annual(50)],
            "AssetsCurrent": [instant(60)],
            "LiabilitiesCurrent": [instant(40)],
        }.items()}},
    }


def metric(result, name):
    return next(item for item in result["metrics"] if item["key"] == name)


def test_history_keeps_definitions_and_uses_only_same_filing_operating_profit():
    payload = facts_payload()
    before = build_company_research("EXM", "1", payload, date(2025, 3, 1))["history"][-1]
    assert before["period_start"] == date(2024, 1, 1)
    assert before["operating_margin"] == 25
    assert before["net_income_tag"] == "NetIncomeLoss"
    assert before["revenue_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    amended = build_company_research("EXM", "1", payload, date(2025, 6, 1))["history"][-1]
    assert amended["revenue"] == 135
    assert amended["operating_margin"] is None
    assert amended["net_income_tag"] is None


def test_history_does_not_infer_operating_margin_for_banks_or_zero_sales():
    payload = facts_payload(restatement=False)
    facts = payload["facts"]["us-gaap"]
    facts["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"] = [annual(0)]
    assert build_company_research("EXM", "1", payload, date(2025, 3, 1))["history"][0]["operating_margin"] is None
    facts["RevenuesNetOfInterestExpense"] = {"units": {"USD": [annual(80)]}}
    bank = build_company_research("EXM", "1", payload, date(2025, 3, 1))["history"][0]
    assert bank["revenue_label"] == "Net revenue"
    assert bank["operating_margin"] is None


def test_annual_fundamentals_use_only_available_comparable_facts():
    report = build_company_research("EXM", "1", facts_payload(), date(2025, 3, 1))
    assert report["period_end"] == date(2024, 12, 31)
    assert report["filed_at"] == date(2025, 2, 20)
    assert metric(report, "revenue")["value"] == 120
    assert round(metric(report, "revenue_growth")["value"], 3) == 20
    assert metric(report, "operating_margin")["value"] == 25
    assert metric(report, "net_income")["value"] == -5
    assert metric(report, "operating_cash_flow")["value"] == 50
    assert metric(report, "current_ratio")["value"] == 1.5
    for item in report["metrics"]:
        assert all(source["filed_at"] <= date(2025, 3, 1) for source in item["sources"])
    assert len(metric(report, "revenue_growth")["sources"]) == 2


def test_later_amendment_changes_only_later_snapshot_and_not_backfilled_metrics():
    later = build_company_research("EXM", "1", facts_payload(), date(2025, 6, 1))
    earlier = build_company_research("EXM", "1", facts_payload(), date(2025, 3, 1))
    assert metric(later, "revenue")["value"] == 135
    assert metric(earlier, "revenue")["value"] == 120
    assert metric(later, "operating_income")["value"] is None
    assert metric(later, "operating_margin")["value"] is None


def test_no_filing_available_before_cutoff():
    report = build_company_research("EXM", "1", facts_payload(), date(2024, 12, 31))
    assert report["status"] == "unavailable" and report["metrics"] == []


def test_noncomparable_currency_and_partial_period_do_not_fill_missing_facts():
    payload = facts_payload()
    payload["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"] = {"EUR": [annual(30)]}
    payload["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"] = [{**annual(20), "start": "2024-07-01"}]
    report = build_company_research("EXM", "1", payload, date(2025, 3, 1))
    assert metric(report, "operating_income")["value"] is None
    assert metric(report, "net_income")["value"] is None


async def test_public_research_endpoint_historical_snapshot_and_missing_coverage(client):
    with patch("app.routes.research.get_company_facts", new_callable=AsyncMock, return_value=("1", facts_payload())) as lookup:
        response = await client.get("/api/research/companies/EXM?as_of=2025-03-01")
    assert response.status_code == 200
    assert response.json()["as_of"] == "2025-03-01"
    assert response.json()["status"] == "available"
    assert metric(response.json(), "revenue")["value"] == 120
    lookup.assert_awaited_once_with("EXM")

    with patch("app.routes.research.get_company_facts", new_callable=AsyncMock, return_value=None):
        response = await client.get("/api/research/companies/EXM.L")
    assert response.json()["status"] == "unsupported"


async def test_research_endpoint_provider_failure_and_future_date(client):
    with patch("app.routes.research.get_company_facts", new_callable=AsyncMock, side_effect=RuntimeError("provider down")) as lookup:
        response = await client.get("/api/research/companies/EXM")
        assert response.status_code == 503
        response = await client.get("/api/research/companies/EXM?as_of=2999-01-01")
        assert response.status_code == 400
    assert lookup.await_count == 1
