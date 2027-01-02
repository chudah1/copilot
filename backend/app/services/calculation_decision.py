"""Apply the written limit to a verified result, before any display rounding."""
from decimal import Decimal
from fractions import Fraction

from app.services.alert_measurements import Reading, _span
from app.services.currencies import CURRENCIES
from app.services.calculation_engine import Amount, Plan, execute
from app.services.monitoring import OPERATORS
from app.services.quantity_math import Quantity


class ConditionNotMet(ValueError):
    """A grounded result is on the safe side of the written limit."""


def compare(result: Amount | Quantity, *, unit: str, limit: Decimal | Fraction,
            operator: str, kind: str, prior_first: bool = False) -> Fraction | None:
    """Return the signed result on a breach, None on a verified non-breach.

    A drop is the negative of current minus prior, unless an absolute
    difference was already expressed as prior minus current.
    """
    if result.unit != unit:
        raise ValueError("Result unit does not match limit")
    if operator not in OPERATORS or kind not in {"level", "increase", "decrease"}:
        raise ValueError("Invalid comparison")
    signed = -result.value if kind == "decrease" and not prior_first else result.value
    return signed if OPERATORS[operator](signed, Fraction(limit)) else None


def build_receipt(plan: Plan, amounts: list[Amount], *, readings: list[Reading],
                  facts: dict[str, str], condition: str, operator: str, threshold: str,
                  limit: Decimal, unit: str, kind: str = "level", allow_shared: bool = False,
                  independent: bool = False, basis: int | None = None) -> dict:
    """Bind cited inputs and require every output to cross the written limit."""
    values = execute(plan, amounts, allow_shared=allow_shared, independent=independent)
    if len(readings) != len(amounts):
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
        if basis is not None:
            # The written quote basis is display/threshold metadata, never
            # an operand the model can put into the arithmetic graph.
            if (not independent or type(basis) is not int or not 0 < basis <= 10**12
                    or kind != "level" or plan.outputs != [f"s{len(plan.steps)}"]
                    or plan.steps[-1].operation != "divide" or value.unit != "number"
                    or unit not in CURRENCIES
                    or any(values[r].unit != unit for r in plan.steps[-1].inputs)):
                raise ValueError("Invalid result basis")
            value = Amount(value.value * basis, unit, value.period)
        signed = compare(value, unit=unit, limit=limit, operator=operator, kind=kind)
        if signed is None:
            raise ConditionNotMet("Exit condition not met")
        results.append(str(Amount(signed, unit, value.period).decimal()))
    return dict(version=1, condition=condition, threshold=threshold, operator=operator,
                **({"basis": basis} if basis is not None else {}),
                unit=unit, kind=kind, results=results, inputs=inputs, plan=plan.model_dump())
