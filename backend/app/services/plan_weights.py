"""Prove proportional deductions and weights against the source, before doing any arithmetic."""
import re

from app.services.alert_measurements import Measurement, _span
from app.services.currencies import CURRENCIES
from app.services.calculation_engine import Plan
from app.services.condition_verification import _terms
from app.services.plan_operands import Operand, _PRICE_LINK, _date, period_key
from app.services.plan_predicate import Predicate


def _require(ok):
    if not ok:
        raise ValueError("Unverified weight or deduction")


def _deduction(ref, steps):
    _require(ref in steps and steps[ref].operation == "subtract")
    base, product = steps[ref].inputs
    _require(product in steps and steps[product].operation == "multiply" and base in steps[product].inputs)
    return base, next(r for r in steps[product].inputs if r != base)


def _sum(ref, steps):
    _require(ref in steps and steps[ref].operation == "add")
    return steps[ref].inputs


_UNIT = {"ounce": "oz", "kilogram": "kg", "gram": "g", "pound": "lb", "litre": "l", "liter": "l"}


def _units(text):
    return {_UNIT.get(w, w) for w in _terms(text)}


def _adjusted_weight(top, bottom, steps, leaves, facts, text):
    """Dry weight = wet weight less its own moisture fraction, never another row's."""
    num, _, den = text.lower().partition(" per dry ")
    _require(den and re.search(r"\b(?:combined|total|aggregate|across|together)\b", text))
    unit = re.match(r"(?:(?:short|long|metric) )?[a-z]+\b", den)
    _require(unit)
    outputs, inputs = _sum(top, steps), _sum(bottom, steps)
    quantity = {leaves[name][0].fact_id: leaves[name][1] for name in outputs}
    _require(len(quantity) == len(outputs) == len(inputs))
    _require(quantity.keys() == {k for k, s in facts.items() if re.search(r"\d\s+wet\b", s, re.I)})
    # A combined ratio requires all rows to be under the named scope. A
    # matching unit (or a shared word in two site names) is not sufficient.
    headings = [s for k, s in facts.items() if k not in quantity]
    names = re.findall(r"(?<=[a-z] )([A-Z][A-Za-z-]+(?: [A-Z][A-Za-z-]+)*)\b", text)
    _require(all(any(_span(name, h) for h in headings) for name in names))
    scope = re.match(r" of (.+?)(?=\s+(?:across|for|during|in|over)\b|[.,;]|$)", den[unit.end():])
    if scope:
        _require(any(_terms(scope[1]) - {"output", "production"} <= _terms(h) for h in headings))
    common = set()
    for term in inputs:
        base, rate = _deduction(term, steps)
        (b, amount), (r, percent) = leaves[base], leaves[rate]
        _require(b.fact_id == r.fact_id and b.fact_id in quantity)
        observed = quantity.pop(b.fact_id)
        _require(amount.unit == observed.unit == "number" and amount.value > 0 and observed.value >= 0)
        _require(re.search(r"\bwet " + re.escape(unit[0]) + r"s?\b", amount.clause, re.I))
        _require(percent.unit == "%" and re.search(r"\b(?:moisture|water)\b", percent.clause, re.I))
        # Check the physical unit immediately following every output amount.
        reported = facts[b.fact_id][observed.end:].strip().lower()
        token = re.match(r"[a-z]+", reported)
        _require(token and _units(token[0]) & _units(num))
        common.update(_units(token[0]))
        subjects = _units(reported) - _units(token[0]) - {"recovered", "produced", "obtained"}
        _require(not subjects or subjects & _units(num))
    _require(len(common) == 1)


def _weighted_price(top, bottom, steps, leaves, facts, text, currency):
    _require(not re.search(r"\b(?:gross|unique|distinct|individual|different|unduplicated)\b", text))
    _require(re.search(r"\b(?:receipts?|fees?|prices?|charges?|revenue|proceeds|sales)\b", text.partition(" per ")[0]))
    if steps[top].operation == "subtract":
        top, fee = _deduction(top, steps)
        _, rate = leaves[fee]
        _require(rate.unit == "%" and re.search(r"\b(?:withheld|retained|deducted|kept)\b", rate.clause, re.I))
        _require(re.search(r"\b(?:fees?|sales|receipts?|charges?|revenue|collected|proceeds)\b", rate.clause, re.I))
        owner = re.search(r"\b(?:after|less|minus|excluding) (?:the )?([a-z]+)['’]s\b", text)
        _require(owner and re.search(r"\b" + owner[1] + r"\b", rate.clause, re.I))
    else:
        _require(not re.search(r"\b(?:net|after|less|minus|excluding)\b", text))
    denominator = set(_sum(bottom, steps))
    products = _sum(top, steps)
    _require(len(products) == sum(len(re.findall(_PRICE_LINK, s, re.I)) for s in facts.values()))
    common = None
    for ref in products:
        _require(steps[ref].operation == "multiply")
        refs = set(steps[ref].inputs)
        _require(len(refs & denominator) == 1)
        weight = (refs & denominator).pop()
        (r, count), (p, price) = leaves[weight], leaves[(refs - {weight}).pop()]
        _require(r.fact_id == p.fact_id and price.unit == currency and price.value > 0)
        _require(count.unit == "number" and count.value > 0)
        source = facts[r.fact_id]
        _require(re.fullmatch(_PRICE_LINK, source[price.end:count.start].strip(), re.I))
        names = _terms(r.metric) & _terms(source[count.end:].split(" and ")[0])
        common = names if common is None else common & names
        denominator.remove(weight)
    _require(not denominator and common)
    # A price per transaction does not establish a price per customer. Every
    # qualifying word in the denominator has to hold for every weighted row.
    basis = re.search(r"\bper (?:paying |paid )?([a-z -]+?)"
                      r"(?= (?:after|for|over|in|during|less|minus|excluding)\b|[.,;]|$)", text)
    _require(basis and _terms(basis[1]) and _terms(basis[1]) <= common)


def weighted_periods(test: Measurement, predicate: Predicate, plan: Plan,
                     operands: list[Operand], facts: dict[str, str]) -> list[int]:
    """Return one shared, source-dated reporting period for the proven ratio."""
    _require(predicate.kind == "level" and predicate.count == len(plan.outputs) == 1)
    steps = {f"s{i}": step for i, step in enumerate(plan.steps, 1)}
    leaves = {f"r{i}": row for i, row in enumerate(zip(test.readings, operands, strict=True), 1)}
    source = " ".join(facts.values())
    _date(source.lower())  # Even a heading on an omitted row can contradict this single-period test.
    dates = {period_key(r, v, source) for r, v in leaves.values()}
    _require(len(dates) == 1 and None not in dates)
    cadence, index = dates.pop()
    _require(cadence == predicate.cadence)
    try:
        output = steps[plan.outputs[0]]
        _require(output.operation == "divide")
        top, bottom = output.inputs
        if predicate.unit == "number":
            _adjusted_weight(top, bottom, steps, leaves, facts, predicate.text)
        else:
            _require(predicate.unit in CURRENCIES)
            _weighted_price(top, bottom, steps, leaves, facts, predicate.text.lower(), predicate.unit)
    except KeyError as exc:
        raise ValueError("Missing weight or operand") from exc
    return [index] * len(operands)
