"""Validate a proposed calculation against source spans and an independently parsed stop."""
from dataclasses import replace
from fractions import Fraction
from calendar import month_name
import re

from app.services.alert_measurements import Extracted, Measurement, _span, extract_measurement
from app.services.calculation_decision import ConditionNotMet, build_receipt
from app.services.calculation_engine import Amount, Plan, Step, execute
from app.services.plan_identity import needs_reconstruction
from app.services.calculation_rules import window_size
from app.services.condition_verification import (
    _ANNUAL, _MONTH, _QUARTER, _QUANTITY, _UNCONFIRMED, _YEAR, _terms, _test,
)
from app.services.plan_operands import _date
from app.services.paired_measurements import resolve_pairs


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


_TIME_MARKER = re.compile(
    r"\b(?:years?|months?|quarters?|q[1-4]|h[12]|previous|prior|earlier|last|next|later|"
    r"annual|monthly|quarterly|period|ytd|half|weeks?|days?|historical|future|"
    r"(?:[1-4]q|q[1-4])(?:fy)?\d*|(?:fy|cy)\s*['’]?\d+)\b"
)
_NOT_ACTUAL = re.compile(r"\b(?:targets?|budget(?:ed)?|plans?|planned|aims?|preliminary|provisional)\b")


def _shared_period(data: Extracted, facts, rule) -> str:
    """Resolve a single level only. A heading proves identity, never ordering or adjacency."""
    test = data.test
    if rule.count != 1 or test.count != 1 or test.kind != "level" or len(test.readings) < 2:
        return ""
    keys = {r.fact_id for r in test.readings}
    if len(keys) > 2:
        return ""
    first = min(keys, key=lambda k: int(k[4:]))
    source = facts[first].lower()
    if len(source) > 4000 or _UNCONFIRMED.search(source) or _NOT_ACTUAL.search(source):
        return ""
    if len(keys) == 1:
        # Do not assign a fictitious calendar index to an undated statement.
        heading = re.match(r"(?:for|during|in|over) the ((?:(?:full|fiscal|calendar|reporting)[ -])?"
                           r"(year|quarter|month))\s*[:,]", source)
        if not heading or heading[2] != test.cadence or rule.year or rule.month or rule.quarter:
            return ""
        after = source[heading.end():]
        if (_TIME_MARKER.search(after) or _YEAR.search(after) or _MONTH.search(after)
                or len(_QUANTITY.findall(after)) != len(test.readings)
                or any(r.period and not _span(r.period, heading[0]) for r in test.readings)):
            return ""
        return heading[1]

    # An amount "for those units" may refer back to the immediately preceding
    # count, but only when that count and its reporting date are unambiguous.
    if len(test.readings) != 2 or test.calculation != "ratio":
        return ""
    second = f"fact{int(first[4:]) + 1}"
    if second not in keys:
        return ""
    previous, following = sorted(test.readings, key=lambda r: r.fact_id != first)
    label = previous.period.strip().lower()
    linked = facts[second].lower()
    if (not _span(label, source) or following.period.strip().lower() not in ("", label)
            or len(linked) > 4000 or _UNCONFIRMED.search(linked) or _NOT_ACTUAL.search(linked)
            or _TIME_MARKER.search(linked) or _YEAR.search(linked) or _MONTH.search(linked)
            or _date(label) != _date(source) or len(_YEAR.findall(source)) > 1):
        return ""
    other = source.replace(label, "", 1)
    if (_TIME_MARKER.search(other) or _YEAR.search(other) or _MONTH.search(other)
            or len(_QUANTITY.findall(other)) != 1 or len(_QUANTITY.findall(linked)) != 1):
        return ""
    # Require the link to modify this amount, not another clause in the sentence.
    value = re.escape(following.quantity.strip().lower())
    metric = re.escape(following.metric.strip().lower())
    link = re.fullmatch(
        rf"(?:{metric} (?:was|were|totalled|totaled|reached) {value}|"
        rf"(?:[\w'-]+ ){{0,8}}(?:reported|recorded|listed|showed) {value} (?:of |in )?{metric})"
        r" (?:for|on|from|across) (?:those|these|the same) ([a-z-]+)"
        r"(?:, excluding [a-z -]+)?[.!]?", linked,
    )
    if not link or not _terms(link[1]) & (_terms(previous.metric.split()[-1]) | {"transaction", "unit"}):
        return ""
    anchor = next(o for r, o in zip(test.readings, data.observations) if r.fact_id == first)
    return label if anchor.unit == "number" and anchor.period is not None else ""


def _amounts(data: Extracted, facts: dict[str, str], shared: str = "") -> list[Amount]:
    amounts = []
    for reading, obs in zip(data.test.readings, data.observations, strict=True):
        source = facts[reading.fact_id]
        _require(obs.actual and (shared or not reading.period or _span(reading.period, source)))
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
    if shared:
        dates = {v.period for v in amounts if v.period is not None}
        _require(len(dates) <= 1)
        if dates:
            amounts = [replace(v, period=next(iter(dates))) for v in amounts]
    return amounts


_RATIO = re.compile(r"\b(?:as a (?:share|percentage|fraction) of|divided by|over|per)\b|/")
_NET = re.compile(r"\b(?:net|less|minus|subtract\w*|exclud\w*|after|without|adjust\w*|deduct\w*|organic)\b")
_NON_ADDITIVE = re.compile(r"\b(?:rates?|ratios?|margins?|balances?|stock|averages?|period.end|year.end)\b")


def planned_measurement(raw, plan: Plan | None, conditions):
    """A net level is derived, not two independent observations of the exit metric."""
    if (plan and isinstance(raw, dict) and raw.get("calculation") == "direct"
            and raw.get("kind") == "level" and needs_reconstruction(plan)):
        # A graph of source operands is not a list of reported levels.
        return {**raw, "calculation": "sum"}
    if (not plan or not isinstance(raw, dict) or raw.get("calculation") != "direct"
            or raw.get("kind") != "level" or raw.get("count") != 1
            or len(plan.steps) != 1 or plan.steps[0].operation != "subtract"
            or set(plan.steps[0].inputs) != {"r1", "r2"} or plan.outputs != ["s1"]):
        return raw
    test = Measurement.model_validate(raw)
    if len(test.readings) != 2:
        return raw
    first, second = (test.readings[int(ref[1:]) - 1].metric for ref in plan.steps[0].inputs)
    if _terms(first) != _terms(second) and all(_terms(test.metric) != _terms(m) for m in (first, second)):
        for definition in conditions.values():
            if any(_span(first, definition[:m.start()]) and _span(second, definition[m.end():])
                   for m in _NET.finditer(definition.lower())):
                return {**raw, "calculation": "change"}
    return raw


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
            _require(values[first].period == values[second].period)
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


def _canonical_window(plan, window, text):
    # Model may choose ordinary addition. Only the written condition can authorize
    # adding across dates. execute() still checks continuity and units.
    if not window or len(plan.outputs) != 1:
        return plan
    aliases = {"add": "rolling_sum", "average": "rolling_average"}
    if (re.search(r"\b(?:average|mean)\b", text)
            and not re.search(r"\b(?:weighted|cumulative|sum|combined|total|aggregate)\b", text)):
        # The written window determines how its individual observations
        # are aggregated. Never add percentages and present them as a mean.
        aliases["add"] = "rolling_average"
    # A simple window has exactly one possible set of inputs. Use the
    # ordered observations; execute and _shape check every period and metric.
    if (len(plan.steps) == 1 and plan.outputs == ["s1"] and plan.steps[0].operation in aliases
            and len(plan.steps[0].inputs) == window):
        return Plan(steps=[Step(operation=aliases[plan.steps[0].operation],
                                inputs=[f"r{i+1}" for i in range(window)])], outputs=["s1"])
    steps = [step.model_copy(update={"operation": aliases[step.operation]})
             if f"s{i}" == plan.outputs[0] and step.operation in aliases else step
             for i, step in enumerate(plan.steps, 1)]
    return plan.model_copy(update={"steps": steps})


def _percentage_outputs(plan, test):
    """A quotient is dimensionless. Only a cited percent target authorizes scaling it."""
    if test.calculation != "ratio" or not re.search(r"%|\bpercent\b", test.threshold, re.I):
        return plan
    steps = [step.model_copy(update={"operation": "percentage"})
             if f"s{i}" in plan.outputs and step.operation == "divide" else step
             for i, step in enumerate(plan.steps, 1)]
    return plan.model_copy(update={"steps": steps})


def bind_shared_rates(data: Extracted, plan: Plan, conditions: dict[str, str], facts: dict[str, str]) -> Extracted:
    """A shared measure can have distinct owners: 'X% for A and Y% for B'.

    Bind both owners before the direct-level check. A pair of percentages
    is never directly comparable with a limit in percentage points.
    """
    test = data.test
    if (data.unit != "points" or test.calculation not in {"direct", "change"} or test.kind == "increase"
            or test.count != 1 or len(test.readings) != 2 or not test.condition_id.startswith("break")
            or len(plan.steps) != 1 or plan.steps[0].operation not in {"points", "subtract"}
            or sorted(plan.steps[0].inputs) != ["r1", "r2"] or plan.outputs != ["s1"]):
        return data
    a, b = test.readings
    if (a.fact_id != b.fact_id or not a.metric or not b.metric or a.period != b.period
            or not all(o.actual and o.unit == "%" for o in data.observations)):
        return data
    stop = conditions[test.condition_id].lower()
    rule = _test(stop, stop=True)
    definitions = [v.lower() for k, v in conditions.items() if k.startswith("must")]
    if (len(definitions) != 1 or not rule or rule.unit != "points" or rule.direction != -1
            or rule.threshold != data.limit or rule.op not in {">", ">="}
            or re.search(r"\b(?:not|never|unless|except|and|or)\b", stop)):
        return data
    source = facts[a.fact_id]
    if source.lower().find(a.quantity.lower()) > source.lower().find(b.quantity.lower()):
        a, b = b, a
    match = re.search(re.escape(a.quantity) + r"\s+for\s+([^,;.]+?)\s+and\s+" + re.escape(b.quantity)
                      + r"\s+for\s+(?:its |the )?([^,;.]+)[.]?$", source, re.I)
    if (not match or not _span(a.metric, source[:match.start()]) or not _span(match[2], definitions[0])
            or b.metric.lower() not in {a.metric.lower(), match[2].lower()}):
        return data
    if not re.search(r"(?<!\w)" + re.escape(match[1].lower()) + r"\s+(?:trails?|lags?|underperforms?)\b", stop):
        return data
    readings = [r.model_copy(update={"metric": match[1] if r is a else match[2]}) for r in test.readings]
    return replace(data, test=test.model_copy(update={"readings": readings, "kind": "decrease",
                                                     "operator": rule.op, "calculation": "change"}))


def _shortfall_order(plan, data, stop, links):
    """Resolve issuer vs benchmark from the exit and signed source labels, never the larger number."""
    if not (len(plan.steps) == 1 and plan.steps[0].operation in {"points", "subtract"} and data.unit == "points"
            and data.test.kind == "decrease" and len(data.test.readings) == 2 and len(links) == 1):
        return plan
    cue = re.search(r"\b(?:trails?|lags?|behind|underperforms?)\b", stop, re.I)
    if not cue:
        return plan
    subjects = [_terms(r.metric) for r in data.test.readings]
    for i in (0, 1):
        issuer, reference = subjects[i], subjects[1-i]
        if (not issuer or not issuer <= _terms(stop[:cue.start()]) or not reference <= _terms(links[0])
                or not reference & _terms(stop[cue.end():])):
            continue
        # A named firm alone doesn't say which measure was compared.
        metric = _terms(links[0]) - reference - {"within", "track", "beat", "its"}
        _require(metric and metric <= _terms(data.observations[i].clause))
        refs = [f"r{i+1}", f"r{2-i}"]
        _require(sorted(plan.steps[0].inputs) == sorted(refs))
        return plan.model_copy(update={"steps": [plan.steps[0].model_copy(update={"operation": "points", "inputs": refs})]})
    return plan


def _exit_rule(data, conditions, compiled):
    """Bind a cited target to one explicit, equivalent break. Never infer the exit limit."""
    test = data.test
    if test.condition_id.startswith("break"):
        return test.condition_id
    inverse = {">": "<=", ">=": "<", "<": ">=", "<=": ">"}
    target = compiled.get(test.condition_id)
    _require(target and test.operator in (target.op, inverse.get(target.op)) and target.threshold == data.limit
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
        if test.operator != target.op:
            # Accept an explicitly cited exit operator only for the same metric,
            # reporting window and limit. Never flip a target on its own.
            if (rule.year, rule.month, rule.quarter, rule.period, rule.count, rule.direction) != (
                    target.year, target.month, target.quarter, target.period, target.count, target.direction):
                continue
            if not (rule.metric - {"exit", "earn", "sell", "leave", "close"}) <= target.metric:
                continue
        if not (rule.metric & target.metric or
                re.search(r"\b(?:that|this|same)\s+(?:net\s+)?(?:measure|metric|basis|rate|share|ratio)\b", text, re.I)):
            continue
        matches.append(key)
    _require(len(matches) == 1)
    return matches[0]


def _canonical_change(plan: Plan, test: Measurement) -> Plan:
    """Fold an expanded signed change only when the divisor is its prior value."""
    n = len(plan.steps)
    if test.kind not in {"increase", "decrease"} or n < 2 or plan.outputs != [f"s{n}"]:
        return plan
    difference, ratio = plan.steps[-2:]
    if (difference.operation != "subtract" or ratio.operation != "percentage"
            or len(difference.inputs) != 2):
        return plan
    current, prior = difference.inputs[::(-1 if test.kind == "decrease" else 1)]
    if ratio.inputs != [f"s{n-1}", prior] or {prior, current} & {f"s{n}", f"s{n-1}"}:
        return plan
    return Plan(steps=[*plan.steps[:-2], Step(operation="change", inputs=[current, prior])],
                outputs=[f"s{n-1}"])


def verify_plan(plan: Plan, measurement: dict | Extracted, *, conditions: dict[str, str],
                facts: dict[str, str], compiled=None) -> dict:
    from app.services.plan_proof import uses_composition, verify_composition

    test = measurement.test if isinstance(measurement, Extracted) else Measurement.model_validate(measurement)
    plan = _canonical_change(_percentage_outputs(plan, test), test)
    for key, stop in conditions.items():
        if key.startswith("break") and (_QUANTITY.search(stop) or test.condition_id == key) and re.search(
                r"\b(?:never|unless|except|only if|provided that|review|reassess|reconsider|warning|"
                r"not(?! less| more)|and(?! (?:I|we|my|our)\b))\b|n['’]t\b",
                stop, re.I):
            raise ValueError("Unproven qualification on numerical exit")
    if uses_composition(test, plan, conditions):
        return verify_composition(test, plan, conditions=conditions, facts=facts)
    data = measurement if isinstance(measurement, Extracted) else None
    try:
        if data is None:
            data = extract_measurement(measurement, conditions=conditions, facts=facts)
        return _verify_standard(plan, data, conditions, facts, compiled)
    except ConditionNotMet:
        raise
    except ValueError:
        # A numerical result alone never proves the roles. An alternative
        # proof must independently ground both the inputs and the exit.
        if not plan.steps:
            raise
        test = data.test if data else Measurement.model_validate(measurement)
        if test.cadence == "quarter" and len(test.readings) == 4 and (
                test.count == 2 or (test.count == 1 and plan.steps[-1].operation == "points")):
            # Two rows can share one heading. Check them together even if
            # an isolated cell had no extractable metric of its own.
            receipt = resolve_pairs(test.model_dump(), _percentage_outputs(plan, test), conditions=conditions, facts=facts)
            if receipt is not None:
                return receipt
        if data is not None and plan.steps[-1].operation == "percentage":
            from app.services.ratio_grounding import resolve_ratio
            receipt = resolve_ratio(data, plan, conditions=conditions, facts=facts)
        elif plan.steps[-1].operation in {"change", "points"}:
            from app.services.change_grounding import resolve_change
            receipt = resolve_change(data or measurement, plan, conditions=conditions, facts=facts)
        else:
            raise
        if receipt is None:
            raise
        return receipt


def _verify_standard(plan: Plan, data: Extracted, conditions, facts, compiled) -> dict:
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
    shared = _shared_period(data, facts, rule)
    amounts = _amounts(data, facts, shared)
    window = window_size(rule, stop)
    plan = _canonical_window(plan, window, text)
    plan = _shortfall_order(plan, data, stop, links)
    values = execute(plan, amounts)
    _require(shared or all(v.period is not None for v in amounts))
    _require(test.count in {rule.count, 1 if window else rule.count})
    _require(len(plan.outputs) == (1 if window else rule.count))
    _require(bool(window) == any(s.operation.startswith("rolling_") for s in plan.steps))
    _shape(plan, data, values, text, window)
    for ref in plan.outputs:
        value = values[ref]
        if window:
            _require(ref.startswith("s") and plan.steps[int(ref[1:]) - 1].operation.startswith("rolling_"))
        if test.kind != "level":
            _require(ref.startswith("s") and plan.steps[int(ref[1:]) - 1].operation in {"change", "points"})
        _require(value.unit == rule.unit)
        if rule.year or rule.month or rule.quarter:
            _require(all((not rule.year or rule.year in (shared or o.clause)) and
                         (not rule.month or rule.month in (shared or o.clause)) and
                         (not rule.quarter or (v.period and (v.period - 1) % 4 + 1 == rule.quarter))
                         for o, v in zip(data.observations, amounts, strict=True)))
    threshold = _QUANTITY.search(test.threshold.lower())
    _require(threshold)
    return build_receipt(plan, amounts, readings=test.readings, facts=facts, condition=stop,
                         threshold=test.threshold[slice(*threshold.span())].strip(),
                         operator=rule.op, limit=rule.threshold, unit=data.unit, kind=test.kind)
