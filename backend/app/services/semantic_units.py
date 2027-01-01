"""Bind a reader's unit declarations to selected, exact source occurrences."""
from calendar import month_abbr, month_name
import re

from app.services.figure_catalog import Figure
from app.services.quantity_math import Quantity, _dimensions
from app.services.quantity_units import _COUNT, _MASS, _PHRASE, _unit, source_quantities


_CURRENCIES = {"$", "£", "€"}
_MONTH = r"\b(?:" + "|".join((*month_abbr[1:], *month_name[1:])) + r")\b\.?"
_CALENDAR = re.compile(rf"(?:{_MONTH}|\b(?:quarter|q|fy))\s*$", re.I)
_DATE = re.compile(rf"\s+{_MONTH}", re.I)
_ANNUAL = re.compile(r"\b(?:annual(?:ly)?(?! (?:report|meeting))|yearly|(?:twelve|12)[ -]months?)\b", re.I)
_PERIOD = re.compile(r"\s+(?:(?:a|an|each|every)\s+)(day|week|month|year|hour|minute|second)\b", re.I)
_PER_PERIOD = re.compile(rf"\s+({_PHRASE}?)" + _PERIOD.pattern, re.I)
_CONVERSION = re.compile(rf"\s+({_PHRASE})\s+to the\s+({_PHRASE})", re.I)
_RATE = re.compile(r"\s*(?:/|per\b)", re.I)
_DAYS = re.compile(r"\s+(?:of (?:those|these|the) |(?:[a-z]+[ -]){1,2})days?\b", re.I)
_SAME_BASIS = re.compile(r"\bsame (daily|weekly|monthly|yearly)(?: [a-z]+){0,2} basis\b", re.I)
_PERIOD_NAMES = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}


def _atom(name: str) -> str:
    # Preserve different ton standards and SI prefix case. Qualifiers such as
    # dry/payable describe the population; they do not supply a conversion.
    name = _unit(name)
    plain = re.sub(r"^(?:dry|wet|payable) ", "", name)
    if plain == "metric tonne":
        return "tonne"
    return plain if plain in _MASS else name


def _annual(source: str, figure: Figure) -> bool:
    # A period heading may govern several flows, but not a different sentence
    # or a point-in-time balance. Do not annualise a shorter reported period.
    before = re.split(r"[;.!?]\s+|\b(?:but|whereas)\b", source[:figure.start])[-1]
    after = re.split(r"[,;.!?$£€]|\b(?:and|before|after|against)\b", source[figure.end:])[0]
    local = before + " " + after
    return bool(_ANNUAL.search(local) and not re.search(
        r"\b(?:quarterly|monthly|half.year|as of|on hand|at year.end|balance)\b", local, re.I))


def source_unit(source: str, figure: Figure, declared: str, *, annual_flow: bool) -> str:
    """Complete a bare currency from explicit rate text, never replace a conflicting rate."""
    if figure.unit not in _CURRENCIES or declared != figure.unit:
        return declared
    tail = source[figure.end:]
    if period := _PERIOD.match(tail):
        return declared + "/" + period[1].lower()
    # A full-year reporting window is only a rate when the calculation needs
    # an annual flow. "Annual fees" explicitly states a rate on its own.
    if _annual(source, figure) and (annual_flow or re.match(
            r"\s+(?:(?:in|of|at|for|final|prior|new)\s+){0,3}(?:annual(?:ly)?|yearly)\b", tail, re.I)
            or re.search(r"\b(?:annual|yearly)\s+\w+\s+(?:were|was|of|at)\s*$", source[:figure.start], re.I)):
        return declared + "/year"
    return declared


def _local_unit(figure: Figure, source: str, parsed: str, declared: str) -> str:
    """Additional local forms not encoded by the basic per-unit parser."""
    before, after = source[:figure.start], source[figure.end:]
    if "/" not in parsed and _RATE.match(after):
        raise ValueError("Unresolved rate")
    if figure.unit in {"%", "points", "fraction"}:
        if _PERIOD.match(after) or ("/" in figure.quote and re.search(r"\b(?:as of|dated|ended)\s*$", before, re.I)):
            raise ValueError("Ambiguous ratio or date")
        return parsed
    if figure.unit == "number":
        if (_CALENDAR.search(before) or _DATE.match(after)
                or re.fullmatch(r"(?:19|20)\d{2}", figure.quote)):
            raise ValueError("Calendar label is not a measurement")
        if conversion := _CONVERSION.match(after):
            return _atom(conversion[1]) + "/" + _atom(conversion[2])
        if rate := _PER_PERIOD.match(after):
            return _atom(rate[1]) + "/" + rate[2].lower()
        if parsed == "number":
            count = _COUNT.match(after)
            if count:
                atom = _atom(count[1].replace("-", " "))
                if (atom == declared and atom not in {"number", "fraction"}) or atom in _MASS:
                    return atom
            if _DAYS.match(after):
                return "day"
    if figure.unit in _CURRENCIES and parsed == figure.unit:
        if period := _PERIOD.match(after):
            return parsed + "/" + period[1].lower()
        if declared == parsed + "/year" and _annual(source, figure):
            return declared
    return "/".join(_atom(name) for name in parsed.split("/"))


def _shared_basis(selected, sources, local):
    """Inherit units for 'volume at price' pairs only on an explicit common basis."""
    pairs = set()
    entries = list(selected.items())
    for (left, a), (right, b) in zip(entries, entries[1:]):
        if a.key != b.key or not (left.startswith("f") and right.startswith("f")):
            continue
        first, second = local[left], local[right]
        if (a.unit in _CURRENCIES and b.unit == "number" and "/" in first
                and "/" in second and first.split("/")[1] == second.split("/")[0]):
            pairs.add((second, first))
        if len(pairs) != 1 or a.unit != "number" or b.unit not in _CURRENCIES:
            continue
        text = sources[a.key]
        remaining = re.split(r"[;!?]|\.(?!\d)", text[b.end:], maxsplit=1)[0]
        if (first != "number" or second != b.unit or not re.fullmatch(r"\s+at\s+", text[a.end:b.start], re.I)
                or not (basis := _SAME_BASIS.search(remaining))):
            continue
        duration = _PERIOD_NAMES[basis[1].lower()]
        expected_volume, expected_price = next(iter(pairs))
        if expected_volume.endswith("/" + duration) and expected_price.startswith(b.unit + "/"):
            local[left], local[right] = expected_volume, expected_price


def check_units(figures: dict[str, Figure], sources: dict[str, str], units: dict[str, str],
                limit_id: str) -> dict[str, Quantity]:
    """Return verified quantities only; no magnitudes or conversions come from the reader."""
    if limit_id not in units or not units.keys() <= figures.keys():
        raise ValueError("Unknown unit binding")
    selected = {ref: f for ref, f in figures.items() if ref in units}
    if len({f.unit for f in selected.values()} & _CURRENCIES) > 1:
        raise ValueError("Mixed currencies")
    parsed = source_quantities(sources, selected)
    local = {ref: _local_unit(f, sources[f.key], parsed[ref].unit, units[ref])
             for ref, f in selected.items()}
    _shared_basis(selected, sources, local)
    result = {}
    for ref, figure in selected.items():
        declared = units[ref]
        unit, value = local[ref], figure.value
        if figure.unit == "fraction":
            unit = "%" if ref == limit_id and declared == "%" else "number"
            if unit == "%":
                value *= 100
        if declared != unit or ("/" in unit and figure.unit == "number" and value <= 0):
            raise ValueError("Unsupported measurement unit")
        _dimensions(unit)
        result[ref] = Quantity(value, unit)
    return result
