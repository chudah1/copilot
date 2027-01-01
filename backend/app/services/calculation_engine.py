"""Small, bounded arithmetic language. No executable expressions or numeric literals."""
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


def validate_shape(plan: Plan, reading_count: int) -> None:
    """Require a forest of single-use, backward references, including on deserialization."""
    if not 1 <= reading_count <= 32 or not 1 <= len(plan.steps) <= 24 or not 1 <= len(plan.outputs) <= 32:
        raise ValueError("Invalid calculation size")
    available = {f"r{i}" for i in range(1, reading_count + 1)}

    def take(refs: list[str]) -> None:
        if len(refs) != len(set(refs)) or not available.issuperset(refs):
            raise ValueError("Invalid or reused reference")
        available.difference_update(refs)

    for i, step in enumerate(plan.steps, 1):
        many = step.operation in {"add", "average", "rolling_sum", "rolling_average"}
        if not 2 <= len(step.inputs) <= (32 if many else 2):
            raise ValueError("Invalid arity")
        take(step.inputs)
        available.add(f"s{i}")
    take(plan.outputs)
    if available:
        raise ValueError("Unused evidence")


def execute(plan: Plan, readings: list[Amount]) -> dict[str, Amount]:
    """Return the audit trail, retaining exact ratios until after threshold checks."""
    validate_shape(plan, len(readings))
    values = {f"r{i}": v for i, v in enumerate(readings, 1)}
    for i, step in enumerate(plan.steps, 1):
        values[f"s{i}"] = _apply(step.operation, [values[r] for r in step.inputs])
    if len(plan.outputs) > 1 and not consecutive([values[r] for r in plan.outputs]):
        raise ValueError("Incomplete sequence")
    return values


def build_receipt(plan: Plan, amounts: list[Amount], *, readings: list["Reading"],
                  facts: dict[str, str], condition: str, operator: str, threshold: str,
                  limit: Decimal, unit: str, kind: str = "level") -> dict:
    """One final comparison and public trace for every source-binding strategy."""
    from app.services.alert_measurements import _span
    from app.services.monitoring import OPERATORS

    values = execute(plan, amounts)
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
