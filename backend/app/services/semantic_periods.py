"""Resolve repeated exit tests from the written count and explicit report headings."""
from calendar import month_abbr, month_name, monthrange
import re

from app.services.alert_measurements import _period, _span
from app.services.calculation_engine import Plan
from app.services.calculation_rules import WrittenExit
from app.services.condition_verification import (
    _ANNUAL, _BEFORE, _MONTH as _MONTH_NAME, _MULTIPLE_RESULTS, _NAMED_QUARTER,
    _QUANTITY, _QUARTER as _QUARTERLY, _YEAR, _quarter_number,
)
from app.services.plan_operands import normalize_numbers, require_reported
from app.services.figure_catalog import Figure, _COLUMNS
from app.services.plan_windows import _YOY


_RUN = r"consecutive|successive|straight|adjacent|back[ -]to[ -]back|in a row|running"
_WINDOW = re.compile(
    rf"(?<![\w.])(\d+) (?:(?:{_RUN}|reported|completed|fiscal|calendar) ){{0,3}}"
    rf"(quarters|halves|months|years|periods|reports|cohorts)\b(?: (?:{_RUN})\b)?"
)
_REPEAT = re.compile(rf"\b(?:{_RUN})\b")
_POOLED = re.compile(r"\b(?:total\w*|averag\w*|combined|together|pooled|aggregate\w*|cumulative|rolling|across)\b")
_HALVES = re.compile(r"\bfirst and second (?:fiscal |calendar )?halves\b", re.I)
_MONTHS = {name.lower(): month_name[i] for names in (month_name, month_abbr)
           for i, name in enumerate(names) if i}
_MONTH = "(?:" + "|".join(_MONTHS) + ")"
_QUARTER = re.compile(
    rf"(?:{_NAMED_QUARTER.pattern}|\b(?P<day>\d{{1,2}}) (?P<month>{_MONTH})\b"
    rf"|\b(?P<us_month>{_MONTH}) (?P<us_day>\d{{1,2}})\b)(?:,? (?P<year>{_YEAR.pattern}))?", re.I,
)
_RELATIVE = re.compile(r"\b(this|current|last|prior|previous|preceding) (?:fiscal |calendar )?(quarter|month|year)\b")
_NAMED_PERIOD = re.compile(rf"\b(this|current|last|prior|previous|preceding) ({_MONTH})(?: quarter)?\b")
_MONTH_QUARTER = re.compile(rf"\b(?:(last|prior|previous|preceding) )?({_MONTH}) quarter\b")
_DATED_YEAR = re.compile(rf"\b(?:in|for|during|year|fy|q[1-4])\s+({_YEAR.pattern})")
_CUTOFF = re.compile(
    rf"\b(?:(?P<day>\d{{1,2}}) (?P<month>{_MONTH})|(?P<us_month>{_MONTH})(?: (?P<us_day>\d{{1,2}}),?)?)"
    rf" (?P<year>{_YEAR.pattern})"
)
_SEPARATOR = re.compile(r"[,;](?!\d)|\b(?:and|but|while|whereas|versus|vs)\b")


def _paired_halves(event: str) -> bool:
    if len(_HALVES.findall(event)) != 1 or len(set(_YEAR.findall(event))) > 1:
        return False
    # A shared heading alone could also describe a single annual total.
    figures = list(_QUANTITY.finditer(event))
    return any(re.fullmatch(r"\s*(?:and|&|,)\s*", event[a.end():b.start()], re.I)
               for a, b in zip(figures, figures[1:]))


def _quarters(event: str, count: int) -> tuple[str, ...]:
    dates = []
    for match in _QUARTER.finditer(event):
        label = match[0]
        month, day = match["month"] or match["us_month"], match["day"] or match["us_day"]
        canonical = f"{_MONTHS[month.lower()]} {day} {match['year'] or ''}" if month else label
        index = _period(canonical, "quarter")
        if index is None:
            raise ValueError("Not a quarter end")
        dates.append((index, label))
    # Without years, only the report's own contiguous sequence can establish
    # chronology. Never sort undated quarters or silently skip a missing one.
    if len(dates) < count or len({i for i, _ in dates}) != len(dates):
        raise ValueError("Missing or repeated quarter")
    dated = all(i > 4 for i, _ in dates)
    if dated:
        dates.sort()
    elif any(i > 4 for i, _ in dates) or _YEAR.search(event):
        raise ValueError("Ambiguous reporting year")
    for (a, _), (b, _) in zip(dates, dates[1:]):
        if b != (a + 1 if dated else a % 4 + 1):
            raise ValueError("Nonconsecutive quarter ends")
    return tuple(label for _, label in dates[-count:])


def _comparison_window(rule: WrittenExit, text: str) -> None:
    """A comparison's order doesn't establish its frequency or base period."""
    definition = (rule.definition + " " + rule.condition).lower()
    yearly = bool(_YOY.search(definition) or rule.cadence == "year")
    quarterly = bool(_QUARTERLY.search(text))
    if yearly and re.search(r"\b(?:(?:previous|prior|last|preceding) (?:quarter|month)|qoq|mom|"
                            r"(quarter|month)[ -](?:on|over)[ -]\1)\b", text):
        raise ValueError("Wrong comparison window")
    monthly = bool(re.search(r"\b(?:monthly|this month|current month|previous month|prior month|mom)\b", text))
    if ((rule.cadence == "year" and (quarterly or monthly))
            or (rule.cadence == "quarter" and monthly) or (rule.cadence == "month" and quarterly)):
        raise ValueError("Wrong reporting frequency")
    if rule.cadence in {"quarter", "month"} and not yearly and (
            _ANNUAL.search(text) or _YOY.search(text) or re.search(r"\b(?:last|prior|previous) year\b", text)):
        raise ValueError("Wrong comparison window")
    if (yearly or rule.cadence in {"quarter", "month"}) and re.search(
            r"\b(?:over|across|during|in) (?:the )?(?:last |past )?(?:[2-9]|\d{2,3}) (?:years|quarters|months)\b",
            normalize_numbers(text)):
        raise ValueError("Multi-period change does not prove a single-period change")
    years = {int(y) for y in _YEAR.findall(text)}
    if len(years) > 1 and max(years) - min(years) != 1:
        raise ValueError("Non-comparable years")
    quarters = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(text)}
    if yearly and len({_MONTHS[m] for m in re.findall(rf"\b({_MONTH}) quarter\b", text)}) > 1:
        raise ValueError("Different quarter ends in annual comparison")
    if len(quarters) > 1 and (yearly or len(quarters) != 2 or max(quarters) - min(quarters) != 1):
        # A Q4/Q1 transition needs an explicit year boundary or source chronology.
        if yearly or quarters != {1, 4}:
            raise ValueError("Non-comparable quarters")
        _quarters(text, 2)


def _paired_quarter(rule, sources, facts):
    """A bare quarter heading can pair with last year's explicit same quarter."""
    if rule.cadence != "quarter" or not _YOY.search((rule.definition + " " + rule.condition).lower()):
        return None
    headings = []
    for key, sentence in sources.items():
        if not key.startswith("fact"):
            continue
        source = sentence.lower()
        if (_YEAR.search(source) or _RELATIVE.search(source) or _NAMED_QUARTER.search(source)
                or re.search(r"\b(?:next|upcoming|future|earlier|ago|following|this|current)\b", source)):
            return None
        for m in _MONTH_QUARTER.finditer(source):
            headings.append((key, _MONTHS[m[2]], bool(m[1])))
    if (len(headings) == 2 and {h[0] for h in headings} == facts and len(facts) == 2
            and headings[0][1] == headings[1][1] and headings[0][2] != headings[1][2]):
        return next(key for key, _, prior in headings if not prior)
    return None


def _period_roles(source, entries, years, current_quarter):
    """Bind dates locally, whether they precede or follow each observation."""
    markers = [(m.start(), m[1] in {"this", "current"})
               for pattern in (_RELATIVE, _NAMED_PERIOD) for m in pattern.finditer(source)]
    if current_quarter:
        markers.extend((m.start(), _quarter_number(m[0]) == current_quarter)
                       for m in _NAMED_QUARTER.finditer(source))
    for m, year in _reporting_years(source):
        if any(f.start < m.end() and f.end > m.start() for _, f in entries):
            raise ValueError("A reporting year cannot be an operand")
        if len(years) == 2:
            markers.append((m.start(), year == max(years)))
    roles = {role for _, role in markers}
    if len(roles) <= 1:
        return next(iter(roles), None), {}
    # With two periods in one sentence, require a local heading or suffix
    # in every clause. Never infer the assignment from presentation order.
    local = {}
    cuts = [0, *(m.end() for m in _SEPARATOR.finditer(source)), len(source)]
    for start, end in zip(cuts, cuts[1:]):
        labels = {role for pos, role in markers if start <= pos < end}
        for ref, figure in entries:
            if start <= figure.start < end:
                if len(labels) != 1:
                    raise ValueError("Ambiguous period for reported figure")
                local[ref] = next(iter(labels))
    return None, local


def _reporting_years(text):
    """A full date can identify a year, but only against the same calendar cutoff."""
    for m in _DATED_YEAR.finditer(text):
        yield m, m[1]
    cutoff = None
    for m in _CUTOFF.finditer(text):
        month = list(month_name).index(_MONTHS[m["month"] or m["us_month"]])
        day = m["day"] or m["us_day"]
        if day is not None:
            day = int(day)
            if not 1 <= day <= monthrange(int(m["year"]), month)[1]:
                raise ValueError("Invalid reporting date")
        if cutoff not in (None, (month, day)):
            raise ValueError("Non-comparable reporting dates")
        cutoff = (month, day)
        yield m, m["year"]


def verify_comparison(plan: Plan, catalog: dict[str, Figure], sources: dict[str, str],
                      rule: WrittenExit | None) -> None:
    """Check the period order against the original report, not just reader agreement."""
    groups = {ref: {ref} for ref in catalog}
    for i, step in enumerate(plan.steps, 1):
        if not all(r in groups for r in step.inputs):
            raise ValueError("Unknown reported figure")
        groups[f"s{i}"] = set().union(*(groups[r] for r in step.inputs))
    current, previous = (groups[r] for r in plan.steps[-1].inputs)
    used = current | previous
    facts = {f.key for r, f in catalog.items() if r in used and r.startswith("f")}
    text = " ".join(s.lower() for key, s in sources.items() if key in facts)
    if rule:
        _comparison_window(rule, text)
    years = {year for _, year in _reporting_years(text)}
    if _CUTOFF.search(text) and len(years) > 1:
        if not rule or not (rule.cadence == "year" or _YOY.search((rule.definition + " " + rule.condition).lower())):
            raise ValueError("Matching calendar cutoffs establish only an annual comparison")
    paired_current = _paired_quarter(rule, sources, facts) if rule else None
    quarters = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(text)}
    current_quarter = None
    if len(quarters) > 1 and len(years) < 2:
        if len(quarters) != 2 or max(quarters) - min(quarters) != 1:
            raise ValueError("Ambiguous quarter order")
        current_quarter = max(quarters)
    # A named heading governs following observations until another heading.
    # A local comparison overrides that heading, never a reader-supplied date.
    last = None
    anchored = set()
    for key, sentence in sources.items():
        if key not in facts:
            continue
        entries = [(r, f) for r, f in catalog.items() if r in used and f.key == key]
        source = sentence.lower()
        heading, local = _period_roles(source, entries, years, current_quarter)
        if key == paired_current and heading is None and not local:
            heading = True
        if heading is not None or local:
            last = heading
        roles = {}
        for (a, left), (b, right) in zip(entries, entries[1:]):
            start, gap = source[:left.start], source[left.end:right.start]
            if re.search(r"\bfrom\s*$", start) and re.fullmatch(r"\s+to\s+", gap):
                roles.update({a: False, b: True})
            elif (re.search(r"\bto\s*$", start) and re.fullmatch(r"\s+from\s+", gap)
                  or re.search(r"\b(?:this|current) (?:year|quarter|month) (?:versus|vs\.?)\s+$", gap)
                  or re.fullmatch(r"\s+(?:versus|vs\.?)\s+", gap)):
                roles.update({a: True, b: False})
        for r, _ in entries:
            if r in roles and r in local and roles[r] != local[r]:
                raise ValueError("Contradictory comparison order")
            role = roles.get(r, local.get(r, last))
            if role is None or r not in (current if role else previous) or r in (previous if role else current):
                raise ValueError("Unproven comparison periods")
            anchored.add(role)
    if len(anchored) != 2:
        raise ValueError("Missing period evidence for a change")


def verify_single_period(written: dict[str, str], facts: dict[str, str]) -> None:
    """A single level cannot borrow operands from another reporting period."""
    condition = " ".join(v for k, v in written.items() if not k.startswith("why")).lower()
    report = " ".join(facts.values()).lower()
    if (_QUARTERLY.search(condition) and not _ANNUAL.search(condition)
            and _ANNUAL.search(report) and not _QUARTERLY.search(report)) or (
            _ANNUAL.search(condition) and not _QUARTERLY.search(condition)
            and _QUARTERLY.search(report) and not _ANNUAL.search(report)):
        raise ValueError("Annual and quarterly results are not interchangeable")
    roles = {(m[1] in {"this", "current"}, m[2]) for m in _RELATIVE.finditer(report)}
    if len(roles) > 1:
        raise ValueError("Conflicting reporting periods")
    years = set(_YEAR.findall(report))
    if len(years) > 1 or not set(_YEAR.findall(condition)) <= years:
        raise ValueError("Conflicting reporting years")
    quarters = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(report)}
    expected = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(condition)}
    if expected and quarters != expected:
        raise ValueError("Different reporting quarter")
    if len(quarters) > 1:
        # A pooled half-year needs both quarters of the same half.
        if not (quarters in ({1, 2}, {3, 4}) and _POOLED.search(condition) and re.search(r"\bhalf\b", condition)):
            raise ValueError("Conflicting reporting quarters")
    months = set(_MONTH_NAME.findall(report))
    if not set(_MONTH_NAME.findall(condition)) <= months:
        raise ValueError("Missing named month")
    if len(months) > 1 and not re.search(r"\b(?:year|annual|half|quarter)\b", condition):
        raise ValueError("Conflicting reporting months")


def required_periods(stop: str, count: int, event: str, *, separate_sources: bool = False) -> tuple[str, ...]:
    """Return chronological labels only for explicitly separate, successive tests."""
    text = normalize_numbers(stop.lower())
    windows = [m for m in _WINDOW.finditer(text) if int(m[1]) > 1]
    if count == 1:
        # A duration threshold (e.g. runway below 18 months) is one result.
        if _MULTIPLE_RESULTS.search(text) or re.search(
                r"\b(?:twice|(?:both|consecutive|successive) (?:quarters|halves))\b", text):
            raise ValueError("Repeated test cannot be reduced to one result")
        for window in windows:
            prefix = text[:window.start()]
            repeated = window[2] in {"quarters", "halves"} or re.search(r"\bfor $", prefix)
            if _REPEAT.search(window[0]) or (repeated and not _BEFORE.search(prefix)):
                raise ValueError("Repeated test cannot be reduced to one result")
        return ()
    if not (2 <= count <= 4 and len(windows) == 1 and int(windows[0][1]) == count
            and _REPEAT.search(windows[0][0]) and not _POOLED.search(text)
            and not re.search(r"\bover (?:the )?$", text[:windows[0].start()])):
        raise ValueError("Expected an explicit run of separate results")
    require_reported(event)
    if (re.search(r"\b(?:combined|together|pooled|aggregated?|cumulativ\w*)\b", event, re.I)
            or (not separate_sources and re.search(r"\bin total\b", event, re.I))):
        raise ValueError("Cannot establish separate reported periods")
    if windows[0][2] == "quarters":
        return _quarters(event, count)
    if windows[0][2] == "months" and count == 2:
        (left, right), = _COLUMNS.findall(event)
        months = list(month_name)
        if months.index(_MONTHS[right.lower()]) != months.index(_MONTHS[left.lower()]) % 12 + 1:
            raise ValueError("Nonconsecutive months")
        return left, right
    if windows[0][2] == "halves" and count == 2 and _paired_halves(event):
        return ("first half", "second half")
    raise ValueError("Unsupported or missing period headings")


def verify_paired_columns(periods: tuple[str, ...], catalog: dict[str, Figure],
                          sources: dict[str, str], columns: list[tuple[str, ...]]) -> None:
    """A paired heading fixes column order; two matching readers cannot swap it."""
    rows = [(r, f) for r, f in catalog.items() if r.startswith("f")]
    monthly = any(f.column for _, f in rows)
    if not monthly and periods != ("first half", "second half"):
        if len(periods) > 1:
            for period, refs in zip(periods, columns, strict=True):
                for ref in refs:
                    if ref.startswith("f"):
                        sentence = sources[catalog[ref].key]
                        if [p for p in periods if _span(p, sentence)] != [period]:
                            raise ValueError("Unproven period for reported figure")
        return
    if len(periods) != 2 or len(columns) != 2:
        raise ValueError("Expected two period columns")
    separator = r"\s*/\s*" if monthly else r"\s*(?:and|&|,)\s*"
    paired = set()
    for (left, a), (right, b) in zip(rows, rows[1:]):
        if a.key != b.key or not re.fullmatch(separator, sources[a.key][a.end:b.start], re.I):
            continue
        if monthly and (a.column, b.column) != periods:
            continue
        if left in paired or a.unit != b.unit:
            raise ValueError("Ambiguous paired series")
        paired.update((left, right))
        if ((left in columns[0]) != (right in columns[1]) or left in columns[1] or right in columns[0]):
            raise ValueError("Mismatched period columns")
    if not all(set(refs) & paired for refs in columns):
        raise ValueError("No paired observations")
    if monthly and any(r.startswith("f") and r not in paired for refs in columns for r in refs):
        raise ValueError("Unlabelled monthly observation")
