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


def calculate(args, *steps, outputs=None, allow_shared=False):
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=outputs or [f"s{len(steps)}"])
    return execute(plan, [Amount(Fraction(v), unit, period) for v, unit, period in args],
                   allow_shared=allow_shared)


def test_exact_proportional_deduction_requires_explicit_permission():
    amounts = [(170, "£", 1), (15, "%", 1)]
    steps = [("multiply", "r2 r1"), ("subtract", "r1 s1")]
    with pytest.raises(ValueError):
        calculate(amounts, *steps)
    assert calculate(amounts, *steps, allow_shared=True)["s2"] == Amount(Fraction(289, 2), "£", 1)
    for invalid in [(15, "number", 1), (-1, "%", 1), (101, "%", 1)]:
        with pytest.raises(ValueError):
            calculate([amounts[0], invalid], *steps, allow_shared=True)


@pytest.mark.parametrize("net", [False, True])
def test_weighted_mean_reuses_only_matched_positive_weights(net):
    inputs = [(4, "$", 1), (10, "$", 1), (3, "number", 1), (1, "number", 1)]
    steps = [("multiply", "r1 r3"), ("multiply", "r4 r2"), ("add", "s1 s2"), ("add", "r4 r3")]
    if net:
        steps += [("multiply", "s3 r5"), ("subtract", "s3 s5")]
        inputs += [(20, "%", 1)]
    steps += [("divide", "s6 s4" if net else "s3 s4")]
    with pytest.raises(ValueError):
        calculate(inputs, *steps)
    result = calculate(inputs, *steps, allow_shared=True)[f"s{len(steps)}"]
    assert result == Amount(Fraction(22, 5) if net else Fraction(11, 2), "$", 1)
    for bad_weight in [(0, "number", 1), (-1, "number", 1), (1, "%", 1)]:
        with pytest.raises(ValueError):
            calculate([*inputs[:3], bad_weight, *inputs[4:]], *steps, allow_shared=True)


def test_weighted_mean_can_deduct_one_matching_fixed_amount_from_total():
    readings = [(5, "€", 4), (3, "number", 4), (8, "€", 4), (2, "number", 4)]
    steps = [("multiply", "r1 r2"), ("multiply", "r4 r3"), ("add", "s2 s1"),
             ("subtract", "s3 r5"), ("add", "r2 r4"), ("divide", "s4 s5")]
    amounts = [*readings, (6, "€", 4)]
    with pytest.raises(ValueError):
        calculate(amounts, *steps)
    assert calculate(amounts, *steps, allow_shared=True)["s6"] == Amount(5, "€", 4)
    for bad_offset in [(6, "$", 4), (6, "%", 4), (6, "number", 4), (6, "€", 3)]:
        with pytest.raises(ValueError):
            calculate([*readings, bad_offset], *steps, allow_shared=True)


@pytest.mark.parametrize("steps", [
    [("multiply", "r1 r2"), ("add", "r1 s1")],
    [("multiply", "r1 r2"), ("subtract", "s1 r1")],
    [("multiply", "r1 r2"), ("subtract", "r1 s1"), ("add", "r1 s2")],
    [("multiply", "r1 s2"), ("subtract", "r1 s1")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("add", "r1 r2"), ("divide", "s3 s4")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("add", "r1 r3 r5"), ("divide", "s3 s4")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("subtract", "s3 r5"), ("add", "r1 r2"), ("divide", "s4 s5")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("subtract", "s3 r2"), ("add", "r2 r4"), ("divide", "s4 s5")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("subtract", "r5 s3"), ("add", "r2 r4"), ("divide", "s4 s5")],
    [("multiply", "r1 r2"), ("multiply", "r3 r4"), ("add", "s1 s2"),
     ("add", "r5 r6"), ("subtract", "s3 s4"), ("add", "r2 r4"), ("divide", "s5 s6")],
])
def test_opt_in_still_rejects_wrong_reuse_before_arithmetic(steps):
    from app.services.calculation_engine import validate_shape

    refs = {r for _, inputs in steps for r in inputs.split() if r.startswith("r")}
    plan = Plan(steps=[Step(operation=op, inputs=inputs.split()) for op, inputs in steps],
                outputs=[f"s{len(steps)}"])
    with pytest.raises(ValueError):
        validate_shape(plan, len(refs), allow_shared=True)


def test_nested_proportional_deductions_cannot_expand_the_display_exponentially():
    from app.services.calculation_engine import validate_shape

    steps = []
    base = "r1"
    for i in range(12):
        steps += [Step(operation="multiply", inputs=[base, f"r{i + 2}"]),
                  Step(operation="subtract", inputs=[base, f"s{2 * i + 1}"])]
        base = f"s{2 * i + 2}"
    with pytest.raises(ValueError):
        validate_shape(Plan(steps=steps, outputs=[base]), 13, allow_shared=True)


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
