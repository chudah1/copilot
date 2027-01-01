"""Bind measurement units to selected, exact source occurrences."""
from calendar import month_abbr, month_name
from fractions import Fraction
import re

from app.services.figure_catalog import Figure
from app.services.quantity_math import Quantity, _dimensions
from app.services.quantity_units import _COUNT, _DURATION, _MASS, _PER, _PHRASE, _unit, source_quantities


_CURRENCIES = {"$", "£", "€"}
_MONTH = r"\b(?:" + "|".join((*month_abbr[1:], *month_name[1:])) + r")\b\.?"
_CALENDAR = re.compile(rf"(?:{_MONTH}|\b(?:quarter|q|fy))\s*$", re.I)
_DATE = re.compile(rf"\s+{_MONTH}", re.I)
_ANNUAL = re.compile(r"\b(?:annual(?:ly)?(?! (?:report|meeting))|yearly|(?:twelve|12)[ -]months?)\b", re.I)
_PERIOD = re.compile(r"\s+(?:(?:a|an|each|every)\s+)(day|week|month|year|hour|minute|second)\b"
                     r"(?!\s+(?:ago|earlier|later|before|after)\b)", re.I)
_PER_PERIOD = re.compile(rf"\s+({_PHRASE}?)" + _PERIOD.pattern, re.I)
_CONVERSION = re.compile(rf"\s+({_PHRASE})\s+to the\s+({_PHRASE})", re.I)
_RATE = re.compile(r"\s*(?:/|per\b)", re.I)
_DAYS = re.compile(r"\s+(?:of (?:those|these|the) |(?:[a-z]+[ -]){1,2})days?\b", re.I)
_SAME_BASIS = re.compile(r"\bsame (daily|weekly|monthly|yearly)(?: [a-z]+){0,2} basis\b", re.I)
_PERIOD_NAMES = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}
_ENERGY_SCALE = {"Wh": 1, "kWh": 10**3, "MWh": 10**6, "GWh": 10**9, "TWh": 10**12}
_ENERGY = re.compile(r"(?:(?i:gross|net)\s+)?([kMGT]?Wh)\b")
_TIME = re.compile(r"\b(" + "|".join(sorted(_DURATION)) + r")s?\b", re.I)
_AT_PRICE = re.compile(rf"\s+({_PHRASE})\s+at\s+", re.I)
_ADJUSTMENT = re.compile(rf"\s+{_PHRASE}\s+and\s+", re.I)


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


def _currency_unit(source: str, figure: Figure, parsed: str, annual_flow: bool) -> str:
    """Resolve direct rates and named charges with a trailing denominator."""
    tail = source[figure.end:]
    label = _COUNT.match(tail)
    if rate := _PER.match(tail, label.end() if label else 0):
        if (_PER.match(tail, rate.end()) or _PERIOD.search(rate[1])
                or re.match(r"\s+or\b", tail[rate.end():], re.I)):
            raise ValueError("Compound or ambiguous denominator")
        base = _atom(rate[1])
        if energy := _ENERGY.match(rate[1]):
            base = energy[1]  # Preserve the source's case-sensitive SI prefix.
        elif duration := _TIME.search(rate[1]):
            base = duration[1].lower()
        return figure.unit + "/" + base
    if parsed != figure.unit:  # Direct comparison with a previously stated rate.
        return "/".join(_atom(name) for name in parsed.split("/"))
    if period := _PERIOD.match(tail):
        return parsed + "/" + period[1].lower()
    # A full-year reporting window is only a rate when the calculation needs
    # an annual flow. "Annual fees" explicitly states a rate on its own.
    if _annual(source, figure) and (annual_flow or re.match(
            r"\s+(?:(?:in|of|at|for|final|prior|new)\s+){0,3}(?:annual(?:ly)?|yearly)\b", tail, re.I)
            or re.search(r"\b(?:annual|yearly)\s+\w+\s+(?:were|was|of|at)\s*$", source[:figure.start], re.I)):
        return parsed + "/year"
    return parsed


def _local_unit(figure: Figure, source: str, parsed: str, annual_flow: bool) -> str:
    """Additional local forms not encoded by the basic per-unit parser."""
    before, after = source[:figure.start], source[figure.end:]
    if "/" not in parsed and _RATE.match(after):
        raise ValueError("Unresolved rate")
    if figure.unit in _CURRENCIES:
        return _currency_unit(source, figure, parsed, annual_flow)
    if figure.unit in {"%", "points", "fraction"}:
        if _PERIOD.match(after) or ("/" in figure.quote and (
                re.search(r"\b(?:as of|dated|ended|on)\s*$", before, re.I)
                or re.search(r"(?:^|/\s*)0\d", figure.quote))):
            raise ValueError("Ambiguous ratio or date")
        return parsed
    if figure.unit == "number":
        if (_CALENDAR.search(before) or _DATE.match(after)
                or re.fullmatch(r"(?:19|20)\d{2}", figure.quote)):
            raise ValueError("Calendar label is not a measurement")
        if conversion := _CONVERSION.match(after):
            # “shares issued to the sellers” describes an action, not a conversion.
            if conversion[1].lower().endswith("ed"):
                return parsed
            return _atom(conversion[1]) + "/" + _atom(conversion[2])
        if rate := _PER_PERIOD.match(after):
            return _atom(rate[1]) + "/" + rate[2].lower()
        if parsed == "number":
            count = _COUNT.match(after)
            if count:
                atom = _atom(count[1].replace("-", " "))
                if atom in _MASS:
                    return atom
                if (duration := _TIME.search(count[1])) and duration.end() == len(count[1]):
                    return duration[1].lower()
            if _DAYS.match(after):
                return "day"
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


def _parallel_rates(selected, sources, local):
    """Resolve elided rates only for coordinated charges or repeated count/price pairs."""
    groups = {}
    entries = list(selected.items())
    for (left, a), (right, b) in zip(entries, entries[1:]):
        if a.key != b.key or b.unit not in _CURRENCIES or not left.startswith("f"):
            continue
        text = sources[a.key]
        between = text[a.end:b.start]
        if a.unit == "number" and (pair := _AT_PRICE.fullmatch(between)):
            group = _unit(pair[1].split()[-1])
            groups.setdefault(group, []).append(right)
        elif a.unit == b.unit and local[left] == a.unit and _ADJUSTMENT.fullmatch(between):
            # “£x [charge] and £y [charge] per [basis]” shares a trailing modifier.
            label = _COUNT.match(text, b.end)
            if label and _PER.match(text, label.end()):
                local[left] = local[right]

    for group, refs in groups.items():
        rates = {local[r] for r in refs if "/" in local[r]}
        if not rates:
            continue
        for ref in refs:
            fig = selected[ref]
            if local[ref] != fig.unit:
                continue
            if len(rates) != 1:
                raise ValueError("Ambiguous shared price basis")
            rate = next(iter(rates))
            if (rate.split("/")[1] in _DURATION | {group}
                    and re.match(r"\s*(?:$|[.,;!?]|(?:and|plus|with)\b)", sources[fig.key][fig.end:], re.I)):
                local[ref] = rate


def _parallel_durations(selected, sources, local):
    """Carry an explicit duration through parallel clauses, never onto named counts."""
    previous = {}
    for ref, fig in selected.items():
        if fig.unit != "number":
            continue
        if local[ref] in _DURATION:
            previous[fig.key] = fig, local[ref]
            continue
        text = sources[fig.key]
        if local[ref] != "number" or _COUNT.match(text, fig.end):
            continue
        clause = re.split(r"[;!?]|\.(?!\d)", text[:fig.start])[-1]
        if heading := re.match(r"\s*(?:of|among|from) (?:those|these|the) (\w+)\b", clause, re.I):
            name = _unit(heading[1])
            if name in _DURATION:
                local[ref] = name
                continue
        if fig.key not in previous:
            continue
        prior, duration = previous[fig.key]
        between = text[prior.end:fig.start]
        if re.search(r"[;!?]|\.(?!\d)", between) or not re.search(r"\band\b", between, re.I):
            continue
        verb = re.search(r"\b([a-z]+)\s*$", text[:prior.start], re.I)
        repeated = verb and re.search(rf"\b{verb[1]}\s*$", between, re.I)
        scope = re.match(r"\s+(in|at|for|from)\b", text[fig.end:], re.I)
        if repeated or (scope and re.search(rf"\b{scope[1]}\b.+\band\s*$", between, re.I)):
            local[ref] = duration


def _energy_basis(values, limit_id):
    """Use the limit's energy unit, then an explicit price basis, then a reported amount."""
    units = [values[limit_id].unit, *(q.unit for q in values.values() if "/" in q.unit),
             *(q.unit for q in values.values())]
    target = next((name for unit in units for name in unit.split("/") if name in _ENERGY_SCALE), None)
    if not target:
        return
    for ref, q in values.items():
        parts = q.unit.split("/")
        for i, part in enumerate(parts):
            if part in _ENERGY_SCALE and part != target:
                scale = Fraction(_ENERGY_SCALE[part], _ENERGY_SCALE[target])
                parts[i] = target
                unit = "/".join(parts)
                _dimensions(unit)
                values[ref] = Quantity(q.value * scale if i == 0 else q.value / scale, unit)


def inferred_quantities(figures: dict[str, Figure], sources: dict[str, str],
                        refs: set[str], limit_id: str) -> dict[str, Quantity]:
    """Derive exact input and limit quantities from selected source spans only."""
    if limit_id in refs:
        raise ValueError("Limit cannot be an input")
    if limit_id not in figures or not refs <= figures.keys():
        raise ValueError("Unknown unit binding")
    selected = {ref: f for ref, f in figures.items() if ref == limit_id or ref in refs}
    if len({f.unit for f in selected.values()} & _CURRENCIES) > 1:
        raise ValueError("Mixed currencies")
    parsed = source_quantities(sources, selected)
    annual = parsed[limit_id].unit == "year"
    local = {ref: _local_unit(f, sources[f.key], parsed[ref].unit, annual)
             for ref, f in selected.items()}
    _shared_basis(selected, sources, local)
    _parallel_rates(selected, sources, local)
    _parallel_durations(selected, sources, local)
    values = {}
    for ref, figure in selected.items():
        unit, value = local[ref], figure.value
        if figure.unit == "fraction":
            unit = "%" if ref == limit_id else "number"
            if unit == "%":
                value *= 100
        if "/" in unit and figure.unit == "number" and value <= 0:
            raise ValueError("Unsupported measurement unit")
        _dimensions(unit)
        values[ref] = Quantity(value, unit)
    _energy_basis(values, limit_id)
    return values
