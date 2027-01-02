"""Currency identifiers shared by portfolio display and source-bound calculations."""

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

# A symbol does not prove an ISO code (e.g. ¥ can mean yen or yuan).
# Keep each source designator distinct. No conversion is implied.
CURRENCY_SYMBOLS = "$£€¥₹₩₺₦₱฿₪₵"
CURRENCIES = SUPPORTED_PORTFOLIO_CURRENCIES | frozenset(CURRENCY_SYMBOLS)
CURRENCY_CODES = "|".join(sorted(SUPPORTED_PORTFOLIO_CURRENCIES))
