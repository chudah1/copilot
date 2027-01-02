"""Bind a proposed plan's leaves to distinct quantities in the original evidence."""
from calendar import month_name, monthrange
from dataclasses import dataclass
from fractions import Fraction
import re

from app.services.alert_measurements import Measurement, Reading, _span
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _NAMED_QUARTER, _QUANTITY, _SOURCE_QUANTITY, _UNCONFIRMED, _YEAR, _quarter_number, _value,
)


_SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUES = {**dict(zip(_SMALL, range(20))), **dict(zip(_TENS, range(20, 100, 10)))}
_DIGIT = "|".join(_SMALL[1:10])
_PAIR = rf"(?:(?:{'|'.join(_TENS)})(?:[ -](?:{_DIGIT}))?|{'|'.join(_SMALL)})"
_WORDS = re.compile(
    rf"\b(?:half a(?= (?:thousand|million|billion|trillion)\b)|(?:{_DIGIT}) hundred(?: (?:and )?{_PAIR})?|{_PAIR})\b",
    re.I,
)


def _digits(match: re.Match) -> str:
    words = match[0].lower().replace("-", " ").split()
    if words[0] == "half":
        return "0.5"
    value = 0
    for word in words:
        value = value * 100 if word == "hundred" else value + _VALUES.get(word, 0)
    return str(value)


def normalize_numbers(text: str) -> str:
    """Normalize English cardinal numbers; leave ordinals and relative dates intact."""
    return _WORDS.sub(_digits, text)


@dataclass(frozen=True)
class Operand:
    value: Fraction
    unit: str
    clause: str
    start: int
    end: int


_PRICE_LINK = r"\b(?:each|apiece|per unit)\s+(?:on|for|across)\b"
_CUT = re.compile(r";|,(?!\d)|\b(?:and|but|while|whereas|versus|against(?=\s+[$£€\d]))\b", re.I)
_RATE = re.compile(r"\s+cents?\s+(?:of\s+(?:each|every)|per)\s+dollar\b", re.I)
_SERIES = re.compile(r"(?:\s*(?:then|to|from|by|at|on|of|for|in|during|q[1-4]|the|same|each)\b)*\s*", re.I)
_HALF = re.compile(r"\b(?:h([12])|([12])h|(first|second)[ -]half)\b")
_MONTH_NUM = {name.lower(): i for i, name in enumerate(month_name) if i}


def _tokens(source: str):
    # Keep source coordinates even for written numbers. Padding before the
    # digits lets the existing scale parser consume e.g. "half a million".
    starts = {}

    def pad(match):
        digits = _digits(match)
        starts[match.end() - len(digits)] = match.start()
        return digits.rjust(len(match[0]))

    normalized = _WORDS.sub(pad, source)
    for match in _SOURCE_QUANTITY.finditer(normalized):
        start = match.start() if match["currency"] else starts.get(match.start("number"), match.start("number"))
        end = match.end()
        value, unit = _value(match)
        if rate := _RATE.match(source, end):
            if unit != "number" or match["unit"]:
                raise ValueError("Ambiguous rate")
            end, unit = rate.end(), "%"
        yield start, end, Fraction(value), unit


def _locate(source, quote):
    matches = list(re.finditer(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", source, re.I))
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous quantity")
    start, end = matches[0].span()
    if (re.search(r"(?:[-+−£$€(]|\bminus|\bnegative)\s*$", source[:start], re.I)
            or re.match(r"\w|%|[.,]\d", source[end:])):
        raise ValueError("Truncated quantity")
    for left, right, value, unit in _tokens(source):
        if left == start and right <= end:
            tail = source[right:end].strip()
            if next(_tokens(tail), None) and not re.match(_PRICE_LINK, tail, re.I):
                raise ValueError("Ambiguous quantity")
            if re.match(r"\s+(?:thousands?|millions?|billions?|trillions?|cents?|percent|bps?)\b",
                        source[right:], re.I):
                raise ValueError("Unsupported quantity unit")
            return left, right, value, unit
    raise ValueError("Not a complete source quantity")


def _time_continuation(previous, trailing, metric, *, duration=False):
    """A bare second amount can inherit a metric over complementary parts of a year."""
    previous = normalize_numbers(previous.lower())
    first = re.search(r"\bfor the first (\d+) (months?|quarters?)\s*$", previous)
    rest = re.fullmatch(r"for the remaining (\d+)(?: (months?|quarters?))?",
                        normalize_numbers(trailing.lower().strip(" .")))
    if not first or not rest or not _ANNUAL.search(previous.replace("fiscal-year", "fiscal year")):
        return False
    unit = first[2].rstrip("s")
    size = 12 if unit == "month" else 4
    return (0 < int(first[1]) < size and int(first[1]) + int(rest[1]) == size
            and (not rest[2] or rest[2].rstrip("s") == unit)
            and len(list(_QUANTITY.finditer(previous[:first.start()]))) == 1
            and (metric.lower().rstrip("s") == unit if duration else
                 _span(normalize_numbers(metric), previous[:first.start()])))


def _clause(source, start, end, metric, *, independent=False):
    # Separate competing metrics, but allow a bare continuation of a series to
    # inherit its heading. Never assign a number across a new subject.
    left = _CUT.split(source[:start])
    right = _CUT.split(source[end:], maxsplit=1)[0]
    local = (left[-1] + source[start:end] + right).strip()
    leading = re.split(_PRICE_LINK, left[-1], flags=re.I)[-1]
    trailing = re.split(_PRICE_LINK, right, maxsplit=1, flags=re.I)[0]
    # A row label may be separated from its units by a colon and the value.
    plain = " ".join((leading.rstrip().removesuffix(":") + " " + trailing).split())
    label = metric.replace(source[start:end], "").strip()
    if independent:
        # The cited quantity may interrupt the noun phrase ("x% of the ...").
        joined = leading.rstrip() + " " + re.sub(r"^\s*of\s+", "", trailing).strip()
        if _span(label, joined):
            return local
        if len(left) > 1 and not left[-1].strip() and _time_continuation(left[-2], trailing, label):
            return local
        if len(left) > 1 and re.fullmatch(r"\s*[^\s]+(?: (?:thousand|million|billion|trillion))? for the remaining\s+",
                                          left[-1], re.I):
            amount, _, _ = left[-1].strip().lower().partition(" for the remaining")
            if (_QUANTITY.fullmatch(amount) and _time_continuation(
                    left[-2], local[len(amount):], label, duration=True)):
                return local
        if (len(left) > 1 and re.fullmatch(r"\s*(?:closed|ended|finished) (?:at|with)\s*", left[-1], re.I)
                and not trailing.strip(". ") and _span(label, left[-2])):
            return local
    if not metric or not (_span(metric, leading + source[start:end] + trailing) or _span(metric, plain)):
        suffix = trailing.strip(" .")
        if (not label or len(left) < 2 or not _SERIES.fullmatch(left[-1])
                or not _span(label, re.split(_PRICE_LINK, left[-2], flags=re.I)[0])
                or (suffix and not (_date(suffix.lower()) or _YEAR.search(suffix)))):
            raise ValueError("Quantity does not belong to the cited metric")
    return local


def require_reported(source: str) -> None:
    reported = re.sub(r"\b(?:in|for|during|through|of)\s+may\b", "", source.lower())
    reported = re.sub(r"\b(?:groups|cohorts) do not overlap\b", "", reported)
    if (_UNCONFIRMED.search(reported)
            or re.search(r"\b(?:preliminary|projected|provisional|forecast\w*)\b", reported)):
        raise ValueError("Expected a reported source quantity")


def locate_operand(reading: Reading, source: str, *, independent=False) -> Operand:
    """Locate one complete cited quantity without inferring its accounting status."""
    quote = reading.quantity.strip()
    if not source or len(source) > 4000 or not quote or len(quote) > 120 or len(reading.metric) > 200:
        raise ValueError("Expected a reported source quantity")
    start, end, value, unit = _locate(source, quote)
    clause = _clause(source, start, end, reading.metric, independent=independent)
    return Operand(value, unit, clause, start, end)


def bind_operands(test: Measurement, facts: dict[str, str], *, independent=False) -> list[Operand]:
    """Match source spans only. Cadence, roles and comparisons are checked separately."""
    if not 1 <= len(test.readings) <= 32:
        raise ValueError("Invalid number of operands")
    result, used = [], set()
    for reading in test.readings:
        source = facts.get(reading.fact_id, "")
        if reading.status != "actual":
            raise ValueError("Expected a reported source quantity")
        require_reported(source)
        op = locate_operand(reading, source, independent=independent)
        if (source, op.start) in used:
            raise ValueError("Repeated source quantity")
        used.add((source, op.start))
        result.append(op)
    return result


def _date(text: str) -> tuple[str, int] | None:
    """Parse a single period, without borrowing an adjacent observation's date."""
    labels = {("quarter", _quarter_number(m[0])) for m in _NAMED_QUARTER.finditer(text)}
    for half in _HALF.finditer(text):
        labels.add(("half", int(half[1] or half[2] or (1 if half[3] == "first" else 2))))
    for month in _MONTH.finditer(text):
        n = _MONTH_NUM[month[0]]
        rest = text[month.end():]
        day = re.match(r"\s+(\d{1,2})\b", rest)
        if day or re.match(r"[ -]quarter\b", rest):
            if n % 3 or (day and int(day[1]) != monthrange(2000, n)[1]):
                labels.add(("day", 0))
            else:
                labels.add(("quarter", n // 3))
        else:
            labels.add(("month", n))
    if len(labels) > 1:
        raise ValueError("Conflicting reporting periods")
    return next(iter(labels), None)


def period_key(reading: Reading, operand: Operand, source: str) -> tuple[str, int] | None:
    """Local dates win. Inherit an unambiguous heading; never trust an array index."""
    label, local, source = reading.period.lower(), operand.clause.lower(), source.lower()
    if label and not _span(label, source):
        raise ValueError("Uncited date")
    period = _date(local) or _date(source)
    if _date(label) not in (None, period):
        raise ValueError("Date belongs to another observation")
    years = set(_YEAR.findall(local)) or set(_YEAR.findall(source))
    if len(years) > 1 or not set(_YEAR.findall(label)) <= years:
        raise ValueError("Conflicting reporting years")
    year = int(next(iter(years), 0))
    if not period:
        return ("year", year) if year else None
    kind, index = period
    if kind == "day":
        return None
    return kind, year * {"half": 2, "quarter": 4, "month": 12}[kind] + index
