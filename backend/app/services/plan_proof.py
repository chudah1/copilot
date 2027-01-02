"""Ground a calculation graph before evaluating it.

A proof binds the written predicate and exact source tokens independently. The
formula must then explain every operand, including the reporting windows on
both sides of a quotient. No model prose or proposed results are used.
"""
import re

from app.services.alert_measurements import Measurement, _span
from app.services.currencies import CURRENCIES
from app.services.calculation_decision import build_receipt
from app.services.calculation_engine import Amount, Plan, validate_shape
from app.services.condition_verification import _terms
from app.services.plan_operands import Operand, bind_operands, period_key
from app.services.plan_predicate import Predicate, bind_predicate


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _indices(refs):
    _require(all(ref.startswith("r") for ref in refs), "Expected source observations")
    return [int(ref[1:]) - 1 for ref in refs]


def uses_composition(test, plan, conditions):
    """Select the proof from the expression and rule, never the computed value."""
    operations = {step.operation for step in plan.steps}
    definition = " ".join(conditions.values()).lower()
    if "multiply" in operations or {"add", "divide"} <= operations:
        return True
    if {"change", "points"} <= operations:
        return bool(re.search(r"\b(?:keep (?:pace|up) with|match|as fast as)\b", definition))
    if {"subtract", "add", "change"} <= operations:
        return test.cadence == "other" or test.calculation == "sum"
    if "percentage" in operations:
        return (len(plan.outputs) > 1 and "compare " in definition or
                "subtract" in operations and bool(re.search(r"\b(?:batch|cohort|pool|vintage)\b", definition)))
    return False


def _annual_ratio(test, rule, ops, facts, steps, top, base):
    """Ratio of totals, never a mean of subperiod ratios."""
    _require(rule.cadence == "year" and rule.count == 1 and rule.unit in CURRENCIES,
             "Expected annual price per unit")
    definition = rule.text.lower().split(". ")[0]
    numerator, cue, denominator = definition.partition(" per ")
    _require(cue and not re.search(r"\b(?:balance|average|stock|cumulative|rolling|ytd)\b", definition),
             "Expected additive quantities")
    labels = _terms(numerator) - _terms("across half halves together financial combined")
    units = _terms(denominator)
    _require(labels and units, "Missing measure or unit")
    coverage = []
    for ref, unit, terms in ((top, rule.unit, labels), (base, "number", units)):
        _require(ref in steps and steps[ref].operation == "add", "Expected component sum")
        indexes = _indices(steps[ref].inputs)
        dates = set()
        for i in indexes:
            reading, operand = test.readings[i], ops[i]
            date = period_key(reading, operand, facts[reading.fact_id])
            _require(date and date not in dates and operand.unit == unit and operand.value >= 0,
                     "Missing, repeated or incompatible reporting period")
            _require(not re.search(r"\b(?:ytd|year.to.date|cumulative|prior|previous|last)\b", operand.clause, re.I),
                     "Not a discrete current period")
            clause = _terms(operand.clause)
            if ref == top:
                # A cost may be described as a payment for the underlying
                # item, but a different expense or segment cannot stand in.
                paid = re.search(r"\b(?:paid|received|reimbursed)\b.*\bfor\b", operand.clause, re.I)
                missing = terms - clause
                _require(not missing or (paid and missing <= {"cost", "reimbursement"}),
                         "Different expense")
                modifiers = _terms(reading.metric) - {"paid", "received", "reimbursed"}
                _require(modifiers and modifiers <= terms, "Conflicting scope")
            else:
                _require(units <= clause, "Different unit of activity")
            dates.add(date)
        coverage.append(dates)
    _require(coverage[0] == coverage[1], "Cost and activity cover different periods")
    kind, first = min(coverage[0])
    size = {"half": 2, "quarter": 4, "month": 12}.get(kind)
    _require(size and (first - 1) % size == 0 and coverage[0] == {(kind, first + i) for i in range(size)},
             "Incomplete reporting year")
    return [1 + (first - 1) // size] * len(ops)


def _series_ratio(test, rule, ops, facts, steps, outputs):
    """A repeated ratio with dated columns sharing a heading in each source row."""
    text = rule.text.lower()
    comparison = re.search(r"\bcompare (.+?) (?:with|against|to) (.+?)[.]", text)
    _require(comparison and rule.cadence == "quarter" and rule.unit == "%" and rule.count > 1,
             "No explicit series comparison")
    dates = [None] * len(ops)
    subjects = [set(), set()]
    for out in outputs:
        _require(out in steps and steps[out].operation == "percentage", "Unscaled ratio")
        for side, i in enumerate(_indices(steps[out].inputs)):
            r, op = test.readings[i], ops[i]
            source = facts[r.fact_id]
            key = period_key(r, op, source)
            _require(key and key[0] == rule.cadence and op.value >= 0, "Wrong period")
            if not side and re.search(r"\b(?:on time|by .{0,20}end)\b", text):
                _require(re.search(r"\b(?:by|through|as of)\b", op.clause, re.I)
                         and not re.search(r"\b(?:old|previous|prior|arrears|overdue|late)\b", source, re.I),
                         "Outside the collection window")
            dates[i] = key[1]
            subjects[side].add(r.fact_id)
    _require(all(len(group) == 1 for group in subjects) and subjects[0] != subjects[1], "Mixed sources")
    left, right = [facts[next(iter(ids))].lower() for ids in subjects]
    # Align the cash and accrual sides independently. A shared subject alone
    # (e.g. invoices) cannot prove which row is the denominator.
    _require(_terms(comparison[1]) & (_terms(left) - _terms(right)), "Unidentified numerator")
    invoice = r"\b(?:bills?|invoices?|charges?)\b"
    _require((_terms(comparison[2]) & _terms(right)) or
             (re.search(invoice, comparison[2]) and re.search(invoice, right)), "Unidentified base")
    if re.search(invoice, comparison[2]):
        _require(re.search(invoice, left) and re.search(invoice, right), "Different billing measure")
        heading = re.split(r"\b(?:lists?|shows?|reports?|records?)\b", re.split(invoice, right)[0])[-1]
        _require(_terms(heading) <= _terms(text),
                 "Different billing scope")
    return dates


def _net_rate(test, rule, ops, facts, steps, top, base):
    """A net rate for a settled population uses the original exposure, not a later balance."""
    text = rule.text.lower()
    _require(top in steps and steps[top].operation == "subtract" and rule.unit == "%"
             and rule.count == 1 and rule.cadence == "quarter", "Unsupported net share")
    gross, offset, original = _indices([*steps[top].inputs, base])
    source = " ".join(facts.values()).lower()
    _require(re.search(r"\b(?:batch|cohort|pool|vintage)\b", text)
             and re.search(r"\b(?:after|net of|less|minus)\b.*\brecover(?:y|ies)\b", text)
             and re.search(r"\boriginal (?:principal|amount|exposure|balance)\b", text),
             "Missing adjustment or base in definition")
    _require(re.search(r"\b(?:closed|complete|settled|finalized|finalised)\b", source)
             and not re.search(r"\b(?:unsettled|open|ongoing|outstanding|prior|previous|other|another|not|will|partial)\b", source),
             "Not one settled population")
    labels = {r.period.strip().lower() for r in test.readings}
    _require(len(labels) == 1 and _span(next(iter(labels)), source)
             and re.search(r"\b(?:batch|cohort|pool|vintage)\b", next(iter(labels))), "Unbound population")
    remaining = source.replace(next(iter(labels)), "")
    _require(not re.search(r"\b(?!the\b|this\b|same\b)\w+ (?:batch|cohort|pool|vintage)\b", remaining),
             "Competing population")
    _require(all(op.value >= 0 for op in ops) and ops[gross].value >= ops[offset].value,
             "Invalid adjustment")
    loss, recovery, exposure = (ops[i].clause.lower() for i in (gross, offset, original))
    _require(re.search(r"\bloss(?:es)?\b", text)
             and re.search(r"\b(?:loss(?:es)?|writ(?:ten|e)[ -]off|charg(?:ed|e)[ -]off)\b", loss)
             and not re.search(r"\b(?:net|after|less|adjusted)\b", loss), "Not a gross amount")
    _require(re.search(r"\b(?:recover(?:y|ies|ed)|brought back|recouped)\b", recovery)
             and re.search(r"\boriginal(?:ly)? (?:principal|amount|exposure|balance|borrowed|lent|advanced)\b", exposure),
             "Not recoveries against original exposure")
    return [1] * len(ops)


def _coverage(test: Measurement, rule: Predicate, plan: Plan, ops: list[Operand], facts):
    steps = {f"s{i}": step for i, step in enumerate(plan.steps, 1)}
    _require(len(plan.outputs) == rule.count and all(ref in steps for ref in plan.outputs),
             "Incomplete set of calculated results")
    final = steps[plan.outputs[0]]
    if final.operation in {"change", "points"}:
        from app.services.plan_change import change_periods
        return change_periods(test, rule, plan, ops, facts)
    _require(test.calculation == "ratio" and rule.kind == "level", "Unsupported calculation basis")
    if any(step.operation == "multiply" for step in plan.steps):
        from app.services.plan_weights import weighted_periods
        _require(final.operation == "divide", "Unproven weighted measure")
        return weighted_periods(test, rule, plan, ops, facts)
    if rule.count > 1:
        return _series_ratio(test, rule, ops, facts, steps, plan.outputs)
    if final.operation == "divide":
        return _annual_ratio(test, rule, ops, facts, steps, *final.inputs)
    _require(final.operation == "percentage", "Unsupported result type")
    return _net_rate(test, rule, ops, facts, steps, *final.inputs)


def verify_composition(test: Measurement, plan: Plan, *, conditions, facts) -> dict:
    """Only a fully proven composition is allowed to reuse a weight or a rate."""
    validate_shape(plan, len(test.readings), allow_shared=True)
    rule = bind_predicate(test, conditions)
    ops = bind_operands(test, facts)
    periods = _coverage(test, rule, plan, ops, facts)
    amounts = [Amount(op.value, op.unit, period) for op, period in zip(ops, periods, strict=True)]
    readings = [r.model_copy(update={"quantity": facts[r.fact_id][op.start:op.end]})
                for r, op in zip(test.readings, ops, strict=True)]
    return build_receipt(plan, amounts, readings=readings, facts=facts, condition=rule.condition,
                         operator=rule.operator, threshold=rule.threshold, limit=rule.limit,
                         unit=rule.unit, kind=rule.kind, allow_shared=True)
