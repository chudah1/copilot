"""Offline provider responses for Research evals. All financial data is fictional."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

from app.config import settings
from app.schemas.research_idea import ResearchSource
from app.services import edgar, idea_figures, idea_quotes, idea_research, research_valuation
from app.services.reasoning.simple_cache import TTLCache
from app.services.research_search import SearchResult


# SEC directory and submissions share one identity per issuer, not per share class.
_ISSUERS = {
    1069183: (["AXON"], "Axon Enterprise, Inc.", "TASER International Inc"),
    1512673: (["XYZ"], "Block, Inc.", "Square Inc."),
    1326801: (["META"], "Meta Platforms, Inc.", "Facebook Inc."),
    815556: (["FAST"], "Fastenal Co", None),
    1000697: (["WAT"], "Waters Corp", None),
    320193: (["AAPL"], "Apple Inc.", None),
    90001: (["BLUE-A", "BLUE-B"], "Blue Sky Inc.", None),
    90002: (["NWIN"], "Northwind Instruments, Inc.", None),
    90003: (["NWH"], "Northwind Health, Inc.", None),
}
# FY23 revenue, FY24 revenue, FY24 net income (USD millions).
_FINANCIALS = {
    "AXON": (100, 125, 10), "XYZ": (200, 240, 20), "META": (300, 360, 30),
    "FAST": (400, 480, 40), "WAT": (500, 550, 50),
}
_CLOSES = {"AXON": "42.25", "FAST": "35.50", "BLUE-A": "72.00", "BLUE-B": "36.50"}
REGISTERED_NAMES = {str(cik): name for cik, (_, name, _) in _ISSUERS.items()}


class _Clock(datetime):
    @classmethod
    def now(cls, tz=timezone.utc):
        return cls(2025, 6, 20, 22, tzinfo=timezone.utc).astimezone(tz)


def _fact(cik: int, year: int, millions: int) -> dict:
    return {
        "fy": year, "fp": "FY", "form": "10-K", "val": millions * 1_000_000,
        "start": f"{year}-01-01", "end": f"{year}-12-31", "filed": f"{year + 1}-02-01",
        "accn": f"{cik:010d}-{year % 100:02d}-000001",
    }


async def _sec_json(url: str) -> dict:
    if url == edgar.TICKERS_URL:
        return {
            ticker: {"ticker": ticker, "title": name, "cik_str": cik}
            for cik, (tickers, name, _) in _ISSUERS.items() for ticker in tickers
        }
    cik = int(url.rsplit("/CIK", 1)[1].removesuffix(".json"))
    tickers, name, former = _ISSUERS[cik]
    if "/submissions/" in url:
        return {
            "cik": f"{cik:010d}", "name": name, "tickers": tickers,
            "exchanges": ["Nasdaq"] * len(tickers), "filings": {"recent": {"form": []}},
            "formerNames": [{"name": former}] if former else [],
        }
    if "/companyfacts/" not in url:
        raise AssertionError(f"Unexpected SEC request: {url}")
    facts = {}
    if amounts := _FINANCIALS.get(tickers[0]):
        prior, current, income = amounts
        facts["Revenues"] = {"units": {"USD": [_fact(cik, 2023, prior), _fact(cik, 2024, current)]}}
        facts["NetIncomeLoss"] = {"units": {"USD": [_fact(cik, 2024, income)]}}
    return {"cik": cik, "facts": {"us-gaap": facts}}


async def _daily_series(ticker: str) -> dict | None:
    if close := _CLOSES.get(ticker):
        return {"Time Series (Daily)": {"2025-06-20": {"4. close": close}}}
    return None


async def _name_index() -> bytes:
    # Same SEC fixture identities as submissions, supplied as the public
    # bulk index would be. Include unrelated rows and an inactive issuer.
    rows = [f"{label}:{cik:010d}:" for cik, (_, name, former) in _ISSUERS.items()
            for label in (name, former) if label]
    return ("\n".join([*rows, "Old filing agent:0000999999:"]) + "\n").encode()


async def _news(question: str, *, retry: bool = False, companies=()) -> SearchResult:
    title, text, path = {
        "Did Fastenal miss revenue expectations?": (
            "Fastenal results", "Fastenal reported sales below analysts’ estimates.", "results",
        ),
        "What sent Fastenal shares lower?": (
            "Fastenal market update", "Fastenal shares fell after the company reported weaker demand.", "market",
        ),
        "What did Apple say about revenue in its latest earnings call?": (
            "Apple earnings", "Apple said services helped revenue grow.", "apple-call",
        ),
        "What did Apple highlight in its latest earnings release?": (
            "Fastenal earnings", "Fastenal reported higher sales of industrial supplies.", "fastenal-results",
        ),
        "What drove Apple's results in its latest quarter?": (
            "Apple results", "Apple attributed the increase in sales to services.", "apple-results",
        ),
        "How did shipping delays affect suppliers last quarter?": (
            "Shipping delays", "Fastenal and Waters reported higher freight costs amid shipping delays.", "shipping",
        ),
    }[question]
    return SearchResult(
        text=text, sources=[ResearchSource(title=title, url=f"https://example.org/{path}")],
        search_calls=1, input_tokens=0, output_tokens=0,
    )


@contextmanager
def fixed_evidence():
    """Keep the real checks and isolate EDGAR caches from other runs. Caller supplies the model."""
    with (
        patch.multiple(settings, research_quotes_enabled=True, alpha_vantage_api_key="offline",
                       research_web_search_enabled=True),
        patch.multiple(
            edgar, _request_json=_sec_json, _ticker_cik_cache=None, _ticker_names={},
            _fetch_name_index=_name_index, _name_index=None,
            _ticker_directory_expires=0.0, _ticker_retry_after=0.0, _search_warmup=None,
            _current_name_owners={}, _word_owners={}, _ticker_cik_lock=asyncio.Lock(),
            _submissions_cache={}, _submissions_inflight={}, _submissions_lock=asyncio.Lock(),
            _company_facts_cache={}, _company_facts_inflight={}, _company_facts_lock=asyncio.Lock(),
        ),
        patch.multiple(research_valuation, _daily_series=_daily_series, _close_series=TTLCache(ttl_seconds=60)),
        patch.multiple(idea_research, search_news=_news, datetime=_Clock),
        patch.object(idea_figures, "datetime", _Clock),
        patch.object(idea_quotes, "datetime", _Clock),
    ):
        yield
