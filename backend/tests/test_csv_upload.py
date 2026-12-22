from unittest.mock import AsyncMock, patch

import pytest

from app.services.csv_parser import parse_csv, parse_csv_detailed, parse_trading212_csv, parse_generic_csv


@pytest.fixture(autouse=True)
def _stub_price_fetch():
    """The upload endpoint now revalues each imported holding via a live price
    fetch (yfinance) and resolves the native currency from the provider (USD for
    AAPL → FX conversion of the cost basis). Stub both so these tests don't hit
    the network and imported figures stay in the account currency as written."""

    async def fake_enrich(ticker, *, name, sector=None, geography=None, currency=None):
        return name, sector, geography, currency or "GBP"

    with (
        patch("app.routes.portfolio.refresh_holding_price", new_callable=AsyncMock, return_value=False),
        patch("app.routes.portfolio._enrich_holding_metadata", side_effect=fake_enrich),
    ):
        yield


def test_parse_generic_csv():
    csv_content = """ticker,name,quantity,average_cost_basis
AAPL,Apple Inc,10,150.50
TSLA,Tesla Inc,5,220.00
MSFT,Microsoft Corp,20,310.25"""

    holdings = parse_generic_csv(csv_content)
    assert len(holdings) == 3
    assert holdings[0].ticker == "AAPL"
    assert holdings[0].name == "Apple Inc"
    assert holdings[0].quantity == 10
    assert holdings[0].average_cost_basis == 150.50
    assert holdings[1].ticker == "TSLA"
    assert holdings[2].ticker == "MSFT"


def test_parse_generic_csv_with_aliases():
    csv_content = """symbol,company,shares,avg_cost,ccy
aapl,Apple Inc,10,150.50,USD
tsla,Tesla Inc,5,220.00,USD"""

    holdings = parse_generic_csv(csv_content)
    assert len(holdings) == 2
    assert holdings[0].ticker == "AAPL"
    assert holdings[0].currency == "USD"


def test_parse_trading212_csv():
    csv_content = """Action,Time,ISIN,Ticker,Name,No. of shares,Price / share,Currency (Price / share),Exchange rate,Total (GBP)
Market buy,2024-01-15 10:00,US0378331005,AAPL_US_EQ,Apple Inc,10,150.50,USD,0.79,1189.00
Market buy,2024-02-10 14:00,US0378331005,AAPL_US_EQ,Apple Inc,5,160.00,USD,0.79,632.00
Market sell,2024-03-01 09:00,US0378331005,AAPL_US_EQ,Apple Inc,3,170.00,USD,0.80,408.00
Market buy,2024-01-20 11:00,US88160R1014,TSLA_US_EQ,Tesla Inc,8,220.00,USD,0.79,1390.40"""

    holdings = parse_trading212_csv(csv_content)
    assert len(holdings) == 2

    aapl = next(h for h in holdings if h.ticker == "AAPL_US_EQ")
    assert aapl.quantity == 12  # 10 + 5 - 3
    assert aapl.name == "Apple Inc"
    # Selling 3 of 15 shares reduces the cost and quantity in the same proportion.
    assert aapl.average_cost_basis == round((10 * 150.50 + 5 * 160.00) / 15, 4)
    assert aapl.average_cost_gbp == round((1189.00 + 632.00) / 15, 4)

    tsla = next(h for h in holdings if h.ticker == "TSLA_US_EQ")
    assert tsla.quantity == 8


def test_parse_trading212_fully_sold():
    csv_content = """Action,Time,ISIN,Ticker,Name,No. of shares,Price / share,Currency (Price / share),Exchange rate,Total (GBP)
Market buy,2024-01-15 10:00,US0378331005,AAPL_US_EQ,Apple Inc,10,150.50,USD,0.79,1189.00
Market sell,2024-03-01 09:00,US0378331005,AAPL_US_EQ,Apple Inc,10,170.00,USD,0.80,1360.00"""

    holdings = parse_trading212_csv(csv_content)
    assert len(holdings) == 0  # fully sold, excluded


TRADES = "Action,Time,ISIN,Ticker,No. of shares,Price / share,Currency (Price / share)\n"


@pytest.mark.parametrize("reverse", [True, False])
def test_trading212_weights_remaining_shares_in_time_order(reverse):
    rows = [
        "Market buy,2025-01-01 10:00,GB00BH4HKS39,VODL_EQ,10,250,GBp",
        "Limit sell,2025-01-02 10:00,GB00BH4HKS39,VODL_EQ,5,300,GBX",
        "Limit buy,2025-01-02 11:30,GB00BH4HKS39,VODL_EQ,5,1.5,GBP",
    ]
    if reverse:
        rows.reverse()
    holding, = parse_csv(TRADES + "\n".join(rows))
    assert (holding.quantity, holding.average_cost_basis, holding.currency) == (10, 2, "GBP")
    assert holding.isin == "GB00BH4HKS39"


def test_trading212_full_exit_discards_the_old_cost_on_reentry():
    holding, = parse_csv(TRADES + """Market buy,2025-01-01,,VODL_EQ,10,250,GBp
Market sell,2025-01-02,,VODL_EQ,10,210,GBp
Market buy,2025-01-03,,VODL_EQ,1,120,GBp""")
    assert (holding.quantity, holding.average_cost_basis) == (1, 1.2)


def test_trading212_keeps_tiny_open_positions_and_ignores_non_trade_rows():
    holding, = parse_csv("""Action,Ticker,No. of shares,Price / share
Deposit,,,
Market buy,AAPL,0.0003,150
Market sell,AAPL,0.0001,180""")
    assert (holding.quantity, holding.average_cost_basis, holding.currency) == (0.0002, 150, None)


def test_trading212_missing_times_preserve_file_order_and_stop_sales():
    holding, = parse_csv(TRADES + """Market buy,,,VODL_EQ,10,250,GBp
Stop sell,,,VODL_EQ,4,190,GBp""")
    assert (holding.quantity, holding.average_cost_basis) == (6, 2.5)


@pytest.mark.parametrize("second_trade", [
    "Market sell,2025-01-02,US0378331005,AAPL,2,170,USD",
    "Market buy,2025-01-02,US0378331005,AAPL,1,NaN,USD",
    "Market buy,2025-01-02,US0378331005,AAPL,-1,175,USD",
    "Market buy,2025-01-02,US0378331005,AAPL,1,175,EUR",
    "Market buy,2025-01-02,US88160R1014,AAPL,1,175,USD",
    "Market buy,2025-01-02,US0378331005,AAPL,1,bad,USD",
    "Market buy,2025-01-02,US0378331005,AAPL,1,175,",
    "Market buy,,US0378331005,AAPL,1,175,USD",
    "Market sell,2025-01-02T12:00:00+01:00,US0378331005,AAPL,1,175,USD",
])
def test_trading212_rejects_inconsistent_or_incomplete_history(second_trade):
    with pytest.raises(ValueError):
        parse_csv(TRADES + "Market buy,2025-01-01,US0378331005,AAPL,1,150,USD\n" + second_trade)


def test_generic_csv_normalizes_quote_units_and_preserves_optional_isin():
    rows, diag = parse_csv_detailed("""ticker,quantity,avg_cost,currency,ISIN
VOD.L,2,250,GBp,gb00bh4hks39
MSFT,NaN,120,USD,
AAPL,1,inf,USD,""")
    assert len(rows) == 1 and diag.skipped_bad_numbers == 2
    assert (rows[0].currency, rows[0].average_cost_basis, rows[0].isin) == ("GBP", 2.5, "GB00BH4HKS39")


@pytest.mark.parametrize("row", ["AAPL,1,100,U$D,", "AAPL,1,100,USD,not-an-isin"])
def test_generic_csv_rejects_invalid_listing_metadata(row):
    with pytest.raises(ValueError):
        parse_csv("ticker,quantity,avg_cost,currency,ISIN\n" + row)


def test_auto_detect_trading212():
    csv_content = """Action,Time,ISIN,Ticker,Name,No. of shares,Price / share,Currency (Price / share)
Market buy,2024-01-15,US0378331005,AAPL,Apple,10,150.50,USD"""

    holdings = parse_csv(csv_content)
    assert len(holdings) == 1
    assert holdings[0].ticker == "AAPL"


def test_auto_detect_generic():
    csv_content = """ticker,name,quantity,average_cost_basis
AAPL,Apple Inc,10,150.50"""

    holdings = parse_csv(csv_content)
    assert len(holdings) == 1
    assert holdings[0].ticker == "AAPL"


async def test_csv_uses_actual_gbp_spend_instead_of_todays_fx(client, auth_headers):
    trades = TRADES.rstrip() + """,Total,Currency (Total)
Market buy,2025-01-01,US0378331005,AAPL,10,150,USD,1200,GBP
Market sell,2025-01-02,US0378331005,AAPL,5,180,USD,700,GBP
Market buy,2025-01-03,US0378331005,AAPL,5,160,USD,650,GBP"""
    with patch("app.services.valuation.get_fx_rate", AsyncMock(return_value=None)):
        response = await client.post("/api/portfolio/upload-csv", headers=auth_headers,
                                     files={"file": ("trades.csv", trades, "text/csv")})
    assert response.status_code == 201
    holding, = response.json()
    assert holding["average_cost_native"] == 155
    assert holding["average_cost_basis"] == 125
    assert holding["currency"] == "USD"


async def test_upload_csv_endpoint(client, auth_headers):
    csv_content = b"ticker,name,quantity,average_cost_basis\nAAPL,Apple Inc,10,150.50\nTSLA,Tesla Inc,5,220.00"

    response = await client.post(
        "/api/portfolio/upload-csv",
        files={"file": ("portfolio.csv", csv_content, "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert len(data) == 2
    assert data[0]["ticker"] == "AAPL"
    assert data[0]["quantity"] == 10
    assert data[1]["ticker"] == "TSLA"


async def test_upload_csv_upserts_existing(client, auth_headers):
    # First upload
    csv1 = b"ticker,name,quantity,average_cost_basis\nAAPL,Apple Inc,10,150.50"
    await client.post(
        "/api/portfolio/upload-csv",
        files={"file": ("portfolio.csv", csv1, "text/csv")},
        headers=auth_headers,
    )

    # Second upload with updated quantity
    csv2 = b"ticker,name,quantity,average_cost_basis\nAAPL,Apple Inc,15,155.00"
    response = await client.post(
        "/api/portfolio/upload-csv",
        files={"file": ("portfolio.csv", csv2, "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()
    assert len(data) == 1
    assert data[0]["quantity"] == 15
    assert data[0]["average_cost_basis"] == 155.00

    # Verify only one holding exists
    holdings = await client.get("/api/portfolio/holdings", headers=auth_headers)
    assert len(holdings.json()) == 1


async def test_upload_csv_marks_portfolio_connected_for_onboarding(client, auth_headers):
    csv_content = b"ticker,name,quantity,average_cost_basis\nAAPL,Apple Inc,10,150.50"

    response = await client.post(
        "/api/portfolio/upload-csv",
        files={"file": ("portfolio.csv", csv_content, "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 201

    onboarding = await client.get("/api/onboarding/status", headers=auth_headers)
    assert onboarding.status_code == 200
    data = onboarding.json()
    assert data["steps"]["import_holdings"]["done"] is True
    assert data["steps"]["import_holdings"]["count"] == 1
    assert data["current_step"] == "write_first_thesis"


async def test_upload_csv_requires_auth(client):
    csv_content = b"ticker,name,quantity,average_cost_basis\nAAPL,Apple,10,150"
    response = await client.post(
        "/api/portfolio/upload-csv",
        files={"file": ("portfolio.csv", csv_content, "text/csv")},
    )
    assert response.status_code == 403
