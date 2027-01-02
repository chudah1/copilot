"""Compare two plans by source identity, never by their numerical coincidence."""
from collections import Counter

from app.services.calculation_engine import Amount, Plan, expression_nodes, validate_shape
from app.services.currencies import CURRENCIES


def needs_reconstruction(plan: Plan) -> bool:
    """One calculated result, never a sequence of independent misses."""
    size = len(plan.steps)
    return 2 <= size <= 24 and (plan.outputs == [f"s{size}"]
                               or plan.outputs == [f"s{i+1}" for i in range(size)])


def single_result(plan: Plan, count: int) -> Plan:
    """Discard an enumeration of intermediate steps, never multiple independent results."""
    if count == 1 and len(plan.outputs) > 1 and needs_reconstruction(plan):
        # validate_shape on the reduced graph rejects any disconnected step.
        return plan.model_copy(update={"outputs": plan.outputs[-1:]})
    return plan


def normalize_applied_rates(plan: Plan, amounts: list[Amount], *, either_order=False) -> Plan:
    """Repair an ill-typed proposal only; the blind reader must independently multiply.

    percentage(a, b) is a ratio of like units. A directly quoted rate
    cannot form a ratio with money. Only a source-indexed audit can
    confirm a product when the rate comes first. Never infer
    rates from a bare number or propagate an inferred ratio as a base.
    """
    rates = {f"r{i}" for i, a in enumerate(amounts, 1) if a.unit == "%" and 0 <= a.value <= 100}
    if not rates:
        return plan
    bases = {f"r{i}" for i, a in enumerate(amounts, 1) if a.unit in CURRENCIES | {"number"}}
    steps = []
    for i, step in enumerate(plan.steps, 1):
        if (step.operation in {"percentage", "multiply"} and len(step.inputs) == 2
                and ((step.inputs[0] in bases and step.inputs[1] in rates)
                     or (either_order and step.inputs[1] in bases and step.inputs[0] in rates))):
            if step.operation == "percentage":
                step = step.model_copy(update={"operation": "multiply"})
            bases.add(f"s{i}")
        elif step.operation in {"add", "subtract", "average"} and bases.issuperset(step.inputs):
            bases.add(f"s{i}")
        steps.append(step)
    return plan.model_copy(update={"steps": steps}) if steps != plan.steps else plan


def normalize_rates(plan: Plan, *, reported_rates: frozenset[str] = frozenset()) -> Plan:
    """Require two ratios or source-confirmed percentages for a point difference."""
    ratios = {f"s{i}" for i, step in enumerate(plan.steps, 1)
              if step.operation in {"divide", "percentage"}}
    uses = Counter(ref for step in plan.steps for ref in step.inputs)
    uses.update(plan.outputs)
    rates = {ref for step in plan.steps if step.operation == "points" and len(step.inputs) == 2
             and all(arg in reported_rates or (arg in ratios and uses[arg] == 1) for arg in step.inputs)
             for ref in step.inputs if ref in ratios}
    if not rates:
        return plan
    steps = [step.model_copy(update={"operation": "percentage"}) if f"s{i}" in rates else step
             for i, step in enumerate(plan.steps, 1)]
    return plan.model_copy(update={"steps": steps})


def _expressions(plan: Plan, reading_count: int) -> tuple:
    # Resolve only a bounded, acyclic graph that accounts for every source.
    validate_shape(plan, reading_count, independent=True)
    nodes = expression_nodes(normalize_rates(plan).steps, reading_count)
    return tuple(nodes[ref] for ref in plan.outputs)


def same_expression(left: Plan, right: Plan, reading_count: int) -> bool:
    """Both plans must use the same reading IDs. Units, dates and roles need separate proof."""
    try:
        return _expressions(left, reading_count) == _expressions(right, reading_count)
    except ValueError:
        return False
