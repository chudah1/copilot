"""Bind measurement units to selected, exact source occurrences."""
from calendar import month_abbr, month_name
from fractions import Fraction
import re

from app.services.currencies import CURRENCIES as _CURRENCIES
from app.services.figure_catalog import Figure
from app.services.plan_operands import normalize_numbers
from app.services.quantity_math import Quantity, _dimensions
from app.services.quantity_units import _COUNT, _DURATION, _MASS, _PER, _PHRASE, _unit, source_quantities


_MONTH = r"\b(?:" + "|".join((*month_abbr[1:], *month_name[1:])) + r")\b\.?"
_CALENDAR = re.compile(rf"(?:{_MONTH}|\b(?:q|fy))\s*$", re.I)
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
_CLOCK_SCALE = {"second": 1, "half-minute": 30, "minute": 60, "half-hour": 1800, "hour": 3600}
_HALF = re.compile(r"(?:paid\s+)?half[- ](minute|hour)\b", re.I)
_ENERGY = re.compile(r"(?:(?i:gross|net)\s+)?([kMGT]?Wh)\b")
_TIME = re.compile(r"\b(" + "|".join(sorted(_DURATION)) + r")s?\b", re.I)
_AT_PRICE = re.compile(rf"\s+({_PHRASE})\s+at\s+", re.I)
_ADJUSTMENT = re.compile(rf"\s+{_PHRASE}\s+and\s+", re.I)
_CONTRAST = re.compile(r"\s*,?\s*(?:(?:up|down)\s+from|versus|vs\.?|compared (?:with|to))\s+", re.I)
_SERIES = re.compile(r"\s+(?:in|for|during) the (?:first|second|third|fourth|last)"
                     r"(?: (?:day|week|month|quarter|year|half))?\s*,?\s+(?:and\s+)?", re.I)


def rate_label(limit: Figure, sources: dict[str, str], numerator: str, denominator: str) -> str:
    """Preserve a written 'units a day' basis only when it matches both dimensions."""
    rate = _PER_PERIOD.match(sources[limit.key], limit.end)
    if not rate or _atom(rate[1]) != numerator or rate[2].lower() != denominator:
        raise ValueError("Unverified rate label")
    return f"{rate[1]} per {denominator}"


def shared_unit(figure: Figure, source: str, catalog: dict[str, Figure]) -> str | None:
    """Parallel periods and direct contrasts can omit a unit, never a scale."""
    if figure.unit != "number" or not re.match(r"(?:[,.;]|$|\s+(?:at|in|on|for|during|last|a year)\b)",
                                                source[figure.end:], re.I):
        return None
    previous = [f for f in catalog.values() if f.key == figure.key and f.end < figure.start]
    if not previous or previous[-1].unit != "number":
        return None
    end = figure.start
    for prior in reversed(previous):
        if prior.unit != "number":
            return None
        gap = source[prior.end:end]
        label = _COUNT.match(gap)
        tail = gap[label.end():] if label else gap
        if label and (_CONTRAST.fullmatch(tail) or _SERIES.fullmatch(tail)):
            return label[1]
        if not _SERIES.fullmatch(tail):
            return None
        end = prior.start
    return None


def _division_groups(plan, ids):
    if plan.steps[-1].operation != "divide":
        raise ValueError("Expected a ratio")
    refs = {f"r{i}": {ref} for i, ref in enumerate(ids, 1)}
    for i, step in enumerate(plan.steps, 1):
        refs[f"s{i}"] = set().union(*(refs[r] for r in step.inputs))
    return refs


def check_count_rate(plan, ids, catalog, sources, label):
    """Each side of a pooled rate must count one distinct written population."""
    grouped = _division_groups(plan, ids)
    top, base = (grouped[r] for r in plan.steps[-1].inputs)
    numerator = _unit(label.split(" per ")[0])
    definition = " ".join(s.lower() for k, s in sources.items() if k.startswith("must"))
    if label.startswith("per ") or top & base:
        raise ValueError("Missing or overlapping count populations")
    groups = []
    for refs in (top, base):
        names = set()
        for ref in refs:
            f = catalog[ref]
            name = _COUNT.match(sources[f.key], f.end)
            if not name:
                raise ValueError("Missing count label")
            names.add(_unit(name[1]))
        groups.append(names)
    events, populations = groups
    longest = max(populations, key=len)
    if (events != {numerator} or events & populations
            or not all(name == longest or longest.endswith(" " + name) for name in populations)
            or not re.search(r"\b" + re.escape(longest) + r"s?\b", definition)):
        raise ValueError("Count labels do not match written roles")


def check_count_basis(plan, ids, quantities, catalog, sources, basis):
    """Tie a per-item price to the counted population, not just any scalar divisor."""
    refs = _division_groups(plan, ids)
    denominator = refs[plan.steps[-1].inputs[1]]
    if not all(quantities[r].unit == "number" for r in denominator):
        raise ValueError("Expected a count")
    words = set(basis.lower().split())
    labels = []
    for ref in ids:
        if ref not in denominator:
            continue
        fig = catalog[ref]
        source = sources[fig.key]
        noun = _COUNT.match(source, fig.end) or re.search(
            rf"\b({_PHRASE})\s+(?:total(?:l)?ed|were|stood at|reached)\s+$", source[:fig.start], re.I)
        if not noun:
            noun = re.search(r"\b([a-z-]+) count\b[^,;.\d]*$", source[:fig.start], re.I)
        if noun:
            labels.append(set(_unit(noun[1]).split()))
    # An opening count can anchor unlabelled movements in the same balance,
    # but a bare second divisor cannot borrow its neighbour's population.
    if len(labels) != len(denominator):
        divisor = plan.steps[-1].inputs[1]
        if not divisor.startswith("s"):
            raise ValueError("Missing count population")
        step = plan.steps[int(divisor[1:]) - 1]
        # A subset stated as "of which" is in the parent count's unit.
        # Both readers must subtract that subset from the cited total.
        if step.operation == "subtract" and all(r.startswith("r") for r in step.inputs):
            total, part = (catalog[ids[int(r[1:]) - 1]] for r in step.inputs)
            if total.key == part.key and total.end < part.start:
                gap = sources[total.key][total.end:part.start]
                if (label := _COUNT.match(gap)) and _unit(label[1]) == basis.split()[-1] and re.fullmatch(
                        r"\s*,?\s+of (?:which|those|these)\s+", gap[label.end():], re.I):
                    return
        if (step.operation != "average" or len(step.inputs) != 2 or len(labels) != 1
                or not (refs[step.inputs[0]] & refs[step.inputs[1]])):
            raise ValueError("Unverified count movement")
    if labels and all(words <= label for label in labels):
        return
    # A partition can be described as counts of deliveries rather than
    # items. Require its distinct subgroup labels in the written definition.
    definition = " ".join(v.lower() for k, v in sources.items() if k.startswith("must"))
    # A change of name needs a link in the source, not an inferred synonym.
    # Require a unique count, its written basis, and a cited amount in the
    # immediately following sentence explicitly referring to that group.
    if len(denominator) == len(labels) == 1:
        key = catalog[next(iter(denominator))].key
        following = f"fact{int(key[4:]) + 1}"
        link = re.match(r"^(?:these|those) ([a-z-]+)\s+([a-z]+)\b", sources.get(following, ""), re.I)
        bases = {_unit(m[1]) for m in _PER.finditer(" " + definition)}
        if (link and _unit(link[1]) == basis and len(bases) == 1
                and link[2].lower().endswith("ed")
                and not re.search(r"\b" + re.escape(basis) + r"s?\b", sources[key], re.I)
                and set(next(iter(bases)).split()) == labels[0]
                and sum(f.key == key and f.unit == "number" for f in catalog.values()) == 1
                and any(catalog[r].key == following and catalog[r].unit in _CURRENCIES for r in ids)):
            return
    if len(labels) == len(denominator) > 1:
        common = set.intersection(*labels)
        groups = [label - common for label in labels]
        if (common & words and len({frozenset(group) for group in groups}) == len(groups)
                and all(group and group <= set(re.findall(r"[a-z]+", definition)) for group in groups)):
            return
    raise ValueError("Unverified count population")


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
        elif half := _HALF.fullmatch(rate[1]):
            base = "half-" + half[1].lower()
        elif duration := _TIME.search(rate[1]):
            if len(_TIME.findall(rate[1])) != 1 or re.search(
                    r"\d|\b(?:half|quarter)[ -]", normalize_numbers(rate[1]), re.I):
                raise ValueError("Ambiguous time denominator")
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
    if figure.column and re.match(r"\s+/\s+\d", after):
        return parsed  # The slash separates period columns, not units.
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
                or (re.search(r"\bquarter\s*$", before, re.I) and re.fullmatch("[1-4]", figure.quote))
                or re.fullmatch(r"(?:19|20)\d{2}", figure.quote)):
            raise ValueError("Calendar label is not a measurement")
        if conversion := _CONVERSION.match(after):
            # “shares issued to the sellers” describes an action, not a conversion.
            if conversion[1].lower().endswith("ed") or (
                    parsed != "number" and conversion[1].startswith(parsed + " ")):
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


def paired_basis(first: Figure, second: Figure, source: str) -> str | None:
    """In 'from $x to $y per unit' the final unit governs both quoted prices."""
    if (first.key != second.key or first.unit not in _CURRENCIES or first.unit != second.unit
            or not re.search(r"\bfrom\s+$", source[:first.start], re.I)
            or not re.fullmatch(r"\s+to\s+", source[first.end:second.start], re.I)):
        return None
    tail = source[second.end:]
    rate = _PER.match(tail) or re.match(r"\s+an? ([a-z-]+)\b", tail, re.I)
    if rate and re.match(r"(?:$|[.,;!?]|\s+(?:under|before|after|on|in|for|and|during)\b)", tail[rate.end():], re.I):
        return rate[0]
    return None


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
        elif basis := paired_basis(a, b, text):
            if local[right] == b.unit:
                local[right] = b.unit + "/" + _atom(basis.split()[-1])
            if local[left] not in (a.unit, local[right]):
                raise ValueError("Conflicting rate denominators")
            local[left] = local[right]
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
        scope = re.match(r"\s+(in|at|for|from|by)\b", text[fig.end:], re.I)
        if repeated or (scope and re.search(rf"\b{scope[1]}\b.+\band\s*$", between, re.I)):
            local[ref] = duration


def _rescale(values, limit_id):
    """Convert exact SI denominations and clock units, keeping the written limit's basis."""
    units = [values[limit_id].unit, *(q.unit for q in values.values() if "/" in q.unit),
             *(q.unit for q in values.values())]
    energy = next((name for unit in units for name in unit.split("/") if name in _ENERGY_SCALE), None)
    clocks = {name for unit in units for name in unit.split("/") if name in _CLOCK_SCALE and "-" not in name}
    clock = values[limit_id].unit.split("/")[-1]
    if clock not in _CLOCK_SCALE:
        clock = min(clocks, key=_CLOCK_SCALE.get, default="second")
    for ref, q in values.items():
        parts = q.unit.split("/")
        for i, part in enumerate(parts):
            if part in _ENERGY_SCALE:
                target, scale = energy, Fraction(_ENERGY_SCALE[part], _ENERGY_SCALE[energy])
            elif part in _CLOCK_SCALE:
                target, scale = clock, Fraction(_CLOCK_SCALE[part], _CLOCK_SCALE[clock])
            else:
                continue
            if part == target:
                continue
            parts[i] = target
            unit = "/".join(parts)
            _dimensions(unit)
            q = values[ref] = Quantity(q.value * scale if i == 0 else q.value / scale, unit)


def _price_basis(figures, sources, local, limit_id):
    """Only a corroborated rate can fill an elided denominator."""
    reported = {u for r, u in local.items() if r.startswith("f") and "/" in u}
    for ref, unit in local.items():
        if unit not in _CURRENCIES:
            continue
        fig = figures[ref]
        source = sources[fig.key]
        if ref == limit_id and re.search(r"\b(?:this|that|the same) (?:rate|price|cost|margin|spread|amount)\b",
                                         source[:fig.start], re.I):
            matching = [f for f in figures.values() if f.key.startswith("must")
                        and f.unit == unit and f.value == fig.value]
            if len(matching) == 1:
                definition = matching[0]
                text = sources.get(definition.key, "")
                if text[definition.start:definition.end] != definition.quote:
                    raise ValueError("Unverified written rate")
                basis = _currency_unit(text, definition, unit, False)
                if basis in reported:
                    local[ref] = basis
        elif article := re.match(r"\s+an? ([a-z-]+)(?=\s+(?:before|after|and|for|on)\b|[.,;]|$)",
                                 source[fig.end:], re.I):
            basis = unit + "/" + _unit(article[1])
            if basis in reported:
                local[ref] = basis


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
    for ref, f in selected.items():
        if local[ref] == "number" and (shared := shared_unit(f, sources[f.key], selected)):
            local[ref] = _atom(shared)
        elif local[ref] == "number" and "/" in local[limit_id]:
            # A source can name the numerator of a daily rate without
            # itself quoting a rate. Do not infer one from an unlabelled count.
            noun = _COUNT.match(sources[f.key], f.end)
            if noun and _atom(noun[1]) == local[limit_id].partition("/")[0]:
                local[ref] = _atom(noun[1])
    _price_basis(figures, sources, local, limit_id)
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
    _rescale(values, limit_id)
    return values


def audit_quantities(figures: dict[str, Figure], sources: dict[str, str],
                     refs: set[str], limit_id: str) -> dict[str, Quantity]:
    """Cancel one common duration only across repeated count/current/prior price triples."""
    ids = [r for r in figures if r in refs]
    if limit_id not in figures or figures[limit_id].unit != "%" or len(ids) < 6 or len(ids) % 3:
        return inferred_quantities(figures, sources, refs, limit_id)

    groups = list(zip(ids[::3], ids[1::3], ids[2::3]))
    normalized = sources.copy()
    per_time = re.compile(_RATE.pattern + r"\s*([a-z]+)\b", re.I)
    periods = set()
    for group in groups:
        count, price, prior = (figures[r] for r in group)
        text = sources.get(count.key, "")
        if not (count.key == price.key == prior.key and count.unit == "number" and count.value > 0
                and price.unit == prior.unit and price.unit in _CURRENCIES
                and (item := _PER.match(text, price.end)) and (period := per_time.match(text, item.end()))):
            return inferred_quantities(figures, sources, refs, limit_id)
        noun = re.fullmatch(rf"\s+({_PHRASE}?)\s+(?:now\s+)?(?:costs?|at|priced at|rent for)\s+",
                            text[count.end:price.start], re.I)
        contrast = text[period.end():prior.start]
        if (not noun or _TIME.search(item[1]) or period[1].lower() not in _DURATION
                or _unit(noun[1]) != _unit(item[1])
                or not (_CONTRAST.fullmatch(contrast) or re.fullmatch(r"\s*,?\s*previously\s+", contrast, re.I))):
            raise ValueError("Unverified count or price basis")
        periods.add(period[1].lower())
        # The earlier price may omit the entire basis, never change part of it.
        basis = text[price.end:period.end()]
        suffix = text[prior.end:].strip().rstrip(".!?")
        if suffix and suffix != basis.strip():
            raise ValueError("Different prior price basis")
        # Keep all source offsets intact for the regular citation and dimension checks.
        normalized[count.key] = text[:item.end()] + " " * (prior.start - item.end()) + text[prior.start:prior.end]
    if len(periods) != 1:
        raise ValueError("Mixed price periods")
    values = inferred_quantities(figures, normalized, refs, limit_id)
    for count, price, prior in groups:
        if values[price].unit != figures[price].unit + "/" + values[count].unit:
            raise ValueError("Price does not match count")
        values[prior] = Quantity(values[prior].value, values[price].unit)
    return values
