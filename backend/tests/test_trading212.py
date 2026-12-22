from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services.trading212 import (
    Trading212Client,
    Trading212Position,
    build_auth_header,
    normalise_t212_ticker,
)


@pytest.mark.parametrize(("raw", "symbol"), [
    (" aapl_us_eq ", "AAPL"),
    ("BRK.B_US_EQ", "BRK.B"),
    ("BRK-B_US_EQ", "BRK-B"),
    ("ASMLa_EQ", "ASML.AS"),
    ("VUAGL_ETF", "VUAG.L"),
    ("SAPX_EQ", "SAP.DE"),
    ("AAPL_ZZ_EQ", "AAPL_ZZ_EQ"),
    ("FOOQ_EQ", "FOOQ_EQ"),
    ("GOOGL", "GOOGL"),
])
def test_ticker_preserves_listing_and_unknown_exchange(raw, symbol):
    assert normalise_t212_ticker(raw) == symbol


@pytest.mark.parametrize("currency", ["GBp", "GBX"])
async def test_positions_keep_quote_units_separate_from_wallet_totals(currency):
    payload = [{
        "instrument": {"ticker": "VODl_EQ", "name": "Vodafone", "isin": "GB00BH4HKS39", "currency": currency},
        "quantity": 10,
        "currentPrice": 250,
        "averagePricePaid": 210,
        "walletImpact": {
            "currency": "GBP", "currentValue": 25, "totalCost": 21,
            "unrealizedProfitLoss": 4, "fxImpact": None,
        },
    }]
    client = Trading212Client(auth_header="test-key")
    with patch.object(client, "_request", return_value=payload) as request:
        positions = await client.fetch_positions()
    request.assert_awaited_once_with("GET", "/equity/positions")
    assert positions == [Trading212Position(
        ticker="VODl_EQ", name="Vodafone", isin="GB00BH4HKS39", native_currency=currency,
        quantity=10, current_price=250, average_price=210, ppl=4, fx_ppl=0,
        wallet_currency="GBP", wallet_value=25, wallet_cost=21,
    )]


@pytest.mark.parametrize("payload", [
    {}, None, [None], [{"instrument": {}}],
    [{"ticker": "", "quantity": 1, "averagePrice": 1, "currentPrice": 1}],
    [{"ticker": "AAPL_US_EQ", "quantity": 1, "averagePrice": 1, "currentPrice": float("nan")}],
])
async def test_invalid_response_is_not_an_empty_portfolio(payload):
    client = Trading212Client(auth_header="test-key")
    with patch.object(client, "_request", return_value=payload):
        with pytest.raises(ValueError):
            await client.fetch_positions()


@pytest.mark.parametrize(("secret", "expected"), [(None, "key"), ("secret", "Basic a2V5OnNlY3JldA==")])
async def test_verify_account_sends_expected_authorization(secret, expected):
    client = Trading212Client(build_auth_header("key", secret), "https://demo.trading212.com/api/v0")
    response = httpx.Response(200, json={"currency": "GBP"}, request=httpx.Request("GET", "https://example.com"))
    with patch.object(httpx.AsyncClient, "request", return_value=response) as request:
        assert await client.verify_key()
    assert request.await_args.args == ("GET", "https://demo.trading212.com/api/v0/equity/account/summary")
    assert request.await_args.kwargs["headers"] == {"Authorization": expected}


@pytest.mark.parametrize("status", [401, 403, 429, 502])
async def test_only_unauthorized_means_credentials_rejected(status):
    client = Trading212Client("test-key")
    response = httpx.Response(status, request=httpx.Request("GET", "https://example.com"))
    with patch.object(httpx.AsyncClient, "request", return_value=response):
        if status == 401:
            assert not await client.verify_key()
        else:
            with pytest.raises(httpx.HTTPStatusError):
                await client.verify_key()


async def test_fetch_positions_success():
    mock_response_data = [
        {
            "ticker": "AAPL_US_EQ",
            "quantity": 10.0,
            "averagePrice": 150.50,
            "currentPrice": 175.25,
            "ppl": 247.50,
            "fxPpl": 200.0,
        },
        {
            "ticker": "TSLA_US_EQ",
            "quantity": 5.0,
            "averagePrice": 200.00,
            "currentPrice": 250.00,
            "ppl": 250.00,
            "fxPpl": 210.0,
        },
    ]

    client = Trading212Client(auth_header="test-key")
    with patch.object(client, "_request", new_callable=AsyncMock, return_value=mock_response_data):
        positions = await client.fetch_positions()

    assert len(positions) == 2
    assert positions[0].ticker == "AAPL_US_EQ"
    assert positions[0].quantity == 10.0
    assert positions[0].average_price == 150.50
    assert positions[0].current_price == 175.25


async def test_fetch_positions_unauthorized():
    client = Trading212Client(auth_header="bad-key")
    with patch.object(client, "_request", new_callable=AsyncMock, side_effect=PermissionError("401 Unauthorized")):
        with pytest.raises(PermissionError):
            await client.fetch_positions()
