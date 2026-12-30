"""Single source of truth for valuing a holding in the account currency (GBP).

Before this module, value/FX/P&L were recomputed in six places with subtly
different rules — two of them (monitoring_run, portfolio_sync) skipped the FX
conversion entirely and wrote a foreign-currency number into a GBP field. For a
product whose whole job is to show truthful numbers, that is the most dangerous
class of bug. Every place that sets a holding's value or computes P&L now goes
through here.

Conventions (must hold everywhere):
- holding.current_price  -> latest price per share in the instrument's NATIVE
  currency (informational).
- holding.current_value  -> market value in the ACCOUNT currency (GBP).
- holding.average_cost_basis -> per-share cost in the ACCOUNT currency (GBP).
- holding.currency -> the instrument's native currency (ISO 4217).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from app.services.display_currency import ACCOUNT_CURRENCY, get_fx_rate
from app.services.market_data import CompanyData, detect_native_currency, fetch_live_quote
from app.services.quote_units import major_units, normalize_currency
from app.services.trading212 import canonical_ticker


class ValuationUnavailable(ValueError):
    """An import cannot safely write both the position and its GBP cost."""


def needs_price_baseline(ticker: str, currency: str | None, verified: bool | None) -> bool:
    return not verified and normalize_currency(currency) == "GBP" and canonical_ticker(ticker).endswith(".L")


def previous_market_price(holding) -> float | None:
    """Wait for one normalized price before comparing legacy London quotes."""
    if holding.current_price is None:
        return None
    if needs_price_baseline(holding.ticker, holding.currency, holding.price_unit_verified):
        return None
    return float(holding.current_price)


def data_for_holding(company: CompanyData, holding) -> CompanyData:
    """Ignore a conflicting quote without changing shared company data or news."""
    currency = getattr(company, "currency", None)
    if currency and holding.currency and normalize_currency(currency) != normalize_currency(holding.currency):
        return replace(company, current_price=None)
    return company


async def account_fx_rate(native_currency: str | None, ticker: str | None) -> tuple[float | None, str | None]:
    ccy = normalize_currency(native_currency) if native_currency else detect_native_currency(ticker or "")
    if not ccy:
        return None, None
    return await get_fx_rate(ccy, ACCOUNT_CURRENCY), ccy


async def to_account_value(
    quantity,
    native_price,
    *,
    native_currency: str | None = None,
    ticker: str | None = None,
) -> float | None:
    """Market value of `quantity` shares priced at `native_price`, in GBP."""
    if native_price is None or quantity is None:
        return None
    fx, _ = await account_fx_rate(native_currency, ticker)
    if fx is None:
        return None
    return round(float(quantity) * major_units(float(native_price), native_currency) * fx, 2)


async def apply_market_price(
    holding,
    *,
    native_price,
    native_currency: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Set current_price (native) + current_value (GBP) + currency on a holding
    from a freshly fetched native price. Keep the last good snapshot on failure."""
    if native_price is None:
        return False
    if native_currency and holding.currency and normalize_currency(holding.currency) != normalize_currency(native_currency):
        return False
    fx, ccy = await account_fx_rate(native_currency or holding.currency, holding.ticker)
    if fx is None:
        return False
    price = major_units(float(native_price), native_currency or holding.currency)
    holding.current_price = price
    holding.price_unit_verified = True
    holding.current_value = round(float(holding.quantity) * price * fx, 2)
    holding.currency = ccy
    holding.last_updated_at = now or datetime.now(timezone.utc)
    return True


async def refresh_holding_price(holding, *, now: datetime | None = None) -> bool:
    """Fetch the latest market price and revalue the holding. The canonical way
    to bring a single holding's price up to date."""
    quote = await fetch_live_quote(holding.ticker)
    if quote is None:
        return False
    return await apply_market_price(holding, native_price=quote.price, native_currency=quote.currency, now=now)


def copy_valuation(target, source) -> None:
    """Publish a complete staged valuation, without changing a saved position's identity."""
    for field in ("quantity", "average_cost_native", "average_cost_basis", "currency",
                  "current_price", "price_unit_verified", "current_value", "last_updated_at"):
        setattr(target, field, getattr(source, field))


async def apply_broker_position(
    holding,
    *,
    quantity,
    native_price,
    native_avg_cost,
    native_currency: str | None = None,
    wallet_currency: str | None = None,
    wallet_cost: float | None = None,
    wallet_value: float | None = None,
    average_cost_gbp: float | None = None,
    now: datetime | None = None,
) -> None:
    """Set all valuation fields from a broker position whose price and average
    cost are quoted in the instrument's native currency. Converts both the cost
    basis and the market value into GBP so they're consistent with the rest of
    the system (the bug portfolio_sync used to have)."""
    ccy = normalize_currency(native_currency) if native_currency else detect_native_currency(holding.ticker)
    if not ccy:
        raise ValuationUnavailable(f"Could not verify the trading currency for {holding.ticker}. Check the listing or provide its currency.")
    avg = major_units(float(native_avg_cost), native_currency)
    price = major_units(float(native_price), native_currency) if native_price is not None else None
    # A broker's total cost includes the actual FX paid at acquisition. Never
    # replace that with today's exchange rate when wallet amounts are available.
    if wallet_currency and wallet_cost is not None and wallet_value is not None:
        fx, _ = await account_fx_rate(wallet_currency, None)
        if fx is None:
            raise ValuationUnavailable(f"Could not convert {wallet_currency} to GBP. Try again shortly.")
        cost = major_units(wallet_cost, wallet_currency) * fx / float(quantity)
        value = major_units(wallet_value, wallet_currency) * fx
    elif average_cost_gbp is not None and price is None:
        # Transaction exports can have a GBP purchase total but no live quote.
        cost, value = average_cost_gbp, None
    else:
        fx = await get_fx_rate(ccy, ACCOUNT_CURRENCY)
        if fx is None:
            raise ValuationUnavailable(f"Could not convert {ccy} to GBP. Try again shortly.")
        cost = average_cost_gbp if average_cost_gbp is not None else avg * fx
        value = float(quantity) * price * fx if price is not None else None
    holding.quantity = quantity
    holding.average_cost_native = round(avg, 4)
    holding.average_cost_basis = round(cost, 4)
    holding.currency = ccy
    holding.current_price = price
    holding.price_unit_verified = price is not None
    holding.current_value = round(value, 2) if value is not None else None
    holding.last_updated_at = now or datetime.now(timezone.utc)


def compute_pnl(value_gbp, quantity, average_cost_basis_gbp) -> tuple[float | None, float | None]:
    """Unrealised P&L and P&L% in the account currency. cost = quantity * cost
    basis (both already GBP). Returns (None, None) when value or cost is unusable
    — callers must render "unavailable", never a misleading 0 / -100%."""
    if value_gbp is None or quantity is None or average_cost_basis_gbp is None:
        return None, None
    cost = float(quantity) * float(average_cost_basis_gbp)
    if cost <= 0:
        return None, None
    pnl = float(value_gbp) - cost
    return round(pnl, 2), round(pnl / cost * 100, 2)
