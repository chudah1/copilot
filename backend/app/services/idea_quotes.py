"""Dated share prices use the same licensed quote path as company reports."""
from datetime import datetime, timezone
import re

from app.config import settings
from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany
from app.services.edgar import IssuerNames, current_issuer_name, get_company_profile, listing_pattern
from app.services.idea_figures import FigureUnavailable, IssuerMismatch, _subject, _words
from app.services.research_valuation import US_EASTERN, completed_us_session, fetch_research_quote, verified_us_listing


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
_VENUE = re.compile(r"\bon\s+(?:the\s+)?(NYSE(?: American)?|New York Stock Exchange|Nasdaq)\b", re.I)
_REGULAR_SESSION = re.compile(
    r"\b(?P<end>end of (?:the )?)?"
    r"(?:(?:last|latest|previous|most recent) (?:completed )?|(?:most )?recently completed )?"
    r"(?:regular us |us regular |regular |us )?(?:trading (?:day|session)|session)\b"
)
_PRE_EXTENDED = re.compile(r" before (?:the )?(?:after|extended) hours(?: trading| session)?$")
_CLOSE = re.compile(r"\b(?:close|closed|closing)\b")


def _quote_words(text: str) -> str:
    # Reduce whole session references, not isolated words: "last trading day"
    # is compatible with the daily close, "last day of July" is not.
    words = _REGULAR_SESSION.sub(lambda m: "close" if m["end"] else "session", _words(text))
    if "session" in words.split():
        words = re.sub(r"\bfinish(?:ed)?\b", "close", words)
    # A reference to later trading can clarify an explicit close. A request
    # for an extended-hours price itself must still fail closed.
    return _PRE_EXTENDED.sub("", words) if _CLOSE.search(words) else words


def quote_request(question: str, *, proposed: bool = False) -> bool:
    """Intercept direct quote lookups, not explanations of moves or product pricing."""
    text = _quote_words(question)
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


def _paired_name(prefix: str, alias: re.Match, mention: str, company: ResearchIdeaCompany) -> str:
    """Bind the exact name in 'Name (SYMBOL)' even if only SYMBOL was proposed."""
    if not _symbol_pattern(company.ticker).fullmatch(alias[1]):
        raise FigureUnavailable(_UNSUPPORTED)
    if mention == alias[1]:
        # A preposition or a complete issuer name can also be a ticker.
        # Look for a verified name, not whatever is left after removing filler.
        for word in re.finditer(r"(?<!\S)\S", prefix):
            name = prefix[word.start():]
            if len(name) <= 160 and current_issuer_name(company.ticker, company.cik, company.name, name):
                return name
        raise FigureUnavailable(_UNSUPPORTED)
    name = mention.removesuffix(alias[0]).rstrip()
    if not name or not prefix.endswith(name):
        raise FigureUnavailable(_UNSUPPORTED)
    return name


def _quoted_listing(question: str, mention: str, company: ResearchIdeaCompany) -> tuple[str, bool]:
    """Remove only the named span. Every other word must still describe a US close."""
    if not mention or re.search(r"[^\w\s$?!.,:'’()&-]", question):
        raise FigureUnavailable(_UNSUPPORTED)
    alias = re.search(r"\(\s*([\w.-]+)\s*\)", question)
    if alias:
        if question.count("(") != 1 or question.count(")") != 1 or question.count(mention) != 1:
            raise FigureUnavailable(_UNSUPPORTED)
        prefix = question[:alias.start()].rstrip()
        mention = _paired_name(prefix, alias, mention, company)
        question = prefix + question[alias.end():]
    pattern = rf"(?<![\w.-]){re.escape(mention)}(?!\w|[.-]\w)(?:['’]s)?"
    rest, count = re.subn(pattern, " ", question)
    if count != 1 or not quote_request(rest, proposed=True) or set(_quote_words(rest).split()) - _QUOTE_WORDS:
        raise FigureUnavailable(_UNSUPPORTED)
    # A second symbol can also be an ordinary word (e.g. COST, ON). Check
    # before case folding, while leaving currency and US market terms intact.
    if "&" in rest or re.search(r"[,.-]\s*[Aa]\b", rest):
        raise FigureUnavailable(_UNSUPPORTED)
    symbol = r"[,.-]\s*([A-Z]{2,5})\b" if question.isupper() else r"\b[A-Z]{2,5}\b"
    if set(re.findall(symbol, rest)) - {"US", "USD"}:
        raise FigureUnavailable(_UNSUPPORTED)

    name = re.sub(r"['’]s$", "", mention)
    if _symbol_pattern(company.ticker).fullmatch(name):
        return "", True
    # A possessive can be part of a registered name, not just a suffix.
    return (mention if current_issuer_name(company.ticker, company.cik, company.name, mention) else name), bool(alias)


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
    if subject and (subject.casefold() in _QUOTE_WORDS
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
    venue = _VENUE.search(question)
    lookup = _VENUE.sub(" ", question, count=1) if venue else question
    explicit = await _explicit_listing(lookup, company, history or IssuerNames(), subject)
    ticker = company.ticker
    now = datetime.now(timezone.utc)
    eastern_today = now.astimezone(US_EASTERN).date()
    cutoff = completed_us_session(now)
    try:
        profile = await get_company_profile(ticker)
        if not verified_us_listing(profile, ticker, company.cik):
            raise FigureUnavailable(_UNSUPPORTED)
        if venue:
            exchange = venue[1].casefold().replace("new york stock exchange", "nyse")
            if exchange != profile["exchange"].casefold():
                raise FigureUnavailable(_UNSUPPORTED)
        if len(profile["listed_symbols"]) > 1 and not explicit:
            raise FigureUnavailable("We couldn’t tell which listing you meant. Ask for the closing price using its US ticker.")
        quote = await fetch_research_quote(ticker, cutoff)
    except FigureUnavailable:
        raise
    except Exception:
        raise FigureUnavailable(_NO_QUOTE) from None
    if not quote or not 0 <= (eastern_today - quote["date"]).days <= 4:
        raise FigureUnavailable(_NO_QUOTE)
    if "today" in text.split() and quote["date"] != eastern_today:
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
