"""Bounded, source-indexed arithmetic. Values never establish formula identity."""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
import re

from app.services.calculation_engine import Plan, validate_shape


@dataclass(frozen=True)
class Quantity:
    value: Fraction
    unit: str


_ATOM = re.compile(r"[$£€]|[a-zA-Z][a-zA-Z0-9 _-]{0,62}")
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
    if op in {"multiply", "divide"}:
        if op == "divide" and b.value <= 0:
            raise ValueError("Nonpositive divisor")
        dims = a.dimensions.copy()
        if op == "multiply":
            dims.update(b.dimensions)
            value = a.value * b.value
        else:
            dims.subtract(b.dimensions)
            value = a.value / b.value
        tree = _combine("product", a.expression, b.expression, 1 if op == "multiply" else -1)
        return _Term(value, dims, "number", tree)
    if any(t.dimensions != a.dimensions or t.scale != a.scale for t in args[1:]):
        raise ValueError("Incompatible quantity units")
    if op in {"add", "subtract", "points", "average"}:
        if op == "points" and a.scale != "%":
            raise ValueError("Expected percentage inputs")
        sign = -1 if op in {"subtract", "points"} else 1
        value, tree = a.value, a.expression
        for term in args[1:]:
            tree = _combine("sum", tree, term.expression, sign)
            value += sign * term.value
        if op == "average":
            tree, value = ("average", len(args), tree), value / len(args)
        return _Term(value, a.dimensions, "points" if op == "points" else a.scale, tree)
    if op in {"percentage", "change"}:
        if b.value <= 0:
            raise ValueError("Nonpositive comparison base")
        top = _apply("subtract", args) if op == "change" else a
        return _Term(top.value / b.value, Counter(), "%",
                     _combine("product", top.expression, b.expression, -1))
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
        currencies.update(dims.keys() & {"$", "£", "€"})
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
