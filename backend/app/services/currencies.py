"""Currency identifiers shared by portfolio display and source-bound calculations."""

import re

# The ECB covers most of these directly. The remaining currencies use the
# yfinance fallback selected for the product.
SUPPORTED_PORTFOLIO_CURRENCIES = frozenset(
    {
        "AED",
        "AUD",
        "BRL",
        "CAD",
        "CHF",
        "CNY",
        "CZK",
        "DKK",
        "EUR",
        "GBP",
        "GHS",
        "HKD",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "ISK",
        "JPY",
        "KES",
        "KRW",
        "MXN",
        "MYR",
        "NGN",
        "NOK",
        "NZD",
        "PHP",
        "PLN",
        "RON",
        "SAR",
        "SEK",
        "SGD",
        "THB",
        "TRY",
        "USD",
        "ZAR",
    }
)

# Source amounts can use currencies outside the portfolio's FX options.
_SOURCE_CODES = SUPPORTED_PORTFOLIO_CURRENCIES | {"TWD"}
# Bare $ and ¥ have no unique ISO equivalent. Do not infer an exchange rate.
CURRENCY_SYMBOLS = "$£€¥₹₩₺₦₱฿₪₵"
CURRENCIES = _SOURCE_CODES | frozenset(CURRENCY_SYMBOLS)
# An English verb is not a currency prefix. Only accept the colliding
# identifier in its ISO case in original source text.
_OTHER_CODES = "|".join(sorted(_SOURCE_CODES - {"TRY"}))
CURRENCY_CODES = rf"(?:TRY|(?i:{_OTHER_CODES}))"
_COMPOUND = {
    "R$": "BRL", "A$": "AUD", "AU$": "AUD", "C$": "CAD", "CA$": "CAD",
    "US$": "USD", "HK$": "HKD", "NZ$": "NZD", "S$": "SGD", "SG$": "SGD",
    "MX$": "MXN", "NT$": "TWD",
}
_PREFIXES = "|".join(map(re.escape, sorted(_COMPOUND, key=len, reverse=True)))
CURRENCY_PATTERN = rf"(?:{_PREFIXES}|[{CURRENCY_SYMBOLS}]|{CURRENCY_CODES}(?=\s))"
_UNITS = {**_COMPOUND, "EUR": "€", "GBP": "£"}


def currency_unit(token: str) -> str:
    """Canonical unit for a complete designator, without changing the source quote."""
    token = token.upper()
    return _UNITS.get(token, token)


def currency_prefix(unit: str) -> str:
    return f"{unit} " if unit in _SOURCE_CODES else unit
