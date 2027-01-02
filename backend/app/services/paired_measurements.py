"""Ground adjacent financial rows where a report only names the series once."""
from fractions import Fraction
import re

from app.services.alert_measurements import Measurement, _period, _span
from app.services.calculation_decision import build_receipt
from app.services.calculation_engine import Amount, Plan, Step
from app.services.condition_verification import _COUNT, _QUANTITY, _UNCONFIRMED, _needs_currency_check, _terms, _test, _value


def _require(ok):
    if not ok:
        raise ValueError("Ambiguous paired financial series")


def _single_limit(text: str, *, stop: bool):
    # These series support one recurring threshold, not a dated or compound exit.
    text = re.sub(r"\bexceeds\b", "exceed", text.lower())
    rule = _test(text, stop=stop)
    _require(rule and not (rule.year or rule.quarter or rule.month)
             and not re.search(r"\b(?:not|never|unless)\b|n['’]t\b", text)
             and len(list(_QUANTITY.finditer(_COUNT.sub("", text)))) == 1)
    return rule


def _money(row, readings):
    # Interpret only explicit monetary pairs; don't count dates, footnotes or
    # an analyst's projection as a column of an actuals table.
    _require(len(row) <= 4000 and not _UNCONFIRMED.search(row)
             and not re.search(r"\b(?:projected|preliminary|reversed?|pro forma|guidance)\b", row))
    numbers = [n for n in _QUANTITY.finditer(row) if n["currency"]]
    _require(len(numbers) == 2)
    for n, reading in zip(numbers, readings, strict=True):
        q = reading.quantity.strip().lower()
        match = _QUANTITY.match(q)
        _require(reading.status == "actual" and match and match[0].strip() == n[0].strip()
                 and row[n.start():].lstrip().startswith(q)
                 and (not reading.period or _span(reading.period, row)))
        _require(not re.search(r"[-−+(]\s*$", row[:n.start()]))
    return numbers


def _growth_plan(plan, *, latest_first):
    # Fold only the algebraic identity percentage(current - prior, prior).
    # A repeated reference in any other role is still invalid.
    _require(len(plan.steps) in (3, 4, 5) and plan.outputs == [f"s{len(plan.steps)}"])
    expressions = {f"r{i}": f"r{i}" for i in range(1, 5)}
    used = set()
    for i, step in enumerate(plan.steps, 1):
        _require(len(step.inputs) == 2)
        used.update(step.inputs)
        a, b = (expressions[k] for k in step.inputs)
        value = (step.operation, a, b)
        if step.operation == "percentage" and isinstance(a, tuple) and a[0] == "subtract" and a[2] == b:
            value = ("change", a[1], b)
        expressions[f"s{i}"] = value
    # Validate both YoY rates before ordering their gap by reporting date.
    op, a, b = expressions[plan.outputs[0]]
    _require(used == set(expressions) - set(plan.outputs) and op in {"points", "subtract"}
             and {a, b} == {("change", "r1", "r2"), ("change", "r3", "r4")})
    return Plan(steps=[Step(operation="change", inputs=["r1", "r2"]),
                       Step(operation="change", inputs=["r3", "r4"]),
                       Step(operation="points", inputs=["s1", "s2"] if latest_first else ["s2", "s1"])],
                outputs=["s3"])


def _growth(test, rows, pairs, definition, stop, plan, *, source_order):
    # Only the first row in the *article* can supply a shared heading.
    head, continuation = (0, 1) if source_order else (1, 0)
    metric = test.readings[head * 2].metric.lower()
    _require(test.kind == "decrease" and test.operator == ">" and
             re.search(r"\b(?:that|this|same) growth(?: rate)?\b", stop) and
             re.search(r"\b(?:year[ -](?:on|over)[ -]year|yoy)\b", definition) and
             re.search(r"\b(?:preceding|prior|previous|last) quarter\b", stop) and
             not _QUANTITY.search(definition))
    _require(_span(metric, rows[head][:pairs[head][0].start()]) and _span(metric, definition)
             and all(not r.metric or r.metric.lower() == metric for r in test.readings))
    prefix = rows[continuation][:pairs[continuation][0].start()].strip()
    _require(re.fullmatch(
        r"(?:it |the (?:table|report|filing) )?(?:also )?(?:listed|reported|showed|recorded)", prefix))
    periods = []
    for row, (a, b) in zip(rows, pairs, strict=True):
        first = re.sub(r"\b(?:versus|vs|against|compared (?:to|with))\b[.,\s]*$", "", row[a.end():b.start()])
        _require(first != row[a.end():b.start()])
        for cell in (first, row[b.end():]):
            period = test.readings[len(periods)].period
            index = _period(period, "quarter")
            remaining = cell.replace(period.lower(), "", 1)
            _require(_span(period, cell) and index and not _terms(remaining) and not re.search(r"\d", remaining))
            periods.append(index)
    first, base, second, second_base = periods
    _require(first - base == second - second_base == 4 and abs(first - second) == 1)
    return periods, _growth_plan(plan, latest_first=first > second)


def _levels(test, rows, pairs, definition, stop, rule, plan):
    _require(rule.count == 2 and rule.period == "quarter" and test.kind == "level"
             and re.search(r"\b(?:that|same|this|such) (?:basis|share|ratio|metric|measure)\b", stop))
    a, b = pairs[0]
    first, second = [r.metric.lower() for r in test.readings[:2]]
    _require(_span(first, rows[0][:a.start()]) and _span(second, rows[0][a.end():b.start()]))
    for reading, heading in zip(test.readings[2:], (first, second), strict=True):
        # The old row may cite a shared heading, a column amount or the
        # table's own continuation label. Never publish an invented label.
        label = reading.metric.strip().lower()
        _require(not label or label == heading or _span(label, rows[1]))
    _require(re.search(r"\b(?:respectively|corresponding (?:amounts|figures|values))\b", rows[1]))
    left, right = pairs[1]
    _require(not _terms(rows[1][left.end():right.start()]))
    # "Respectively" carries column labels only if no new segment or basis
    # appears alongside them. Strip cited dates and inspect the entire row.
    continuation = rows[1][:left.start()] + " " + rows[1][right.end():]
    for reading in test.readings[2:]:
        if reading.period:
            continuation = continuation.replace(reading.period.lower(), "")
    _require(not _terms(continuation) - {"respectively", "corresponding", "amount", "figure", "value",
                                         "table", "listed", "showed", "immediately", "preceding", "previous"})
    if rule.unit == "%":
        op = "percentage"
        _require(_span(first, definition) and _span(second, definition)
                 and definition.index(first) < definition.index(second)
                 and re.search(r"(?:%|percent)\s+of\b|\bdivided by\b", definition))
    else:
        op = "subtract"
        split = re.split(r"\b(?:subtracting|minus|less|net of|excluding)\b", definition, maxsplit=1)
        _require(len(split) == 2 and _terms(first) & _terms(split[0]) and _span(second, split[1]))
        # Both per-unit readings must be on precisely the basis the writer specified.
        units = re.findall(r"\bper (\w+)", rows[0])
        _require(len(units) == 2 and units[0] == units[1] and _span("per " + units[0], split[0]))
    _require(plan.outputs == ["s1", "s2"] and plan.steps == [
        Step(operation=op, inputs=["r1", "r2"]), Step(operation=op, inputs=["r3", "r4"])])
    periods = [_period(r.period, "quarter") for r in test.readings]
    if all(p is None for p in periods):
        _require(not any(re.search(r"\b(?:q[1-4]|(?:19|20)\d{2})\b", row) for row in rows)
                 and re.search(r"\b(?:quarterly|this quarter|current quarter)\b", rows[0]) and
                 re.search(r"\b(?:preceding|previous|prior|last) quarter\b", rows[1]))
        return [-1, -1, -2, -2], plan
    _require(all(periods) and periods[0] == periods[1] and periods[2] == periods[3]
             and periods[0] == periods[2] + 1 and periods[::2] == [_period(r, "quarter") for r in rows])
    return periods, plan


def resolve_pairs(raw: dict, plan: Plan, *, conditions: dict[str, str], facts: dict[str, str]) -> dict | None:
    """Only resolve a repeated two-column series anchored to one cited exit."""
    try:
        test = Measurement.model_validate(raw)
        _require(test.cadence == "quarter" and len(test.readings) == 4)
        ids = [r.fact_id for r in test.readings]
        gap = int(ids[2][4:]) - int(ids[0][4:])
        _require(ids[0] == ids[1] and ids[2] == ids[3] and abs(gap) == 1)
        _require(not any(_needs_currency_check(facts[k]) for k in ids[::2]))
        rows = [facts[k].lower() for k in ids[::2]]
        pairs = [_money(rows[i], test.readings[i*2:i*2+2]) for i in range(2)]
        numbers = [n for pair in pairs for n in pair]
        _require(len({_value(n)[1] for n in numbers}) == 1)
        (stop,) = [v for k, v in conditions.items() if k.startswith("break")]
        definition = " ".join(v for k, v in conditions.items() if k.startswith("must")).lower()
        _require(test.condition_id in conditions)
        rule = _single_limit(stop, stop=True)
        # A pronoun is unambiguous only with one cited definition; _growth
        # still proves its metric from the heading and all four dated cells.
        _require(_span(test.metric, definition) or (
            rule.unit == "points" and _span(test.metric, stop)
            and re.fullmatch(r"(?:(?:this|that|same) )?growth(?: rate)?", test.metric, re.I)
            and sum(k.startswith("must") for k in conditions) == 1))
        limit = _QUANTITY.search(test.threshold.lower())
        _require(rule and limit and _value(limit) == (rule.threshold, rule.unit)
                 and _span(test.threshold, stop))
        if rule.unit == "points":
            # A single drop compares two reported rates; neither count is an
            # alternative to proving all four dated operands.
            _require(test.count in (1, 2) and rule.count == 1 and rule.direction == -1
                     and rule.op == ">" and test.condition_id.startswith("break"))
            periods, canonical = _growth(test, rows, pairs, definition, stop.lower(), plan, source_order=gap > 0)
        else:
            _require(test.count == 2 and gap == 1)
            target = _single_limit(definition, stop=False)
            _require(target and target.threshold == rule.threshold and target.unit == rule.unit
                     and target.op == test.operator and test.condition_id.startswith("must")
                     and {">=": "<", "<=": ">", "<": ">=", ">": "<="}.get(target.op) == rule.op)
            periods, canonical = _levels(test, rows, pairs, definition, stop.lower(), rule, plan)
        amounts = [Amount(Fraction(v), unit, p) for (v, unit), p in zip(map(_value, numbers), periods, strict=True)]
        return build_receipt(canonical, amounts, readings=test.readings, facts=facts, condition=stop,
                             operator=rule.op, threshold=limit[0].strip(), limit=rule.threshold,
                             unit=rule.unit, kind=test.kind)
    except (ValueError, KeyError, ArithmeticError):
        return None
