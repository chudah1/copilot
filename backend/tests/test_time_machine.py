from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

from app.config import settings
from app.services import time_machine as tm
from app.services.research_valuation import replay_return
from tests.test_company_research import annual


def facts():
    rows = [annual(n * 1e6, year=year) for year, n in enumerate([100, 115, 125, 70, 80, 90], 2019)]
    rows[0].update(filed=rows[1]["filed"], accn=rows[1]["accn"])
    rows.append({**rows[1], "filed": rows[2]["filed"], "accn": rows[2]["accn"]})
    return {"entityName": "Example", "facts": {"us-gaap": {
        tag: {"units": {"USD": [r.copy() for r in rows]}}
        for tag in ["Revenues", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities"]
    }}}


def test_original_annual_facts_never_rewritten_by_amendment_or_comparative():
    data = facts()
    rows = data["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    rows.extend([annual(900e6, year=2020, form="10-K/A", filed="2021-03-01"),
                 annual(200e6, year=2020, filed=rows[2]["filed"], accession=rows[2]["accn"])])
    assert not tm.build_archive(data, date(2024, 2, 19))
    archive = tm.build_archive(data, date(2024, 2, 20))
    assert list(archive) == [date(2021, 2, 20)]
    replay = next(iter(archive.values()))
    assert replay.opening.figures() == [115, 115, 115]
    assert replay.prior.figures()[0] == 100
    assert replay.final.figures()[0] == 80


def test_missing_period_incompatible_definition_or_incomplete_filing_is_not_a_replay():
    for tag in ("Revenues", "NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities"):
        data = facts()
        gaap = data["facts"]["us-gaap"]
        removed = gaap[tag]["units"]["USD"].pop(3)
        if tag == "Revenues":
            gaap["SalesRevenueNet"] = {"units": {"USD": [removed]}}
        if tag == "NetIncomeLoss":
            gaap[tag]["units"]["USD"].append({**removed, "accn": "0000000001-20-123456"})
        assert not tm.build_archive(data, date(2026, 1, 1))


async def test_search_replay_is_cached_staged_and_pinned(client, monkeypatch):
    monkeypatch.setattr(tm, "_archive", tm.TTLCache(ttl_seconds=60))
    fetch = AsyncMock(return_value=("1", facts()))
    monkeypatch.setattr(tm, "get_company_facts", fetch)
    path = "/api/research/companies/exm/replay"
    with patch("app.routes.research.get_company_profile", AsyncMock()) as profile:
        opening = (await client.get(path)).json()
        assert opening["starts"] == ["2022-02-20", "2021-02-20"]
        assert opening["filed"] == opening["starts"][0]
        path += "?start=2021-02-20"
        for step, year in [("opening", 2021), ("next", 2022)]:
            result = (await client.get(path + "&step=" + step)).json()
            assert result["identity"]["ticker"] == "EXM"
            assert result["source"]["filed"] == f"{year}-02-20"
            assert "2024-02-20" not in str(result)
            assert "sources" not in result and "watch" not in result
        final = (await client.get(path + "&step=final")).json()
        assert [s["filed"] for s in final["sources"]] == ["2021-02-20", "2022-02-20", "2024-02-20"]
        assert final["watch"]["key"] == "revenue_growth"
        assert (await client.get(path.replace("2021", "2017"))).status_code == 404
        monkeypatch.setattr(settings, "research_quotes_enabled", False)
        assert (await client.get(path + "&step=return")).json() is None
        profile.assert_not_awaited()
        fetch.assert_awaited_once_with("EXM")


async def test_no_replay_for_bad_symbol_short_history_or_provider_failure(client, monkeypatch):
    monkeypatch.setattr(tm, "_archive", tm.TTLCache(ttl_seconds=60))
    fetch = AsyncMock(side_effect=[None, ("1", {}), TimeoutError()])
    monkeypatch.setattr(tm, "get_company_facts", fetch)
    path = "/api/research/companies/ABC/replay"
    assert (await client.get(path.replace("ABC", "!"))).status_code == 400
    assert (await client.get(path + "?step=next")).status_code == 400
    for ticker, code in [("ABC", 404), ("SHORT", 404), ("SHORT", 404), ("OFFLINE", 503)]:
        assert (await client.get(path.replace("ABC", ticker))).status_code == code
    assert fetch.await_count == 3


async def test_adjusted_returns_use_first_close_after_each_filing_and_reject_gaps(monkeypatch):
    monkeypatch.setattr(settings, "research_quotes_enabled", True)
    monkeypatch.setattr(settings, "alpha_vantage_api_key", "test")
    start, end = date(2021, 2, 19), date(2024, 2, 20)
    prices = {}
    for i in range((end - start).days + 2):
        day = start + timedelta(days=i)
        if day.weekday() < 5:
            prices[str(day)] = {"4. close": "200", "5. adjusted close": "50"}
    prices[str(start)]["5. adjusted close"] = "10"
    prices["2024-02-21"]["5. adjusted close"] = "75"
    payload = {"Meta Data": {"2. Symbol": "ABC"}, "Time Series (Daily)": prices}
    with patch("app.services.research_valuation._alpha_vantage_request", AsyncMock(return_value=payload)) as fetch, patch(
        "app.services.research_valuation._replay_prices", tm.TTLCache(ttl_seconds=60)
    ) as cache:
        assert await replay_return("ABC", start, end) == {
            "start": date(2021, 2, 22), "end": date(2024, 2, 21), "multiple": 1.5}
        assert fetch.call_args.kwargs["outputsize"] == "full"
        assert await replay_return("ABC", start, end)
        fetch.assert_awaited_once()
        assert await replay_return("OTHER", start, end) is None
        prices["2024-02-21"].pop("5. adjusted close")
        cache._store.clear()
        assert await replay_return("ABC", start, end) is None
        prices["2024-02-21"]["5. adjusted close"] = "75"
        cache._store.clear()
        for key in list(prices):
            if key.startswith("2023-01"):
                del prices[key]
        assert await replay_return("ABC", start, end) is None
