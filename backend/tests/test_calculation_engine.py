from fractions import Fraction
from decimal import Decimal

import pytest

from app.services.calculation_engine import Amount, Plan, Step, execute, validate_shape


def test_comparison_distinguishes_a_signed_change_from_an_already_ordered_drop():
    from app.services.calculation_decision import compare
    from app.services.quantity_math import Quantity

    rule = dict(kind="decrease", operator=">", limit=Decimal("2.5"))
    assert compare(Quantity(Fraction(-8, 3), "%"), unit="%", **rule) == Fraction(8, 3)
    assert compare(Quantity(Fraction(8, 3), "$"), unit="$", prior_first=True, **rule) == Fraction(8, 3)
    assert compare(Amount(Fraction(-5, 2), "points", 1), unit="points", **rule) is None
    with pytest.raises(ValueError, match="unit"):
        compare(Quantity(Fraction(-8, 3), "%"), unit="points", **rule)


@pytest.mark.parametrize("prior,accepted", [(5, True), (4, False), (7, False)])
def test_percentage_point_change_tracks_adjacent_periods(prior, accepted):
    args = [(22, "%", 6), (30, "%", prior)]
    if accepted:
        assert calculate(args, ("points", "r1 r2"))["s1"] == Amount(-8, "points", 6)
    else:
        with pytest.raises(ValueError):
            calculate(args, ("points", "r1 r2"))


def test_receipt_requires_each_exact_input_and_the_unrounded_breach():
    from app.services.calculation_decision import build_receipt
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


def calculate(args, *steps, outputs=None, allow_shared=False, independent=False):
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=outputs or [f"s{len(steps)}"])
    return execute(plan, [Amount(Fraction(v), unit, period) for v, unit, period in args],
                   allow_shared=allow_shared, independent=independent)


def test_reconstructed_plan_can_reuse_a_subtotal_as_the_basis_of_a_ratio():
    from app.schemas.calculation import CalculationReceipt
    from app.services.alert_measurements import Reading
    from app.services.calculation_decision import build_receipt

    plan = Plan(steps=[Step(operation="add", inputs=["r1", "r2"]),
                       Step(operation="subtract", inputs=["s1", "r3"]),
                       Step(operation="percentage", inputs=["s2", "s1"])], outputs=["s3"])
    amounts = [Amount(Fraction(n), "$", 1) for n in (20, 40, 35)]
    readings = [Reading(fact_id=f"fact{i}", metric=name, quantity=f"${amount.value}",
                        period="Q1", status="actual")
                for i, (name, amount) in enumerate(zip(["A", "B", "C"], amounts), 1)]
    facts = {r.fact_id: f"{r.metric} was {r.quantity} in Q1." for r in readings}
    args = dict(readings=readings, facts=facts, condition="Exit above 41%.",
                operator=">", unit="%", threshold="41%", limit=Decimal("41"))
    for legacy in (False, True):
        with pytest.raises(ValueError):
            build_receipt(plan, amounts, **args, allow_shared=legacy)
    validate_shape(plan, 3, allow_shared=True, independent=True)
    receipt = build_receipt(plan, amounts, **args, independent=True)
    public = CalculationReceipt.model_validate(receipt)
    assert public.version == 1 and public.plan == plan
    assert public.results[0].startswith("41.666666")
    receipt["plan"]["steps"][-1]["operation"] = "average"
    with pytest.raises(ValueError, match="reused_reference"):
        CalculationReceipt.model_validate(receipt)
    with pytest.raises(ValueError):
        build_receipt(plan, amounts, **dict(args, limit=Decimal("41.667")), independent=True)


def test_reconstructed_plan_can_share_a_factor_across_distinct_products():
    plan = Plan(steps=[Step(operation="multiply", inputs=refs)
                       for refs in [["r1", "r2"], ["r3", "r1"], ["r1", "r4"]]]
                + [Step(operation="add", inputs=["s1", "s2", "s3"])], outputs=["s4"])
    amounts = [Amount(Fraction(10), "%", 2)] + [Amount(Fraction(n), "£", 2) for n in (10, 20, 30)]
    with pytest.raises(ValueError):
        execute(plan, amounts, allow_shared=True)
    assert execute(plan, amounts, independent=True)["s4"] == Amount(6, "£", 2)
    with pytest.raises(ValueError, match="Mismatched periods"):
        execute(plan, [*amounts[:-1], Amount(30, "£", 1)], independent=True)


def test_common_adjustment_and_endpoint_average_need_independent_verification():
    args = [(220, "number", 1), (35, "number", 1), (20, "number", 1)]
    net = [("subtract", "r1 r3"), ("subtract", "r2 r3"), ("subtract", "s1 s2"),
           ("percentage", "s3 s1")]
    endpoints = [("add", "r1 r2"), ("subtract", "s1 r3"), ("average", "s2 r1")]
    for steps in (net, endpoints):
        for legacy in (False, True):
            with pytest.raises(ValueError):
                calculate(args, *steps, allow_shared=legacy)
    assert calculate(args, *net, independent=True)["s4"] == Amount(Fraction(185, 2), "%", 1)
    assert calculate(args, *endpoints, independent=True)["s3"] == Amount(Fraction(455, 2), "number", 1)


def test_period_and_dimension_checks_preserve_the_same_exact_rate_difference():
    from app.services.quantity_math import Quantity, evaluate

    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in [
        ("percentage", "r1 r2"), ("percentage", "r3 r4"), ("points", "s1 s2"),
    ]], outputs=["s3"])
    amounts = [Amount(n, "$", period) for n, period in [(1, 2), (3, 2), (2, 1), (5, 1)]]
    typed = evaluate(plan, [Quantity(a.value, a.unit) for a in amounts])
    assert typed == Quantity(Fraction(-20, 3), "points")
    assert execute(plan, amounts)["s3"] == Amount(typed.value, typed.unit, 2)


def test_independent_product_cannot_apply_the_same_factor_twice():
    with pytest.raises(ValueError, match="reused_reference"):
        calculate([(100, "$", 1), (10, "%", 1)], ("multiply", "r1 r2"),
                  ("multiply", "s1 r2"), independent=True)


def test_independent_sum_cannot_double_a_product_by_regrouping_a_difference():
    amounts = [(100, "$", 1), (10, "$", 1), (20, "$", 1), (10, "%", 1)]
    # Both products are (100 - 10 - 20) * 10%, even though the steps differ.
    with pytest.raises(ValueError, match="reused_reference"):
        calculate(amounts, ("add", "r2 r3"), ("subtract", "r1 s1"), ("multiply", "s2 r4"),
                  ("subtract", "r1 r2"), ("subtract", "s4 r3"), ("multiply", "s5 r4"),
                  ("add", "s3 s6"), independent=True)


def test_reversing_a_ratio_is_not_a_duplicate_term():
    steps = [("divide", "r1 r2"), ("divide", "r2 r1"), ("subtract", "s1 s2")]
    values = calculate([(6, "number", 1), (3, "number", 1)], *steps, independent=True)
    assert values["s3"] == Amount(Fraction(3, 2), "number", 1)


@pytest.mark.parametrize("steps,count", [
    ([("add", "r1 r1")], 1),
    ([("subtract", "r1 s1")], 1),
    ([("divide", "r1 s2"), ("multiply", "s1 r2")], 2),
    ([("add", "r1 r2")], 3),
    ([("add", "r1 r2"), ("multiply", "r1 r3")], 3),
    ([("add", "r1 r2"), ("add", "s1 r1")], 2),
    ([("average", "r1 r2"), ("subtract", "r3 r1"), ("average", "s1 s2")], 3),
    ([("add", "r1 r2"), ("subtract", "s1 r3"), ("subtract", "s2 s1")], 3),
    ([("multiply", "r1 r2"), ("multiply", "r2 r1"), ("add", "s1 s2")], 2),
    ([("add", "r1 r2"), ("add", "r2 r1"), ("divide", "s1 s2")], 2),
])
def test_independent_check_still_rejects_invalid_links_or_double_counted_terms(steps, count):
    plan = Plan(steps=[Step(operation=op, inputs=refs.split()) for op, refs in steps],
                outputs=[f"s{len(steps)}"])
    with pytest.raises(ValueError):
        validate_shape(plan, count, allow_shared=True, independent=True)


@pytest.mark.parametrize("independent", [False, True])
def test_exact_proportional_deduction_requires_explicit_permission(independent):
    amounts = [(170, "£", 1), (15, "%", 1)]
    steps = [("multiply", "r2 r1"), ("subtract", "r1 s1")]
    with pytest.raises(ValueError):
        calculate(amounts, *steps)
    assert calculate(amounts, *steps, allow_shared=True, independent=independent)["s2"] == Amount(
        Fraction(289, 2), "£", 1)
    for invalid in [(15, "number", 1), (-1, "%", 1), (101, "%", 1)]:
        with pytest.raises(ValueError):
            calculate([amounts[0], invalid], *steps, allow_shared=True, independent=independent)


@pytest.mark.parametrize("net", [False, True])
@pytest.mark.parametrize("independent", [False, True])
def test_weighted_mean_reuses_only_matched_positive_weights(net, independent):
    inputs = [(4, "$", 1), (10, "$", 1), (3, "number", 1), (1, "number", 1)]
    steps = [("multiply", "r1 r3"), ("multiply", "r4 r2"), ("add", "s1 s2"), ("add", "r4 r3")]
    if net:
        steps += [("multiply", "s3 r5"), ("subtract", "s3 s5")]
        inputs += [(20, "%", 1)]
    steps += [("divide", "s6 s4" if net else "s3 s4")]
    with pytest.raises(ValueError):
        calculate(inputs, *steps)
    result = calculate(inputs, *steps, allow_shared=True, independent=independent)[f"s{len(steps)}"]
    assert result == Amount(Fraction(22, 5) if net else Fraction(11, 2), "$", 1)
    for bad_weight in [(0, "number", 1), (-1, "number", 1), (1, "%", 1)]:
        with pytest.raises(ValueError):
            calculate([*inputs[:3], bad_weight, *inputs[4:]], *steps, allow_shared=True, independent=independent)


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
    refs = {r for _, inputs in steps for r in inputs.split() if r.startswith("r")}
    plan = Plan(steps=[Step(operation=op, inputs=inputs.split()) for op, inputs in steps],
                outputs=[f"s{len(steps)}"])
    with pytest.raises(ValueError):
        validate_shape(plan, len(refs), allow_shared=True)


@pytest.mark.parametrize("independent", [False, True])
def test_nested_proportional_deductions_cannot_expand_the_display_exponentially(independent):
    steps = []
    base = "r1"
    for i in range(12):
        steps += [Step(operation="multiply", inputs=[base, f"r{i + 2}"]),
                  Step(operation="subtract", inputs=[base, f"s{2 * i + 1}"])]
        base = f"s{2 * i + 2}"
    with pytest.raises(ValueError, match="Expanded formula too large"):
        validate_shape(Plan(steps=steps, outputs=[base]), 13, allow_shared=True, independent=independent)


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
