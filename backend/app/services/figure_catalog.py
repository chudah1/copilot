"""Inventory source spans before asking a reader to assign financial roles."""
from calendar import month_abbr, month_name, monthrange
from dataclasses import dataclass, replace
from fractions import Fraction
import re
from unicodedata import category

from app.services.condition_verification import _MONTH, _SCALE, _YEAR
from app.services.currencies import CURRENCY_CODES, CURRENCY_PATTERN, CURRENCY_SYMBOLS, currency_unit
from app.services.plan_operands import _tokens


@dataclass(frozen=True)
class Figure:
    key: str
    start: int
    end: int
    quote: str
    value: Fraction
    unit: str
    column: str | None = None


_DENOMINATORS = {"half": 2, "halves": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5,
                 "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
_PART = re.compile(r"[\s-]+((?:quarter(?=\s+of\b))|" +
                   "|".join(k for k in _DENOMINATORS if k != "quarter") + r")s?\b(?![ -](?:quarter|year|month))", re.I)
_SLASH = re.compile(r"\s*/\s*(\d+)\b")
_MONTHS = {name.lower(): i for names in (month_name, month_abbr) for i, name in enumerate(names) if i}
_MONTH_LABEL = r"\b(?:" + "|".join(_MONTHS) + r")\b"
_COLUMNS = re.compile(rf"({_MONTH_LABEL})\s*/\s*({_MONTH_LABEL})\s*,?\s+respectively\s*:", re.I)
_CELL = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_RANGE = re.compile(rf"({_MONTH_LABEL})\s+(\d{{1,2}})\s*[-–—]\s*(\d{{1,2}})\b", re.I)
_PERCENTILE = re.compile(r"\d{1,3}(?:st|nd|rd|th)\s+percentile\b", re.I)
_DURATION = re.compile(r"\s+\d+[-‑‐](?:second|minute|hour|day|week|month|quarter|year)\b", re.I)
_MINOR = re.compile(r"\s+(?:(?P<euro>euro[ -]?)?cents?|(?P<sterling>penny|pence))\b", re.I)
_CENT_UNITS = {"$", "€", "USD", "AUD", "CAD", "HKD", "NZD", "SGD"}
_REFERENCE = re.compile(r"\[\s*(?:[fcrs]\d+|(?:fact|must|break)\d+)\s*[:\]]", re.I)
_SIGN = re.compile(rf"(?:[+−–—({CURRENCY_SYMBOLS}-]|\b(?i:minus|negative)|\b(?:{CURRENCY_CODES}))\s*$")
_MONEY = re.compile(rf"(?<![\w.])({CURRENCY_PATTERN})\s*")
_EXTRA = re.compile(
    r"\w|[.,]\d|[%‰‱⁄]|\s*/\s*\d|\s+\d|\s+(?:hundreds?|thousands?|millions?|billions?|trillions?|crores?|lakhs?|"
    rf"(?:euro[ -]?)?cents?|penny|pence|per[ -]cent|percent(?:age)?|bps?|basis points?|dollars?|pounds?|"
    rf"euros?|(?-i:{CURRENCY_CODES}))\b", re.I)


def _calendar_ranges(source):
    """Only an inclusive schedule supplies a duration. Its endpoints are never operands."""
    next_day = None
    for match in _RANGE.finditer(source):
        month, first, last = _MONTHS[match[1].lower()], int(match[2]), int(match[3])
        tail = source[match.end():]
        if (not 1 <= first <= last <= monthrange(2000, month)[1] or _EXTRA.match(tail)
                or re.match(r"\s+exclusive\b", tail, re.I)):
            raise ValueError("Invalid date range")
        inclusive = (month, first) == next_day or re.match(r"\s+inclusive\b", tail, re.I)
        next_day = (month, last + 1) if inclusive else None
        yield match, last - first + 1 if inclusive else None


def _read(source: str, currency: str | None, mass: bool, columns, data_start):
    consumed = 0
    ranges = {m.start(2): (m, days) for m, days in _calendar_ranges(source)}
    column = None
    for start, end, value, unit in _tokens(source):
        if start < consumed:  # denominator of a single exact fraction
            continue
        if start in ranges:
            date, days = ranges[start]
            consumed = date.end()
            if days is not None:
                yield date.start(), date.end(), Fraction(days), "day", None
            continue
        literal = source[start:end]
        money = _MONEY.match(literal)
        if (_SIGN.search(source[:start]) or value < 0 or literal.startswith(("+", "-"))
                or (money and (unit != currency_unit(money[1]) or literal.lower().endswith("x")
                               or literal[money.end():].startswith(("+", "-"))))
                or len(re.findall(r"\d", literal)) > 24):
            raise ValueError("Ambiguous source number")
        if literal.isdigit() and value <= 100 and _PERCENTILE.match(source, start):
            continue
        part = _PART.match(source, end)
        slash = _SLASH.match(source, end)
        if columns and start >= data_start and slash and re.match(r"\s+/\s+\d", source[end:]):
            if column or not _CELL.fullmatch(literal):
                raise ValueError("Ambiguous column count or scale")
            yield start, end, value, unit, columns[0]
            column = columns[1]
            continue
        if column and (not _CELL.fullmatch(literal) or part or slash or re.match(r"\s+of\b", source[end:], re.I)):
            raise ValueError("Ambiguous column or fraction")
        if part or slash:
            if unit != "number" or value.denominator != 1 or (slash and not literal.isdigit()):
                raise ValueError("Invalid fraction numerator")
            if slash:
                if len(slash[1]) > 12 or not int(slash[1]):
                    raise ValueError("Invalid fraction denominator")
                denominator, end = int(slash[1]), slash.end()
            else:
                denominator, end = _DENOMINATORS[part[1].lower()], part.end()
            value, unit = value / denominator, "fraction"
        if unit == "number" and (minor := _MINOR.match(source, end)):
            explicit = "€" if minor["euro"] else "£" if minor["sterling"] else None
            if ((explicit and currency and explicit != currency)
                    or (not explicit and currency not in _CENT_UNITS)):
                raise ValueError("Ambiguous minor currency")
            end, value, unit = minor.end(), value / 100, explicit or currency
        weight = mass and unit == "number" and re.match(r"\s+pounds?\s+(?:per|of|to the)\b", source[end:], re.I)
        if end - start > 120 or (_EXTRA.match(source, end) and not weight and not _DURATION.match(source, end)):
            raise ValueError("Incomplete or unsupported quantity")
        consumed = end
        yield start, end, value, unit, column
        column = None
    if column:
        raise ValueError("Missing second column")


def figures(sources: dict[str, str], prefix: str, *, currency: str | None = None) -> dict[str, Figure]:
    """IDs identify occurrences, so duplicate values never imply duplicate citations."""
    if prefix not in ("c", "f") or len(sources) > 64 or sum(map(len, sources.values())) > 12000:
        raise ValueError("Invalid figure catalog")
    result = {}
    mass = any(re.search(r"\bpounds?\s+(?:per|to the)\s+[a-z]", s, re.I) for s in sources.values())
    if currency:
        currency = currency_unit(currency)
    elif prefix == "f":
        units = {currency_unit(m[1]) for s in sources.values() for m in _MONEY.finditer(s)}
        if len(units) == 1:
            currency = units.pop()
    columns = None
    for key, source in sources.items():
        if (len(source) > 4000 or len(source.lower()) != len(source) or _REFERENCE.search(source)
                or re.search(r"(?<!\d)\.\d", source)
                or any(category(ch) == "Sc" and ch not in CURRENCY_SYMBOLS for ch in source)):
            raise ValueError("Invalid figure source")
        data_start = 0
        for heading in _COLUMNS.finditer(source):
            if columns or _MONTHS[heading[1].lower()] == _MONTHS[heading[2].lower()]:
                raise ValueError("Ambiguous period heading")
            columns = heading.groups()
            data_start = heading.end()
        for start, end, value, unit, column in _read(source, currency, mass, columns, data_start):
            if len(result) >= 64:
                raise ValueError("Too many source quantities")
            result[f"{prefix}{len(result) + 1}"] = Figure(key, start, end, source[start:end], value, unit, column)
    return result


def check_revisions(facts, numbers, used):
    """A later correction can invalidate a calculation without repeating its metric."""
    for key, text in facts.items():
        if re.search(r"\b(?:withdrawn|retracted|rescinded|invalidated)\b", text, re.I):
            raise ValueError("Withdrawn evidence")
        if re.search(r"\b(?:correct|revis|restat|supersed)\w*", text, re.I):
            refs = {r for r, f in numbers.items() if f.key == key}
            if not refs or not refs.issubset(used):
                raise ValueError("Unresolved correction")


def masked(sources: dict[str, str], catalog: dict[str, Figure]) -> dict[str, str]:
    """Keep original sentence and occurrence order, never arithmetic or magnitudes."""
    return annotate(sources, catalog, mask_values=True)


def annotate(sources: dict[str, str], catalog: dict[str, Figure], *, mask_values=False) -> dict[str, str]:
    """Mark each occurrence at its source offset without changing the receipt text."""
    output = dict(sources)
    for ref, figure in reversed(catalog.items()):
        source = output.get(figure.key, "")
        if source[figure.start:figure.end] != figure.quote:
            raise ValueError("Source no longer matches catalog")
        label = figure.unit if mask_values else figure.quote
        output[figure.key] = source[:figure.start] + f"[{ref}:{label}]" + source[figure.end:]
    return output


_DENOMINATION = re.compile(r"\s*in\s+([$£€])([a-z]+)\b", re.I)
_OTHER_UNIT = re.compile(
    r"\b(?:in\s+(?:" + "|".join(_SCALE) + r")|thousands?|millions?|billions?|trillions?|dollars?|pounds?|euros?|USD|EUR|GBP|"
    r"percent(?:age)?|bps?|basis points?|except|unless|otherwise|instead|not|or)\b", re.I,
)
_LIST_CELL = r"\[[fc]\d+:number\]"
_LIST_ROW = re.compile(rf"[a-z][a-z'’ -]* {_LIST_CELL}(?:,\s+{_LIST_CELL})+", re.I)


def apply_denominations(catalog: dict[str, Figure], sources: dict[str, str]) -> dict[str, Figure]:
    """Apply a leading currency scale only to complete, labelled lists in that sentence."""
    result = catalog.copy()
    for key, source in sources.items():
        denomination = _DENOMINATION.match(source)
        if not denomination:
            continue
        currency, scale = denomination.groups()
        factor = _SCALE.get(scale.lower())
        remainder = source[denomination.end():]
        heading, sep, _ = remainder.partition(":")
        if (not factor or not sep or not re.fullmatch(r",\s+[a-z][a-z\d ,'’-]*", heading, re.I)
                or _OTHER_UNIT.search(remainder)):
            raise ValueError("Ambiguous list denomination")
        # Mask only cells: the heading may itself contain dates and counts.
        start = source.index(":") + 1
        cells = {ref: f for ref, f in catalog.items() if f.key == key and f.start >= start}
        body = masked({key: source}, cells)[key][start:].strip().removesuffix(".")
        rows = body.split(";")
        if (_MONTH.search(body.lower()) or not all(_LIST_ROW.fullmatch(row.strip()) for row in rows)
                or len({row.count(",") for row in rows}) != 1):
            raise ValueError("Ambiguous denominated rows")
        for ref, cell in cells.items():
            if not re.fullmatch(r"\d+(?:,\d{3})*(?:\.\d+)?", cell.quote) or _YEAR.fullmatch(cell.quote):
                raise ValueError("Expected bare list amounts")
            result[ref] = replace(cell, unit=currency, value=cell.value * factor)
    return result
