"""Bind a proposed reporting period to the original question, before reading figures."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.idea_figures import FigureRequest


class FigureUnavailable(Exception):
    def __init__(self, message="We couldn’t verify that figure for the requested period in SEC filings."):
        super().__init__(message)


@dataclass(frozen=True)
class PeriodBinding:
    remaining: str
    end: date | None = None


TRAILING = re.compile(r"\b(?:ttm|(?:trailing|last|past) (?:12|twelve) months|(?:last|past) (?:four|4) quarters)\b")
YEAR = re.compile(r"\b(?:fy ?)?((?:19|20)\d{2})\b")
_SHORT_FY = re.compile(r"\b(fy) ?([0-9]{2})\b", re.I)
_TARGET_FIRST = re.compile(r"\b(?:compared (?:with|to)|vs|versus|against|from)$")
_DATED_END = re.compile(
    r"\byear (?:ended|ending) "
    r"((?:[a-z]+ \d{1,2}|\d{1,2} [a-z]+) \d{4}|\d{4} \d{2} \d{2})\b"
)
_UNSUPPORTED_PERIOD = re.compile(
    r"\b(?:q[1-4]|(?:first|second|third|fourth|1st|2nd|3rd|4th) quarter|"
    r"(?:this|next|current) (?:fiscal )?(?:year|quarter)|ytd|year to date|"
    r"(?:this|last|past|next|previous) (?:month|week|day))\b"
)
_ANNUAL = re.compile(r"\b(?:annual|yearly|(?:fiscal|financial|last|previous|full) year)\b")
_PERIOD_ERROR = "We couldn’t match that period. Try the latest quarter or a full fiscal year."


def expand_fy(text: str) -> str:
    # Only expand years explicitly labelled FY; never guess a century for
    # bare numbers. Future years are rejected rather than rolled back to 19xx.
    return _SHORT_FY.sub(r"\g<1>20\g<2>", text)


def check_period(text: str, request: "FigureRequest", *, current_year: int | None = None) -> None:
    if request.year and request.year > (current_year or datetime.now(timezone.utc).year):
        raise FigureUnavailable(
            "We couldn’t verify a result for a future year. Ask for a reported year instead of a forecast."
        )
    remaining = YEAR.sub(" ", TRAILING.sub(" ", text, count=1), count=1)
    if (_UNSUPPORTED_PERIOD.search(remaining) or YEAR.search(remaining) or re.search(r"\b\d+\b", remaining)
            or (request.period != "annual" and (request.year or _ANNUAL.search(text)))
            or (request.period == "ttm" and re.search(r"\bquarter(?:ly)?\b", remaining))
            or (request.year and re.search(r"\b(?:last|previous) (?:fiscal |financial )?year\b", text))):
        raise FigureUnavailable(_PERIOD_ERROR)


def _parse_end(value: str) -> date:
    # _words has already folded punctuation. Reject ambiguous numeric
    # month/day order and impossible dates rather than rounding to a year.
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%Y %m %d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise FigureUnavailable(_PERIOD_ERROR)


def bind_period(text: str, request: "FigureRequest", *, current_year: int | None = None) -> PeriodBinding:
    """Retain every qualifier outside the requested time span for scope checks."""
    text = expand_fy(text)
    end = None
    if request.key == "current_ratio":
        # A balance at the end of a calendar year must be dated Dec 31.
        # The end of a labelled fiscal year is resolved from the filing.
        if calendar := re.search(r"\bat (?:the )?end of ((?:19|20)\d{2})\b", text):
            end = date(int(calendar[1]), 12, 31)
        text = re.sub(r"\bat (?:the )?end of (?=(?:fy ?\d|fiscal |financial year |(?:19|20)\d{2}\b))", "", text)
    if match := _DATED_END.search(text):
        end = _parse_end(match[1])
        if len(YEAR.findall(text)) != 1:
            raise FigureUnavailable(_PERIOD_ERROR)
        # Keep "year ended" so conflicting relative periods remain visible.
        text = text[:match.start(1)] + str(end.year) + text[match.end(1):]
    years = list(YEAR.finditer(text))
    if len(years) == 2 and request.key == "revenue_growth":
        first, second = years
        a, b = int(first[1]), int(second[1])
        join = text[first.end():second.start()].strip()
        # A repeated fiscal label qualifies the endpoint, not the comparison
        # operator. Leave the intervening words in the metric for validation.
        join = re.sub(r" (?:fiscal(?: year)?|financial year)$", "", join)
        if join == "to" and b == a + 1:
            remove = first
        elif a == b + 1 and _TARGET_FIRST.search(join):
            remove = second
        else:
            raise FigureUnavailable(_PERIOD_ERROR)
        text = text[:remove.start()] + text[remove.end():]
    year = YEAR.search(text)
    quarterly = re.search(r"\bquarter(?:ly)?\b", text)
    period = "ttm" if TRAILING.search(text) else "quarterly" if quarterly else "annual"
    if period != request.period or (int(year[1]) if year else None) != request.year:
        raise FigureUnavailable(_PERIOD_ERROR)
    check_period(text, request, current_year=current_year)
    return PeriodBinding(" ".join(YEAR.sub(" ", TRAILING.sub(" ", text)).split()), end)
