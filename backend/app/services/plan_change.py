"""Prove the orientation and comparable windows of multi-series changes."""
import re

from app.services.alert_measurements import Measurement, _span
from app.services.calculation_engine import Plan, validate_shape
from app.services.condition_verification import _MONTH, _QUANTITY, _YEAR, _terms
from app.services.plan_operands import Operand, normalize_numbers, period_key
from app.services.plan_predicate import Predicate


def _require(ok):
    if not ok:
        raise ValueError("Unaligned change series")


def _leaves(step, op):
    _require(step.operation == op and all(ref.startswith("r") for ref in step.inputs))
    return [int(ref[1:]) - 1 for ref in step.inputs]


_MOVEMENT = {"average", "grew", "climbed", "went", "increased", "moved",
             "changed", "declined", "slipped", "jumped", "advanced"}
_SCOPE = re.compile(r"\b(?:on|for|across) (?:the )?(?:that|same|identical)\b")


def _denominator(text):
    parts = re.split(r"\bper\b", text)
    if len(parts) == 1:
        return set()
    _require(len(parts) == 2)
    units = _terms(parts[1]) - _MOVEMENT
    _require(units)
    return units


def _growth(test, predicate, plan, operands, sources):
    # If A must keep up with B, an adverse gap is growth(B) - growth(A).
    # The sign is determined by the rule, never by which ordering breaches.
    definition = predicate.text.removesuffix(predicate.condition).lower()
    sides = re.split(r"\b(?:keep (?:pace|up) with|match|at least as fast as)\b", definition)
    intervals = {"year": "annual", "quarter": "quarterly", "month": "monthly"}
    _require(len(sides) == 2 and predicate.unit == "points" and predicate.kind == "level"
             and predicate.operator in {">", ">="} and predicate.cadence in intervals
             and re.search(r"\b(?:adverse|unfavou?rable|against us|shortfall|deficit)\b", predicate.condition, re.I)
             and all(re.search(r"\bgrow(?:th|s)?\b", side) for side in sides))
    left, right = map(_terms, sides)
    unit = _denominator(sides[0])
    _require(unit == _denominator(sides[1]))
    explicit = shared = 0
    periods = [0] * len(operands)
    _require(len(plan.steps) == 3 and set(plan.steps[-1].inputs) == {"s1", "s2"})
    _require(len(set(sources)) == 2 and len({o.unit for o in operands}) == 1)
    aligned = re.compile(rf"(?:over|during|for|in) (?:the )?same {predicate.cadence}")
    _require(any(aligned.search(s) for s in sources))
    headings = {match[0] for s in sources for match in re.finditer(r"\b(?:annual|quarterly|monthly)\b", s)}
    _require(headings == {intervals[predicate.cadence]})
    for ref, role in zip(plan.steps[-1].inputs, (right - left, left - right)):
        current, prior = _leaves(plan.steps[int(ref[1:]) - 1], "change")
        a, b = operands[current], operands[prior]
        source = sources[current]
        _require(source == sources[prior] and re.search(r"\bfrom\s*$", source[:b.start])
                 and source[b.end:a.start].strip() == "to")
        suffix = source[a.end:].strip(" .")
        _require(not suffix or aligned.fullmatch(suffix))
        _require(not (_YEAR.search(source) or _MONTH.search(source) or
                      re.search(r"\b(?:prior|previous|next|q[1-4]|quarters?|months?|years?|weeks?|days?|different)\b",
                                aligned.sub("", source))))
        heading, *scope = _SCOPE.split(source[:b.start])
        if scope:
            # A bare reference may share a population. A new modifier must
            # not silently narrow that population (e.g. a regional subset).
            _require(len(scope) == 1 and len(_terms(scope[0]) - _MOVEMENT) == 1)
            shared += 1
        reported = _denominator(heading)
        if reported:
            _require(reported == unit)
            explicit += 1
        elif unit:
            _require(scope and re.search(r"\baverage\b", heading))
        names = _terms(heading) - _MOVEMENT
        _require(names & role and names <= left | right and not names & ((left ^ right) - role))
        for i in (current, prior):
            reading = test.readings[i]
            _require(_terms(reading.metric) & role and (not reading.period or
                     (aligned.fullmatch(reading.period.lower()) and any(_span(reading.period, s) for s in sources))))
        periods[current], periods[prior] = 1, 0
    _require(shared in {0, 2} and (not unit or explicit))
    return periods


_DURATION = re.compile(r"\b(?:(\d+)[ -](days?|weeks?|months?)|(day|week|month) (\d+))\b")


def _duration(text):
    matches = _DURATION.findall(normalize_numbers(text))
    _require(len(matches) == 1)
    number, unit, alt_unit, alt_number = matches[0]
    return int(number or alt_number), (unit or alt_unit).rstrip("s")


def _quarter_window(text):
    text = normalize_numbers(text)
    windows = {tuple(range(1, int(n) + 1)) if side == "first" else tuple(range(5 - int(n), 5))
               for side, n in re.findall(r"\b(first|last) ([2-4]) (?:fiscal )?quarters\b", text)}
    for half in re.findall(r"\b(first|second)[ -]half\b", text):
        windows.add((1, 2) if half == "first" else (3, 4))
    _require(len(windows) == 1)
    return windows.pop()


def _cohort(test, predicate, plan, operands, sources):
    # Establish the whole comparison window before treating sub-period counts
    # as addends. A repeated heading only licenses positional alignment when
    # the article explicitly links the two lists in the same order.
    total, prior = plan.steps[-1].inputs
    _require(total.startswith("s") and prior.startswith("r") and predicate.unit == "%"
             and predicate.kind in {"decrease", "increase"} and all(o.unit == "number" for o in operands))
    old = int(prior[1:]) - 1
    previous = sources[old]
    definition = normalize_numbers(predicate.text.lower())
    _require(re.search(r"\b(?:still|remain\w*|retain\w*|surviv\w*)\b", definition)
             and re.search(r"\b(?:still|remain\w*|retain\w*|surviv\w*)\b", previous)
             and re.search(r"\b(?:(?:a|1) year (?:earlier|ago)|(?:last|previous|prior) year)\b",
                           normalize_numbers(previous))
             and re.search(r"\b(?:last|previous|prior) year", definition))
    quarters = _quarter_window(definition)
    _require(quarters == _quarter_window(previous))
    aggregate = plan.steps[int(total[1:]) - 1]
    _require(aggregate.operation == "add" and len(aggregate.inputs) == len(quarters)
             and all(ref.startswith("s") for ref in aggregate.inputs))
    pairs = [_leaves(plan.steps[int(ref[1:]) - 1], "subtract") for ref in aggregate.inputs]
    starts, exits = (sorted(indices, key=lambda i: operands[i].start) for indices in zip(*pairs))
    _require(sorted(pairs) == sorted(map(list, zip(starts, exits))))
    current, removed = sources[starts[0]], sources[exits[0]]
    _require(len(set(sources)) == 3 and all(sources[i] == current for i in starts)
             and all(sources[i] == removed for i in exits))
    _require([period_key(test.readings[i], operands[i], current) for i in starts]
             == [("quarter", q) for q in quarters])
    _require(re.search(r"\brespectively\b", removed) and re.search(r"\b(?:those|these|them|which)\b", removed)
             and re.search(r"\b(?:left|lost|departed|exited|withdrew|dropped out|cancelled|canceled)\b", removed)
             and re.search(r"\b(?:in|within|during|by) (?:the |their )?(?:first )?\d+\b", normalize_numbers(removed)))
    _require(len(list(_QUANTITY.finditer(_DURATION.sub("", normalize_numbers(removed))))) == len(exits))
    _require(_duration(removed) == _duration(definition) == _duration(previous))
    _require(all(0 <= operands[j].value <= operands[i].value for i, j in pairs))
    _require(_span(test.readings[old].period, previous)
             and all(not test.readings[i].period or _span(test.readings[i].period, removed) for i in exits))
    # The shared cohort and its scope must be visible in both reports, not
    # merely in the model's extraction of an otherwise unrelated number.
    first_label = current[operands[starts[0]].end:operands[starts[1]].start]
    old_label = previous[operands[old].end:]
    _require(_terms(first_label) & _terms(old_label))
    _require((_terms(removed[:operands[exits[0]].start]) - {"those", "cohort", "them", "which"})
             <= _terms(first_label))
    scopes = []
    for heading in (previous[:operands[old].start], current[:operands[starts[0]].start]):
        marker = re.search(r"\b(?:same|identical|existing|continuing)\b", heading)
        _require(marker)
        scopes.append(_terms(heading[marker.end():]) - {"had", "saw", "recorded", "show", "identical"})
    _require(scopes[0] == scopes[1] and scopes[0] and scopes[0] <= _terms(definition))
    return [int(i != old) for i in range(len(operands))]


def change_periods(test: Measurement, predicate: Predicate, plan: Plan,
                   operands: list[Operand], facts: dict[str, str]) -> list[int]:
    validate_shape(plan, len(operands))
    _require(predicate.count == 1 and plan.outputs == [f"s{len(plan.steps)}"])
    sources = [facts[r.fact_id].lower() for r in test.readings]
    if plan.steps[-1].operation == "points":
        return _growth(test, predicate, plan, operands, sources)
    _require(plan.steps[-1].operation == "change")
    return _cohort(test, predicate, plan, operands, sources)
