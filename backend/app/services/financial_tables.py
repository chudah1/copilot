"""Bind a rectangular, explicitly ordered financial statement to its original text."""
from fractions import Fraction
import re

from app.services.alert_measurements import Measurement, _CURRENCY, _TABLE_UNITS
from app.services.condition_verification import _ANNUAL, _MONTH, _NAMED_QUARTER, _QUANTITY, _SCALE, _YEAR
from app.services.plan_operands import Operand, _HALF, normalize_numbers, require_reported


_ORDER = re.compile(r"\b(?:in (?:this|the(?: following)?) order|column order|columns(?: are| were)?)\b", re.I)
_SEPARATOR = re.compile(r",\s+")
_MIXED = re.compile(r"[$£€%]|\b(?:usd|eur|gbp|dollars?|euros?|pounds?|thousands?|millions?|billions?|percent|"
                    r"per|respectively|pro[ -]?forma|hypothetical|counterfactual|except|excluding|estimate[sd]?|budget(?:ed)?|"
                    r"revers(?:ed?|al)|projections?|illustrati(?:ve|ons?)|withdrawn|superseded|"
                    r"simulated|scenarios?|[a-z]+[- ]to[- ]date|cumulative)\b", re.I)
_FISCAL = re.compile(r"\b(?:fy\s*(?:19|20)\d{2}|first (?:\d+|[a-z]+) months? of (?:[\w -]+ )?year)\b")
_YEAR_LABEL = (r"(?:(?:fy|cy|(?:full )?(?:(?:fiscal|calendar) )?year) ?)?(?:19|20)\d{2}|"
               r"(?:the )?(?:last|prior|previous|that same|same|that|current|new|this) "
               r"(?:full )?(?:(?:fiscal|calendar) )?year")
_PERIOD = re.compile(
    rf"(?:{_YEAR_LABEL})|(?:{_NAMED_QUARTER.pattern}|{_HALF.pattern}|{_MONTH.pattern}|"
    rf"first (?:[1-9]|1[01]) months?)(?: (?:of )?(?:{_YEAR_LABEL}))?"
)
# Units describe all columns only when introduced as a reporting statement.
# Unknown qualifiers aren't stripped away to leave an apparently valid table.
_INTRO = re.compile(
    r"(?:(?:(?:the \w+|(?-i:[A-Z][\w’'.-]*(?: [A-Z][\w’'.-]*){0,4})) )?"
    r"(?:(?:annual |interim |quarterly )?(?:filing|report|accounts|statement) )?"
    r"(?:give|list|report|show|present)s? )?"
    r"(?:the )?(?:following )?(?:reported |actual |financial )?(?:figures|amounts|values|results|data)",
    re.I,
)


def detect_table(facts: dict[str, str]) -> bool:
    """Detect the layout before trusting its heading. A malformed table isn't prose."""
    for source in facts.values():
        if _ORDER.search(source) and ("," in source or _TABLE_UNITS.search(source)):
            return True
        heading, sep, body = source.partition(":")
        if not sep or not _SEPARATOR.search(body):
            continue
        first = _SEPARATOR.split(body, maxsplit=1)[0].strip()
        if _QUANTITY.fullmatch(first) and _period_label(heading.lower()):
            return True
    return False


def _require(ok):
    if not ok:
        raise ValueError("Unproven financial table")


def _period_label(text):
    return any(pattern.search(text) for pattern in (_NAMED_QUARTER, _HALF, _ANNUAL, _MONTH, _YEAR, _FISCAL))


def _columns(header):
    units = list(_TABLE_UNITS.finditer(header))
    markers = list(_ORDER.finditer(header))
    _require(len(units) == len(markers) == 1)
    _require(not _MIXED.search(_TABLE_UNITS.sub("", header)))
    prefix = header[:min(units[0].start(), markers[0].start())].strip()
    _require(not prefix or (not _QUANTITY.search(normalize_numbers(prefix)) and _INTRO.fullmatch(prefix)))
    if units[0].end() <= markers[0].start():
        _require(not header[units[0].end():markers[0].start()].strip(" ,:;"))
    scale, currency = units[0].groups()
    names = header[markers[0].end():].strip().removesuffix(".")
    if units[0].start() > markers[0].start():
        # Units beside an individual column cannot safely qualify the others.
        prefix = "(" + units[0][0] + "):"
        _require(names.startswith(prefix))
        names = names[len(prefix):]
    names = re.sub(r"^\s*[:,]?\s*", "", names)
    columns = [m.strip().casefold() for m in names.split(",")]
    if columns[-1].startswith("and "):
        columns[-1] = columns[-1][4:].strip()
    _require(2 <= len(columns) <= 32 and len(set(columns)) == len(columns))
    _require(all(re.fullmatch(r"[a-z][a-z '’\-]*", c) and len(c) <= 200 for c in columns))
    return columns, _SCALE[scale.lower()], _CURRENCY[currency.lower()]


def _cells(row, columns, scale, unit):
    heading, sep, body = row.partition(":")
    period = heading.strip().lower()
    _require(sep and _PERIOD.fullmatch(normalize_numbers(period.replace("-", " "))))
    body = body.removesuffix(".")
    values = _SEPARATOR.split(body)
    _require(len(values) == len(columns))
    cells = {}
    offset = len(heading) + 1
    for column, value in zip(columns, values, strict=True):
        token = value.strip()
        match = _QUANTITY.fullmatch(token)
        _require(match and not match["unit"] and not match["currency"] and len(token) <= 120)
        start = row.index(token, offset)
        offset = start + len(token)
        cells[column] = Operand(Fraction(token.replace(",", "")) * scale, unit, row, start, offset)
    return period, cells


def bind_table(test: Measurement, facts: dict[str, str],
               observed: dict[str, str]) -> tuple[list[Operand], dict[str, str]]:
    """Bind by row and column, not by magnitude or the order of model readings."""
    _require(2 <= len(test.readings) <= 32 and sum(map(len, facts.values())) <= 12000)
    headers = [(k, s) for k, s in facts.items() if _ORDER.search(s)]
    _require(len(headers) == 1)
    header_id, header = headers[0]
    _require(observed.get(header_id) == header)
    columns, scale, unit = _columns(header)
    cells, quotes, periods = {}, {}, set()
    started = False
    for key, source in facts.items():
        require_reported(source)
        if key == header_id:
            started = True
            continue
        if ":" not in source:
            _require(not (_QUANTITY.search(source) or _MIXED.search(source)))
            continue
        _require(started and observed.get(key) == source and len(header) + 1 + len(source) <= 4000)
        period, row = _cells(source, columns, scale, unit)
        _require(period not in periods)
        periods.add(period)
        quotes[key] = f"{header} {source}"
        for column, cell in row.items():
            cells[key, period, column] = cell

    result = []
    for r in test.readings:
        cell = cells.pop((r.fact_id, r.period.strip().lower(), r.metric.strip().casefold()), None)
        _require(cell and r.status == "actual" and r.quantity.strip() == cell.clause[cell.start:cell.end])
        result.append(cell)
    _require(not cells)
    return result, quotes
