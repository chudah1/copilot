"""Validate a proposed calculation against source spans and an independently parsed stop."""
from fractions import Fraction
from calendar import month_name
import re

from app.services.alert_measurements import Extracted, _span, extract_measurement
from app.services.calculation_engine import Amount, Plan, execute
from app.services.calculation_rules import window_size
from app.services.condition_verification import _ANNUAL, _QUARTER, _QUANTITY, _terms, _test
from app.services.monitoring import OPERATORS


def _require(valid):
    if not valid:
        raise ValueError("Calculation does not match cited test")


def _period(reading, obs, cadence):
    if obs.period is not None:
        return obs.period
    # Relative dates share a timeline only with other explicitly relative dates.
    text = reading.period.lower()
    # A quarter-end may be abbreviated to month + year in a series.
    if cadence == "quarter" and (match := re.fullmatch(r"([a-z]+) ((?:19|20)\d{2})", text)):
        for month, name in enumerate(month_name):
            if name.lower() == match[1]:
                return int(match[2]) * 4 + (month + 2) // 3
    if cadence in {"year", "quarter", "month"} and cadence in text:
        if re.search(r"\b(last|previous|prior|preceding)\b", text):
            return -2
        if re.search(r"\b(this|current|just ended|just closed|completed)\b", text):
            return -1
    return None


def _amounts(data: Extracted, facts: dict[str, str]) -> list[Amount]:
    amounts = []
    for reading, obs in zip(data.test.readings, data.observations, strict=True):
        source = facts[reading.fact_id]
        _require(obs.actual and (not reading.period or _span(reading.period, source)))
        _require(not re.search(r"\b(?:forecast\w*|guidance|expected|projected|estimates?)\b", source, re.I))
        _require(len(source) <= 4000 and len(reading.metric) <= 200 and len(reading.quantity) <= 120)
        _require(not re.search(r"\b(?:projected|estimated|preliminary|expected|forecast|guidance)\b",
                               obs.clause, re.I))
        # Never let a model reassign a quote to another metric in a different clause.
        if not reading.metric or not _span(reading.metric, obs.clause):
            _require(not _terms(obs.clause) - _terms(reading.period))
        period = _period(reading, obs, data.test.cadence)
        if data.test.cadence == "year":
            _require(not _QUARTER.search(obs.clause))
        if data.test.cadence == "quarter":
            _require(not _ANNUAL.search(obs.clause) or _QUARTER.search(obs.clause))
        amounts.append(Amount(Fraction(obs.value), obs.unit, period))
    return amounts


_RATIO = re.compile(r"\b(?:as a (?:share|percentage|fraction) of|divided by|over|per)\b|/")
_NET = re.compile(r"\b(?:net|less|minus|subtract\w*|exclud\w*|after|without|adjust\w*|deduct\w*|organic)\b")
_NON_ADDITIVE = re.compile(r"\b(?:rates?|ratios?|margins?|balances?|stock|averages?|period.end|year.end)\b")


def _shape(plan, data, values, text, window):
    """A valid calculation is not enough: require evidence for each operation and its roles."""
    readings = data.test.readings
    words = _terms(text)
    names = {f"r{i}": _terms(r.metric) for i, r in enumerate(readings, 1)}
    for i, r in enumerate(readings, 1):
        if not r.metric:
            previous = [k for k in readings if k.fact_id == r.fact_id and k.metric]
            _require(len(previous) == 1)
            names[f"r{i}"] = _terms(previous[0].metric)
    _require(words & set.union(*names.values()))
    for i, step in enumerate(plan.steps, 1):
        op = step.operation
        first, second = step.inputs[:2]
        a, b = names[first], names[second]
        subjects = [names[ref] for ref in step.inputs]
        common = set.intersection(*subjects)
        if op in {"rolling_sum", "rolling_average"}:
            _require(len(step.inputs) == window and common & words)
            _require(all(subject == common for subject in subjects))
            metric = _terms(data.test.metric) - {"adjacent", "combined", "sum", "rolling", "aggregate",
                                                "simple", "recent", "most", "average", "rate"}
            _require(metric <= common)
            _require(bool(re.search(r"\b(?:average|mean)\b", text)) == (op == "rolling_average"))
            if op == "rolling_sum":
                _require(not _NON_ADDITIVE.search(text))
                _require(not any(re.search(r"\b(?:cumulative|year.to.date|ytd)\b", obs.clause)
                                 for obs in data.observations))
        elif op in {"percentage", "divide"}:
            # The denominator must be the one named *after* the ratio cue.
            metric = _terms(data.test.metric) - {"share", "fraction", "divided", "ratio"}
            _require(metric <= (a | b) or any(
                metric & _terms(clause) and a <= _terms(clause) and b <= _terms(clause)
                for clause in text.split(".")
            ))
            _require(a <= words and b <= words)
            _require(any(_terms(clause[:m.start()]) & (a - b) and _terms(clause[m.end():]) & (b - a)
                         and not (_terms(clause[m.end():]) & (a - b))
                         for clause in re.split(r"[.;]", text) for m in _RATIO.finditer(clause)))
        elif op == "subtract":
            _require(a != b and (a - b) & words)
            _require(any(_terms(text[:m.start()]) & (a - b) and _terms(text[m.end():]) & (b - a)
                         for m in _NET.finditer(text)))
        elif op == "change":
            yoy = re.search(r"\b(?:year[ -](?:over|on)[ -]year|yoy|same .*? last year)\b", text)
            gap = {"quarter": 4, "month": 12}.get(data.test.cadence, 1) if yoy else 1
            _require(common and values[first].period - values[second].period == gap)
            _require(a == b or (first.startswith("s") and b <= a))
            _require(data.test.kind != "level" or re.search(r"\b(?:growth|change)\b", text))
        elif op == "points":
            positive = r"\b(?:exceeds?|above|minus|ahead of|more than)\b"
            negative = r"\b(?:trails?|lags?|behind|underperforms?)\b"
            _require(data.unit == "points" and any(
                _terms(text[:m.start()]) & (a - b) and _terms(text[m.end():]) & (b - a)
                and b <= words and a <= words
                for m in re.finditer(negative if data.test.kind == "decrease" else positive, text)
            ))
        else:
            cue = {"add": r"\b(?:plus|combined|sum)\b", "average": r"\b(?:average|mean)\b",
                   "multiply": r"\b(?:times|multiplied by|product of)\b"}
            _require(re.search(cue[op], text) and all(subject & words for subject in subjects))
        names[f"s{i}"] = set.union(*subjects)


def _canonical_window(plan, window):
    # Model may choose ordinary addition. Only the written condition can authorize
    # adding across dates. execute() still checks continuity and units.
    if not window or len(plan.outputs) != 1:
        return plan
    aliases = {"add": "rolling_sum", "average": "rolling_average"}
    steps = [step.model_copy(update={"operation": aliases[step.operation]})
             if f"s{i}" == plan.outputs[0] and step.operation in aliases else step
             for i, step in enumerate(plan.steps, 1)]
    return plan.model_copy(update={"steps": steps})

def _exit_rule(data, conditions, compiled):
    """Bind a cited target to one explicit, equivalent break. Never infer the exit limit."""
    test = data.test
    if test.condition_id.startswith("break"):
        return test.condition_id
    inverse = {">": "<=", ">=": "<", "<": ">=", "<=": ">"}
    target = compiled.get(test.condition_id)
    _require(target and target.op == test.operator and target.threshold == data.limit
             and target.unit == data.unit and test.condition_id.startswith("must"))
    matches = []
    for key, text in conditions.items():
        rule = compiled.get(key)
        if not key.startswith("break") or not rule or rule.op != inverse.get(target.op):
            continue
        if rule.threshold != target.threshold or rule.unit != target.unit:
            continue
        if rule.period and target.period and rule.period != target.period:
            continue
        if not (rule.metric & target.metric or
                re.search(r"\b(?:that|this|same)\s+(?:net\s+)?(?:measure|metric|basis|rate|share|ratio)\b", text, re.I)):
            continue
        matches.append(key)
    _require(len(matches) == 1)
    return matches[0]


def verify_plan(plan: Plan, measurement: dict | Extracted, *, conditions: dict[str, str],
                facts: dict[str, str], compiled=None) -> dict:
    data = (measurement if isinstance(measurement, Extracted) else
            extract_measurement(measurement, conditions=conditions, facts=facts))
    test = data.test
    if compiled is None:
        compiled = {k: _test(v, stop=k.startswith("break")) for k, v in conditions.items()}
    exit_id = _exit_rule(data, conditions, compiled)
    stop = conditions[exit_id]
    rule = compiled.get(exit_id)
    _require(rule and rule.threshold == data.limit and rule.unit == data.unit)
    _require(exit_id != test.condition_id or rule.op == test.operator)
    _require(not rule.period or rule.period == test.cadence)
    _require(rule.direction == {"increase": 1, "decrease": -1, "level": 0}[test.kind])
    text = stop.lower()
    links = [v for k, v in conditions.items() if k.startswith("must")]
    if exit_id != test.condition_id:
        text = ". ".join(links).lower() + ". " + text
    elif len(links) == 1 and (re.search(r"\b(?:that|this|same|those|its|such)\b", text)
                            or _terms(links[0]) & _terms(stop)):
        text = links[0].lower() + ". " + text
    _require(_terms(test.metric) & _terms(text))
    amounts = _amounts(data, facts)
    window = window_size(rule, stop)
    plan = _canonical_window(plan, window)
    values = execute(plan, amounts)
    _require(all(v.period is not None for v in amounts))
    _require(test.count in {rule.count, 1 if window else rule.count})
    _require(len(plan.outputs) == (1 if window else rule.count))
    _require(bool(window) == any(s.operation.startswith("rolling_") for s in plan.steps))
    _shape(plan, data, values, text, window)
    results = []
    for ref in plan.outputs:
        value = values[ref]
        if window:
            _require(ref.startswith("s") and plan.steps[int(ref[1:]) - 1].operation.startswith("rolling_"))
        if test.kind != "level":
            _require(ref.startswith("s") and plan.steps[int(ref[1:]) - 1].operation in {"change", "points"})
        _require(value.unit == rule.unit)
        if rule.year or rule.month or rule.quarter:
            _require(all((not rule.year or rule.year in o.clause) and
                         (not rule.month or rule.month in o.clause) and
                         (not rule.quarter or (o.period and (o.period - 1) % 4 + 1 == rule.quarter))
                         for o in data.observations))
        signed = -value.value if test.kind == "decrease" else value.value
        _require(OPERATORS[rule.op](signed, Fraction(rule.threshold)))
        results.append(str(Amount(signed, value.unit, value.period).decimal()))
    threshold = _QUANTITY.search(test.threshold.lower())
    _require(threshold)
    return {
        "version": 1, "condition": stop, "threshold": test.threshold[slice(*threshold.span())].strip(),
        "operator": rule.op,
        "unit": data.unit, "kind": test.kind, "results": results,
        "inputs": [{"quote": facts[r.fact_id], "quantity": r.quantity, "metric": r.metric,
                    "period": r.period} for r in test.readings],
        "plan": plan.model_dump(),
    }
