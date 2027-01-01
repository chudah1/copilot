"""Compare two plans by source identity, never by their numerical coincidence."""
from collections import Counter

from app.services.calculation_engine import Plan, expression_nodes, validate_shape


def needs_reconstruction(plan: Plan) -> bool:
    """One calculated result, never a sequence of independent misses."""
    return 2 <= len(plan.steps) <= 24 and plan.outputs == [f"s{len(plan.steps)}"]


def normalize_rates(plan: Plan) -> Plan:
    """Only a difference of two explicit ratios establishes percentage-point scale."""
    ratios = {f"s{i}" for i, step in enumerate(plan.steps, 1)
              if step.operation in {"divide", "percentage"}}
    uses = Counter(ref for step in plan.steps for ref in step.inputs)
    uses.update(plan.outputs)
    rates = {ref for step in plan.steps if step.operation == "points" and len(step.inputs) == 2
             and all(arg in ratios and uses[arg] == 1 for arg in step.inputs)
             for ref in step.inputs}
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
