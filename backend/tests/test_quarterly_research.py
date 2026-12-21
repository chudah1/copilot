from datetime import date
from unittest.mock import AsyncMock, patch

from app.services.company_research import build_company_research


def row(value, start, end, filed, number, form="10-Q"):
    return {"val": value, "start": start, "end": end, "filed": filed, "accn": f"0000000001-{filed[2:4]}-{number:06d}", "form": form}


def payload():
    quarters = [
        ("2024-01-01", "2024-03-31", "2024-05-01", 1, 100, 20),
        ("2024-04-01", "2024-06-30", "2024-08-01", 2, 110, 30),
        ("2024-07-01", "2024-09-30", "2024-11-01", 3, 120, 40),
        ("2025-01-01", "2025-03-31", "2025-05-01", 5, 140, 60),
    ]
    revenues = [row(value, start, end, filed, number) for start, end, filed, number, value, _ in quarters]
    revenues.extend([
        row(460, "2024-01-01", "2024-12-31", "2025-02-20", 4, "10-K"),
        row(330, "2024-01-01", "2024-09-30", "2024-11-01", 3),
        row(80, "2023-01-01", "2023-03-31", "2024-05-01", 1),
    ])
    cash = [
        row(20, "2024-01-01", "2024-03-31", "2024-05-01", 1),
        row(50, "2024-01-01", "2024-06-30", "2024-08-01", 2),
        row(90, "2024-01-01", "2024-09-30", "2024-11-01", 3),
        row(140, "2024-01-01", "2024-12-31", "2025-02-20", 4, "10-K"),
        row(60, "2025-01-01", "2025-03-31", "2025-05-01", 5),
    ]
    capex = [{**item, "val": item["val"] / 2} for item in cash]
    operating = [{**item, "val": item["val"] * 0.2} for item in revenues]
    assets = [{**row(200, "2025-01-01", "2025-03-31", "2025-05-01", 5)}]
    assets[0].pop("start")
    return {"entityName": "Test", "facts": {"us-gaap": {
        tag: {"units": {"USD": values}} for tag, values in {
            "RevenueFromContractWithCustomerExcludingAssessedTax": revenues,
            "OperatingIncomeLoss": operating,
            "NetCashProvidedByUsedInOperatingActivities": cash,
            "PaymentsToAcquirePropertyPlantAndEquipment": capex,
            "AssetsCurrent": assets,
            "LiabilitiesCurrent": [{**assets[0], "val": 100}],
            "ResearchAndDevelopmentExpense": [{**item, "val": 0.1 * item["val"]} for item in revenues],
        }.items()
    }}}


def metrics(report):
    return {item["key"]: item for item in report["metrics"]}


def test_quarter_derives_ytd_cash_and_preserves_sources():
    result = build_company_research("TEST", "1", payload(), date(2024, 11, 2), "quarterly")
    assert result["period_end"] == date(2024, 9, 30)
    m = metrics(result)
    assert m["revenue"]["value"] == 120
    assert m["operating_cash_flow"]["value"] == 40
    assert m["free_cash_flow"]["value"] == 20
    assert len(m["operating_cash_flow"]["sources"]) == 2
    assert m["research_development"]["value"] == 12
    assert m["current_ratio"]["value"] is None


def test_fourth_quarter_only_appears_after_annual_filing():
    before = build_company_research("TEST", "1", payload(), date(2025, 2, 19), "quarterly")
    after = build_company_research("TEST", "1", payload(), date(2025, 2, 20), "quarterly")
    assert before["period_end"] == date(2024, 9, 30)
    assert after["period_start"] == date(2024, 10, 1)
    assert metrics(after)["revenue"]["value"] == 130
    assert metrics(after)["operating_cash_flow"]["value"] == 50


def test_ttm_sums_four_contiguous_quarters_not_ytd_or_balance_sheets():
    report = build_company_research("TEST", "1", payload(), date(2025, 5, 1), "ttm")
    assert report["status"] == "available"
    assert report["period_start"] == date(2024, 4, 1)
    assert report["period_end"] == date(2025, 3, 31)
    m = metrics(report)
    assert m["revenue"]["value"] == 500
    assert m["operating_income"]["value"] == 100
    assert m["operating_cash_flow"]["value"] == 180
    assert m["free_cash_flow"]["value"] == 90
    assert m["current_ratio"]["value"] == 2
    assert m["revenue_growth"]["value"] is None
    assert all(s["filed_at"] <= date(2025, 5, 1) for item in m.values() for s in item["sources"])


def test_ttm_refuses_missing_quarter():
    data = payload()
    revenue = data["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    revenue[:] = [item for item in revenue if item["end"] not in {"2024-06-30", "2024-03-31"}]
    report = build_company_research("TEST", "1", data, date(2025, 5, 1), "ttm")
    assert report["status"] == "unavailable"


def test_ttm_can_reconcile_annual_and_comparable_ytd_even_if_quarter_missing():
    data = payload()
    revenue = data["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"]
    revenue[:] = [item for item in revenue if item["end"] != "2024-06-30"]
    report = build_company_research("TEST", "1", data, date(2025, 5, 1), "ttm")
    assert metrics(report)["revenue"]["value"] == 500


def test_latest_bank_revenue_is_not_replaced_with_old_industrial_tag():
    data = payload()
    gaap = data["facts"]["us-gaap"]
    gaap["RevenuesNetOfInterestExpense"] = {"units": {"USD": [row(80, "2025-04-01", "2025-06-30", "2025-08-01", 6)]}}
    gaap["InterestIncomeExpenseNet"] = {"units": {"USD": [row(45, "2025-04-01", "2025-06-30", "2025-08-01", 6)]}}
    report = build_company_research("BANK", "1", data, date(2025, 8, 2), "quarterly")
    assert report["period_end"] == date(2025, 6, 30)
    assert metrics(report)["revenue"]["label"] == "Net revenue"
    assert metrics(report)["net_interest_income"]["value"] == 45
    assert "current_ratio" not in metrics(report)


def test_newer_income_without_matching_revenue_prevents_stale_report():
    data = payload()
    data["facts"]["us-gaap"]["NetIncomeLoss"] = {"units": {"USD": [row(8, "2025-04-01", "2025-06-30", "2025-08-01", 6)]}}
    report = build_company_research("TEST", "1", data, date(2025, 8, 2), "quarterly")
    assert report["status"] == "unavailable"


def test_current_history_excludes_future_annual_filing():
    report = build_company_research("TEST", "1", payload(), date(2025, 2, 19), "quarterly")
    assert report["history"] == []
    report = build_company_research("TEST", "1", payload(), date(2025, 2, 20), "annual")
    assert report["history"][0]["revenue"] == 460


async def test_endpoint_accepts_period_and_rejects_unknown_period(client):
    with patch("app.routes.research.get_company_facts", new_callable=AsyncMock, return_value=("1", payload())):
        response = await client.get("/api/research/companies/TEST?period=ttm&as_of=2025-05-01")
        assert response.status_code == 200
        assert response.json()["period"] == "ttm"
        assert metrics(response.json())["revenue"]["value"] == 500
        response = await client.get("/api/research/companies/TEST?period=monthly")
        assert response.status_code == 422


def annual_only():
    return {"entityName": "Test", "facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        row(460, "2024-01-01", "2024-12-31", "2025-02-20", 4, "10-K"),
    ]}}}}}


async def test_first_report_can_fall_back_to_a_verified_annual_filing(client):
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", annual_only()))) as fetch:
        response = await client.get("/api/research/companies/TEST?period=ttm&fallback=annual")
        fetch.assert_awaited_once_with("TEST")
    assert response.status_code == 200
    report = response.json()
    assert (report["period"], report["status"]) == ("annual", "available")
    assert report["period_end"] == "2024-12-31"
    assert metrics(report)["revenue"]["value"] == report["history"][0]["revenue"] == 460
    assert report["source_url"] == report["history"][0]["source"]["url"]


async def test_no_fallback_for_explicit_or_dated_periods(client):
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=("1", annual_only()))):
        for query, period in [
            ("period=ttm", "ttm"),
            ("period=ttm&fallback=annual&as_of=2025-05-01", "ttm"),
            ("period=quarterly&fallback=annual", "quarterly"),
        ]:
            report = (await client.get("/api/research/companies/TEST?" + query)).json()
            assert (report["period"], report["status"]) == (period, "unavailable")


async def test_fallback_preserves_available_ttm_unsupported_and_unverifiable_reports(client):
    stale = annual_only()
    stale["facts"]["us-gaap"]["NetIncomeLoss"] = {"units": {"USD": [
        row(50, "2025-01-01", "2025-12-31", "2026-02-20", 5, "10-K"),
    ]}}
    for company, status in [(("1", payload()), "available"), (None, "unsupported"), (("1", stale), "unavailable")]:
        with patch("app.routes.research.get_company_facts", AsyncMock(return_value=company)):
            report = (await client.get("/api/research/companies/TEST?period=ttm&fallback=annual")).json()
            assert (report["period"], report["status"]) == ("ttm", status)
