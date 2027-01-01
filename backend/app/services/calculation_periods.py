"""Bind an arithmetic plan's reporting windows to evidence, never its input order."""
import re

from app.services.alert_measurements import Measurement, _span
from app.services.calculation_engine import Plan
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _NAMED_QUARTER, _QUARTER, _YEAR, _quarter_number, _terms,
)
from app.services.plan_change import _DURATION, _duration, _quarter_window
from app.services.plan_operands import Operand, _HALF, _date, normalize_numbers, period_key
from app.services.plan_predicate import Predicate
from app.services.plan_windows import _OTHER, _PRIOR, _YOY, _quarter, comparison_periods


def _require(ok):
    if not ok:
        raise ValueError("Unproven calculation window")


def _check_coverage(plan, periods, *, comparison=False):
    """A comparison must isolate the two sides; a sum must cover each period once."""
    window = set(periods)
    coverage = {f"r{i}": {period} for i, period in enumerate(periods, 1)}
    for i, step in enumerate(plan.steps, 1):
        _require(step.inputs and all(ref in coverage for ref in step.inputs))
        inputs = [coverage[ref] for ref in step.inputs]
        combined = set.union(*inputs)
        if comparison and i == len(plan.steps):
            _require(inputs == [{1}, {0}])
        elif any(d != combined for d in inputs):
            _require(not comparison and step.operation == "add" and combined == window and
                     all(len(d) == 1 for d in inputs) and len(inputs) == len(window))
        coverage[f"s{i}"] = combined
    _require(all(coverage.get(ref) == window for ref in plan.outputs))


def _aggregate(test, operands, facts, plan, kind, expected):
    dates = [period_key(r, op, facts[r.fact_id].lower()) for r, op in zip(test.readings, operands, strict=True)]
    _require(all(d and d[0] == kind for d in dates))
    size = 4 if kind == "quarter" else 2
    year = (dates[0][1] - 1) // size
    _require({d[1] for d in dates} == {year * size + q for q in expected})
    _check_coverage(plan, [d[1] for d in dates])
    return [year or None] * len(dates)


def _relative_year(test, operands, facts, source):
    """Split an explicitly contrasted pair before binding the numbers on either side."""
    rest = _PRIOR.sub("", _NAMED_QUARTER.sub("", source))
    _require(not _MONTH.search(source) and not _OTHER.search(re.sub(r"\bthe quarter\b", "", rest)))
    periods = []
    named_current = False
    for reading, op in zip(test.readings, operands, strict=True):
        text = facts[reading.fact_id].lower()
        contrasts = list(re.finditer(r"\b(?:against|versus|compared (?:with|to))\b", text))
        if contrasts:
            _require(len(contrasts) == 1)
            split = contrasts[0]
            before, after = text[:split.start()], text[split.end():]
            _require(_NAMED_QUARTER.search(before) and not _PRIOR.search(before) and _PRIOR.search(after))
            text = before if op.end <= split.start() else after
        else:
            _require(_NAMED_QUARTER.search(text) or re.search(r"\bthe quarter\b", text))
        _require(not reading.period or _span(reading.period, text))
        current = not _PRIOR.search(text)
        if current and _NAMED_QUARTER.search(text):
            named_current = True
        periods.append(int(current))
    _require(named_current)
    return periods


def _annual_change(test, rule, operands, facts, source):
    definition = rule.text.lower()
    _require(rule.cadence == "quarter" and rule.unit == "%" and _YOY.search(definition))
    quarters = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(source + " " + definition)}
    _require(len(quarters) == 1 and _NAMED_QUARTER.search(source))
    if _PRIOR.search(source):
        _require(not _YEAR.search(source))
        return _relative_year(test, operands, facts, source)
    dates = []
    for r in test.readings:
        fact = facts[r.fact_id].lower()
        date = _quarter(fact)
        _require(not r.period or (_span(r.period, fact) and _quarter(r.period.lower()) == date))
        dates.append(date)
    previous, current = sorted(set(dates))
    _require(previous[0] == current[0] and current[1] - previous[1] == 1
             and _quarter_number(definition) in (None, current[0]))
    return [int(d == current) for d in dates]


def _named_population(definition, source):
    # One named population can head the entire report. An adjustment
    # assigned to another population invalidates that scope even if uncited.
    names = {m[0] for m in re.finditer(r"\b([\w-]+) (?:batch|cohort|pool|vintage)\b", source)
             if m[1] not in {"the", "this", "that", "same", "its"}}
    if names:
        _require(len(names) == 1 and _span(next(iter(names)), definition))
    return bool(names)


def _durations(text):
    return {_duration(m[0]) for m in _DURATION.finditer(normalize_numbers(text))}


def _single_window(definition, source, cadence):
    # Only the complete aggregates above can satisfy a multi-period definition.
    if (cadence == "year" and re.search(r"\b(?:fiscal|calendar) year[ -]end\b", definition)
            and re.search(r"\bfull[ -]year\b", source)
            and not re.search(r"\b(?:calendar year|fiscal year)\b", source)):
        # At the annual close the trailing annual flow is the just-reported
        # full year. A numbered window, or a different calendar, needs proof.
        definition = re.sub(r"\btrailing (?=[a-z])", "", normalize_numbers(definition))
    _require(not _HALF.search(definition) and not re.search(
        r"\b(?:quarters|years|periods|rolling|trailing|(?:[2-9]|\d{2,})[ -](?:year|quarter|month)s?)\b",
        normalize_numbers(definition)))
    _require(not _ANNUAL.search(definition) or cadence == "year")
    _require(not _QUARTER.search(definition) or cadence == "quarter")
    _require(not re.search(r"\b(?:monthly|each month|per month)\b", definition) or cadence == "month")
    _require(set(_YEAR.findall(definition)) <= set(_YEAR.findall(source)))
    date = _date(source)
    _require(date != ("day", 0) and _date(definition) in (None, date))
    annual = _ANNUAL.search(source.replace("fiscal-year", "fiscal year"))
    _require(not (annual and _QUARTER.search(source)))
    if cadence == "year":
        # A calendar year dates a figure; it doesn't establish a full-year basis.
        _require(annual and not re.search(r"\b(?:monthly|month[ -]end\w*|(?:the|this|each) month)\b", source))
    if cadence == "quarter":
        _require(not re.search(r"\b(?:monthly|month of (?:the |this )?quarter)\b", source))


def _pooled_pair(test, definition, facts, source, plan, *, quarters):
    """Explicit group headings bind the following facts up to the next heading."""
    if quarters:
        _require(re.search(r"\b2 (?:latest|most recent) quarters\b", normalize_numbers(definition))
                 and re.search(r"\bconsecutive quarters?\b|\bconsecutive quarterly\b", source))
        heading = r"\b(earlier|latest) quarter\b"
    else:
        _require(re.search(r"\b2 (?:latest |most recent )?(?:\w+ )?cohorts\b", normalize_numbers(definition)))
        _require(re.search(r"\b2 cohorts\b", normalize_numbers(source)) and not _QUARTER.search(source)
                 and re.search(r"\b(?:groups|cohorts) (?:do not overlap|are disjoint)\b", source))
        heading = r"\b(older|newer) (?:one|cohort)\b"
    _require(not (_YEAR.search(source) or _date(source) or _ANNUAL.search(source)))
    _require(all(re.fullmatch(r"fact[1-9]\d*", key) for key in facts))
    by_fact, groups = {}, {}
    current = None
    for key in sorted(facts, key=lambda k: int(k[4:])):
        text = facts[key].lower()
        headings = re.findall(heading, text)
        if headings:
            _require(len(headings) == 1 and headings[0] not in groups)
            current = headings[0]
            groups[current] = []
        if current:
            groups[current].append(text)
            by_fact[key] = current
    _require(len(groups) == 2 and all(r.fact_id in by_fact for r in test.readings))
    scope = {key: " ".join(lines) for key, lines in groups.items()}
    durations = _durations(definition)
    _require(len(durations) <= 1 and all(_durations(text) == durations for text in scope.values()))
    _require(all(not r.period or _span(r.period, scope[by_fact[r.fact_id]]) for r in test.readings))
    periods = [by_fact[r.fact_id] for r in test.readings]
    _require(len(set(periods)) == 2)
    _check_coverage(plan, periods)
    return [None] * len(periods)


def source_periods(test: Measurement, rule: Predicate, operands: list[Operand],
                   facts: dict[str, str], plan: Plan) -> list[int | None]:
    source = " ".join(facts.values()).lower()
    _require(rule.count == 1 and len(operands) == len(test.readings) > 0)
    _require(all(r.fact_id in facts and r.status == "actual" and
                 (not r.period or _span(r.period, source)) for r in test.readings))
    _require(plan.steps and plan.outputs == [f"s{len(plan.steps)}"])
    operation = plan.steps[-1].operation
    if operation in {"points", "change"}:
        _require(rule.kind in {"increase", "decrease"})
        periods = (comparison_periods(rule, test.readings, facts) if operation == "points"
                   else _annual_change(test, rule, operands, facts, source))
        _check_coverage(plan, periods, comparison=True)
        return periods
    # "The other six" can be the remainder of a population, not a second window.
    context = re.sub(r"\bthe other \d+\b(?![ -](?:day|week|month|quarter|year|period|cohort)s?\b)",
                     "", normalize_numbers(source))
    _require(rule.kind == "level" and not re.search(
        r"\b(?:prior|previous|next|last|other|another|partial|ongoing|outstanding|unsettled|interim|"
        r"[ymq]td|(?:year|quarter|month)[ -]to[ -]date|cumulative|rolling)\b", context))
    definition = rule.text.lower().replace("fiscal-year", "fiscal year")
    if re.search(r"\bpool(?:ed|ing)?\b", definition):
        if rule.cadence == "other" and "cohorts" in definition:
            return _pooled_pair(test, definition, facts, source, plan, quarters=False)
        if rule.cadence == "quarter" and "earlier quarter" in source:
            return _pooled_pair(test, definition, facts, source, plan, quarters=True)
    _require(not re.search(r"\bearlier\b", source))
    named = _named_population(definition, source)
    quarters = {_quarter_number(m[0]) for m in _NAMED_QUARTER.finditer(source)}
    if (quarters and _HALF.search(definition)) or (_ANNUAL.search(definition)
                                                  and (quarters or _HALF.search(source))):
        _require(not (quarters and _HALF.search(source)) and len(set(_YEAR.findall(source))) <= 1)
        if quarters:
            expected = _quarter_window(definition) if _HALF.search(definition) else (1, 2, 3, 4)
            _require(quarters == set(expected))
            return _aggregate(test, operands, facts, plan, "quarter", expected)
        return _aggregate(test, operands, facts, plan, "half", (1, 2))
    # Check uncited headings as well: two distinct report dates cannot be
    # resolved by selecting only a subset of amounts or shortening a label.
    _single_window(definition, source, rule.cadence)
    periods = {period_key(r, op, source) for r, op in zip(test.readings, operands, strict=True)}
    _require(len(periods) == 1 and len(set(_YEAR.findall(source))) <= 1)
    period = periods.pop()
    if period:
        _require(period[0] == rule.cadence)
    elif rule.cadence == "quarter":
        lengths = set(re.findall(r"\b([1-9]\d*)-day quarter\b", context))
        _require(len(lengths) <= 1 and (lengths or re.search(
            r"\b(?:quarter[ -]end|(?:the|this|latest) quarter|quarter ended)\b", source)))
    elif rule.cadence != "year":
        # A closed event can be the basis instead of a calendar date.
        _require(rule.cadence == "other" and re.search(r"\b(?:closed|settled|completed|final)\b", source))
        terms = _terms(definition)
        scopes = [_terms(r.period.lower()) - {"acros", "during", "throughout"} for r in test.readings if r.period]
        _require(all(scope and scope <= terms for scope in scopes))
        _require(named or (len(scopes) == len(test.readings) and set.intersection(terms, *scopes)))
    return [period[1] if period else None] * len(operands)
