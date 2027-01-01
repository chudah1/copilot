"""Small, bounded arithmetic language. No executable expressions or numeric literals."""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from app.services.alert_measurements import Reading


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["add", "subtract", "multiply", "divide", "percentage", "change",
                       "points", "average", "rolling_sum", "rolling_average"]
    inputs: list[str]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    steps: list[Step]
    outputs: list[str]  # one per tested period; r1..rN = readings, s1..sN = steps


class PlanError(ValueError):
    """A wiring error, not a failed investment test or an unproven fact."""

    def __init__(self, code: str, refs=()):
        super().__init__(code)
        self.code = code
        self.refs = sorted(refs)


@dataclass(frozen=True)
class Amount:
    value: Fraction
    unit: str
    period: int | None

    def decimal(self) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 50
            return Decimal(self.value.numerator) / self.value.denominator


def consecutive(values: list[Amount]) -> bool:
    periods = {v.period for v in values}
    return (bool(values) and None not in periods and len(periods) == len(values)
            and max(periods) - min(periods) + 1 == len(values))


def _apply(op: str, args: list[Amount]) -> Amount:
    a, b = args[:2]
    unit, period = a.unit, a.period
    rolled = op in {"rolling_sum", "rolling_average"}
    if op == "change":
        if period is None or b.period is None or period <= b.period:
            raise ValueError("Change requires current then prior")
    elif op == "points" and period != b.period:
        if period is None or b.period is None or period != b.period + 1:
            raise ValueError("A rate change requires adjacent periods")
    elif rolled:
        if not consecutive(args):
            raise ValueError("Window must contain unique adjacent periods")
        period = max(v.period for v in args)
    elif any(x.period != period for x in args):
        raise ValueError("Mismatched periods")

    if op == "multiply":
        if unit not in {"number", "%"} and b.unit not in {"number", "%"}:
            raise ValueError("Cannot multiply two dimensional values")
        unit = b.unit if unit == "%" or (unit == "number" and b.unit != "%") else unit
        value = a.value * b.value / (100 if "%" in (a.unit, b.unit) else 1)
    elif op == "divide":
        if b.value <= 0 or b.unit not in {"number", unit}:
            raise ValueError("Invalid divisor")
        unit = "number" if unit == b.unit else unit
        value = a.value / b.value
    elif any(x.unit != unit for x in args):
        raise ValueError("Incompatible units")
    elif op in {"percentage", "change"}:
        if b.value <= 0:
            raise ValueError("Nonpositive base")
        value = (a.value - (b.value if op == "change" else 0)) * 100 / b.value
        unit = "%"
    elif op == "points" and unit == "%":
        value, unit = a.value - b.value, "points"
    elif op == "subtract" and unit != "%":
        value = a.value - b.value
    elif op in {"average", "rolling_average"}:
        value = sum(v.value for v in args) / len(args)
    elif op in {"add", "rolling_sum"} and unit not in {"%", "points"}:
        value = sum(v.value for v in args)
    else:
        raise ValueError("Unsupported operation for unit")
    return Amount(value, unit, period)


def _validate(plan: Plan, reading_count: int, allow_shared: bool) -> tuple[set[str], set[str]]:
    """Check backward references and identify rates and weights requiring bounds checks."""
    if not 1 <= reading_count <= 32 or not 1 <= len(plan.steps) <= 24 or not 1 <= len(plan.outputs) <= 32:
        raise ValueError("Invalid calculation size")
    leaves = {f"r{i}": 1 for i in range(1, reading_count + 1)}
    uses: Counter[str] = Counter()

    def take(refs: list[str]) -> None:
        if len(refs) != len(set(refs)) or any(ref not in leaves for ref in refs):
            raise PlanError("invalid_reference", {r for r in refs if r not in leaves or refs.count(r) > 1})
        uses.update(refs)

    steps = {}
    for i, step in enumerate(plan.steps, 1):
        many = step.operation in {"add", "average", "rolling_sum", "rolling_average"}
        if not 2 <= len(step.inputs) <= (32 if many else 2):
            raise PlanError("invalid_arity", [f"s{i}"])
        take(step.inputs)
        steps[f"s{i}"] = step
        leaves[f"s{i}"] = sum(leaves[r] for r in step.inputs)
    take(plan.outputs)
    if leaves.keys() != uses.keys():
        raise PlanError("unused_reference", leaves.keys() - uses.keys())
    # Clients render each nested formula in full, not as a reference graph.
    if sum(leaves[r] for r in plan.outputs) > 128:
        raise ValueError("Expanded formula too large")
    shared = {ref for ref, count in uses.items() if count > 1}
    if not shared:
        return set(), set()
    if not allow_shared or any(uses[ref] != 2 for ref in shared):
        raise PlanError("reused_reference", shared)

    # A deduction of x times a percentage requires exactly two uses of x.
    rates, weights, gross = set(), set(), {}
    for ref, step in steps.items():
        if step.operation != "subtract":
            continue
        base, deduction = step.inputs
        product = steps.get(deduction)
        if product and product.operation == "multiply" and base in product.inputs:
            shared.remove(base)
            rates.update(set(product.inputs) - {base})
            gross[ref] = base
        elif deduction.startswith("r") and uses[deduction] == uses[base] == 1:
            # A fixed adjustment cannot be shared with a product or denominator.
            # Subtraction still requires matching units and reporting periods.
            gross[ref] = base

    # In a weighted mean, each weight must occur in exactly one product
    # and in the denominator. Only one deduction may precede division.
    for step in plan.steps:
        if step.operation != "divide":
            continue
        top, bottom = step.inputs
        numerator = steps.get(gross.get(top, top))
        denominator = steps.get(bottom)
        if not (numerator and denominator and numerator.operation == denominator.operation == "add"):
            continue
        group = set(denominator.inputs)
        if not group <= shared or len(numerator.inputs) != len(group):
            continue
        # Each weight has just one use left after the denominator.
        for item in numerator.inputs:
            product = steps.get(item)
            if not product or product.operation != "multiply" or len(group.intersection(product.inputs)) != 1:
                raise ValueError("Unpaired weight")
        weights.update(group)
        shared.difference_update(group)
    if shared:
        raise ValueError("Unproven reference reuse")
    return rates, weights


def validate_shape(plan: Plan, reading_count: int, *, allow_shared: bool = False) -> None:
    """Validate a single-use forest unless the caller has verified shared roles."""
    _validate(plan, reading_count, allow_shared)


def execute(plan: Plan, readings: list[Amount], *, allow_shared: bool = False) -> dict[str, Amount]:
    """Return the audit trail, retaining exact ratios until after threshold checks."""
    rates, weights = _validate(plan, len(readings), allow_shared)
    values = {f"r{i}": v for i, v in enumerate(readings, 1)}
    for i, step in enumerate(plan.steps, 1):
        values[f"s{i}"] = _apply(step.operation, [values[r] for r in step.inputs])
    if any(values[r].unit != "%" or not 0 <= values[r].value <= 100 for r in rates):
        raise ValueError("Deduction requires a percentage from 0 to 100")
    if any(values[r].unit != "number" or values[r].value <= 0 for r in weights):
        raise ValueError("Weights must be positive counts")
    if len(plan.outputs) > 1 and not consecutive([values[r] for r in plan.outputs]):
        raise ValueError("Incomplete sequence")
    return values


def build_receipt(plan: Plan, amounts: list[Amount], *, readings: list["Reading"],
                  facts: dict[str, str], condition: str, operator: str, threshold: str,
                  limit: Decimal, unit: str, kind: str = "level", allow_shared: bool = False) -> dict:
    """One final comparison and public trace for every source-binding strategy."""
    from app.services.alert_measurements import _span
    from app.services.monitoring import OPERATORS

    values = execute(plan, amounts, allow_shared=allow_shared)
    if operator not in OPERATORS or len(readings) != len(amounts):
        raise ValueError("Invalid calculation inputs")
    inputs = []
    for r in readings:
        quote = facts.get(r.fact_id, "")
        if (r.status != "actual" or not _span(r.quantity, quote) or len(quote) > 4000
                or len(r.metric) > 200 or len(r.quantity) > 120 or len(r.period) > 4000):
            raise ValueError("Unverified source operand")
        inputs.append(dict(quote=quote, quantity=r.quantity, metric=r.metric, period=r.period))
    results = []
    for ref in plan.outputs:
        value = values[ref]
        signed = -value.value if kind == "decrease" else value.value
        if value.unit != unit or not OPERATORS[operator](signed, Fraction(limit)):
            raise ValueError("Exit condition not met")
        results.append(str(Amount(signed, unit, value.period).decimal()))
    return dict(version=1, condition=condition, threshold=threshold, operator=operator,
                unit=unit, kind=kind, results=results, inputs=inputs, plan=plan.model_dump())
