"""Find listings without asking a model to guess the company or share class."""
import asyncio
import logging
import re
from collections.abc import Mapping

from app.schemas.research import CompanyMatch, CompanySearchResponse
from app.services.edgar import ListingDirectory, issuer_name_key, sec_listing_directory
from app.services.listing_search import ListingSearchUnavailable, search_listings

logger = logging.getLogger(__name__)
_LIMIT = 6
_directory: Mapping[str, str] | None = None
_index: list[tuple[str, str, str]] = []


def _search_index(names: Mapping[str, str]) -> list[tuple[str, str, str]]:
    """Normalize the ~10k names once per directory refresh, not once per keystroke."""
    global _directory, _index
    if names is not _directory:
        _index = [
            (symbol, issuer_name_key(name), " ".join(re.findall(r"\w+", name.casefold())).removeprefix("the "))
            for symbol, name in names.items()
            if name and re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol)
        ]
        _directory = names
    return _index


def _directory_matches(term: str, directory: ListingDirectory) -> tuple[CompanySearchResponse, bool]:
    symbol, names = directory.exact_symbol(term), directory.names
    ticker = term.upper()
    # Don't turn SHEL.L into "Shell" or ABC-P into a company called "ABCP".
    listing = re.fullmatch(r"[A-Z0-9]+(?:[.-][A-Z0-9]{1,2})+", ticker)
    key = "" if listing else issuer_name_key(term)
    words = " ".join(re.findall(r"\w+", term.casefold())).removeprefix("the ")
    ranked: list[tuple[int, str]] = []
    exact: list[str] = []
    for candidate, name, tokens in _search_index(names):
        if candidate == symbol:
            rank = 0
        elif key and key == name:
            rank = 1
        elif len(key) >= 4 and tokens.startswith(words + " "):
            rank = 2
        elif key and name.startswith(key):
            rank = 3
        elif candidate.startswith(ticker):
            rank = 4
        elif key and len(key) >= 3 and words and " " + words in tokens:
            rank = 5
        else:
            continue
        if rank <= 1:
            exact.append(candidate)
        ranked.append((rank, candidate))
    # A distinctive leading word can stand for a longer legal name, but
    # never auto-open an incomplete prefix or a word in the middle of a name.
    if len(ranked) == 1 and ranked[0][0] == 2:
        exact.append(ranked[0][1])
    ranked.sort(key=lambda row: row[0])
    result = CompanySearchResponse(
        matches=[CompanyMatch(ticker=s, name=names[s]) for _, s in ranked[:_LIMIT]],
        # Count before truncating: even two listings for one issuer require a choice.
        exact_ticker=exact[0] if len(exact) == 1 else None,
    )
    # Don't let similar symbols crowd out an exact listing outside EDGAR.
    needs_provider = not ranked or (ranked[0][0] >= 3 and len(term) >= 3)
    return result, needs_provider


async def search_companies(query: str, *, directory_only: bool = False) -> CompanySearchResponse:
    term = " ".join(query.split())
    if not term or not any(c.isalnum() for c in term) or "?" in term:
        return CompanySearchResponse(matches=[])
    try:
        async with asyncio.timeout(1.5):
            directory = await sec_listing_directory()
    except Exception as exc:
        logger.warning("Company directory unavailable (%s)", type(exc).__name__)
        directory = None
    result = CompanySearchResponse(matches=[])
    if directory:
        result, needs_provider = _directory_matches(term, directory)
        if directory_only or not needs_provider:
            return result
    elif directory_only:
        # The mixed input might still be a partially typed private question.
        raise ListingSearchUnavailable("Company directory unavailable")

    # Foreign listings, funds and brand names may only appear in provider search.
    # It can suggest a ticker, but cannot rename an issuer or verify an alias.
    try:
        listings = await search_listings(term)
    except ListingSearchUnavailable:
        if result.matches:
            return result
        raise
    if not listings and directory is None:
        raise ListingSearchUnavailable("Could not check either directory")
    names = directory.names if directory else {}
    matches = {row.ticker: row for row in result.matches}
    for row in listings:
        candidate = row["ticker"]
        matches[candidate] = CompanyMatch(
            ticker=candidate, name=names.get(candidate) or row["name"], exchange=row["exchange"],
        )
    ticker = term.upper()
    # Keep strong provider suggestions and leave space for local hits on
    # broad queries. A full page of prefixes must never hide an exact symbol.
    suggested = [row["ticker"] for row in listings]
    priority = [ticker] if ticker in suggested else suggested[:1]
    # A brand search may return one class only. Offer other listings of that
    # issuer using its SEC ID, never a similar spelling or ticker prefix.
    if directory and suggested and ticker not in suggested and (cik := directory.ciks.get(suggested[0])):
        for candidate, _, _ in _search_index(names):
            if directory.ciks[candidate] == cik and candidate != suggested[0]:
                if candidate not in matches:
                    matches[candidate] = CompanyMatch(ticker=candidate, name=names[candidate])
                priority.append(candidate)
                if len(priority) >= 4:
                    break
    ordered = list(dict.fromkeys([*priority, *suggested[:3], *matches]))
    return CompanySearchResponse(
        matches=[matches[s] for s in ordered[:_LIMIT]],
        exact_ticker=ticker if ticker in suggested else None,
    )
