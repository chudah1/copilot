"""Dated share prices use the same licensed quote path as company reports."""
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

from app.config import settings
from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany
from app.services.edgar import get_company_profile
from app.services.idea_figures import FigureUnavailable, _words
from app.services.research_valuation import fetch_research_quote, single_us_listing


_PRICE = re.compile(
    r"\b(?:(?:share|stock|closing|close) prices?|price (?:per|of (?:a|one)) share|"
    r"(?:last|latest|previous|recent) close|(?:trading|trade|close|closed|closing) (?:at|for)|"
    r"(?:stock|share) quote|market close)\b"
    r"|^(?:what|where|how much)\b.*\b(?:close|closed|trading)(?: today| yesterday)?$"
    r"|^how much (?:is|are|was|were|does|did)\b.*\b(?:shares?|stock)\b"
    r"|\bprice of\b.*\b(?:shares?|stock)\b"
    r"|\b(?:latest|last|current) price$"
)
_CONTEXT = re.compile(
    r"\b(?:why|explain|impact|affect\w*|drives?|drivers|cause[ds]?|behind|happened|"
    r"mean|meaning|premium|discount|multiple|ratio|forecast\w*|targets?|should|could|will|would|predict\w*)\b"
    r"|^how (?!much)"
)
_NO_QUOTE = "We couldn’t verify a recent closing price for this listing. Try again later."
_UNSUPPORTED = "We couldn’t check that price. Ask for the latest closing price of one US stock."


def quote_request(question: str) -> bool:
    """Intercept direct quote lookups, not explanations of moves or product pricing."""
    text = _words(question)
    if _CONTEXT.search(text):
        return False
    return bool(_PRICE.search(text) or re.search(r"\b[A-Z]{2,5}(?:['’]s)?\s+(?:price|quote)\b", question)
                or re.search(r"\b(?:quote|price) (?:of|for) [A-Z]{2,5}\b", question))


def _matches_listing(text: str, company: ResearchIdeaCompany) -> bool:
    # A historical date, intraday qualifier, second company or other extra
    # term must not silently turn into a last-close lookup.
    filler = set("""
        what how much where did is was the are were a one of for in per at me show tell please
        close closed closing stock share shares price trading trade last latest most recent
        available quote market today current us usd dollars previous does cost
    """.split())
    rest = " ".join(word for word in text.split() if word not in filler)
    name = re.sub(r"\b(?:inc|incorporated|corporation|corp|co|ltd|plc|the|company)\b", "", _words(company.name))
    name = " ".join(name.split())
    ticker = _words(company.ticker)
    return bool(rest and rest in {ticker, name, name + " " + ticker, _words(company.name)})


async def quote_idea(question: str, companies: list[ResearchIdeaCompany]) -> ResearchIdea:
    if not settings.research_quotes_enabled or not settings.alpha_vantage_api_key:
        raise FigureUnavailable("We couldn’t look up share prices. Market data isn’t available here.")
    text = _words(question)
    if len(companies) != 1 or not quote_request(question) or not _matches_listing(text, companies[0]):
        raise FigureUnavailable(_UNSUPPORTED)
    ticker = companies[0].ticker
    now = datetime.now(timezone.utc)
    eastern = now.astimezone(ZoneInfo("America/New_York"))
    # Don't identify a partial daily bar as a closing price before the bell.
    cutoff = eastern.date() - timedelta(days=int(eastern.hour < 16))
    try:
        profile = await get_company_profile(ticker)
        if not single_us_listing(profile, ticker):
            raise FigureUnavailable(_UNSUPPORTED)
        quote = await fetch_research_quote(ticker, cutoff)
    except FigureUnavailable:
        raise
    except Exception:
        raise FigureUnavailable(_NO_QUOTE) from None
    if not quote or quote["date"].weekday() >= 5 or not 0 <= (eastern.date() - quote["date"]).days <= 4:
        raise FigureUnavailable(_NO_QUOTE)
    if "today" in text.split() and quote["date"] != eastern.date():
        raise FigureUnavailable("We couldn’t verify today’s close yet. Ask for the last available closing price.")
    amount = format(quote["price"], ",.2f" if quote["price"] >= 1 else ",.4f")
    return ResearchIdea(
        question=question, mode="market", checked_on=now.date().isoformat(), companies=companies,
        title=f"{ticker} · Last available close",
        explanation=f"{ticker} closed at US$" + amount + f" per share on {quote['date']:%d %b %Y}.",
        counterpoint="This is a closing price, not a live quote. It isn’t adjusted for later splits or dividends.",
        sources=[{"title": "Alpha Vantage · Daily closing prices",
                  "url": "https://www.alphavantage.co/documentation/#dailyadj"}],
    )
