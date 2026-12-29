"""Yahoo Finance listing suggestions shared by portfolio and Research."""

import asyncio
import re

import httpx

from app.services.reasoning.simple_cache import TTLCache

_cache = TTLCache(ttl_seconds=300, max_items=256)
_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}", re.ASCII | re.IGNORECASE)


class ListingSearchUnavailable(RuntimeError):
    """The provider could not confirm whether any listings match."""


def _text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


async def search_listings(query: str) -> list[dict[str, str]]:
    term = _text(query)
    if not term or len(term) > 100:
        return []
    key = term.casefold()
    cached = _cache.get(key)
    if cached is not None:
        return [row.copy() for row in cached]

    try:
        async with asyncio.timeout(2.5), httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(
                "https://query2.finance.yahoo.com/v1/finance/search",
                params={"q": term, "quotesCount": 10, "newsCount": 0, "enableFuzzyQuery": "false"},
                headers={"User-Agent": "Mozilla/5.0"},
            )
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, TimeoutError, ValueError):
        raise ListingSearchUnavailable("Listing search unavailable") from None
    if not isinstance(data, dict) or not isinstance(data.get("quotes"), list):
        raise ListingSearchUnavailable("Invalid listing response")

    listings = {}
    for item in data["quotes"]:
        if not isinstance(item, dict) or item.get("quoteType") not in ("EQUITY", "ETF"):
            continue
        symbol = _text(item.get("symbol"))
        if not _SYMBOL.fullmatch(symbol):
            continue
        ticker = symbol.upper()
        if ticker not in listings:
            listings[ticker] = {
                "ticker": ticker,
                "name": _text(item.get("longname")) or _text(item.get("shortname")) or ticker,
                "exchange": _text(item.get("exchange")),
            }
            if len(listings) == 8:
                break
    rows = list(listings.values())
    _cache.set(key, rows)
    return [row.copy() for row in rows]
