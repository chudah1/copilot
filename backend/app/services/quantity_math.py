"""Bounded, source-indexed arithmetic. Values never establish formula identity."""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from math import prod
import re

from app.services.calculation_engine import Plan, exact_value, validate_shape
from app.services.currencies import CURRENCIES, CURRENCY_SYMBOLS


@dataclass(frozen=True)
class Quantity:
    value: Fraction
    unit: str


_ATOM = re.compile(rf"[{CURRENCY_SYMBOLS}]|[a-zA-Z][a-zA-Z0-9 _-]{{0,62}}")
_SCALES = {"number": 1, "fraction": 1, "%": 100, "points": 100}


def _dimensions(unit: str) -> Counter:
    if unit in _SCALES:
        return Counter()
    top, sep, bottom = unit.partition("/")
    if any(not _ATOM.fullmatch(part) or part != part.strip() or part in _SCALES
           for part in ([top, bottom] if sep else [top])) or top == bottom:
        raise ValueError("Invalid quantity unit")
    return Counter({top: 1, bottom: -1}) if sep else Counter({top: 1})


def _combine(kind: str, a: tuple, b: tuple, sign: int = 1) -> tuple:
    # Flatten only like operations. Signed factors on opposite sides of a
    # fraction never cancel: a source must not disappear from either proof.
    def parts(node, direction):
        if node[0] == kind:
            return [(direction * s, child) for s, child in node[1]]
        return [(direction, node)]

    terms = parts(a, 1) + parts(b, sign)
    if len({term for _, term in terms}) != len(terms):
        raise ValueError("Repeated or cancelling term")
    return kind, tuple(sorted(terms))


@dataclass(frozen=True)
class _Term:
    # Rates are fractional internally. Presentation scale is restored at the end.
    value: Fraction
    dimensions: Counter
    scale: str
    expression: tuple

    def result(self):
        top, bottom = list((+self.dimensions).elements()), list((-self.dimensions).elements())
        if len(top) > 1 or len(bottom) > 1 or (bottom and not top):
            raise ValueError("Unsupported result dimension")
        unit = "/".join(top + bottom) or self.scale
        return Quantity(self.value * _SCALES.get(unit, 1), unit)


def _apply(op: str, args: list[_Term]) -> _Term:
    a, b = args[:2]
    value = exact_value(op, [term.value for term in args])
    if op in {"multiply", "divide"}:
        dims = a.dimensions.copy()
        if op == "multiply":
            dims.update(b.dimensions)
        else:
            dims.subtract(b.dimensions)
        tree = _combine("product", a.expression, b.expression, 1 if op == "multiply" else -1)
        return _Term(value, dims, "number", tree)
    if any(t.dimensions != a.dimensions or t.scale != a.scale for t in args[1:]):
        raise ValueError("Incompatible quantity units")
    if op == "average":
        # Endpoints are distinct observations, even if one depends on the other.
        tree = ("average", len(args), ("sum", tuple(sorted((1, t.expression) for t in args))))
        return _Term(value, a.dimensions, a.scale, tree)
    if op in {"add", "subtract", "points"}:
        if op == "points" and a.scale != "%":
            raise ValueError("Expected percentage inputs")
        sign = -1 if op in {"subtract", "points"} else 1
        tree = a.expression
        if op == "subtract" and tree[0] == b.expression[0] == "sum":
            # validate_shape proves any common adjustment remains in the
            # divisor. Cancel only matching signed terms, never amounts.
            left, right = set(tree[1]), set(b.expression[1])
            common = left & right
            if common:
                kept = (left - common) | {(-s, t) for s, t in right - common}
                return _Term(value, a.dimensions, a.scale, ("sum", tuple(sorted(kept))))
        for term in args[1:]:
            tree = _combine("sum", tree, term.expression, sign)
        return _Term(value, a.dimensions, "points" if op == "points" else a.scale, tree)
    if op in {"percentage", "change"}:
        top = _combine("sum", a.expression, b.expression, -1) if op == "change" else a.expression
        return _Term(value, Counter(), "%", _combine("product", top, b.expression, -1))
    # Rolling operators cannot be established without a separate period proof.
    raise ValueError("Unsupported typed operation")


def _compile(plan: Plan, readings: list[Quantity]) -> _Term:
    validate_shape(plan, len(readings), independent=True)
    if plan.outputs != [f"s{len(plan.steps)}"]:
        raise ValueError("One final result is required")
    values, currencies = {}, set()
    for i, q in enumerate(readings, 1):
        ref = f"r{i}"
        dims = _dimensions(q.unit)
        currencies.update(dims.keys() & CURRENCIES)
        if len(currencies) > 1 or type(q.value) not in {int, Fraction}:
            raise ValueError("Mixed currencies or inexact amount")
        scale = q.unit if q.unit in {"%", "points"} else "number"
        values[ref] = _Term(Fraction(q.value, _SCALES[scale]), dims, scale, ("source", ref))
    for i, step in enumerate(plan.steps, 1):
        values[f"s{i}"] = _apply(step.operation, [values[r] for r in step.inputs])
    return values[plan.outputs[0]]


def evaluate(plan: Plan, readings: list[Quantity]) -> Quantity:
    """Evaluate against server-owned values; one unit and exact value per result."""
    return _compile(plan, readings).result()


def equivalent(a: Plan, b: Plan, readings: list[Quantity]) -> bool:
    """Compare source identity and dimensions, including the percentage display scale."""
    try:
        left, right = _compile(a, readings), _compile(b, readings)
        left.result()
        right.result()
    except ValueError:
        return False
    return (left.expression == right.expression and left.dimensions == right.dimensions
            and (left.scale == "points") == (right.scale == "points") and left.value == right.value)


def _regroup(kind: str, terms: list[tuple]) -> tuple:
    """Rebuild signed children using the same duplicate checks as compilation."""
    ordered = sorted(terms, reverse=True)
    if not ordered or ordered[0][0] != 1:
        raise ValueError("Allocation would create a constant or reciprocal")
    node = ordered[0][1]
    for sign, child in ordered[1:]:
        node = _combine(kind, node, child, sign)
    return node


def _mentions(node: tuple, source: tuple) -> bool:
    if node[0] == "source":
        return node == source
    if node[0] == "average":
        return _mentions(node[2], source)
    return any(_mentions(child, source) for _, child in node[1])


def _allocation_key(node: tuple, positive: set[tuple]) -> tuple:
    if node[0] not in {"sum", "product"}:
        return node  # Sources and averages are indivisible.
    kind, terms = node
    node = _regroup(kind, [(s, _allocation_key(child, positive)) for s, child in terms])
    if kind != "product" or len(node[1]) != 2:
        return node
    (bottom, base), (top, total) = node[1]
    if bottom != -1 or top != 1 or base not in positive or total[0] != "sum":
        return node
    if any(term == base for _, term in total[1]):
        # Keep (current - prior) / prior intact, with a distinct current side.
        if any(_mentions(term, base) for _, term in total[1] if term != base):
            raise ValueError("Repeated comparison base")
        return node

    # Only distribute a single positive source divisor. A matched factor
    # may be removed locally, but the divisor must survive in the result.
    allocated = []
    retained = False
    for sign, term in total[1]:
        matched = term[0] == "product" and (1, base) in term[1]
        part = _regroup("product", [f for f in term[1] if f != (1, base)]) if matched else term
        if _mentions(part, base):
            raise ValueError("Nested allocation base")
        if not matched:
            part = _combine("product", part, base, -1)
            retained = True
        allocated.append((sign, part))
    if not retained:
        raise ValueError("Allocation cancels the entire base")
    return _regroup("sum", allocated)


def equivalent_allocation(a: Plan, b: Plan, readings: list[Quantity]) -> bool:
    """Compare independently verified allocations without general algebraic cancellation."""
    try:
        left, right = _compile(a, readings), _compile(b, readings)
        if left.result() != right.result():
            return False
        positive = {("source", f"r{i}") for i, q in enumerate(readings, 1) if q.value > 0}
        return _allocation_key(left.expression, positive) == _allocation_key(right.expression, positive)
    except ValueError:
        return False


def _source_count(node: tuple) -> int:
    if node[0] == "source":
        return 1
    if node[0] == "average":
        return _source_count(node[2])
    return sum(_source_count(child) for _, child in node[1])


def _distributed_terms(node: tuple):
    """Yield signed products lazily; neither averages nor divisors are sums to distribute."""
    if node[0] == "sum":
        for sign, child in node[1]:
            for direction, term in _distributed_terms(child):
                yield sign * direction, term
    elif node[0] == "product":
        directions = [s for s, _ in node[1]]
        choices = [_distribution_key(factor) if direction == 1 else ((1, factor),)
                   for direction, factor in node[1]]
        for selection in product(*choices):
            signs, parts = zip(*selection)
            yield prod(signs), _regroup("product", list(zip(directions, parts)))
    else:
        yield 1, node


def _distribution_key(node: tuple) -> tuple:
    # Bound each input pool to product() as well as the final expansion. Match
    # validate_shape's 128 source occurrences, counting every copy of a factor.
    remaining, terms = 128, {}
    for sign, term in _distributed_terms(node):
        remaining -= _source_count(term)
        if remaining < 0 or term in terms:
            raise ValueError("Oversized, repeated or cancelling distributed term")
        terms[term] = sign
    return tuple(sorted((sign, term) for term, sign in terms.items()))


def equivalent_distribution(a: Plan, b: Plan, readings: list[Quantity]) -> bool:
    """Compare source-indexed distributive expansions without cancelling any factors or terms."""
    try:
        left, right = _compile(a, readings), _compile(b, readings)
        return (left.result() == right.result()
                and _distribution_key(left.expression) == _distribution_key(right.expression))
    except ValueError:
        return False
