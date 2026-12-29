"""Answer direct, company-wide figure questions from SEC facts, not model prose."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
import re

from app.schemas.research_idea import ResearchIdea, ResearchIdeaCompany
from app.services.company_research import REVENUE_TAGS, _facts, build_company_research
from app.services.edgar import IssuerNames, current_issuer_name, get_company_facts, listing_pattern
from app.services.issuer_identity import company_cik


class FigureUnavailable(Exception):
    def __init__(self, message="We couldn’t verify that figure for the requested period in SEC filings."):
        super().__init__(message)


class IssuerMismatch(FigureUnavailable):
    """No proposed issuer matched the subject. No financial data was requested."""


@dataclass(frozen=True)
class FigureRequest:
    key: str
    period: str
    year: int | None = None
    subjects: tuple[str, ...] = ()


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
    r"expectations?|consensus|beat(?:s|ing|en)?|miss(?:ed|es|ing)?|surprises?|outlook|"
    r"will|would|could|should|relationship|difference|companies|businesses|news|headlines?|"
    r"say|said|announc\w*|comment\w*|discuss\w*|earnings call|happening|behind)\b"
    r"|^(?:how (?!much|fast|large|high|big)|where |which |who |when |what (?:does|do|makes|causes|happened) )"
)
_TRAILING = re.compile(r"\b(?:ttm|(?:trailing|last|past) (?:12|twelve) months|(?:last|past) (?:four|4) quarters)\b")
_YEAR = re.compile(r"\b(?:fy ?)?((?:19|20)\d{2})\b")
_YOY = re.compile(r"\b(?:yoy|year (?:over|on) year)\b")
_RECEIPTS = re.compile(r"^how much (?:did|has|have) .+ (?:bring|brought) in\b")
_UNSUPPORTED_PERIOD = re.compile(
    r"\b(?:q[1-4]|(?:first|second|third|fourth|1st|2nd|3rd|4th) quarter|"
    r"(?:this|next|current) (?:fiscal )?(?:year|quarter)|ytd|year to date|"
    r"(?:this|last|past|next|previous) (?:month|week|day))\b"
)
_ANNUAL = re.compile(r"\b(?:annual|yearly|(?:fiscal|financial|last|previous|full) year)\b")


def _words(text: str, *, preserve_case: bool = False) -> str:
    text = re.sub(r"['’]s\b", "", text.replace("&", " and "), flags=re.I)
    return " ".join(re.findall(r"\w+", text if preserve_case else text.casefold()))


# Anything left after removing the issuer, one metric and the requested period
# might be a product, market, geography, adjustment or second company. Never
# quietly answer those narrower questions with a company-wide figure.
# These still describe the question or qualify the metric when emphasised.
_QUESTION_TERMS = set("""
    what s is was were are the a an how much did do does show give me tell please its
    compare with against between and vs versus reported report reports according sec
    filing filings most recent latest last past previous fiscal financial
    year annual yearly full total company wide consolidated from ended ending during
    dollars usd spend spending spent
""".split())
_CONTEXTUAL_FILLER = set("""
    high big large fast has had have generate generated make made earn earned bring brought
    record recorded post posted for in of at to on as
""".split())
_FILLER = _QUESTION_TERMS | _CONTEXTUAL_FILLER
_SUFFIXES = {"inc", "co", "corp", "company", "ltd", "plc", "the", "corporation", "incorporated"}
_GENERIC = {"technologies", "technology", "bank", "financial", "group", "holdings", "services",
            "markets", "systems", "industries", "international", "energy", "com", "de"}


def _figure_words(question: str) -> str:
    # Keep an uppercase symbol in the issuer slot through both routing and
    # scope checks. Capitalisation alone in "how FAST" or all caps isn't one.
    text = _words(question, preserve_case=True)
    if text.isupper():
        return text.casefold()
    words = text.casefold().split()
    for i, word in enumerate(text.split()):
        if not (word.isupper() and 2 <= len(word) <= 5 and words[i] in _CONTEXTUAL_FILLER):
            continue
        if i == 0:
            tail = " ".join(words[1:])
            if not (_METRIC.match(tail) or _YEAR.match(tail)):
                continue
        elif words[i - 1] not in {"is", "was", "did", "for", "of", "compare", "and", "vs"}:
            continue
        words[i] = word
    return " ".join(words)


def figure_request(question: str) -> FigureRequest | None:
    """Strong, local routing signal. A model can propose other wording, not a number."""
    return _parse_request(_financial_terms(_figure_words(question)), proposed=False)


def _parse_request(text: str, *, proposed: bool) -> FigureRequest | None:
    metric = _METRIC.search(text)
    if metric:
        key = metric.lastgroup
    elif proposed and _RECEIPTS.search(text):
        key = "revenue"
    else:
        return None
    if key == "revenue" and _YOY.search(text):
        key = "revenue_growth"
    # "How did sales grow?" can ask for a rate. A cause, event or outlook
    # still isn't a request for the number, even if the model suggests one.
    context = text.removeprefix("how did ") if proposed and key == "revenue_growth" else text
    if _EXPLANATION.search(context):
        return None
    # Definitions ("What is revenue growth?") have no named company.
    rest = _YEAR.sub(" ", _TRAILING.sub(" ", _METRIC.sub(" ", text)))
    if set(rest.split()) <= _FILLER | _SUFFIXES | {"quarter", "quarterly"}:
        return None
    quarterly = re.search(r"\b(?:quarter(?:ly)?|q[1-4])\b", text)
    period = "ttm" if _TRAILING.search(text) else "quarterly" if quarterly else "annual"
    year = _YEAR.search(text)
    return FigureRequest(key, period, int(year[1]) if year else None)


def checked_figure_request(question: str, metric: str) -> FigureRequest:
    """Bind the proposed metric and reporting period to the user's original words."""
    text = _financial_terms(_figure_words(question))
    request = _parse_request(text, proposed=True)
    if (not request or request.key != metric or len(_METRIC.findall(text)) > 1
            or (_YOY.search(text) and metric != "revenue_growth")):
        raise FigureUnavailable("We couldn’t match one reported figure. Ask for one metric at a time.")
    _check_period(text, request)
    return request


def _check_period(text: str, request: FigureRequest) -> None:
    remaining = _YEAR.sub(" ", _TRAILING.sub(" ", text, count=1), count=1)
    if (_UNSUPPORTED_PERIOD.search(remaining) or _YEAR.search(remaining) or re.search(r"\b\d+\b", remaining)
            or (request.period != "annual" and (request.year or _ANNUAL.search(text)))
            or (request.period == "ttm" and re.search(r"\bquarter(?:ly)?\b", remaining))
            or (request.year and request.year > datetime.now(timezone.utc).year)
            or (request.year and re.search(r"\b(?:last|previous) (?:fiscal |financial )?year\b", text))):
        raise FigureUnavailable("We couldn’t match that period. Try the latest quarter or a full fiscal year.")


_SCOPE_ERROR = "We couldn’t match that figure to a company. Try its full name or US ticker."
_METRIC_ERROR = "We couldn’t match one reported figure. Ask for one metric at a time."
_PERIOD_ERROR = "We couldn’t match that period. Try the latest quarter or a full fiscal year."


def _without_issuers(question: str, subjects: tuple[str, ...]) -> str:
    """Remove one verified subject list, not unrelated names scattered across a question."""
    spans = []
    for subject in subjects:
        pattern = rf"(?<![\w.-]){re.escape(subject)}(?!\w|[.-]\w)(?:['’]s)?"
        matches = list(re.finditer(pattern, question))
        if (len(matches) != 1 or not subject
                or re.search(r"(?:[.\s-](?:de|nv)|[.-]co)\b", subject, re.I)
                or subject.casefold() in _FILLER and not subject.isupper()
                or subject.casefold() == "usd"):
            raise FigureUnavailable(_SCOPE_ERROR)
        spans.append(matches[0].span())
    spans.sort()
    for (_, left), (right, _) in zip(spans, spans[1:]):
        # "A and B sales" is a comparison. "A sales to B" is not. Keeping
        # the boundaries here also prevents combining different issuers' years.
        join = question[left:right].strip().casefold()
        if left > right or not (
            re.fullmatch(r"(?:,|,?\s*(?:and|&|vs\.?|versus|against|compared (?:to|with)))", join)
            or join in {"to", "with"} and re.search(r"\bcompare\b", question[:spans[0][0]], re.I)
        ):
            raise FigureUnavailable(_SCOPE_ERROR)
    question = question[:spans[0][0]] + " " + question[spans[-1][1]:]
    if re.search(r"[^\w\s$%?!.,:'’()&–—-]", question):
        raise FigureUnavailable(_SCOPE_ERROR)
    return _figure_words(question.replace("%", " percent ").replace("$", " usd "))


def _bound_period(text: str, request: FigureRequest) -> str:
    """Bind a proposed period to the original dates, not to model-supplied dates."""
    years = list(_YEAR.finditer(text))
    if len(years) == 2 and request.key == "revenue_growth":
        # A single rate may name both endpoints. Never substitute YoY for a
        # multi-year change or report two raw years as a single growth rate.
        first, second = years
        a, b = int(first[1]), int(second[1])
        join = text[first.end():second.start()].strip()
        if join == "to" and b == a + 1:
            remove = first
        elif a == b + 1 and (join in {"compared with", "compared to", "vs", "versus", "against", "from"}
                              or join.endswith(" from")):
            # The target year can precede the metric ("2024 sales change
            # from 2023"). Leave the entire intervening phrase for validation.
            remove = second
        else:
            raise FigureUnavailable(_PERIOD_ERROR)
        text = text[:remove.start()] + text[remove.end():]
    year = _YEAR.search(text)
    quarterly = re.search(r"\bquarter(?:ly)?\b", text)
    period = "ttm" if _TRAILING.search(text) else "quarterly" if quarterly else "annual"
    if period != request.period or (int(year[1]) if year else None) != request.year:
        raise FigureUnavailable(_PERIOD_ERROR)
    _check_period(text, request)
    return " ".join(_YEAR.sub(" ", _TRAILING.sub(" ", text)).split())


_DATA_WORDS = _FILLER | set("figure figures all overall by over can you get find quarter quarterly".split())


def _financial_terms(text: str) -> str:
    """Reduce complete, dimensionally equivalent expressions to a named measure.

    This is independent of the model's proposed key. Preserve unmatched operands,
    units and modifiers so the one-metric and scope checks can reject them.
    """
    text = re.sub(r"\b(?:net sales|top line)\b", "revenue", text)
    text = re.sub(r"\bbottom line(?: profit)?\b", "net income", text)
    text = re.sub(r"\b((?:operating|gross) (?:profit )?margin)s\b", r"\1", text)
    denominator = r"(?:total )?(?:sales|revenue)"
    percentage = r"(?:a )?percent(?:age)? of (?:its )?"
    # For a margin the denominator must be sales, not another measure.
    text = re.sub(
        rf"\b(gross|operating) (?:profit|income) (?:as {percentage}|divided by ){denominator}\b",
        r"\1 margin", text,
    )
    text = re.sub(
        rf"\b{percentage}{denominator} (?:(?:is|was) )?(?:left|remains?|remained) after "
        r"(?:the )?cost of (?:sales|revenue|goods sold)\b", "gross margin", text,
    )
    text = re.sub(
        r"\b(?:ratio of (?:its )?current assets to|current assets divided by) (?:its )?current liabilities\b",
        "current ratio", text,
    )
    text = re.sub(
        r"\b(?:net )?cash (?:flow |(?:did |does )?(?:generate[ds]? |provide[ds]? ))?"
        r"(?:by|from) (?:its )?(?:operations|operating activities)\b",
        "operating cash flow", text,
    )
    # Only a named margin can restate these units without asking for a
    # second metric. Never erase a different or qualified denominator.
    if re.search(r"\b(?:operating|gross) (?:profit )?margin\b", text):
        text = re.sub(rf"\b(?:expressed )?as {percentage}{denominator}\b", " ", text)
    return text


def _check_requested_metric(text: str, metric: str, company_count: int) -> None:
    """Require positive evidence for the metric and account for every qualifier.

    Company spans and periods have already been removed. Unknown words can
    still narrow a request to a product, geography or adjusted measure.
    """
    if metric in {"revenue_growth", "operating_margin", "gross_margin", "current_ratio"} and (
        re.search(r"\b(?:usd|dollars?)\b", text)
    ):
        raise FigureUnavailable(_METRIC_ERROR)
    text = _financial_terms(text)
    text, after_tax = re.subn(r"\bafter (?:all )?(?:(?:its )?(?:expenses|costs) and )?tax(?:es)?\b", " ", text)
    if after_tax and metric != "net_income":
        raise FigureUnavailable(_METRIC_ERROR)
    if after_tax:
        text = re.sub(r"\bkeep\b", " ", text)
        if not _METRIC.search(text):
            text = re.sub(r"\bearn(?:ed)?\b", "net income", text)
    if not _METRIC.search(text):
        text = re.sub(r"\b(?:bring|brought) in\b", "revenue", text)
    text = re.sub(r"\b(?:in (?:dollars|usd)|total) (?:rather than|instead of|not) per share\b", " ", text)
    text = re.sub(r"\b(?:across|from) all (?:its )?businesses\b", " ", text)
    text = " ".join(text.split())
    metrics = list(_METRIC.finditer(text))
    if len(metrics) != 1:
        raise FigureUnavailable(_METRIC_ERROR)
    key = metrics[0].lastgroup
    rest = _METRIC.sub(" ", text)
    if key in {"revenue", "revenue_growth"}:
        growth = re.search(r"\b(?:growth|change|grow|grew|shrink|decline|increase)\b", rest)
        if key == "revenue_growth" or growth or _YOY.search(rest):
            key = "revenue_growth"
            rest = _YOY.sub(" ", rest)
            rest = re.sub(r"\b(?:growth|change|grow|grew|(?:or )?shrink|decline|increase|"
                          r"percent(?:age)?(?: terms)?|compared (?:with|to)|the year before)\b", " ", rest)
    if key != metric:
        raise FigureUnavailable(_METRIC_ERROR)
    if key in {"operating_margin", "gross_margin"}:
        rest = re.sub(r"\b(?:percent|percentage)\b", " ", rest)
    if key == "revenue_growth":
        rest = re.sub(r"\band by what\b", " ", rest)
    if key == "current_ratio":
        rest = re.sub(r"\b(year|quarter) end\b", r"\1", rest)
    if company_count > 1:
        rest = re.sub(r"\b(?:each|respectively)\b", " ", rest)
        if company_count == 2:
            rest = re.sub(r"\bboth\b", " ", rest)
    if "and" in rest.split() or set(rest.split()) - _DATA_WORDS:
        raise FigureUnavailable(_SCOPE_ERROR)


def _listing_token(ticker: str) -> str:
    return ticker.lower().replace("-", "_").replace(".", "_")


def _subjects(question: str, companies: list[ResearchIdeaCompany], request: FigureRequest) -> list[str]:
    # Preserve punctuation that would otherwise turn a class into a word
    # ("A"), or turn part of a company name into a comparison separator.
    for company in companies:
        if "-" in company.ticker or "." in company.ticker:
            question = re.sub(listing_pattern(company.ticker), _listing_token(company.ticker), question, flags=re.I)
    return figure_subjects(question, len(companies), request)


def figure_subjects(question: str, count: int, request: FigureRequest) -> list[str]:
    """Extract whole subjects, not just a word that happens to match a ticker."""
    if count > 1:
        question = re.sub(r",(?!\s*(?:Inc|Corp|Ltd|Co|plc)\b)", " vs ", question, flags=re.I)
        question = question.replace("&", " _and_ ")
    text = _financial_terms(_figure_words(question))
    if not count or (count == 1 and re.search(r"\b(?:compare|vs|versus|against|between)\b", text)):
        raise FigureUnavailable("We couldn’t match both companies. Try using their US tickers.")
    remaining = _YEAR.sub(" ", _TRAILING.sub(" ", _METRIC.sub(" ", text, count=1)), count=1)
    if request.key == "revenue_growth":
        remaining = _YOY.sub(" ", remaining)
        remaining = re.sub(r"\b(?:percent|percentage)\b", " ", remaining)
    if request.period == "quarterly":
        remaining = re.sub(r"\bquarter(?:ly)?\b", " ", remaining, count=1)
    parts = re.split(r"\b(?:vs|versus|against|and|with)\b", remaining) if count > 1 else [remaining]
    subjects = [subject.casefold() for part in parts if (subject := _subject(part.replace("_and_", "and"), _FILLER))]
    if len(subjects) != count:
        raise FigureUnavailable("We couldn’t match each company. Try using their US tickers.")
    return subjects


def direct_figure(question: str, companies: list[ResearchIdeaCompany]) -> bool:
    """A metric mentioned in a longer event question isn't a direct lookup."""
    request = figure_request(question)
    if not request:
        return False
    try:
        subjects = _subjects(question, companies, request)
    except FigureUnavailable:
        return False
    return all(any(_current_name(subject, company) for company in companies) for subject in subjects)


async def _check_scope(question: str, companies: list[ResearchIdeaCompany], request: FigureRequest, history: IssuerNames):
    if request.subjects:
        text = _without_issuers(question, request.subjects)
        if len(request.subjects) != len(companies) or (
            len(companies) == 1 and re.search(r"\b(?:compare|between)\b", text)
        ):
            raise FigureUnavailable(_SCOPE_ERROR)
        _check_requested_metric(_bound_period(text, request), request.key, len(companies))
        subjects = list(request.subjects)
    else:
        subjects = _subjects(question, companies, request)

    # Resolve unambiguous current names and listings first, regardless of model
    # order. Reserve SEC history lookups for the remaining complete names.
    unmatched = list(companies)
    historical = []
    for subject in subjects:
        # The copied span may include a grammatical possessive. Prefer
        # literal names (the apostrophe can be part of a registered brand).
        matches = [c for c in unmatched if _current_name(subject, c)]
        if not matches and re.search(r"['’]s$", subject):
            matches = [c for c in unmatched if _current_name(subject[:-2], c)]
        if len(matches) > 1:
            raise FigureUnavailable("We couldn’t tell which company you meant. Try using its US ticker.")
        if matches:
            unmatched.remove(matches[0])
        else:
            historical.append(subject)
    for subject in historical:
        verified = await asyncio.gather(*(history.matches(c.ticker, c.cik, c.name, subject) for c in unmatched))
        if not any(verified):
            raise IssuerMismatch("We couldn’t match that figure to a company. Try its full name or US ticker.")
        if sum(verified) > 1:
            raise FigureUnavailable("We couldn’t match that figure to a company. Try its full name or US ticker.")
        company = unmatched.pop(verified.index(True))
        # A former corporate name may still refer to a product or division.
        if not (re.search(r"\b(?:inc|incorporated|corp|corporation|limited|ltd|plc)$", _words(subject))
                or re.search(r"\b(?:company wide|consolidated)\b", _words(question))):
            raise FigureUnavailable(
                f"We couldn’t tell if you meant the whole company. For {company.name}, ask using {company.ticker}."
            )


def _subject(part: str, filler: set[str]) -> str:
    # Preserve words inside names like Bank of America or Procter and Gamble.
    words = part.split()
    while words and words[0] in filler:
        words.pop(0)
    while words and words[-1] in filler:
        words.pop()
    if words and words[-1] in {"de", "nv"}:
        # Jurisdictions in the SEC's legal names can mean geography or an
        # exchange in a user's question. Do not strip them and give a US total.
        raise FigureUnavailable("We couldn’t verify the market you meant. Try the company’s US ticker.")
    return " ".join(words)


def _current_name(subject: str, company: ResearchIdeaCompany) -> bool:
    if re.fullmatch(listing_pattern(company.ticker), subject, re.I):
        return True
    subject = subject.casefold()
    ticker = _listing_token(company.ticker)
    if subject == ticker:
        return True
    name = subject.removesuffix(" " + ticker).removeprefix(ticker + " ")
    if not set(name.split()) - _SUFFIXES - _GENERIC:
        return False
    return current_issuer_name(company.ticker, company.cik, company.name, name)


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


async def filing_idea(question: str, request: FigureRequest, companies: list[ResearchIdeaCompany], *,
                      history: IssuerNames | None = None) -> ResearchIdea:
    if not request.subjects and checked_figure_request(question, request.key) != request:
        raise FigureUnavailable()
    today = datetime.now(timezone.utc).date()
    text = _words(question)
    await _check_scope(question, companies, request, history or IssuerNames())
    year = request.year
    if year is None and request.period == "annual" and re.search(r"\b(?:last|previous) year\b", text):
        year = today.year - 1
    try:
        records = await asyncio.gather(*(get_company_facts(c.ticker) for c in companies))
    except Exception:
        raise FigureUnavailable("We couldn’t reach the SEC filings. Please try again.") from None
    sentences = []
    sources = {}
    measures = set()
    period = {"annual": "fiscal year", "quarterly": "quarter", "ttm": "12 months"}[request.period]
    cards = []
    for company, record in zip(companies, records, strict=True):
        cik = company_cik(record)
        if not cik or (company.cik and cik != company.cik):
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
        if request.key == "revenue_growth" and year and len(_YEAR.findall(text)) == 2:
            prior = {s["period_end"] for s in metric["sources"] if s["period_end"] != end}
            if fiscal_end:
                valid = prior == {_fiscal_end(facts, year - 1, today)}
            else:
                valid = len(prior) == 1 and next(iter(prior)).year == year - 1
            if not valid:
                raise FigureUnavailable()
        # Missing or discontinued reporting must not present an old period as
        # current. Allow a reporting lag after each normal filing interval.
        if not year and (today - end).days > (548 if request.period == "annual" else 183):
            raise FigureUnavailable("We couldn’t find a recent filing for that figure. Try a specific fiscal year.")
        measures.add((metric["label"], metric["definition"]))
        cards.append(company.model_copy(update={
            "role": metric["label"],
            "connection": f"{company.ticker} · {period.capitalize()} ended {end:%d %b %Y}",
            "check": metric["question"],
        }))
        when = "on" if request.key == "current_ratio" else f"for the {period} ended"
        sentences.append(f"{company.ticker}: {metric['label'].lower()} was {_amount(metric['value'], metric['unit'])} "
                         f"{when} {end:%d %b %Y}.")
        for source in metric["sources"]:
            sources[source["url"]] = f"{company.ticker} · Filed {source['filed_at']:%d %b %Y}"
    if len(measures) != 1 or len(sources) > 6:
        raise FigureUnavailable("We couldn’t verify a comparable figure for every company. Try one company at a time.")
    label, definition = measures.pop()
    return ResearchIdea(
        question=question, mode="filing", checked_on=today.isoformat(), companies=cards,
        title=label + " · " + ", ".join(c.ticker for c in companies),
        explanation=" ".join(sentences), counterpoint=definition,
        sources=[{"title": title, "url": url} for url, title in sources.items()],
    )
