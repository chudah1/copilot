from fractions import Fraction

import pytest

from app.services.calculation_engine import Amount, Plan, Step, execute


def calculate(args, *steps, outputs=None):
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=outputs or [f"s{len(steps)}"])
    return execute(plan, [Amount(Fraction(v), unit, period) for v, unit, period in args])


def test_nested_arithmetic_keeps_exact_boundary_and_dimension():
    values = calculate([(23, "£", 1), (2, "£", 1), (63, "£", 1)],
                       ("subtract", "r1 r2"), ("percentage", "s1 r3"))
    assert values["s1"] == Amount(21, "£", 1)
    assert values["s2"] == Amount(Fraction(100, 3), "%", 1)


def test_windows_are_different_from_consecutive_individual_tests():
    inputs = [(15, "$", 5), (20, "$", 4), (2, "$", 5)]
    assert calculate(inputs, ("subtract", "r1 r3"), ("rolling_sum", "r2 s1"))["s2"] == Amount(33, "$", 5)
    assert calculate(inputs, ("subtract", "r1 r3"), outputs=["r2", "s1"])["s1"].value == 13


@pytest.mark.parametrize("op,refs", [
    ("divide", "r1 r2"), ("change", "r1 r2"), ("percentage", "r1 r2"),
    ("add", "r1 r1"), ("average", "r1 s1"), ("points", "r1 r2"),
    ("subtract", "r1 100"), ("multiply", "r1 r2"), ("rolling_average", "r1 r2"),
])
def test_fail_closed_on_invalid_arithmetic(op, refs):
    with pytest.raises(ValueError):
        calculate([(4, "$", 1), (0, "$", 1)], (op, refs))


@pytest.mark.parametrize("op,inputs,expected", [
    ("points", [(30, "%", 1), (20, "%", 1)], (10, "points")),
    ("change", [(30, "%", 2), (20, "%", 1)], (50, "%")),
    ("multiply", [(80, "£", 1), (25, "%", 1)], (20, "£")),
    ("multiply", [(80, "number", 1), (25, "%", 1)], (20, "number")),
    ("divide", [(80, "£", 1), (4, "number", 1)], (20, "£")),
    ("add", [(3, "£", 1), (4, "£", 1)], (7, "£")),
    ("average", [(8, "$", 2), (6, "$", 2)], (7, "$")),
    ("rolling_average", [(8, "%", 3), (6, "%", 2)], (7, "%")),
])
def test_units(op, inputs, expected):
    result = calculate(inputs, (op, "r1 r2"))["s1"]
    assert (result.value, result.unit) == expected


def test_plans_cannot_call_functions_or_skip_inputs():
    with pytest.raises(ValueError):
        Step(operation="eval", inputs=[])
    with pytest.raises(ValueError):
        calculate([(1, "$", 1)] * 3, ("add", "r1 r2"))
    with pytest.raises(ValueError):
        calculate([(1, "$", 1), (2, "£", 1)], ("add", "r1 r2"))
    with pytest.raises(ValueError):
        calculate([(1, "$", 1), (2, "$", 3)], ("rolling_sum", "r1 r2"))
