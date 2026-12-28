"""Answer direct, company-wide figure questions from SEC facts, not model prose."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
import re

from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany
from app.services.company_research import REVENUE_TAGS, _facts, build_company_research
from app.services.edgar import get_company_facts
from app.services.research_follows import company_cik


class FigureUnavailable(Exception):
    def __init__(self, message="We couldn’t verify that figure for the requested period in SEC filings."):
        super().__init__(message)


@dataclass(frozen=True)
class FigureRequest:
    key: str
    period: str
    year: int | None = None


_METRICS = {
    "revenue_growth": r"(?:revenue|sales) (?:growth(?: rate)?|grew|grow|increase|change)|growth in (?:revenue|sales)",
    "revenue": r"revenues?|sales",
    "net_income": r"net (?:income|profit|loss)|profit(?! margin)",
    "operating_margin": r"operating (?:profit )?margin",
    "operating_income": r"operating (?:income|profit|loss)",
    "gross_margin": r"gross (?:profit )?margin",
    "operating_cash_flow": r"operating cash flow|cash flow from operations",
    "free_cash_flow": r"free cash flow|fcf",
    "current_ratio": r"current ratio",
    "research_development": r"research and development|r and d",
}
_METRIC = re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _METRICS.items()) + r")\b")
_EXPLANATION = re.compile(
    r"\b(?:why|explain|define|means?|meaning|definition|affects?|impact|drives?|drivers|sources|"
    r"depends?|from where|forecast\w*|predict\w*|expects?|expected|projected|guidance|estimates?|"
    r"will|would|could|should|relationship|difference|companies|businesses|news|headlines?|"
    r"say|said|announc\w*|comment\w*|discuss\w*|earnings call|happening|behind)\b"
    r"|^(?:how (?!much|fast|large|high|big)|where |which |who |when |what (?:does|do|makes|causes|happened) )"
)
_TRAILING = re.compile(r"\b(?:ttm|(?:trailing|last|past) (?:12|twelve) months|(?:last|past) (?:four|4) quarters)\b")
_YEAR = re.compile(r"\b(?:fy ?)?((?:19|20)\d{2})\b")
_YOY = re.compile(r"\b(?:yoy|year (?:over|on) year)\b")


def _words(text: str) -> str:
    text = re.sub(r"['’]s\b", "", text.casefold().replace("&", " and "))
    return " ".join(re.findall(r"\w+", text))


# Anything left after removing the issuer, one metric and the requested period
# might be a product, market, geography, adjustment or second company. Never
# quietly answer those narrower questions with a company-wide figure.
_FILLER = set("""
    what s is was were are the a an how much high big large fast did has had have show give me
    do does generate generated make made earn earned bring brought record recorded post posted
    tell please for in of its at compare with against between and vs versus to reported report
    reports according sec filing filings most recent latest last past previous fiscal financial
    year annual yearly full total company wide consolidated from ended ending during on as
    dollars usd spend spending spent
""".split())
_SUFFIXES = {"inc", "co", "corp", "company", "ltd", "plc", "the", "corporation", "incorporated"}
_GENERIC = {"technologies", "technology", "bank", "financial", "group", "holdings", "services",
            "markets", "systems", "industries", "international", "energy", "com", "de"}


def figure_request(question: str) -> FigureRequest | None:
    text = _words(question)
    metric = _METRIC.search(text)
    if not metric or _EXPLANATION.search(text):
        return None
    # Definitions ("What is revenue growth?") have no named company.
    rest = _YEAR.sub(" ", _TRAILING.sub(" ", _METRIC.sub(" ", text)))
    if set(rest.split()) <= _FILLER | _SUFFIXES | {"quarter", "quarterly"}:
        return None
    quarterly = re.search(r"\b(?:quarter(?:ly)?|q[1-4])\b", text)
    period = "ttm" if _TRAILING.search(text) else "quarterly" if quarterly else "annual"
    year = _YEAR.search(text)
    key = metric.lastgroup
    if key == "revenue" and _YOY.search(text):
        key = "revenue_growth"
    return FigureRequest(key, period, int(year[1]) if year else None)


def _check_scope(text: str, companies: list[ResearchIdeaCompany], request: FigureRequest):
    if not companies or (len(companies) == 1 and re.search(r"\b(?:compare|vs|versus|against|between)\b", text)):
        raise FigureUnavailable("We couldn’t match both companies. Try using their US tickers.")
    if request.period != "annual" and (request.year or re.search(r"\b(?:annual|yearly|fiscal year|last year)\b", text)):
        raise FigureUnavailable("We couldn’t match that period. Try the latest quarter or a full fiscal year.")
    remaining = _YEAR.sub(" ", _TRAILING.sub(" ", _METRIC.sub(" ", text, count=1)), count=1)
    if request.key == "revenue_growth":
        remaining = _YOY.sub(" ", remaining)
        remaining = re.sub(r"\b(?:percent|percentage)\b", " ", remaining)
    if request.period == "quarterly":
        remaining = re.sub(r"\bquarter(?:ly)?\b", " ", remaining, count=1)
    words = set(remaining.split()) - _SUFFIXES
    for company in companies:
        name = set(_words(company.name).split()) - _SUFFIXES
        ticker = set(_words(company.ticker).split())
        if not (words - _FILLER - _GENERIC).intersection(name) and not ticker <= words - _FILLER:
            raise FigureUnavailable("We couldn’t match the company in your question. Try using its US ticker.")
        words.difference_update(name, ticker)
    if not words <= _FILLER:
        raise FigureUnavailable("We couldn’t isolate that figure. Ask for one company-wide measure, such as annual revenue.")


def _fiscal_end(data: dict, year: int, today: date) -> date:
    # A retailer's FY2024 can end in January 2025. SEC fy labels the entire
    # filing, including comparative rows, so use only its current annual period.
    tags = data.get("facts", {}).get("us-gaap", {})
    accessions = {
        row.get("accn") for tag in REVENUE_TAGS
        for row in tags.get(tag, {}).get("units", {}).get("USD", [])
        if str(row.get("fy")) == str(year) and row.get("fp") == "FY"
    }
    ends = {fact.end for fact in _facts(data, REVENUE_TAGS, today, annual=True)
            if fact.accession in accessions and (fact.filed - fact.end).days <= 180}
    if len(ends) != 1:
        raise FigureUnavailable()
    return ends.pop()


def _through_date(data: dict, end: date) -> dict:
    # Later filings may restate a prior period. Keep those amendments.
    cutoff = end.isoformat()
    tags = data.get("facts", {}).get("us-gaap", {})
    return {"facts": {"us-gaap": {
        tag: {"units": {"USD": [row for row in values.get("units", {}).get("USD", []) if str(row.get("end")) <= cutoff]}}
        for tag, values in tags.items()
    }}}


def _amount(number: float, unit: str) -> str:
    if unit != "USD":
        return f"{number:,.2f}" + ("%" if unit == "percent" else "×")
    sign = "-" if number < 0 else ""
    for scale, suffix in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(number) >= scale:
            value = f"{abs(number) / scale:,.2f}".rstrip("0").rstrip(".")
            return f"{sign}${value} {suffix}"
    return f"{sign}${abs(number):,.2f}".rstrip("0").rstrip(".")


async def filing_idea(question: str, request: FigureRequest, companies: list[ResearchIdeaCompany]) -> ResearchIdea:
    today = datetime.now(timezone.utc).date()
    text = _words(question)
    _check_scope(text, companies, request)
    year = request.year
    if year is None and request.period == "annual" and re.search(r"\b(?:last|previous) year\b", text):
        year = today.year - 1
    if year and year > today.year:
        raise FigureUnavailable()
    try:
        records = await asyncio.gather(*(get_company_facts(c.ticker) for c in companies))
    except Exception:
        raise FigureUnavailable("We couldn’t reach the SEC filings. Please try again.") from None
    sentences = []
    sources = {}
    measures = set()
    period = {"annual": "fiscal year", "quarterly": "quarter", "ttm": "12 months"}[request.period]
    for company, record in zip(companies, records, strict=True):
        cik = company_cik(record)
        if not cik:
            raise FigureUnavailable()
        fiscal_end = None
        facts = record[1]
        if year:
            if re.search(r"\b(?:fy\s?\d{4}|fiscal|financial year)\b", text):
                fiscal_end = _fiscal_end(facts, year, today)
            facts = _through_date(facts, fiscal_end or date(year, 12, 31))
        report = build_company_research(company.ticker, cik, facts, today, request.period)
        end: date | None = report["period_end"]
        metric = next((m for m in report["metrics"] if m["key"] == request.key), None)
        if (not end or (end != fiscal_end if fiscal_end else year and end.year != year)
                or not metric or metric["value"] is None
                or not isfinite(metric["value"]) or not any(s["period_end"] == end for s in metric["sources"])):
            raise FigureUnavailable()
        # Missing or discontinued reporting must not present an old period as
        # current. Allow a reporting lag after each normal filing interval.
        if not year and (today - end).days > (548 if request.period == "annual" else 183):
            raise FigureUnavailable("We couldn’t find a recent filing for that figure. Try a specific fiscal year.")
        measures.add((metric["label"], metric["definition"]))
        when = "on" if request.key == "current_ratio" else f"for the {period} ended"
        sentences.append(f"{company.ticker}: {metric['label'].lower()} was {_amount(metric['value'], metric['unit'])} "
                         f"{when} {end:%d %b %Y}.")
        for source in metric["sources"]:
            sources[source["url"]] = f"{company.ticker} · Filed {source['filed_at']:%d %b %Y}"
    if len(measures) != 1 or len(sources) > 6:
        raise FigureUnavailable("We couldn’t verify a comparable figure for every company. Try one company at a time.")
    label, definition = measures.pop()
    return ResearchIdea(
        question=question, mode="filing", checked_on=today.isoformat(), companies=companies,
        title=label + " · " + ", ".join(c.ticker for c in companies),
        explanation=" ".join(sentences), counterpoint=definition,
        sources=[{"title": title, "url": url} for url, title in sources.items()],
    )
