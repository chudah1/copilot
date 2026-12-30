"""Exercise the real import routes and scheduler with local, synthetic provider responses."""
import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from app.jobs import portfolio_sync
from app.models.broker_connection import BrokerConnection
from app.models.holding import Holding
from app.services import broker_sync, display_currency, market_data, valuation
from app.services.encryption import decrypt, encrypt
from app.services.trading212 import Trading212Client

DEMO = "https://demo.trading212.com/api/v0"


def position(symbol="AAPL_US_EQ", currency="USD", price=150, cost=100, quantity=2):
    return {
        "instrument": {"ticker": symbol, "name": symbol, "currency": currency},
        "quantity": quantity, "currentPrice": price, "averagePricePaid": cost,
    }


@pytest.fixture
async def broker(db, test_user, job_session_factory, monkeypatch):
    connection = BrokerConnection(
        user_id=test_user.id, broker_type="trading212", status="active",
        encrypted_api_key=encrypt(f"{DEMO}\nBasic sample"),
    )
    db.add(connection)
    await db.commit()
    monkeypatch.setattr(portfolio_sync, "async_session", job_session_factory)
    monkeypatch.setattr(market_data, "_yfinance_info_sync", lambda ticker: {})
    monkeypatch.setattr(market_data, "_fetch_fx_rate_direct", AsyncMock(return_value=None))
    monkeypatch.setattr(market_data, "_cache", market_data._TTLCache())
    now = datetime.now(timezone.utc)
    rates = display_currency._ECBCache({"USD": 1, "GBP": 0.8, "EUR": 1}, now, now)
    monkeypatch.setattr(display_currency, "_get_ecb_rates", AsyncMock(return_value=rates))
    return connection


async def test_metadata_enrichment_cannot_reinterpret_a_broker_cost(broker, db, client, auth_headers):
    holding = Holding(
        user_id=broker.user_id, broker_connection_id=broker.id, ticker="VOD.L",
        name="VOD.L", quantity=2, currency="USD", current_price=5, current_value=8,
        average_cost_native=4, average_cost_basis=3,
    )
    db.add(holding)
    await db.commit()
    response = await client.post("/api/portfolio/holdings/enrich", headers=auth_headers)
    assert response.status_code == 200
    await db.refresh(holding)
    assert (holding.currency, holding.average_cost_basis, holding.current_value) == ("USD", 3, 8)


async def test_manual_and_scheduled_sync_share_credentials_identity_and_units(
    broker, db, client, auth_headers, monkeypatch,
):
    requests = []
    payload = [position(), position("VODl_EQ", "GBp", 250, 180)]

    async def request(self, method, path):
        requests.append((self.base_url, self.auth_header, method, path))
        return payload

    monkeypatch.setattr(Trading212Client, "_request", request)
    resp = await client.post(f"/api/portfolio/sync/{broker.id}", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    apple, vod = resp.json()
    assert (apple["ticker"], apple["currency"], apple["current_value"], apple["average_cost_basis"]) == (
        "AAPL", "USD", 240, 80,
    )
    assert (vod["ticker"], vod["currency"], vod["current_price"], vod["current_value"]) == (
        "VOD.L", "GBP", 2.5, 5,
    )
    assert vod["average_cost_native"] == 1.8
    payload[0]["currentPrice"] = 200
    payload[1]["currentPrice"] = 305
    await portfolio_sync.run_portfolio_sync()
    assert requests == [(DEMO, "Basic sample", "GET", "/equity/positions")] * 2
    holdings = {h.ticker: h for h in (await db.scalars(select(Holding))).all()}
    assert set(holdings) == {"AAPL", "VOD.L"}
    assert str(holdings["AAPL"].id) == apple["id"]
    assert float(holdings["AAPL"].current_value) == 320
    assert float(holdings["VOD.L"].current_value) == 6.1
    assert holdings["VOD.L"].broker_ticker == "VODl_EQ"


async def test_legacy_connection_and_raw_ticker_keep_id_and_use_broker_wallet(
    broker, db, monkeypatch,
):
    broker.encrypted_api_key = encrypt("legacy")
    broker.status = "error"
    holding = Holding(
        user_id=broker.user_id, broker_connection_id=broker.id, ticker="AAPL_US_EQ",
        name="Apple", quantity=1, average_cost_basis=100, currency="GBP",
    )
    db.add(holding)
    await db.commit()
    row = position()
    row["walletImpact"] = {"currency": "GBP", "totalCost": 145, "currentValue": 243}
    monkeypatch.setattr(Trading212Client, "verify_key", AsyncMock(side_effect=[False, True]))
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=[row]))
    monkeypatch.setattr(display_currency, "_get_ecb_rates", AsyncMock(return_value=None))
    await portfolio_sync.run_portfolio_sync()
    await db.refresh(broker)
    assert broker.status == "active"
    assert decrypt(broker.encrypted_api_key) == f"{DEMO}\nlegacy"
    await db.refresh(holding)
    assert (await db.scalars(select(Holding))).one() is holding
    assert holding.ticker == "AAPL_US_EQ"
    assert (holding.currency, holding.quantity, holding.current_value) == ("USD", 2, 243)
    assert holding.average_cost_basis == 72.5
    assert holding.average_cost_native == 100


async def test_failure_cannot_commit_half_a_sync_or_block_retry(broker, db, monkeypatch):
    rows = [position(), position("XYZ_ZZ_EQ", "GHS")]
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=rows))
    await portfolio_sync.run_portfolio_sync()
    assert not (await db.scalars(select(Holding))).all()
    await db.refresh(broker)
    assert broker.last_synced_at is None
    rows.pop()
    await portfolio_sync.run_portfolio_sync()
    assert (await db.scalars(select(Holding))).one().ticker == "AAPL"


async def test_broker_preparation_is_bounded_and_preserves_order_and_identity(broker, db, monkeypatch):
    saved = Holding(
        user_id=broker.user_id, ticker="AAPL_US_EQ", name="My Apple", quantity=1,
        average_cost_basis=60, currency="USD", sector="Saved", geography="US",
    )
    db.add(saved)
    await db.commit()
    symbols = ["AAPL", "MSFT", "META", "GOOG", "AMZN", "IBM", "NVDA"]
    rows = [position(f"{ticker}_US_EQ", price=100 + i) for i, ticker in enumerate(symbols)]
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=rows))
    active = peak = 0
    requested = []

    async def overview(ticker):
        nonlocal active, peak
        requested.append(ticker)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        if ticker == "IBM":
            raise RuntimeError("optional metadata unavailable")
        return {"sector": ticker, "country": "US"}

    monkeypatch.setattr(broker_sync, "fetch_company_overview", overview)
    synced = await broker_sync.sync_trading212(db, broker)
    assert 1 < peak <= 4
    assert sorted(requested) == sorted(symbols[1:])
    assert synced[0] is saved
    assert (saved.ticker, saved.name, saved.sector) == ("AAPL_US_EQ", "My Apple", "Saved")
    assert [h.broker_ticker for h in synced] == [row["instrument"]["ticker"] for row in rows]
    assert [h.sector for h in synced] == ["Saved", "MSFT", "META", "GOOG", "AMZN", None, "NVDA"]
    assert [float(h.current_value) for h in synced] == pytest.approx([(100 + i) * 1.6 for i in range(len(rows))])


async def test_failed_broker_preparation_leaves_saved_and_new_rows_unstaged(broker, db, monkeypatch):
    saved = Holding(
        user_id=broker.user_id, ticker="AAPL", name="Apple", quantity=1,
        average_cost_basis=60, currency="USD", sector="Saved", geography="US",
    )
    db.add(saved)
    await db.commit()
    rows = [position(), position("MSFT_US_EQ"), position("XYZ_ZZ_EQ", "GHS")]
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=rows))
    monkeypatch.setattr(broker_sync, "fetch_company_overview", AsyncMock(return_value=None))
    with pytest.raises(valuation.ValuationUnavailable):
        await broker_sync.sync_trading212(db, broker)
    assert saved.quantity == 1
    assert saved.broker_connection_id is None
    assert not db.new and not db.dirty
    assert broker.last_synced_at is None


async def test_conflicting_share_aliases_do_not_overwrite_a_holding(
    broker, db, client, auth_headers, monkeypatch,
):
    rows = [position("BRK.B_US_EQ"), position("BRK-B_US_EQ")]
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=rows))
    resp = await client.post(f"/api/portfolio/sync/{broker.id}", headers=auth_headers)
    assert resp.status_code == 409
    assert not (await db.scalars(select(Holding))).all()


async def test_transient_errors_retry_but_revoked_keys_do_not(broker, db, monkeypatch):
    call = AsyncMock(side_effect=[httpx.ReadTimeout("timeout"), PermissionError("401")])
    monkeypatch.setattr(Trading212Client, "_request", call)
    for _ in range(3):
        await portfolio_sync.run_portfolio_sync()
    assert call.await_count == 2
    await db.refresh(broker)
    assert broker.status == "disconnected"
    assert broker.last_synced_at is None


async def test_manual_sync_unavailable_fx_keeps_last_good_position(
    broker, db, client, auth_headers, monkeypatch,
):
    holding = Holding(
        user_id=broker.user_id, broker_connection_id=broker.id, ticker="AAPL",
        name="Apple", quantity=3, average_cost_basis=75, currency="USD", current_value=362,
    )
    db.add(holding)
    await db.commit()
    monkeypatch.setattr(display_currency, "_get_ecb_rates", AsyncMock(return_value=None))
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=[position()]))
    resp = await client.post(f"/api/portfolio/sync/{broker.id}", headers=auth_headers)
    assert resp.status_code == 503
    assert "USD" in resp.json()["detail"]
    await db.refresh(holding)
    assert (holding.quantity, holding.average_cost_basis, holding.current_value) == (3, 75, 362)


async def test_live_prices_do_not_mix_currencies_or_invent_parity(broker, db, client, auth_headers, monkeypatch):
    db.add(Holding(user_id=broker.user_id, ticker="AAPL", name="Apple", quantity=2,
                   average_cost_basis=80, currency="USD", current_value=200))
    await db.commit()
    quotes = AsyncMock(side_effect=[
        market_data.LiveQuote(150, "EUR"), market_data.LiveQuote(150, "USD"), market_data.LiveQuote(150, "USD"),
    ])
    monkeypatch.setattr(market_data, "_yfinance_fast_quote_sync", lambda ticker: None)
    monkeypatch.setattr("app.routes.portfolio.fetch_live_quote", quotes, raising=False)
    async def prices():
        return (await client.get("/api/portfolio/live-prices", headers=auth_headers)).json()
    assert await prices() == []
    assert (await prices())[0]["current_value"] == 240
    monkeypatch.setattr(display_currency, "_get_ecb_rates", AsyncMock(return_value=None))
    unavailable = (await prices())[0]
    assert unavailable["current_value"] is None and unavailable["fx_unavailable"]


async def test_import_handles_pence_and_existing_broker_alias(broker, client, auth_headers, monkeypatch):
    monkeypatch.setattr("app.routes.portfolio.refresh_holding_price", AsyncMock(return_value=False))
    monkeypatch.setattr("app.routes.portfolio.fetch_company_overview", AsyncMock(return_value={
        "name": "Vodafone", "currency": "GBP", "sector": "Telecom", "country": "UK",
    }))
    csv = b"ticker,quantity,avg_cost,currency\nVOD_UK_EQ,2,250,GBp"
    response = await client.post("/api/portfolio/upload-csv", headers=auth_headers,
                                 files={"file": ("holdings.csv", csv, "text/csv")})
    assert response.status_code == 201
    holding = response.json()[0]
    assert (holding["ticker"], holding["currency"], holding["average_cost_basis"]) == ("VOD.L", "GBP", 2.5)
    response = await client.post("/api/portfolio/holdings", headers=auth_headers, json={
        "ticker": "VODL_EQ", "name": "Vodafone", "quantity": 2, "average_cost_basis": 2.5,
    })
    assert response.status_code == 409


async def test_unverified_manual_holding_does_not_default_to_gbp(broker, client, auth_headers, monkeypatch):
    monkeypatch.setattr("app.routes.portfolio.fetch_company_overview", AsyncMock(return_value=None))
    monkeypatch.setattr("app.routes.portfolio.refresh_holding_price", AsyncMock(return_value=False))
    monkeypatch.setattr(market_data, "_yfinance_fast_quote_sync", lambda ticker: None)
    resp = await client.post("/api/portfolio/holdings", headers=auth_headers, json={
        "ticker": "TEST", "name": "Unknown", "quantity": 2, "average_cost_basis": 120,
    })
    assert resp.status_code == 503 and "currency" in resp.json()["detail"]
    assert (await client.get("/api/portfolio/holdings", headers=auth_headers)).json() == []


async def test_reconnecting_preserves_history_without_stealing_an_active_account(
    broker, db, client, auth_headers, monkeypatch,
):
    saved = Holding(user_id=broker.user_id, broker_connection_id=broker.id, ticker="AAPL",
                    name="Apple", quantity=1, average_cost_basis=90, currency="USD", isin="US0378331005")
    db.add(saved)
    await db.commit()
    monkeypatch.setattr("app.routes.portfolio.detect_trading212_base_url", AsyncMock(return_value=DEMO))
    payload = {"broker_type": "trading212", "api_key": "new"}
    url = "/api/portfolio/connect"
    current = (await client.post(url, headers=auth_headers, json=payload)).json()
    retry = (await client.post(url, headers=auth_headers, json=payload)).json()
    assert current["id"] == retry["id"]
    sync = f"/api/portfolio/sync/{current['id']}"
    row = position()
    row["instrument"]["isin"] = "US0378331005"
    monkeypatch.setattr(Trading212Client, "_request", AsyncMock(return_value=[row]))
    assert (await client.post(sync, headers=auth_headers)).status_code == 409
    broker.status = "disconnected"
    await db.commit()
    response = await client.post(sync, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()[0]["id"] == str(saved.id)
    await db.refresh(saved)
    assert str(saved.broker_connection_id) == current["id"]
    row["instrument"]["isin"] = "US02079K3059"
    assert (await client.post(sync, headers=auth_headers)).status_code == 409
    await db.refresh(saved)
    assert saved.isin == "US0378331005"
