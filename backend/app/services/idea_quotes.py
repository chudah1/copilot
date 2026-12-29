"""Dated share prices use the same licensed quote path as company reports."""
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

from app.config import settings
from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany
from app.services.edgar import IssuerNames, current_issuer_name, get_company_profile, listing_pattern
from app.services.idea_figures import FigureUnavailable, IssuerMismatch, _subject, _words
from app.services.research_valuation import fetch_research_quote, verified_us_listing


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
_FILLER = set("""
    what how much where did is was the are were a one of for in per at me show tell please
    close closed closing stock share shares price trading trade last latest most recent
    available quote market today current us usd dollars previous does cost
""".split())
_QUOTE_WORDS = _FILLER | {"you", "have", "can", "give", "worth", "finish", "finished", "regular", "session", "on"}


def quote_request(question: str, *, proposed: bool = False) -> bool:
    """Intercept direct quote lookups, not explanations of moves or product pricing."""
    text = _words(question)
    if _CONTEXT.search(text):
        return False
    # A model can identify terse requests such as "aapl quote". It cannot
    # invent the price request, listing, date, currency or trading session.
    if proposed and re.search(r"\b(?:close|closed|closing|price|quote|trading)\b", text):
        return True
    return bool(_PRICE.search(text) or re.search(r"\b[A-Z]{2,5}(?:[.-][A-Z])?(?:['’]s)?\s+(?:price|quote)\b", question)
                or re.search(r"\b(?:quote|price) (?:of|for) [A-Z]{2,5}\b", question))


def simple_quote(question: str) -> bool:
    """Before we know the issuer, only fast-fail an unambiguous single-name lookup."""
    return quote_request(question) and len(set(_words(question).split()) - _FILLER) == 1


def quote_subject(question: str) -> str:
    return _subject(_words(question), _FILLER) if quote_request(question, proposed=True) else ""


def _symbol_pattern(ticker: str) -> re.Pattern:
    # "a share" must not be read as an explicit request for ticker A.
    flags = 0 if ticker.lower() in _QUOTE_WORDS or len(ticker) == 1 else re.I
    return re.compile(listing_pattern(ticker), flags)


def _listing_subject(question: str, company: ResearchIdeaCompany) -> tuple[str, bool]:
    without_ticker, explicit = _symbol_pattern(company.ticker).subn(" ", question, count=1)
    return _subject(_words(without_ticker), _FILLER), bool(explicit)


def direct_quote(question: str, companies: list[ResearchIdeaCompany]) -> bool:
    if len(companies) != 1 or not quote_request(question):
        return False
    company = companies[0]
    subject, explicit = _listing_subject(question, company)
    return (explicit and not subject) or current_issuer_name(company.ticker, company.cik, company.name, subject)


def _quoted_listing(question: str, mention: str, company: ResearchIdeaCompany) -> tuple[str, bool]:
    """Remove only the named span. Every other word must still describe a US close."""
    if not mention or re.search(r"[^\w\s$?!.,:'’()&-]", question):
        raise FigureUnavailable(_UNSUPPORTED)
    pattern = rf"(?<![\w.-]){re.escape(mention)}(?!\w|[.-]\w)(?:['’]s)?"
    rest, count = re.subn(pattern, " ", question)
    if count != 1 or not quote_request(rest, proposed=True) or set(_words(rest).split()) - _QUOTE_WORDS:
        raise FigureUnavailable(_UNSUPPORTED)
    # Don't discard "A" as an article when it could be another ticker or a class.
    if "&" in rest or re.search(r"[,.-]\s*[Aa]\b", rest):
        raise FigureUnavailable(_UNSUPPORTED)

    name = re.sub(r"['’]s$", "", mention)
    if _symbol_pattern(company.ticker).fullmatch(name):
        return "", True
    # A possessive can be part of a registered name, not just a suffix.
    return (mention if current_issuer_name(company.ticker, company.cik, company.name, mention) else name), False


async def _explicit_listing(question: str, company: ResearchIdeaCompany, history: IssuerNames,
                            mention: str | None = None) -> bool:
    # A historical date, intraday qualifier, second company or other extra
    # term must not silently turn into a last-close lookup.
    subject, explicit = (_listing_subject(question, company) if mention is None
                         else _quoted_listing(question, mention, company))
    # Currency markers aren't tickers. A foreign exchange suffix can resemble
    # a legal ending after normalisation, even in something like "Name.DE Inc".
    if explicit and company.ticker in {"USD", "US"}:
        raise FigureUnavailable(_UNSUPPORTED)
    if not explicit and (subject.casefold() in _QUOTE_WORDS
                         or re.search(r"\w[.-](?:de|nv|co)\b", question, re.I)
                         or _words(subject).endswith((" de", " nv"))):
        raise FigureUnavailable(_UNSUPPORTED)
    if (explicit and not subject) or current_issuer_name(company.ticker, company.cik, company.name, subject):
        return explicit
    if not await history.matches(company.ticker, company.cik, company.name, subject):
        raise IssuerMismatch(_UNSUPPORTED)
    return explicit


async def quote_idea(question: str, companies: list[ResearchIdeaCompany], *,
                     history: IssuerNames | None = None, proposed: bool = False,
                     subject: str | None = None) -> ResearchIdea:
    if not settings.research_quotes_enabled or not settings.alpha_vantage_api_key:
        raise FigureUnavailable("We couldn’t look up share prices. Market data isn’t available here.")
    text = _words(question)
    if len(companies) != 1 or not quote_request(question, proposed=proposed):
        raise FigureUnavailable(_UNSUPPORTED)
    company = companies[0]
    explicit = await _explicit_listing(question, company, history or IssuerNames(), subject)
    ticker = company.ticker
    now = datetime.now(timezone.utc)
    eastern = now.astimezone(ZoneInfo("America/New_York"))
    # Don't identify a partial daily bar as a closing price before the bell.
    cutoff = eastern.date() - timedelta(days=int(eastern.hour < 16))
    try:
        profile = await get_company_profile(ticker)
        if not verified_us_listing(profile, ticker, company.cik):
            raise FigureUnavailable(_UNSUPPORTED)
        if len(profile["listed_symbols"]) > 1 and not explicit:
            raise FigureUnavailable("We couldn’t tell which listing you meant. Ask for the closing price using its US ticker.")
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
        question=question, mode="market", checked_on=now.date().isoformat(),
        companies=[company.model_copy(update={
            "role": "Share price",
            "connection": f"{ticker} · US closing price on {quote['date']:%d %b %Y}",
            "check": "How have sales and earnings changed since the previous report?",
        })],
        title=f"{ticker} · Last available close",
        explanation=f"{ticker} closed at US$" + amount + f" per share on {quote['date']:%d %b %Y}.",
        counterpoint="This is a closing price, not a live quote. It isn’t adjusted for later splits or dividends.",
        sources=[{"title": "Alpha Vantage · Daily closing prices",
                  "url": "https://www.alphavantage.co/documentation/#dailyadj"}],
    )
