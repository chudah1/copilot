from fractions import Fraction
from decimal import Decimal

import pytest

from app.services.calculation_engine import Amount, Plan, Step, execute


@pytest.mark.parametrize("prior,accepted", [(5, True), (4, False), (7, False)])
def test_percentage_point_change_tracks_adjacent_periods(prior, accepted):
    args = [(22, "%", 6), (30, "%", prior)]
    if accepted:
        assert calculate(args, ("points", "r1 r2"))["s1"] == Amount(-8, "points", 6)
    else:
        with pytest.raises(ValueError):
            calculate(args, ("points", "r1 r2"))


def test_receipt_requires_each_exact_input_and_the_unrounded_breach():
    from app.services.calculation_engine import build_receipt
    from app.services.alert_measurements import Reading

    plan = Plan(steps=[Step(operation="percentage", inputs=["r1", "r2"])], outputs=["s1"])
    amounts = [Amount(Fraction(n), "$", 1) for n in (1, 3)]
    readings = [Reading(fact_id=f"fact{i}", metric=name, quantity=f"${n}", period="Q1", status="actual")
                for i, name, n in [(1, "Returns", 1), (2, "Sales", 3)]]
    args = dict(readings=readings, facts={"fact1": "Returns were $1 in Q1.", "fact2": "Sales were $3 in Q1."},
                condition="I exit if returns exceed a third.", operator=">", unit="%", threshold="33.33%",
                limit=Decimal("33.33"))
    assert build_receipt(plan, amounts, **args)["results"][0].startswith("33.33333")
    with pytest.raises(ValueError):
        build_receipt(plan, amounts, **dict(args, limit=Decimal("33.334")))
    args["facts"]["fact1"] = "Returns were $10 in Q1."
    with pytest.raises(ValueError):
        build_receipt(plan, amounts, **args)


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
