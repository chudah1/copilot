"""Compare two plans by source identity, never by their numerical coincidence."""
from collections import Counter

from app.services.calculation_engine import Plan, validate_shape


class NeedsReconstruction(ValueError):
    """A new composition, not a failed check under a known formula."""


def needs_reconstruction(plan: Plan) -> bool:
    """Route only expressions outside the existing single-formula proofs."""
    if len(plan.steps) < 3 or plan.outputs != [f"s{len(plan.steps)}"]:
        return False
    steps = {f"s{i}": step for i, step in enumerate(plan.steps, 1)}
    root = plan.steps[-1]
    if root.operation == "points":
        return all(r in steps and steps[r].operation in {"percentage", "divide"} for r in root.inputs)
    if root.operation == "multiply":
        return any(s.operation in {"add", "subtract"} for s in plan.steps)
    if root.operation == "divide" and len(root.inputs) == 2:
        top = steps.get(root.inputs[0])
        return bool(top and top.operation == "subtract" and len(top.inputs) == 2
                    and top.inputs[1].startswith("r") and any(s.operation == "multiply" for s in plan.steps))
    return False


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
    validate_shape(plan, reading_count, allow_shared=True)
    nodes = {f"r{i}": (f"r{i}", ()) for i in range(1, reading_count + 1)}
    for i, step in enumerate(normalize_rates(plan).steps, 1):
        op = step.operation
        args = [nodes[ref] for ref in step.inputs]
        if op in {"add", "multiply"}:
            args = [child for node in args for child in (node[1] if node[0] == op else (node,))]
        if op in {"add", "multiply", "average"}:
            args.sort()  # Preserve multiplicities; a set would erase repeated factors.
        nodes[f"s{i}"] = (op, tuple(args))
    return tuple(nodes[ref] for ref in plan.outputs)


def same_expression(left: Plan, right: Plan, reading_count: int) -> bool:
    """Both plans must use the same reading IDs. Units, dates and roles need separate proof."""
    try:
        return _expressions(left, reading_count) == _expressions(right, reading_count)
    except ValueError:
        return False
