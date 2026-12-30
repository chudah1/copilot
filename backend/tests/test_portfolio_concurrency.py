import asyncio

import pytest

from app.routes import portfolio
from tests.benchmark import measure_request


async def test_csv_bounds_parallel_work_and_avoids_per_row_reads(client, auth_headers, db, monkeypatch):
    active = peak = 0
    lookups = []

    async def overview(ticker):
        nonlocal active, peak
        lookups.append(ticker)
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0)
        active -= 1
        return dict(currency="GBP", name=ticker, sector="Finance", country="UK")

    async def quiet(holding):
        return False

    monkeypatch.setattr(portfolio, "fetch_company_overview", overview)
    monkeypatch.setattr(portfolio, "refresh_holding_price", quiet)
    ticks = ["ABC" + chr(65+i) for i in range(20)]
    body = "ticker,name,quantity,average_cost_basis\n" + "".join(f"{t},{t},1,100\n" for t in ticks)
    response, reads, ms = await measure_request(
        db, client.post("/api/portfolio/upload-csv", headers=auth_headers,
                        files={"file": ("test.csv", body, "text/csv")})
    )
    print(f"csv rows={len(ticks)} lookups={len(lookups)} peak={peak} reads={reads} wall_ms={ms:.1f}")
    assert response.status_code == 201
    assert [row["ticker"] for row in response.json()] == ticks
    assert sorted(lookups) == sorted(ticks)
    assert 1 < peak <= 4
    assert 0 < reads <= 3


async def test_csv_conflict_rolls_back_every_row(client, auth_headers, monkeypatch):
    async def overview(ticker):
        return dict(currency="USD" if ticker == "FAIL" else "GBP", name=ticker, sector="Tech", country="UK")

    async def quiet(holding):
        return False

    monkeypatch.setattr(portfolio, "fetch_company_overview", overview)
    monkeypatch.setattr(portfolio, "refresh_holding_price", quiet)
    body = "ticker,name,quantity,average_cost_basis,currency\nGOOD,Good,1,10,GBP\nFAIL,Bad,1,10,GBP\n"
    response = await client.post("/api/portfolio/upload-csv", headers=auth_headers,
                                 files={"file": ("test.csv", body, "text/csv")})
    assert response.status_code == 422
    assert (await client.get("/api/portfolio/holdings", headers=auth_headers)).json() == []


async def test_failure_cancels_inflight_work_before_return():
    from app.services.bounded import bounded_map
    stopped = asyncio.Event()

    async def work(item):
        if item == 1:
            raise ValueError("invalid")
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    with pytest.raises(ValueError, match="invalid"):
        await bounded_map(work, range(5), limit=2)
    assert stopped.is_set()
