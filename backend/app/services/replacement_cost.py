"""Prove both operands of a cost difference from principal/rate pairs."""
import re

from app.services.calculation_engine import Plan
from app.services.currencies import CURRENCIES
from app.services.contract_terms import Terms
from app.services.figure_catalog import Figure


_OMIT = re.compile(r"\b(?:exclud(?:e|ing)|ignor(?:e|ing)|without|less)\s+"
                   r"(?:the |all )?([a-z-]+(?: [a-z-]+){0,3})\s*(?=[.,;]|$)")


def _require(valid):
    if not valid:
        raise ValueError("Unproven replacement cost")


def _omitted_charge(definition: str, source: str, figure: Figure) -> bool:
    """Only a standalone amount with the excluded noun phrase is incidental."""
    for name in _OMIT.findall(definition):
        # "fees" covers "closing fees", not the other way around.
        label = r"(?:[a-z-]+ )?" + re.escape(name)
        if re.fullmatch(label + r" (?:was|were|totalled|totaled|of) ", source[:figure.start].lower()):
            return source[figure.end:].strip() in {"", "."}
        if not source[:figure.start].strip() and re.fullmatch(
                r"\s+(?:in )?" + label + r"\.?", source[figure.end:].lower()):
            return True
    return False


def replacement_baseline(written: dict[str, str], facts: dict[str, str],
                         catalog: dict[str, Figure], rule: Terms, pairs: tuple) -> tuple[str, ...]:
    definition = " ".join(v for k, v in written.items() if k.startswith("must")).lower()
    stop = " ".join(v for k, v in written.items() if k.startswith("break")).lower()
    if not (rule.unit in CURRENCIES and re.search(r"\breplacement\b", definition)
            and re.search(r"\b(?:old|original|former|previous)\b", definition)
            and re.search(r"\b(?:adds?|added)\b", stop)):
        return ()
    _require(rule.kind == "level" and len(pairs) >= 2)
    counts = [ref for ref, fig in catalog.items() if fig.unit == "number"
              and re.match(r"\s+(?:new|replacement)\b", facts[fig.key][fig.end:], re.I)]
    _require(len(counts) == 1)
    count = catalog[counts[0]]
    _require(count.value == len(pairs) - 1 and catalog[pairs[0][1]].end < count.start)
    _require(all(catalog[base].key == count.key and catalog[base].unit == rule.unit
                 and (not i or catalog[base].start > count.end) for i, (base, _) in enumerate(pairs)))
    _require(re.search(r"\b(?:old|former|previous|original|repaid|replaced|retired)\b",
                       facts[count.key][:catalog[pairs[0][0]].start], re.I))
    accounted = {ref for pair in pairs for ref in pair} | set(counts)
    for ref in catalog.keys() - accounted:
        fig = catalog[ref]
        _require(fig.unit == rule.unit and _omitted_charge(definition, facts[fig.key], fig))
    return pairs[0]


def validate_replacement(plan: Plan, pairs: tuple) -> None:
    """Expand sums, not arbitrary arithmetic; each billed product must occur once."""
    _require(len(pairs) >= 2 and plan.steps and plan.outputs == [f"s{len(plan.steps)}"])
    final = plan.steps[-1]
    _require(final.operation == "subtract" and len(final.inputs) == 2)
    pending = {f"s{i}": step for i, step in enumerate(plan.steps[:-1], 1)}

    def products(ref: str):
        # Consume each step once: a shared subtree would count a cost twice.
        step = pending.pop(ref, None)
        _require(step and len(step.inputs) >= 2)
        if step.operation == "multiply":
            _require(len(step.inputs) == 2)
            yield frozenset(step.inputs)
        else:
            _require(step.operation == "add")
            for child in step.inputs:
                yield from products(child)

    current, original = (list(products(ref)) for ref in final.inputs)
    _require(not pending and original == [frozenset(pairs[0])])
    _require(len(current) == len(pairs) - 1 and set(current) == set(map(frozenset, pairs[1:])))
