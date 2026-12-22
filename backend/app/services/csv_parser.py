"""Parse CSV portfolio exports into holdings data.

Supports:
- Trading 212 transaction history export
- Generic CSV with columns: ticker, name, quantity, average_cost_basis
"""

import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import datetime

from app.services.quote_units import major_units, normalize_currency


@dataclass
class ParsedHolding:
    ticker: str
    name: str
    quantity: float
    average_cost_basis: float
    currency: str | None
    isin: str | None = None
    average_cost_gbp: float | None = None


@dataclass
class ParseDiagnostics:
    """Why rows were dropped, so the caller can give a specific error instead of
    a blanket 'No holdings found'."""
    rows_seen: int = 0
    skipped_bad_numbers: int = 0
    skipped_missing_fields: int = 0
    skipped_zero_qty: int = 0


def _listing(ticker: str, unit: str, isin: str) -> tuple[str | None, str | None]:
    currency = normalize_currency(unit)
    if unit and not currency:
        raise ValueError(f"Check the price currency for {ticker}.")
    isin = isin.upper()
    if isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        raise ValueError(f"Check the ISIN for {ticker}.")
    return currency, isin or None


def _gbp_buy_total(row: dict, ticker: str) -> float | None:
    """Both generations of the Trading 212 export can provide actual GBP spend."""
    amount = row.get("Total (GBP)")
    if (row.get("Currency (Total)") or "").strip().upper() == "GBP":
        amount = row.get("Total")
    if not amount or not amount.strip():
        return None
    try:
        total = float(amount)
    except ValueError as exc:
        raise ValueError(f"Check the GBP total for {ticker}.") from exc
    if not math.isfinite(total) or total < 0:
        raise ValueError(f"Check the GBP total for {ticker}.")
    return total


def parse_trading212_csv(content: str, diag: ParseDiagnostics | None = None) -> list[ParsedHolding]:
    """Parse Trading 212 transaction history CSV.

    Trading 212 exports transactions (buys/sells), not current holdings.
    Replay in time order. A sale changes the share count, not the average
    cost of the shares that remain. A subsequent buy only weights open shares.

    Expected columns: Action, Time, ISIN, Ticker, Name, No. of shares,
    Price / share, Currency (Price / share), ...
    """
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    fields = reader.fieldnames or []

    # Detect Trading 212 format by checking for characteristic columns
    t212_markers = {"Ticker", "No. of shares", "Price / share", "Action"}
    if not t212_markers.issubset(set(fields)):
        raise ValueError(
            f"Not a Trading 212 CSV. Expected columns: {t212_markers}. "
            f"Got: {fields}"
        )

    trades = []
    time_formats = set()
    for row in reader:
        if diag is not None:
            diag.rows_seen += 1
        action = (row.get("Action") or "").strip().lower()
        trade = re.match(r"(?:market|limit|stop|stop limit) (buy|sell)\b", action)
        if not trade:
            continue
        timestamp = (row.get("Time") or "").strip()
        try:
            when = datetime.fromisoformat(timestamp) if timestamp else datetime.min
        except ValueError as exc:
            raise ValueError(f"Check the transaction time on row {reader.line_num}.") from exc
        time_formats.add((bool(timestamp), when.tzinfo is not None))
        if len(time_formats) > 1:
            raise ValueError("Use consistent transaction times and time zones in the Trading 212 export.")
        trades.append((when, trade.group(1), row))

    # Stable sort also preserves file order for equal or absent timestamps.
    positions: dict[str, ParsedHolding] = {}
    for _, side, row in sorted(trades, key=lambda trade: trade[0]):
        ticker = (row.get("Ticker") or "").strip().upper()
        if not ticker:
            raise ValueError("A Trading 212 trade is missing its ticker.")
        try:
            shares = float(row.get("No. of shares") or "")
            price = float(row.get("Price / share") or "")
        except ValueError as exc:
            raise ValueError(f"Check the quantity and price for {ticker}.") from exc
        if not math.isfinite(shares) or not math.isfinite(price) or shares <= 0 or price < 0:
            raise ValueError(f"Check the quantity and price for {ticker}.")

        unit = (row.get("Currency (Price / share)") or "").strip()
        currency, isin = _listing(ticker, unit, (row.get("ISIN") or "").strip())
        price = major_units(price, unit)
        name = (row.get("Name") or "").strip() or ticker
        pos = positions.setdefault(ticker, ParsedHolding(ticker, name, 0, 0, currency, isin))
        if (pos.isin and isin and pos.isin != isin) or pos.currency != currency:
            raise ValueError(f"Multiple listings or currencies found for {ticker}. Check the CSV before importing.")
        pos.isin = isin or pos.isin
        if side == "buy":
            # Never mix partial GBP totals with native prices or sale proceeds.
            spent = _gbp_buy_total(row, ticker)
            prior = pos.average_cost_gbp if pos.quantity else 0
            pos.average_cost_gbp = (
                (prior * pos.quantity + spent) / (pos.quantity + shares)
                if prior is not None and spent is not None else None
            )
            cost = pos.quantity * pos.average_cost_basis + shares * price
            pos.quantity += shares
            pos.average_cost_basis = cost / pos.quantity
        else:
            pos.quantity = round(pos.quantity - shares, 8)
            if pos.quantity < 0:
                raise ValueError(f"More {ticker} shares sold than bought. Upload the full transaction history.")
            if not pos.quantity:
                pos.average_cost_basis = 0
                pos.average_cost_gbp = None

    for pos in positions.values():
        pos.quantity = round(pos.quantity, 8)
        pos.average_cost_basis = round(pos.average_cost_basis, 4)
        if pos.average_cost_gbp is not None:
            pos.average_cost_gbp = round(pos.average_cost_gbp, 4)
    return [pos for pos in positions.values() if pos.quantity > 0]


def parse_generic_csv(content: str, diag: ParseDiagnostics | None = None) -> list[ParsedHolding]:
    """Parse a simple CSV with columns: ticker, name, quantity, average_cost_basis.

    Also accepts: symbol (as ticker alias), qty/shares (as quantity alias),
    avg_cost/cost_basis (as average_cost_basis alias).
    """
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))

    # Map common column name aliases
    def find_col(row: dict, candidates: list[str]) -> str:
        for c in candidates:
            for key in row:
                if key and key.strip().lower() == c:
                    return (row[key] or "").strip()
        return ""

    holdings = []
    for row in reader:
        if diag is not None:
            diag.rows_seen += 1
        ticker = find_col(row, ["ticker", "symbol", "code"])
        name = find_col(row, ["name", "company", "company_name", "security"])
        qty_str = find_col(row, ["quantity", "qty", "shares", "no. of shares", "units"])
        cost_str = find_col(row, ["average_cost_basis", "avg_cost", "cost_basis", "avg_price",
                                   "price / share", "price", "cost"])
        unit = find_col(row, ["currency", "ccy"])

        if not ticker or not qty_str:
            if diag is not None:
                diag.skipped_missing_fields += 1
            continue

        try:
            quantity = float(qty_str)
            avg_cost = float(cost_str) if cost_str else 0.0
            if not math.isfinite(quantity) or not math.isfinite(avg_cost) or avg_cost < 0:
                raise ValueError
        except ValueError:
            if diag is not None:
                diag.skipped_bad_numbers += 1
            continue

        if quantity <= 0:
            if diag is not None:
                diag.skipped_zero_qty += 1
            continue

        currency, isin = _listing(ticker, unit, find_col(row, ["isin"]))
        holdings.append(ParsedHolding(
            ticker=ticker.upper(),
            name=name or ticker.upper(),
            quantity=round(quantity, 8),
            average_cost_basis=round(major_units(avg_cost, unit), 4),
            currency=currency,
            isin=isin,
        ))

    return holdings


def parse_csv_detailed(content: str) -> tuple[list[ParsedHolding], ParseDiagnostics]:
    """Auto-detect CSV format and parse, returning skip diagnostics alongside the
    holdings so callers can explain *why* a file yielded nothing."""
    diag = ParseDiagnostics()
    # Peek at headers to detect format
    first_line = content.split("\n")[0] if content else ""

    if "No. of shares" in first_line and "Action" in first_line:
        return parse_trading212_csv(content, diag), diag

    return parse_generic_csv(content, diag), diag


def parse_csv(content: str) -> list[ParsedHolding]:
    """Auto-detect CSV format and parse. Backward-compatible wrapper."""
    holdings, _ = parse_csv_detailed(content)
    return holdings
