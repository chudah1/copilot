"""Inventory source spans before asking a reader to assign financial roles."""
from dataclasses import dataclass
from fractions import Fraction
import re
from unicodedata import category

from app.services.plan_operands import _tokens


@dataclass(frozen=True)
class Figure:
    key: str
    start: int
    end: int
    quote: str
    value: Fraction
    unit: str


_DENOMINATORS = {"half": 2, "halves": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5,
                 "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
_PART = re.compile(r"[\s-]+((?:quarter(?=\s+of\b))|" +
                   "|".join(k for k in _DENOMINATORS if k != "quarter") + r")s?\b(?![ -](?:quarter|year|month))", re.I)
_SLASH = re.compile(r"\s*/\s*(\d+)\b")
_REFERENCE = re.compile(r"\[\s*(?:[fcrs]\d+|(?:fact|must|break)\d+)\s*[:\]]", re.I)
_SIGN = re.compile(r"(?:[+−–—($£€-]|\b(?:minus|negative|USD|EUR|GBP|JPY|CAD|AUD|INR|CNY))\s*$", re.I)
_EXTRA = re.compile(
    r"\w|[.,]\d|[%‰‱⁄]|\s*/\s*\d|\s+\d|\s+(?:hundreds?|thousands?|millions?|billions?|trillions?|"
    r"cents?|per[ -]cent|percent(?:age)?|bps|basis points?|dollars?|pounds?|euros?|USD|EUR|GBP)\b", re.I)


def _read(source: str, currency: str | None, mass: bool):
    consumed = 0
    for start, end, value, unit in _tokens(source):
        if start < consumed:  # denominator of a single exact fraction
            continue
        literal = source[start:end]
        if (_SIGN.search(source[:start]) or value < 0 or re.match(r"[$£€]?\s*[+-]", literal)
                or (literal.startswith(("$", "£", "€")) and (unit != literal[0] or literal.lower().endswith("x")))
                or len(re.findall(r"\d", literal)) > 24):
            raise ValueError("Ambiguous source number")
        part = _PART.match(source, end)
        slash = _SLASH.match(source, end)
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
        if unit == "number" and currency == "$" and (minor := re.compile(r"\s+cents?\b", re.I).match(source, end)):
            end, value, unit = minor.end(), value / 100, "$"
        weight = mass and unit == "number" and re.match(r"\s+pounds?\s+(?:per|of|to the)\b", source[end:], re.I)
        if end - start > 120 or (_EXTRA.match(source, end) and not weight):
            raise ValueError("Incomplete or unsupported quantity")
        consumed = end
        yield start, end, value, unit


def figures(sources: dict[str, str], prefix: str, *, currency: str | None = None) -> dict[str, Figure]:
    """IDs identify occurrences, so duplicate values never imply duplicate citations."""
    if prefix not in ("c", "f") or len(sources) > 64 or sum(map(len, sources.values())) > 12000:
        raise ValueError("Invalid figure catalog")
    result = {}
    mass = any(re.search(r"\bpounds?\s+(?:per|to the)\s+[a-z]", s, re.I) for s in sources.values())
    for key, source in sources.items():
        if (len(source) > 4000 or len(source.lower()) != len(source) or _REFERENCE.search(source)
                or re.search(r"(?<!\d)\.\d", source)
                or any(category(ch) == "Sc" and ch not in "$£€" for ch in source)):
            raise ValueError("Invalid figure source")
        for start, end, value, unit in _read(source, currency, mass):
            if len(result) >= 64:
                raise ValueError("Too many source quantities")
            result[f"{prefix}{len(result) + 1}"] = Figure(key, start, end, source[start:end], value, unit)
    return result


def masked(sources: dict[str, str], catalog: dict[str, Figure]) -> dict[str, str]:
    """Keep original sentence and occurrence order, never arithmetic or magnitudes."""
    output = dict(sources)
    for ref, figure in reversed(catalog.items()):
        source = output.get(figure.key, "")
        if source[figure.start:figure.end] != figure.quote:
            raise ValueError("Source no longer matches catalog")
        output[figure.key] = source[:figure.start] + f"[{ref}:{figure.unit}]" + source[figure.end:]
    return output
